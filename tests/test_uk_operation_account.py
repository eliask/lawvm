from __future__ import annotations

import pytest
from pathlib import Path
from dataclasses import replace

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource, TextPatchSpec, TextSelector
from lawvm.core.provenance import compute_source_anchor
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.replay_executor import replay_uk_ops
from lawvm.uk_legislation.replay_executor import UKReplayExecutor
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline
from lawvm.uk_legislation.uk_operation_account import (
    UKApplyTerminalStatus,
    UKEffectBindingStatus,
    build_uk_apply_terminal_account,
    build_uk_effect_operation_bindings,
)
from lawvm.uk_legislation.replay_target_lookup import (
    uk_body_crossheading_p1group_path_matches_target,
)


def _effect(effect_id: str, *, effect_type: str = "inserted") -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=effect_id,
        effect_type=effect_type,
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri="http://www.legislation.gov.uk/id/ukpga/2000/1",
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


def _anchored_op(*, op_id: str, anchor_text: str = "amend one") -> LegalOperation:
    raw = anchor_text.encode("utf-8")
    anchor = compute_source_anchor(
        source_artifact_id="ukpga/2020/1",
        raw_bytes=raw,
        clause_text=anchor_text,
    )
    assert anchor is not None
    return LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="ukpga/2020/1",
            title="Amending Act",
            raw_text=anchor_text,
            source_anchor=anchor,
        ),
        group_id="producer-composed-id-that-is-not-proof",
    )


def test_effect_binding_recomputes_identity_and_rejects_duplicate_semantics() -> None:
    op = _anchored_op(op_id="op-1")
    raw = {"ukpga/2020/1": b"amend one"}
    bound = build_uk_effect_operation_bindings(
        effects=(_effect("producer-a"),),
        ops=(op,),
        raw_by_artifact=raw,
    )
    assert bound[0].status is UKEffectBindingStatus.BOUND
    assert bound[0].occurrence is not None
    assert bound[0].occurrence.anchor_verified is True

    ambiguous = build_uk_effect_operation_bindings(
        effects=(_effect("producer-a"), _effect("producer-b")),
        ops=(op,),
        raw_by_artifact=raw,
    )
    assert ambiguous[0].status is UKEffectBindingStatus.AMBIGUOUS
    assert ambiguous[0].candidate_count == 2


def test_effect_binding_keeps_anchor_tamper_unverified() -> None:
    op = _anchored_op(op_id="op-1")
    binding = build_uk_effect_operation_bindings(
        effects=(_effect("producer-a"),),
        ops=(op,),
        raw_by_artifact={"ukpga/2020/1": b"different bytes"},
    )[0]
    assert binding.status is UKEffectBindingStatus.UNVERIFIED
    assert binding.reason_code.endswith("quote_mismatch")


def _statute() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )


def _text_op(op_id: str, section: str, match: str, replacement: str) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", section),)),
        text_patch=TextPatchSpec(
            selector=TextSelector(match_text=match),
            replacement=replacement,
            kind=TextPatchKindEnum.REPLACE,
        ),
    )


def test_normal_batch_emits_one_actual_terminal_per_input_op() -> None:
    ops = (
        _text_op("landed", "1", "old", "new"),
        _text_op("no-write", "9", "absent", "new"),
    )
    terminals = []
    replay_uk_ops(_statute(), ops, apply_terminals_out=terminals)
    account = build_uk_apply_terminal_account(input_ops=ops, terminals=terminals)
    assert account.complete
    assert [terminal.status for terminal in terminals] == [
        UKApplyTerminalStatus.LANDED,
        UKApplyTerminalStatus.NO_WRITE,
    ]
    assert terminals[0].write_receipt is not None
    assert terminals[0].before_root != terminals[0].after_root
    assert terminals[1].before_root == terminals[1].after_root


def test_body_crossheading_p1group_insert_recovery_is_reachable() -> None:
    """The production insert seam declares the selected transparent wrapper."""
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="24",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="3", text="old"),),
    )
    wrapped = IRStatute(
        statute_id="ukpga/2000/1",
        title="Wrapped body",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CROSSHEADING,
                    label="",
                    children=(IRNode(kind=IRNodeKind.P1GROUP, label="", children=(section,)),),
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="wrapped-insert",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "24"), ("subsection", "3a"))),
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="3a", text="inserted"),
    )
    terminals = []
    replay_uk_ops(wrapped, (op,), apply_terminals_out=terminals)
    assert len(terminals) == 1
    receipt = terminals[0].write_receipt
    assert receipt is not None
    assert receipt.recovery_rule_ids == ("uk_replay_target_physical_path_bound",)
    assert receipt.declared_footprint
    assert terminals[0].changed_paths
    assert any(
        changed == declared
        or changed[: len(declared)] == declared
        or declared[: len(changed)] == changed
        for changed in terminals[0].changed_paths
        for declared in receipt.declared_footprint
    )


def test_body_crossheading_p1group_recovery_rejects_wrong_shape_or_target() -> None:
    target = LegalAddress(path=(("section", "24"), ("subsection", "3a")))
    physical_parent = (
        ("crossheading", ""),
        ("p1group", ""),
        ("section", "24"),
    )
    assert uk_body_crossheading_p1group_path_matches_target(
        physical_parent,
        target,
        parent=True,
    )
    assert not uk_body_crossheading_p1group_path_matches_target(
        physical_parent,
        LegalAddress(path=(("section", "25"), ("subsection", "3a"))),
        parent=True,
    )
    assert not uk_body_crossheading_p1group_path_matches_target(
        (("crossheading", ""), ("p1group", "named"), ("section", "24")),
        target,
        parent=True,
    )


