"""Isolation tests for the resolved-op apply-fold state machine.

``ApplyGroupState`` threads the group-boundary bookkeeping that ``apply_ops_to_tree``
previously carried as four bare locals. These tests exercise the state machine in
isolation: group lifecycle (boundary detection, reset), the failed-apply replay
barrier, the live path-hint slot, and the per-op typed audit trail.
"""
from __future__ import annotations

import pytest

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    StructuralAction,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.apply_loop_state import (
    ApplyGroupState,
    ApplyOpAudit,
    AmendmentOpIdPopulationAccount,
    PrimaryTimelineOwnership,
    TimelineCandidateIdentityAdmission,
    admit_final_timeline_candidates,
)
from lawvm.finland.ops import OpType, AmendmentOp, ResolvedGroupKeyView, ResolvedOp
from lawvm.finland.promotion_apply_occurrence import (
    FiMutationBoundaryAccount,
    FiMutationBoundaryDisposition,
)
from lawvm.finland.target_kind import TargetKind

_CLEAR_BOUNDARY = FiMutationBoundaryAccount(
    FiMutationBoundaryDisposition.CLEAR
)


def _rop(label: str) -> ResolvedOp:
    """A real ResolvedOp keyed by section label (op_id carries the label)."""
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section=label,
        op_id=label,
    )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm=label,
        target_chapter=None,
    )


def _key(label: str, chapter: str | None = None) -> ResolvedGroupKeyView:
    return ResolvedGroupKeyView(
        unit_kind="section", target_norm=label, target_chapter=chapter, target_part=None
    )


def test_audit_rejects_unknown_disposition() -> None:
    with pytest.raises(ValueError, match="unknown apply disposition"):
        ApplyOpAudit(op_id="x", description="d", disposition="BOGUS")


def test_audit_accepts_each_known_disposition() -> None:
    for disp in ("APPLIED", "APPLY_FAILED", "NO_APPLY_PASS"):
        assert ApplyOpAudit(op_id="x", description="d", disposition=disp).disposition == disp


def test_fresh_state_opens_a_boundary_for_any_key() -> None:
    grp = ApplyGroupState()
    # prev_group_key is None → any real key opens a new group.
    assert grp.is_group_boundary(_key("1")) is True


def test_start_group_resets_per_group_accumulators() -> None:
    grp = ApplyGroupState()
    grp.start_group(_key("1"))
    grp.append_rop(
        _rop("a"),
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
    )
    grp.set_path_hint(((("section", "1")),))
    # New boundary resets ops/hint and retains the audit trail.
    assert grp.is_group_boundary(_key("2")) is True
    grp.start_group(_key("2"))
    assert grp.group_rops == []
    assert grp.group_path_hint is None
    # Same key is no longer a boundary.
    assert grp.is_group_boundary(_key("2")) is False

def test_append_rop_records_one_audit_per_op() -> None:
    grp = ApplyGroupState()
    grp.start_group(_key("1"))
    grp.append_rop(
        _rop("a"),
        disposition="APPLIED",
        boundary_account=_CLEAR_BOUNDARY,
    )
    grp.append_rop(
        _rop("b"),
        disposition="NO_APPLY_PASS",
        boundary_account=_CLEAR_BOUNDARY,
    )
    grp.start_group(_key("2"))  # boundary does NOT discard the audit log
    grp.append_rop(
        _rop("c"),
        disposition="APPLY_FAILED",
        boundary_account=_CLEAR_BOUNDARY,
    )
    assert [a.op_id for a in grp.audits] == ["a", "b", "c"]
    assert [a.disposition for a in grp.audits] == ["APPLIED", "NO_APPLY_PASS", "APPLY_FAILED"]
    # The audit description mirrors the op's own description() at append time.
    assert grp.audits[0].description == _rop("a").description()
    # group_rops only holds the most recent group's ops.
    assert [r.op_id for r in grp.group_rops] == ["c"]


def test_set_path_hint_updates_live_slot() -> None:
    grp = ApplyGroupState()
    grp.start_group(_key("1"))
    hint = ((("section", "1")),)
    grp.set_path_hint(hint)
    assert grp.group_path_hint == hint
    grp.set_path_hint(None)
    assert grp.group_path_hint is None


def test_primary_ownership_closes_over_full_resolved_population() -> None:
    op = AmendmentOp(
        op_type=OpType.REPEAL,
        target_kind=TargetKind.SECTION,
        target_section="11",
        op_id="withheld-primary",
    )
    target = LegalAddress(
        path=(("chapter", "2"), ("section", "11"))
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="11",
        target_chapter="2",
        target_address=target,
    )

    assert PrimaryTimelineOwnership.from_resolved([rop]) == (
        PrimaryTimelineOwnership(
            op_id="withheld-primary",
            action=OpType.REPEAL,
            target=target,
        ),
    )


def test_final_timeline_candidate_identity_gate_totalizes_invalid_population() -> None:
    candidates = (
        LegalOperation(
            op_id="",
            sequence=0,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "1"),)),
        ),
        LegalOperation(
            op_id="duplicate",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "2"),)),
        ),
        LegalOperation(
            op_id="duplicate",
            sequence=2,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "3"),)),
        ),
    )

    result = admit_final_timeline_candidates(
        candidates,
        amendment_id="2099/1",
    )

    assert result.accepted_items == ()
    assert tuple(row.item for row in result.rejected_items) == candidates
    assert result.identity_account.blank_positions == (0,)
    assert result.identity_account.duplicate_ids == (
        ("duplicate", (1, 2)),
    )
    assert result.findings[0].kind == "TIME.CANDIDATE_IDENTITY_UNRESOLVED"
    assert result.findings[0].blocking
    assert result.findings[0].detail["rejected_candidate_positions"] == (
        0,
        1,
        2,
    )


def test_final_timeline_candidate_identity_gate_admits_valid_population() -> None:
    candidate = LegalOperation(
        op_id="candidate-1",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
    )

    result = admit_final_timeline_candidates(
        (candidate,),
        amendment_id="2099/2",
    )

    assert result.accepted_items == (candidate,)
    assert result.rejected_items == ()
    assert result.findings == ()


def test_final_timeline_candidate_identity_admission_cannot_be_forged() -> None:
    candidate = LegalOperation(
        op_id="candidate-1",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "1"),)),
    )
    other = LegalOperation(
        op_id="candidate-2",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "2"),)),
    )

    with pytest.raises(
        ValueError,
        match="account does not cover input items",
    ):
        TimelineCandidateIdentityAdmission(
            input_items=(candidate,),
            accepted_items=(candidate,),
            rejected_items=(),
            identity_account=AmendmentOpIdPopulationAccount.from_operation_ids(
                (other.op_id,)
            ),
            findings=(),
            input_count=1,
        )


def test_amendment_operation_id_account_cannot_forge_derived_validity() -> None:
    with pytest.raises(
        ValueError,
        match="blank-position account is not derived",
    ):
        AmendmentOpIdPopulationAccount(
            op_ids=("",),
            blank_positions=(),
            duplicate_ids=(),
        )
