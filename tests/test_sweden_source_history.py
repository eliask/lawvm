"""Qualification seam for the non-FI Swedish source family."""

from dataclasses import replace

import pytest

from lawvm.substrate.source import Availability, CorrigendumKind, LegalEffect
from lawvm.substrate.source_account_checker import (
    SourceAccountCheckCode,
    SourceAccountCheckStatus,
    SourceAccountExpectedEvent,
    SourceAccountExpectedUniverse,
)
from lawvm.substrate.source_history import (
    SourceArtifactStage,
    SourceDependency,
    SourceDependencyDimension,
    SourceDerivedArtifact,
    SourceRecomputeClass,
    SourceSelectionStatus,
    SourceCurrentnessStatus,
    SourceRebuildAction,
    freeze_bundle,
    select_sources,
)
from lawvm.substrate.roots import leaf_hash
from lawvm.sweden.fetch import SEOfficialArtifacts, SESourceBundle
from lawvm.sweden.grafter import parse_se_source_record, parse_se_statute
from lawvm.sweden.source_history_adapter import (
    SESourceHistoryAdapterError,
    SESourceCorrectionVerticalQualification,
    SESourceCorrectionVerticalStrictError,
    SESourceHistoryInput,
    SESourceHistoryProjection,
    SESourceHistoryQualificationStatus,
    SESourceHistoryTransition,
    SESourceHistoryTransitionKind,
    SESourceHistoryVersionInput,
    build_se_source_history,
    build_se_source_history_versions,
    check_se_source_history_account,
    compare_se_source_history_currentness,
    qualify_se_source_correction_verticals,
    qualify_se_source_history,
)

def _bundle(
    *,
    sfs_id: str = "2025:399",
    amendment_rows: tuple[dict[str, object], ...] = (),
) -> SESourceBundle:
    payload = {
        "beteckning": sfs_id,
        "rubrik": f"Förordning ({sfs_id}) om riktålder",
        "ikraftDateTime": "2025-07-01T00:00:00",
        "forfattningstypNamn": "Förordning",
        "organisation": {"namn": "Socialdepartementet"},
        "fulltext": {
            "utfardadDateTime": "2025-05-22T00:00:00",
            "forfattningstext": "1 § Testbestämmelse.",
        },
        "publiceradDateTime": "2025-05-26T08:54:29.3888676",
        "andringsforfattningar": list(amendment_rows),
    }
    return SESourceBundle(
        source_record=parse_se_source_record(payload),
        current_statute=parse_se_statute(payload),
        official_artifacts=SEOfficialArtifacts(
            sfs_id=sfs_id,
            doc_url=f"https://svenskforfattningssamling.se/doc/{sfs_id.replace(':', '')}.html",
            doc_locator=f"se://sfs/{sfs_id}/official.doc.html",
            pdf_url=f"https://svenskforfattningssamling.se/sites/default/files/sfs/2025-05/SFS{sfs_id.replace(':', '-')}.pdf",
            pdf_locator=f"se://sfs/{sfs_id}/official.pdf",
            pdf_text_url=f"se://sfs/{sfs_id}/official.pdf.txt",
            pdf_cleaned_text_url=f"se://sfs/{sfs_id}/official.cleaned.txt",
        ),
    )


def _input(
    *,
    raw_label: str = "raw",
    text_label: str = "text",
    sfs_id: str = "2025:399",
    fetched_at: str = "2026-01-01T00:00:00Z",
    locator: str | None = None,
    extraction_profile_id: str = "se.official_pdf.reviewed.v1",
    extraction_basis: str = "se_official_pdf",
    amendment_rows: tuple[dict[str, object], ...] = (),
) -> SESourceHistoryInput:
    resolved_locator = locator or f"se://sfs/{sfs_id}/official.pdf"
    return SESourceHistoryInput(
        bundle=_bundle(sfs_id=sfs_id, amendment_rows=amendment_rows),
        raw_witness_hash=leaf_hash("sweden-raw", {"label": raw_label}),
        semantic_text_hash=leaf_hash("sweden-text", {"label": text_label}),
        structure_root=leaf_hash("sweden-structure", {"label": "structure"}),
        fetched_at=fetched_at,
        locator=resolved_locator,
        availability=Availability.AVAILABLE_IN_EXTERNAL_ARCHIVE,
        source_anchor_hash=leaf_hash("sweden-anchor", {"label": "anchor"}),
        extraction_profile_id=extraction_profile_id,
        extraction_basis=extraction_basis,
    )


