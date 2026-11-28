"""Witnesses for the observation-only intrinsic identity waist."""

import hashlib
from typing import Any, cast

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.identity_ledger import IdentityLedger, IdentityNotComputedReport
from lawvm.core.ir import LegalAddress
from lawvm.core.occupancy import OccupancyClass
from lawvm.core.provenance import MigrationEvent
from lawvm.core.provision_identity import (
    AddressAssignmentId,
    CreationAnchorKind,
    IdentityCrosswalk,
    IdentityCrosswalkError,
    IdentityComputationStatus,
    IdentityCrosswalkRow,
    IdentityEquivalenceStatus,
    IdentityNotComputedResidual,
    IntrinsicIdentityResidual,
    OccupancyBindingStatus,
    ProvisionEntityId,
    ProvisionIncarnationId,
    ProvisionVersionId,
    SelectionDisposition,
)

def test_identity_report_is_keyword_only_and_non_positional() -> None:
    """The durable identity residual report must not regain tuple semantics."""

    assert "__dict__" not in IdentityNotComputedReport.__slots__
    assert not hasattr(IdentityNotComputedReport, "__match_args__")
    with pytest.raises(TypeError, match="positional argument"):
        cast(Any, IdentityNotComputedReport)("positional")


def _hash(seed: str) -> str:
    return "sha256:" + hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _entity(*, source_unit_id: str = "unit:1") -> ProvisionEntityId:
    return ProvisionEntityId(
        work_id="fi:act:1/1900",
        source_manifestation_id="manifest:base",
        source_unit_id=source_unit_id,
        creation_anchor_id="claim:create:1",
        creation_anchor_kind=CreationAnchorKind.ORIGINAL_ENACTMENT,
        construction_family="enacted_section",
        semantic_discriminator="section:1",
    )


def _incarnation(*, terminal_event_id: str = "") -> ProvisionIncarnationId:
    return ProvisionIncarnationId(
        entity=_entity(),
        creation_event_id="event:create:1",
        lineage_basis="source_explicit_continuity",
        terminal_event_id=terminal_event_id,
    )


def test_intrinsic_entity_identity_has_no_address_or_position_input() -> None:
    first = _entity(source_unit_id="unit:1")
    reordered = _entity(source_unit_id="unit:2")

    assert first.entity_id != reordered.entity_id
    assert first.replay_authorized is False
    assert "address" not in first.to_projection()
    assert "ordinal" not in str(first.to_projection()).lower()


def test_repeal_or_expiry_closes_an_incarnation_without_rekeying_it() -> None:
    open_incarnation = _incarnation()
    closed_incarnation = _incarnation(terminal_event_id="event:repeal:1")

    assert open_incarnation.incarnation_id == closed_incarnation.incarnation_id
    assert closed_incarnation.terminal_event_id == "event:repeal:1"
    assert closed_incarnation.replay_authorized is False


def test_versions_are_distinct_even_when_state_bytes_are_equal() -> None:
    first = ProvisionVersionId(
        incarnation=_incarnation(),
        producing_event_id="event:replace:1",
        effective_coordinate="1900-01-01",
        state_commitment=_hash("same-state"),
        branch_id="enacted",
        authority_regime="source_only",
    )
    second = ProvisionVersionId(
        incarnation=_incarnation(),
        producing_event_id="event:replace:2",
        effective_coordinate="1901-01-01",
        state_commitment=_hash("same-state"),
        branch_id="enacted",
        authority_regime="source_only",
    )

    assert first.version_id != second.version_id
    assert first.state_commitment == second.state_commitment


def test_move_changes_address_assignment_not_incarnation() -> None:
    source = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "2"),))
    event = MigrationEvent(
        event_id="event:move:1",
        kind="renumber",
        from_address=source,
        to_address=destination,
        effective="1902-01-01",
        source_statute="1902/1",
    )
    ledger = IdentityLedger.from_events((event,))
    incarnation = _incarnation()
    old_assignment = AddressAssignmentId(
        incarnation=incarnation,
        address=source,
        valid_from="1900-01-01",
        valid_to="1902-01-01",
        branch_id="enacted",
        assignment_event_id="event:create:1",
    )
    new_assignment = AddressAssignmentId(
        incarnation=incarnation,
        address=destination,
        valid_from="1902-01-01",
        valid_to="",
        branch_id="enacted",
        assignment_event_id=event.event_id,
    )

    assert ledger.current_address(source, as_of_date="1902-01-01") == destination
    assert old_assignment.assignment_id != new_assignment.assignment_id
    assert old_assignment.incarnation.incarnation_id == new_assignment.incarnation.incarnation_id
    assert old_assignment.replay_authorized is False
    residuals = ledger.intrinsic_identity_residuals()
    assert len(residuals) == 1
    assert isinstance(residuals[0], IntrinsicIdentityResidual)
    assert residuals[0].event_id == event.event_id
    assert residuals[0].replay_authorized is False


