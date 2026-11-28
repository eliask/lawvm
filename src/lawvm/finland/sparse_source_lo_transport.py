"""Checked source-owned LO transport for the bounded FI sparse lane.

This module owns only the connection between an already completed sparse
preparation and the source ``LegalOperation`` consumed by lowering.  The
result is evidence, not an execution permit: replay still consumes the normal
``AmendmentOp``/``ResolvedOp`` carriers and all existing apply checks.
"""

from dataclasses import dataclass, replace as dc_replace
from enum import StrEnum
from typing import TYPE_CHECKING

from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.ops import AmendmentOp, OpType
from lawvm.finland.payload_normalize import (
    SparsePayloadSlotBinding,
    SparseSourceLOBindingView,
    SubsectionSlotAssignmentResult,
)
from lawvm.finland.subsection_context_account import (
    SubsectionReplaceContextResidual,
    SubsectionReplaceContextResidualCode,
    SubsectionReplacePreparationFrame,
    SubsectionReplacePreparationFailure,
    check_subsection_replace_context_preparation,
    check_subsection_replace_member_occurrence,
)

if TYPE_CHECKING:
    from lawvm.finland.apply_loop_state import AppliedGroupMemberEvidence
    from lawvm.core.elaboration_context import ReplayLookups, TargetContext
    from lawvm.finland.elaborated_group import ElaboratedGroup
    from lawvm.finland.statute import ReplayState


class SparseSourceLOTransportReason(StrEnum):
    """Closed reasons owned by the new source-LO join."""

    BINDING_MISSING = "source_lo_binding_missing"
    BINDING_AMBIGUOUS = "source_lo_binding_ambiguous"
    PAYLOAD_CONFLICT = "source_lo_payload_conflict"


class SparseSourceLOTransportStatus(StrEnum):
    """Non-authorizing outcome of the source-LO transport check."""

    OUT_OF_DOMAIN = "out_of_domain"
    ACCOUNTED = "accounted"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True)
class SparseSourceLOTransportResult:
    """One checked source-LO transport outcome.

    ``transported_operation`` is a successor value for the source operation;
    it is never a second semantic owner.  ``canonical_residuals`` retain the
    exact preparation-owner failures rather than replacing them with a generic
    transport message.
    """

    operation: AmendmentOp
    transport_status: SparseSourceLOTransportStatus
    transported_operation: LegalOperation | None
    assigned_payload: IRNode | None
    original_source_operation: LegalOperation | None = None
    preparation: SubsectionReplacePreparationFrame | None = None
    binding: SparseSourceLOBindingView | None = None
    reason: SparseSourceLOTransportReason | None = None
    canonical_residuals: tuple[SubsectionReplaceContextResidual, ...] = ()
    source_snippet: str = ""
    target_path: tuple[tuple[str, str], ...] = ()
    outcome: str = ""

    @property
    def accounted(self) -> bool:
        """Whether the exact source-owned LO relation was accounted."""

        return self.transport_status is SparseSourceLOTransportStatus.ACCOUNTED


def _target_path(op: AmendmentOp) -> tuple[tuple[str, str], ...]:
    if op.lo is None:
        return ()
    return tuple((str(kind), str(label)) for kind, label in op.lo.target.path)


def _source_snippet(op: AmendmentOp) -> str:
    source = op.lo.source if op.lo is not None else None
    return source.raw_text[:400] if source is not None else ""


def _preparation_occurrence_residual(
    op: AmendmentOp,
    *,
    source_ref: str = "",
    observed: str = "foreign_or_missing_original_occurrence",
) -> SubsectionReplaceContextResidual:
    """Retain the canonical owner for a foreign source/preparation join."""

    return SubsectionReplaceContextResidual(
        code=SubsectionReplaceContextResidualCode.PREPARATION_OCCURRENCE_MISMATCH,
        message=(
            "source sparse assignment does not join the original operation "
            "occurrence"
        ),
        member_ref=op.op_id,
        source_ref=source_ref,
        offending_unit=str(_target_path(op)),
        expected="original AmendmentOp occurrence and source-owned assignment",
        observed=observed,
        source_snippet=_source_snippet(op),
    )


