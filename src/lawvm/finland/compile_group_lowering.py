"""Stage 3 lowering for Finland compile groups."""

from dataclasses import dataclass, replace as dc_replace
from typing import TYPE_CHECKING, Any, cast

from lawvm.core.elaboration_context import ReplayLookups, TargetContext, snapshot_target_context
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.phase_result import Finding, PhaseBuilder, PhaseResult
from lawvm.finland.constraints import DEBUG
from lawvm.finland.elaborated_group import ElaboratedGroup
from lawvm.finland.group_ops import (
    _GroupTargetView,
    append_compiled_group_ops,
    sort_group_ops_for_apply,
    stabilize_insert_order,
)
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.finland.replace_closure import (
    FinlandWholeUnitPayloadOwnership,
    FinlandWholeUnitPayloadOwnershipDisposition,
    build_pre_lower_replace_closure,
    project_pre_lower_replace_closure,
)
from lawvm.finland.statute import ReplayState
from lawvm.finland.sparse_source_lo_transport import (
    SparseSourceLOTransportResult,
    SparseSourceLOTransportStatus,
    transport_sparse_source_lo,
)

if TYPE_CHECKING:
    from lawvm.finland.scope import SourceDescendantScopeParse

_COORDINATED_SAME_LABEL_SECTION_MOVE_RULE_ID = (
    "fi.coordinated_same_label_section_move"
)

def assert_intent_agrees_with_legacy(rop: ResolvedOp) -> None:
    """DEBUG-only: verify typed intent is consistent with legacy waist fields."""
    from lawvm.core.canonical_intent import (
        FacetTarget,
        Insert,
        IntentKind,
        NodeTarget,
        Repeal,
        Replace,
    )

    intent = rop.intent
    if intent is None:
        raise AssertionError("invariant violated: intent is not None")

    kind_to_op_type = {
        IntentKind.REPLACE: "REPLACE",
        IntentKind.INSERT: "INSERT",
        IntentKind.REPEAL: "REPEAL",
        IntentKind.RELABEL: "RENUMBER",
    }
    if intent.kind in kind_to_op_type:
        if not (rop.resolved_action_type == kind_to_op_type[intent.kind]):
            raise AssertionError(f"Intent kind {intent.kind} disagrees with op_type {rop.resolved_action_type} for {rop.op_id}")

    if isinstance(intent, (Replace, Repeal)):
        target = intent.target
        if isinstance(target, FacetTarget):
            target_special = rop.effective_target_special
            if target.facet == "heading":
                if target_special not in ('otsikko', 'otsikko_edella'):
                    raise AssertionError(f"FacetTarget(heading) but target_special={target_special} for {rop.op_id}")
            elif target.facet == "intro":
                if not (target_special == "johd"):
                    raise AssertionError(f"FacetTarget(intro) but target_special={target_special} for {rop.op_id}")
        elif isinstance(target, NodeTarget):
            if rop.effective_target_special is not None:
                raise AssertionError(f"NodeTarget but target_special={rop.effective_target_special} for {rop.op_id}")

    if isinstance(intent, Insert):
        if intent.contract.insert_order is None:
            raise AssertionError(f"Insert intent missing insert_order for {rop.op_id}")


@dataclass(frozen=True, slots=True)
class LowerGroupRequest:
    """Typed inputs for lowering elaborated group ops to ResolvedOps."""

    target_ctx: TargetContext
    elaborated: ElaboratedGroup
    master: ReplayState | None = None
    lookups: ReplayLookups | None = None
    source_descendant_scope_parse: "SourceDescendantScopeParse | None" = None


@dataclass(frozen=True, slots=True)
class LowerGroupSinks:
    """Mutable evidence/output channels for compile-group lowering."""

    compiled_ops_out: list[dict[str, object]] | None = None


