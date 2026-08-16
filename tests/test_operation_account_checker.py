"""CO7 independent reconstruction checks for neutral operation accounts."""

from __future__ import annotations

from dataclasses import replace
from typing import cast

import pytest

from lawvm.core import tree_ops
from lawvm.core.apply_seam import ApplyProfile, MaterializeResult, apply_op
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.mutation_boundary import diff_ir_paths_identity_pruned
from lawvm.core.operation_calculus import (
    NoOpRecord,
    OperationOutcomeResidual,
    OperationOutcomeSubtype,
)
from lawvm.core.operation_account import (
    AccountResidual,
    AccountResidualCode,
    DeclaredFootprint,
    FootprintComparison,
    NeutralTransitionAccount,
    ObservedFootprint,
    ReceiptObservationRelation,
    ReceiptObservationRule,
    build_neutral_transition_account,
)
from lawvm.core.operation_account_checker import (
    OperationAccountCheckCode,
    OperationAccountCheckInput,
    OperationAccountCheckResidual,
    OperationAccountCheckResult,
    OperationAccountCheckStatus,
    ObservationPathFrame,
    ObservationPathFrameKind,
    OperationObservationCheckInput,
    OperationObservationSnapshot,
    check_operation_account,
    check_operation_observations,
)
from lawvm.core.provenance import compute_source_anchor
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.substrate.canonical_json import JsonValue, semantic_hash


def _operation(
    action: StructuralAction = StructuralAction.REPLACE,
    *,
    label: str = "1",
    op_id: str = "op-1",
    text: str = "new",
) -> LegalOperation:
    clause = f"{action.value} section {label}"
    raw = clause.encode("utf-8")
    anchor = compute_source_anchor(
        source_artifact_id="fixture.xml",
        raw_bytes=raw,
        clause_text=clause,
    )
    assert anchor is not None
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=action,
        target=LegalAddress(path=(("section", label),)),
        payload=(
            None
            if action is StructuralAction.REPEAL
            else IRNode(kind=IRNodeKind.SECTION, label=label, text=text)
        ),
        source=OperationSource(
            statute_id="fixture/2026",
            effective="2026-01-01",
            raw_text=clause,
            source_anchor=anchor,
        ),
    )


def _before() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
    )


def _materialize(before: IRNode, operation: LegalOperation) -> MaterializeResult[IRNode]:
    if operation.action is StructuralAction.INSERT:
        assert operation.payload is not None
        return MaterializeResult(
            new_state=replace(
                before,
                children=(*before.children, operation.payload),
            )
        )
    path = tree_ops.find(before, "section", operation.target.leaf_label())
    assert path is not None
    if operation.action is StructuralAction.REPEAL:
        target_kind = operation.target.leaf_kind()
        target_label = operation.target.leaf_label()
        return MaterializeResult(
            new_state=replace(
                before,
                children=tuple(
                    child
                    for child in before.children
                    if not (
                        str(child.kind) == str(target_kind)
                        and (child.label or "") == target_label
                    )
                ),
            )
        )
    assert operation.payload is not None
    return MaterializeResult(
        new_state=tree_ops.replace_at(before, path, operation.payload)
    )