def _out_of_domain(op: AmendmentOp) -> SparseSourceLOTransportResult:
    return SparseSourceLOTransportResult(
        operation=op,
        transport_status=SparseSourceLOTransportStatus.OUT_OF_DOMAIN,
        transported_operation=op.lo,
        assigned_payload=None,
        original_source_operation=op.lo,
        source_snippet=_source_snippet(op),
        target_path=_target_path(op),
    )


def _unresolved(
    op: AmendmentOp,
    *,
    reason: SparseSourceLOTransportReason | None = None,
    canonical_residuals: tuple[SubsectionReplaceContextResidual, ...] = (),
    assigned_payload: IRNode | None = None,
    original_source_operation: LegalOperation | None = None,
    preparation: SubsectionReplacePreparationFrame | None = None,
    binding: SparseSourceLOBindingView | None = None,
    outcome: str = "",
) -> SparseSourceLOTransportResult:
    return SparseSourceLOTransportResult(
        operation=op,
        transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
        transported_operation=op.lo,
        assigned_payload=assigned_payload,
        original_source_operation=(
            op.lo if original_source_operation is None else original_source_operation
        ),
        preparation=preparation,
        binding=binding,
        reason=reason,
        canonical_residuals=canonical_residuals,
        source_snippet=_source_snippet(op),
        target_path=_target_path(op),
        outcome=outcome,
    )


def _is_sparse_transport_candidate(
    op: AmendmentOp,
    elaborated: "ElaboratedGroup",
) -> bool:
    witness = elaborated.payload_completeness
    lo = op.lo
    return bool(
        len(elaborated.group_ops) == 1
        and elaborated.group_ops[0] is op
        and op.op_type is OpType.REPLACE
        and lo is not None
        and lo.action is StructuralAction.REPLACE
        and lo.target.path
        and lo.target.path[-1][0] == "subsection"
        and lo.target.special is None
        and type(witness) is PayloadCompletenessWitness
        and witness.kind == "fragmentary"
        and witness.tail_policy == "preserve_unstated_tail"
        and "unassigned_sparse_payload_slots" in witness.reasons
    )


