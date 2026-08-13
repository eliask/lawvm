"""Stage 7 temporal-account, overlay, and keeper-coordinate witnesses."""

from __future__ import annotations

from lawvm.core.branch_authority import LegalStatus, PENDING_CONDITION_STATUS, UNCOMMENCED_STATUS
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, ProvisionVersion, ScopePredicate
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.us_federal.release_points import IncorporationAccount, ReleasePointCoordinate, ReleasePointRole
from lawvm.us_federal.sunset import (
    DISPOSITION_SUNSET_REVERSION,
    SunsetClassification,
    SunsetWitness,
)
from lawvm.us_federal.temporal_overlays import (
    KeeperCommensurability,
    USApplicabilityResolution,
    USConditionResolution,
    USLegalTimeCoordinate,
    USKeeperCoordinate,
    USOverlaySelection,
    USSavedCaseResolution,
    USTemporalDisposition,
    USTemporaryOverlay,
    admit_us_temporal_comparison,
    build_us_sunset_overlay,
    build_us_temporal_account,
    build_us_temporal_operation_admission,
    compare_us_keeper_coordinates,
    derive_us_temporal_disposition,
    materialize_us_temporary_overlay,
)


def _address(label: str = "101") -> LegalAddress:
    return LegalAddress(path=(("section", label),))


def _operation(
    op_id: str,
    *,
    source: OperationSource | None,
    applicability: tuple[ScopePredicate, ...] = (),
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_address(),
        payload=IRNode(IRNodeKind.SECTION, label="101", text="replacement"),
        source=source,
        applicability=applicability,
    )


def _source(
    statute_id: str = "PL 118-1",
    *,
    enacted: str = "2024-01-01",
    effective: str = "",
    expires: str = "",
    legal_status: LegalStatus = "commenced",
) -> OperationSource:
    return OperationSource(
        statute_id=statute_id,
        enacted=enacted,
        effective=effective,
        expires=expires,
        legal_status=legal_status,
    )


def test_temporal_disposition_is_total_and_source_timing_is_not_authority() -> None:
    immediate = _operation("immediate", source=_source())
    scheduled = _operation("scheduled", source=_source(effective="2025-01-01"))
    temporary = _operation("temporary", source=_source(expires="2025-06-01"))
    expired = _operation("expired", source=_source(expires="2025-01-01"))
    missing = _operation("missing", source=None)
    assert derive_us_temporal_disposition(immediate, "2024-02-01").disposition is USTemporalDisposition.IMMEDIATE
    assert derive_us_temporal_disposition(scheduled, "2024-02-01").disposition is USTemporalDisposition.SCHEDULED
    assert derive_us_temporal_disposition(temporary, "2024-02-01").disposition is USTemporalDisposition.TEMPORARY_ACTIVE
    assert derive_us_temporal_disposition(expired, "2025-01-01").disposition is USTemporalDisposition.EXPIRED
    missing_record = derive_us_temporal_disposition(missing, "2024-02-01")
    assert missing_record.disposition is USTemporalDisposition.UNRESOLVED
    assert not missing_record.replay_authorized
    # An uncommenced source date is evidence only; it cannot make a past date active.
    uncommenced = _operation("uncommenced", source=_source(effective="2020-01-01", legal_status=UNCOMMENCED_STATUS))
    assert derive_us_temporal_disposition(uncommenced, "2024-02-01").disposition is USTemporalDisposition.UNRESOLVED


def test_condition_applicability_and_saved_case_require_typed_facts() -> None:
    conditional = _operation("conditional", source=_source(legal_status=PENDING_CONDITION_STATUS))
    pending = derive_us_temporal_disposition(conditional, "2024-01-01")
    assert pending.disposition is USTemporalDisposition.CONDITION_PENDING
    resolution = USConditionResolution("conditional", True, "2025-02-01", "PL 118-9 §2")
    assert derive_us_temporal_disposition(
        conditional,
        "2024-01-01",
        condition_resolutions={"conditional": resolution},
    ).disposition is USTemporalDisposition.SCHEDULED

    predicate = ScopePredicate("territory", frozenset({"A"}))
    scoped = _operation("scoped", source=_source(), applicability=(predicate,))
    assert derive_us_temporal_disposition(scoped, "2024-01-01").disposition is USTemporalDisposition.APPLICABILITY_PENDING
    scope_fact = USApplicabilityResolution("scoped", "territory=A", True, "§3 applicability clause")
    assert derive_us_temporal_disposition(
        scoped,
        "2024-01-01",
        applicability_resolutions={"scoped": scope_fact},
    ).disposition is USTemporalDisposition.IMMEDIATE

    expiring = _operation("saved", source=_source(expires="2024-01-01"))
    saved = USSavedCaseResolution("saved", True, "2026-01-01", "§5 savings clause")
    assert derive_us_temporal_disposition(
        expiring,
        "2025-01-01",
        saved_case_resolutions={"saved": saved},
    ).disposition is USTemporalDisposition.SAVED_CASE


def test_temporal_account_preserves_every_operation_and_blocked_rows() -> None:
    operations = (
        _operation("ok", source=_source()),
        _operation("blocked", source=None),
    )
    account = build_us_temporal_account(operations, "2024-01-01")
    assert account.operation_count == 2
    assert [record.op_id for record in account.records] == ["ok", "blocked"]
    assert account.blocked_count == 1
    assert account.status.value == "blocked"
    assert not account.replay_authorized
    assert all(not record.replay_authorized for record in account.records)