def _classify_incumbent_legacy_whole_unit_payload_ownership(
    op: AmendmentOp,
    group_ops: tuple[AmendmentOp, ...],
) -> FinlandWholeUnitPayloadOwnership:
    """Classify legacy group ownership for the incumbent lowerer only.

    This is the temporary compatibility classifier for the old ``AmendmentOp``
    group shape.  Its object-identity checks are intentionally confined here;
    the shared closure consumes only the resulting typed disposition, and
    future source-effect producers must supply ownership from stable relations.
    """

    if op.lo is None or not group_ops:
        return FinlandWholeUnitPayloadOwnership(
            disposition=FinlandWholeUnitPayloadOwnershipDisposition.NOT_OWNER,
            population_count=len(group_ops),
            owner_count=0,
        )
    singleton_owner = len(group_ops) == 1 and group_ops[0] is op
    if singleton_owner:
        return FinlandWholeUnitPayloadOwnership(
            disposition=FinlandWholeUnitPayloadOwnershipDisposition.SINGLE_OWNER,
            population_count=1,
            owner_count=1,
        )
    if op.op_type is OpType.INSERT and len(group_ops) == 2:
        siblings = tuple(candidate for candidate in group_ops if candidate is not op)
        if len(siblings) == 1:
            relabel = siblings[0]
            relabel_view = _GroupTargetView.from_amendment_op(relabel)
            op_view = _GroupTargetView.from_amendment_op(op)
            if (
                relabel.op_type is OpType.RENUMBER
                and relabel.lo is not None
                and relabel.lo.target == op.lo.target
                and relabel.lo.destination is not None
                and relabel.lo.destination != relabel.lo.target
                and relabel_view.unit_kind == op_view.unit_kind
            ):
                return FinlandWholeUnitPayloadOwnership(
                    disposition=(
                        FinlandWholeUnitPayloadOwnershipDisposition.VACATING_RELABEL_OWNER
                    ),
                    population_count=2,
                    owner_count=1,
                )
    return FinlandWholeUnitPayloadOwnership(
        disposition=FinlandWholeUnitPayloadOwnershipDisposition.AMBIGUOUS,
        population_count=len(group_ops),
        owner_count=0,
    )


def _bind_complete_whole_unit_payload(
    op: AmendmentOp,
    *,
    group_ops: tuple[AmendmentOp, ...],
    muutos_ir: IRNode | None,
    payload_completeness: PayloadCompletenessWitness | None,
    target_unit_kind: str,
    target_norm: str,
    target_live_node: IRNode | None,
) -> AmendmentOp:
    """Project the shared typed closure into the incumbent ``AmendmentOp``."""

    ownership = _classify_incumbent_legacy_whole_unit_payload_ownership(
        op,
        group_ops,
    )
    closure = build_pre_lower_replace_closure(
        op,
        ownership=ownership,
        muutos_ir=muutos_ir,
        payload_completeness=payload_completeness,
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
    )
    return project_pre_lower_replace_closure(
        op,
        closure,
        target_live_node=target_live_node,
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
        payload_completeness=payload_completeness,
    )


def _resolved_payload_for_op(
    op: AmendmentOp,
    group_payload: IRNode | None,
) -> IRNode | None:
    """Keep the canonical coordinated move payloadless at the intent waist.

    The body section belongs to the governing REPLACE sibling. The subordinate
    SIIRTAA node owns exact source/destination addresses and must lower to a
    pure ``Move``; borrowing the shared group payload would collapse it back
    into a payload-bearing compatibility lane. This ownership split is limited
    to the grammar witness and its typed, non-self destination.
    """

    if (
        op.op_type is OpType.RENUMBER
        and op.witness_rule_id
        == _COORDINATED_SAME_LABEL_SECTION_MOVE_RULE_ID
        and op.move_clause_target_unit_kind == "chapter"
        and op.lo is not None
        and op.lo.destination is not None
        and op.lo.destination != op.lo.target
    ):
        return None
    return group_payload