def transport_sparse_source_lo(
    op: AmendmentOp,
    elaborated: "ElaboratedGroup",
    *,
    target_ctx: "TargetContext | None" = None,
    master: "ReplayState | None" = None,
    lookups: "ReplayLookups | None" = None,
) -> SparseSourceLOTransportResult:
    """Bind one source-owned sparse assignment to its source ``LegalOperation``.

    The canonical preparation checker is re-run against the original
    assignment occurrence and retained preparation frame.  A missing LO may
    be filled only after that check succeeds; a present unequal LO is retained
    and refused.  No stable-id, label, or detached-map fallback is admitted.
    """

    if not _is_sparse_transport_candidate(op, elaborated):
        return _out_of_domain(op)

    lo = op.lo
    witness = elaborated.payload_completeness
    if lo is None:
        raise AssertionError("invariant violated: lo is not None")
    if type(witness) is not PayloadCompletenessWitness:
        raise AssertionError("invariant violated: type(witness) is PayloadCompletenessWitness")
    source = lo.source
    preparation = elaborated.subsection_replace_preparation
    preparation_failure = elaborated.subsection_replace_preparation_failure
    assignment = elaborated.slot_assignment
    # A failed preparation is already an owned, typed residual. Preserve it
    # before checking later transport inputs; otherwise a missing source or
    # detached assignment would overwrite the canonical failure with the new
    # transporter's generic ``BINDING_MISSING`` reason.
    if type(preparation_failure) is SubsectionReplacePreparationFailure:
        if source is None or assignment is None:
            return _unresolved(
                op,
                canonical_residuals=tuple(preparation_failure.residuals),
                original_source_operation=op.lo,
                outcome="canonical_preparation_rejected",
            )
    if source is None or assignment is None or (
        type(preparation) is not SubsectionReplacePreparationFrame
        and type(preparation_failure) is not SubsectionReplacePreparationFailure
    ):
        return _unresolved(
            op,
            reason=SparseSourceLOTransportReason.BINDING_MISSING,
            outcome="source_or_preparation_missing",
        )
    if (
        not assignment.unassigned_payload_slots
        and type(preparation_failure) is not SubsectionReplacePreparationFailure
    ):
        return _unresolved(
            op,
            reason=SparseSourceLOTransportReason.BINDING_MISSING,
            outcome="unassigned_sparse_slot_population_missing",
        )

    binding_candidates = tuple(
        binding
        for binding in assignment.sparse_slot_bindings
        if binding.op_id == op.op_id
    )
    if len(binding_candidates) > 1 or (
        binding_candidates
        and assignment.binding_admissibility_for_stable_op_id(op.op_id)
        != "single"
    ):
        return _unresolved(
            op,
            reason=SparseSourceLOTransportReason.BINDING_AMBIGUOUS,
            outcome="source_binding_not_unique",
        )
    binding: SparseSourceLOBindingView | None = assignment.checked_source_lo_binding(op)
    if binding is None:
        if binding_candidates:
            return _unresolved(
                op,
                canonical_residuals=(
                    _preparation_occurrence_residual(
                        op,
                        source_ref=source.statute_id,
                        observed="stable binding exists but original operation occurrence is absent or foreign",
                    ),
                ),
                assigned_payload=assignment.for_stable_op_id(op.op_id),
                original_source_operation=op.lo,
                outcome="source_binding_occurrence_mismatch",
            )
        if type(preparation_failure) is SubsectionReplacePreparationFailure:
            return _unresolved(
                op,
                canonical_residuals=tuple(preparation_failure.residuals),
                assigned_payload=assignment.for_stable_op_id(op.op_id),
                original_source_operation=op.lo,
                outcome="canonical_preparation_rejected",
            )
        return _unresolved(
            op,
            reason=(
                SparseSourceLOTransportReason.BINDING_MISSING
            ),
            outcome="source_binding_occurrence_missing_or_foreign",
        )
    if type(preparation_failure) is SubsectionReplacePreparationFailure:
        return _unresolved(
            op,
            canonical_residuals=tuple(preparation_failure.residuals),
            assigned_payload=binding.payload,
            original_source_operation=op.lo,
            binding=binding,
            outcome="canonical_preparation_rejected",
        )
    if type(preparation) is not SubsectionReplacePreparationFrame:
        return _unresolved(
            op,
            reason=SparseSourceLOTransportReason.BINDING_MISSING,
            assigned_payload=binding.payload,
            original_source_operation=op.lo,
            binding=binding,
            outcome="source_preparation_missing",
        )
    if preparation is None:
        raise AssertionError("invariant violated: preparation is not None")
    if (
        len(elaborated.group_ops) != 1
        or elaborated.group_ops[0] is not op
        or preparation.slot_assignment_occurrence is not assignment
        or preparation.op_id != op.op_id
        or preparation.target_canonical_path != tuple(lo.target.path)
        or preparation.source_work_id != source.statute_id
        or preparation.captured_operation_source is not source
        or preparation.payload_completeness != witness
        # Preparation frames retain detached IR snapshots by contract.  The
        # assignment view is the original occurrence; join the two by the
        # canonical IR value, while keeping identity checks on the operation,
        # source, and assignment map itself above.
        or preparation.assigned_replacement != binding.payload
    ):
        return _unresolved(
            op,
            canonical_residuals=(
                _preparation_occurrence_residual(
                    op,
                    source_ref=source.statute_id,
                    observed="retained preparation frame does not join the original source occurrence",
                ),
            ),
            assigned_payload=binding.payload,
            original_source_operation=op.lo,
            preparation=preparation,
            binding=binding,
            outcome="source_preparation_occurrence_mismatch",
        )

    current_compile_tree = preparation.compile_tree
    current_preparation_revision = preparation.preparation_revision
    current_live_section = preparation.live_section
    current_lookup_snapshot_rev = preparation.lookup_snapshot_rev
    if master is not None:
        current_compile_tree = master.ir
        current_preparation_revision = master.revision
    if target_ctx is not None:
        current_live_section = target_ctx.live_node
    if lookups is not None:
        current_lookup_snapshot_rev = lookups.snapshot_rev
    if current_live_section is None:
        return _unresolved(
            op,
            canonical_residuals=(
                SubsectionReplaceContextResidual(
                    code=SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                    message="current target context has no live section for source preparation recheck",
                    member_ref=op.op_id,
                    source_ref=source.statute_id,
                    offending_unit=str(preparation.target_canonical_path),
                    missing_evidence="current_target_context_live_section",
                    source_snippet=_source_snippet(op),
                ),
            ),
            assigned_payload=binding.payload,
            original_source_operation=op.lo,
            preparation=preparation,
            binding=binding,
            outcome="current_live_section_missing",
        )

    checked = check_subsection_replace_context_preparation(
        source_body_before_expansion=preparation.source_body_before_expansion,
        live_section=current_live_section,
        expanded_payload=preparation.expanded_payload,
        slot_assignment=assignment,
        op_id=op.op_id,
        target_canonical_path=preparation.target_canonical_path,
        compile_tree=current_compile_tree,
        preparation_revision=current_preparation_revision,
        lookup_snapshot_rev=current_lookup_snapshot_rev,
        source_work_id=preparation.source_work_id,
        target_chapter=preparation.target_chapter,
        target_section=preparation.target_section,
        target_subsection=preparation.target_subsection,
        payload_completeness=witness,
        process_call_token=preparation.process_call_token,
        captured_operation_source=source,
        historical_replay_prefix=preparation.historical_replay_prefix,
        historical_cited_work_id=preparation.historical_cited_work_id,
    )
    if not isinstance(checked, SubsectionReplacePreparationFrame):
        return _unresolved(
            op,
            canonical_residuals=tuple(checked),
            assigned_payload=binding.payload,
            original_source_operation=op.lo,
            preparation=preparation,
            binding=binding,
            outcome="canonical_preparation_rejected",
        )
    if checked != preparation:
        return _unresolved(
            op,
            canonical_residuals=(
                SubsectionReplaceContextResidual(
                    code=SubsectionReplaceContextResidualCode.PREPARATION_FRAME_STALE,
                    message=(
                        "current compile frame changed the retained source "
                        "preparation frame"
                    ),
                    member_ref=op.op_id,
                    source_ref=source.statute_id,
                    offending_unit=str(preparation.target_canonical_path),
                    expected="retained preparation frame",
                    observed="current preparation recheck produced a different frame",
                    source_snippet=_source_snippet(op),
                ),
            ),
            assigned_payload=binding.payload,
            original_source_operation=op.lo,
            preparation=preparation,
            binding=binding,
            outcome="canonical_preparation_changed",
        )
    if lo.payload is not None and lo.payload is not binding.payload:
        if lo.payload == binding.payload:
            return _unresolved(
                op,
                canonical_residuals=(
                    _preparation_occurrence_residual(
                        op,
                        source_ref=source.statute_id,
                        observed="source LO payload is equal-valued but foreign",
                    ),
                ),
                assigned_payload=binding.payload,
                original_source_operation=op.lo,
                preparation=preparation,
                binding=binding,
                outcome="source_lo_payload_occurrence_mismatch",
            )
        return _unresolved(
            op,
            reason=SparseSourceLOTransportReason.PAYLOAD_CONFLICT,
            assigned_payload=binding.payload,
            original_source_operation=op.lo,
            preparation=preparation,
            binding=binding,
            outcome="source_lo_payload_conflict",
        )

    if lo.payload is None:
        transported = dc_replace(lo, payload=binding.payload)
        return SparseSourceLOTransportResult(
            operation=op,
            transport_status=SparseSourceLOTransportStatus.ACCOUNTED,
            transported_operation=transported,
            assigned_payload=binding.payload,
            original_source_operation=lo,
            preparation=preparation,
            binding=binding,
            source_snippet=_source_snippet(op),
            target_path=_target_path(op),
            outcome="payload_filled",
        )
    return SparseSourceLOTransportResult(
        operation=op,
        transport_status=SparseSourceLOTransportStatus.ACCOUNTED,
        transported_operation=lo,
        assigned_payload=binding.payload,
        original_source_operation=lo,
        preparation=preparation,
        binding=binding,
        source_snippet=_source_snippet(op),
        target_path=_target_path(op),
        outcome="payload_already_equal",
    )


