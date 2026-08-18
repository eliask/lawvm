"""Stage 3 lowering for Finland compile groups."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Optional, cast

from lawvm.core.elaboration_context import ReplayLookups, TargetContext, snapshot_target_context
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.phase_result import PhaseBuilder, PhaseResult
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

if TYPE_CHECKING:
    from lawvm.finland.amendment_member_admission import FinlandMemberAdmissionAccount
    from lawvm.finland.amendment_member_apply import FinlandMemberApplyAccount
    from lawvm.finland.amendment_member_effect import (
        FinlandAmendmentMemberEffectPopulation,
        FinlandMemberEffectCompileInputs,
    )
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
    member_effect_inputs: "FinlandMemberEffectCompileInputs | None" = None
    member_effect_payload_nodes: dict[str, IRNode] | None = None
    member_effect_source_bytes: bytes | None = None


@dataclass(frozen=True, slots=True)
class LowerGroupSinks:
    """Mutable evidence/output channels for compile-group lowering."""

    compiled_ops_out: Optional[list[dict[str, object]]] = None
    member_effect_populations_out: Optional[
        list["FinlandAmendmentMemberEffectPopulation"]
    ] = None
    member_admission_accounts_out: Optional[
        list["FinlandMemberAdmissionAccount"]
    ] = None
    member_apply_accounts_out: Optional[list["FinlandMemberApplyAccount"]] = None


def _is_exact_selected_family_whole_section_replace(
    op: AmendmentOp,
    target_view: _GroupTargetView,
) -> bool:
    """True for a non-facet whole-section Replace of a seeded label."""

    if op.op_type is not OpType.REPLACE:
        return False
    if target_view.unit_kind != "section":
        return False
    if target_view.section not in {"3", "4"}:
        return False
    if (
        target_view.paragraph is not None
        or target_view.item is not None
        or target_view.subitem is not None
        or target_view.special
    ):
        return False
    return True


def _selected_family_compile_skips_resolved_op(
    op: AmendmentOp,
    target_view: _GroupTargetView,
    *,
    population: "FinlandAmendmentMemberEffectPopulation | None",
    admission: "FinlandMemberAdmissionAccount | None",
    member_effect_inputs: "FinlandMemberEffectCompileInputs | None",
) -> bool:
    """True only when serving will write this admitted whole-section Replace."""

    if population is None or admission is None or member_effect_inputs is None:
        return False
    from lawvm.finland.amendment_member_serving import (
        selected_family_serving_is_active,
        selected_family_serving_member,
    )

    if not selected_family_serving_is_active(
        amendment_id=member_effect_inputs.request.affecting_work_id,
        target_statute_id=member_effect_inputs.request.affected_work_id,
        population=population,
        admission=admission,
    ):
        return False
    if not _is_exact_selected_family_whole_section_replace(op, target_view):
        return False
    return (
        selected_family_serving_member(
            section_label=target_view.section or "",
            is_section_replace=True,
            population=population,
            admission=admission,
        )
        is not None
    )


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

    member_effect_population = None
    admission = None
    if request.member_effect_inputs is not None:
        from lawvm.finland.amendment_member_effect import (
            build_finland_amendment_member_effect_population,
        )

        member_effect_population = build_finland_amendment_member_effect_population(
            request=request.member_effect_inputs.request,
            formula_account=request.member_effect_inputs.formula_account,
            source_expression_population=(
                request.member_effect_inputs.source_expression_population
            ),
            coordinate_observation=(
                request.member_effect_inputs.coordinate_observation
            ),
            payload_nodes=request.member_effect_payload_nodes,
            source_bytes=request.member_effect_source_bytes,
        )
        if (
            sinks is not None
            and sinks.member_effect_populations_out is not None
        ):
            sinks.member_effect_populations_out.append(member_effect_population)
        from lawvm.finland.amendment_member_admission import (
            check_finland_member_effect_admission,
        )
        from lawvm.finland.amendment_member_apply import (
            apply_selected_family_in_source_order,
        )
        from lawvm.finland.amendment_member_prestate import (
            build_finland_member_exact_prestates,
        )

        affected_tree = master.ir if master is not None else None
        prestates = build_finland_member_exact_prestates(
            members=member_effect_population.members,
            affected_work_id=request.member_effect_inputs.request.affected_work_id,
            affected_tree=affected_tree,
        )
        admission = check_finland_member_effect_admission(
            member_effect_population,
            subject_work_id=request.member_effect_inputs.request.affecting_work_id,
            affected_work_id=request.member_effect_inputs.request.affected_work_id,
            prestates=prestates,
        )
        apply_account = apply_selected_family_in_source_order(
            member_effect_population,
            admission,
        )
        if sinks is not None and sinks.member_admission_accounts_out is not None:
            sinks.member_admission_accounts_out.append(admission)
        if sinks is not None and sinks.member_apply_accounts_out is not None:
            sinks.member_apply_accounts_out.append(apply_account)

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
        if _selected_family_compile_skips_resolved_op(
            op,
            target_view,
            population=member_effect_population,
            admission=admission,
            member_effect_inputs=request.member_effect_inputs,
        ):
            # Suppress compiled identity only for an exact whole-section
            # Replace whose current-call admission row is ADMITTED and
            # serving will write both seeded members. Any admission
            # residual keeps the ordinary compiled operation.
            continue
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