def _source_lo_transport_finding(
    result: SparseSourceLOTransportResult,
) -> Finding | None:
    """Project the checked transport account without granting replay authority."""

    if result.transport_status is SparseSourceLOTransportStatus.OUT_OF_DOMAIN:
        return None
    operation = result.operation
    source = operation.lo.source if operation.lo is not None else None
    residual_codes = tuple(residual.code.value for residual in result.canonical_residuals)
    residual_messages = tuple(
        residual.message for residual in result.canonical_residuals
    )
    residual_snippets = tuple(
        residual.source_snippet for residual in result.canonical_residuals
    )
    section = next(
        (label for kind, label in result.target_path if kind == "section"),
        "",
    )
    source_statute = operation.source_statute
    if not source_statute and source is not None:
        source_statute = source.statute_id
    accounted = result.transport_status is SparseSourceLOTransportStatus.ACCOUNTED
    detail = {
        "rule_id": (
            "fi.payload.sparse_source_lo_transport.v1"
            if accounted
            else "fi.emission.sparse_custody_account.v1"
        ),
        # The registry taxonomy is ``audit``; this is the semantic rule-family
        # detail accepted for the bounded FI normalization lane.
        "family": "ontology_normalization",
        "op_id": operation.op_id,
        "target_path": result.target_path,
        "target_section": section,
        "outcome": result.outcome,
        "reason": (
            result.reason.value
            if result.reason is not None
            else residual_codes[0]
            if residual_codes
            else result.outcome
        ),
        "canonical_residual_codes": residual_codes,
        "canonical_residual_messages": residual_messages,
        "canonical_residual_snippets": residual_snippets,
        "source_snippet": result.source_snippet,
        "source_evidence_absent": source is None,
        "source_work_id": source.statute_id if source is not None else "",
        "original_lo_payload_present": (
            operation.lo is not None and operation.lo.payload is not None
        ),
        "transported_lo_payload_present": (
            result.transported_operation is not None
            and result.transported_operation.payload is not None
        ),
        "before": (
            "absent"
            if operation.lo is not None and operation.lo.payload is None
            else "present"
        ),
        "after": result.outcome if accounted else "original_source_lo_retained",
        "strict_disposition": "accounted" if accounted else "strict_unresolved",
        "retained_original_source_operation": result.original_source_operation is not None,
        "retained_preparation_frame": result.preparation is not None,
        "retained_binding_view": result.binding is not None,
        "authorizes_mutation": False,
        "replay_authorized": False,
    }
    if accounted:
        return Finding(
            kind="FI_SPARSE_SOURCE_LO_TRANSPORT_ACCOUNTED",
            role="observation",
            stage="compile_group_lowering",
            detail=detail,
            source_statute=source_statute,
            blocking=False,
        )
    return Finding(
        kind="FI_SPARSE_EMISSION_CUSTODY_UNRESOLVED",
        role="obligation",
        stage="compile_group_lowering",
        detail=detail,
        source_statute=source_statute,
        blocking=True,
    )


