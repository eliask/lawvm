"""Evidence-only operation-congruence checks for the CNF seam."""

from dataclasses import replace
from typing import cast

from lawvm.core.cnf_congruence import (
    CNFOperationAccountBindingStatus,
    CNFCongruenceRequest,
    CNFCongruenceResidualCode,
    CNFCongruenceStatus,
    CNFTransitionAccount,
    bind_cnf_operation_account,
    check_cnf_operation_congruence,
)
from lawvm.core.cnf_foundation import (
    CNFProfile,
    CNFSelectedState,
    CNFSelectedStateContext,
    CNFStateUnit,
    CNFIntrinsicIdentity,
    project_selected_state,
)
from lawvm.core import tree_ops
from lawvm.core.apply_seam import AppliedOp, ApplyProfile, MaterializeResult, apply_op
from lawvm.core.cnf_selected_state_adapter import (
    CNFNodeIdentityBinding,
    project_materialized_ir_to_cnf,
)
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource, StructuralAction
from lawvm.core.operation_calculus import (
    NoOpRecord,
    OperationOutcome,
    OperationOutcomeDisposition,
    OperationOutcomeSubtype,
    project_operation_identity,
)
from lawvm.core.operation_account import NeutralTransitionAccount
from lawvm.core.provenance import compute_source_anchor
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.canonical_json import JsonValue, semantic_hash
from lawvm.substrate.roots import leaf_hash

def _root(domain: str, value: str = "x") -> str:
    return leaf_hash(domain, value)


def _projection(text: str):
    profile = CNFProfile.conservative()
    context = CNFSelectedStateContext(
        jurisdiction="zz",
        frontend_id="test",
        work_id="zz:work",
        as_of="2025-01-01",
        applicability_id="all",
        language="und",
        branch_id="main",
        selected_source_id="source:1",
        history_head=_root("history"),
        source_account_head=_root("source-account"),
        transition_account_head=_root("transition-account"),
    )
    selected = CNFSelectedState(
        context=context,
        context_root=context.context_root(),
        profile_id=profile.profile_id,
        profile_root=profile.profile_root(),
        legal_state_root=_root("legal-state", text),
        units=(
            CNFStateUnit.build(
                identity=CNFIntrinsicIdentity("entity:1", "inc:1"),
                kind="section",
                label="1",
                order_key="1",
                text_payload=text,
            ),
        ),
    )
    return project_selected_state(selected, profile)


def _request(*, owner: str | None = _root("account-owner"), after_text: str = "new"):
    before = _projection("old")
    after = _projection(after_text)
    operation = LegalOperation(
        op_id="synthetic-op",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        source=OperationSource(statute_id="synthetic", effective="2025-01-01"),
    )
    identity = project_operation_identity(operation)
    outcome = OperationOutcome(
        disposition=OperationOutcomeDisposition.APPLIED,
        subtype=OperationOutcomeSubtype.LANDED,
        operation_identity=identity,
        target=LegalAddress(path=(("section", "1"),)),
        before_state_head=_root("before-head"),
        after_state_head=_root("after-head"),
    )
    account = CNFTransitionAccount(
        before_projection_root=before.account.cnf_root or _root("missing-before"),
        after_projection_root=after.account.cnf_root or _root("missing-after"),
        before_state_head=outcome.before_state_head,
        after_state_head=outcome.after_state_head,
        effect_id=identity.effect_id,
        occurrence_id=identity.occurrence_id,
        declared_footprint_root=_root("footprint"),
        observed_footprint_root=_root("footprint"),
        account_complete=True,
        account_owner_root=owner,
    )
    return CNFCongruenceRequest(before_projection=before, after_projection=after, outcome=outcome, transition_account=account)


def test_matching_congruence_is_evidence_only() -> None:
    result = check_cnf_operation_congruence(_request())
    assert result.status is CNFCongruenceStatus.MATCHED, result.residuals
    assert result.matched()
    assert result.authorizes_mutation is False


def test_unbound_account_owner_blocks_positive_congruence() -> None:
    result = check_cnf_operation_congruence(_request(owner=None))
    assert result.status is CNFCongruenceStatus.UNSUPPORTED
    assert any(item.code is CNFCongruenceResidualCode.ACCOUNT_OWNER_UNBOUND for item in result.residuals)


