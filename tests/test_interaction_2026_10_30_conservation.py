"""Dimension 05 conservation receipts for the 2026-10-30 interaction review.

Each case drives the production function that owns the lane: the apply seam,
the observed-write audit, migration rekey, the residual-ledger sweep, canonical
op aggregation, and UK effect accounting.
"""

from dataclasses import replace
from typing import cast

from lawvm.core.apply_seam import ApplyProfile, MaterializeResult, apply_op
from lawvm.core.filter_result import RejectedItem
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
    ProvisionVersion,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.mutation_boundary import diff_ir_paths_identity_pruned
from lawvm.core.observed_write_audit import ObservedWriteAudit, build_observed_write_audit
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import MigrationEvent
from lawvm.core.receipt_totality import ReceiptLedgerEntry, check_receipt_totality
from lawvm.core.replay_conservation import EffectDisposition
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.stage_residual_monotonicity import sweep_stage_residual_ledger
from lawvm.core.stage_result import StageResult
from lawvm.core.timeline_lineage import (
    MigrationRekeySkip,
    RekeyedTimelines,
    rekey_timelines_with_migration_events,
)
from lawvm.finland.ops import ResolvedOp
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.replay_products import (
    _rekey_timelines_with_migration_events,
    aggregate_canonical_op_stage,
)
from lawvm.uk_legislation.effect_accounting import build_uk_effect_accounting
from lawvm.uk_legislation.effects import UKEffectRecord


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=children)


def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _profile(materializer) -> ApplyProfile[IRNode]:
    return ApplyProfile(
        jurisdiction="conservation-fixture",
        materializer=materializer,
        boundary_mode="off",
        emit_receipts=True,
        renumber_migration_rule_ids=("section_relabel_renumber",),
    )


def test_apply_seam_receipt_footprint_is_the_observed_diff() -> None:
    before = _body(_section("1", "old"))

    def _insert(state: IRNode, operation: LegalOperation) -> MaterializeResult[IRNode]:
        assert operation.payload is not None
        return MaterializeResult(
            new_state=replace(state, children=(*state.children, operation.payload)),
        )

    inserted = apply_op(
        before,
        LegalOperation(
            op_id="insert-2",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "2"),)),
            payload=_section("2", "new"),
        ),
        provenance=None,
        profile=_profile(_insert),
    )
    assert inserted.applied is True
    assert inserted.write_receipt is not None
    assert inserted.new_state is not None
    observed = tuple(dict.fromkeys(diff_ir_paths_identity_pruned(before, inserted.new_state)))
    assert observed == ((),)
    assert inserted.write_receipt.created_paths == observed
    assert inserted.write_receipt.declared_footprint() == observed
    assert inserted.invariant_account.receipt_totality_status == "proved"

    def _renumber(state: IRNode, _operation: LegalOperation) -> MaterializeResult[IRNode]:
        return MaterializeResult(
            new_state=replace(state, children=(replace(state.children[0], label="2"),)),
        )

    renumbered = apply_op(
        before,
        LegalOperation(
            op_id="renumber-1",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "1"),)),
            destination=LegalAddress(path=(("section", "2"),)),
        ),
        provenance=None,
        profile=_profile(_renumber),
    )
    assert renumbered.applied is True
    assert renumbered.write_receipt is not None
    assert renumbered.new_state is not None
    renumber_observed = tuple(
        dict.fromkeys(diff_ir_paths_identity_pruned(before, renumbered.new_state))
    )
    assert renumbered.write_receipt.declared_footprint() == renumber_observed
    assert renumbered.write_receipt.renumbered_paths == ()
    assert renumbered.write_receipt.migration_rule_ids == ("section_relabel_renumber",)
    assert renumbered.write_receipt.pre_hashes
    assert renumbered.invariant_account.receipt_totality_status == "proved"


