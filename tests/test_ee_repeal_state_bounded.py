"""Synthetic production-path witnesses for the bounded EE repeal pilot."""

from dataclasses import replace
import os
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.provenance import MigrationEvent
from lawvm.core.provision_identity import (
    AddressAssignmentId,
    CreationAnchorKind,
    ProvisionEntityId,
    ProvisionIncarnationId,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.estonia.ee_instruction_waist import (
    EETextReplaceMode,
    EETextRewrite,
    EETextRewriteWitness,
)
from lawvm.estonia.repeal_state_pilot import (
    EERepealDisposition,
    EERepealPilotError,
    EERepealPilotReleaseDisposition,
    EERepealResidualCode,
    EEPresenceWitness,
    EEPrestateMigrationWitness,
    build_ee_repeal_state_pilot,
    build_ee_repeal_state_pilot_from_account,
    check_ee_repeal_state_pilot,
    review_ee_repeal_state_pilot_from_account,
    review_ee_repeal_state_pilot,
    verify_ee_repeal_state_pilot,
)
from lawvm.estonia.snapshot_identity import (
    EESnapshotGenesisPresence,
    EESnapshotIdentityRow,
    EESnapshotIdentityStatus,
    EESnapshotOperationRow,
    EESourceNodeLocator,
)
from lawvm.estonia.fetch import open_rt_archive
from lawvm.estonia.grafter_parse import parse_ee_statute
from lawvm.estonia.replay import (
    build_ee_snapshot_identity_account,
    replay_ee_to_pit,
)
from lawvm.substrate.roots import leaf_hash

SOURCE_ROOT = leaf_hash("test.ee.repeal.source", {"fixture": True})
CROSSWALK_ROOT = leaf_hash("test.ee.repeal.crosswalk", {"fixture": True})
FANOUT_ID = leaf_hash("test.ee.repeal.fanout", {"fixture": True})


_EE_ARCHIVE = resolve_farchive_path("ee_riigiteataja.farchive", explicit_env="LAWVM_EE_FARCHIVE_DB")[0]


def _archive_path() -> Path | None:
    candidates: list[Path] = []
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if root:
        candidates.append(Path(root) / "data" / "ee_riigiteataja.farchive")
    candidates.append(_EE_ARCHIVE)
    return next((candidate for candidate in candidates if candidate.exists()), None)


def _row(path: tuple[tuple[str, str], ...], index: int) -> EESnapshotIdentityRow:
    manifestation = leaf_hash("test.ee.manifestation", {"index": index})
    source_unit = leaf_hash("test.ee.source_unit", {"path": path, "index": index})
    revision = leaf_hash("test.ee.revision", {"path": path, "index": index})
    occurrence = leaf_hash("test.ee.occurrence", {"path": path, "index": index})
    locator = EESourceNodeLocator(
        manifestation_id=manifestation,
        revision_id=revision,
        source_unit_id=source_unit,
        path=path,
        node_kind=path[-1][0],
        occurrence_commitment=occurrence,
    )
    initial_event = leaf_hash("test.ee.initial", {"fixture": True})
    presence = EESnapshotGenesisPresence(
        source_node_id=locator.locator_id,
        initial_state_event_id=initial_event,
        work_id="ee:rt-group:pilot",
        modeled_scope="base_snapshot_nodes_only",
        evidence_refs=(f"fixture:path:{path}",),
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
        creation_event_id=initial_event,
        lineage_basis="snapshot_genesis_prior_history_unmodeled",
    )
    assignment = AddressAssignmentId(
        incarnation=incarnation,
        address=LegalAddress(path=path),
        valid_from="2025-01-01",
        valid_to="",
        branch_id="actual",
        assignment_event_id=initial_event,
    )
    return EESnapshotIdentityRow(
        source_locator=locator,
        presence_claim=presence,
        entity=entity,
        incarnation=incarnation,
        assignment=assignment,
        identity_status=EESnapshotIdentityStatus.BOUND,
    )


def _operation(
    op_id: str,
    sequence: int,
    target: LegalAddress,
    *,
    action: StructuralAction = StructuralAction.REPEAL,
    raw_text: str = "",
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=action,
        target=target,
        source=OperationSource(statute_id="103062025001", effective="2025-06-01"),
        raw_text=raw_text,
    )


def _operation_row(operation: LegalOperation, row: EESnapshotIdentityRow, index: int) -> EESnapshotOperationRow:
    return EESnapshotOperationRow(
        operation_id=operation.op_id,
        sequence=operation.sequence,
        action=operation.action.value,
        target=operation.target,
        source_instruction_id="ee:instruction:pilot",
        fanout_index=index,
        identity_status=EESnapshotIdentityStatus.BOUND,
        entity_id=row.entity_id,
        incarnation_id=row.incarnation.incarnation_id,
        assignment_id=row.assignment.assignment_id,
    )


def _run(
    body: IRNode,
    operations: tuple[LegalOperation, ...],
    rows: tuple[EESnapshotIdentityRow, ...],
    operation_rows: tuple[EESnapshotOperationRow, ...],
    migration_witnesses: tuple[EEPrestateMigrationWitness, ...] = (),
):
    statute = IRStatute(statute_id="ee/pilot-base", title="Pilot", body=body)
    return build_ee_repeal_state_pilot(
        base_statute=statute,
        compiled_ops=operations,
        source_nodes=rows,
        operation_rows=operation_rows,
        source_evidence_root=SOURCE_ROOT,
        crosswalk_root=CROSSWALK_ROOT,
        fanout_id=FANOUT_ID,
        migration_witnesses=migration_witnesses,
    ), statute


def test_singleton_repeal_seals_state_and_operation_roots() -> None:
    target = LegalAddress(path=(("section", "5"),))
    operation = _operation("op:5", 1, target)
    row = _row(target.path, 1)
    pilot, statute = _run(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="Live"),),
        ),
        (operation,),
        (row,),
        (_operation_row(operation, row, 0),),
    )

    assert pilot.residuals == ()
    assert pilot.bindings[0].disposition is EERepealDisposition.APPLIED
    assert pilot.bindings[0].presence_witness is EEPresenceWitness.SUBSTANTIVE
    assert pilot.bindings[0].occupancy_after.value == "tombstone"
    assert pilot.after.body.children[0].attrs["kehtetu"] is True
    assert pilot.after.body.children[0].text == ""
    assert pilot.before.state_root != pilot.after.state_root
    assert pilot.before.structural_root != pilot.after.structural_root
    assert pilot.receipts[0].before_state_root == pilot.before.state_root
    assert pilot.receipts[0].after_state_root == pilot.after.state_root
    assert check_ee_repeal_state_pilot(
        pilot,
        base_statute=statute,
        compiled_ops=(operation,),
        source_nodes=(row,),
        operation_rows=(_operation_row(operation, row, 0),),
        source_evidence_root=SOURCE_ROOT,
        crosswalk_root=CROSSWALK_ROOT,
        fanout_id=FANOUT_ID,
    ) == ()
    verify_ee_repeal_state_pilot(
        pilot,
        base_statute=statute,
        compiled_ops=(operation,),
        source_nodes=(row,),
        operation_rows=(_operation_row(operation, row, 0),),
        source_evidence_root=SOURCE_ROOT,
        crosswalk_root=CROSSWALK_ROOT,
        fanout_id=FANOUT_ID,
    )
    release = review_ee_repeal_state_pilot(
        pilot,
        base_statute=statute,
        compiled_ops=(operation,),
        source_nodes=(row,),
        operation_rows=(_operation_row(operation, row, 0),),
        source_evidence_root=SOURCE_ROOT,
        crosswalk_root=CROSSWALK_ROOT,
        fanout_id=FANOUT_ID,
    )
    assert release.disposition is EERepealPilotReleaseDisposition.SERVING
    assert release.state_release_id.startswith("sha256:")
    assert release.operation_release_id.startswith("sha256:")
    assert release.original_enactment_claim is False
    assert release.cross_snapshot_continuity is False
    assert release.public_identity_schema is False
    assert release.replay_authorized is False