def _account() -> tuple[LegalOperation, NeutralTransitionAccount]:
    operation = _operation()
    applied = apply_op(
        _before(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic",
            materializer=_materialize,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )
    assert applied.write_receipt is not None
    account = build_neutral_transition_account(
        operation=operation,
        identity=applied.operation_identity,
        outcome=applied.outcome,
        declared_footprint=DeclaredFootprint.from_operation(operation),
        observed_footprint=ObservedFootprint(
            changed_paths=applied.write_receipt.declared_footprint,
            source="tree_diff",
        ),
        receipt=applied.write_receipt,
    )
    return operation, account


def _independent_snapshot(
    operation: LegalOperation,
    account: NeutralTransitionAccount,
) -> OperationObservationSnapshot:
    before = _before()
    after = _materialize(before, operation).new_state
    assert after is not None
    receipt = account.receipt
    return OperationObservationSnapshot(
        observed_paths=diff_ir_paths_identity_pruned(before, after),
        before_state_head=semantic_hash(cast(JsonValue, before.to_jsonable_dict())),
        after_state_head=semantic_hash(cast(JsonValue, after.to_jsonable_dict())),
        receipt_op_id=receipt.op_id if receipt is not None else None,
        receipt_paths=receipt.declared_footprint if receipt is not None else (),
        outcome_residuals=(),
        outcome_subtype=account.outcome.subtype,
        lineage_event_ids=account.lineage_event_ids,
    )


def test_operation_account_carriers_reject_positional_semantics() -> None:
    _operation_value, account = _account()
    declared = account.declared_footprint
    observed = account.observed_footprint
    comparison = account.footprint_comparison
    relation = ReceiptObservationRelation(
        producer_paths=(),
        effective_paths=(),
        rule=ReceiptObservationRule.PARENT_CHILD_LIST,
    )
    residual = AccountResidual(
        code=AccountResidualCode.NOOP_RECORD_MISSING,
        detail="synthetic residual",
        source="account",
    )

    carriers = (
        AccountResidual,
        ReceiptObservationRelation,
        DeclaredFootprint,
        ObservedFootprint,
        FootprintComparison,
        NeutralTransitionAccount,
    )
    for carrier in carriers:
        assert not hasattr(carrier, "__match_args__")
    for value in (residual, relation, declared, observed, comparison, account):
        assert not hasattr(value, "__dict__")

    with pytest.raises(TypeError):
        AccountResidual(  # ty: ignore[missing-argument]
            AccountResidualCode.NOOP_RECORD_MISSING,  # ty: ignore[too-many-positional-arguments]
            "detail",
            "account",
        )
    with pytest.raises(TypeError):
        ReceiptObservationRelation(  # ty: ignore[missing-argument]
            (),  # ty: ignore[too-many-positional-arguments]
            (),
            ReceiptObservationRule.PARENT_CHILD_LIST,
        )


def test_observation_checker_carriers_reject_positional_semantics() -> None:
    _operation_value, account = _account()
    snapshot = _independent_snapshot(_operation_value, account)
    result = OperationAccountCheckResult(
        status=OperationAccountCheckStatus.VERIFIED,
        effect_id="effect-1",
        occurrence_id=None,
        expected_account_root=account.account_root,
        supplied_account_root=account.account_root,
        residuals=(),
    )
    checker_residual = OperationAccountCheckResidual(
        code=OperationAccountCheckCode.ACTION_UNSUPPORTED,
        detail="synthetic checker residual",
    )

    carriers = (
        ObservationPathFrame,
        OperationObservationSnapshot,
        OperationObservationCheckInput,
        OperationAccountCheckInput,
        OperationAccountCheckResidual,
        OperationAccountCheckResult,
    )
    for carrier in carriers:
        assert not hasattr(carrier, "__match_args__")
    for value in (
        ObservationPathFrame.operation_relative(),
        snapshot,
        OperationObservationCheckInput(operation=_operation_value, observation=snapshot),
        OperationAccountCheckInput(operation=_operation_value, account=account),
        checker_residual,
        result,
    ):
        assert not hasattr(value, "__dict__")

    with pytest.raises(TypeError):
        ObservationPathFrame(
            ObservationPathFrameKind.OPERATION_RELATIVE,  # ty: ignore[too-many-positional-arguments]
        )
    with pytest.raises(TypeError):
        OperationObservationSnapshot(  # ty: ignore[missing-argument]
            (),  # ty: ignore[too-many-positional-arguments]
            "sha256:" + "0" * 64,
            "sha256:" + "1" * 64,
        )
    with pytest.raises(TypeError):
        OperationObservationCheckInput(  # ty: ignore[missing-argument]
            _operation_value,  # ty: ignore[too-many-positional-arguments]
            snapshot,
        )
    with pytest.raises(TypeError):
        OperationAccountCheckInput(  # ty: ignore[missing-argument]
            _operation_value,  # ty: ignore[too-many-positional-arguments]
            account,
        )
    with pytest.raises(TypeError):
        OperationAccountCheckResult(  # ty: ignore[missing-argument]
            OperationAccountCheckStatus.VERIFIED,  # ty: ignore[too-many-positional-arguments]
            "effect-1",
            None,
            account.account_root,
            account.account_root,
            (),
        )
    with pytest.raises(TypeError):
        OperationAccountCheckResidual(  # ty: ignore[missing-argument]
            OperationAccountCheckCode.ACTION_UNSUPPORTED,  # ty: ignore[too-many-positional-arguments]
            "synthetic checker residual",
        )


def test_independent_checker_reconstructs_clean_whole_node_account() -> None:
    operation, account = _account()
    result = check_operation_account(
        OperationAccountCheckInput(operation=operation, account=account)
    )
    assert result.status is OperationAccountCheckStatus.VERIFIED
    assert result.verified
    assert result.expected_account_root == account.account_root
    assert result.replay_authorized is False


def test_checker_does_not_trust_producer_root_or_caller_shape() -> None:
    operation, account = _account()
    object.__setattr__(account, "account_root", "sha256:" + "0" * 64)
    result = check_operation_account(
        OperationAccountCheckInput(operation=operation, account=account)
    )
    assert result.status is OperationAccountCheckStatus.UNCHECKABLE
    assert any(
        item.code is OperationAccountCheckCode.ACCOUNT_ROOT_MISMATCH
        for item in result.residuals
    )


def test_checker_rejects_outcome_identity_foreign_to_account_identity() -> None:
    operation, account = _account()
    foreign_identity = replace(
        account.identity,
        effect_id=account.identity.effect_id + ":foreign",
    )
    forged_outcome = replace(account.outcome, operation_identity=foreign_identity)
    # Bypass the constructor guard only to exercise the independent checker;
    # recompute the supplied account root coherently so the identity residual
    # cannot be hidden behind a stale-root diagnostic.
    object.__setattr__(account, "outcome", forged_outcome)
    object.__setattr__(
        account,
        "account_root",
        semantic_hash(cast(JsonValue, account._root_projection())),
    )
    result = check_operation_account(
        OperationAccountCheckInput(operation=operation, account=account)
    )
    assert result.status is OperationAccountCheckStatus.UNCHECKABLE
    assert any(
        item.code is OperationAccountCheckCode.OUTCOME_IDENTITY_MISMATCH
        for item in result.residuals
    )


def test_unsupported_action_stays_unsupported_even_with_matching_typed_account() -> None:
    operation, account = _account()
    unsupported = replace(operation, action=StructuralAction.META)
    result = check_operation_account(
        OperationAccountCheckInput(operation=unsupported, account=account)
    )
    assert result.status is OperationAccountCheckStatus.UNSUPPORTED
    assert any(
        item.code is OperationAccountCheckCode.ACTION_UNSUPPORTED
        for item in result.residuals
    )


def test_replace_with_text_patch_stays_unsupported_as_a_distinct_family() -> None:
    """The checker must consume the canonical family shape, not action alone."""

    operation = replace(
        _operation(op_id="op-text-patch-family"),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old"),
            replacement="new",
        ),
    )
    applied = apply_op(
        _before(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic-text-patch-family",
            materializer=_materialize,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )

    capture = applied.operation_observation
    assert capture is not None
    assert capture.check.status is OperationAccountCheckStatus.UNSUPPORTED
    assert any(
        item.code is OperationAccountCheckCode.ACTION_UNSUPPORTED
        and "patch_text" in item.detail
        for item in capture.check.residuals
    )

    account_result = check_operation_account(
        OperationAccountCheckInput(
            operation=operation,
            account=applied.transition_account,
        )
    )
    assert account_result.status is OperationAccountCheckStatus.UNSUPPORTED
    assert any(
        item.code is OperationAccountCheckCode.ACTION_UNSUPPORTED
        and "patch_text" in item.detail
        for item in account_result.residuals
    )


def test_observation_checker_reconstructs_from_independent_state_diff() -> None:
    operation, account = _account()
    snapshot = _independent_snapshot(operation, account)
    result = check_operation_observations(
        OperationObservationCheckInput(
            operation=operation,
            observation=snapshot,
            supplied_account_root=account.account_root,
        )
    )

    assert result.status is OperationAccountCheckStatus.VERIFIED
    assert result.expected_account_root == account.account_root
    assert result.replay_authorized is False


def test_observation_checker_qualifies_live_apply_with_independent_audit_snapshot() -> None:
    operation = _operation()
    applied = apply_op(
        _before(),
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic",
            materializer=_materialize,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )
    assert applied.new_state is not None
    assert applied.write_receipt is not None
    audit = applied.transition_account.observed_audit
    assert audit is not None
    snapshot = OperationObservationSnapshot(
        observed_paths=diff_ir_paths_identity_pruned(_before(), applied.new_state),
        before_state_head=semantic_hash(
            cast(JsonValue, _before().to_jsonable_dict())
        ),
        after_state_head=semantic_hash(
            cast(JsonValue, applied.new_state.to_jsonable_dict())
        ),
        receipt_op_id=applied.write_receipt.op_id,
        receipt_paths=applied.write_receipt.declared_footprint,
        audit_status=audit.audit_status,
        outcome_residuals=applied.outcome.residuals,
        outcome_subtype=applied.outcome.subtype,
    )
    result = check_operation_observations(
        OperationObservationCheckInput(
            operation=operation,
            observation=snapshot,
            supplied_account_root=applied.transition_account.account_root,
        )
    )

    assert result.status is OperationAccountCheckStatus.VERIFIED


def test_observation_checker_does_not_use_mutated_producer_account_as_actual() -> None:
    operation, account = _account()
    object.__setattr__(
        account,
        "observed_footprint",
        ObservedFootprint(changed_paths=((('section', '99'),),), source="tree_diff"),
    )
    result = check_operation_observations(
        OperationObservationCheckInput(
            operation=operation,
            observation=_independent_snapshot(operation, account),
            supplied_account_root=account.account_root,
        )
    )

    assert result.status is OperationAccountCheckStatus.VERIFIED
    assert result.residuals == ()


def test_observation_checker_rejects_receipt_only_source() -> None:
    operation, account = _account()
    snapshot = _independent_snapshot(operation, account)
    receipt_only = replace(snapshot, source="char_span")
    result = check_operation_observations(
        OperationObservationCheckInput(operation=operation, observation=receipt_only)
    )

    assert result.status is OperationAccountCheckStatus.UNCHECKABLE
    assert any(
        item.code is OperationAccountCheckCode.OBSERVATION_SOURCE_UNINDEPENDENT
        for item in result.residuals
    )


def test_observation_checker_requires_typed_disposition_witness() -> None:
    operation, _account_value = _account()
    snapshot = OperationObservationSnapshot(
        observed_paths=(),
        before_state_head="sha256:before",
        after_state_head="sha256:after",
    )
    result = check_operation_observations(
        OperationObservationCheckInput(operation=operation, observation=snapshot)
    )

    assert result.status is OperationAccountCheckStatus.UNCHECKABLE
    assert any(
        item.code is OperationAccountCheckCode.OBSERVATION_DISPOSITION_UNRESOLVED
        for item in result.residuals
    )


def test_observation_checker_conserves_forged_subtype_after_carrier_guard() -> None:
    operation, account = _account()
    forged = replace(
        _independent_snapshot(operation, account),
        outcome_subtype=OperationOutcomeSubtype.DECLARED_NOOP,
    )

    result = check_operation_observations(
        OperationObservationCheckInput(operation=operation, observation=forged)
    )

    assert result.status is OperationAccountCheckStatus.UNCHECKABLE
    assert any(
        item.code is OperationAccountCheckCode.OBSERVATION_SUBTYPE_MISMATCH
        for item in result.residuals
    )


def test_observation_checker_rejects_noncanonical_state_heads() -> None:
    operation, account = _account()
    snapshot = _independent_snapshot(operation, account)
    malformed = replace(
        snapshot,
        before_state_head="before-state",
        after_state_head="after-state",
    )

    result = check_operation_observations(
        OperationObservationCheckInput(operation=operation, observation=malformed)
    )

    assert result.status is OperationAccountCheckStatus.UNCHECKABLE
    assert sum(
        item.code is OperationAccountCheckCode.OBSERVATION_STATE_HEAD_INVALID
        for item in result.residuals
    ) == 2


def test_independent_checker_qualifies_insert_at_parent_child_list_boundary() -> None:
    operation = _operation(
        StructuralAction.INSERT,
        label="2",
        op_id="op-insert",
        text="inserted",
    )
    before = _before()
    after = _materialize(before, operation).new_state
    assert after is not None
    receipt = apply_op(
        before,
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic",
            materializer=_materialize,
            boundary_mode="off",
            emit_receipts=True,
        ),
    ).write_receipt
    assert receipt is not None
    snapshot = OperationObservationSnapshot(
        observed_paths=diff_ir_paths_identity_pruned(before, after),
        before_state_head=semantic_hash(cast(JsonValue, before.to_jsonable_dict())),
        after_state_head=semantic_hash(cast(JsonValue, after.to_jsonable_dict())),
        receipt_op_id=receipt.op_id,
        # The producer receipt currently names the inserted legal target,
        # while the independent structural diff is conservatively rooted at
        # the parent child-list.  Feed the checker the independently observed
        # receipt claim here; a separate regression below proves that it
        # rejects the producer's mismatched claim rather than forgiving it.
        receipt_paths=diff_ir_paths_identity_pruned(before, after),
        audit_status="clean",
        outcome_subtype=OperationOutcomeSubtype.LANDED,
    )

    result = check_operation_observations(
        OperationObservationCheckInput(operation=operation, observation=snapshot)
    )

    assert result.status is OperationAccountCheckStatus.VERIFIED
    assert result.residuals == ()