def test_sweden_source_history_crosswalk_is_selected_and_non_authorizing() -> None:
    projection = build_se_source_history(_input(), corpus_version="se:sfs:2025:399")

    assert projection.selection.status is SourceSelectionStatus.SELECTED
    assert projection.bundle is not None
    assert projection.account.account_head().source_ledger_head == 4
    assert projection.account.records[0].keeper == "swedish_sfs"
    assert projection.account.records[0].logical_key == "2025:399"
    assert projection.bundle.corpus_version == "se:sfs:2025:399"
    assert not projection.account.replay_authorized
    assert not projection.selection.replay_authorized
    assert not projection.replay_authorized


def _external_expected_universe(
    projection: SESourceHistoryProjection,
) -> SourceAccountExpectedUniverse:
    """Fixture-side external census for the production adapter seam."""

    account = projection.account
    return SourceAccountExpectedUniverse(
        source_record_ids=tuple(item.source_record_id() for item in account.records),
        manifestation_ids=tuple(item.manifestation_id() for item in account.manifestations),
        coordinate_ids=tuple(item.coordinate_id() for item in account.coordinates),
        revision_ids=tuple(item.revision_id() for item in account.revisions),
        delta_account_ids=tuple(item.delta_account_id() for item in account.delta_accounts),
        correction_event_ids=tuple(item.correction_event_id for item in account.corrections),
        events=tuple(
            SourceAccountExpectedEvent(event.account_seq, event.event_id())
            for event in account.events
        ),
    )


def test_sweden_production_crosswalk_runs_external_source_account_gate() -> None:
    projection = build_se_source_history(_input(), corpus_version="se:sfs:2025:399")
    expected = _external_expected_universe(projection)

    result = check_se_source_history_account(projection, expected)

    assert result.status is SourceAccountCheckStatus.VERIFIED
    assert result.valid()
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False

    tampered_event = replace(
        projection.account.events[0],
        source_record_id=leaf_hash("sweden-tamper", {"label": "other-record"}),
    )
    tampered_projection = replace(
        projection,
        account=replace(
            projection.account,
            events=(tampered_event, *projection.account.events[1:]),
        ),
    )
    tampered_result = check_se_source_history_account(tampered_projection, expected)

    assert tampered_result.status is SourceAccountCheckStatus.MISMATCH
    assert tampered_result.issues


def test_sweden_advertised_amendment_history_blocks_single_version_qualification() -> None:
    base = _bundle()
    amended_bundle = replace(
        base,
        source_record=replace(base.source_record, amended_through_sfs="2026:1"),
    )
    projection = build_se_source_history(
        replace(_input(), bundle=amended_bundle),
        corpus_version="se:sfs:2025:399",
    )

    assert not projection.qualified
    assert projection.blockers
    result = check_se_source_history_account(
        projection,
        _external_expected_universe(projection),
    )

    assert result.status is SourceAccountCheckStatus.UNSUPPORTED
    assert result.has_code(SourceAccountCheckCode.SOURCE_HISTORY_BLOCKER)
    assert not result.valid()
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False


def test_sweden_commitments_are_identity_inputs_not_rendered_text_fallbacks() -> None:
    first = build_se_source_history(_input(raw_label="raw-a"), corpus_version="se:sfs:2025:399")
    second = build_se_source_history(_input(raw_label="raw-b"), corpus_version="se:sfs:2025:399")

    assert first.manifestation_id != second.manifestation_id
    assert first.account.account_head().source_account_root != second.account.account_head().source_account_root