def test_receipt_totality_rejects_a_footprint_that_is_not_the_observed_diff() -> None:
    receipt = WriteReceipt(
        op_id="insert-2",
        helper="test",
        action="insert",
        bound_target_path=(("section", "2"),),
        landed_primary_path=(("section", "2"),),
        created_paths=((("section", "2"),),),
    )
    mismatched = check_receipt_totality(
        (
            ReceiptLedgerEntry(
                op_id="insert-2",
                landed=True,
                receipt=receipt,
                observed_changed_paths=((),),
            ),
        ),
        receipts_expected=True,
        mode="block",
    )
    assert mismatched.is_total() is True
    assert mismatched.footprint_verified is False
    assert mismatched.account_violated() is True
    assert mismatched.footprint_mismatch_op_ids == ("insert-2",)
    assert mismatched.findings[0].detail["arm"] == "footprint_mismatch"

    matched = check_receipt_totality(
        (
            ReceiptLedgerEntry(
                op_id="insert-2",
                landed=True,
                receipt=replace(receipt, created_paths=((),)),
                observed_changed_paths=((),),
            ),
        ),
        receipts_expected=True,
        mode="block",
    )
    assert matched.is_total() is True
    assert matched.footprint_verified is True
    assert matched.footprint_mismatch_op_ids == ()


def test_qualified_audit_requires_exact_declared_paths() -> None:
    before = _body(_section("1", "same"))
    after = _body(_section("2", "same"))
    receipt = WriteReceipt(
        op_id="renumber-1",
        helper="test",
        action="renumber",
        bound_target_path=(("section", "1"),),
        landed_primary_path=(("section", "2"),),
        renumbered_paths=(((("section", "1"),), (("section", "2"),)),),
        migration_rule_ids=("section_relabel_renumber",),
    )
    audit = build_observed_write_audit(before, after, receipt)
    assert audit.audit_status == "violation"
    assert audit.undeclared_paths == ((),)
    assert audit.unobserved_declared_paths == (
        (("section", "1"),),
        (("section", "2"),),
    )
    assert audit.matched_rule_ids == ()

    exact = build_observed_write_audit(
        before,
        after,
        replace(receipt, renumbered_paths=(), replaced_paths=((),)),
    )
    assert exact.audit_status == "clean"
    assert exact.matched_rule_ids == ()

    try:
        ObservedWriteAudit(
            op_id="prefix",
            observed_changed_paths=((),),
            receipt_declared_paths=((("section", "1"),),),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="qualified",
            matched_rule_ids=("section_relabel_renumber",),
        )
    except ValueError as exc:
        assert "paths to match" in str(exc)
    else:
        raise AssertionError("qualified prefix audit was accepted")

    equal = ObservedWriteAudit(
        op_id="equal",
        observed_changed_paths=((),),
        receipt_declared_paths=((),),
        undeclared_paths=(),
        unobserved_declared_paths=(),
        audit_status="qualified",
        matched_rule_ids=("section_relabel_renumber",),
    )
    assert equal.audit_status == "qualified"


def _version(
    effective: str,
    *,
    text: str | None,
    content_hash: str,
    label: str,
) -> ProvisionVersion:
    return ProvisionVersion(
        effective=effective,
        enacted=effective,
        content=None if text is None else IRNode(
            kind=IRNodeKind.SECTION,
            label=label,
            text=text,
        ),
        content_hash=content_hash,
    )