def test_temporal_operation_admission_conserves_active_pending_and_expired_lanes() -> None:
    operations = (
        _operation("active", source=_source()),
        _operation("scheduled", source=_source(effective="2025-01-01")),
        _operation("expired", source=_source(expires="2024-01-01")),
        _operation("missing", source=None),
    )
    admission = build_us_temporal_operation_admission(operations, "2024-06-01")
    assert admission.accepted_operations == (operations[0],)
    assert tuple(item.item.op_id for item in admission.result.pending_items) == ("scheduled",)
    assert tuple(item.item.op_id for item in admission.result.rejected_items) == (
        "expired",
        "missing",
    )
    assert admission.conservation.is_conserved
    assert admission.to_jsonable()["replay_authorized"] is False


def test_temporary_overlay_selects_background_active_and_expiry_reversion() -> None:
    background_content = IRNode(IRNodeKind.SECTION, label="101", text="permanent")
    temporary_content = IRNode(IRNodeKind.SECTION, label="101", text="temporary")
    overlay = USTemporaryOverlay(
        address=_address(),
        background=ProvisionVersion(
            effective="2020-01-01", variant_kind="permanent", content=background_content
        ),
        temporary=ProvisionVersion(
            effective="2023-01-01",
            expires="2024-01-01",
            variant_kind="temporary",
            content=temporary_content,
        ),
        lineage_event_id="sunset:101",
    )
    assert materialize_us_temporary_overlay(overlay, "2022-01-01").selection is USOverlaySelection.BACKGROUND
    assert materialize_us_temporary_overlay(overlay, "2023-06-01").selection is USOverlaySelection.TEMPORARY
    after = materialize_us_temporary_overlay(overlay, "2024-01-01")
    assert after.selection is USOverlaySelection.BACKGROUND
    assert after.reverted
    assert after.selected_version is overlay.background
    saved = materialize_us_temporary_overlay(overlay, "2025-01-01", saved_case=True)
    assert saved.selection is USOverlaySelection.TEMPORARY
    assert saved.saved_case


def test_sunset_classification_becomes_content_bearing_overlay() -> None:
    permanent = ProvisionVersion(effective="2018-01-01", variant_kind="permanent")
    temporary = ProvisionVersion(effective="2022-01-01", expires="2024-01-01", variant_kind="temporary")
    classification = SunsetClassification(
        title=11,
        section="101",
        before_year="2023",
        after_year="2024",
        rule_id="us_sunset_temporary_provision_reverted_to_prior_permanent",
        disposition=DISPOSITION_SUNSET_REVERSION,
        witness=SunsetWitness(
            sunset_date="2024-01-01",
            note_head="Effective date",
            note_text="reversion witness",
            reverts_to_edition_year="2018",
            quoted_prior_text_matches=True,
            temporary_version=temporary,
            permanent_version=permanent,
        ),
    )
    overlay = build_us_sunset_overlay(
        classification,
        _address(),
        IRNode(IRNodeKind.SECTION, label="101", text="background"),
        IRNode(IRNodeKind.SECTION, label="101", text="temporary"),
        "lineage:101:2024-01-01",
    )
    assert overlay.background.content_hash
    assert overlay.temporary.content_hash
    assert materialize_us_temporary_overlay(overlay, "2024-01-01").reverted


def _release(role: ReleasePointRole, title: str = "11") -> ReleasePointCoordinate:
    return ReleasePointCoordinate(
        release_label="118-1",
        title_code=title,
        source_locator=f"fixture:{role.value}:{title}",
        digest="sha256:" + "0" * 64,
        role=role,
        incorporation=IncorporationAccount(),
    )


def test_keeper_comparison_requires_commensurate_legal_and_release_coordinates() -> None:
    legal = USLegalTimeCoordinate(as_of="2024-01-01", condition_key="none")
    base = USKeeperCoordinate(_release(ReleasePointRole.BASE), "118-window", legal)
    oracle = USKeeperCoordinate(_release(ReleasePointRole.ORACLE), "118-window", legal)
    exact = compare_us_keeper_coordinates(base, oracle)
    assert exact.status is KeeperCommensurability.COMMENSURATE
    assert exact.comparable
    assert not exact.replay_authorized

    different_legal = USKeeperCoordinate(
        _release(ReleasePointRole.ORACLE),
        "118-window",
        USLegalTimeCoordinate(as_of="2025-01-01", condition_key="none"),
    )
    blocked = compare_us_keeper_coordinates(base, different_legal)
    assert blocked.status is KeeperCommensurability.INCOMMENSURATE
    assert not blocked.comparable
    same_moment = admit_us_temporal_comparison(base, oracle, same_moment_conflict=True)
    assert same_moment.same_moment_conflict
    assert not same_moment.comparable


def test_missing_overlay_content_is_withheld_not_synthesized() -> None:
    overlay = USTemporaryOverlay(
        address=_address(),
        background=ProvisionVersion(effective="2020-01-01", variant_kind="permanent"),
        temporary=ProvisionVersion(effective="2023-01-01", expires="2024-01-01", variant_kind="temporary"),
        lineage_event_id="lineage:missing-content",
    )
    materialized = materialize_us_temporary_overlay(overlay, "2024-01-01")
    assert materialized.selection is USOverlaySelection.WITHHELD
    assert materialized.selected_version is None
    assert not materialized.replay_authorized