def test_idempotent_tombstone_is_accounted_without_state_change() -> None:
    target = LegalAddress(path=(("section", "5"),))
    operation = _operation("op:5", 1, target)
    row = _row(target.path, 1)
    pilot, statute = _run(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5", attrs={"kehtetu": True}),),
        ),
        (operation,),
        (row,),
        (_operation_row(operation, row, 0),),
    )
    assert pilot.residuals == ()
    assert pilot.bindings[0].disposition is EERepealDisposition.IDEMPOTENT
    assert pilot.bindings[0].presence_witness is EEPresenceWitness.TOMBSTONE
    assert pilot.before.state_root == pilot.after.state_root
    assert pilot.receipts[0].mutation_paths == ()


def test_renumbered_prestate_assignment_changes_without_rekeying_incarnation() -> None:
    """A moved/renumbered prestate binds the new assignment, not a new entity."""

    target = LegalAddress(path=(("section", "8"),))
    operation = _operation("op:8", 1, target)
    row = _row(target.path, 8)
    witness = EEPrestateMigrationWitness(
        event=MigrationEvent(
            event_id="ee:renumber:7-to-8",
            kind="renumber",
            from_address=LegalAddress(path=(("section", "7"),)),
            to_address=target,
            effective="2025-06-01",
            source_statute="103062025001",
        ),
        entity_id=row.entity_id,
        incarnation_id=row.incarnation.incarnation_id,
    )
    pilot, _ = _run(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="8", text="renumbered live"),),
        ),
        (operation,),
        (row,),
        (_operation_row(operation, row, 0),),
        (witness,),
    )
    assert pilot.residuals == ()
    assert pilot.bindings[0].assignment_id == row.assignment.assignment_id
    assert pilot.bindings[0].entity_id == row.entity_id
    assert pilot.bindings[0].incarnation_id == row.incarnation.incarnation_id
    assert pilot.migration_witnesses == (witness,)


