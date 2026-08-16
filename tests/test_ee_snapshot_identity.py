"""Bounded snapshot-genesis identity and checker witnesses for Estonia."""

from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
from typing import cast

import pytest

from lawvm.core.ir import LegalAddress
from lawvm.core.provision_identity import (
    AddressAssignmentId,
    CreationAnchorKind,
    IdentityCrosswalk,
    IdentityCrosswalkRow,
    IdentityEquivalenceStatus,
    ProvisionEntityId,
    ProvisionIncarnationId,
)
from lawvm.estonia.fetch import open_rt_archive
from lawvm.estonia.grafter_parse import parse_ee_statute
from lawvm.estonia.replay import (
    build_ee_snapshot_identity_account,
    replay_ee_to_pit,
)
from lawvm.estonia.snapshot_identity import (
    EEIdentityReleaseConclusion,
    EEIdentityReleaseDisposition,
    EESnapshotGenesisPresence,
    EESnapshotIdentityError,
    EESnapshotIdentityStatus,
    EESnapshotOperationRow,
    EESnapshotIdentityRow,
    EESourceInstructionLocator,
    EESnapshotInstructionFanout,
    EESourceNodeLocator,
    check_ee_snapshot_identity_account,
    check_ee_snapshot_identity_release,
    review_ee_snapshot_identity_account,
    verify_ee_snapshot_identity_account,
    verify_ee_snapshot_identity_release,
)
from lawvm.substrate.roots import leaf_hash


def _manual_row() -> EESnapshotIdentityRow:
    manifestation = leaf_hash("test.ee.manifestation", {"id": "base"})
    source_unit = leaf_hash("test.ee.coordinate", {"path": "section:1"})
    revision = leaf_hash("test.ee.revision", {"path": "section:1"})
    occurrence = leaf_hash("test.ee.occurrence", {"text": "A"})
    locator = EESourceNodeLocator(
        manifestation_id=manifestation,
        revision_id=revision,
        source_unit_id=source_unit,
        path=(("section", "1"),),
        node_kind="section",
        occurrence_commitment=occurrence,
    )
    initial = leaf_hash("test.ee.initial", {"base": True})
    presence = EESnapshotGenesisPresence(
        source_node_id=locator.locator_id,
        initial_state_event_id=initial,
        work_id="ee:rt-group:fixture",
        modeled_scope="base_snapshot_nodes_only",
        evidence_refs=("fixture:source",),
    )
    entity = ProvisionEntityId(
        work_id=presence.work_id,
        source_manifestation_id=manifestation,
        source_unit_id=source_unit,
        creation_anchor_id=presence.claim_id,
        creation_anchor_kind=CreationAnchorKind.SNAPSHOT_GENESIS,
        construction_family="ee_snapshot_node_v1",
        semantic_discriminator=occurrence,
    )
    incarnation = ProvisionIncarnationId(
        entity=entity,
        creation_event_id=initial,
        lineage_basis="snapshot_genesis_prior_history_unmodeled",
    )
    assignment = AddressAssignmentId(
        incarnation=incarnation,
        address=LegalAddress(path=(("section", "1"),)),
        valid_from="2025-01-01",
        valid_to="",
        branch_id="actual",
        assignment_event_id=initial,
    )
    return EESnapshotIdentityRow(locator, presence, entity, incarnation, assignment)


def test_snapshot_genesis_is_not_an_original_enactment_claim() -> None:
    row = _manual_row()
    assert row.entity.creation_anchor_kind is CreationAnchorKind.SNAPSHOT_GENESIS
    assert row.entity.creation_anchor_id == row.presence_claim.claim_id
    assert row.entity.replay_authorized is False
    assert row.assignment.replay_authorized is False


def test_address_assignment_can_change_without_rekeying_entity() -> None:
    row = _manual_row()
    moved = replace(
        row.assignment,
        address=LegalAddress(path=(("section", "2"),)),
        assignment_event_id=leaf_hash("test.ee.move", {"to": "2"}),
    )
    assert moved.assignment_id != row.assignment.assignment_id
    assert moved.incarnation.incarnation_id == row.incarnation.incarnation_id
    assert moved.incarnation.entity.entity_id == row.entity.entity_id