def test_live_insert_receipt_granularity_mismatch_remains_typed_blocker() -> None:
    operation = _operation(
        StructuralAction.INSERT,
        label="2",
        op_id="op-insert-receipt-mismatch",
        text="inserted",
    )
    before = _before()
    after = _materialize(before, operation).new_state
    assert after is not None
    receipt = apply_op(
        before,
        operation,
        provenance=None,
        profile=ApplyProfile(
            jurisdiction="synthetic",
            materializer=_materialize,
            boundary_mode="off",
            emit_receipts=True,
        ),
    ).write_receipt
    assert receipt is not None
    observed_paths = diff_ir_paths_identity_pruned(before, after)
    snapshot = OperationObservationSnapshot(
        observed_paths=observed_paths,
        before_state_head=semantic_hash(cast(JsonValue, before.to_jsonable_dict())),
        after_state_head=semantic_hash(cast(JsonValue, after.to_jsonable_dict())),
        receipt_op_id=receipt.op_id,
        receipt_paths=receipt.declared_footprint,
        audit_status="violation",
        outcome_subtype=OperationOutcomeSubtype.LANDED,
    )
    result = check_operation_observations(
        OperationObservationCheckInput(operation=operation, observation=snapshot)
    )
    assert result.status is OperationAccountCheckStatus.UNCHECKABLE
    assert any(
        item.code is OperationAccountCheckCode.AUDIT_VIOLATION
        for item in result.residuals
    )


