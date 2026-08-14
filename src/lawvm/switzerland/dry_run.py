"""Dry-run and receipt seam for Swiss expression-local operations."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from lawvm.core.expression_account import LegalExpressionRef
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_boundary import tree_path_from_legal_address
from lawvm.core.mutation_boundary_proof import (
    MutationBoundaryProof,
    build_per_op_transition_boundary_proof,
)
from lawvm.core.tree_ops import (
    WriteOutcome,
    insert_sorted_witnessed,
    remove_at_witnessed,
    replace_at_witnessed,
    resolve,
    resolve_required,
)
from lawvm.substrate.roots import leaf_hash
from lawvm.switzerland.lowering import CHLoweredExpressionOperation


class CHDryRunStatus(StrEnum):
    APPLIED = "applied"
    BLOCKED_TARGET = "blocked_target"
    BLOCKED_PAYLOAD = "blocked_payload"
    BLOCKED_EXPRESSION = "blocked_expression"


@dataclass(frozen=True, slots=True)
class CHExpressionState:
    expression: LegalExpressionRef
    root: IRNode
    state_root: str
    address_universe_root: str

    @classmethod
    def from_root(cls, expression: LegalExpressionRef, root: IRNode) -> "CHExpressionState":
        state_root = structural_subtree_hash(root)
        return cls(
            expression=expression,
            root=root,
            state_root=state_root,
            address_universe_root=leaf_hash("ch_address_universe", {"state_root": state_root}),
        )


@dataclass(frozen=True, slots=True)
class CHDryRunResult:
    status: CHDryRunStatus
    expression_id: str
    operation_id: str
    before_state: CHExpressionState
    after_state: CHExpressionState | None
    write_outcome: WriteOutcome | None
    residual_ids: tuple[str, ...] = ()
    dry_run_id: str = ""
    mutation_boundary_proof: MutationBoundaryProof | None = None
    migration_event_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.dry_run_id:
            object.__setattr__(
                self,
                "dry_run_id",
                leaf_hash(
                    "ch_dry_run",
                    {
                        "expression_id": self.expression_id,
                        "operation_id": self.operation_id,
                        "status": self.status.value,
                        "before": self.before_state.state_root,
                        "after": self.after_state.state_root if self.after_state else None,
                        "residual_ids": list(self.residual_ids),
                        "migration_event_ids": list(self.migration_event_ids),
                    },
                ),
            )

    @property
    def clean_boundary(self) -> bool:
        return (
            self.write_outcome is not None
            and self.write_outcome.audit.audit_status == "clean"
            and self.mutation_boundary_proof is not None
            and self.mutation_boundary_proof.boundary_proof_status == "proved"
        )


def dry_run_operation(
    state: CHExpressionState,
    lowered: CHLoweredExpressionOperation,
) -> CHDryRunResult:
    """Apply one closed operation through the witnessed tree-op seam."""

    operation = lowered.operation
    if state.expression.derived_id() != lowered.expression_id:
        return CHDryRunResult(
            CHDryRunStatus.BLOCKED_EXPRESSION,
            lowered.expression_id,
            operation.op_id,
            state,
            None,
            None,
            ("ch.dry_run.expression_state_mismatch",),
        )
    if operation.payload is None and operation.action is not StructuralAction.REPEAL:
        return CHDryRunResult(
            CHDryRunStatus.BLOCKED_PAYLOAD,
            lowered.expression_id,
            operation.op_id,
            state,
            None,
            None,
            ("ch.dry_run.payload_missing",),
        )
    if operation.action not in {
        StructuralAction.INSERT,
        StructuralAction.REPEAL,
        StructuralAction.REPLACE,
    }:
        return CHDryRunResult(
            CHDryRunStatus.BLOCKED_TARGET,
            lowered.expression_id,
            operation.op_id,
            state,
            None,
            None,
            (f"ch.dry_run.action_unsupported:{operation.action.value}",),
        )
    path = tree_path_from_legal_address(operation.target)
    if operation.action is StructuralAction.INSERT:
        if resolve(state.root, path) is not None:
            return CHDryRunResult(
                CHDryRunStatus.BLOCKED_TARGET,
                lowered.expression_id,
                operation.op_id,
                state,
                None,
                None,
                ("ch.dry_run.insert_target_occupied",),
            )
        try:
            resolve_required(state.root, path[:-1])
        except (KeyError, ValueError) as exc:
            return CHDryRunResult(
                CHDryRunStatus.BLOCKED_TARGET,
                lowered.expression_id,
                operation.op_id,
                state,
                None,
                None,
                (f"ch.dry_run.insert_parent_unresolved:{type(exc).__name__}",),
            )
        payload = operation.payload
        if payload is None:
            raise AssertionError("insert operation payload was not validated")
        outcome = insert_sorted_witnessed(
            state.root,
            path[:-1],
            payload,
            op_id=operation.op_id,
            helper="ch.switzerland.insert.insert_sorted_witnessed",
        )
    elif operation.action is StructuralAction.REPEAL:
        try:
            resolve_required(state.root, path)
        except (KeyError, ValueError) as exc:
            return CHDryRunResult(
                CHDryRunStatus.BLOCKED_TARGET,
                lowered.expression_id,
                operation.op_id,
                state,
                None,
                None,
                (f"ch.dry_run.target_unresolved:{type(exc).__name__}",),
            )
        outcome = remove_at_witnessed(
            state.root,
            path,
            op_id=operation.op_id,
            helper="ch.switzerland.repeal.remove_at_witnessed",
        )
    else:
        try:
            resolve_required(state.root, path)
        except (KeyError, ValueError) as exc:
            return CHDryRunResult(
                CHDryRunStatus.BLOCKED_TARGET,
                lowered.expression_id,
                operation.op_id,
                state,
                None,
                None,
                (f"ch.dry_run.target_unresolved:{type(exc).__name__}",),
            )
        payload = operation.payload
        if payload is None:
            raise AssertionError("non-repeal operation payload was not validated")
        outcome = replace_at_witnessed(
            state.root,
            path,
            payload,
            op_id=operation.op_id,
        )
    after = CHExpressionState.from_root(state.expression, outcome.tree)
    try:
        boundary_proof = build_per_op_transition_boundary_proof(
            before=state.root,
            after=outcome.tree,
            # ``structural_subtree_hash`` is the local state-root identity
            # used by the Swiss expression state.  The shared proof factory
            # deliberately accepts only canonical content-hash carriers, so
            # bridge this representation at the proof waist without changing
            # the state-root API or inventing a second semantic root.
            before_state_root=(
                state.state_root
                if state.state_root.startswith("sha256:")
                else f"sha256:{state.state_root}"
            ),
            after_state_root=(
                after.state_root
                if after.state_root.startswith("sha256:")
                else f"sha256:{after.state_root}"
            ),
            operation=operation,
            operation_id=operation.op_id,
            operation_projection_hash=leaf_hash(
                "ch.operation_projection",
                {
                    "operation_id": operation.op_id,
                    "expression_id": lowered.expression_id,
                    "occurrence_id": lowered.occurrence_id,
                    "candidate_id": lowered.candidate_id,
                },
            ),
            jurisdiction="ch",
        )
    except (TypeError, ValueError) as exc:
        return CHDryRunResult(
            CHDryRunStatus.BLOCKED_TARGET,
            lowered.expression_id,
            operation.op_id,
            state,
            None,
            outcome,
            (f"ch.replay.mutation_boundary_proof_unavailable:{type(exc).__name__}",),
        )
    return CHDryRunResult(
        CHDryRunStatus.APPLIED,
        lowered.expression_id,
        operation.op_id,
        state,
        after,
        outcome,
        (
            ()
            if boundary_proof.boundary_proof_status == "proved"
            else ("ch.replay.mutation_boundary_violation",)
        ),
        migration_event_ids=lowered.migration_event_ids,
        mutation_boundary_proof=boundary_proof,
    )


__all__ = ["CHDryRunResult", "CHDryRunStatus", "CHExpressionState", "dry_run_operation"]
