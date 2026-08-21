"""Full-production-path tests for the canonical per-op invariant account."""

import pytest
from typing import Any, cast

from lawvm.core import tree_ops
from lawvm.core.apply_seam import (
    ApplyFailure,
    ApplyProfile,
    ApplySeamRecoveryContractViolation,
    MaterializeResult,
    OpAcceptance,
    RecoveryDecision,
    apply_op,
)
from lawvm.core.execution_authorization import ExecutionAuthorization
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
    StructuralAction,
)
from lawvm.core.mutation_boundary_proof import PerOpMutationBoundaryAudit
from lawvm.core.mutation_events import DeclaredMutationAllowance
from lawvm.core.occupancy import OccupancyClass
from lawvm.core.semantic_types import IRNodeKind

def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _body() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(_section("1", "old one"), _section("2", "old two")),
    )


def _op(op_id: str = "replace-1") -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=_section("1", "new one"),
        source=OperationSource(statute_id="account/test"),
    )


def _replace_target(
    before: IRNode, op: LegalOperation
) -> MaterializeResult[IRNode]:
    path = tree_ops.find(before, "section", op.target.leaf_label() or "")
    if path is None or op.payload is None:
        return MaterializeResult(new_state=before, applied=False)
    return MaterializeResult(
        new_state=tree_ops.replace_at(before, path, op.payload),
        applied=True,
    )


def _positive_assessment(op: LegalOperation) -> ExecutionAuthorization:
    return ExecutionAuthorization(
        executable=True,
        effect_execution_authorization=True,
        authorization_status="effect_execution_authorization",
        authorization_rule_id=op.op_id or "account/test",
        owner_phase="apply",
        strict_disposition="record",
        safe_default="execute_only_after_phase_local_gate",
    )


def test_clean_landed_write_carries_positive_results_not_silence() -> None:
    acceptance = OpAcceptance(
        admitted=True,
        acceptance_mode="strict",
        provenance_kind="parsed",
    )
    profile = ApplyProfile(
        jurisdiction="syn",
        materializer=_replace_target,
        boundary_mode="off",
        emit_receipts=True,
        emit_coverage=True,
        authorization_resolver=_positive_assessment,
        occupancy_resolver=lambda _op, _before, _after: OccupancyClass.SUBSTANTIVE,
        provenance_resolver=lambda _op: acceptance,
    )

    applied = apply_op(
        _body(),
        _op(),
        provenance=None,
        profile=profile,
        source_statute="account/test",
    )
    account = applied.invariant_account

    assert applied.applied
    assert account.candidate_write
    assert account.landed_write
    assert account.invariant_rejection_codes == ()
    assert account.materializer_claim_status == "consistent"
    assert account.mutation_boundary_status == "proved"
    assert isinstance(account.mutation_boundary_proof, PerOpMutationBoundaryAudit)
    assert account.receipt_totality_status == "proved"
    assert account.receipt_totality_report.is_total
    assert account.authorization_assessment_status == "positive_assessment"
    # A reporting carrier is deliberately not a portable replay permit.
    assert account.phase_local_admission_status == "not_evaluated"
    assert account.occupancy_status == "valid"
    assert account.current_occupancy is OccupancyClass.SUBSTANTIVE
    assert account.provenance_status == "admitted"
    assert account.provenance_acceptance is acceptance
    assert account.coverage_status == "emitted"
    assert account.coverage_delta is applied.coverage_delta


def test_landed_path_projection_cannot_escape_observed_region() -> None:
    payload = IRNode(kind=IRNodeKind.SUBSECTION, label="3", text="new three")
    operation = LegalOperation(
        op_id="insert-3",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "1"), ("subsection", "3"))),
        payload=payload,
    )

    def _insert_child(before: IRNode, _op: LegalOperation) -> MaterializeResult[IRNode]:
        return MaterializeResult(
            new_state=tree_ops.insert_sorted(before, (("section", "1"),), payload),
            applied=True,
        )

    with pytest.raises(
        ValueError,
        match="receipt_landed_path_projection_outside_observed_region",
    ):
        apply_op(
            _body(),
            operation,
            provenance=None,
            profile=ApplyProfile(
                jurisdiction="syn",
                materializer=_insert_child,
                boundary_mode="off",
                receipt_landed_path_resolver=lambda _op, _paths: (("section", "999"),),
                receipt_landed_path_rule_id="syn_projection",
            ),
        )