def test_independent_checker_qualifies_repeal_at_parent_child_list_boundary() -> None:
    operation = _operation(
        StructuralAction.REPEAL,
        label="1",
        op_id="op-repeal",
    )
    before = _before()
    after = _materialize(before, operation).new_state
    assert after is not None
    snapshot = OperationObservationSnapshot(
        observed_paths=diff_ir_paths_identity_pruned(before, after),
        before_state_head=semantic_hash(cast(JsonValue, before.to_jsonable_dict())),
        after_state_head=semantic_hash(cast(JsonValue, after.to_jsonable_dict())),
        receipt_op_id=operation.op_id,
        receipt_paths=((),),
        audit_status="clean",
        outcome_subtype=OperationOutcomeSubtype.LANDED,
    )

    result = check_operation_observations(
        OperationObservationCheckInput(operation=operation, observation=snapshot)
    )

    assert result.status is OperationAccountCheckStatus.VERIFIED
    assert result.residuals == ()


def test_independent_checker_requires_equal_heads_for_declared_noop() -> None:
    operation = _operation()
    head = semantic_hash(cast(JsonValue, _before().to_jsonable_dict()))
    snapshot = OperationObservationSnapshot(
        observed_paths=(),
        before_state_head=head,
        after_state_head=head,
        no_op_record=NoOpRecord(
            rule_id="synthetic.idempotent_replace",
            reason_code="target_already_has_payload",
        ),
        outcome_subtype=OperationOutcomeSubtype.DECLARED_NOOP,
    )
    clean = check_operation_observations(
        OperationObservationCheckInput(operation=operation, observation=snapshot)
    )
    assert clean.status is OperationAccountCheckStatus.VERIFIED

    changed_head = replace(
        snapshot,
        after_state_head=semantic_hash(
            cast(JsonValue, replace(_before(), children=()).to_jsonable_dict())
        ),
    )
    rejected = check_operation_observations(
        OperationObservationCheckInput(operation=operation, observation=changed_head)
    )
    assert rejected.status is OperationAccountCheckStatus.UNCHECKABLE
    assert any(
        item.code is OperationAccountCheckCode.OBSERVATION_STATE_HEAD_MISMATCH
        for item in rejected.residuals
    )


def test_independent_checker_reconstructs_rejection_without_calling_replay() -> None:
    operation = _operation(op_id="op-rejected")
    head = semantic_hash(cast(JsonValue, _before().to_jsonable_dict()))
    snapshot = OperationObservationSnapshot(
        observed_paths=(),
        before_state_head=head,
        after_state_head=head,
        outcome_residuals=(
            OperationOutcomeResidual(
                code="target_unresolved",
                detail="synthetic target was deliberately not present",
                source="state",
            ),
        ),
        outcome_subtype=OperationOutcomeSubtype.INVARIANT_REJECTED,
    )

    result = check_operation_observations(
        OperationObservationCheckInput(operation=operation, observation=snapshot)
    )

    assert result.status is OperationAccountCheckStatus.VERIFIED
    assert result.expected_account_root is not None
    assert result.replay_authorized is False