def test_migration_rekey_returns_skipped_timelines_and_versions() -> None:
    section_1 = LegalAddress(path=(("section", "1"),))
    section_2 = LegalAddress(path=(("section", "2"),))
    chapter_source = LegalAddress(path=(("chapter", "1"), ("section", "5")))
    chapter_dest = LegalAddress(path=(("chapter", "2"), ("section", "5")))
    duplicate_node = IRNode(kind=IRNodeKind.SECTION, label="5", text="same")
    duplicate_hash = irnode_content_hash(duplicate_node)
    timelines = {
        section_1: ProvisionTimeline(
            address=section_1,
            versions=(_version("2000-01-01", text="moved", content_hash="moved", label="1"),),
        ),
        section_2: ProvisionTimeline(
            address=section_2,
            versions=(_version("1999-01-01", text="native", content_hash="native", label="2"),),
        ),
        chapter_source: ProvisionTimeline(
            address=chapter_source,
            versions=(
                _version("2010-01-01", text="kept", content_hash="kept", label="5"),
                ProvisionVersion(
                    effective="2011-01-01",
                    enacted="2011-01-01",
                    content=duplicate_node,
                    content_hash="source-will-be-retargeted",
                ),
            ),
        ),
        chapter_dest: ProvisionTimeline(
            address=chapter_dest,
            versions=(
                _version("2010-01-01", text=None, content_hash="shadow", label="5"),
                ProvisionVersion(
                    effective="2011-01-01",
                    enacted="2011-01-01",
                    # Same section state as the retargeted source row. Different
                    # text must not share this duplicate receipt.
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="same"),
                    content_hash=duplicate_hash,
                ),
            ),
        ),
    }

    def _resolve(address: LegalAddress, _events: tuple[MigrationEvent, ...], _as_of: str) -> LegalAddress:
        if address == section_1:
            return section_2
        if address == chapter_source:
            return chapter_dest
        return address

    event = MigrationEvent(
        event_id="mig:conservation",
        kind="renumber",
        from_address=section_1,
        to_address=section_2,
        effective="2020-01-01",
    )
    rekeyed = rekey_timelines_with_migration_events(
        timelines,
        (event,),
        as_of_date="2021-01-01",
        current_address_with_prefix_migrations_fn=_resolve,
        address_prefix_matches=lambda address, prefix: address.has_path_prefix(prefix),
    )
    assert isinstance(rekeyed, RekeyedTimelines)
    assert section_1 not in rekeyed
    assert section_2 in rekeyed
    assert chapter_dest in rekeyed
    assert all(version.content is not None for version in rekeyed[chapter_dest].versions)
    assert [version.content_hash for version in rekeyed[chapter_dest].versions].count(
        duplicate_hash
    ) == 1
    reasons = [item.reason_code for item in rekeyed.rejected_items]
    assert reasons == [
        "migration_rekey_native_leaf_mismatch",
        "migration_rekey_contentless_shadowed",
        "migration_rekey_duplicate_content_hash",
    ]
    assert all(isinstance(item, RejectedItem) for item in rekeyed.rejected_items)
    assert all(isinstance(item.item, MigrationRekeySkip) for item in rekeyed.rejected_items)
    # A later pass with no migration events keeps the prior rejected lane.
    again = rekey_timelines_with_migration_events(
        rekeyed,
        (),
        as_of_date="2021-01-01",
        current_address_with_prefix_migrations_fn=_resolve,
        address_prefix_matches=lambda address, prefix: address.has_path_prefix(prefix),
    )
    assert again.rejected_items == rekeyed.rejected_items
    assert dict(again) == dict(rekeyed)
    assert rekeyed.rejected_items[1].item.version is not None
    assert rekeyed.rejected_items[1].item.version.content is None
    assert rekeyed == dict(rekeyed)

    wrapped = _rekey_timelines_with_migration_events(
        {
            section_1: timelines[section_1],
            section_2: timelines[section_2],
        },
        (event,),
        as_of="2021-01-01",
    )
    assert type(wrapped) is RekeyedTimelines
    assert section_1 not in wrapped
    assert section_2 in wrapped
    assert [item.reason_code for item in wrapped.rejected_items] == [
        "migration_rekey_native_leaf_mismatch",
    ]


def test_residual_sweep_requires_one_blocking_row_per_counted_violation() -> None:
    counted = {
        "stage": "fi.canonical_op.compile",
        "coverage_row": {
            "violation": 2,
            "unit": "candidate_ops",
            "residual": 1,
        },
        "residual_rows": [{"blocking": True, "kind": "unowned_violation"}],
    }
    findings = sweep_stage_residual_ledger([counted])
    assert [item.direction for item in findings] == [
        "counted_not_recorded",
        "residual_counted_not_recorded",
    ]

    discharged = {
        "stage": "fi.structure.write_footprint",
        "coverage_row": {"violation": 1, "unit": "paths", "residual": 1},
        "residual_rows": [
            {"blocking": True, "kind": "unowned_violation"},
            {"blocking": False, "kind": "typed_residual"},
        ],
    }
    assert sweep_stage_residual_ledger([discharged]) == ()

    tokens = {
        "stage": "fi.forest",
        "coverage_row": {"violation": 2, "unit": "tokens"},
        "residual_rows": [{"blocking": True, "kind": "unowned_violation"}],
    }
    assert sweep_stage_residual_ledger([tokens]) == ()