def test_unbound_migration_destination_remains_a_typed_residual() -> None:
    target = LegalAddress(path=(("section", "8"),))
    operation = _operation("op:8", 1, target)
    row = _row(target.path, 8)
    witness = EEPrestateMigrationWitness(
        event=MigrationEvent(
            event_id="ee:renumber:7-to-9",
            kind="renumber",
            from_address=LegalAddress(path=(("section", "7"),)),
            to_address=LegalAddress(path=(("section", "9"),)),
            effective="2025-06-01",
            source_statute="103062025001",
        ),
        entity_id=row.entity_id,
        incarnation_id=row.incarnation.incarnation_id,
    )
    pilot, statute = _run(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="8", text="live"),),
        ),
        (operation,),
        (row,),
        (_operation_row(operation, row, 0),),
        (witness,),
    )
    assert pilot.bindings[0].disposition is EERepealDisposition.APPLIED
    assert pilot.residuals[0].code is EERepealResidualCode.MIGRATION_WITNESS_UNBOUND
    release = review_ee_repeal_state_pilot(
        pilot,
        base_statute=statute,
        compiled_ops=(operation,),
        source_nodes=(row,),
        operation_rows=(_operation_row(operation, row, 0),),
        source_evidence_root=SOURCE_ROOT,
        crosswalk_root=CROSSWALK_ROOT,
        fanout_id=FANOUT_ID,
        migration_witnesses=(witness,),
    )
    assert release.disposition is EERepealPilotReleaseDisposition.BLOCKED
    assert release.residual_count == 1


@pytest.mark.parametrize(
    ("attrs", "witness"),
    [
        ({"lawvm_transition_scaffold": True}, EEPresenceWitness.TRANSITION_SCAFFOLD),
        ({"publisher_stub": True}, EEPresenceWitness.PUBLISHER_STUB),
    ],
)
def test_scaffold_and_publisher_stub_are_not_repealable_occupancy(
    attrs: dict[str, bool], witness: EEPresenceWitness
) -> None:
    target = LegalAddress(path=(("section", "5"),))
    operation = _operation("op:5", 1, target)
    row = _row(target.path, 1)
    pilot, _statute = _run(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5", attrs=attrs),),
        ),
        (operation,),
        (row,),
        (_operation_row(operation, row, 0),),
    )
    assert pilot.bindings[0].presence_witness is witness
    assert pilot.bindings[0].disposition is EERepealDisposition.BLOCKED
    assert pilot.residuals[0].code is EERepealResidualCode.OCCUPANCY_TRANSITION_BLOCKED
    assert pilot.before.state_root == pilot.after.state_root