def test_address_assignment_is_not_a_projection_identity() -> None:
    row = _manual_row()
    crosswalk = IdentityCrosswalk(
        old_schema="ee_source_locator.v1",
        new_schema="ee_intrinsic_identity.v1",
        old_population_ids=(row.source_node_id,),
        new_population_ids=(row.entity_id,),
        rows=(
            IdentityCrosswalkRow(
                old_id=row.source_node_id,
                new_ids=(row.entity_id,),
                equivalence_status=IdentityEquivalenceStatus.EQUIVALENT,
                proof_ids=(row.presence_claim.claim_id,),
                affected_projection_ids=(),
            ),
        ),
    )

    assert crosswalk.rows[0].affected_projection_ids == ()
    assert row.assignment.assignment_id not in crosswalk.rows[0].affected_projection_ids


def test_identity_locators_reject_noncanonical_hashes() -> None:
    row = _manual_row()
    with pytest.raises(EESnapshotIdentityError, match="canonical sha256"):
        replace(row.source_locator, manifestation_id="sha256:bad")


def test_revival_creates_a_new_incarnation_under_the_same_entity() -> None:
    row = _manual_row()
    closed = replace(row.incarnation, terminal_event_id="event:repeal:fixture")
    revived = ProvisionIncarnationId(
        entity=closed.entity,
        creation_event_id="event:revival:fixture",
        lineage_basis="explicit_revival_after_repeal",
    )

    assert closed.incarnation_id == row.incarnation.incarnation_id
    assert revived.incarnation_id != closed.incarnation_id
    assert revived.entity.entity_id == row.entity.entity_id


def test_publisher_spelling_change_requires_explicit_continuity() -> None:
    row = _manual_row()
    old_locator = replace(row.source_locator, publisher_token="eId:old")
    new_locator = replace(row.source_locator, publisher_token="eId:new")
    assert old_locator.locator_id != new_locator.locator_id

    crosswalk = IdentityCrosswalk(
        old_schema="ee_source_locator.v1",
        new_schema="ee_intrinsic_identity.v1",
        old_population_ids=(old_locator.locator_id,),
        new_population_ids=(row.entity.entity_id,),
        rows=(
            IdentityCrosswalkRow(
                old_id=old_locator.locator_id,
                new_ids=(row.entity.entity_id,),
                equivalence_status=IdentityEquivalenceStatus.EQUIVALENT,
                proof_ids=("proof:explicit-continuity:fixture",),
            ),
        ),
    )
    assert crosswalk.rows[0].new_ids == (row.entity.entity_id,)
    assert crosswalk.crosswalk_root == crosswalk.recompute_root()


def test_same_publisher_id_across_revisions_and_works_does_not_alias() -> None:
    row = _manual_row()
    same_publisher_other_revision = replace(
        row.source_locator,
        manifestation_id=leaf_hash("test.ee.manifestation", {"id": "other"}),
        revision_id=leaf_hash("test.ee.revision", {"id": "other"}),
        source_unit_id=leaf_hash("test.ee.coordinate", {"id": "other"}),
        publisher_token="eId:1",
    )
    assert same_publisher_other_revision.locator_id != row.source_locator.locator_id

    first_entity = row.entity
    other_entity = ProvisionEntityId(
        work_id="ee:rt-group:other",
        source_manifestation_id=same_publisher_other_revision.manifestation_id,
        source_unit_id=same_publisher_other_revision.source_unit_id,
        creation_anchor_id=leaf_hash("test.ee.anchor", {"id": "other"}),
        creation_anchor_kind=CreationAnchorKind.SNAPSHOT_GENESIS,
        construction_family="ee_snapshot_node_v1",
        semantic_discriminator=first_entity.semantic_discriminator,
    )
    assert other_entity.entity_id != first_entity.entity_id


def test_number_reuse_creates_a_new_entity_and_incarnation() -> None:
    first = _manual_row()
    reused = replace(
        first.entity,
        source_unit_id=leaf_hash("test.ee.coordinate", {"path": "section:1:reused"}),
        creation_anchor_id=leaf_hash("test.ee.initial", {"base": "reused"}),
    )
    reused_incarnation = ProvisionIncarnationId(
        entity=reused,
        creation_event_id="event:number-reuse:fixture",
        lineage_basis="no_explicit_continuity",
    )

    assert reused.entity_id != first.entity.entity_id
    assert reused_incarnation.incarnation_id != first.incarnation.incarnation_id