def test_identity_not_computed_report_does_not_use_migration_absence_as_identity() -> None:
    """A selected target remains unowned even when the migration ledger is empty."""

    target = LegalAddress(
        path=(
            ("chapter", "5"),
            ("section", "40"),
            ("subsection", "2"),
            ("paragraph", "3"),
        )
    )
    ledger = IdentityLedger.from_events(())
    report = ledger.identity_not_computed_report(
        owner_name="lawvm.finland.ReplayProducts",
        subject="fi:2021/978->2022/526@2023-01-02",
        target_locator=target,
        selection_disposition=SelectionDisposition.SELECTED,
        occupancy_status=OccupancyBindingStatus.NOT_COMPUTED,
        evidence_refs=("replay_products.identity_ledger", "replay_products.timelines"),
    )

    assert report.identity_status is IdentityComputationStatus.IDENTITY_NOT_COMPUTED
    assert report.selection_disposition is SelectionDisposition.SELECTED
    assert report.occupancy_status is OccupancyBindingStatus.NOT_COMPUTED
    assert report.lineage_event_count == 0
    assert report.lineage_residual_count == 0
    residual = report.residuals[0]
    assert isinstance(residual, IdentityNotComputedResidual)
    assert residual.reason_code == "identity_not_computed"
    assert residual.target_locator == target
    assert "entity_id" not in residual.to_projection()
    assert "incarnation_id" not in residual.to_projection()
    assert report.replay_authorized is False
    assert report.sealed()

    object.__setattr__(report, "selection_disposition", SelectionDisposition.OUT_OF_SCOPE)
    assert report.sealed() is False


def test_identity_not_computed_keeps_occupancy_separate_from_selection() -> None:
    """Selection disposition cannot smuggle a live/tombstone occupancy claim."""

    ledger = IdentityLedger.from_events(())
    selected = ledger.identity_not_computed_report(
        owner_name="owner",
        subject="state:selected",
        target_locator=None,
        selection_disposition=SelectionDisposition.SELECTED,
        occupancy_status=OccupancyBindingStatus.NOT_COMPUTED,
        evidence_refs=("selected-state",),
    )
    out_of_scope = ledger.identity_not_computed_report(
        owner_name="owner",
        subject="state:out-of-scope",
        target_locator=None,
        selection_disposition=SelectionDisposition.OUT_OF_SCOPE,
        occupancy_status=OccupancyBindingStatus.NOT_COMPUTED,
        evidence_refs=("selected-state",),
    )

    assert selected.occupancy_status is out_of_scope.occupancy_status
    assert selected.selection_disposition is SelectionDisposition.SELECTED
    assert out_of_scope.selection_disposition is SelectionDisposition.OUT_OF_SCOPE
    assert selected.identity_status is out_of_scope.identity_status
    assert selected.report_root != out_of_scope.report_root

    with pytest.raises(ValueError, match="bound occupancy status"):
        IdentityNotComputedResidual(
            owner_name="owner",
            subject="state:tampered",
            target_locator=None,
            selection_disposition=SelectionDisposition.SELECTED,
            occupancy_status=OccupancyBindingStatus.BOUND,
            evidence_refs=("selected-state",),
        )
    with pytest.raises(ValueError, match="uncomputed or unresolved occupancy"):
        IdentityNotComputedResidual(
            owner_name="owner",
            subject="state:tampered",
            target_locator=None,
            selection_disposition=SelectionDisposition.SELECTED,
            occupancy_status=OccupancyBindingStatus.NOT_COMPUTED,
            occupancy=OccupancyClass.SUBSTANTIVE,
            evidence_refs=("selected-state",),
        )

    residual = selected.residuals[0]
    with pytest.raises(ValueError, match="must not repeat a residual row"):
        IdentityNotComputedReport(
            owner_name=selected.owner_name,
            subject=selected.subject,
            identity_status=selected.identity_status,
            selection_disposition=selected.selection_disposition,
            occupancy_status=selected.occupancy_status,
            residuals=(residual, residual),
            lineage_event_count=selected.lineage_event_count,
            lineage_residual_count=selected.lineage_residual_count,
            evidence_refs=selected.evidence_refs,
        )