def test_canonical_op_aggregate_keeps_every_finding_in_producer_order() -> None:
    admitted = "ELAB.TARGET_VERSION_SELECTOR_LANGUAGE_ADMITTED"
    other = "ELAB.TARGET_VERSION_SELECTOR_DESCENDANT_PROVENANCE_ONLY"

    def _finding(kind: str, message: str) -> Finding:
        return Finding(
            kind=kind,
            role="observation",
            stage="elaborate",
            detail={"message": message},
            source_statute="1/2020",
        )

    first = cast(
        StageResult[list[ResolvedOp]],
        StageResult(
            value=None,
            findings=(
                _finding(admitted, "first"),
                _finding(other, "second"),
                _finding(admitted, "first"),
            ),
        ),
    )
    second = cast(
        StageResult[list[ResolvedOp]],
        StageResult(value=None, findings=(_finding(other, "third"),)),
    )
    aggregated = aggregate_canonical_op_stage((first, second))
    assert [finding.kind for finding in aggregated.findings] == [
        admitted,
        other,
        admitted,
        other,
    ]
    assert [finding.detail["message"] for finding in aggregated.findings] == [
        "first",
        "second",
        "first",
        "third",
    ]


def _uk_effect(effect_id: str) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=effect_id,
        effect_type="inserted",
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri="",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2000",
        affected_number="1",
        affected_provisions="s. 1",
        affecting_uri="",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2020",
        affecting_number="1",
        affecting_provisions="s. 1",
        affecting_title="Amending Act",
    )


def test_blank_uk_effect_ids_stay_in_the_ledger_denominator() -> None:
    accounting = build_uk_effect_accounting(
        unit_id="ukpga/2000/1",
        effects=(
            _uk_effect(""),
            _uk_effect("   "),
            _uk_effect("effect-kept"),
        ),
        ops=(),
        diagnostics=(
            {"effect_id": "effect-kept", "rule_id": "uk_effect_manual_frontier", "blocking": True},
            {"rule_id": "uk_effect_orphan"},
            {"effect_id": "missing-from-source", "rule_id": "uk_effect_orphan"},
        ),
    )
    assert accounting.ledger.source_effect_ids == (
        "uk-effect-missing-id:0",
        "uk-effect-missing-id:1",
        "effect-kept",
        "uk-diagnostic-unmatched:0",
        "uk-diagnostic-unmatched:1",
    )
    assert [receipt.effect_id for receipt in accounting.ledger.receipts] == list(
        accounting.ledger.source_effect_ids
    )
    assert all(receipt.effect_id.strip() for receipt in accounting.ledger.receipts)
    assert [receipt.disposition for receipt in accounting.ledger.receipts] == [
        EffectDisposition.TYPED_REJECTION,
        EffectDisposition.TYPED_REJECTION,
        EffectDisposition.TYPED_REJECTION,
        EffectDisposition.TYPED_REJECTION,
        EffectDisposition.TYPED_REJECTION,
    ]
    assert accounting.ledger.receipts[2].finding_kind == "uk_effect_manual_frontier"
    assert "uk_effect_accounting_silent_effect:" not in "".join(accounting.violations)
    assert accounting.violations == (
        "uk_effect_accounting_missing_effect_id:uk-effect-missing-id:0",
        "uk_effect_accounting_missing_effect_id:uk-effect-missing-id:1",
        "uk_effect_accounting_unmatched_diagnostic:uk-diagnostic-unmatched:0",
        "uk_effect_accounting_unmatched_diagnostic:uk-diagnostic-unmatched:1",
    )