def test_unresolved_crosswalk_row_preserves_an_unbound_identity() -> None:
    old_id = leaf_hash("test.ee.unresolved", {"old": True})
    crosswalk = IdentityCrosswalk(
        old_schema="ee_source_locator.v1",
        new_schema="ee_intrinsic_identity.v1",
        old_population_ids=(old_id,),
        new_population_ids=(),
        rows=(
            IdentityCrosswalkRow(
                old_id=old_id,
                new_ids=(),
                equivalence_status=IdentityEquivalenceStatus.UNRESOLVED,
                proof_ids=("proof:contradictory-identity:fixture",),
            ),
        ),
    )

    assert crosswalk.rows[0].equivalence_status is IdentityEquivalenceStatus.UNRESOLVED
    assert crosswalk.rows[0].new_ids == ()
    assert crosswalk.new_population_ids == ()


def test_operation_fanout_and_unresolved_target_are_typed() -> None:
    locator = EESourceInstructionLocator(
        manifestation_id=leaf_hash("test.ee.manifestation", {"id": "amendment"}),
        revision_id=leaf_hash("test.ee.revision", {"id": "amendment"}),
        source_instruction_id="ee:instruction:fixture",
        byte_span=(0, 4),
        quote_hash=leaf_hash("test.ee.bytes", {"bytes": "amendment"}),
    )
    fanout = EESnapshotInstructionFanout(
        source_instruction_id="ee:instruction:fixture",
        source_locator=locator,
        operation_ids=("op:1", "op:2"),
    )
    row = EESnapshotOperationRow(
        operation_id="op:1",
        sequence=1,
        action="insert",
        target=LegalAddress(path=(("section", "9"),)),
        source_instruction_id=fanout.source_instruction_id,
        fanout_index=0,
        identity_status=EESnapshotIdentityStatus.PRESTATE_UNRESOLVED,
        residual_code="ee_snapshot_target_not_present",
        residual_detail="target is not occupied in snapshot genesis",
    )
    assert fanout.operation_ids == ("op:1", "op:2")
    assert row.entity_id is None
    assert row.replay_authorized is False


def test_identity_accounting_carriers_reject_untyped_or_blank_fields() -> None:
    row = _manual_row()
    with pytest.raises(EESnapshotIdentityError, match="byte_span"):
        EESourceInstructionLocator(
            manifestation_id=row.source_locator.manifestation_id,
            revision_id=row.source_locator.revision_id,
            source_instruction_id="ee:instruction:fixture",
            byte_span=cast(tuple[int, int], (0, "4")),
            quote_hash=row.source_locator.occurrence_commitment,
        )

    locator = EESourceInstructionLocator(
        manifestation_id=row.source_locator.manifestation_id,
        revision_id=row.source_locator.revision_id,
        source_instruction_id="ee:instruction:fixture",
        byte_span=(0, 4),
        quote_hash=row.source_locator.occurrence_commitment,
    )
    fanout = EESnapshotInstructionFanout(
        source_instruction_id=locator.source_instruction_id,
        source_locator=locator,
        operation_ids=("op:1", "op:2"),
    )
    with pytest.raises(EESnapshotIdentityError, match="typed token text"):
        replace(fanout, operation_ids=cast(tuple[str, ...], (1, 2)))

    unresolved = EESnapshotOperationRow(
        operation_id="op:1",
        sequence=1,
        action="insert",
        target=LegalAddress(path=(("section", "9"),)),
        source_instruction_id=fanout.source_instruction_id,
        fanout_index=0,
        identity_status=EESnapshotIdentityStatus.PRESTATE_UNRESOLVED,
        residual_code="ee_snapshot_target_not_present",
        residual_detail="target is not occupied in snapshot genesis",
    )
    with pytest.raises(EESnapshotIdentityError, match="residual_detail"):
        replace(unresolved, residual_detail=" ")

    release_root = leaf_hash("test.ee.release", {"fixture": True})
    release = EEIdentityReleaseConclusion(
        disposition=EEIdentityReleaseDisposition.SERVING,
        pair_id="ee_pair:base:oracle",
        account_id=release_root,
        source_account_root=release_root,
        source_node_root=release_root,
        operation_root=release_root,
        crosswalk_root=release_root,
        fanout_id=release_root,
        residual_count=0,
        unresolved_operation_count=0,
        finding_codes=(),
        reviewer_id="fixture-reviewer",
        protocol_id="fixture-protocol",
        recorded_at="2026-08-16T00:00:00Z",
    )
    with pytest.raises(EESnapshotIdentityError, match="finding_codes"):
        replace(release, finding_codes=(" finding ",))


