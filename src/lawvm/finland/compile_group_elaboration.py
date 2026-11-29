"""Stage 2 payload elaboration for Finland compile groups."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from collections.abc import Iterable

from lawvm.core.compile_result import SourcePathology, StrictProfile
from lawvm.core.elaboration_context import (
    ReplayLookups,
    TargetContext,
    TargetUnitKind,
    build_payload_elaboration_context,
)
from lawvm.core.ir import IRNode
from lawvm.core.payload_surface import GroupSurface, PayloadSurface, build_payload_surface
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.phase_result import Finding, PhaseBuilder, PhaseResult
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.constraints import _FilterCtx, _filter_ops_by_constraints
from lawvm.finland.elaborated_group import ElaboratedGroup, build_elaborated_group
from lawvm.finland.group_ops import (
    normalize_group_ops_for_repeal_reenact,
    remap_body_root_replace_group_before_terminal_voimaantulo,
)
from lawvm.finland.helpers import _norm_num_token, _norm_row_anchor_text
from lawvm.finland.ops import AmendmentOp, OpType, FailedOp, ReplayProfile
from lawvm.finland.sparse_tail_claims import (
    SPARSE_OMISSION_TAIL_PRUNE_RULE,
    SparseOmissionTailClaim,
    prune_sparse_tail_claims_from_carrier,
)
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.statute import ReplayState
from lawvm.finland.standalone_targets import StandaloneSectionTarget
from lawvm.finland.compile_group_surface import (
    collect_recodification_omission_only_section_shell_pathologies,
)
from lawvm.finland.payload_normalize import (
    _rewrite_internal_ordered_list_inserts,
    elaborate_payload_against_live,
    prepare_payload_surface,
)
from lawvm.finland.replay_findings import _strict_rejected_source_pathology_finding
from lawvm.finland.subsection_context_account import (
    check_subsection_replace_context_preparation,
)

if TYPE_CHECKING:
    from lawvm.finland.subsection_context_account import (
        SparseReplacementReplayPrefix,
        SubsectionReplacePreparationFailure,
        SubsectionReplacePreparationFrame,
    )

_PAYLOAD_NORMALIZATION_RULE_ATTR = "lawvm_payload_normalization_rule"
_RESTORE_HEADING_FOR_EXPLICIT_FACET = "ELAB.RESTORE_HEADING_FOR_EXPLICIT_FACET"
FI_SOURCE_COMPLETE_CONTAINER_REPLACEMENT_RULE_ID = (
    "source_complete_container_replacement"
)
FI_SOURCE_COMPLETE_CONTAINER_FRAGMENTARY_MEMBER_RULE_ID = (
    "fi.source_complete_container_replacement.fragmentary_member_guard.v1"
)
FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_ACCOUNT_RULE_ID = (
    "fi.timeline.source_complete_chapter_member_inventory_account.v1"
)

@dataclass(frozen=True, slots=True)
class _ContainerTargetView:
    """Typed target fields needed by source-complete container accounting."""

    target_unit_kind: str
    target_section: str
    target_chapter: str | None
    target_part: str | None
    target_paragraph: int | None
    target_item: str | None
    target_special: str | None


def _container_target_view(op: AmendmentOp) -> _ContainerTargetView:
    """Read source-complete target fields from the typed selector owner."""
    selector = op.target_selector
    focus = selector.relative_path[0]
    target_chapter: str | None = None
    target_part: str | None = None
    for segment in selector.scope.path:
        if segment.kind == "chapter":
            target_chapter = segment.label
        elif segment.kind == "part":
            target_part = segment.label
    target_paragraph: int | None = None
    target_item: str | None = None
    for segment in selector.relative_path[1:]:
        if segment.kind == "subsection":
            target_paragraph = int(segment.label)
        elif segment.kind == "item":
            target_item = segment.label
    return _ContainerTargetView(
        target_unit_kind=focus.kind,
        target_section=focus.label,
        target_chapter=target_chapter,
        target_part=target_part,
        target_paragraph=target_paragraph,
        target_item=target_item,
        target_special=selector.special_raw,
    )


def _has_recodification_transfer_context(
    *,
    johto: str,
    target_unit_kind: TargetUnitKind,
    target_norm: str,
) -> bool:
    if target_unit_kind not in {"chapter", "part"}:
        return False
    lowered = johto.lower()
    if "siirret" not in lowered:
        return False
    compact_johto = "".join(lowered.split())
    compact_target = target_norm.lower().replace(" ", "")
    return bool(compact_target) and compact_target in compact_johto


def _internal_replay_scope_row(
    *,
    source_statute: str,
    target_unit_kind: str,
    target_norm: str,
    target_chapter: str | None,
) -> dict[str, object]:
    """Canonical neutral replay-meta scope row for internal Finland reporting."""
    return {
        "source_statute": source_statute,
        "target_unit_kind": target_unit_kind,
        "target_norm": target_norm,
        "target_chapter": str(target_chapter or ""),
    }


def _internal_elaboration_observation_row(
    *,
    kind: str,
    stage: str,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    target_chapter: str | None,
    detail: dict[str, object],
) -> dict[str, object]:
    return {
        "kind": kind,
        "stage": stage,
        "detail": dict(detail),
        **_internal_replay_scope_row(
            source_statute=source_statute,
            target_unit_kind=target_unit_kind,
            target_norm=target_norm,
            target_chapter=target_chapter,
        ),
    }


def _restore_source_heading_for_explicit_heading_facet(
    *,
    source_model: AmendmentSourceModel | None,
    prepared_muutos_ir: IRNode | None,
    group_ops: list[AmendmentOp],
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    target_chapter: str | None,
    target_part: str | None,
) -> tuple[IRNode | None, dict[str, object] | None]:
    """Keep a typed source heading available for an explicit heading-facet op.

    Sparse subsection preparation may project a section payload down to the
    targeted subsection and remove the heading. When the johtolause also names
    the same section's ``otsikko``, the heading is source-owned by that explicit
    facet op; copy it from the typed source-model payload rather than guessing
    from prose or widening the subsection payload.
    """
    if (
        target_unit_kind != "section"
        or source_model is None
        or prepared_muutos_ir is None
        or prepared_muutos_ir.kind is not IRNodeKind.SECTION
    ):
        return prepared_muutos_ir, None
    if any(child.kind is IRNodeKind.HEADING for child in prepared_muutos_ir.children):
        return prepared_muutos_ir, None

    target_norm_key = _norm_num_token(str(target_norm or ""))
    has_heading_op = any(
        selector.relative_path[0].kind == "section"
        and _norm_num_token(selector.relative_path[0].label) == target_norm_key
        and selector.special_raw == "otsikko"
        for op in group_ops
        for selector in (op.target_selector,)
    )
    if not has_heading_op:
        return prepared_muutos_ir, None

    lookup = source_model.lookup_payload_ir(
        target_unit_kind,
        target_norm,
        target_chapter=target_chapter,
        target_part=target_part,
    )
    source_payload = lookup.payload_ir
    if source_payload is None:
        return prepared_muutos_ir, None
    source_heading = next(
        (child for child in source_payload.children if child.kind is IRNodeKind.HEADING),
        None,
    )
    if source_heading is None:
        return prepared_muutos_ir, None

    children = list(prepared_muutos_ir.children)
    insert_at = 1 if children and children[0].kind is IRNodeKind.NUM else 0
    children.insert(insert_at, source_heading)
    restored = IRNode(
        kind=prepared_muutos_ir.kind,
        label=prepared_muutos_ir.label,
        text=prepared_muutos_ir.text,
        attrs={
            **dict(prepared_muutos_ir.attrs),
            _PAYLOAD_NORMALIZATION_RULE_ATTR: _RESTORE_HEADING_FOR_EXPLICIT_FACET,
        },
        children=tuple(children),
    )
    return restored, {
        "target_unit_kind": target_unit_kind,
        "target_norm": target_norm,
        "source_payload_status": lookup.lookup_status,
        "heading_text_chars": len(str(source_heading.text or "")),
    }


def drop_payloadless_source_replace_shadowed_by_same_group_relabel(
    group_ops: list[AmendmentOp],
    *,
    muutos_ir: IRNode | None,
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    target_chapter: str | None,
    target_part: str | None,
) -> tuple[list[AmendmentOp], list[FailedOp]]:
    """Reject payloadless whole-section REPLACE ops shadowed by same-group relabel."""
    if muutos_ir is not None or target_unit_kind != "section":
        return group_ops, []
    if not any(op.op_type == OpType.RENUMBER for op in group_ops):
        return group_ops, []

    kept_ops: list[AmendmentOp] = []
    rejected_ops: list[FailedOp] = []
    for op in group_ops:
        selector = op.target_selector
        focus = selector.relative_path[0]
        target_chapter_from_selector = next(
            (
                segment.label
                for segment in selector.scope.path
                if segment.kind == "chapter"
            ),
            None,
        )
        target_part_from_selector = next(
            (
                segment.label
                for segment in selector.scope.path
                if segment.kind == "part"
            ),
            None,
        )
        has_descendant = any(
            segment.kind in {"subsection", "item", "subitem"}
            for segment in selector.relative_path
        )
        if (
            op.op_type == OpType.REPLACE
            and focus.kind == "section"
            and _norm_num_token(focus.label) == target_norm
            and not has_descendant
            and selector.special_raw is None
            and target_chapter_from_selector == target_chapter
            and target_part_from_selector == target_part
        ):
            rejected_ops.append(
                FailedOp.from_scope(
                    amendment_id=str(op.source_statute or ""),
                    description=str(op.description()),
                    action_type=op.op_type,
                    reason="payloadless_source_replace_shadowed_by_relabel",
                    reason_code="ELAB.PAYLOADLESS_REPLACE_SHADOWED_BY_RELABEL",
                    target_section=target_norm,
                    target_unit_kind="section",
                    target_chapter=target_chapter,
                    target_part=target_part,
                )
            )
            continue
        kept_ops.append(op)
    return kept_ops, rejected_ops


def _source_complete_container_replacement_witness(
    *,
    raw_muutos_ir: IRNode | None,
    group_ops: list[AmendmentOp],
    target_unit_kind: TargetUnitKind,
    target_norm: str,
) -> PayloadCompletenessWitness | None:
    """Complete-source witness for whole container replacements.

    Container elaboration may merge live children into a chapter/part payload so
    replay has enough context to execute local section updates. The raw source
    payload still owns the authoritative child set for a whole-container REPLACE;
    carry that set explicitly so timeline snapshotting does not treat live-merged
    children as source-owned.
    """
    if target_unit_kind not in {"chapter", "part"}:
        return None
    expected_kind = IRNodeKind.CHAPTER if target_unit_kind == "chapter" else IRNodeKind.PART
    if raw_muutos_ir is None or raw_muutos_ir.kind is not expected_kind:
        return None
    if raw_muutos_ir.label and _norm_num_token(raw_muutos_ir.label) != target_norm:
        return None
    whole_replaces: list[AmendmentOp] = []
    for op in group_ops:
        view = _container_target_view(op)
        if (
            op.op_type == OpType.REPLACE
            and view.target_unit_kind == target_unit_kind
            and view.target_paragraph is None
            and not view.target_item
            and (
                not view.target_special
                or view.target_special in {"otsikko", "otsikko_edella"}
            )
        ):
            whole_replaces.append(op)
    if len(whole_replaces) != 1:
        return None
    child_kind = IRNodeKind.SECTION if target_unit_kind == "chapter" else IRNodeKind.CHAPTER
    child_labels = tuple(
        sorted(
            {
                _norm_num_token(child.label)
                for child in raw_muutos_ir.children
                if child.kind is child_kind and child.label
            }
        )
    )
    if not child_labels:
        return None
    fragmentary_child_labels = _source_complete_fragmentary_child_labels(
        raw_child_labels=set(child_labels),
        group_ops=group_ops,
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
    )
    if fragmentary_child_labels:
        # A container payload cannot authorize omission of a child whose
        # canonical operation targets only a descendant/facet of that child.
        # The typed descendant operation owns only its declared region; treating
        # the wrapper as a complete snapshot would turn an expression carrier
        # into sibling repeals (the 2011/535 chapter-3 shape is the witness).
        return None
    detail: dict[str, object] = {"source_child_labels": child_labels}
    if target_unit_kind == "chapter":
        direct_member_labels: dict[str, tuple[str, str]] = {}
        duplicate_member_labels = False
        for member in group_ops:
            columns = _container_target_view(member)
            if (
                member.op_type not in {OpType.INSERT, OpType.REPLACE}
                or columns.target_unit_kind != "section"
                or columns.target_paragraph is not None
                or columns.target_item
                or columns.target_special
                or not columns.target_section
            ):
                continue
            label = _norm_num_token(columns.target_section)
            parent = (
                _norm_num_token(columns.target_part or ""),
                _norm_num_token(columns.target_chapter or ""),
            )
            if label in direct_member_labels and direct_member_labels[label] != parent:
                duplicate_member_labels = True
                break
            direct_member_labels[label] = parent
        if (
            not duplicate_member_labels
            and set(child_labels).issubset(direct_member_labels)
        ):
            local_labels = tuple(
                sorted(
                    label
                    for label in child_labels
                    if direct_member_labels[label]
                    == ("", _norm_num_token(target_norm))
                )
            )
            foreign_labels = tuple(
                sorted(set(child_labels) - set(local_labels))
            )
            if local_labels and foreign_labels:
                detail.update(
                    {
                        "source_member_inventory_rule": (
                            FI_SOURCE_COMPLETE_CHAPTER_MEMBER_INVENTORY_ACCOUNT_RULE_ID
                        ),
                        "source_member_inventory_local_labels": local_labels,
                        "source_member_inventory_foreign_labels": foreign_labels,
                    }
                )
    return PayloadCompletenessWitness(
        kind="complete",
        reasons=(FI_SOURCE_COMPLETE_CONTAINER_REPLACEMENT_RULE_ID,),
        tail_policy="replace_if_target_scope_requires",
        detail=detail,
    )


def _source_complete_fragmentary_child_labels(
    *,
    raw_child_labels: set[str],
    group_ops: list[AmendmentOp],
    target_unit_kind: TargetUnitKind,
    target_norm: str,
) -> tuple[str, ...]:
    """Return source children owned only by descendant operations.

    The source-complete container rule is intentionally narrower than ordinary
    payload completeness.  A chapter heading carrier may include section
    wrappers that are merely context for paragraph/subsection operations.  Such
    a wrapper is not a legal snapshot of the chapter membership and must not
    drive omission/repeal recovery.
    """
    if target_unit_kind != "chapter" or not raw_child_labels:
        return ()
    chapter_norm = _norm_num_token(target_norm)
    fragmentary: set[str] = set()
    for member in group_ops:
        columns = _container_target_view(member)
        if (
            columns.target_unit_kind != "section"
            or not columns.target_section
            or _norm_num_token(columns.target_section) not in raw_child_labels
            or _norm_num_token(columns.target_chapter or "") != chapter_norm
        ):
            continue
        if (
            columns.target_paragraph is not None
            or bool(columns.target_item)
            or bool(columns.target_special)
        ):
            fragmentary.add(_norm_num_token(columns.target_section))
    return tuple(sorted(fragmentary))


def _merge_source_container_replacement_witness(
    payload_completeness: PayloadCompletenessWitness | None,
    source_witness: PayloadCompletenessWitness | None,
) -> PayloadCompletenessWitness | None:
    """Attach raw-source container child ownership to compatible completeness."""
    if source_witness is None:
        return payload_completeness
    if payload_completeness is None:
        return source_witness
    if (
        payload_completeness.kind != "complete"
        or payload_completeness.tail_policy != "replace_if_target_scope_requires"
    ):
        return payload_completeness
    reasons = tuple(
        dict.fromkeys((*payload_completeness.reasons, *source_witness.reasons))
    )
    detail = {
        **dict(payload_completeness.detail or {}),
        **dict(source_witness.detail or {}),
    }
    return PayloadCompletenessWitness(
        kind=payload_completeness.kind,
        reasons=reasons,
        tail_policy=payload_completeness.tail_policy,
        detail=detail,
    )


_REJECTED_OPERATION_MESSAGE = "operation rejected before apply"


def rejected_operation_findings(failed_ops: Iterable[Any], stage: str) -> list[Finding]:
    """Paired rejected-before-apply findings for a batch of failed ops."""
    findings: list[Finding] = []
    for failed in failed_ops:
        findings.append(
            Finding(
                kind="ELAB.REJECTED_OPERATION",
                role="observation",
                stage=stage,
                detail={**failed.as_detail(), "message": _REJECTED_OPERATION_MESSAGE},
                source_statute=failed.amendment_id,
                blocking=False,
            )
        )
    for failed in failed_ops:
        findings.append(
            Finding(
                kind="ELAB.STRICT_REJECTED_OPERATION",
                role="obligation",
                stage=stage,
                detail={**failed.as_detail(), "message": _REJECTED_OPERATION_MESSAGE},
                source_statute=failed.amendment_id,
                blocking=True,
            )
        )
    return findings


def _payload_normalization_observation_rows(
    muutos_ir: IRNode | None,
    *,
    source_statute: str,
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    target_chapter: str | None,
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    if muutos_ir is None:
        return rows

    def walk(node: IRNode, path: tuple[str, ...]) -> None:
        raw_rules = (node.attrs[_PAYLOAD_NORMALIZATION_RULE_ATTR] if _PAYLOAD_NORMALIZATION_RULE_ATTR in node.attrs else ())
        rules = tuple(raw_rules) if isinstance(raw_rules, tuple) else ((str(raw_rules),) if raw_rules else ())
        for rule in rules:
            if not rule:
                continue
            rows.append(
                _internal_elaboration_observation_row(
                    kind=rule,
                    stage="group_payload_normalization",
                    detail={
                        "rule": rule,
                        "payload_path": "/".join((*path, f"{node.kind.value}:{node.label or ''}")),
                    },
                    source_statute=source_statute,
                    target_unit_kind=target_unit_kind,
                    target_norm=target_norm,
                    target_chapter=target_chapter,
                )
            )
        child_prefix = (*path, f"{node.kind.value}:{node.label or ''}")
        for child in node.children:
            walk(child, child_prefix)

    walk(muutos_ir, ())
    return rows


def _capture_subsection_replace_preparation(
    *,
    request: ElaborateGroupRequest,
    raw_muutos_ir: IRNode | None,
    expanded_muutos_ir: IRNode | None,
    slot_assignment: object | None,
    payload_completeness: PayloadCompletenessWitness | None,
    group_ops: list[AmendmentOp],
    target_norm: str,
    target_chapter: str,
) -> "SubsectionReplacePreparationFrame | SubsectionReplacePreparationFailure | None":
    """Retain a process-local preparation frame when the bounded domain matches.

    Returns None outside the domain or when the compile anchor was not
    supplied (observer compiles). Returns a typed Failure when the domain
    was attempted and the preparation checker emitted residuals. Never
    authorizes replay.
    """
    from lawvm.finland.payload_normalize import SubsectionSlotAssignmentResult
    from lawvm.finland.subsection_context_account import (
        SubsectionReplacePreparationFailure,
    )

    master = request.subsection_context_master
    compile_tree = master.ir if master is not None else None
    compile_rev = request.subsection_context_compile_revision
    process_token = request.subsection_context_process_call_token
    if (
        compile_tree is None
        or compile_rev is None
        or process_token is None
        or raw_muutos_ir is None
        or expanded_muutos_ir is None
        or type(slot_assignment) is not SubsectionSlotAssignmentResult
        or not slot_assignment.unassigned_payload_slots
        or payload_completeness is None
        or payload_completeness.kind != "fragmentary"
        or payload_completeness.tail_policy != "preserve_unstated_tail"
    ):
        return None
    reasons = tuple(payload_completeness.reasons or ())
    detail = dict(payload_completeness.detail or {})
    sparse_ok = (
        "unassigned_sparse_payload_slots" in reasons
        or bool(detail.get("unassigned_sparse_payload_slots"))
        or detail.get("reason") == "unassigned_sparse_payload_slots"
    )
    if not sparse_ok:
        return None
    replace_ops = [
        op
        for op in group_ops
        if op.op_type == OpType.REPLACE
        and _container_target_view(op).target_paragraph is not None
        and not _container_target_view(op).target_item
        and not _container_target_view(op).target_special
    ]
    if len(group_ops) != 1 or len(replace_ops) != 1:
        return None
    op = replace_ops[0]
    compile_operation_source = op.lo.source if op.lo is not None else None
    op_id = op.op_id or ""
    if not op_id or not slot_assignment.has_stable_op_id(op_id):
        return None
    target_paragraph = _container_target_view(op).target_paragraph
    if target_paragraph is None:
        return None
    target_subsection = str(target_paragraph)
    target_view = _container_target_view(op)
    selector_scope_path = tuple(
        (str(segment.kind), str(segment.label))
        for segment in op.target_selector.scope.path
    )
    selector_relative_path = tuple(
        (str(segment.kind), str(segment.label))
        for segment in op.target_selector.relative_path
    )
    target_path = (*selector_scope_path, *selector_relative_path)
    operation_target_path = (
        tuple(op.lo.target.path) if op.lo is not None else ()
    )
    # The selector and lowered operation are the existing typed target waist.
    # Do not rebuild a part/chapter from the surface target after scope
    # recovery: a source section may have moved since its authored wrapper.
    if target_path != operation_target_path:
        return None
    if tuple(kind for kind, _label in target_path) not in {
        ("chapter", "section", "subsection"),
        ("part", "chapter", "section", "subsection"),
    }:
        return None
    target_section = next(
        (label for kind, label in target_path if kind == "section"), None
    )
    chapter = next(
        (label for kind, label in target_path if kind == "chapter"), None
    )
    if (
        chapter is None
        or target_section is None
        or target_section != target_norm
        or target_path[-1] != ("subsection", target_subsection)
        or target_view.target_chapter not in (None, chapter)
        or target_view.target_part
        not in (
            None,
            next((label for kind, label in target_path if kind == "part"), None),
        )
    ):
        return None
    live_section = request.target_ctx.live_node
    if live_section is None or type(live_section) is not IRNode:
        return None
    if type(compile_tree) is not IRNode:
        return None
    source_work_id = request.subsection_context_source_work_id or request.source_model.source_ref
    history = request.sparse_replay_prefix
    cited_id = op.target_version_statute_id
    if history is not None and master is not None and cited_id and len(target_path) == 3:
        from lawvm.finland._receipt_path_norm import _qualify_canonical_receipt_storage_path
        from lawvm.finland.frontend_compile import _compiled_cited_section_scopes

        if _qualify_canonical_receipt_storage_path(compile_tree, target_path[:-1]) is None:
            cited_scope = _compiled_cited_section_scopes(
                cited_id=cited_id,
                amendment_id=source_work_id,
                parent_id=history.current_slot.source_parent_id,
                master=master,
                required_sections=(target_section,),
            ).get(target_section)
            if cited_scope != (None, chapter):
                history = None
        else:
            history = None
    else:
        history = None
    result = check_subsection_replace_context_preparation(
        source_body_before_expansion=raw_muutos_ir,
        live_section=live_section,
        expanded_payload=expanded_muutos_ir,
        slot_assignment=slot_assignment,
        op_id=op_id,
        target_canonical_path=target_path,
        compile_tree=compile_tree,
        preparation_revision=compile_rev,
        lookup_snapshot_rev=request.lookups.snapshot_rev,
        source_work_id=source_work_id,
        target_chapter=chapter,
        target_section=target_section,
        target_subsection=target_subsection,
        payload_completeness=payload_completeness,
        process_call_token=process_token,
        captured_operation_source=compile_operation_source,
        historical_replay_prefix=history,
        historical_cited_work_id=cited_id if history is not None else None,
        group_op_count=1,
        action_is_replace=True,
    )
    if isinstance(result, tuple):
        # Retain typed residuals for member-account transport. Do not forge a
        # successful frame; do not collapse to silent None.
        from lawvm.finland.subsection_context_account import (
            source_snippet_from_node,
        )

        enriched: list = []
        for residual in result:
            snippet = residual.source_snippet
            if not snippet:
                snippet = source_snippet_from_node(raw_muutos_ir) or source_snippet_from_node(
                    expanded_muutos_ir
                )
            if snippet and snippet != residual.source_snippet:
                from dataclasses import replace as dc_replace

                enriched.append(dc_replace(residual, source_snippet=snippet[:360]))
            else:
                enriched.append(residual)
        return SubsectionReplacePreparationFailure(
            op_id=op_id,
            source_work_id=request.subsection_context_source_work_id
            or request.source_model.source_ref,
            target_canonical_path=target_path,
            residuals=tuple(enriched),
            preparation_revision=compile_rev,
            compile_tree=compile_tree,
            process_call_token=process_token,
            slot_assignment_occurrence=slot_assignment,
        )
    return result


@dataclass(frozen=True, slots=True)
class ElaborateGroupRequest:
    """Typed inputs for compile-group payload elaboration."""

    target_ctx: TargetContext
    lookups: ReplayLookups
    group_surface: GroupSurface
    group_ops: list[AmendmentOp]
    standalone_section_targets: set[str]
    foreign_scoped_standalone_section_targets: set[str]
    foreign_scoped_replace_section_targets: set[str]
    effective_target_part: str | None
    source_model: AmendmentSourceModel
    johto: str
    profile: ReplayProfile
    strict_profile: StrictProfile | None
    foreign_scoped_descendant_section_targets: set[str] = field(default_factory=set)
    foreign_scoped_replace_section_target_scopes: frozenset[StandaloneSectionTarget] = frozenset()
    sparse_omission_tail_claims: tuple[SparseOmissionTailClaim, ...] = ()
    # Main-fold compile anchor for Approach A preparation capture.
    subsection_context_master: ReplayState | None = None
    subsection_context_compile_revision: int | None = None
    subsection_context_process_call_token: object | None = None
    subsection_context_source_work_id: str = ""
    sparse_replay_prefix: "SparseReplacementReplayPrefix | None" = None


def elaborate_group(request: ElaborateGroupRequest) -> PhaseResult[ElaboratedGroup]:
    """Stage 2: elaborate payload against live state."""
    target_ctx = request.target_ctx
    lookups = request.lookups
    group_surface = request.group_surface
    group_ops = request.group_ops
    standalone_section_targets = request.standalone_section_targets
    foreign_scoped_standalone_section_targets = (
        request.foreign_scoped_standalone_section_targets
    )
    foreign_scoped_replace_section_targets = request.foreign_scoped_replace_section_targets
    foreign_scoped_descendant_section_targets = (
        request.foreign_scoped_descendant_section_targets
    )
    foreign_scoped_replace_section_target_scopes = (
        request.foreign_scoped_replace_section_target_scopes
    )
    target_part = request.effective_target_part
    source_model = request.source_model
    johto = request.johto
    profile = request.profile
    strict_profile = request.strict_profile

    target_unit_kind = group_surface.target_unit_kind
    target_norm = group_surface.target_norm
    target_chapter = group_surface.target_chapter
    observation_source_statute = group_surface.source_statute
    muutos_ir = group_surface.body_ir
    raw_muutos_ir = muutos_ir
    expression_row_aliases = request.source_model.lookup_expression_row_anchor_aliases(
        target_unit_kind,
        target_norm,
        target_chapter,
        target_part,
    )
    payload_ctx = build_payload_elaboration_context(
        target_ctx,
        lookups,
        row_anchor_normalizer=_norm_row_anchor_text,
        row_anchor_aliases={
            alias.operation_anchor: alias.payload_anchor
            for alias in expression_row_aliases
        },
    )
    muutos_ir, pre_prepare_pruned_sparse_tail_claims = prune_sparse_tail_claims_from_carrier(
        muutos_ir,
        request.sparse_omission_tail_claims,
        target_norm=target_norm,
        target_chapter=target_chapter,
        target_part=target_part,
    )
    pre_prepare_observations: list[dict[str, object]] = []
    if expression_row_aliases:
        pre_prepare_observations.append(
            _internal_elaboration_observation_row(
                kind="ELAB.NAMED_ROW_EXPRESSION_PAIR_BRIDGE",
                stage="group_payload_normalization",
                detail={
                    "rule_id": "fi.named_table_row_expression_pair_bridge.v1",
                    "source_shape": "paired_expression_structural_row_alias",
                    "aliases": [alias.as_detail() for alias in expression_row_aliases],
                    "strict_disposition": "block_if_not_unique",
                },
                source_statute=observation_source_statute,
                target_unit_kind=target_unit_kind,
                target_norm=target_norm,
                target_chapter=target_chapter,
            )
        )
    if pre_prepare_pruned_sparse_tail_claims:
        pre_prepare_observations.append(
            _internal_elaboration_observation_row(
                kind=SPARSE_OMISSION_TAIL_PRUNE_RULE,
                stage="group_payload_normalization",
                detail={
                    "target_unit_kind": target_unit_kind,
                    "target_norm": target_norm,
                    "target_chapter": target_chapter or "",
                    "pruned_claims": [
                        claim.detail() for claim in pre_prepare_pruned_sparse_tail_claims
                    ],
                },
                source_statute=observation_source_statute,
                target_unit_kind=target_unit_kind,
                target_norm=target_norm,
                target_chapter=target_chapter,
            )
        )
    # Source body after named pre-prepare dispositions, before live-context
    # expansion — the Approach A preparation frame's S.
    source_body_before_expansion = muutos_ir
    muutos_ir = prepare_payload_surface(
        payload_ctx,
        group_ops,
        muutos_ir,
        profile,
        strict_profile,
    )
    local_rejected_ops: list[FailedOp] = []
    internal_list_rewrite = _rewrite_internal_ordered_list_inserts(
        payload_ctx,
        target_unit_kind,
        muutos_ir,
        group_ops,
    )
    group_ops = list(internal_list_rewrite.group_ops)
    muutos_ir = internal_list_rewrite.muutos_ir
    local_rejected_ops.extend(internal_list_rewrite.rejected_ops)
    if internal_list_rewrite.observation is not None:
        pre_prepare_observations.append(
            _internal_elaboration_observation_row(
                kind=str(internal_list_rewrite.observation.kind or ""),
                stage=str(internal_list_rewrite.observation.stage or ""),
                detail=dict(internal_list_rewrite.observation.detail or {}),
                source_statute=observation_source_statute,
                target_unit_kind=target_unit_kind,
                target_norm=target_norm,
                target_chapter=target_chapter,
            )
        )
    heading_restore_observation: dict[str, object] | None = None
    muutos_ir, heading_restore_observation = _restore_source_heading_for_explicit_heading_facet(
        source_model=source_model,
        prepared_muutos_ir=muutos_ir,
        group_ops=group_ops,
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
        target_chapter=target_chapter,
        target_part=target_part,
    )
    prepared_payload_observations = _payload_normalization_observation_rows(
        muutos_ir,
        source_statute=observation_source_statute,
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
        target_chapter=target_chapter,
    )
    surface: PayloadSurface = build_payload_surface(
        muutos_ir,
        group_surface.cross_heading_ir,
        source_statute=observation_source_statute,
    )

    fctx = _FilterCtx(
        muutos_ir=muutos_ir,
        johto=johto,
        source_model=source_model,
    )
    group_ops = _filter_ops_by_constraints(group_ops, fctx, rejected_ops_out=local_rejected_ops)
    group_ops, shadowed_replace_rejections = drop_payloadless_source_replace_shadowed_by_same_group_relabel(
        group_ops,
        muutos_ir=muutos_ir,
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
        target_chapter=target_chapter,
        target_part=target_part,
    )
    local_rejected_ops.extend(shadowed_replace_rejections)
    if not group_ops:
        elaborated = build_elaborated_group(
            muutos_ir=None,
            cross_ir=group_surface.cross_heading_ir,
            group_ops=[],
            remapped_target_norm=target_norm,
            slot_assignment=None,
            was_filtered=True,
            payload_surface=surface,
            payload_completeness=None,
        )
        b = PhaseBuilder()
        b.add_findings(
            Finding(
                kind="ELAB.STRICT_REJECTED_OPERATION",
                role="obligation",
                stage="_elaborate_group",
                detail={**failed.as_detail(), "message": "operation rejected before apply"},
                source_statute=failed.amendment_id,
                blocking=True,
            )
            for failed in local_rejected_ops
        )
        b.add_findings(
            Finding(
                kind=str(observation.get("kind", "")),
                role="observation",
                stage="_elaborate_group",
                detail=dict(observation),
                source_statute=str(
                    observation.get(
                        "source_statute",
                        observation_source_statute,
                    )
                ),
                blocking=False,
            )
            for observation in pre_prepare_observations
            if str(observation.get("kind", "")).strip()
        )
        return b.finish(elaborated)

    payload_norm = elaborate_payload_against_live(
        payload_ctx,
        group_ops,
        muutos_ir,
        standalone_section_targets,
        foreign_scoped_standalone_section_targets=foreign_scoped_standalone_section_targets,
        foreign_scoped_descendant_section_targets=foreign_scoped_descendant_section_targets,
        foreign_scoped_replace_section_targets=foreign_scoped_replace_section_targets,
        foreign_scoped_replace_section_target_scopes=foreign_scoped_replace_section_target_scopes,
        recodification_transfer_context=_has_recodification_transfer_context(
            johto=johto,
            target_unit_kind=target_unit_kind,
            target_norm=target_norm,
        ),
        sparse_omission_tail_claims=request.sparse_omission_tail_claims,
        surface=surface,
        source_section=raw_muutos_ir if len(request.group_ops) == 1 else None,
    )
    muutos_ir = payload_norm.muutos_ir
    group_ops = list(payload_norm.group_ops)
    raw_source_child_labels = {
        _norm_num_token(child.label)
        for child in (raw_muutos_ir.children if raw_muutos_ir is not None else ())
        if child.kind is IRNodeKind.SECTION and child.label
    }
    fragmentary_source_child_labels = _source_complete_fragmentary_child_labels(
        raw_child_labels=raw_source_child_labels,
        group_ops=group_ops,
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
    )
    source_container_witness = _source_complete_container_replacement_witness(
        raw_muutos_ir=raw_muutos_ir,
        group_ops=group_ops,
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
    )
    payload_completeness = _merge_source_container_replacement_witness(
        payload_norm.payload_completeness,
        source_container_witness,
    )

    local_source_pathologies: list[SourcePathology] = list(payload_norm.source_pathologies or [])
    local_source_pathologies.extend(
        collect_recodification_omission_only_section_shell_pathologies(
            group_ops=group_ops,
            target_unit_kind=target_unit_kind,
            target_norm=target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
            source_model=source_model,
        )
    )
    if fragmentary_source_child_labels:
        local_source_pathologies.append(
            SourcePathology(
                code=FI_SOURCE_COMPLETE_CONTAINER_FRAGMENTARY_MEMBER_RULE_ID,
                message=(
                    "A container payload included section wrappers whose typed "
                    "operations target only descendants; source-complete omission "
                    "recovery was withheld."
                ),
                source_statute=observation_source_statute,
                target_unit_kind=target_unit_kind,
                target_label=target_norm,
                detail={
                    "diagnostic_reason": "fragmentary_source_child_operation",
                    "source_child_labels": tuple(sorted(raw_source_child_labels)),
                    "fragmentary_child_labels": fragmentary_source_child_labels,
                    "strict_disposition": "block",
                },
            )
        )
    local_elaboration_observations: list[dict[str, object]] = [
        *pre_prepare_observations,
        *prepared_payload_observations,
        *[
        _internal_elaboration_observation_row(
            kind=str(observation.kind or ""),
            stage=str(observation.stage or ""),
            detail=dict(observation.detail or {}),
            source_statute=observation_source_statute,
            target_unit_kind=target_unit_kind,
            target_norm=target_norm,
            target_chapter=target_chapter,
        )
        for observation in (payload_norm.elaboration_observations or [])
        if str(observation.kind or "").strip()
        ],
    ]
    if heading_restore_observation is not None:
        local_elaboration_observations.append(
            _internal_elaboration_observation_row(
                kind=_RESTORE_HEADING_FOR_EXPLICIT_FACET,
                stage="group_payload_normalization",
                detail=heading_restore_observation,
                source_statute=observation_source_statute,
                target_unit_kind=target_unit_kind,
                target_norm=target_norm,
                target_chapter=target_chapter,
            )
        )
    slot_assignment = payload_norm.slot_assignment
    local_payload_completeness: list[dict[str, object]] = (
        [
            _internal_elaboration_observation_row(
                kind="ELAB.PAYLOAD_COMPLETENESS",
                stage="group_payload_normalization",
                detail={
                    "payload_completeness_kind": str(payload_completeness.kind or ""),
                    "reasons": list(payload_completeness.reasons or []),
                    "tail_policy": str(payload_completeness.tail_policy or ""),
                    **dict(payload_completeness.detail or {}),
                },
                source_statute=observation_source_statute,
                target_unit_kind=target_unit_kind,
                target_norm=target_norm,
                target_chapter=target_chapter,
            )
        ]
        if payload_completeness is not None
        else []
    )
    local_sparse_slot_bindings: list[dict[str, object]] = [
        {
            **_internal_replay_scope_row(
                source_statute=observation_source_statute,
                target_unit_kind=target_unit_kind,
                target_norm=target_norm,
                target_chapter=target_chapter,
            ),
            "op_description": binding.op_description,
            "op_type": binding.op_type,
            "target_paragraph": binding.target_paragraph,
            "target_item": binding.target_item or "",
            "target_special": binding.target_special or "",
            "payload_slot_index": binding.payload_slot_index,
            "payload_slot_label": binding.payload_slot_label,
        }
        for binding in (slot_assignment.sparse_slot_bindings if slot_assignment is not None else [])
    ]
    local_sparse_leftovers: list[dict[str, object]] = (
        [
            {
                **_internal_replay_scope_row(
                    source_statute=observation_source_statute,
                    target_unit_kind=target_unit_kind,
                    target_norm=target_norm,
                    target_chapter=target_chapter,
                ),
                "unassigned_slots": list(slot_assignment.unassigned_payload_slots),
            }
        ]
        if slot_assignment is not None and slot_assignment.unassigned_payload_slots
        else []
    )
    local_rejected_ops.extend(payload_norm.rejected_ops or ())
    local_strict_rejection_findings: list[Finding] = []
    if strict_profile is not None and payload_norm.source_pathologies:
        local_strict_rejection_findings.extend(
            _strict_rejected_source_pathology_finding(
                pathology,
                stage="_elaborate_group",
                fallback_source_statute=observation_source_statute,
            )
            for pathology in payload_norm.source_pathologies
        )

    if not group_ops:
        elaborated = build_elaborated_group(
            muutos_ir=None,
            cross_ir=group_surface.cross_heading_ir,
            group_ops=[],
            remapped_target_norm=target_norm,
            slot_assignment=None,
            was_filtered=True,
            payload_surface=surface,
            payload_completeness=payload_completeness,
        )
    else:
        fctx.slot_assignment = slot_assignment
        group_ops = _filter_ops_by_constraints(group_ops, fctx, rejected_ops_out=local_rejected_ops)
        group_ops = normalize_group_ops_for_repeal_reenact(group_ops)
        remapped = remap_body_root_replace_group_before_terminal_voimaantulo(
            target_ctx, lookups, muutos_ir, group_ops
        )
        remapped_target_norm = remapped.target_norm
        muutos_ir = remapped.muutos_ir
        group_ops = remapped.group_ops
        captured = _capture_subsection_replace_preparation(
            request=request,
            raw_muutos_ir=source_body_before_expansion,
            expanded_muutos_ir=muutos_ir,
            slot_assignment=slot_assignment,
            payload_completeness=payload_completeness,
            group_ops=group_ops,
            target_norm=remapped_target_norm,
            target_chapter=target_chapter or "",
        )
        from lawvm.finland.subsection_context_account import (
            SubsectionReplacePreparationFailure,
            SubsectionReplacePreparationFrame,
        )

        subsection_replace_preparation = (
            captured if isinstance(captured, SubsectionReplacePreparationFrame) else None
        )
        subsection_replace_preparation_failure = (
            captured if isinstance(captured, SubsectionReplacePreparationFailure) else None
        )
        elaborated = build_elaborated_group(
            muutos_ir=muutos_ir,
            cross_ir=group_surface.cross_heading_ir,
            group_ops=group_ops,
            remapped_target_norm=remapped_target_norm,
            slot_assignment=slot_assignment,
            source_pathologies=local_source_pathologies,
            was_filtered=False,
            payload_surface=surface,
            payload_completeness=payload_completeness,
            subsection_replace_preparation=subsection_replace_preparation,
            subsection_replace_preparation_failure=subsection_replace_preparation_failure,
        )

    b = PhaseBuilder()
    b.add_findings(rejected_operation_findings(local_rejected_ops, "_elaborate_group"))
    b.add_findings(
        Finding(
            kind="ELAB.SOURCE_PATHOLOGY",
            role="observation",
            stage="_elaborate_group",
            detail=p.as_detail(),
            source_statute=p.source_statute or observation_source_statute,
            blocking=False,
        )
        for p in local_source_pathologies
    )
    b.add_findings(
        Finding(
            kind=str(o.get("kind", "")),
            role="observation",
            stage="_elaborate_group",
            detail=dict(o),
            source_statute=str(o.get("source_statute", observation_source_statute)),
            blocking=False,
        )
        for o in local_elaboration_observations
        if str(o.get("kind", "")).strip()
    )
    b.add_findings(
        Finding(
            kind="ELAB.PAYLOAD_COMPLETENESS",
            role="observation",
            stage="_elaborate_group",
            detail=dict(witness),
            source_statute=str(witness.get("source_statute", observation_source_statute)),
            blocking=False,
        )
        for witness in local_payload_completeness
    )
    b.add_findings(
        Finding(
            kind="ELAB.SPARSE_SLOT_BINDING",
            role="observation",
            stage="_elaborate_group",
            detail=dict(binding),
            source_statute=str(binding.get("source_statute", observation_source_statute)),
            blocking=False,
        )
        for binding in local_sparse_slot_bindings
    )
    b.add_findings(
        Finding(
            kind="ELAB.SPARSE_PAYLOAD_LEFTOVER",
            role="obligation",
            stage="_elaborate_group",
            detail=dict(leftover),
            blocking=False,
        )
        for leftover in local_sparse_leftovers
    )
    b.add_findings(local_strict_rejection_findings)

    return b.finish(elaborated)


_drop_payloadless_source_replace_shadowed_by_same_group_relabel = (
    drop_payloadless_source_replace_shadowed_by_same_group_relabel
)
_rejected_operation_findings = rejected_operation_findings
_ElaborateGroupRequest = ElaborateGroupRequest
_elaborate_group = elaborate_group