def test_sweden_crosswalk_rejects_missing_load_bearing_commitments() -> None:
    with pytest.raises(SESourceHistoryAdapterError, match="source_anchor_hash"):
        SESourceHistoryInput(
            bundle=_bundle(),
            raw_witness_hash=leaf_hash("sweden-raw", {"label": "raw"}),
            semantic_text_hash=leaf_hash("sweden-text", {"label": "text"}),
            structure_root=leaf_hash("sweden-structure", {"label": "structure"}),
            fetched_at="2026-01-01T00:00:00Z",
            locator="se://sfs/2025:399/official.pdf",
            source_anchor_hash="",
        )
    with pytest.raises(SESourceHistoryAdapterError, match="corpus_version"):
        build_se_source_history(_input(), corpus_version="")


def test_sweden_multi_version_keeper_and_corrigendum_qualification() -> None:
    base = _input(
        raw_label="version-0",
        text_label="version-0",
        fetched_at="2026-01-01T00:00:00Z",
        locator="se://sfs/2025:399/official.v0.pdf",
    )
    keeper = _input(
        raw_label="version-1",
        text_label="version-1",
        fetched_at="2026-02-01T00:00:00Z",
        locator="se://sfs/2025:399/official.v1.pdf",
    )
    corrected = _input(
        raw_label="version-2",
        text_label="version-2",
        fetched_at="2026-03-01T00:00:00Z",
        locator="se://sfs/2025:399/official.v2.pdf",
    )
    projection = build_se_source_history_versions(
        (
            SESourceHistoryVersionInput(base),
            SESourceHistoryVersionInput(
                keeper,
                SESourceHistoryTransition(
                    SESourceHistoryTransitionKind.KEEPER_REPUBLICATION,
                    reason="keeper rescan",
                    source_evidence_refs=("se:witness:keeper-rescan",),
                ),
            ),
            SESourceHistoryVersionInput(
                corrected,
                SESourceHistoryTransition(
                    SESourceHistoryTransitionKind.OFFICIAL_CORRIGENDUM,
                    reason="official numbering correction",
                    legal_effect=LegalEffect.RELATES_BACK,
                    instrument_ref="se:corrigendum:2026-03",
                    effect_from="2025-07-01",
                    corrigendum_kind=CorrigendumKind.NUMBERING_FIX,
                    source_evidence_refs=("se:witness:corrigendum",),
                ),
            ),
        ),
        corpus_version="se:sfs:2025:399:history-v3",
        source_work_id="se:work:2025:399",
    )

    assert projection.qualification_status is SESourceHistoryQualificationStatus.QUALIFIED_MULTI_VERSION
    assert projection.qualified
    assert len(projection.account.manifestations) == 3
    assert len(projection.account.revisions) == 3
    assert len(projection.account.delta_accounts) == 2
    assert len(projection.account.corrections) == 2
    assert projection.bundle is not None
    assert projection.selection.status is SourceSelectionStatus.SELECTED
    assert not projection.replay_authorized

    expected = _external_expected_universe(projection)
    source_artifact = SourceDerivedArtifact(
        leaf_hash("se-artifact", {"label": "source"}),
        SourceArtifactStage.SOURCE_ACCOUNT,
        (
            SourceDependency(
                projection.coordinate_id,
                (
                    SourceDependencyDimension.RAW_BYTES,
                    SourceDependencyDimension.SEMANTIC_TEXT,
                ),
            ),
        ),
    )
    surface_artifact = SourceDerivedArtifact(
        leaf_hash("se-artifact", {"label": "surface"}),
        SourceArtifactStage.SURFACE,
        (),
        (source_artifact.artifact_id,),
    )
    operation_artifact = SourceDerivedArtifact(
        leaf_hash("se-artifact", {"label": "operation"}),
        SourceArtifactStage.OPERATION,
        (),
        (surface_artifact.artifact_id,),
    )
    qualification = qualify_se_source_history(
        projection,
        expected,
        artifacts=(source_artifact, surface_artifact, operation_artifact),
    )
    assert qualification.qualified
    assert qualification.account_check.valid()
    assert qualification.correction_closure.closed()
    assert qualification.production_adapter is not None
    assert qualification.production_adapter.policy_root() == projection.policy.policy_root()
    assert qualification.production_adapter.account_head() == projection.selection.account_head()
    assert qualification.production_adapter.availability() is projection.selection.availability
    assert qualification.production_adapter.historical() is projection.selection.historical()
    assert qualification.production_adapter.currentness is None
    assert not qualification.production_adapter.replay_authorized
    assert len(qualification.invalidation_plans) == 2
    actions = {
        entry.action
        for plan in qualification.invalidation_plans
        for entry in plan.entries
    }
    assert SourceRebuildAction.RECOMPILE in actions
    assert SourceRebuildAction.REPARSE in actions
    assert all(not plan.residuals for plan in qualification.invalidation_plans)