def test_sibling_escape_is_typed_as_violated_even_in_observe_only_mode() -> None:
    def _escape(before: IRNode, op: LegalOperation) -> MaterializeResult[IRNode]:
        target = _replace_target(before, op).new_state
        sibling_path = tree_ops.find(target, "section", "2")
        assert sibling_path is not None
        return MaterializeResult(
            new_state=tree_ops.replace_at(
                target, sibling_path, _section("2", "unowned sibling change")
            )
        )

    applied = apply_op(
        _body(),
        _op(),
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="syn",
            materializer=_escape,
            boundary_mode="off",
            emit_receipts=False,
            emit_coverage=False,
        ),
    )
    account = applied.invariant_account

    assert applied.applied
    assert account.mutation_boundary_status == "violated"
    proof = account.mutation_boundary_proof
    assert isinstance(proof, PerOpMutationBoundaryAudit)
    assert not proof.within_boundary
    assert account.receipt_totality_status == "not_asserted"
    assert account.coverage_status == "not_asserted"


def test_structurally_equal_fresh_tree_is_noop_and_claim_contradiction() -> None:
    def _identity_claim(
        before: IRNode, _op: LegalOperation
    ) -> MaterializeResult[IRNode]:
        return MaterializeResult(
            new_state=IRNode(
                kind=before.kind,
                label=before.label,
                text=before.text,
                children=before.children,
            ),
            applied=True,
        )

    before = _body()
    applied = apply_op(
        before,
        _op(),
        provenance=None,
        profile=ApplyProfile(jurisdiction="syn", materializer=_identity_claim),
    )
    account = applied.invariant_account

    assert not applied.applied
    assert applied.new_state is before
    assert not account.candidate_write
    assert not account.landed_write
    assert account.invariant_rejection_codes == ()
    assert account.materializer_claim_status == "contradicted"
    assert account.mutation_boundary_status == "not_applicable"
    assert account.authorization_assessment_status == "not_applicable"
    assert account.phase_local_admission_status == "not_applicable"
    assert account.receipt_totality_status == "proved"
    assert account.coverage_status == "not_applicable"


def test_failed_materializer_claim_cannot_land_a_changed_candidate() -> None:
    """The independent state metric wins over a false ``applied`` claim."""

    def _false_skip(
        before: IRNode, op: LegalOperation
    ) -> MaterializeResult[IRNode]:
        changed = _replace_target(before, op).new_state
        return MaterializeResult(new_state=changed, applied=False)

    before = _body()
    applied = apply_op(
        before,
        _op("false-skip"),
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="syn",
            materializer=_false_skip,
            boundary_mode="off",
            emit_receipts=True,
            emit_coverage=True,
        ),
    )

    assert not applied.applied
    assert applied.new_state is before
    assert applied.write_receipt is None
    assert applied.coverage_delta.claims == ()
    assert any(
        getattr(finding, "kind", None) == "REPLAY_FAILED_OP_MUTATED_TREE"
        and getattr(finding, "blocking", False)
        for finding in applied.findings
    )
    account = applied.invariant_account
    assert account.materializer_claim_status == "contradicted"
    assert account.candidate_write
    assert not account.landed_write
    assert "materializer_claim_contradiction" in account.invariant_rejection_codes
    assert account.receipt_totality_status == "proved"