def test_after_projection_mismatch_is_conserved() -> None:
    request = _request()
    bad_account = CNFTransitionAccount(
        before_projection_root=request.transition_account.before_projection_root,
        after_projection_root=_root("forged-after"),
        before_state_head=request.transition_account.before_state_head,
        after_state_head=request.transition_account.after_state_head,
        effect_id=request.transition_account.effect_id,
        occurrence_id=request.transition_account.occurrence_id,
        declared_footprint_root=request.transition_account.declared_footprint_root,
        observed_footprint_root=request.transition_account.observed_footprint_root,
        account_complete=True,
        account_owner_root=_root("account-owner"),
    )
    result = check_cnf_operation_congruence(
        CNFCongruenceRequest(
            before_projection=request.before_projection,
            after_projection=request.after_projection,
            outcome=request.outcome,
            transition_account=bad_account,
        )
    )
    assert result.status is CNFCongruenceStatus.MISMATCH
    assert any(item.code is CNFCongruenceResidualCode.AFTER_PROJECTION_MISMATCH for item in result.residuals)


def _replace_state(text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text=text),),
    )


def _replace_operation() -> LegalOperation:
    clause = "replace section 1"
    anchor = compute_source_anchor(
        source_artifact_id="cnf4.fixture.xml",
        raw_bytes=clause.encode("utf-8"),
        clause_text=clause,
    )
    assert anchor is not None
    return LegalOperation(
        op_id="cnf4-replace-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="cnf4/fixture",
            effective="2025-01-01",
            raw_text=clause,
            source_anchor=anchor,
        ),
    )


def _insert_operation() -> LegalOperation:
    clause = "insert section 2"
    anchor = compute_source_anchor(
        source_artifact_id="cnf4.fixture.xml",
        raw_bytes=clause.encode("utf-8"),
        clause_text=clause,
    )
    assert anchor is not None
    return LegalOperation(
        op_id="cnf4-insert-1",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "2"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="inserted"),
        source=OperationSource(
            statute_id="cnf4/fixture",
            effective="2025-01-01",
            raw_text=clause,
            source_anchor=anchor,
        ),
    )


def _replace_materializer(
    before: IRNode, operation: LegalOperation
) -> MaterializeResult[IRNode]:
    assert operation.payload is not None
    path = tree_ops.find(before, "section", operation.target.leaf_label())
    assert path is not None
    return MaterializeResult(new_state=tree_ops.replace_at(before, path, operation.payload))


def _insert_materializer(
    before: IRNode, operation: LegalOperation
) -> MaterializeResult[IRNode]:
    assert operation.payload is not None
    return MaterializeResult(
        new_state=replace(before, children=(*before.children, operation.payload))
    )


def _declared_noop_materializer(
    before: IRNode, _operation: LegalOperation
) -> MaterializeResult[IRNode]:
    return MaterializeResult(
        new_state=before,
        applied=False,
        no_op=NoOpRecord(
            rule_id="cnf4.idempotent_replace.v1",
            reason_code="target_already_matches",
        ),
    )


def _apply_declared_noop() -> tuple[IRNode, LegalOperation, AppliedOp[IRNode]]:
    before_state = _replace_state("old")
    operation = _replace_operation()
    applied = apply_op(
        before_state,
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="cnf4-production-seam",
            materializer=_declared_noop_materializer,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )
    return before_state, operation, applied


def _recompute_neutral_account_root(account: NeutralTransitionAccount) -> None:
    """Keep an intentionally forged account root coherent for tamper tests."""

    object.__setattr__(
        account,
        "account_root",
        semantic_hash(cast(JsonValue, account._root_projection())),
    )


def _replace_context() -> CNFSelectedStateContext:
    return CNFSelectedStateContext(
        jurisdiction="zz",
        frontend_id="cnf4-production-seam",
        work_id="zz:cnf4",
        as_of="2025-01-01",
        applicability_id="all",
        language="und",
        branch_id="main",
        selected_source_id="source:cnf4",
        history_head=_root("history"),
        source_account_head=_root("source-account"),
        transition_account_head=_root("transition-account"),
    )