def test_sweden_three_correction_verticals_are_total_on_production_path() -> None:
    """SM6 joins all three source correction kinds to revalidation evidence."""

    base = _input(
        raw_label="vertical-base",
        text_label="vertical-base",
        sfs_id="2025:399",
        fetched_at="2026-01-01T00:00:00Z",
        locator="se://sfs/2025:399/vertical.base.pdf",
        amendment_rows=(
            {"beteckning": "2026:1", "rubrik": "Keeper publication"},
            {"beteckning": "2026:2", "rubrik": "Reviewed extraction"},
            {"beteckning": "2026:3", "rubrik": "Official corrigendum"},
        ),
    )
    keeper = _input(
        raw_label="vertical-keeper",
        text_label="vertical-keeper",
        sfs_id="2026:1",
        fetched_at="2026-02-01T00:00:00Z",
        locator="se://sfs/2026:1/vertical.keeper.pdf",
    )
    # Same raw witness, locator, and observation time as the keeper version;
    # only the typed extraction commitments change.
    extraction = _input(
        raw_label="vertical-keeper",
        text_label="vertical-extraction",
        sfs_id="2026:2",
        fetched_at="2026-02-01T00:00:00Z",
        locator="se://sfs/2026:1/vertical.keeper.pdf",
        extraction_profile_id="se.official_pdf.reviewed.v2",
    )
    official = _input(
        raw_label="vertical-official",
        text_label="vertical-official",
        sfs_id="2026:3",
        fetched_at="2026-04-01T00:00:00Z",
        locator="se://sfs/2026:3/vertical.corrigendum.pdf",
    )
    projection = build_se_source_history_versions(
        (
            SESourceHistoryVersionInput(base),
            SESourceHistoryVersionInput(
                keeper,
                SESourceHistoryTransition(
                    SESourceHistoryTransitionKind.KEEPER_REPUBLICATION,
                    reason="keeper republication witness",
                    source_evidence_refs=("se:witness:keeper",),
                ),
            ),
            SESourceHistoryVersionInput(
                extraction,
                SESourceHistoryTransition(
                    SESourceHistoryTransitionKind.EXTRACTION_REVISION,
                    reason="reviewed same-byte extraction correction",
                    reviewed=True,
                    source_evidence_refs=("se:witness:extraction",),
                ),
            ),
            SESourceHistoryVersionInput(
                official,
                SESourceHistoryTransition(
                    SESourceHistoryTransitionKind.OFFICIAL_CORRIGENDUM,
                    reason="official corrigendum witness",
                    legal_effect=LegalEffect.RELATES_BACK,
                    instrument_ref="se:corrigendum:2026-04",
                    effect_from="2025-07-01",
                    corrigendum_kind=CorrigendumKind.TEXT_FIX,
                    source_evidence_refs=("se:witness:official",),
                ),
            ),
        ),
        corpus_version="se:sfs:2025:399:verticals-v4",
        source_work_id="se:work:2025:399",
    )
    expected = _external_expected_universe(projection)
    source_artifact = SourceDerivedArtifact(
        leaf_hash("se-artifact", {"label": "vertical-source"}),
        SourceArtifactStage.SOURCE_ACCOUNT,
        (
            SourceDependency(
                projection.coordinate_id,
                (
                    SourceDependencyDimension.RAW_BYTES,
                    SourceDependencyDimension.SEMANTIC_TEXT,
                ),
            ),
        ),
    )
    operation_artifact = SourceDerivedArtifact(
        leaf_hash("se-artifact", {"label": "vertical-operation"}),
        SourceArtifactStage.OPERATION,
        (),
        (source_artifact.artifact_id,),
    )

    qualification = qualify_se_source_history(
        projection,
        expected,
        artifacts=(source_artifact, operation_artifact),
    )

    verticals = qualification.correction_verticals
    assert verticals is not None
    assert verticals.qualified
    assert verticals.missing_kinds == ()
    assert {row.kind for row in verticals.rows} == set(
        SESourceCorrectionVerticalQualification.REQUIRED_KINDS
    )
    assert all(row.plan_id is not None for row in verticals.rows)
    assert all(not row.residuals for row in verticals.rows)
    assert all(row.recompute_class is SourceRecomputeClass.LEGAL_STATE for row in verticals.rows)
    assert any(
        entry.action is SourceRebuildAction.RECOMPILE
        for plan in qualification.invalidation_plans
        for entry in plan.entries
    )
    assert verticals.authorizes_mutation is False
    assert verticals.replay_authorized is False


