"""Stage 3 lowering for Finland compile groups."""

from __future__ import annotations

from dataclasses import dataclass, replace as dc_replace
from typing import TYPE_CHECKING, Any, Optional, cast

from lawvm.core.elaboration_context import ReplayLookups, TargetContext, snapshot_target_context
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.phase_result import PhaseBuilder, PhaseResult
from lawvm.core.semantic_types import IRNodeKind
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
from lawvm.finland.statute import ReplayState

if TYPE_CHECKING:
    from lawvm.finland.scope import SourceDescendantScopeParse

_COMPLETE_PAYLOAD_AFTER_VACATING_RELABEL_RULE_ID = (
    "fi.elaboration.complete_payload_after_vacating_relabel.v1"
)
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
    assert intent is not None

    kind_to_op_type = {
        IntentKind.REPLACE: "REPLACE",
        IntentKind.INSERT: "INSERT",
        IntentKind.REPEAL: "REPEAL",
        IntentKind.RELABEL: "RENUMBER",
    }
    if intent.kind in kind_to_op_type:
        assert rop.resolved_action_type == kind_to_op_type[intent.kind], (
            f"Intent kind {intent.kind} disagrees with op_type {rop.resolved_action_type} for {rop.op_id}"
        )

    if isinstance(intent, (Replace, Repeal)):
        target = intent.target
        if isinstance(target, FacetTarget):
            target_special = rop.effective_target_special
            if target.facet == "heading":
                assert target_special in ("otsikko", "otsikko_edella"), (
                    f"FacetTarget(heading) but target_special={target_special} for {rop.op_id}"
                )
            elif target.facet == "intro":
                assert target_special == "johd", (
                    f"FacetTarget(intro) but target_special={target_special} for {rop.op_id}"
                )
        elif isinstance(target, NodeTarget):
            assert rop.effective_target_special is None, (
                f"NodeTarget but target_special={rop.effective_target_special} for {rop.op_id}"
            )

    if isinstance(intent, Insert):
        assert intent.contract.insert_order is not None, f"Insert intent missing insert_order for {rop.op_id}"


@dataclass(frozen=True, slots=True)
class LowerGroupRequest:
    """Typed inputs for lowering elaborated group ops to ResolvedOps."""

    target_ctx: TargetContext
    elaborated: ElaboratedGroup
    master: Optional[ReplayState] = None
    lookups: Optional[ReplayLookups] = None
    source_descendant_scope_parse: "SourceDescendantScopeParse | None" = None


@dataclass(frozen=True, slots=True)
class LowerGroupSinks:
    """Mutable evidence/output channels for compile-group lowering."""

    compiled_ops_out: Optional[list[dict[str, object]]] = None


def _group_is_exact_vacating_relabel_then_insert(
    op: AmendmentOp,
    group_ops: tuple[AmendmentOp, ...],
) -> bool:
    """Prove that the only grouped sibling vacates ``op``'s exact address."""

    if op.op_type is not OpType.INSERT or op.lo is None or len(group_ops) != 2:
        return False
    siblings = tuple(candidate for candidate in group_ops if candidate is not op)
    if len(siblings) != 1:
        return False
    relabel = siblings[0]
    relabel_view = _GroupTargetView.from_amendment_op(relabel)
    op_view = _GroupTargetView.from_amendment_op(op)
    return (
        relabel.op_type is OpType.RENUMBER
        and relabel.lo is not None
        and relabel.lo.target == op.lo.target
        and relabel.lo.destination is not None
        and relabel.lo.destination != relabel.lo.target
        and relabel_view.unit_kind == op_view.unit_kind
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
    """Put an elaboration-owned exact whole-unit payload on the canonical LO.

    The johtolause parser owns action/target/source but normally has no body
    payload.  FI group elaboration is the first waist that owns both.  Bind
    them only for a singleton, explicitly whole section/chapter/part write
    whose source payload is certified complete.  The other admitted shape is a
    typed relabel that vacates this exact address before the insert fills it.
    Descendant, shared-container, and competing-writer groups remain payloadless
    rather than borrowing their wrapper.
    """

    lo = op.lo
    target_view = _GroupTargetView.from_amendment_op(op)
    expected_kind = {
        "section": IRNodeKind.SECTION,
        "chapter": IRNodeKind.CHAPTER,
        "part": IRNodeKind.PART,
    }.get(target_unit_kind)
    singleton_owner = len(group_ops) == 1 and group_ops[0] is op
    vacated_target_owner = _group_is_exact_vacating_relabel_then_insert(
        op,
        group_ops,
    )
    if (
        lo is None
        or not (singleton_owner or vacated_target_owner)
        or expected_kind is None
        or target_view.unit_kind != target_unit_kind
        or op.op_type not in {OpType.REPLACE, OpType.INSERT}
        or target_view.paragraph is not None
        or bool(target_view.item)
        or bool(target_view.subitem)
        or bool(target_view.special)
        or muutos_ir is None
        or muutos_ir.kind is not expected_kind
        or _norm_num_token(muutos_ir.label or "") != _norm_num_token(target_norm)
        or payload_completeness is None
        or payload_completeness.kind != "complete"
        or payload_completeness.tail_policy
        != "replace_if_target_scope_requires"
        or (lo.payload is not None and lo.payload != muutos_ir)
    ):
        return op
    canonical_payload = muutos_ir
    if vacated_target_owner:
        lo = dc_replace(
            lo,
            provenance_tags=tuple(
                dict.fromkeys(
                    (
                        *lo.provenance_tags,
                        _COMPLETE_PAYLOAD_AFTER_VACATING_RELABEL_RULE_ID,
                    )
                )
            ),
        )
    exact_occupied_section_replace = (
        target_unit_kind == "section"
        and op.op_type is OpType.REPLACE
        and target_live_node is not None
        and target_live_node.kind is IRNodeKind.SECTION
        and _norm_num_token(target_live_node.label or "")
        == _norm_num_token(target_norm)
    )
    if exact_occupied_section_replace:
        expected_markers = {
            "lawvm_tail_policy": payload_completeness.tail_policy,
            "lawvm_payload_completeness_kind": payload_completeness.kind,
        }
        has_conflicting_marker = any(
            key in muutos_ir.attrs and muutos_ir.attrs[key] != value
            for key, value in expected_markers.items()
        )
        if has_conflicting_marker:
            return dc_replace(
                op,
                lo=dc_replace(lo, payload=muutos_ir),
            )
        attrs = dict(muutos_ir.attrs)
        attrs.update(expected_markers)
        canonical_payload = dc_replace(muutos_ir, attrs=attrs)
    return dc_replace(
        op,
        lo=dc_replace(lo, payload=canonical_payload),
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


def lower_group(
    request: LowerGroupRequest,
    sinks: Optional[LowerGroupSinks] = None,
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

    resolved: list[ResolvedOp] = []
    for op in sorted_ops:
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
        target_view = _GroupTargetView.from_amendment_op(op)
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
            target_address=target_address,
            destination_address=destination_address,
            source_descendant_scope_parse=request.source_descendant_scope_parse,
        )
        if DEBUG and rop.intent is not None:
            assert_intent_agrees_with_legacy(rop)
        resolved.append(rop)
    append_compiled_group_ops(compiled_ops_out, resolved)
    return PhaseBuilder().finish(resolved)


_assert_intent_agrees_with_legacy = assert_intent_agrees_with_legacy
_LowerGroupRequest = LowerGroupRequest
_LowerGroupSinks = LowerGroupSinks
_lower_group = lower_group