def _account_operand_missing(
    result: SparseSourceLOTransportResult,
    *,
    outcome: str,
) -> SparseSourceLOTransportResult:
    """Turn a forged/incomplete accounted row into a typed unresolved row.

    The normal producer cannot create this shape: all of the operands below
    are populated together by :func:`transport_sparse_source_lo`.  The guard
    is nevertheless required at the receiving seam because a retained row is
    evidence, not an authority token, and tests/adapters may supply a forged
    value.  Keep the row's existing evidence fields for diagnosis, but make
    its status and trusted successor non-accounted.
    """

    operation = result.operation if type(result.operation) is AmendmentOp else None
    return dc_replace(
        result,
        transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
        transported_operation=operation.lo if operation is not None else None,
        reason=SparseSourceLOTransportReason.BINDING_MISSING,
        outcome=outcome,
    )


def _same_source_lo_successor_shell(
    original: LegalOperation,
    successor: LegalOperation,
    payload: IRNode,
) -> bool:
    """Check the exact source-operation shell around a transported payload.

    ``LegalOperation`` equality intentionally excludes the producer
    occurrence derivation, and value-equality also cannot prove that the
    source/target/scope riders came from the original operation object.  The
    transport seam therefore checks the immutable scalar fields by value and
    every typed rider by identity.  This local custody check does not alter
    the canonical operation equality contract.
    """

    return bool(
        type(successor) is LegalOperation
        and successor.payload is payload
        and successor.op_id == original.op_id
        and successor.sequence == original.sequence
        and successor.action is original.action
        and successor.target is original.target
        and successor.anchor is original.anchor
        and successor.destination is original.destination
        and successor.source is original.source
        and successor.applicability is original.applicability
        and successor.provenance_tags is original.provenance_tags
        and successor.text_patch is original.text_patch
        and successor.group_id == original.group_id
        and successor.witness_rule_id == original.witness_rule_id
        and successor.parse_witness is original.parse_witness
        and successor.scope_confidence is original.scope_confidence
        and successor.move_destination is original.move_destination
        and successor.raw_text == original.raw_text
        and successor.execution_authorization is original.execution_authorization
        and successor.target_version_dependency is original.target_version_dependency
        and successor.producer_occurrence_derivation
        is original.producer_occurrence_derivation
        and successor.text_split is original.text_split
        and successor.parameter_update is original.parameter_update
        and successor.insert_order is original.insert_order
        and successor.range_migration is original.range_migration
        and successor.snapshot_ownership == original.snapshot_ownership
    )


