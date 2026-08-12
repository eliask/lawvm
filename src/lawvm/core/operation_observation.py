"""Apply-owned primitive observations for the bounded CO7 qualification lane.

The universal apply seam already has a producer-side
``NeutralTransitionAccount``.  That account is useful evidence, but composing
it is not an independent observation.  This module owns the small production
capture needed by the CO7 checker: it recomputes tree changed paths and state
heads from the before/after states, carries only typed no-op/rejection facts,
and then invokes :mod:`lawvm.core.operation_account_checker`.

The capture is deliberately limited to ``IRNode``/``IRStatute`` states and the
whole-node ``replace``/``insert``/``repeal`` family.  Other state lanes remain
typed residuals in the checker rather than receiving a guessed structural
projection.  A receipt is a producer claim, not actual state evidence.  The
one known insert/repeal shape difference (a receipt names the child while a
tree diff names its parent child-list) is handled here by a named, exact
relation rule.  The raw and effective receipt paths are both retained.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, cast

from lawvm.core.ir import IRNode, IRStatute, LegalOperation
from lawvm.core.mutation_boundary import (
    TreePath,
    TreePaths,
    diff_ir_paths_identity_pruned,
    validate_tree_path,
)
from lawvm.core.operation_account_checker import (
    OperationAccountCheckResult,
    OperationAccountCheckStatus,
    OperationObservationCheckInput,
    OperationObservationSnapshot,
    ObservationPathFrame,
    check_operation_observations,
)
from lawvm.core.operation_account import (
    RECEIPT_PARENT_CHILD_LIST_RULE_ID,
    ReceiptObservationRule,
)
from lawvm.core.operation_calculus import (
    NoOpRecord,
    OperationOutcomeResidual,
    OperationOutcomeSubtype,
    StateHeadMemo,
)
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.statute_tree_paths import (
    diff_ir_statute_paths_identity_pruned,
    rooted_tree_path_from_legal_address,
)
from lawvm.core.write_receipt import WriteReceipt
from lawvm.substrate.canonical_json import JsonValue, semantic_hash

__all__ = [
    "OPERATION_OBSERVATION_CAPTURE_RULE_ID",
    "RECEIPT_PARENT_CHILD_LIST_RULE_ID",
    "ObservationCaptureSource",
    "ReceiptObservationRule",
    "ReceiptObservationBinding",
    "OperationObservationCapture",
    "capture_operation_observation",
]


OPERATION_OBSERVATION_CAPTURE_RULE_ID = (
    "core.operation_observation.capture.apply_tree_diff.v1"
)


class ObservationCaptureSource(StrEnum):
    """The fixed source lane owned by this production capture."""

    APPLY_TREE_DIFF = "apply_seam_tree_diff"


def _validated_paths(paths: TreePaths, *, field_name: str) -> TreePaths:
    if type(paths) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple[TreePath, ...]")
    seen: set[TreePath] = set()
    normalized: list[TreePath] = []
    for index, path in enumerate(paths):
        if type(path) is not tuple:
            raise TypeError(f"{field_name}[{index}] must be exactly tuple")
        issues = validate_tree_path(path, field_name=f"{field_name}[{index}]")
        if issues:
            raise ValueError("; ".join(issues))
        if path in seen:
            raise ValueError(f"{field_name}[{index}] duplicates an earlier path")
        seen.add(path)
        normalized.append(path)
    return tuple(normalized)


@dataclass(frozen=True, slots=True)
class ReceiptObservationBinding:
    """Producer receipt claim and its exact observation-side projection.

    ``producer_paths`` are never replaced or rewritten.  ``effective_paths``
    are the paths handed to the independent checker.  A differing pair is
    legal only under :attr:`ReceiptObservationRule.PARENT_CHILD_LIST`, whose
    exact relation is checked by :func:`capture_operation_observation`.
    """

    receipt_op_id: str | None
    producer_paths: TreePaths
    observed_paths: TreePaths
    effective_paths: TreePaths
    rule: ReceiptObservationRule | None = None

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name in (
            "producer_paths",
            "observed_paths",
            "effective_paths",
        ):
            object.__setattr__(
                self,
                field_name,
                _validated_paths(getattr(self, field_name), field_name=field_name),
            )
        if self.receipt_op_id is not None and (
            type(self.receipt_op_id) is not str or not self.receipt_op_id.strip()
        ):
            raise ValueError("receipt_op_id must be non-empty text or None")
        if self.rule is not None and type(self.rule) is not ReceiptObservationRule:
            raise TypeError("rule must be ReceiptObservationRule or None")
        if (
            self.rule is None
            and self.producer_paths != self.effective_paths
            and not (self.receipt_op_id is None and not self.effective_paths)
        ):
            raise ValueError(
                "receipt projection divergence requires a named observation rule"
            )
        if self.rule is ReceiptObservationRule.PARENT_CHILD_LIST:
            if self.effective_paths != self.observed_paths:
                raise ValueError(
                    "parent-child-list receipt rule must project to observed paths"
                )

    @property
    def rule_id(self) -> str | None:
        return self.rule.value if self.rule is not None else None


@dataclass(frozen=True, slots=True)
class OperationObservationCapture:
    """One production primitive snapshot and its non-authorizing check report."""

    operation: LegalOperation
    snapshot: OperationObservationSnapshot
    receipt_binding: ReceiptObservationBinding
    check: OperationAccountCheckResult
    source: ObservationCaptureSource = ObservationCaptureSource.APPLY_TREE_DIFF
    capture_rule_id: str = OPERATION_OBSERVATION_CAPTURE_RULE_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.operation) is not LegalOperation:
            raise TypeError("operation must be exactly LegalOperation")
        if type(self.snapshot) is not OperationObservationSnapshot:
            raise TypeError("snapshot must be exactly OperationObservationSnapshot")
        if type(self.receipt_binding) is not ReceiptObservationBinding:
            raise TypeError(
                "receipt_binding must be exactly ReceiptObservationBinding"
            )
        if type(self.check) is not OperationAccountCheckResult:
            raise TypeError("check must be exactly OperationAccountCheckResult")
        if type(self.source) is not ObservationCaptureSource:
            raise TypeError("source must be ObservationCaptureSource")
        if self.capture_rule_id != OPERATION_OBSERVATION_CAPTURE_RULE_ID:
            raise ValueError("capture rule id is not caller-selectable")
        if self.snapshot.source != "tree_diff":
            raise ValueError("production operation capture requires tree_diff source")
        if self.snapshot.observed_paths != self.receipt_binding.observed_paths:
            raise ValueError("snapshot and receipt binding observed paths differ")
        expected_receipt_id = self.receipt_binding.receipt_op_id
        if self.snapshot.receipt_op_id != expected_receipt_id:
            raise ValueError("snapshot and receipt binding receipt ids differ")
        if self.snapshot.receipt_paths != self.receipt_binding.effective_paths:
            raise ValueError("snapshot and receipt binding effective paths differ")

    @property
    def qualified(self) -> bool:
        """Whether the independent checker qualified this captured attempt."""

        return self.check.status is OperationAccountCheckStatus.VERIFIED


def _state_paths(
    before_state: IRNode | IRStatute,
    after_state: IRNode | IRStatute,
) -> TreePaths:
    if type(before_state) is not type(after_state):
        raise TypeError("before and after states must have the same tree type")
    if type(before_state) is IRNode and type(after_state) is IRNode:
        return diff_ir_paths_identity_pruned(before_state, after_state)
    if type(before_state) is IRStatute and type(after_state) is IRStatute:
        return diff_ir_statute_paths_identity_pruned(before_state, after_state)
    raise TypeError("operation observation capture requires IRNode or IRStatute states")


def _state_head(
    state: IRNode | IRStatute,
    *,
    state_head_memo: StateHeadMemo | None = None,
) -> str:
    if state_head_memo is not None:
        cached = state_head_memo.lookup(state)
        if cached is not None:
            return cached
    if state_head_memo is not None:
        try:
            head = state_head_memo.canonical_head(state)
        except TypeError:
            # Preserve the incumbent projection for malformed/tampered IR
            # shapes; the bounded cache is only an exact mechanical fast path.
            head = semantic_hash(cast(JsonValue, state.to_jsonable_dict()))
    else:
        head = semantic_hash(cast(JsonValue, state.to_jsonable_dict()))
    if state_head_memo is not None:
        state_head_memo.remember(state, head)
    return head


def _operation_target_path(
    operation: LegalOperation,
    state: IRNode | IRStatute,
) -> TreePath:
    if type(state) is IRStatute:
        return rooted_tree_path_from_legal_address(operation.target)
    return tuple(
        (str(kind), str(label or "")) for kind, label in operation.target.path
    )


def _receipt_binding(
    operation: LegalOperation,
    observed_paths: TreePaths,
    receipt: WriteReceipt | None,
    *,
    state: IRNode | IRStatute,
) -> ReceiptObservationBinding:
    if receipt is None:
        return ReceiptObservationBinding(
            receipt_op_id=None,
            producer_paths=(),
            observed_paths=observed_paths,
            effective_paths=(),
        )

    producer_paths = _validated_paths(
        receipt.declared_footprint,
        field_name="receipt.declared_footprint",
    )
    receipt_op_id = receipt.op_id or None
    target_path = _operation_target_path(operation, state)
    exact_child_list_relation = (
        operation.action in {StructuralAction.INSERT, StructuralAction.REPEAL}
        and str(operation.target.special or "") != "whole_act"
        and receipt_op_id == (operation.op_id or None)
        and receipt.action == operation.action.value
        and receipt.bound_target_path == target_path
        and receipt.landed_primary_path == target_path
        and producer_paths == (target_path,)
        and observed_paths == (target_path[:-1],)
    )
    if exact_child_list_relation:
        return ReceiptObservationBinding(
            receipt_op_id=receipt_op_id,
            producer_paths=producer_paths,
            observed_paths=observed_paths,
            effective_paths=observed_paths,
            rule=ReceiptObservationRule.PARENT_CHILD_LIST,
        )
    if receipt_op_id is None:
        return ReceiptObservationBinding(
            receipt_op_id=None,
            producer_paths=producer_paths,
            observed_paths=observed_paths,
            effective_paths=(),
        )
    return ReceiptObservationBinding(
        receipt_op_id=receipt_op_id,
        producer_paths=producer_paths,
        observed_paths=observed_paths,
        effective_paths=producer_paths,
    )


def capture_operation_observation(
    operation: LegalOperation,
    before_state: IRNode | IRStatute,
    after_state: IRNode | IRStatute,
    *,
    receipt: WriteReceipt | None = None,
    no_op_record: NoOpRecord | None = None,
    outcome_residuals: tuple[OperationOutcomeResidual, ...] = (),
    outcome_subtype: OperationOutcomeSubtype | None = None,
    state_head_memo: StateHeadMemo | None = None,
) -> OperationObservationCapture:
    """Capture and independently check one tree apply transition.

    Changed paths and state heads are recomputed from the supplied states.  The
    caller supplies only already-typed outcome residue/no-op facts; this
    function never consumes a producer ``NeutralTransitionAccount`` or calls a
    materializer.  The checker report is evidence only.
    """

    if type(operation) is not LegalOperation:
        raise TypeError("operation must be exactly LegalOperation")
    if type(before_state) not in {IRNode, IRStatute} or type(after_state) is not type(
        before_state
    ):
        raise TypeError("before and after states must be matching IRNode or IRStatute")
    if receipt is not None and type(receipt) is not WriteReceipt:
        raise TypeError("receipt must be WriteReceipt or None")
    if no_op_record is not None and type(no_op_record) is not NoOpRecord:
        raise TypeError("no_op_record must be NoOpRecord or None")
    if type(outcome_residuals) is not tuple or any(
        type(value) is not OperationOutcomeResidual for value in outcome_residuals
    ):
        raise TypeError("outcome_residuals must contain OperationOutcomeResidual")
    if outcome_subtype is not None and type(outcome_subtype) is not OperationOutcomeSubtype:
        raise TypeError("outcome_subtype must be OperationOutcomeSubtype or None")

    observed_paths = _state_paths(before_state, after_state)
    binding = _receipt_binding(
        operation,
        observed_paths,
        receipt,
        state=before_state,
    )
    # OperationObservationSnapshot cannot bind paths to an empty/malformed
    # receipt operation id.  Preserve the malformed receipt in the binding but
    # hand the checker an explicitly absent claim so it reports RECEIPT_REQUIRED.
    snapshot_receipt_id = binding.receipt_op_id
    snapshot_receipt_paths = (
        binding.effective_paths if snapshot_receipt_id is not None else ()
    )
    snapshot_audit = (
        "not_provided"
        if receipt is None or snapshot_receipt_id is None
        else "clean"
        if binding.effective_paths == observed_paths
        else "violation"
    )
    snapshot = OperationObservationSnapshot(
        observed_paths=observed_paths,
        before_state_head=_state_head(
            before_state,
            state_head_memo=state_head_memo,
        ),
        after_state_head=_state_head(
            after_state,
            state_head_memo=state_head_memo,
        ),
        source="tree_diff",
        complete=True,
        receipt_op_id=snapshot_receipt_id,
        receipt_paths=snapshot_receipt_paths,
        audit_status=snapshot_audit,
        no_op_record=no_op_record,
        outcome_residuals=outcome_residuals,
        outcome_subtype=outcome_subtype,
        path_frame=(
            ObservationPathFrame.ir_statute_rooted(operation.target.root or "body")
            if type(before_state) is IRStatute
            else ObservationPathFrame.operation_relative()
        ),
    )
    check = check_operation_observations(
        OperationObservationCheckInput(operation=operation, observation=snapshot)
    )
    return OperationObservationCapture(
        operation=operation,
        snapshot=snapshot,
        receipt_binding=binding,
        check=check,
    )