@pytest.mark.skipif(
    not resolve_farchive_path("finlex.farchive")[0].exists(),
    reason="data/finlex.farchive not present; skipping FI production-path witness",
)
def test_real_fi_2021_978_to_2022_526_has_no_provision_identity_owner() -> None:
    """The anchored FI operation owner is not a provision identity owner."""

    from lawvm.core.operation_calculus import project_operation_identity
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks

    operations = []
    replay = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2021/978",
            mode="legal_pit",
            as_of="2023-01-02",
            quiet=True,
        ),
        sinks=ReplayXmlSinks(lo_ops_out=operations),
    )
    anchored_operations = tuple(
        operation
        for operation in operations
        if operation.source is not None
        and operation.source.statute_id == "2022/526"
    )

    assert anchored_operations
    assert all(
        operation.source is not None and operation.source.source_anchor is not None
        for operation in anchored_operations
    )
    assert all(
        not project_operation_identity(operation).residuals
        for operation in anchored_operations
    )
    # The real operation path has source/effect/occurrence identity, but no
    # provision entity/incarnation owner.  This witness has no migrations, so
    # migration-residual cardinality alone would incorrectly look complete.
    assert replay.identity_ledger.events == ()
    assert replay.identity_ledger.intrinsic_identity_residuals() == ()

    target = anchored_operations[0].target
    assert isinstance(target, LegalAddress)
    report = replay.identity_ledger.identity_not_computed_report(
        owner_name="lawvm.finland.ReplayProducts",
        subject="fi:2021/978->2022/526@2023-01-02",
        target_locator=target,
        selection_disposition=SelectionDisposition.SELECTED,
        occupancy_status=OccupancyBindingStatus.NOT_COMPUTED,
        evidence_refs=(
            "ReplayProducts.identity_ledger",
            "ReplayProducts.timelines",
            "LegalOperation.source_anchor",
        ),
    )

    assert report.identity_status is IdentityComputationStatus.IDENTITY_NOT_COMPUTED
    assert report.occupancy_status is OccupancyBindingStatus.NOT_COMPUTED
    assert report.selection_disposition is SelectionDisposition.SELECTED
    assert report.lineage_event_count == 0
    assert report.residuals[0].target_locator == target
    assert report.sealed()


def test_crosswalk_is_total_and_supports_split_and_merge() -> None:
    old_a, old_b = _hash("old-a"), _hash("old-b")
    new_a, new_b = _hash("new-a"), _hash("new-b")
    split_crosswalk = IdentityCrosswalk(
        old_schema="legacy.v1",
        new_schema="intrinsic.v2",
        old_population_ids=(old_a,),
        new_population_ids=(new_a, new_b),
        rows=(
            IdentityCrosswalkRow(
                old_id=old_a,
                new_ids=(new_a, new_b),
                equivalence_status=IdentityEquivalenceStatus.SPLIT,
                proof_ids=("proof:split:1",),
            ),
        ),
    )
    merge_crosswalk = IdentityCrosswalk(
        old_schema="legacy.v1",
        new_schema="intrinsic.v2",
        old_population_ids=(old_b, old_a),
        new_population_ids=(new_a,),
        rows=(
            IdentityCrosswalkRow(
                old_id=old_a,
                new_ids=(new_a,),
                equivalence_status=IdentityEquivalenceStatus.MERGED,
                proof_ids=("proof:merge:1",),
            ),
            IdentityCrosswalkRow(
                old_id=old_b,
                new_ids=(new_a,),
                equivalence_status=IdentityEquivalenceStatus.MERGED,
                proof_ids=("proof:merge:1",),
            ),
        ),
    )

    assert split_crosswalk.rows[0].old_id == old_a
    assert split_crosswalk.crosswalk_root == split_crosswalk.recompute_root()
    assert merge_crosswalk.crosswalk_root == merge_crosswalk.recompute_root()
    assert split_crosswalk.replay_authorized is False
    assert merge_crosswalk.replay_authorized is False


def test_crosswalk_rejects_missing_population_rows_and_unowned_new_ids() -> None:
    old_a, old_b = _hash("old-a"), _hash("old-b")
    new_a = _hash("new-a")
    row = IdentityCrosswalkRow(
        old_id=old_a,
        new_ids=(new_a,),
        equivalence_status=IdentityEquivalenceStatus.EQUIVALENT,
    )

    with pytest.raises(IdentityCrosswalkError, match="not total"):
        IdentityCrosswalk(
            old_schema="legacy.v1",
            new_schema="intrinsic.v2",
            old_population_ids=(old_a, old_b),
            new_population_ids=(new_a,),
            rows=(row,),
        )

    with pytest.raises(IdentityCrosswalkError, match="new population is not total"):
        IdentityCrosswalk(
            old_schema="legacy.v1",
            new_schema="intrinsic.v2",
            old_population_ids=(old_a,),
            new_population_ids=(new_a, _hash("new-unowned")),
            rows=(row,),
        )


def test_crosswalk_rejects_non_equivalence_rows_that_claim_new_identity() -> None:
    with pytest.raises(ValueError, match="cannot claim a new identity"):
        IdentityCrosswalkRow(
            old_id=_hash("old"),
            new_ids=(_hash("new"),),
            equivalence_status=IdentityEquivalenceStatus.UNRESOLVED,
        )


def test_address_assignment_rejects_reversed_interval() -> None:
    with pytest.raises(ValueError, match="valid_to must not precede"):
        AddressAssignmentId(
            incarnation=_incarnation(),
            address=LegalAddress(path=(("section", "1"),)),
            valid_from="1902-01-01",
            valid_to="1901-01-01",
            branch_id="enacted",
            assignment_event_id="event:assignment:1",
        )