def recheck_sparse_source_lo_transport(
    result: SparseSourceLOTransportResult,
    *,
    target_ctx: "TargetContext | None" = None,
    master: "ReplayState | None" = None,
    lookups: "ReplayLookups | None" = None,
    member: "AppliedGroupMemberEvidence | None" = None,
) -> SparseSourceLOTransportResult:
    """Recheck a retained source-LO account at the FI receiving seam.

    Lowering retains the original operation, preparation frame, and checked
    binding view on ``ResolvedOp``.  This helper lets a later FI profile check
    re-run the same canonical preparation predicate against those *recorded*
    operands.  It never reconstructs an assignment from a stable id and it
    never creates a new payload owner.  With no live-state arguments it checks
    the recorded frame itself; callers that still hold the current compile
    frame pass ``target_ctx``, ``master``, and ``lookups`` for the stronger
    live recheck.

    Receiving callers supply the actual member to join the original live
    preparation to its sealed context account. Value equality alone excludes
    occurrence seals and cannot establish this join.
    """

    if type(result) is not SparseSourceLOTransportResult:
        raise TypeError("source-LO transport recheck requires its exact result")
    if result.transport_status is SparseSourceLOTransportStatus.OUT_OF_DOMAIN:
        return result

    op = result.operation
    preparation = result.preparation
    binding = result.binding
    if result.transport_status is SparseSourceLOTransportStatus.ACCOUNTED:
        # A producer-accounted row must retain a complete typed account.  Do
        # this before dereferencing ``op.lo`` so a forged/mutated row cannot
        # pass ``.accounted`` merely because one of its operands is absent.
        if (
            type(op) is not AmendmentOp
            or type(op.lo) is not LegalOperation
            or type(result.original_source_operation) is not LegalOperation
            or type(preparation) is not SubsectionReplacePreparationFrame
            or type(binding) is not SparseSourceLOBindingView
            or type(binding.operation) is not AmendmentOp
            or type(binding.assignment) is not SubsectionSlotAssignmentResult
            or type(binding.slot_binding) is not SparsePayloadSlotBinding
            or type(binding.payload) is not IRNode
            or type(result.assigned_payload) is not IRNode
            or type(result.transported_operation) is not LegalOperation
        ):
            return _account_operand_missing(
                result,
                outcome="source_transport_account_operands_missing",
            )
    elif type(op) is not AmendmentOp:
        # Existing unresolved residuals are preserved even when an adapter
        # carries an incomplete operation shell.  There is no source frame to
        # recheck safely in that shape.
        return result

    if type(op) is not AmendmentOp:
        raise AssertionError("invariant violated: type(op) is AmendmentOp")
    lo = op.lo
    if lo is None or preparation is None or binding is None:
        # Preserve an existing typed residual rather than replacing a failed
        # preparation with a second, less-specific binding diagnosis.
        if result.transport_status is SparseSourceLOTransportStatus.ACCOUNTED:
            return _account_operand_missing(
                result,
                outcome="source_transport_account_operands_missing",
            )
        return result
    if result.transport_status is not SparseSourceLOTransportStatus.ACCOUNTED and (
        type(lo) is not LegalOperation
        or type(preparation) is not SubsectionReplacePreparationFrame
        or type(binding) is not SparseSourceLOBindingView
        or type(binding.assignment) is not SubsectionSlotAssignmentResult
    ):
        # An already-unresolved row owns its residual.  If an adapter has
        # damaged its optional operands further, preserve that residual rather
        # than dereferencing an untyped foreign object during recheck.
        return result
    if result.transport_status is SparseSourceLOTransportStatus.ACCOUNTED:
        if type(lo) is not LegalOperation:
            raise AssertionError("invariant violated: type(lo) is LegalOperation")
        if type(preparation) is not SubsectionReplacePreparationFrame:
            raise AssertionError("invariant violated: type(preparation) is SubsectionReplacePreparationFrame")
        if type(binding) is not SparseSourceLOBindingView:
            raise AssertionError("invariant violated: type(binding) is SparseSourceLOBindingView")
        if result.original_source_operation is not lo:
            return dc_replace(
                result,
                transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
                transported_operation=lo,
                reason=None,
                canonical_residuals=(
                    _preparation_occurrence_residual(
                        op,
                        source_ref=lo.source.statute_id if lo.source is not None else "",
                        observed="retained original source operation is foreign",
                    ),
                ),
                outcome="source_transport_original_operation_mismatch",
            )
        if binding.operation is not op:
            return dc_replace(
                result,
                transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
                transported_operation=lo,
                reason=None,
                canonical_residuals=(
                    _preparation_occurrence_residual(
                        op,
                        source_ref=lo.source.statute_id if lo.source is not None else "",
                        observed="retained binding operation is foreign",
                    ),
                ),
                outcome="source_transport_binding_operation_mismatch",
            )
        if result.assigned_payload is not binding.payload:
            return dc_replace(
                result,
                transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
                transported_operation=lo,
                reason=None,
                canonical_residuals=(
                    _preparation_occurrence_residual(
                        op,
                        source_ref=lo.source.statute_id if lo.source is not None else "",
                        observed="retained assigned payload is foreign",
                    ),
                ),
                outcome="source_transport_assigned_payload_mismatch",
            )
    if (
        binding.operation is not op
        or preparation.slot_assignment_occurrence is not binding.assignment
        or preparation.op_id != op.op_id
        or preparation.captured_operation_source is not lo.source
        # ``SubsectionReplacePreparationFrame`` deliberately detaches its
        # assigned replacement, so this is a value join rather than an object
        # identity join.  The original assignment occurrence remains guarded
        # by ``binding.assignment`` and the checked source operation identity.
        or preparation.assigned_replacement != binding.payload
    ):
        return dc_replace(
            result,
            transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
            transported_operation=lo,
            reason=None,
            canonical_residuals=(
                _preparation_occurrence_residual(
                    op,
                    source_ref=lo.source.statute_id if lo.source is not None else "",
                    observed="retained source-LO transport account is foreign",
                ),
            ),
            outcome="source_transport_account_occurrence_mismatch",
        )
    current_binding = binding.assignment.checked_source_lo_binding(op)
    if (
        current_binding is None
        or current_binding.payload is not binding.payload
        or current_binding.slot_binding != binding.slot_binding
    ):
        return dc_replace(
            result,
            transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
            transported_operation=lo,
            reason=None,
            canonical_residuals=(
                _preparation_occurrence_residual(
                    op,
                    source_ref=lo.source.statute_id if lo.source is not None else "",
                    observed="original source assignment changed after transport",
                ),
            ),
            outcome="source_transport_assignment_changed",
        )

    if member is not None:
        account = member.subsection_replace_context_account
        sealed = account.preparation if account is not None else None
        source = member.source_rop
        token = member.subsection_replace_process_call_token
        # The context owner seals only the assignment map and its occurrence
        # when snapshotting P. All other operands retain their original
        # references. The live assignment and sealed assignment must not be
        # compared by identity across that intentional transport boundary.
        if (
            sealed is None
            or source is None
            or token is None
            or preparation.process_call_token is not token
            or sealed.process_call_token is not token
            or preparation.slot_assignment_occurrence is not binding.assignment
            or source.slot_assignment is not binding.assignment
            or sealed.slot_assignment_occurrence is not sealed.slot_assignment
            or preparation != sealed
            or preparation.compile_tree is not sealed.compile_tree
            or preparation.source_body_before_expansion is not sealed.source_body_before_expansion
            or preparation.live_section is not sealed.live_section
            or preparation.expanded_payload is not sealed.expanded_payload
            or preparation.assigned_replacement is not sealed.assigned_replacement
            or preparation.partition is not sealed.partition
            or preparation.captured_operation_source is not sealed.captured_operation_source
        ):
            return dc_replace(
                result,
                transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
                reason=None,
                canonical_residuals=(
                    _preparation_occurrence_residual(
                        op,
                        source_ref=preparation.source_work_id,
                        observed="transport preparation does not join the member's sealed preparation/process occurrence",
                    ),
                ),
                outcome="source_transport_member_preparation_mismatch",
            )
        member_residuals = check_subsection_replace_member_occurrence(member)
        if member_residuals:
            return dc_replace(
                result,
                transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
                reason=None,
                canonical_residuals=member_residuals,
                outcome="source_transport_member_occurrence_mismatch",
            )

    current_compile_tree = preparation.compile_tree
    current_preparation_revision = preparation.preparation_revision
    current_live_section = preparation.live_section
    current_lookup_snapshot_rev = preparation.lookup_snapshot_rev
    if master is not None:
        current_compile_tree = master.ir
        current_preparation_revision = master.revision
    if target_ctx is not None:
        current_live_section = target_ctx.live_node
    if lookups is not None:
        current_lookup_snapshot_rev = lookups.snapshot_rev
    if current_live_section is None:
        return dc_replace(
            result,
            transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
            transported_operation=lo,
            reason=None,
            canonical_residuals=(
                SubsectionReplaceContextResidual(
                    code=SubsectionReplaceContextResidualCode.PREPARATION_DEPENDENCY_UNACCOUNTED,
                    message="current target context has no live section for source preparation recheck",
                    member_ref=op.op_id,
                    source_ref=lo.source.statute_id if lo.source is not None else "",
                    offending_unit=str(preparation.target_canonical_path),
                    missing_evidence="current_target_context_live_section",
                    source_snippet=_source_snippet(op),
                ),
            ),
            outcome="current_live_section_missing",
        )

    checked = check_subsection_replace_context_preparation(
        source_body_before_expansion=preparation.source_body_before_expansion,
        live_section=current_live_section,
        expanded_payload=preparation.expanded_payload,
        slot_assignment=binding.assignment,
        op_id=op.op_id,
        target_canonical_path=preparation.target_canonical_path,
        compile_tree=current_compile_tree,
        preparation_revision=current_preparation_revision,
        lookup_snapshot_rev=current_lookup_snapshot_rev,
        source_work_id=preparation.source_work_id,
        target_chapter=preparation.target_chapter,
        target_section=preparation.target_section,
        target_subsection=preparation.target_subsection,
        payload_completeness=preparation.payload_completeness,
        process_call_token=preparation.process_call_token,
        captured_operation_source=lo.source,
        historical_replay_prefix=preparation.historical_replay_prefix,
        historical_cited_work_id=preparation.historical_cited_work_id,
    )
    if not isinstance(checked, SubsectionReplacePreparationFrame):
        return dc_replace(
            result,
            transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
            transported_operation=lo,
            reason=None,
            canonical_residuals=tuple(checked),
            outcome="canonical_preparation_rejected",
        )
    if checked != preparation:
        return dc_replace(
            result,
            transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
            transported_operation=lo,
            reason=None,
            canonical_residuals=(
                SubsectionReplaceContextResidual(
                    code=SubsectionReplaceContextResidualCode.PREPARATION_FRAME_STALE,
                    message=(
                        "current compile frame changed the retained source "
                        "preparation frame"
                    ),
                    member_ref=op.op_id,
                    source_ref=lo.source.statute_id if lo.source is not None else "",
                    offending_unit=str(preparation.target_canonical_path),
                    expected="retained preparation frame",
                    observed="current preparation recheck produced a different frame",
                    source_snippet=_source_snippet(op),
                ),
            ),
            outcome="canonical_preparation_changed",
        )
    if lo.payload is not None and lo.payload is not binding.payload:
        if lo.payload == binding.payload:
            return dc_replace(
                result,
                transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
                transported_operation=lo,
                reason=None,
                canonical_residuals=(
                    _preparation_occurrence_residual(
                        op,
                        source_ref=lo.source.statute_id if lo.source is not None else "",
                        observed="source LO payload is equal-valued but foreign",
                    ),
                ),
                outcome="source_lo_payload_occurrence_mismatch",
            )
        return dc_replace(
            result,
            transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
            transported_operation=lo,
            reason=SparseSourceLOTransportReason.PAYLOAD_CONFLICT,
            canonical_residuals=(),
            outcome="source_lo_payload_conflict",
        )

    if result.transport_status is SparseSourceLOTransportStatus.ACCOUNTED:
        if type(result.transported_operation) is not LegalOperation:
            raise AssertionError("invariant violated: type(result.transported_operation) is LegalOperation")
        if not _same_source_lo_successor_shell(
            lo,
            result.transported_operation,
            binding.payload,
        ):
            return dc_replace(
                result,
                transport_status=SparseSourceLOTransportStatus.UNRESOLVED,
                transported_operation=lo,
                reason=None,
                canonical_residuals=(
                    _preparation_occurrence_residual(
                        op,
                        source_ref=lo.source.statute_id if lo.source is not None else "",
                        observed="retained successor does not preserve source operation riders",
                    ),
                ),
                outcome="retained_successor_differs_from_checked_source_lo",
            )
        return result
    # Existing unresolved results retain their exact canonical residuals and
    # reason.  Rechecking the source/preparation relation must not erase them.
    return result


__all__ = [
    "SparseSourceLOTransportReason",
    "SparseSourceLOTransportResult",
    "SparseSourceLOTransportStatus",
    "recheck_sparse_source_lo_transport",
    "transport_sparse_source_lo",
]