def test_schedule_root_insert_recovery_is_reachable() -> None:
    schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="SCHEDULE 1",
        children=(IRNode(kind=IRNodeKind.PART, label="PART I"),),
    )
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Schedule root",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(schedule,),
    )
    op = LegalOperation(
        op_id="schedule-root-insert",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("schedule", "1"),), root="supplements"),
        payload=IRNode(kind=IRNodeKind.SECTION, label="99", text="inserted"),
    )
    terminals = []
    replay_uk_ops(statute, (op,), apply_terminals_out=terminals)
    assert len(terminals) == 1
    receipt = terminals[0].write_receipt
    assert receipt is not None
    assert receipt.recovery_rule_ids == ("uk_replay_target_physical_path_bound",)
    assert any(
        path[-1] == ("schedule", "SCHEDULE 1")
        for path in receipt.declared_footprint
    )


def test_exception_terminal_preserves_unattempted_tail(monkeypatch: pytest.MonkeyPatch) -> None:
    ops = (
        _text_op("landed", "1", "old", "new"),
        _text_op("boom", "1", "new", "boom"),
        _text_op("tail", "1", "boom", "tail"),
    )
    original = UKReplayExecutor.seam_apply_op

    def fail_on_boom(self: UKReplayExecutor, op: LegalOperation):
        if op.op_id == "boom":
            raise RuntimeError("synthetic apply failure")
        return original(self, op)

    monkeypatch.setattr(UKReplayExecutor, "seam_apply_op", fail_on_boom)
    terminals = []
    with pytest.raises(RuntimeError, match="synthetic apply failure"):
        replay_uk_ops(_statute(), ops, apply_terminals_out=terminals)
    account = build_uk_apply_terminal_account(input_ops=ops, terminals=terminals)
    assert account.complete
    assert [terminal.status for terminal in terminals] == [
        UKApplyTerminalStatus.LANDED,
        UKApplyTerminalStatus.EXCEPTION,
        UKApplyTerminalStatus.REJECTED,
    ]


def test_production_pipeline_apply_seam_emits_the_same_terminal_account() -> None:
    ops = (
        _text_op("landed", "1", "old", "new"),
        _text_op("no-write", "9", "absent", "new"),
    )
    terminals = []
    UKReplayPipeline(Path(".")).apply_ops(
        _statute(),
        list(ops),
        apply_terminals_out=terminals,
    )
    account = build_uk_apply_terminal_account(input_ops=ops, terminals=terminals)
    assert account.complete
    assert [terminal.status for terminal in terminals] == [
        UKApplyTerminalStatus.LANDED,
        UKApplyTerminalStatus.NO_WRITE,
    ]


def test_terminal_account_rejects_receipt_swap_and_source_anchor_swap() -> None:
    raw = b"old clause"
    anchor = compute_source_anchor(
        source_artifact_id="ukpga/2000/1",
        raw_bytes=raw,
        clause_text="old clause",
    )
    assert anchor is not None
    op = _text_op("landed", "1", "old", "new")
    op = replace(
        op,
        source=OperationSource(
            statute_id="ukpga/2000/1",
            raw_text="old clause",
            source_anchor=anchor,
        ),
    )
    terminals = []
    replay_uk_ops(_statute(), (op,), apply_terminals_out=terminals)
    landed = terminals[0]
    assert landed.write_receipt is not None
    swapped = replace(
        landed,
        write_receipt=replace(
            landed.write_receipt,
            op_id="foreign-op",
            source_anchor=None,
        ),
    )
    account = build_uk_apply_terminal_account(input_ops=(op,), terminals=(swapped,))
    assert not account.complete
    assert "uk_apply_terminal_account_receipt_op_id_mismatch:0" in account.violations
    assert "uk_apply_terminal_account_receipt_source_anchor_mismatch:0" in account.violations


def test_terminal_account_rejects_foreign_root_chain_and_changed_footprint() -> None:
    ops = (
        _text_op("one", "1", "old", "new"),
        _text_op("two", "1", "new", "newer"),
    )
    terminals = []
    replay_uk_ops(_statute(), ops, apply_terminals_out=terminals)
    first, second = terminals
    assert first.write_receipt is not None
    bad_first = replace(
        first,
        changed_paths=(("lawvm_root", "foreign"),),
    )
    bad_second = replace(second, before_root="sha256:foreign")
    account = build_uk_apply_terminal_account(
        input_ops=ops,
        terminals=(bad_first, bad_second),
    )
    assert not account.complete
    assert "uk_apply_terminal_account_changed_footprint_mismatch:0" in account.violations
    assert "uk_apply_terminal_account_root_chain_mismatch:1" in account.violations


def test_terminal_account_rejects_duplicate_and_missing_positions() -> None:
    ops = (
        _text_op("one", "1", "old", "new"),
        _text_op("two", "1", "new", "newer"),
    )
    terminals = []
    replay_uk_ops(_statute(), ops, apply_terminals_out=terminals)
    duplicate = replace(terminals[1], input_index=0)
    duplicate_account = build_uk_apply_terminal_account(
        input_ops=ops,
        terminals=(terminals[0], duplicate),
    )
    assert not duplicate_account.complete
    assert "uk_apply_terminal_account_input_positions_mismatch" in duplicate_account.violations

    missing_account = build_uk_apply_terminal_account(
        input_ops=ops,
        terminals=(terminals[0],),
    )
    assert not missing_account.complete
    assert "uk_apply_terminal_account_cardinality_mismatch" in missing_account.violations