def test_sweden_correction_vertical_strict_mode_retains_missing_extraction() -> None:
    base = _input(
        raw_label="strict-base",
        text_label="strict-base",
        fetched_at="2026-01-01T00:00:00Z",
        locator="se://sfs/2025:399/strict.base.pdf",
    )
    keeper = _input(
        raw_label="strict-keeper",
        text_label="strict-keeper",
        fetched_at="2026-02-01T00:00:00Z",
        locator="se://sfs/2025:399/strict.keeper.pdf",
    )
    projection = build_se_source_history_versions(
        (
            SESourceHistoryVersionInput(base),
            SESourceHistoryVersionInput(
                keeper,
                SESourceHistoryTransition(
                    SESourceHistoryTransitionKind.KEEPER_REPUBLICATION,
                    reason="keeper-only fixture",
                ),
            ),
        ),
        corpus_version="se:sfs:2025:399:strict-verticals",
        source_work_id="se:work:2025:399",
    )
    qualification = qualify_se_source_history(
        projection,
        _external_expected_universe(projection),
    )
    verticals = qualification.correction_verticals
    assert verticals is not None
    assert not verticals.qualified
    assert SESourceHistoryTransitionKind.EXTRACTION_REVISION in verticals.missing_kinds
    assert any(
        item.code.name == "REQUIRED_KIND_MISSING" for item in verticals.residuals
    )
    with pytest.raises(SESourceCorrectionVerticalStrictError) as error:
        qualify_se_source_correction_verticals(
            projection.account,
            qualification.correction_closure,
            qualification.invalidation_plans,
            strict=True,
        )
    assert error.value.report.report_id == verticals.report_id
    assert error.value.report.replay_authorized is False


def test_sweden_extraction_vertical_cannot_change_raw_manifestation() -> None:
    base = _input(
        raw_label="same-byte-base",
        text_label="same-byte-base",
        fetched_at="2026-01-01T00:00:00Z",
        locator="se://sfs/2025:399/same-byte.base.pdf",
    )
    changed_manifestation = _input(
        raw_label="different-byte-manifestation",
        text_label="same-byte-reading",
        fetched_at="2026-02-01T00:00:00Z",
        locator="se://sfs/2025:399/same-byte.changed.pdf",
        extraction_profile_id="se.official_pdf.reviewed.v2",
    )
    with pytest.raises(SESourceHistoryAdapterError, match="same raw manifestation"):
        build_se_source_history_versions(
            (
                SESourceHistoryVersionInput(base),
                SESourceHistoryVersionInput(
                    changed_manifestation,
                    SESourceHistoryTransition(
                        SESourceHistoryTransitionKind.EXTRACTION_REVISION,
                        reason="invalid extraction fixture",
                        reviewed=True,
                    ),
                ),
            ),
            corpus_version="se:sfs:2025:399:invalid-extraction",
            source_work_id="se:work:2025:399",
        )