def _archive_path() -> Path | None:
    candidates = []
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if root:
        candidates.append(Path(root) / "data" / "ee_riigiteataja.farchive")
    candidates.append(
        Path(__file__).resolve().parents[1]
        / "data"
        / "ee_riigiteataja.farchive"
    )
    return next((candidate for candidate in candidates if candidate.exists()), None)


@pytest.mark.slow
@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_pair_builds_total_snapshot_account_and_checker_passes() -> None:
    archive_path = _archive_path()
    assert archive_path is not None
    archive = open_rt_archive(archive_path, readonly=True)
    result = replay_ee_to_pit("112062025015", "2026-01-01", archive, oracle_id="112062025016")
    assert result.error is None
    assert result.pair_plan is not None
    assert result.amendments_applied == ["103062025001"]
    assert len(result.compiled_ops) == 23
    assert result.divergences == []
    base_xml = archive.get("https://www.riigiteataja.ee/akt/112062025015.xml")
    oracle_xml = archive.get("https://www.riigiteataja.ee/akt/112062025016.xml")
    amendment_xml = archive.get("https://www.riigiteataja.ee/akt/103062025001.xml")
    assert isinstance(base_xml, bytes)
    assert isinstance(oracle_xml, bytes)
    assert isinstance(amendment_xml, bytes)
    base = parse_ee_statute(base_xml, "ee/112062025015")
    account = build_ee_snapshot_identity_account(
        pair_plan=result.pair_plan,
        base_xml=base_xml,
        oracle_xml=oracle_xml,
        amendment_xml=amendment_xml,
        base_statute=base,
        compiled_ops=result.compiled_ops,
    )
    assert account.work_id == "ee:rt-group:1056097"
    assert len(account.source_nodes) == 322
    assert len(account.operation_rows) == 23
    assert account.identity_crosswalk.old_population_ids
    assert len(account.identity_crosswalk.old_population_ids) == len(account.source_nodes)
    assert all(
        not row.affected_projection_ids for row in account.identity_crosswalk.rows
    )
    assert all(
        row.assignment.assignment_id
        for row in account.source_nodes
    )
    assert account.instruction_fanout.operation_ids == tuple(sorted(row.operation_id for row in account.operation_rows))
    assert account.source_release.disposition.value == "serving"
    assert account.source_release.rule_id == "ee_source_exact_pair_release.v1"
    assert account.source_release.binding_residual_count == 0
    assert account.source_release.use_residual_count == 0
    assert account.replay_authorized is False
    assert account.authorizes_mutation is False
    assert check_ee_snapshot_identity_account(account, base, result.compiled_ops) == ()

    release = review_ee_snapshot_identity_account(account, base, result.compiled_ops)
    assert release.disposition is EEIdentityReleaseDisposition.SERVING
    assert release.account_id == account.account_id
    assert release.unresolved_operation_count == sum(
        row.identity_status is EESnapshotIdentityStatus.PRESTATE_UNRESOLVED
        for row in account.operation_rows
    )
    assert release.prior_history_status.value == "unmodeled"
    assert release.original_enactment_claim is False
    assert release.cross_snapshot_continuity is False
    assert release.public_identity_schema is False
    assert release.legacy_fallbacks_disabled is True
    assert release.replay_authorized is False
    assert release.authorizes_mutation is False
    assert check_ee_snapshot_identity_release(account, base, result.compiled_ops, release) == ()
    verify_ee_snapshot_identity_release(account, base, result.compiled_ops, release)

    forged_release = replace(
        release,
        account_id=leaf_hash("test.ee.forged-release", {"account": account.account_id}),
    )
    forged_release_residuals = check_ee_snapshot_identity_release(
        account,
        base,
        result.compiled_ops,
        forged_release,
    )
    assert any(item.code == "identity_release_account_mismatch" for item in forged_release_residuals)

    release_tamper = replace(
        account.source_release,
        identity_residual_count=account.source_release.identity_residual_count + 1,
    )
    assert replace(account, source_release=release_tamper).account_id != account.account_id