def test_recovery_skip_accounts_changed_failed_state() -> None:
    before = _body()
    op = _op()

    def _failed_with_changed_state(
        state: IRNode, operation: LegalOperation
    ) -> MaterializeResult[IRNode]:
        changed = _replace_target(state, operation).new_state
        return MaterializeResult(
            new_state=changed,
            applied=True,
            findings=cast(Any, ("typed-failure-witness",)),
            failure=ApplyFailure(
                op=operation,
                reason_code="SYNTHETIC.FAILURE",
                message="synthetic recovery witness",
                state=state,
            ),
        )

    applied = apply_op(
        before,
        op,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="syn", materializer=_failed_with_changed_state
        ),
    )

    assert applied.new_state is before
    assert not applied.applied
    assert applied.write_receipt is None
    assert applied.coverage_delta.claims == ()
    assert applied.invariant_account.failed_candidate_write
    assert "failed_materializer_mutation" in applied.invariant_account.invariant_rejection_codes
    assert any(
        getattr(finding, "kind", None) == "REPLAY_FAILED_OP_MUTATED_TREE"
        and getattr(finding, "blocking", False)
        for finding in applied.findings
    )
    assert applied.outcome.subtype.value == "failed_candidate_write"
    assert applied.outcome.disposition.value == "rejected"
    assert any(
        residual.code == "SYNTHETIC.FAILURE"
        for residual in applied.outcome.residuals
    )


def test_block_gate_rejects_candidate_and_preserves_its_typed_proof() -> None:
    """A live production guard rejects state, not merely emits a finding."""

    def _escape(before: IRNode, op: LegalOperation) -> MaterializeResult[IRNode]:
        target = _replace_target(before, op).new_state
        sibling_path = tree_ops.find(target, "section", "2")
        assert sibling_path is not None
        return MaterializeResult(
            new_state=tree_ops.replace_at(
                target, sibling_path, _section("2", "unowned sibling change")
            )
        )

    before = _body()
    applied = apply_op(
        before,
        _op(),
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="syn",
            materializer=_escape,
            boundary_mode="block",
            emit_receipts=True,
            emit_coverage=True,
        ),
    )
    account = applied.invariant_account

    assert not applied.applied
    assert applied.new_state is before
    assert applied.write_receipt is None
    assert applied.coverage_delta.claims == ()
    assert account.candidate_write
    assert not account.landed_write
    assert account.invariant_rejection_codes == ("mutation_boundary_violation",)
    assert account.mutation_boundary_status == "violated"
    assert isinstance(account.mutation_boundary_proof, PerOpMutationBoundaryAudit)
    assert account.phase_local_admission_status == "not_evaluated"
    assert account.receipt_totality_status == "proved"
    assert account.coverage_status == "not_applicable"


def test_unpaired_recovery_prefix_cannot_widen_blocking_boundary() -> None:
    """Legacy path-only recovery evidence is never replay authority."""

    def _forged_recovery(
        before: IRNode, _op: LegalOperation
    ) -> MaterializeResult[IRNode]:
        sibling_path = tree_ops.find(before, "section", "2")
        assert sibling_path is not None
        return MaterializeResult(
            new_state=tree_ops.replace_at(
                before, sibling_path, _section("2", "forged recovery write")
            ),
            declared_recovery_prefixes=((("section", "2"),),),
            declared_recovery_rule_ids=("forged_recovery",),
        )

    before = _body()
    applied = apply_op(
        before,
        _op(),
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="syn",
            materializer=_forged_recovery,
            boundary_mode="block",
            emit_receipts=False,
            emit_coverage=False,
        ),
    )

    assert not applied.applied
    assert applied.new_state is before
    assert applied.declared_recovery_prefixes == ()
    assert applied.invariant_account.recovery_declaration_status == "rejected"
    assert applied.invariant_account.recovery_declaration_issues
    assert any(
        finding.kind == "APPLY.RECOVERY_ALLOWANCE_REJECTED"
        for finding in applied.observations
    )
    assert not any(
        getattr(finding, "kind", None) == "APPLY.RECOVERY_ALLOWANCE_REJECTED"
        for finding in applied.findings
    )
    assert applied.invariant_account.invariant_rejection_codes == (
        "mutation_boundary_violation",
    )