def test_sweden_multi_version_currentness_compares_pinned_history() -> None:
    base = _input(
        raw_label="currentness-v0",
        text_label="currentness-v0",
        fetched_at="2026-01-01T00:00:00Z",
        locator="se://sfs/2025:399/currentness.v0.pdf",
    )
    latest = _input(
        raw_label="currentness-v1",
        text_label="currentness-v1",
        fetched_at="2026-02-01T00:00:00Z",
        locator="se://sfs/2025:399/currentness.v1.pdf",
    )
    current = build_se_source_history_versions(
        (
            SESourceHistoryVersionInput(base),
            SESourceHistoryVersionInput(
                latest,
                SESourceHistoryTransition(
                    SESourceHistoryTransitionKind.KEEPER_REPUBLICATION,
                    reason="keeper republication",
                ),
            ),
        ),
        corpus_version="se:sfs:2025:399:current-v2",
        source_work_id="se:work:2025:399",
    )
    historical_selection = select_sources(
        current.account,
        current.policy,
        account_head=4,
    )
    historical_bundle = freeze_bundle(
        historical_selection,
        corpus_version="se:sfs:2025:399:current-v1",
        checkable_under_policy=current.policy,
    )
    historical = replace(
        current,
        selection=historical_selection,
        bundle=historical_bundle,
    )

    comparison = compare_se_source_history_currentness(historical, current)

    assert comparison.status is SourceCurrentnessStatus.SUPERSEDED
    assert comparison.reason_codes
    assert not comparison.authorizes_mutation


def test_sweden_multi_version_retains_unresolved_corrigendum_effect() -> None:
    first = _input(
        raw_label="unresolved-v0",
        text_label="unresolved-v0",
        fetched_at="2026-01-01T00:00:00Z",
        locator="se://sfs/2025:399/unresolved.v0.pdf",
    )
    second = _input(
        raw_label="unresolved-v1",
        text_label="unresolved-v1",
        fetched_at="2026-02-01T00:00:00Z",
        locator="se://sfs/2025:399/unresolved.v1.pdf",
    )
    projection = build_se_source_history_versions(
        (
            SESourceHistoryVersionInput(first),
            SESourceHistoryVersionInput(
                second,
                SESourceHistoryTransition(
                    SESourceHistoryTransitionKind.OFFICIAL_CORRIGENDUM,
                    reason="corrigendum effect not yet classified",
                    legal_effect=LegalEffect.UNRESOLVED,
                    instrument_ref="se:corrigendum:unresolved",
                ),
            ),
        ),
        corpus_version="se:sfs:2025:399:unresolved",
        source_work_id="se:work:2025:399",
    )

    assert projection.qualification_status is SESourceHistoryQualificationStatus.BLOCKED_CORRIGENDUM_EFFECT
    assert not projection.qualified
    result = check_se_source_history_account(
        projection,
        _external_expected_universe(projection),
    )
    assert result.status is SourceAccountCheckStatus.UNSUPPORTED
    assert result.has_code(SourceAccountCheckCode.SOURCE_HISTORY_BLOCKER)


def test_sweden_multi_version_register_shortfall_stays_blocking() -> None:
    first = _input(
        raw_label="register-v0",
        text_label="register-v0",
        amendment_rows=(
            {"beteckning": "2026:1", "rubrik": "Missing historical version"},
        ),
    )
    second = _input(
        raw_label="register-v1",
        text_label="register-v1",
        fetched_at="2026-02-01T00:00:00Z",
        locator="se://sfs/2025:399/register.v1.pdf",
    )
    projection = build_se_source_history_versions(
        (
            SESourceHistoryVersionInput(first),
            SESourceHistoryVersionInput(
                second,
                SESourceHistoryTransition(
                    SESourceHistoryTransitionKind.KEEPER_REPUBLICATION,
                    reason="keeper republication",
                ),
            ),
        ),
        corpus_version="se:sfs:2025:399:register-shortfall",
        source_work_id="se:work:2025:399",
    )

    assert not projection.qualified
    assert any(
        blocker.code.name == "MULTI_VERSION_REGISTER_INCOMPLETE"
        for blocker in projection.blockers
    )