def _project_replace_state(state: IRNode):
    section = state.children[0]
    bindings = (
        CNFNodeIdentityBinding(
            state,
            CNFIntrinsicIdentity("entity:body", "inc:1"),
            "live",
        ),
        CNFNodeIdentityBinding(
            section,
            CNFIntrinsicIdentity("entity:section-1", "inc:1"),
            "live",
        ),
    )
    return project_materialized_ir_to_cnf(
        state,
        legal_state_root=semantic_hash(cast(JsonValue, state.to_jsonable_dict())),
        context=_replace_context(),
        identity_bindings=bindings,
        strict=True,
    )


def _project_insert_state(state: IRNode):
    bindings = (
        CNFNodeIdentityBinding(
            state,
            CNFIntrinsicIdentity("entity:body", "inc:1"),
            "live",
        ),
        CNFNodeIdentityBinding(
            state.children[0],
            CNFIntrinsicIdentity("entity:section-1", "inc:1"),
            "live",
        ),
        *tuple(
            CNFNodeIdentityBinding(
                child,
                CNFIntrinsicIdentity(f"entity:{child.label}", "inc:1"),
                "live",
            )
            for child in state.children[1:]
        ),
    )
    return project_materialized_ir_to_cnf(
        state,
        legal_state_root=semantic_hash(cast(JsonValue, state.to_jsonable_dict())),
        context=_replace_context(),
        identity_bindings=bindings,
        strict=True,
    )


def test_cnf4_bridge_qualifies_real_apply_seam_whole_node_replace() -> None:
    """The bounded CNF4 path consumes AppliedOp's existing account owner."""

    before_state = _replace_state("old")
    operation = _replace_operation()
    applied = apply_op(
        before_state,
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="cnf4-production-seam",
            materializer=_replace_materializer,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )
    assert applied.applied
    before_projection = _project_replace_state(before_state)
    after_projection = _project_replace_state(applied.new_state)
    binding = bind_cnf_operation_account(
        operation=operation,
        operation_account=applied.transition_account,
        before_projection=before_projection.projection,
        after_projection=after_projection.projection,
    )

    assert binding.status is CNFOperationAccountBindingStatus.BOUND
    assert binding.transition_account is not None
    result = check_cnf_operation_congruence(
        CNFCongruenceRequest(
            before_projection=before_projection.projection,
            after_projection=after_projection.projection,
            outcome=applied.outcome,
            transition_account=binding.transition_account,
            operation_account=applied.transition_account,
        )
    )
    assert result.status is CNFCongruenceStatus.MATCHED, result.residuals
    assert result.matched()
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False

    tampered = replace(
        binding.transition_account,
        declared_footprint_root=_root("cnf4-forged-declared-footprint"),
    )
    tampered_result = check_cnf_operation_congruence(
        CNFCongruenceRequest(
            before_projection=before_projection.projection,
            after_projection=after_projection.projection,
            outcome=applied.outcome,
            transition_account=tampered,
            operation_account=applied.transition_account,
        )
    )
    assert tampered_result.status is CNFCongruenceStatus.MISMATCH
    assert any(
        item.code is CNFCongruenceResidualCode.DECLARED_FOOTPRINT_ROOT_MISMATCH
        for item in tampered_result.residuals
    )


def test_cnf4_bridge_qualifies_real_apply_seam_whole_node_insert() -> None:
    """INSERT consumes the independent parent-child receipt relation."""

    before_state = _replace_state("old")
    operation = _insert_operation()
    applied = apply_op(
        before_state,
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="cnf4-production-seam",
            materializer=_insert_materializer,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )
    assert applied.applied
    assert applied.operation_observation is not None
    assert applied.operation_observation.qualified()
    assert applied.operation_observation.receipt_binding.rule is not None
    assert applied.transition_account.qualified()
    assert applied.transition_account.receipt_observation is not None
    assert (
        applied.transition_account.receipt_observation.effective_paths
        == applied.operation_observation.snapshot.observed_paths
    )
    assert applied.transition_account.receipt_footprint is not None
    assert (
        applied.transition_account.receipt_footprint.changed_paths
        != applied.transition_account.receipt_observation.effective_paths
    )

    before_projection = _project_insert_state(before_state)
    after_projection = _project_insert_state(applied.new_state)
    binding = bind_cnf_operation_account(
        operation=operation,
        operation_account=applied.transition_account,
        before_projection=before_projection.projection,
        after_projection=after_projection.projection,
    )

    assert binding.status is CNFOperationAccountBindingStatus.BOUND
    assert binding.transition_account is not None
    result = check_cnf_operation_congruence(
        CNFCongruenceRequest(
            before_projection=before_projection.projection,
            after_projection=after_projection.projection,
            outcome=applied.outcome,
            transition_account=binding.transition_account,
            operation_account=applied.transition_account,
        )
    )
    assert result.status is CNFCongruenceStatus.MATCHED, result.residuals
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False