def lower_group(
    request: LowerGroupRequest,
    sinks: LowerGroupSinks | None = None,
) -> PhaseResult[list[ResolvedOp]]:
    """Stage 3: lower elaborated ops to ResolvedOps. Pure of live state."""
    target_ctx = request.target_ctx
    elaborated = request.elaborated
    master = request.master
    lookups = request.lookups
    compiled_ops_out = sinks.compiled_ops_out if sinks is not None else None

    target_chapter = target_ctx.target_chapter
    group_ops = list(elaborated.group_ops)
    muutos_ir = elaborated.muutos_ir
    cross_ir = elaborated.cross_ir
    remapped_target_norm = elaborated.remapped_target_norm
    slot_assignment = elaborated.slot_assignment

    if remapped_target_norm != target_ctx.target_norm and master is not None and lookups is not None:
        sort_ctx = snapshot_target_context(
            cast(Any, master),
            target_ctx.target_unit_kind,
            remapped_target_norm,
            target_chapter,
            lookups,
        )
    else:
        sort_ctx = target_ctx

    sorted_ops = sort_group_ops_for_apply(sort_ctx, group_ops)
    sorted_ops = stabilize_insert_order(sorted_ops, sort_ctx)

    # Selected-family exact whole-section Replace exclusion is owned upstream by
    # eligibility→partition typed unit-to-lowered-operation correspondence.
    # This lowerer mints ResolvedOp for every AmendmentOp it receives; equal
    # labels alone never omit a unit.
    resolved: list[ResolvedOp] = []
    builder: PhaseBuilder[list[ResolvedOp]] = PhaseBuilder()
    for op in sorted_ops:
        target_view = _GroupTargetView.from_amendment_op(op)
        transport = transport_sparse_source_lo(
            op,
            elaborated,
            target_ctx=target_ctx,
            master=master,
            lookups=lookups,
        )
        finding = _source_lo_transport_finding(transport)
        if finding is not None:
            builder.add_findings((finding,))
        if (
            transport.accounted
            and transport.transported_operation is not None
            and transport.transported_operation is not op.lo
        ):
            # Keep the original AmendmentOp occurrence in the preparation and
            # transport result.  Only the lowerer's successor shell enters the
            # ROP waist; no detached/private assignment map is consulted.
            op = dc_replace(op, lo=transport.transported_operation)
        op = _bind_complete_whole_unit_payload(
            op,
            group_ops=tuple(sorted_ops),
            muutos_ir=muutos_ir,
            payload_completeness=elaborated.payload_completeness,
            target_unit_kind=target_ctx.target_unit_kind,
            target_norm=remapped_target_norm,
            target_live_node=target_ctx.live_node,
        )
        op_muutos_ir = _resolved_payload_for_op(op, muutos_ir)
        resolved_target_chapter = target_view.chapter if target_view.chapter is not None else target_chapter
        target_address = op.lo.target if op.lo is not None else None
        destination_address = (op.lo.destination if op.lo is not None else None) or (
            op.lo.anchor if op.lo is not None else None
        )
        if (
            op.target_version_statute_id
            and op.lo is not None
            and target_view.unit_kind == "section"
            and target_view.section
            and tuple(op.lo.target.path) == (("section", target_view.section),)
            and master is not None
            and _norm_num_token(target_view.section) not in master.duplicate_section_labels
        ):
            cited_live_path = master.find_section_path(target_view.section, None, target_view.part)
            if cited_live_path is not None and any(kind in {"chapter", "part"} for kind, _label in cited_live_path):
                target_address = LegalAddress(path=tuple(cited_live_path))
        if (
            op.move_clause_target_unit_kind is not None
            and op.lo is not None
            and target_view.unit_kind == "section"
            and muutos_ir is None
        ):
            source_path = master.find_section_path(target_view.section, None, target_view.part) if master is not None else None
            if source_path is not None:
                target_address = LegalAddress(path=tuple(source_path))
            if target_address is not None:
                destination_address = op.lo.target
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=op_muutos_ir,
            cross_ir=cross_ir,
            target_unit_kind=target_ctx.target_unit_kind,
            target_norm=remapped_target_norm,
            target_chapter=resolved_target_chapter,
            slot_assignment=slot_assignment,
            payload_completeness=elaborated.payload_completeness,
            source_lo_transport=(
                transport
                if transport.transport_status is not SparseSourceLOTransportStatus.OUT_OF_DOMAIN
                else None
            ),
            target_address=target_address,
            destination_address=destination_address,
            source_descendant_scope_parse=request.source_descendant_scope_parse,
        )
        if DEBUG and rop.intent is not None:
            assert_intent_agrees_with_legacy(rop)
        resolved.append(rop)
    append_compiled_group_ops(compiled_ops_out, resolved)
    return builder.finish(resolved)


_assert_intent_agrees_with_legacy = assert_intent_agrees_with_legacy
_LowerGroupRequest = LowerGroupRequest
_LowerGroupSinks = LowerGroupSinks
_lower_group = lower_group
