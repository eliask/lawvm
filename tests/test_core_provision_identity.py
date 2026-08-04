"""Witnesses for the observation-only intrinsic identity waist."""

from __future__ import annotations

import hashlib

import pytest

from lawvm.core.identity_ledger import IdentityLedger
from lawvm.core.ir import LegalAddress
from lawvm.core.provenance import MigrationEvent
from lawvm.core.provision_identity import (
    AddressAssignmentId,
    IdentityCrosswalk,
    IdentityCrosswalkError,
    IdentityCrosswalkRow,
    IdentityEquivalenceStatus,
    IntrinsicIdentityResidual,
    ProvisionEntityId,
    ProvisionIncarnationId,
    ProvisionVersionId,
)


def _hash(seed: str) -> str:
    return "sha256:" + hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _entity(*, source_unit_id: str = "unit:1") -> ProvisionEntityId:
    return ProvisionEntityId(
        work_id="fi:act:1/1900",
        source_manifestation_id="manifest:base",
        source_unit_id=source_unit_id,
        creation_claim_id="claim:create:1",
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
    residuals = ledger.intrinsic_identity_residuals
    assert len(residuals) == 1
    assert isinstance(residuals[0], IntrinsicIdentityResidual)
    assert residuals[0].event_id == event.event_id
    assert residuals[0].replay_authorized is False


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