def test_cnf4_bridge_qualifies_real_apply_seam_declared_noop() -> None:
    """A typed idempotent no-op is a closed, equal-state CNF4 witness."""

    before_state, operation, applied = _apply_declared_noop()
    assert not applied.applied
    assert applied.transition_account.qualified()
    before_projection = _project_replace_state(before_state)
    after_projection = _project_replace_state(applied.new_state)
    assert before_projection.projection.cnf_root() == after_projection.projection.cnf_root()

    binding = bind_cnf_operation_account(
        operation=operation,
        operation_account=applied.transition_account,
        before_projection=before_projection.projection,
        after_projection=after_projection.projection,
    )

    assert binding.status is CNFOperationAccountBindingStatus.BOUND
    assert binding.transition_account is not None
    result = check_cnf_operation_congruence(
        CNFCongruenceRequest(
            before_projection=before_projection.projection,
            after_projection=after_projection.projection,
            outcome=applied.outcome,
            transition_account=binding.transition_account,
            operation_account=applied.transition_account,
        )
    )
    assert result.status is CNFCongruenceStatus.MATCHED, result.residuals
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False


def test_cnf4_declared_noop_rejects_changed_projection() -> None:
    before_state, operation, applied = _apply_declared_noop()
    before_projection = _project_replace_state(before_state)
    changed_state = replace(
        applied.new_state,
        children=(replace(applied.new_state.children[0], text="changed"),),
    )
    after_projection = _project_replace_state(changed_state)

    binding = bind_cnf_operation_account(
        operation=operation,
        operation_account=applied.transition_account,
        before_projection=before_projection.projection,
        after_projection=after_projection.projection,
    )

    assert binding.status is CNFOperationAccountBindingStatus.BLOCKED
    assert any(
        item.code is CNFCongruenceResidualCode.NOOP_PROJECTION_MISMATCH
        for item in binding.residuals
    )


def test_cnf4_declared_noop_rejects_changed_state_head() -> None:
    before_state, operation, applied = _apply_declared_noop()
    before_projection = _project_replace_state(before_state)
    after_projection = _project_replace_state(applied.new_state)
    bad_outcome = replace(applied.outcome, after_state_head=_root("forged-after-head"))
    bad_account = replace(
        applied.transition_account,
        outcome=bad_outcome,
        account_root="",
    )

    binding = bind_cnf_operation_account(
        operation=operation,
        operation_account=bad_account,
        before_projection=before_projection.projection,
        after_projection=after_projection.projection,
    )

    assert binding.status is CNFOperationAccountBindingStatus.BLOCKED
    assert any(
        item.code is CNFCongruenceResidualCode.NOOP_STATE_HEAD_MISMATCH
        for item in binding.residuals
    )


def test_cnf4_declared_noop_rejects_tampered_noop_witness() -> None:
    before_state, operation, applied = _apply_declared_noop()
    before_projection = _project_replace_state(before_state)
    after_projection = _project_replace_state(applied.new_state)
    bad_record = NoOpRecord(
        rule_id="cnf4.idempotent_replace.v1",
        reason_code="tampered",
    )
    object.__setattr__(bad_record, "idempotent", False)
    bad_outcome = replace(applied.outcome, no_op_record=bad_record)
    bad_account = replace(
        applied.transition_account,
        outcome=bad_outcome,
        account_root="",
    )

    binding = bind_cnf_operation_account(
        operation=operation,
        operation_account=bad_account,
        before_projection=before_projection.projection,
        after_projection=after_projection.projection,
    )

    assert binding.status is CNFOperationAccountBindingStatus.BLOCKED
    assert any(
        item.code is CNFCongruenceResidualCode.NOOP_RECORD_NOT_IDEMPOTENT
        for item in binding.residuals
    )