def test_absent_and_duplicate_targets_remain_typed_residuals() -> None:
    absent_target = LegalAddress(path=(("section", "9"),))
    absent_op = _operation("op:9", 1, absent_target)
    absent_row = _row(absent_target.path, 9)
    absent_pilot, absent_statute = _run(
        IRNode(kind=IRNodeKind.BODY, children=()),
        (absent_op,),
        (absent_row,),
        (_operation_row(absent_op, absent_row, 0),),
    )
    assert absent_pilot.bindings[0].presence_witness is EEPresenceWitness.ABSENT
    assert absent_pilot.residuals[0].code is EERepealResidualCode.TARGET_ABSENT
    assert absent_pilot.after.state_root == absent_pilot.before.state_root
    assert absent_statute.body.children == ()
    absent_release = review_ee_repeal_state_pilot(
        absent_pilot,
        base_statute=absent_statute,
        compiled_ops=(absent_op,),
        source_nodes=(absent_row,),
        operation_rows=(_operation_row(absent_op, absent_row, 0),),
        source_evidence_root=SOURCE_ROOT,
        crosswalk_root=CROSSWALK_ROOT,
        fanout_id=FANOUT_ID,
    )
    assert absent_release.disposition is EERepealPilotReleaseDisposition.BLOCKED
    assert absent_release.residual_count == 1

    duplicate_target = LegalAddress(path=(("section", "4"),))
    duplicate_op = _operation("op:4", 1, duplicate_target)
    duplicate_row = EESnapshotOperationRow(
        operation_id=duplicate_op.op_id,
        sequence=duplicate_op.sequence,
        action=duplicate_op.action.value,
        target=duplicate_op.target,
        source_instruction_id="ee:instruction:pilot",
        fanout_index=0,
        identity_status=EESnapshotIdentityStatus.PRESTATE_UNRESOLVED,
        residual_code="duplicate_label_target",
        residual_detail="two live section 4 nodes require an ordinal before repeal",
    )
    duplicate_pilot, _ = _run(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="4", text="first"),
                IRNode(kind=IRNodeKind.SECTION, label="4", text="second"),
            ),
        ),
        (duplicate_op,),
        (),
        (duplicate_row,),
    )
    assert duplicate_pilot.bindings[0].cardinality == 2
    assert duplicate_pilot.bindings[0].selected is None
    assert duplicate_pilot.bindings[0].presence_witness is EEPresenceWitness.SUBSTANTIVE
    assert duplicate_pilot.residuals[0].code is EERepealResidualCode.TARGET_AMBIGUOUS


def test_fanout_is_legal_and_raw_text_cannot_redirect_typed_targets() -> None:
    first_target = LegalAddress(path=(("section", "1"),))
    second_target = LegalAddress(path=(("section", "2"),))
    first_op = _operation("op:1", 1, first_target, raw_text="repeal section 2")
    second_op = _operation("op:2", 2, second_target, raw_text="repeal section 1")
    first_row = _row(first_target.path, 1)
    second_row = _row(second_target.path, 2)
    pilot, _ = _run(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="one"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="two"),
            ),
        ),
        (first_op, second_op),
        (first_row, second_row),
        (_operation_row(first_op, first_row, 0), _operation_row(second_op, second_row, 1)),
    )
    assert pilot.residuals == ()
    assert [item.disposition for item in pilot.bindings] == [
        EERepealDisposition.APPLIED,
        EERepealDisposition.APPLIED,
    ]
    assert [child.attrs.get("kehtetu") for child in pilot.after.body.children] == [True, True]
    assert pilot.occurrences[0].source_instruction_id == pilot.occurrences[1].source_instruction_id


def test_operation_action_outside_pilot_is_preserved_as_residual() -> None:
    target = LegalAddress(path=(("section", "5"),))
    operation = _operation("op:5", 1, target, action=StructuralAction.REPLACE)
    row = _row(target.path, 1)
    pilot, _ = _run(
        IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="live"),)),
        (operation,),
        (row,),
        (_operation_row(operation, row, 0),),
    )
    assert pilot.bindings[0].disposition is EERepealDisposition.UNSUPPORTED
    assert pilot.residuals[0].code is EERepealResidualCode.ACTION_OUT_OF_SCOPE
    assert pilot.before.state_root == pilot.after.state_root