@pytest.mark.slow
@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_checker_catches_tampered_identity_and_fanout() -> None:
    archive_path = _archive_path()
    assert archive_path is not None
    archive = open_rt_archive(archive_path, readonly=True)
    result = replay_ee_to_pit("112062025015", "2026-01-01", archive, oracle_id="112062025016")
    assert result.pair_plan is not None and result.oracle_id == "112062025016"
    base_xml = archive.get("https://www.riigiteataja.ee/akt/112062025015.xml")
    oracle_xml = archive.get("https://www.riigiteataja.ee/akt/112062025016.xml")
    amendment_xml = archive.get("https://www.riigiteataja.ee/akt/103062025001.xml")
    assert isinstance(base_xml, bytes) and isinstance(oracle_xml, bytes) and isinstance(amendment_xml, bytes)
    base = parse_ee_statute(base_xml, "ee/112062025015")
    account = build_ee_snapshot_identity_account(pair_plan=result.pair_plan, base_xml=base_xml, oracle_xml=oracle_xml, amendment_xml=amendment_xml, base_statute=base, compiled_ops=result.compiled_ops)
    original_entity = account.source_nodes[0].entity
    altered_entity = replace(original_entity, semantic_discriminator=leaf_hash("test.ee.tamper", {"node": 0}))
    altered_row = account.source_nodes[0]
    object.__setattr__(altered_row, "entity", altered_entity)
    altered_account = replace(account, source_nodes=(altered_row, *account.source_nodes[1:]))
    residuals = check_ee_snapshot_identity_account(altered_account, base, result.compiled_ops)
    assert any(item.code == "snapshot_identity_mismatch" for item in residuals)
    with pytest.raises(EESnapshotIdentityError, match="mismatch"):
        verify_ee_snapshot_identity_account(altered_account, base, result.compiled_ops)
    object.__setattr__(altered_row, "entity", original_entity)
    shortened = replace(account.instruction_fanout, operation_ids=account.instruction_fanout.operation_ids[:-1])
    original_fanout = account.instruction_fanout
    object.__setattr__(account, "instruction_fanout", shortened)
    fanout_residuals = check_ee_snapshot_identity_account(account, base, result.compiled_ops)
    assert any(item.code == "instruction_fanout_incomplete" for item in fanout_residuals)
    object.__setattr__(account, "instruction_fanout", original_fanout)

    bad_locator = replace(
        original_fanout.source_locator,
        quote_hash=leaf_hash("test.ee.tamper", {"instruction": "quote"}),
    )
    bad_locator_account = replace(
        account,
        instruction_fanout=replace(original_fanout, source_locator=bad_locator),
    )
    locator_residuals = check_ee_snapshot_identity_account(
        bad_locator_account,
        base,
        result.compiled_ops,
    )
    assert any(item.code == "instruction_locator_mismatch" for item in locator_residuals)

    unresolved_snapshot_row = replace(
        account.source_nodes[0],
        identity_status=EESnapshotIdentityStatus.PRESTATE_UNRESOLVED,
    )
    status_account = replace(
        account,
        source_nodes=(unresolved_snapshot_row, *account.source_nodes[1:]),
    )
    status_residuals = check_ee_snapshot_identity_account(
        status_account,
        base,
        result.compiled_ops,
    )
    assert any(item.code == "snapshot_identity_status_mismatch" for item in status_residuals)

    status_release_residuals = check_ee_snapshot_identity_release(
        status_account,
        base,
        result.compiled_ops,
        review_ee_snapshot_identity_account(status_account, base, result.compiled_ops),
    )
    assert any(item.code == "snapshot_identity_status_mismatch" for item in status_release_residuals)
    blocked_release = review_ee_snapshot_identity_account(
        status_account,
        base,
        result.compiled_ops,
    )
    assert blocked_release.disposition is EEIdentityReleaseDisposition.BLOCKED
    assert blocked_release.residual_count > 0
    with pytest.raises(EESnapshotIdentityError, match="snapshot_identity_status_mismatch"):
        verify_ee_snapshot_identity_release(
            status_account,
            base,
            result.compiled_ops,
            blocked_release,
        )

    missing_binding_account = replace(account, source_bindings=account.source_bindings[:-1])
    binding_residuals = check_ee_snapshot_identity_account(
        missing_binding_account,
        base,
        result.compiled_ops,
    )
    assert any(item.code == "source_binding_population_mismatch" for item in binding_residuals)

    missing_use_account = replace(
        account,
        source_use_declarations=account.source_use_declarations[:-1],
        source_use_assessments=account.source_use_assessments[:-1],
        source_use_occurrences=account.source_use_occurrences[:-1],
    )
    use_residuals = check_ee_snapshot_identity_account(
        missing_use_account,
        base,
        result.compiled_ops,
    )
    assert any(item.code == "source_use_population_mismatch" for item in use_residuals)