def test_cnf4_declared_noop_rejects_receipt_claim() -> None:
    before_state, operation, applied = _apply_declared_noop()
    before_projection = _project_replace_state(before_state)
    after_projection = _project_replace_state(applied.new_state)
    bad_outcome = replace(applied.outcome, receipt_present=True)
    bad_account = replace(
        applied.transition_account,
        outcome=bad_outcome,
        account_root="",
    )

    binding = bind_cnf_operation_account(
        operation=operation,
        operation_account=bad_account,
        before_projection=before_projection.projection,
        after_projection=after_projection.projection,
    )

    assert binding.status is CNFOperationAccountBindingStatus.BLOCKED
    assert any(
        item.code is CNFCongruenceResidualCode.NOOP_RECEIPT_PRESENT
        for item in binding.residuals
    )


def test_cnf4_declared_noop_checker_requires_neutral_account() -> None:
    before_state, operation, applied = _apply_declared_noop()
    before_projection = _project_replace_state(before_state)
    after_projection = _project_replace_state(applied.new_state)
    binding = bind_cnf_operation_account(
        operation=operation,
        operation_account=applied.transition_account,
        before_projection=before_projection.projection,
        after_projection=after_projection.projection,
    )
    assert binding.transition_account is not None

    result = check_cnf_operation_congruence(
        CNFCongruenceRequest(
            before_projection=before_projection.projection,
            after_projection=after_projection.projection,
            outcome=applied.outcome,
            transition_account=binding.transition_account,
        )
    )

    assert result.status is CNFCongruenceStatus.MISMATCH
    assert any(
        item.code is CNFCongruenceResidualCode.NOOP_OPERATION_ACCOUNT_MISSING
        for item in result.residuals
    )


def test_cnf4_bridge_keeps_unsafe_operation_and_strict_projection_blocked() -> None:
    before_state = _replace_state("old")
    operation = _replace_operation()
    applied = apply_op(
        before_state,
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="cnf4-production-seam",
            materializer=_replace_materializer,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )
    changed_after = replace(
        applied.new_state,
        children=(replace(applied.new_state.children[0], attrs={"future": "opaque"}),),
    )
    before_projection = _project_replace_state(before_state)
    after_projection = _project_replace_state(changed_after)
    assert after_projection.projection.status == "blocked"
    binding = bind_cnf_operation_account(
        operation=operation,
        operation_account=applied.transition_account,
        before_projection=before_projection.projection,
        after_projection=after_projection.projection,
    )
    assert binding.status is CNFOperationAccountBindingStatus.BLOCKED
    assert binding.transition_account is None
    assert any(
        item.code is CNFCongruenceResidualCode.AFTER_BLOCKED
        for item in binding.residuals
    )

    unsupported = replace(operation, action=StructuralAction.REPEAL, payload=None)
    unsupported_binding = bind_cnf_operation_account(
        operation=unsupported,
        operation_account=applied.transition_account,
        before_projection=before_projection.projection,
        after_projection=after_projection.projection,
    )
    assert unsupported_binding.status is CNFOperationAccountBindingStatus.BLOCKED
    assert any(
        item.code is CNFCongruenceResidualCode.OPERATION_FAMILY_UNSUPPORTED
        for item in unsupported_binding.residuals
    )


def test_cnf4_bridge_rejects_foreign_operation_identity() -> None:
    before_state = _replace_state("old")
    operation = _replace_operation()
    applied = apply_op(
        before_state,
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="cnf4-production-seam",
            materializer=_replace_materializer,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )
    assert applied.applied
    before_projection = _project_replace_state(before_state)
    after_projection = _project_replace_state(applied.new_state)
    foreign_operation = replace(
        operation,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="foreign"),
    )

    binding = bind_cnf_operation_account(
        operation=foreign_operation,
        operation_account=applied.transition_account,
        before_projection=before_projection.projection,
        after_projection=after_projection.projection,
    )

    assert binding.status is CNFOperationAccountBindingStatus.BLOCKED
    assert any(
        item.code is CNFCongruenceResidualCode.EFFECT_ID_MISMATCH
        for item in binding.residuals
    )