def test_typed_ee_payload_witness_has_attrs_complete_operation_root() -> None:
    target = LegalAddress(path=(("section", "5"),))
    operation = LegalOperation(
        op_id="op:text-patch",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=target,
        source=OperationSource(statute_id="103062025001", effective="2025-06-01"),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text="new",
            attrs={
                "old_text": "old",
                "rewrite_mode": "replace",
                "rewrite_witness": EETextRewriteWitness(
                    source_text="replace old with new",
                    rewrite=EETextRewrite(
                        old_surface="old",
                        new_surface="new",
                        mode=EETextReplaceMode.replace,
                    ),
                ),
            },
        ),
    )
    row = _row(target.path, 1)
    pilot, _ = _run(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="old"),),
        ),
        (operation,),
        (row,),
        (_operation_row(operation, row, 0),),
    )
    assert pilot.bindings[0].disposition is EERepealDisposition.UNSUPPORTED
    assert pilot.residuals[0].code is EERepealResidualCode.ACTION_OUT_OF_SCOPE
    assert pilot.occurrences[0].payload_root.startswith("sha256:")


def test_checker_detects_perturbed_root_or_receipt() -> None:
    target = LegalAddress(path=(("section", "5"),))
    operation = _operation("op:5", 1, target)
    row = _row(target.path, 1)
    pilot, statute = _run(
        IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="live"),)),
        (operation,),
        (row,),
        (_operation_row(operation, row, 0),),
    )
    forged = replace(pilot, source_evidence_root=leaf_hash("test.forged", {"root": True}))
    residuals = check_ee_repeal_state_pilot(
        forged,
        base_statute=statute,
        compiled_ops=(operation,),
        source_nodes=(row,),
        operation_rows=(_operation_row(operation, row, 0),),
        source_evidence_root=SOURCE_ROOT,
        crosswalk_root=CROSSWALK_ROOT,
        fanout_id=FANOUT_ID,
    )
    assert any(item.code is EERepealResidualCode.RELEASE_ROOT_MISMATCH for item in residuals)
    with pytest.raises(EERepealPilotError):
        verify_ee_repeal_state_pilot(
            forged,
            base_statute=statute,
            compiled_ops=(operation,),
            source_nodes=(row,),
            operation_rows=(_operation_row(operation, row, 0),),
            source_evidence_root=SOURCE_ROOT,
            crosswalk_root=CROSSWALK_ROOT,
            fanout_id=FANOUT_ID,
        )


@pytest.mark.slow
@pytest.mark.skipif(_archive_path() is None, reason="EE archive unavailable")
def test_real_pair_routes_through_checked_identity_account_and_releases_both_roots() -> None:
    archive_path = _archive_path()
    assert archive_path is not None
    archive = open_rt_archive(archive_path, readonly=True)
    result = replay_ee_to_pit("112062025015", "2026-01-01", archive, oracle_id="112062025016")
    assert result.error is None
    assert result.pair_plan is not None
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
    operation_rows_by_id = {row.operation_id: row for row in account.operation_rows}
    selected_repeals = tuple(
        operation
        for operation in result.compiled_ops
        if operation.action is StructuralAction.REPEAL
        and operation_rows_by_id[operation.op_id].identity_status is EESnapshotIdentityStatus.BOUND
    )
    assert selected_repeals
    pilot = build_ee_repeal_state_pilot_from_account(
        account=account,
        base_statute=base,
        compiled_ops=selected_repeals,
        account_compiled_ops=result.compiled_ops,
    )
    assert len(pilot.occurrences) == len(selected_repeals)
    release = review_ee_repeal_state_pilot_from_account(
        pilot,
        account=account,
        base_statute=base,
        compiled_ops=selected_repeals,
        account_compiled_ops=result.compiled_ops,
    )
    assert release.disposition is EERepealPilotReleaseDisposition.SERVING
    assert release.residual_count == 0
    assert release.operation_count == len(selected_repeals)
    assert release.state_release_id.startswith("sha256:")
    assert release.operation_release_id.startswith("sha256:")
