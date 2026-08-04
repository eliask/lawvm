"""Observation-only validation for one shared structural intent slice.

This is deliberately an adapter, not a second execution algebra.  A frontend
may propose a :class:`~lawvm.core.canonical_intent.Replace`; core checks the
small shape already proven in FI and Estonia and returns a neutral
``StageResult``.  Replay and transition-account code continue to consume the
originating :class:`~lawvm.core.ir.LegalOperation` unchanged.

The adapter has no producer in the live pipeline yet.  That is intentional: the
first consumer must be qualified against both frontends before this observation
can gain any lowering or replay authority.
"""

from __future__ import annotations

from collections.abc import Iterable

from lawvm.core.canonical_intent import (
    CanonicalIntent,
    CoverageMode,
    NodeTarget,
    Replace,
)
from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.stage_result import Residual, StageResult

__all__ = ["validate_exact_node_replace_projection"]


_RESIDUAL_KIND = "canonical_intent_projection_rejected"
_SOURCE_TEXT_LIMIT = 400


def _residual(
    operation: LegalOperation,
    *,
    code: str,
    reason: str,
) -> Residual:
    """Build a self-evidencing, non-authorizing projection residual."""

    return Residual(
        kind=_RESIDUAL_KIND,
        reason=f"{code}: {reason}",
        scope=operation.op_id,
        source_unit_id=operation.source.statute_id if operation.source else "",
        text=operation.raw_text[:_SOURCE_TEXT_LIMIT],
        blocking=True,
    )


def _unsupported_riders(operation: LegalOperation) -> Iterable[tuple[str, str]]:
    """Yield populated LegalOperation riders not represented by this slice.

    Transport/evidence fields (op id, sequence, source, group and witness
    carriers) are intentionally outside this semantic observation.  These are
    the load-bearing operation riders that would otherwise be silently lost.
    """

    if operation.anchor is not None:
        yield "anchor_present", "insert anchor is not represented"
    if operation.destination is not None:
        yield "destination_present", "relocation destination is not represented"
    if operation.applicability:
        yield "applicability_present", "applicability predicates are not represented"
    if operation.text_patch is not None:
        yield "text_patch_present", "text patch is not represented"
    if operation.move_destination is not None:
        yield "move_destination_present", "move-scope destination is not represented"
    if operation.target_version_dependency is not None:
        yield "target_version_dependency_present", (
            "target-version dependency is not represented"
        )
    if operation.text_split is not None:
        yield "text_split_present", "text split is not represented"
    if operation.execution_authorization is not None:
        yield "execution_authorization_present", (
            "execution authorization is not represented by the neutral projection"
        )


def validate_exact_node_replace_projection(
    operation: LegalOperation,
    proposed_intent: CanonicalIntent,
) -> StageResult[CanonicalIntent | None]:
    """Validate an exact whole-node ``REPLACE`` projection without authority.

    The function accepts only an already-elaborated, target-shaped ``IRNode``
    proposal.  It never reparses raw text, changes the operation, or checks a
    jurisdiction's occupancy values: those values remain frontend-owned in the
    proposed ``ExecutionContract``.  Any mismatch is retained as a typed
    blocking residual, and the returned ``StageResult`` remains neutral.
    """

    if not isinstance(operation, LegalOperation):
        raise TypeError("operation must be a LegalOperation")

    residuals: list[Residual] = []
    if operation.action is not StructuralAction.REPLACE:
        residuals.append(
            _residual(
                operation,
                code="action_not_replace",
                reason=f"operation action is {operation.action.value!r}",
            )
        )
    if not isinstance(proposed_intent, Replace):
        residuals.append(
            _residual(
                operation,
                code="proposal_not_replace",
                reason="proposal is not CanonicalIntent.Replace",
            )
        )
        return StageResult(value=None, residuals=tuple(residuals))

    if not isinstance(proposed_intent.target, NodeTarget):
        residuals.append(
            _residual(
                operation,
                code="target_not_node",
                reason="proposal targets a facet rather than a whole node",
            )
        )
    elif proposed_intent.target.address != operation.target:
        residuals.append(
            _residual(
                operation,
                code="target_address_mismatch",
                reason=(
                    f"proposal target {proposed_intent.target.address} differs from "
                    f"operation target {operation.target}"
                ),
            )
        )

    if not isinstance(proposed_intent.payload, IRNode):
        residuals.append(
            _residual(
                operation,
                code="proposal_payload_not_ir_node",
                reason="proposal payload is not an elaborated IRNode",
            )
        )
    else:
        expected_kind = operation.target.leaf_kind().lower()
        actual_kind = proposed_intent.payload.kind.value.lower()
        if expected_kind and actual_kind != expected_kind:
            residuals.append(
                _residual(
                    operation,
                    code="proposal_payload_kind_mismatch",
                    reason=(
                        f"payload kind {actual_kind!r} does not match target kind "
                        f"{expected_kind!r}"
                    ),
                )
            )

    if operation.payload is None:
        residuals.append(
            _residual(
                operation,
                code="operation_payload_missing",
                reason="originating REPLACE has no structural payload",
            )
        )
    elif not isinstance(operation.payload, IRNode):
        residuals.append(
            _residual(
                operation,
                code="operation_payload_not_ir_node",
                reason="originating payload is not an IRNode",
            )
        )
    elif operation.payload.kind.value.lower() == "content":
        residuals.append(
            _residual(
                operation,
                code="operation_payload_raw_content",
                reason="CONTENT payload has not been elaborated to the target shape",
            )
        )
    elif operation.payload.kind.value.lower() != operation.target.leaf_kind().lower():
        residuals.append(
            _residual(
                operation,
                code="operation_payload_kind_mismatch",
                reason=(
                    f"payload kind {operation.payload.kind.value.lower()!r} does not "
                    f"match target kind {operation.target.leaf_kind().lower()!r}"
                ),
            )
        )

    if proposed_intent.contract.coverage is not CoverageMode.EXACT:
        residuals.append(
            _residual(
                operation,
                code="coverage_not_exact",
                reason="projection requires CoverageMode.EXACT",
            )
        )
    if proposed_intent.contract.insert_order is not None:
        residuals.append(
            _residual(
                operation,
                code="insert_order_present",
                reason="replace projection cannot carry insert ordering",
            )
        )
    if proposed_intent.contract.placeholder is not None:
        residuals.append(
            _residual(
                operation,
                code="placeholder_present",
                reason="replace projection cannot carry placeholder behavior",
            )
        )

    for code, reason in _unsupported_riders(operation):
        residuals.append(_residual(operation, code=code, reason=reason))

    if residuals:
        return StageResult(value=None, residuals=tuple(residuals))
    return StageResult(value=proposed_intent)
