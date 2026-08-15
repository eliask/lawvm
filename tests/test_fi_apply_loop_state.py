"""Isolation tests for the resolved-op apply-fold state machine.

``ApplyGroupState`` threads the group-boundary bookkeeping that ``apply_ops_to_tree``
previously carried as four bare locals. These tests exercise the state machine in
isolation: group lifecycle (boundary detection, reset), the failed-apply replay
barrier, the live path-hint slot, and the per-op typed audit trail.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest

from lawvm.core.compile_result import SourcePathology
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    StructuralAction,
)
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.apply_loop_state import (
    ApplyGroupState,
    ApplyOpAudit,
    AmendmentTransactionRollback,
    AmendmentOpIdPopulationAccount,
    PrimaryTimelineOwnership,
    TimelineCandidateIdentityAdmission,
    TimelineCandidateIdentityRejection,
    admit_final_timeline_candidates,
)
from lawvm.finland.ops import OpType, AmendmentOp, ResolvedGroupKeyView, ResolvedOp
from lawvm.finland.promotion_apply_occurrence import (
    FiMutationBoundaryAccount,
    FiMutationBoundaryDisposition,
)
from lawvm.finland.target_kind import TargetKind
from lawvm.finland.target_selector_facades import fi_section_target

_CLEAR_BOUNDARY = FiMutationBoundaryAccount(
    FiMutationBoundaryDisposition.CLEAR
)


def _rop(label: str) -> ResolvedOp:
    """A real ResolvedOp keyed by section label (op_id carries the label)."""
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        op_id=label,
        target_kind=TargetKind.SECTION,
        **fi_section_target(label),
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


def test_apply_op_audit_is_keyword_only_and_slotted() -> None:
    audit = ApplyOpAudit(op_id="x", description="d", disposition="APPLIED")

    assert not hasattr(audit, "__dict__")
    assert not hasattr(type(audit), "__match_args__")
    with pytest.raises(TypeError):
        cast(Any, ApplyOpAudit)("x", "d", "APPLIED")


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
        op_id="withheld-primary",
        **fi_section_target("11"),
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
            amendment_id="2099/3",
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


def test_amendment_operation_id_account_rejects_mutable_op_ids() -> None:
    with pytest.raises(
        TypeError,
        match="op_ids must be an exact string tuple",
    ):
        AmendmentOpIdPopulationAccount(
            op_ids=cast(Any, []),
            blank_positions=(),
            duplicate_ids=(),
        )


def test_candidate_admission_rejects_duck_typed_identity_account() -> None:
    candidate = LegalOperation(
        op_id="candidate-typed",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "1"),)),
    )

    with pytest.raises(
        TypeError,
        match="requires exact typed tuple carriers",
    ):
        TimelineCandidateIdentityAdmission(
            input_items=(candidate,),
            accepted_items=(candidate,),
            rejected_items=(),
            identity_account=cast(
                Any,
                SimpleNamespace(
                    valid=True,
                    op_ids=(candidate.op_id,),
                ),
            ),
            findings=(),
            amendment_id="2099/6",
            input_count=1,
        )


def test_invalid_candidate_admission_rejects_noncanonical_finding() -> None:
    candidate = LegalOperation(
        op_id="",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "1"),)),
    )
    account = AmendmentOpIdPopulationAccount.from_operation_ids(("",))

    with pytest.raises(
        ValueError,
        match="finding is not canonical",
    ):
        TimelineCandidateIdentityAdmission(
            input_items=(candidate,),
            accepted_items=(),
            rejected_items=(
                TimelineCandidateIdentityRejection(
                    item=candidate,
                    candidate_position=0,
                ),
            ),
            identity_account=account,
            findings=(
                Finding(
                    kind="APPLY.KUMOTAAN_LIVE_UNIQUE_SCOPE",
                    role="observation",
                    stage="replay_apply",
                    detail={"rule_id": "forged"},
                    source_statute="2099/4",
                    blocking=False,
                ),
            ),
            amendment_id="2099/4",
            input_count=1,
        )


def test_candidate_identity_rejection_reason_cannot_be_forged() -> None:
    candidate = LegalOperation(
        op_id="",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "1"),)),
    )

    with pytest.raises(
        ValueError,
        match="reason is not canonical",
    ):
        TimelineCandidateIdentityRejection(
            item=candidate,
            candidate_position=0,
            reason_code="accepted",
        )


def test_candidate_identity_rejection_rejects_string_subclass_reason() -> None:
    class ForgedReason(str):
        def __eq__(self, other: object) -> bool:
            return True

        def __ne__(self, other: object) -> bool:
            return False

    candidate = LegalOperation(
        op_id="",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "1"),)),
    )

    with pytest.raises(
        ValueError,
        match="reason is not canonical",
    ):
        TimelineCandidateIdentityRejection(
            item=candidate,
            candidate_position=0,
            reason_code=ForgedReason("accepted"),
        )


def test_rollback_projection_preserves_typed_migration_witness_fields() -> None:
    witness = SourcePathology(
        code="synthetic_migration_rule",
        message="typed migration witness",
        source_statute="2099/5",
        detail={"rule_id": "fi.synthetic.migration"},
    )
    event = MigrationEvent(
        event_id="mig:2099/5:section:1→section:2",
        kind="renumber",
        from_address=LegalAddress(path=(("section", "1"),)),
        to_address=LegalAddress(path=(("section", "2"),)),
        source_statute="2099/5",
        witness=witness,
    )

    detail = AmendmentTransactionRollback(
        mutation_events=(),
        write_audits=(),
        write_receipts=(),
        migration_events=(event,),
    ).as_detail()

    migration_events = cast(tuple[dict[str, Any], ...], detail["migration_events"])
    projection = cast(dict[str, Any], migration_events[0]["witness"])
    assert projection["projection_kind"] == "dataclass"
    assert projection["runtime_type"].endswith(".SourcePathology")
    projected_fields = {
        row["name"]: row["value"] for row in projection["fields"]
    }
    assert projected_fields["code"] == "synthetic_migration_rule"
    assert projected_fields["detail"]["entries"] == [
        {"key": "rule_id", "value": "fi.synthetic.migration"}
    ]