def test_mismatched_paired_recovery_allowance_cannot_widen_boundary() -> None:
    """A named allowance is non-authoritative until exact-state validation."""

    allowance = DeclaredMutationAllowance(
        kind="recovery_path",
        paths=((("section", "2"),),),
        rule_id="known_recovery",
    )

    def _forged_recovery(
        before: IRNode, _op: LegalOperation
    ) -> MaterializeResult[IRNode]:
        sibling_path = tree_ops.find(before, "section", "2")
        assert sibling_path is not None
        return MaterializeResult(
            new_state=tree_ops.replace_at(
                before, sibling_path, _section("2", "forged recovery write")
            ),
            declared_recovery_allowances=(allowance,),
        )

    before = _body()
    applied = apply_op(
        before,
        _op(),
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="syn",
            materializer=_forged_recovery,
            recovery_allowance_validator=lambda _op, _allowance, _before, _after: False,
            boundary_mode="block",
            emit_receipts=False,
            emit_coverage=False,
        ),
    )

    assert not applied.applied
    assert applied.new_state is before
    assert applied.declared_recovery_allowances == (allowance,)
    assert applied.declared_recovery_prefixes == ()
    assert applied.invariant_account.recovery_declaration_status == "rejected"
    assert applied.invariant_account.invariant_rejection_codes == (
        "mutation_boundary_violation",
    )


def test_malformed_allowance_is_rejected_before_profile_validator_runs() -> None:
    """Shape-invalid proposals become typed residue, never callback crashes."""
    allowance = DeclaredMutationAllowance(
        kind="recovery_path",
        paths=(),
        rule_id="malformed_empty_path_set",
    )
    validator_calls = 0

    def _validator(
        _op: LegalOperation,
        _allowance: DeclaredMutationAllowance,
        _before: IRNode,
        _candidate: IRNode,
    ) -> bool:
        nonlocal validator_calls
        validator_calls += 1
        raise AssertionError("malformed allowance reached profile validator")

    def _candidate(
        before: IRNode, op: LegalOperation
    ) -> MaterializeResult[IRNode]:
        return MaterializeResult(
            new_state=_replace_target(before, op).new_state,
            declared_recovery_allowances=(allowance,),
        )

    applied = apply_op(
        _body(),
        _op(),
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="syn",
            materializer=_candidate,
            recovery_allowance_validator=_validator,
            boundary_mode="block",
            emit_receipts=False,
            emit_coverage=False,
        ),
    )

    assert applied.applied
    assert validator_calls == 0
    assert applied.invariant_account.recovery_declaration_status == "rejected"
    assert applied.invariant_account.recovery_declaration_issues


def test_recovery_decision_shape_and_second_failure_fail_loud() -> None:
    with pytest.raises(ValueError, match="requires rewritten_op"):
        RecoveryDecision(action="rewrite")
    with pytest.raises(ValueError, match="valid only"):
        RecoveryDecision(action="skip", rewritten_op=_op("illegal-rider"))

    def _always_fails(
        state: IRNode, operation: LegalOperation
    ) -> MaterializeResult[IRNode]:
        return MaterializeResult(
            new_state=state,
            applied=False,
            failure=ApplyFailure(
                op=operation,
                reason_code=f"FAIL.{operation.op_id}",
                message="still failed",
                state=state,
            ),
        )

    with pytest.raises(ApplySeamRecoveryContractViolation) as raised:
        apply_op(
            _body(),
            _op("original"),
            provenance=None,
            profile=ApplyProfile(
                jurisdiction="syn",
                materializer=_always_fails,
                recover=lambda _failure: RecoveryDecision(
                    action="rewrite", rewritten_op=_op("rewritten")
                ),
            ),
        )
    assert raised.value.action == "rewrite"
    assert raised.value.failure.reason_code == "FAIL.rewritten"
    assert "second failure" in raised.value.detail
