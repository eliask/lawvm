"""Typed Finland replay-apply executor.

This module owns the resolved-op apply orchestration for one amendment.  The
boundary is still ``ApplyOpsRequest``/``ApplyOpsSinks``; ``grafter.py`` re-exports
``_apply_ops_to_tree_typed`` while callers migrate.
"""
import datetime as dt
from dataclasses import replace as dc_replace
from typing import TYPE_CHECKING

from lawvm.core import tree_ops as _tops
from lawvm.core.compile_result import SourcePathology
from lawvm.core.provenance import MigrationEvent
from lawvm.core.ir import LegalAddress, OperationSource
from lawvm.core.phase_result import Finding
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.target_selector import AddressSegment
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot as _ImmutableIRStateSnapshot,
)
from lawvm.finland.amendment_chapter_precreate import (
    FI_CHAPTER_MEMBERSHIP_MIGRATION_RULE_ID,
    ChapterMembershipResidual,
    withheld_ops_for_unresolved_transfers,
)
from lawvm.finland.apply_group_replay import (
    ApplyGroupSnapshotRequest as _ApplyGroupSnapshotRequest,
    ApplyGroupSnapshotSinks as _ApplyGroupSnapshotSinks,
    RefreshGroupPathHintRequest as _RefreshGroupPathHintRequest,
    SameEffectiveTargetPartition,
    emit_apply_group_snapshot_if_allowed as _emit_apply_group_snapshot_if_allowed,
    refresh_group_path_hint as _refresh_group_path_hint,
)
from lawvm.finland.apply_loop_state import (
    AmendmentOpIdPopulationAccount,
    ApplyGroupState,
    PrimaryTimelineOwnership,
    AppliedGroupMemberEvidence,
)
from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
from lawvm.finland.subsection_context_account import (
    SubsectionReplaceContextAccount,
)
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    apply_resolved_op_with_audit,
)
from lawvm.finland.apply_runtime_support import (
    _resolved_destination_path_for_rop,
)
from lawvm.finland.apply_supplemental_recovery import (
    ApplySupplementalRecoveryRequest,
    ApplySupplementalRecoverySinks,
    run_apply_supplemental_recovery,
)
from lawvm.finland.relabel_identity import (
    plan_atomic_subsection_relabel_waves as _plan_atomic_subsection_relabel_waves,
    stabilize_same_parent_relabel_order as _stabilize_same_parent_relabel_order,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiLandedPathState,
    FiMutationBoundaryAccount,
    FiMutationBoundaryDisposition,
)
from lawvm.finland.restructure_plan import (
    OwnedRelabelSignature,
    resolved_op_is_owned_by_restructure_plan as _resolved_op_is_owned_by_restructure_plan,
    restructure_plan_owned_renumber_signatures as _restructure_plan_owned_renumber_signatures,
)
from lawvm.finland.restructure_plan_replay import (
    ExecuteRestructurePlanRequest as _ExecuteRestructurePlanRequest,
    ExecuteRestructurePlanSinks as _ExecuteRestructurePlanSinks,
    execute_restructure_plan_with_evidence as _execute_restructure_plan_with_evidence,
    source_destination_relabel_snapshot_payload as _source_destination_relabel_snapshot_payload,
)
from lawvm.finland.replay_capture import ReplayLegalOperationCaptureList
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.standalone_targets import (
    build_standalone_section_targets as _build_standalone_section_targets,
)
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.no_write_observation import (
    FiNormalNoWriteObservation,
    prior_repeal_operation_ids,
)
from lawvm.finland.fi_creation_population import (
    rebind_fi_creation_observations_to_canonical_operations,
)

if TYPE_CHECKING:
    from lawvm.core.tree_ops import Path
    from lawvm.finland.ops import ResolvedOp
    from lawvm.finland.statute import ReplayState

_SAME_WAVE_SHIFTED_SUBSECTION_REPEAL_RULE_ID = "same_wave_shifted_subsection_repeal_target"
_SAME_SLOT_CONFLICT_RULE_ID = (
    "fi.timeline.same_effective_target_precedence_unproved"
)
_SAME_SLOT_BENIGN_DUPLICATE_RULE_ID = (
    "fi.timeline.same_effective_target_benign_duplicate"
)


def _order_explicit_heading_owner_by_canonical_sequence(
    resolved: list["ResolvedOp"],
) -> list["ResolvedOp"]:
    """Restore canonical source order inside a contiguous heading-owner group.

    A descendant payload may carry the same section shell as an explicit
    heading-facet peer. Applying the descendant first would attribute the
    heading write to the wrong actor. Reorder only a contiguous same-target
    group with exactly one typed heading owner and a complete, unique canonical
    sequence account; otherwise preserve input order.
    """

    ordered: "list[ResolvedOp]" = []
    cursor = 0
    while cursor < len(resolved):
        group_key = resolved[cursor].resolved_group_key_view
        end = cursor + 1
        while (
            end < len(resolved)
            and resolved[end].resolved_group_key_view == group_key
        ):
            end += 1
        members = resolved[cursor:end]
        heading_members = tuple(
            member
            for member in members
            if member.resolved_target_special == "otsikko"
            and member.resolved_action_type == "REPLACE"
        )
        templates = tuple(member.op.lo for member in members)
        sequences = tuple(
            template.sequence
            for template in templates
            if template is not None
        )
        if (
            len(heading_members) == 1
            and len(templates) == len(sequences)
            and all(
                template is not None
                and template.parse_witness is not None
                for template in templates
            )
            and len(set(sequences)) == len(sequences)
        ):
            members = sorted(
                members,
                key=lambda member: (
                    member.op.lo.sequence
                    if member.op.lo is not None
                    else 0
                ),
            )
        ordered.extend(members)
        cursor = end
    return ordered


def _record_same_effective_target_partition(
    partition: SameEffectiveTargetPartition,
    *,
    findings_out: list[Finding] | None,
    amendment_id: str,
) -> None:
    """Project persisted non-accepted same-slot dispositions as findings."""

    if not partition.conflicts and not partition.benign_duplicates:
        return
    if findings_out is None:
        return
    for conflict in partition.conflicts:
        findings_out.append(
            Finding(
                kind="TIMELINE.SAME_EFFECTIVE_TARGET_CONFLICT",
                role="obligation",
                stage="replay_apply",
                source_statute=amendment_id,
                blocking=True,
                detail={
                    "rule_id": _SAME_SLOT_CONFLICT_RULE_ID,
                    "message": (
                        "Incompatible timeline rows share one target and "
                        "effective date without a proved precedence rule."
                    ),
                    "effective": conflict.effective,
                    "authority_layer": conflict.authority_layer,
                    "legal_status": conflict.legal_status,
                    "branch_id": conflict.branch_id,
                    "scenario_id": conflict.scenario_id,
                    "conflict_reason": conflict.reason_code,
                    "target": str(
                        LegalAddress(path=conflict.target_path)
                    ),
                    "op_ids": tuple(row.op_id for row in conflict.rows),
                },
            )
        )
    for duplicate in partition.benign_duplicates:
        findings_out.append(
            Finding(
                kind="TIMELINE.SAME_EFFECTIVE_TARGET_BENIGN_DUPLICATE",
                role="observation",
                stage="replay_apply",
                source_statute=amendment_id,
                blocking=False,
                detail={
                    "rule_id": _SAME_SLOT_BENIGN_DUPLICATE_RULE_ID,
                    "message": (
                        "Semantically identical timeline rows shared one "
                        "slot; one stable row was retained with identity links."
                    ),
                    "effective": duplicate.effective,
                    "authority_layer": duplicate.authority_layer,
                    "legal_status": duplicate.legal_status,
                    "branch_id": duplicate.branch_id,
                    "scenario_id": duplicate.scenario_id,
                    "target": str(
                        LegalAddress(path=duplicate.target_path)
                    ),
                    "retained_op_id": duplicate.retained.op_id,
                    "duplicate_op_ids": tuple(
                        row.op_id for row in duplicate.duplicates
                    ),
                },
            )
        )


class ChapterMembershipResidualSinkUnavailable(RuntimeError):
    """Withheld chapter membership has no findings sink to record it."""

    def __init__(
        self,
        residuals: tuple[ChapterMembershipResidual, ...],
    ) -> None:
        self.residuals = residuals
        reasons = ", ".join(
            f"{residual.section_label or residual.chapter_label}:"
            f"{residual.reason_code}"
            for residual in residuals
        )
        super().__init__(
            "cannot apply withheld chapter-membership candidates without a "
            f"findings sink: {reasons}"
        )


def _record_chapter_membership_residuals(
    residuals: tuple[ChapterMembershipResidual, ...],
    *,
    findings_out: list[Finding] | None,
    amendment_id: str,
) -> None:
    """Project withheld chapter-membership candidates onto the finding ledger."""

    if not residuals:
        return
    if findings_out is None:
        raise ChapterMembershipResidualSinkUnavailable(residuals)
    for residual in residuals:
        findings_out.append(
            Finding(
                kind="APPLY.CHAPTER_MEMBERSHIP_RESIDUAL",
                role="obligation",
                stage="replay_apply",
                source_statute=amendment_id,
                blocking=True,
                detail={
                    "message": (
                        "A source-declared chapter-membership or move "
                        "candidate was withheld instead of binding an "
                        "ambiguous or unavailable destination."
                    ),
                    **residual.as_detail(),
                },
            )
        )


def _replace_is_owned_by_restructure_destination_payload(
    rop: "ResolvedOp",
    owned_relabels: set[OwnedRelabelSignature],
    source_model: AmendmentSourceModel,
) -> bool:
    """True when a same-wave relabel snapshot owns a whole-section replacement.

    Finnish clauses may say that a changed source section moves to a destination
    label while a new section occupies the vacated source label. The body then
    prints the changed continuing provision under the destination label. In
    that case the ordinary ``REPLACE source`` op must not also follow the same
    wave migration and write its source-label payload at the destination.
    """
    if not rop.is_replace_action or not rop.targets_whole_unit("section"):
        return False
    source_address = rop.resolved_target_address
    if source_address is None:
        return False
    source_path = tuple(source_address.path)
    for owned_source, owned_destination in owned_relabels:
        if len(source_path) < len(owned_source) or source_path[-len(owned_source) :] != owned_source:
            continue
        if owned_source == owned_destination:
            continue
        destination_path = owned_destination
        if len(owned_destination) < len(source_path):
            destination_path = source_path[: -len(owned_destination)] + owned_destination
        payload = _source_destination_relabel_snapshot_payload(
            source_model,
            destination_path,
        )
        if payload is not None:
            return True
    return False


def _replace_last_subsection_label(path: "Path", new_label: str) -> "Path":
    replaced = False
    steps: list[tuple[str, str]] = []
    for kind, label in reversed(path):
        if not replaced and kind == "subsection":
            steps.append((kind, new_label))
            replaced = True
            continue
        steps.append((kind, label))
    return tuple(reversed(steps))


def _retarget_same_wave_shifted_subsection_repeals(
    resolved: list["ResolvedOp"],
    *,
    amendment_id: str,
    findings_out: list[Finding] | None,
) -> list["ResolvedOp"]:
    """Retarget repeals that name the pre-insert subsection label.

    Finnish drafting can say: add a new 2 mom, current 2 mom becomes 3 mom,
    and current 3 mom is repealed. Runtime insertion shifts the old 3 mom to 4,
    so the repeal must follow the source-time label through that same-wave
    shift. This is not a fallback to a convenient live node: it requires the
    insert, renumber, and repeal to all be present in the same target group.
    """
    by_group: dict[object, list["ResolvedOp"]] = {}
    for rop in resolved:
        by_group.setdefault(rop.resolved_group_key_view, []).append(rop)

    retarget_by_op_id: dict[str, tuple[str, str]] = {}
    for group_rops in by_group.values():
        inserted_labels = sorted(
            int(label)
            for rop in group_rops
            if rop.is_insert_action
            and rop.targets_subsection_only()
            and (label := _norm_num_token(rop.resolved_target_subsection_label or "")).isdigit()
        )
        if not inserted_labels:
            continue
        renumber_destination_labels: set[str] = set()
        for rop in group_rops:
            if not rop.is_renumber_action or not rop.targets_subsection_only():
                continue
            destination_path = _resolved_destination_path_for_rop(rop)
            if not destination_path or destination_path[-1][0] != "subsection":
                continue
            renumber_destination_labels.add(_norm_num_token(destination_path[-1][1]))
        if not renumber_destination_labels:
            continue
        for rop in group_rops:
            if not rop.is_repeal_action or not rop.targets_subsection_only():
                continue
            old_label = _norm_num_token(rop.resolved_target_subsection_label or "")
            if not old_label.isdigit() or old_label not in renumber_destination_labels:
                continue
            old_num = int(old_label)
            shift = sum(1 for insert_num in inserted_labels if insert_num <= old_num)
            if not shift:
                continue
            retarget_by_op_id[rop.op_id] = (old_label, str(old_num + shift))

    if not retarget_by_op_id:
        return resolved

    next_resolved: list["ResolvedOp"] = []
    for rop in resolved:
        retarget = retarget_by_op_id.get(rop.op_id)
        address = rop.resolved_target_address
        if retarget is None or address is None:
            next_resolved.append(rop)
            continue
        old_label, new_label = retarget
        target_path = _replace_last_subsection_label(address.path, new_label)
        selector_path = _replace_last_subsection_label(
            tuple(
                (segment.kind, segment.label)
                for segment in rop.op.target_selector.relative_path
            ),
            new_label,
        )
        target_selector = dc_replace(
            rop.op.target_selector,
            relative_path=tuple(AddressSegment(kind, label) for kind, label in selector_path),
        )
        next_resolved.append(
            dc_replace(
                rop,
                op=dc_replace(
                    rop.op,
                    target_selector=target_selector,
                ),
                _target_address_override=LegalAddress(path=target_path, special=address.special),
                scope_provenance_tags=tuple(
                    dict.fromkeys(
                        (
                            *rop.scope_provenance_tags,
                            _SAME_WAVE_SHIFTED_SUBSECTION_REPEAL_RULE_ID,
                        )
                    )
                ),
            )
        )
        if findings_out is not None:
            findings_out.append(
                Finding(
                    kind="APPLY.SAME_WAVE_SHIFTED_SUBSECTION_REPEAL_TARGET",
                    role="observation",
                    stage="replay_apply",
                    detail={
                        "rule_id": _SAME_WAVE_SHIFTED_SUBSECTION_REPEAL_RULE_ID,
                        "message": (
                            "Subsection repeal target retargeted from the source-time "
                            "label to the label produced by a same-amendment insert shift."
                        ),
                        "op_id": rop.op_id,
                        "old_subsection": old_label,
                        "retargeted_subsection": new_label,
                    },
                    source_statute=amendment_id,
                    blocking=False,
                )
            )
    return next_resolved


def _maybe_check_subsection_replace_context_account(
    *,
    request: ApplyOpsRequest,
    source_rop: object,
    state_before_ir: object,
    process_before_revision: int,
    process_after_revision: int,
    landed_evidence: object | None,
    bound_migration_events: tuple[MigrationEvent, ...],
    group_member_evidence_out: list[AppliedGroupMemberEvidence] | None,
    findings_out: list[Finding] | None,
) -> SubsectionReplaceContextAccount | None:
    """Invoke the Approach A transition checker before member attachment.

    Runs only for the bounded sparse-REPLACE domain. Absence of owner-retained
    prefix evidence yields an explicit unavailable residual, never a silent
    empty-prefix success. Observation-only; does not change landing.
    """
    from lawvm.core.ir import IRNode
    from lawvm.finland.ops import ResolvedOp
    from lawvm.finland.subsection_context_account import (
        account_finding,
        build_validation_frame,
        check_subsection_replace_context_transition,
        domain_candidate_for_resolved_op,
    )

    if type(source_rop) is not ResolvedOp:
        return None
    if not domain_candidate_for_resolved_op(source_rop):
        return None
    bundle = request.subsection_replace_compile_evidence
    sealed_token = request.subsection_replace_sealed_process_call_token
    sealed_tree = request.subsection_replace_sealed_compile_tree
    sealed_rev = request.subsection_replace_sealed_compile_revision
    if bundle is not None:
        if (
            sealed_token is None
            or sealed_tree is None
            or sealed_rev is None
            or bundle.process_call_token is not sealed_token
            or bundle.compile_tree is not sealed_tree
            or bundle.compile_revision != sealed_rev
        ):
            # Substituted / restamped bundle that does not join the sealed
            # process compile call — refuse attachment rather than account.
            from lawvm.finland.subsection_context_account import (
                sealed_compile_mismatch_account,
            )

            account = sealed_compile_mismatch_account()
            if findings_out is not None:
                findings_out.append(account_finding(account))
            return account
    preparation = (
        bundle.preparation_for_resolved_op(source_rop)
        if bundle is not None
        else None
    )
    preparation_failure = (
        bundle.failure_for_resolved_op(source_rop)
        if bundle is not None and preparation is None
        else None
    )
    if preparation_failure is not None:
        from lawvm.finland.subsection_context_account import (
            account_from_preparation_failure,
        )

        account = account_from_preparation_failure(preparation_failure)
        if findings_out is not None:
            findings_out.append(account_finding(account))
        return account
    # Quiet on ordinary replays that neither retained a preparation frame nor
    # requested complete member-evidence accumulation. Assessed runs (member
    # evidence out) and captured preparations always produce an account.
    if preparation is None and group_member_evidence_out is None:
        return None
    if type(state_before_ir) is not IRNode:
        return None
    # Validation token is the sealed process token, not a forgeable bundle field.
    validation = build_validation_frame(
        before_tree=state_before_ir,
        validation_revision=process_before_revision,
        source_rop=source_rop,
        process_call_token=sealed_token,
        historical_replay_prefix=(
            request.sparse_replay_prefix
            if preparation is not None and preparation.historical_replay_prefix is not None
            else None
        ),
    )
    boundary_clear = False
    receipt = None
    audit = None
    after_tree = None
    if landed_evidence is not None:
        boundary = getattr(landed_evidence, "boundary_account", None)
        boundary_clear = (
            boundary is not None
            and getattr(boundary, "disposition", None)
            is FiMutationBoundaryDisposition.CLEAR
        )
        receipt = getattr(landed_evidence, "receipt", None)
        audit = getattr(landed_evidence, "audit", None)
        after_tree = getattr(landed_evidence, "full_tree_after", None)
    prefix_members: tuple[object, ...] | None
    if group_member_evidence_out is None:
        prefix_members = None
    else:
        prefix_members = tuple(group_member_evidence_out)
    account = check_subsection_replace_context_transition(
        preparation=preparation,
        validation=validation,
        source_rop=source_rop,
        prefix_members=prefix_members,
        after_tree=after_tree if type(after_tree) is IRNode else None,
        after_revision=process_after_revision,
        write_receipt=receipt,
        write_audit=audit,
        boundary_clear=boundary_clear,
        migration_events=bound_migration_events,
    )
    if findings_out is not None:
        findings_out.append(account_finding(account))
    return account


def _apply_ops_to_tree_typed(
    request: ApplyOpsRequest,
    sinks: ApplyOpsSinks,
) -> "ReplayState":
    """Step 6: Apply resolved operations to IR tree as a pure fold.

    Accepts immutable ``ctx`` and current ``state``.  Returns the updated
    ``ReplayState`` after applying all ops, uncovered-body recovery, and
    kumotaan heuristics.  The input ``state`` is never modified.

    ``ctx`` is used by ``apply_op`` to resolve base-IR queries
    (e.g. find_base_section for kumotaan placeholder decisions) and by the
    ``_apply_uncovered_*`` heuristics.
    """
    state = request.state
    ctx = request.ctx
    resolved = request.resolved
    ops = request.ops
    source_model = request.source_model
    johto = request.johto
    amendment_id = request.amendment_id
    source_title = request.source_title
    amendment_issue_date = request.amendment_issue_date
    amendment_effective_date = request.amendment_effective_date
    amendment_expiry_date = request.amendment_expiry_date
    replay_mode = request.replay_mode
    strict_profile = request.strict_profile
    _vts_ops_enrich_done = request.vts_ops_enrich_done
    target_version_recovery_bindings = request.target_version_recovery_bindings
    future_repeals = request.future_repeals
    replay_history_ops = request.replay_history_ops
    compiled_ops_out = sinks.compiled_ops_out
    lo_ops_out = sinks.lo_ops_out
    failed_ops_out = sinks.failed_ops_out
    source_pathologies_out = sinks.source_pathologies_out
    mutation_events_out = sinks.mutation_events_out
    migration_ledger = sinks.migration_ledger
    restructure_plans_out = sinks.restructure_plans_out
    observations_out = sinks.observations_out
    findings_out = sinks.findings_out
    observed_touch_results_out = sinks.observed_touch_results_out
    primary_timeline_ownership_out = (
        sinks.primary_timeline_ownership_out
    )
    amendment_op_id_accounts_out = (
        sinks.amendment_op_id_accounts_out
    )
    same_effective_target_partitions_out = (
        sinks.same_effective_target_partitions_out
    )
    group_member_evidence_out = sinks.group_member_evidence_out
    if group_member_evidence_out is not None and type(
        group_member_evidence_out
    ) is not list:
        raise TypeError("group_member_evidence_out must be exactly list")
    member_emission_captures_out = sinks.member_emission_captures_out
    if member_emission_captures_out is not None and type(
        member_emission_captures_out
    ) is not list:
        raise TypeError("member_emission_captures_out must be exactly list")
    # write_receipts_out / write_audits_out are non-Optional on ApplyOpsSinks,
    # but legacy callers may still pass an explicit None; coerce to a concrete
    # accumulator so the apply path ALWAYS collects a conservation receipt per
    # landed write (the contract is "you always get the receipts", not "you may
    # opt out with None").
    write_receipts_out = sinks.write_receipts_out if sinks.write_receipts_out is not None else []
    write_audits_out = sinks.write_audits_out if sinks.write_audits_out is not None else []

    # Group-boundary bookkeeping for the resolved-op apply fold, threaded as one
    # typed state machine (ApplyGroupState) rather than four bare locals mutated
    # inline. The fold accumulates ops into same-target groups and emits one
    # timeline snapshot per group at each boundary; the typed object owns the
    # current group key, accumulated ops, live path hint, and the
    # failed-apply replay barrier, with explicit transition methods.
    grp = ApplyGroupState()

    # Pre-compute standalone section targets as (chapter, label) tuples for
    # container dedup/retention guards. When a section op was retargeted away
    # from a stale body chapter to the unique live chapter, also record the
    # original body chapter as an alias so chapter REPLACE payloads do not keep
    # the stale child shell around.
    _standalone_section_targets = _build_standalone_section_targets(ops)
    base_ir = ctx.base_ir

    # Temporal identity is part of atomic-wave membership and terminal expiry
    # proof, so fill it once before any pre-loop scheduling rather than lazily
    # inside the mutation fold.
    resolved = [
        _with_amendment_temporal_source(
            rop,
            amendment_id=amendment_id,
            source_title=source_title,
            amendment_issue_date=amendment_issue_date,
            amendment_effective_date=amendment_effective_date,
        )
        for rop in resolved
    ]
    resolved = _order_explicit_heading_owner_by_canonical_sequence(
        resolved
    )
    accounting_resolved = list(resolved)
    if (
        request.draft_prewrite_required
        and len(accounting_resolved) != 1
        and request.draft_prewrite_resolved_op is not None
    ):
        accounting_resolved = [
            _with_amendment_temporal_source(
                request.draft_prewrite_resolved_op,
                amendment_id=amendment_id,
                source_title=source_title,
                amendment_issue_date=amendment_issue_date,
                amendment_effective_date=amendment_effective_date,
            )
        ]
    grp.amendment_op_id_account = (
        AmendmentOpIdPopulationAccount.from_resolved(accounting_resolved)
    )
    amendment_op_id_accounts_out.append(
        grp.amendment_op_id_account
    )
    amendment_primary_ownership = (
        PrimaryTimelineOwnership.from_resolved(accounting_resolved)
    )
    primary_timeline_ownership_out.extend(
        amendment_primary_ownership
    )
    if request.draft_prewrite_required:
        from lawvm.core.promotion_chain_carriers.evidence import (
            AuthorizationAssessment,
        )
        from lawvm.core.promotion_chain_carriers.transition_account_validation import (
            TransitionSelectionCoordinates,
        )
        from lawvm.core.promotion_chain_carriers.commitments import (
            TransitionContextDescriptorV2,
        )
        from lawvm.finland.fi_dry_run_admission_assessment import (
            FiPromotionAssessmentPolicy,
        )
        from lawvm.finland.fi_candidate_qualification import (
            FiCandidatePopulationQualification,
        )
        from lawvm.finland.fi_local_execution_admission import (
            FiLocalAdmissionRejected,
            FiLocalAdmissionRejectionCode,
            FiLocalNamespaceHeadOwner,
        )

        prewrite_results = sinks.draft_prewrite_commit_results_out
        publication_results = sinks.draft_main_fold_publications_out
        if prewrite_results is None:
            raise RuntimeError(
                "FI_DRAFT_PREWRITE_RESULT_SINK_REQUIRED: required pre-write "
                "admission has no typed terminal sink"
            )
        if prewrite_results:
            raise RuntimeError(
                "FI_DRAFT_PREWRITE_RESULT_SINK_NOT_EMPTY: pre-write admission "
                "requires one fresh amendment-local terminal sink"
            )
        if publication_results is None:
            raise RuntimeError(
                "FI_DRAFT_PUBLICATION_SINK_REQUIRED: required pre-write "
                "admission has no main-fold publication sink"
            )
        if publication_results:
            raise RuntimeError(
                "FI_DRAFT_PUBLICATION_SINK_NOT_EMPTY: main-fold publication "
                "requires one fresh amendment-local receipt sink"
            )
        required_inputs = (
            (
                request.draft_candidate_population_qualification,
                FiCandidatePopulationQualification,
            ),
            (
                request.draft_authorization_assessment,
                AuthorizationAssessment,
            ),
            (
                request.draft_promotion_assessment_policy,
                FiPromotionAssessmentPolicy,
            ),
            (
                request.draft_transition_context,
                TransitionContextDescriptorV2,
            ),
            (
                request.draft_transition_selection,
                TransitionSelectionCoordinates,
            ),
            (
                request.draft_local_namespace_owner,
                FiLocalNamespaceHeadOwner,
            ),
        )
        if any(type(value) is not expected for value, expected in required_inputs):
            prewrite_results.append(
                FiLocalAdmissionRejected(
                    code=FiLocalAdmissionRejectionCode.INPUT_INVALID,
                    diagnostic=(
                        "required FI pilot pre-write admission inputs are "
                        "missing or have the wrong exact type"
                    ),
                )
            )
            return request.state

    # Stabilize same-parent RELABEL order: reverse forward chains so consumers
    # run before producers. Prevents both chapter chains like "10→11 then 11→12"
    # and section chains like "9→10, 10→11, 11→12" from consuming a label
    # created by a just-applied earlier relabel.
    resolved = _stabilize_same_parent_relabel_order(resolved)
    resolved = _retarget_same_wave_shifted_subsection_repeals(
        resolved,
        amendment_id=amendment_id,
        findings_out=findings_out,
    )

    active_restructure_plan = None
    if restructure_plans_out:
        for _rp in restructure_plans_out:
            if _rp.amendment_id == amendment_id and _rp.has_unexecuted_ops:
                active_restructure_plan = _rp
                break
    executed_restructure_plan_ids: set[str] = set()
    if active_restructure_plan is not None:
        # Restructure-plan ownership must be singular. When a relabel plan is
        # active for this amendment, the main resolved-op loop must not also
        # mutate the exact same relabel chain or emit stale old-address
        # snapshots. Descendant renumbers outside the plan stay on the ordinary
        # typed/apply path.
        owned_relabels = _restructure_plan_owned_renumber_signatures(active_restructure_plan)
        resolved = [
            rop
            for rop in resolved
            if not _resolved_op_is_owned_by_restructure_plan(rop, owned_relabels)
            and not _replace_is_owned_by_restructure_destination_payload(
                rop,
                owned_relabels,
                source_model,
            )
        ]
        # Execute the pre-seeded relabel plan before the ordinary resolved-op
        # fold. Large renumber waves like 2019/371 can move containers later in
        # the same amendment; if the plan waits until uncovered-body recovery,
        # its old-address section relabels chase a tree that has already moved.
        _restructure_result = _execute_restructure_plan_with_evidence(
            _ExecuteRestructurePlanRequest(
                state=state,
                plan=active_restructure_plan,
                amendment_id=amendment_id,
                source_title=source_title,
                amendment_issue_date=amendment_issue_date,
                amendment_effective_date=amendment_effective_date,
                migration_ledger=migration_ledger,
                log_label="early restructure_plan",
                source_model=source_model,
            ),
            _ExecuteRestructurePlanSinks(
                lo_ops_out=lo_ops_out,
                findings_out=findings_out,
            ),
        )
        state = _restructure_result.state
        if _restructure_result.executed:
            executed_restructure_plan_ids.add(active_restructure_plan.amendment_id)

    # Pre-create chapters introduced by the amendment body before the main
    # apply loop. Section INSERT ops can target both real new chapters and
    # pseudo-marker chapters in the same amendment, and both need their
    # chapter shell to exist before the section-level apply path runs.
    # Not run for VTS (cross-statute body) amendments.
    _precreate_chapters = source_model.precreate_apply_chapters(
        state=state,
        resolved=resolved,
        amendment_id=amendment_id,
        vts_ops_enrich_done=_vts_ops_enrich_done,
        johto=johto,
    )
    state = _precreate_chapters.state
    _pre_real_chapter_refs = _precreate_chapters.real_chapter_refs
    _pre_pseudo_chapter_refs = _precreate_chapters.pseudo_chapter_refs
    if _precreate_chapters.membership_migrations:
        effective = amendment_effective_date.isoformat() if amendment_effective_date is not None else ""
        for migration in _precreate_chapters.membership_migrations:
            if migration_ledger is not None:
                migration_ledger.record_move(
                    LegalAddress(path=migration.from_legal_path),
                    LegalAddress(path=migration.to_legal_path),
                    effective=effective,
                    source_statute=amendment_id,
                    witness={
                        "rule_id": FI_CHAPTER_MEMBERSHIP_MIGRATION_RULE_ID,
                        "section_label": migration.section_label,
                        "chapter_label": migration.chapter_label,
                        "scope_basis": migration.scope_basis,
                        "relation": migration.relation,
                    },
                )
            if findings_out is not None:
                findings_out.append(
                    Finding(
                        kind="APPLY.CHAPTER_MEMBERSHIP_MIGRATION",
                        role="observation",
                        stage="replay_apply",
                        detail={
                            "message": (
                                "Existing flat section moved into a source-declared "
                                "chapter introduced by this amendment."
                            ),
                            **migration.as_detail(),
                        },
                        source_statute=amendment_id,
                        blocking=False,
                    )
                )
    _record_chapter_membership_residuals(
        _precreate_chapters.membership_residuals,
        findings_out=findings_out,
        amendment_id=amendment_id,
    )
    # The residual ledger is the eligibility gate.  The optional failed-op
    # sink records the already-withheld disposition, but never decides it;
    # omitting that sink must not re-admit the owning operation.
    _withheld_transfers = withheld_ops_for_unresolved_transfers(
        resolved,
        _precreate_chapters.membership_residuals,
    )
    if _withheld_transfers:
        _withheld_transfer_ids = {
            rop.op_id for rop in _withheld_transfers if rop.op_id
        }
        _withheld_transfer_object_ids = {id(rop) for rop in _withheld_transfers}
        _withheld_transfer_raw_object_ids = {
            id(rop.op) for rop in _withheld_transfers
        }
        resolved = [
            rop
            for rop in resolved
            if (
                rop.op_id not in _withheld_transfer_ids
                and id(rop) not in _withheld_transfer_object_ids
            )
        ]
        if failed_ops_out is not None:
            from lawvm.finland.ops import FailedOp

            for rop in _withheld_transfers:
                failed_ops_out.append(
                    FailedOp.from_scope(
                        amendment_id=amendment_id,
                        description=rop.description(),
                        action_type=rop.resolved_action_type,
                        reason=(
                            "A required chapter transfer did not qualify its "
                            "named occupant; the operation stays unresolved "
                            "and is not applied as a creation."
                        ),
                        reason_code="required_chapter_transfer_unresolved",
                        target_section=(
                            rop.resolved_target_section_label or rop.target_norm or ""
                        ),
                        target_unit_kind=rop.target_unit_kind,
                        target_chapter=rop.resolved_target_chapter_label,
                        target_part=rop.resolved_target_part_label,
                    )
                )
        # The supplemental recovery lane consumes raw AmendmentOps after the
        # resolved fold.  Keep the same custody decision across that boundary;
        # otherwise an operation withheld above could be re-admitted as an
        # uncovered-body recovery candidate when the failure sink is omitted.
        ops = [
            op
            for op in ops
            if (
                op.op_id not in _withheld_transfer_ids
                and id(op) not in _withheld_transfer_raw_object_ids
            )
        ]

    _atomic_subsection_wave_plan = _plan_atomic_subsection_relabel_waves(
        resolved,
        amendment_id=amendment_id,
        state=state,
        replay_history_ops=list(replay_history_ops or ()),
    )
    resolved = list(_atomic_subsection_wave_plan.ordered_ops)
    draft_prewrite_commit = None
    draft_publication_authorization = None
    section_attempt_recorder = sinks.section_attempt_recorder
    if request.draft_prewrite_required:
        from lawvm.core.promotion_chain_carriers.evidence import (
            AuthorizationAssessment,
        )
        from lawvm.core.promotion_chain_carriers.state_snapshot import (
            ImmutableIRStateSnapshot,
        )
        from lawvm.core.promotion_chain_carriers.transition_account_validation import (
            TransitionSelectionCoordinates,
        )
        from lawvm.core.promotion_chain_carriers.commitments import (
            TransitionContextDescriptorV2,
        )
        from lawvm.finland.apply_typed_dispatch import (
            prepare_section_resolution,
        )
        from lawvm.finland.fi_section_apply_capture import (
            FiSectionApplyCaptureRejected,
            FiSectionApplyExecutionInput,
            capture_fi_draft_section_apply_input,
        )
        from lawvm.finland.fi_dry_run_admission_assessment import (
            FiPromotionAssessmentPolicy,
        )
        from lawvm.finland.fi_candidate_apply_join import (
            FiCandidateApplyJoin,
            build_fi_draft_candidate_apply_join,
        )
        from lawvm.finland.fi_candidate_qualification import (
            FiCandidatePopulationQualification,
        )
        from lawvm.finland.fi_local_execution_admission import (
            FiLocalAdmissionRejected,
            FiLocalAdmissionRejectionCode,
            FiLocalCommitRejected,
            FiLocalNamespaceHeadOwner,
            FiLocalNamespaceHeadSwapReceipt,
            try_admit_and_commit_fi_draft_transition,
        )
        from lawvm.finland.fi_dry_run_shadow import (
            FiDryRunTransitionVerified,
            verify_fi_draft_dry_run_transition,
        )
        from lawvm.finland.fi_substitutions_occurrence import (
            FI_DRAFT_AMENDING_WORK_ID,
        )

        prewrite_results = sinks.draft_prewrite_commit_results_out
        publication_results = sinks.draft_main_fold_publications_out
        if prewrite_results is None:
            raise AssertionError("invariant violated: prewrite_results is not None")
        if publication_results is None:
            raise AssertionError("invariant violated: publication_results is not None")
        qualification = request.draft_candidate_population_qualification
        authorization_assessment = request.draft_authorization_assessment
        assessment_policy = request.draft_promotion_assessment_policy
        transition_context = request.draft_transition_context
        transition_selection = request.draft_transition_selection
        namespace_owner = request.draft_local_namespace_owner
        if type(qualification) is not FiCandidatePopulationQualification:
            raise AssertionError("invariant violated: type(qualification) is FiCandidatePopulationQualification")
        if type(authorization_assessment) is not AuthorizationAssessment:
            raise AssertionError("invariant violated: type(authorization_assessment) is AuthorizationAssessment")
        if type(assessment_policy) is not FiPromotionAssessmentPolicy:
            raise AssertionError("invariant violated: type(assessment_policy) is FiPromotionAssessmentPolicy")
        if type(transition_context) is not TransitionContextDescriptorV2:
            raise AssertionError("invariant violated: type(transition_context) is TransitionContextDescriptorV2")
        if type(transition_selection) is not TransitionSelectionCoordinates:
            raise AssertionError("invariant violated: type(transition_selection) is TransitionSelectionCoordinates")
        if type(namespace_owner) is not FiLocalNamespaceHeadOwner:
            raise AssertionError("invariant violated: type(namespace_owner) is FiLocalNamespaceHeadOwner")

        prefix_snapshot = ImmutableIRStateSnapshot(
            exclusively_owned_root=request.state.ir
        )
        scheduled_snapshot = ImmutableIRStateSnapshot(
            exclusively_owned_root=state.ir
        )
        prewrite_rop = (
            resolved[0]
            if len(resolved) == 1
            else request.draft_prewrite_resolved_op
        )
        if (
            amendment_id != FI_DRAFT_AMENDING_WORK_ID
            or prewrite_rop is None
            or state.revision != request.state.revision
            or scheduled_snapshot != prefix_snapshot
        ):
            prewrite_results.append(
                FiLocalAdmissionRejected(
                    code=FiLocalAdmissionRejectionCode.INPUT_INVALID,
                    diagnostic=(
                        "FI pilot pre-write admission requires one exact "
                        "post-scheduling operation on an unchanged prefix"
                    ),
                )
            )
            return request.state
        rop = prewrite_rop
        atomic_authorization = (
            _atomic_subsection_wave_plan.authorization_for(rop.op_id or "")
        )
        atomic_block = _atomic_subsection_wave_plan.block_for(rop.op_id or "")
        if (
            rop.intent is None
            or atomic_authorization is not None
            or atomic_block is not None
        ):
            prewrite_results.append(
                FiLocalAdmissionRejected(
                    code=FiLocalAdmissionRejectionCode.INPUT_INVALID,
                    diagnostic=(
                        "FI pilot pre-write admission requires one typed "
                        "non-atomic canonical section operation"
                    ),
                )
            )
            return request.state
        ctx_label = f"[{rop.resolved_source_statute}] {rop.description()}"
        preparation = prepare_section_resolution(
            state,
            rop,
            rop.intent,
            path_hint=None,
            ctx_label=ctx_label,
            migration_ledger=migration_ledger,
        )
        if preparation.attempt is None:
            prewrite_results.append(
                FiLocalAdmissionRejected(
                    code=(
                        FiLocalAdmissionRejectionCode
                        .UPSTREAM_VERIFICATION_REJECTED
                    ),
                    diagnostic=(
                        "FI pilot pre-write admission has no exact section "
                        "resolver attempt"
                    ),
                )
            )
            return request.state
        migration_history_seed = (
            tuple(migration_ledger.events)
            if migration_ledger is not None
            else ()
        )
        replay_history_seed = tuple(replay_history_ops or ())
        observed_input = capture_fi_draft_section_apply_input(
            state=state,
            rop=rop,
            attempt=preparation.attempt,
            path_hint=None,
            standalone_section_targets=_standalone_section_targets,
            atomic_subsection_wave_authorization_present=False,
            atomic_subsection_wave_block_present=False,
            migration_history_seed=migration_history_seed,
            replay_history_seed=replay_history_seed,
        )
        if section_attempt_recorder is not None:
            section_attempt_recorder.record_environment(
                path_hint=None,
                standalone_section_targets=_standalone_section_targets,
                atomic_subsection_wave_authorization_present=False,
                atomic_subsection_wave_block_present=False,
                migration_history_seed=migration_history_seed,
                replay_history_seed=replay_history_seed,
            )
            if type(observed_input) is FiSectionApplyCaptureRejected:
                section_attempt_recorder.record_prefetched_observation(
                    observed_input
                )
                section_attempt_recorder = None
            else:
                section_attempt_recorder.record(
                    state,
                    rop,
                    preparation.attempt,
                )
        if type(observed_input) is not FiSectionApplyExecutionInput:
            prewrite_results.append(
                FiLocalAdmissionRejected(
                    code=(
                        FiLocalAdmissionRejectionCode
                        .UPSTREAM_VERIFICATION_REJECTED
                    ),
                    diagnostic=(
                        "FI pilot pre-write section input could not be captured"
                    ),
                )
            )
        else:
            joined = build_fi_draft_candidate_apply_join(
                qualification,
                observed_input.capture,
            )
            if type(joined) is not FiCandidateApplyJoin:
                prewrite_results.append(
                    FiLocalAdmissionRejected(
                        code=(
                            FiLocalAdmissionRejectionCode
                            .UPSTREAM_VERIFICATION_REJECTED
                        ),
                        diagnostic=(
                            "FI pilot pre-write candidate/apply join was rejected"
                        ),
                    )
                )
                return request.state
            verification = verify_fi_draft_dry_run_transition(
                observed_input=observed_input,
                join=joined,
                authorization_assessment=authorization_assessment,
                assessment_policy=assessment_policy,
                context=ctx,
                amendment_id=amendment_id,
                replay_mode=replay_mode,
                strict_profile=strict_profile,
                transition_context=transition_context,
                selection=transition_selection,
            )
            if type(verification) is not FiDryRunTransitionVerified:
                prewrite_results.append(
                    FiLocalAdmissionRejected(
                        code=(
                            FiLocalAdmissionRejectionCode
                            .UPSTREAM_VERIFICATION_REJECTED
                        ),
                        diagnostic=(
                            "FI pilot pre-write dry-run verification was rejected"
                        ),
                    )
                )
                return request.state
            commit_result = try_admit_and_commit_fi_draft_transition(
                owner=namespace_owner,
                verification=verification,
                context=ctx,
                strict_profile=strict_profile,
            )
            prewrite_results.append(commit_result)
            if type(commit_result) is not FiLocalNamespaceHeadSwapReceipt:
                if type(commit_result) is FiLocalAdmissionRejected:
                    publication_results.append(commit_result)
                elif type(commit_result) is FiLocalCommitRejected:
                    publication_results.append(commit_result)
                else:
                    raise TypeError(
                        "FI_DRAFT_PREWRITE_RESULT_UNKNOWN: admission returned an "
                        "unregistered terminal type"
                    )
                return request.state
            draft_prewrite_commit = commit_result

    if (
        section_attempt_recorder is not None
        and draft_prewrite_commit is None
        and len(resolved) == 1
    ):
        from lawvm.finland.apply_typed_dispatch import (
            prepare_section_resolution,
        )
        from lawvm.finland.fi_section_apply_capture import (
            FiSectionApplyCaptureRejected,
            capture_fi_draft_section_apply_input,
        )
        from lawvm.finland.fi_substitutions_occurrence import (
            FI_DRAFT_AMENDING_WORK_ID,
        )

        if amendment_id == FI_DRAFT_AMENDING_WORK_ID:
            rop = resolved[0]
            atomic_authorization = (
                _atomic_subsection_wave_plan.authorization_for(rop.op_id or "")
            )
            atomic_block = _atomic_subsection_wave_plan.block_for(rop.op_id or "")
            if (
                rop.intent is not None
                and atomic_authorization is None
                and atomic_block is None
            ):
                ctx_label = f"[{rop.resolved_source_statute}] {rop.description()}"
                preparation = prepare_section_resolution(
                    state,
                    rop,
                    rop.intent,
                    path_hint=None,
                    ctx_label=ctx_label,
                    migration_ledger=migration_ledger,
                )
                if preparation.attempt is not None:
                    migration_history_seed = (
                        tuple(migration_ledger.events)
                        if migration_ledger is not None
                        else ()
                    )
                    replay_history_seed = tuple(replay_history_ops or ())
                    observed_input = capture_fi_draft_section_apply_input(
                        state=state,
                        rop=rop,
                        attempt=preparation.attempt,
                        path_hint=None,
                        standalone_section_targets=_standalone_section_targets,
                        atomic_subsection_wave_authorization_present=False,
                        atomic_subsection_wave_block_present=False,
                        migration_history_seed=migration_history_seed,
                        replay_history_seed=replay_history_seed,
                    )
                    section_attempt_recorder.record_environment(
                        path_hint=None,
                        standalone_section_targets=_standalone_section_targets,
                        atomic_subsection_wave_authorization_present=False,
                        atomic_subsection_wave_block_present=False,
                        migration_history_seed=migration_history_seed,
                        replay_history_seed=replay_history_seed,
                    )
                    if type(observed_input) is FiSectionApplyCaptureRejected:
                        section_attempt_recorder.record_prefetched_observation(
                            observed_input
                        )
                        section_attempt_recorder = None

    # Snapshot chapter-to-part mapping before the main apply loop.
    # Used after the loop to detect chapters that moved to a genuinely NEW part,
    # so we can emit tombstone+insert LO ops that keep the materialized PIT
    # consistent.  Only genuine part-creation moves are captured; part relabels
    # (where the old part label disappears) are excluded.
    _ch_to_part_before: dict[str, str] = {}
    _parts_before: set[str] = set()
    if lo_ops_out is not None:
        _pp_snap = _tops.find_provisions_parent(state.ir)
        _pp_snap_node = _tops.resolve(state.ir, _pp_snap) if _pp_snap else state.ir
        if _pp_snap_node is not None:
            for _snap_part in _pp_snap_node.children:
                if _snap_part.kind is IRNodeKind.PART and _snap_part.label:
                    _parts_before.add(_snap_part.label)
                    for _snap_ch in _snap_part.children:
                        if _snap_ch.kind is IRNodeKind.CHAPTER and _snap_ch.label:
                            _ch_to_part_before[_snap_ch.label] = _snap_part.label

    draft_lo_start = len(lo_ops_out) if lo_ops_out is not None else 0
    draft_failed_start = (
        len(failed_ops_out) if failed_ops_out is not None else 0
    )
    draft_pathology_start = (
        len(source_pathologies_out) if source_pathologies_out is not None else 0
    )
    draft_mutation_start = (
        len(mutation_events_out) if mutation_events_out is not None else 0
    )
    draft_finding_start = len(findings_out) if findings_out is not None else 0
    draft_touch_start = (
        len(observed_touch_results_out)
        if observed_touch_results_out is not None
        else 0
    )
    draft_receipt_start = len(write_receipts_out)
    draft_audit_start = len(write_audits_out)
    draft_migration_start = (
        len(migration_ledger.events) if migration_ledger is not None else 0
    )
    draft_lo_end = draft_lo_start
    draft_pathology_end = draft_pathology_start
    draft_mutation_end = draft_mutation_start
    draft_finding_end = draft_finding_start
    draft_touch_end = draft_touch_start
    draft_receipt_end = draft_receipt_start
    draft_audit_end = draft_audit_start
    draft_terminal_disposition = ""

    if (
        not resolved
        and draft_prewrite_commit is not None
        and request.draft_prewrite_resolved_op is not None
    ):
        resolved = [
            _with_amendment_temporal_source(
                request.draft_prewrite_resolved_op,
                amendment_id=amendment_id,
                source_title=source_title,
                amendment_issue_date=amendment_issue_date,
                amendment_effective_date=amendment_effective_date,
            )
        ]

    for rop in resolved:
        group_key = rop.resolved_group_key_view
        if grp.is_group_boundary(group_key):
            # Account the previous group's typed member evidence.
            partition = _emit_apply_group_snapshot_if_allowed(
                _ApplyGroupSnapshotRequest(
                    state=state,
                    group=grp,
                    amendment_id=amendment_id,
                    source_title=source_title,
                    amendment_issue_date=amendment_issue_date,
                    amendment_effective_date=amendment_effective_date,
                    migration_ledger=migration_ledger,
                    amendment_rops=tuple(resolved),
                    source_model=source_model,
                ),
                _ApplyGroupSnapshotSinks(
                    lo_ops_out=lo_ops_out,
                    source_pathologies_out=(
                        source_pathologies_out
                        if lo_ops_out is not None
                        else None
                    ),
                    same_effective_target_partitions_out=(
                        same_effective_target_partitions_out
                    ),
                    member_emission_captures_out=(
                        member_emission_captures_out
                    ),
                ),
            )
            _record_same_effective_target_partition(
                partition,
                findings_out=findings_out,
                amendment_id=amendment_id,
            )
            grp.start_group(group_key)
        # Apply. One typed disposition per op records whether it was applied,
        # whether the apply failed, or whether no apply pass was required.
        _receipt_cursor = len(write_receipts_out)
        _audit_cursor = len(write_audits_out)
        _mutation_cursor = (
            len(mutation_events_out)
            if mutation_events_out is not None
            else 0
        )
        _migration_cursor = (
            len(migration_ledger.events)
            if migration_ledger is not None
            else 0
        )
        # Preserve the exact state roots around a no-write pass as well as a
        # landed write.  A required child operation can be structurally
        # idempotent after an earlier parent recovery; its proof must still
        # carry a full before/after witness through the group account even
        # though no write receipt exists.
        _state_before_ir = state.ir
        _process_before_revision = state.revision
        if draft_prewrite_commit is None:
            _apply_result = apply_resolved_op_with_audit(
                ApplyResolvedOpRequest(
                    state=state,
                    ctx=ctx,
                    rop=rop,
                    amendment_id=amendment_id,
                    replay_mode=replay_mode,
                    path_hint=grp.group_path_hint,
                    standalone_section_targets=_standalone_section_targets,
                    migration_ledger=migration_ledger,
                    strict_profile=strict_profile,
                    atomic_subsection_wave_authorization=(
                        _atomic_subsection_wave_plan.authorization_for(
                            rop.op_id or ""
                        )
                    ),
                    atomic_subsection_wave_block=(
                        _atomic_subsection_wave_plan.block_for(rop.op_id or "")
                    ),
                    replay_history_ops=(
                        replay_history_ops
                        if isinstance(
                            replay_history_ops,
                            ReplayLegalOperationCaptureList,
                        )
                        else (
                            tuple(replay_history_ops)
                            if replay_history_ops is not None
                            else None
                        )
                    ),
                    temporal_events=tuple(request.temporal_events),
                    temporal_target_statute=request.temporal_target_statute,
                    ordinary_candidate_dossier=request.ordinary_candidate_dossier,
                ),
                ApplyResolvedOpSinks(
                    write_receipts_out=write_receipts_out,
                    write_audits_out=write_audits_out,
                    lo_ops_out=lo_ops_out,
                    failed_ops_out=failed_ops_out,
                    source_pathologies_out=source_pathologies_out,
                    mutation_events_out=mutation_events_out,
                    findings_out=findings_out,
                    observed_touch_results_out=observed_touch_results_out,
                    section_attempt_recorder=section_attempt_recorder,
                    section_attempts_out=[],
                    promotion_preapply_occupancy_assessments_out=[],
                    promotion_apply_occurrences_out=(
                        sinks.promotion_apply_occurrences_out
                    ),
                    promotion_apply_terminal_residuals_out=(
                        sinks.promotion_apply_terminal_residuals_out
                    ),
                    fi_creation_observations_out=(
                        sinks.fi_creation_observations_out
                    ),
                    ordinary_apply_subject_crosswalk_rejections_out=(
                        sinks.ordinary_apply_subject_crosswalk_rejections_out
                    ),
                ),
            )
        else:
            from lawvm.core.promotion_chain_carriers.state_snapshot import (
                ImmutableIRStateSnapshot,
            )
            from lawvm.finland.promotion_apply_batch import (
                FiPromotionApplyBatchClosed,
            )
            from lawvm.finland.promotion_shadow_batch import (
                FiPromotionShadowDisposition,
                FiPromotionShadowExecuted,
            )

            admitted = draft_prewrite_commit.admitted_attempt
            actual = admitted.actual_result
            artifacts = actual.artifacts
            if (
                type(actual) is not FiPromotionShadowExecuted
                or actual.disposition
                is not FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
                or type(actual.batch_result) is not FiPromotionApplyBatchClosed
                or len(artifacts.apply_results) != 1
                or len(artifacts.occurrences) != 1
                or artifacts.occurrences[0].resolved_op != rop
                or artifacts.aggregate_failed_records
                or artifacts.source_pathologies
                or artifacts.terminal_residuals
                or artifacts.projection_residuals
                or artifacts.emitted_migration_records
                or actual.execution_failures
            ):
                raise RuntimeError(
                    "FI_DRAFT_PREWRITE_TERMINAL_UNSUPPORTED: admitted pilot "
                    "does not fit the exact singleton publication slot"
                )
            _apply_result = artifacts.apply_results[0]
            before_snapshot = ImmutableIRStateSnapshot(
                exclusively_owned_root=state.ir
            )
            after_snapshot = ImmutableIRStateSnapshot(
                exclusively_owned_root=_apply_result.state.ir
            )
            if (
                before_snapshot.snapshot_root
                != draft_prewrite_commit.before_state_root
                or after_snapshot.snapshot_root
                != draft_prewrite_commit.after_state_root
                or _apply_result.state.revision != state.revision + 1
                or _apply_result.audit.op_id != (rop.op_id or "")
                or _apply_result.migration_events
            ):
                raise RuntimeError(
                    "FI_DRAFT_PREWRITE_TERMINAL_MISMATCH: admitted canonical "
                    "terminal differs from the live executor slot"
                )
            from lawvm.finland.fi_local_execution_admission import (
                prepare_fi_draft_main_fold_publication,
            )

            draft_publication_authorization = (
                prepare_fi_draft_main_fold_publication(
                    local_commit=draft_prewrite_commit,
                    amendment_id=amendment_id,
                    scheduled_op_id=rop.op_id or "",
                    executor_before_state_root=before_snapshot.snapshot_root,
                    executor_before_revision=state.revision,
                )
            )
            if lo_ops_out is not None:
                lo_ops_out.extend(artifacts.emitted_legal_operations)
            if source_pathologies_out is not None:
                source_pathologies_out.extend(artifacts.source_pathologies)
            if mutation_events_out is not None:
                mutation_events_out.extend(artifacts.mutation_events)
            if findings_out is not None:
                findings_out.extend(artifacts.findings)
            if observed_touch_results_out is not None:
                observed_touch_results_out.extend(
                    artifacts.observed_touch_results
                )
            write_receipts_out.extend(artifacts.write_receipts)
            write_audits_out.extend(artifacts.write_audits)
            if section_attempt_recorder is not None:
                section_attempt_recorder.record_terminal(_apply_result)
        _new_receipts = write_receipts_out[_receipt_cursor:]
        _new_write_audits = write_audits_out[_audit_cursor:]
        _landed_evidence = _apply_result.landed_evidence
        if _landed_evidence is None and (
            _new_receipts or _new_write_audits
        ):
            raise RuntimeError(
                "FI_APPLY_RESULT_UNEXPECTED_LANDED_EVIDENCE_SINK_GROWTH"
            )
        if _landed_evidence is not None and (
            _new_receipts != [_landed_evidence.receipt]
            or _new_write_audits != [_landed_evidence.audit]
        ):
            raise RuntimeError(
                "FI_APPLY_RESULT_LANDED_EVIDENCE_SINK_MISMATCH"
            )
        _new_migration_events = (
            tuple(migration_ledger.events[_migration_cursor:])
            if migration_ledger is not None
            else ()
        )
        if _apply_result.migration_events != _new_migration_events:
            raise RuntimeError(
                "FI_APPLY_RESULT_MIGRATION_EVENT_SLICE_MISMATCH"
            )
        # The grammar-owned suffix-wave witness carries a local source
        # operation sequence.  Timeline rows use the landed apply sequence
        # assigned by the typed group state.  Bind that emitted sequence at the
        # seam where both facts are available; PIT projection must never guess
        # across the two identity axes (AGENTS.md §1.6 / §2.8).
        bound_migration_events = _new_migration_events
        if migration_ledger is not None and _new_migration_events:
            for event in _new_migration_events:
                witness = event.witness
                if not (
                    isinstance(witness, SourcePathology)
                    and witness.detail.get("recovery_kind")
                    == RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER
                ):
                    continue
                migration_ledger.bind_timeline_operation_sequence(
                    event.event_id,
                    grp.next_apply_sequence,
                )
            bound_migration_events = tuple(
                migration_ledger.events[_migration_cursor:]
            )
        state = _apply_result.state
        _process_after_revision = state.revision
        _disposition = _apply_result.disposition
        if draft_prewrite_commit is not None:
            draft_terminal_disposition = str(_disposition)
        if observations_out is not None:
            observations_out.append(
                dict[str, object](_apply_result.audit.to_observation())
            )
            # The ordinary fold has no execution-subject member/resolver
            # account, so it must not mint a promotion occurrence merely to
            # explain a no-op.  It can, however, carry this narrower typed
            # source/replay observation when the apply boundary proves an
            # exact repeal no-write: equal immutable state roots, no receipt,
            # no write audit, no migration, and no mutation event.  A prior
            # same-target repeal is retained as evidence for the later D5
            # repeat proof; a first target-absent attempt remains residual.
            if (
                draft_prewrite_commit is None
                and _disposition == "NO_APPLY_PASS"
                and rop.op.lo is not None
                and rop.op.lo.action is StructuralAction.REPEAL
                and not _new_receipts
                and not _new_write_audits
                and not _new_migration_events
                and (
                    mutation_events_out is None
                    or len(mutation_events_out) == _mutation_cursor
                )
            ):
                target_address = rop.resolved_target_address
                if target_address is None or not target_address.path:
                    raise RuntimeError(
                        "FI_NORMAL_NO_WRITE_TARGET_UNRESOLVED: repeal no-write "
                        "observation requires a typed non-empty target path"
                    )
                before_snapshot = _ImmutableIRStateSnapshot(
                    exclusively_owned_root=_state_before_ir
                )
                after_snapshot = _ImmutableIRStateSnapshot(
                    exclusively_owned_root=state.ir
                )
                observations_out.append(
                    dict[str, object](
                        FiNormalNoWriteObservation(
                            operation_id=rop.op_id or "",
                            source_statute=amendment_id,
                            target_path=tuple(target_address.path),
                            before_state_root=before_snapshot.snapshot_root,
                            after_state_root=after_snapshot.snapshot_root,
                            prior_repeal_operation_ids=prior_repeal_operation_ids(
                                replay_history_ops,
                                operation_id=rop.op_id or "",
                                target_path=tuple(target_address.path),
                            ),
                            source_anchor_present=(
                                rop.resolved_op_source is not None
                                and rop.resolved_op_source.source_anchor is not None
                            ),
                        ).to_observation()
                    )
                )
        # Refresh only from a tree this operation actually committed. An
        # APPLY_FAILED attempt that restored the prestate must not retarget
        # the group from its destination or from events withdrawn with it.
        if _disposition != "NO_APPLY_PASS" and state.ir is not _state_before_ir:
            rop_group = rop.resolved_group_key_view
            grp.set_path_hint(
                _refresh_group_path_hint(
                    _RefreshGroupPathHintRequest(
                        state=state,
                        target_unit_kind=rop_group.unit_kind,
                        target_norm=rop_group.target_norm,
                        target_chapter=rop_group.target_chapter,
                        target_part=rop_group.target_part,
                        path_hint=grp.group_path_hint,
                        rop=rop,
                        migration_ledger=migration_ledger,
                        findings_out=findings_out,
                    )
                )
            )
        subsection_replace_context_account = (
            _maybe_check_subsection_replace_context_account(
                request=request,
                source_rop=rop,
                state_before_ir=_state_before_ir,
                process_before_revision=_process_before_revision,
                process_after_revision=_process_after_revision,
                landed_evidence=_landed_evidence,
                bound_migration_events=bound_migration_events,
                group_member_evidence_out=group_member_evidence_out,
                findings_out=findings_out,
            )
        )
        exact_target_state = (
            _landed_evidence.exact_target_state if _landed_evidence is not None else None
        )
        if (
            _landed_evidence is not None
            and _landed_evidence.full_tree_before is not None
            and _landed_evidence.full_tree_after is not None
            and subsection_replace_context_account is not None
            and subsection_replace_context_account.accounted
            and (preparation := subsection_replace_context_account.preparation) is not None
            and preparation.historical_replay_prefix is not None
        ):
            from lawvm.finland._receipt_path_norm import _resolve_canonical_receipt_path

            physical_target = preparation.physical_target_path
            exact_target_state = FiLandedPathState(
                path=physical_target,
                before_node=_resolve_canonical_receipt_path(
                    _landed_evidence.full_tree_before, physical_target
                ),
                after_node=_resolve_canonical_receipt_path(
                    _landed_evidence.full_tree_after, physical_target
                ),
            )
        grp.append_rop(
            rop,
            disposition=_disposition,
            boundary_account=(
                _landed_evidence.boundary_account
                if _landed_evidence is not None
                else FiMutationBoundaryAccount(
                    FiMutationBoundaryDisposition.CLEAR
                )
            ),
            write_receipt=(
                _landed_evidence.receipt
                if _landed_evidence is not None
                else None
            ),
            write_audit=(
                _landed_evidence.audit
                if _landed_evidence is not None
                else None
            ),
            path_states=(
                _landed_evidence.path_states
                if _landed_evidence is not None
                else ()
            ),
            exact_target_state=exact_target_state,
            migration_events=bound_migration_events,
            mutation_events=(
                tuple(mutation_events_out[_mutation_cursor:])
                if mutation_events_out is not None
                else None
            ),
            process_before_revision=_process_before_revision,
            process_after_revision=_process_after_revision,
            full_tree_before=(
                _landed_evidence.full_tree_before
                if _landed_evidence is not None
                else (
                    _state_before_ir
                    if _disposition == "NO_APPLY_PASS"
                    else None
                )
            ),
            full_tree_after=(
                _landed_evidence.full_tree_after
                if _landed_evidence is not None
                else (state.ir if _disposition == "NO_APPLY_PASS" else None)
            ),
            expired_temporary_section_insert_proof=(
                _landed_evidence.expired_temporary_section_insert_proof
                if _landed_evidence is not None
                else None
            ),
            expired_temporary_section_history_frame=(
                tuple(replay_history_ops or ())
                if (
                    _landed_evidence is not None
                    and _landed_evidence
                    .expired_temporary_section_insert_proof
                    is not None
                )
                else None
            ),
            expired_temporary_section_base_frame=(
                ctx.base_ir
                if (
                    _landed_evidence is not None
                    and _landed_evidence
                    .expired_temporary_section_insert_proof
                    is not None
                )
                else None
            ),
            expired_temporary_section_migration_frame=(
                tuple(migration_ledger.events)
                if (
                    _landed_evidence is not None
                    and _landed_evidence
                    .expired_temporary_section_insert_proof
                    is not None
                    and migration_ledger is not None
                )
                else (
                    ()
                    if (
                        _landed_evidence is not None
                        and _landed_evidence
                        .expired_temporary_section_insert_proof
                        is not None
                    )
                    else None
                )
            ),
            expired_temporary_section_temporal_events_frame=(
                _landed_evidence.expired_temporary_section_temporal_events_frame
                if _landed_evidence is not None
                else None
            ),
            expired_temporary_section_temporal_selection_account=(
                _landed_evidence.expired_temporary_section_temporal_selection_account
                if _landed_evidence is not None
                else None
            ),
            complete_section_replace_audit_refinement=(
                _landed_evidence.complete_section_replace_audit_refinement
                if _landed_evidence is not None
                else None
            ),
            subsection_replace_context_account=(
                subsection_replace_context_account
            ),
            subsection_replace_process_call_token=(
                request.subsection_replace_sealed_process_call_token
            ),
        )
        if group_member_evidence_out is not None:
            if not grp.member_evidence:
                raise RuntimeError(
                    "FI_COMPOSITION_APPLY_MEMBER_EVIDENCE_MISSING: "
                    "apply group did not retain the current operation"
                )
            group_member_evidence_out.append(grp.member_evidence[-1])
        if draft_prewrite_commit is not None:
            draft_lo_end = len(lo_ops_out) if lo_ops_out is not None else 0
            draft_pathology_end = (
                len(source_pathologies_out)
                if source_pathologies_out is not None
                else 0
            )
            draft_mutation_end = (
                len(mutation_events_out)
                if mutation_events_out is not None
                else 0
            )
            draft_finding_end = (
                len(findings_out) if findings_out is not None else 0
            )
            draft_touch_end = (
                len(observed_touch_results_out)
                if observed_touch_results_out is not None
                else 0
            )
            draft_receipt_end = len(write_receipts_out)
            draft_audit_end = len(write_audits_out)

    # Emit snapshot for the last group
    partition = _emit_apply_group_snapshot_if_allowed(
        _ApplyGroupSnapshotRequest(
            state=state,
            group=grp,
            amendment_id=amendment_id,
            source_title=source_title,
            amendment_issue_date=amendment_issue_date,
            amendment_effective_date=amendment_effective_date,
            migration_ledger=migration_ledger,
            amendment_rops=tuple(resolved),
            source_model=source_model,
        ),
        _ApplyGroupSnapshotSinks(
            lo_ops_out=lo_ops_out,
            source_pathologies_out=(
                source_pathologies_out
                if lo_ops_out is not None
                else None
            ),
            same_effective_target_partitions_out=(
                same_effective_target_partitions_out
            ),
            member_emission_captures_out=member_emission_captures_out,
        ),
    )
    _record_same_effective_target_partition(
        partition,
        findings_out=findings_out,
        amendment_id=amendment_id,
    )

    if request.expression_source_gap is None:
        supplemental_result = run_apply_supplemental_recovery(
            ApplySupplementalRecoveryRequest(
                state=state,
                ctx=ctx,
                ops=ops,
                source_model=source_model,
                johto=johto,
                amendment_id=amendment_id,
                source_title=source_title,
                amendment_issue_date=amendment_issue_date,
                amendment_effective_date=amendment_effective_date,
                amendment_expiry_date=amendment_expiry_date,
                replay_mode=replay_mode,
                strict_profile=strict_profile,
                vts_ops_enrich_done=_vts_ops_enrich_done,
                future_repeals=future_repeals,
                base_ir=base_ir,
                pre_real_chapter_refs=_pre_real_chapter_refs,
                pre_pseudo_chapter_refs=_pre_pseudo_chapter_refs,
                pre_chapter_membership_migrations=(
                    _precreate_chapters.membership_migrations
                ),
                ch_to_part_before=_ch_to_part_before,
                parts_before=_parts_before,
                executed_restructure_plan_ids=executed_restructure_plan_ids,
                standalone_section_targets=_standalone_section_targets,
                migration_ledger=migration_ledger,
                primary_timeline_ownership=amendment_primary_ownership,
                target_version_recovery_bindings=target_version_recovery_bindings,
                replay_history_ops=(
                    replay_history_ops
                    if isinstance(
                        replay_history_ops,
                        ReplayLegalOperationCaptureList,
                    )
                    else (
                        tuple(replay_history_ops)
                        if replay_history_ops is not None
                        else None
                    )
                ),
            ),
            ApplySupplementalRecoverySinks(
                compiled_ops_out=compiled_ops_out,
                lo_ops_out=lo_ops_out,
                canonical_op_stages=sinks.canonical_op_stages,
                failed_ops_out=failed_ops_out,
                source_pathologies_out=source_pathologies_out,
                mutation_events_out=mutation_events_out,
                restructure_plans_out=restructure_plans_out,
                observations_out=observations_out,
                findings_out=findings_out,
                observed_touch_results_out=observed_touch_results_out,
                write_audits_out=write_audits_out,
                write_receipts_out=write_receipts_out,
                group_member_evidence_out=sinks.group_member_evidence_out,
                member_emission_captures_out=member_emission_captures_out,
            ),
        )
        state = supplemental_result.state

    if (
        sinks.fi_creation_observations_out is not None
        and lo_ops_out is not None
    ):
        rebind_fi_creation_observations_to_canonical_operations(
            sinks.fi_creation_observations_out,
            tuple(lo_ops_out),
        )

    if draft_prewrite_commit is not None:
        from lawvm.core.promotion_chain_carriers.state_snapshot import (
            ImmutableIRStateSnapshot,
        )
        from lawvm.finland.fi_local_execution_admission import (
            build_fi_draft_main_fold_publication_receipt,
        )

        final_snapshot = ImmutableIRStateSnapshot(
            exclusively_owned_root=state.ir
        )
        if (
            draft_publication_authorization is None
            or
            final_snapshot.snapshot_root
            != draft_prewrite_commit.after_state_root
            or state.revision != request.state.revision + 1
            or (
                failed_ops_out is not None
                and failed_ops_out[draft_failed_start:]
            )
            or (
                migration_ledger is not None
                and migration_ledger.events[draft_migration_start:]
            )
        ):
            raise RuntimeError(
                "FI_DRAFT_MAIN_FOLD_FINAL_STATE_MISMATCH: executor "
                "finalization or recovery changed the admitted terminal"
            )
        publication_results = sinks.draft_main_fold_publications_out
        if publication_results is None:
            raise AssertionError("invariant violated: publication_results is not None")
        publication_results.append(
            build_fi_draft_main_fold_publication_receipt(
                publication_authorization=draft_publication_authorization,
                amendment_id=amendment_id,
                executor_before_state_root=(
                    ImmutableIRStateSnapshot(
                        exclusively_owned_root=request.state.ir
                    ).snapshot_root
                ),
                executor_after_state_root=final_snapshot.snapshot_root,
                executor_before_revision=request.state.revision,
                executor_after_revision=state.revision,
                terminal_disposition=draft_terminal_disposition,
                emitted_legal_operations=(
                    tuple(lo_ops_out[draft_lo_start:draft_lo_end])
                    if lo_ops_out is not None
                    else ()
                ),
                source_pathologies=(
                    tuple(
                        source_pathologies_out[
                            draft_pathology_start:draft_pathology_end
                        ]
                    )
                    if source_pathologies_out is not None
                    else ()
                ),
                mutation_events=(
                    tuple(
                        mutation_events_out[
                            draft_mutation_start:draft_mutation_end
                        ]
                    )
                    if mutation_events_out is not None
                    else ()
                ),
                findings=(
                    tuple(findings_out[draft_finding_start:draft_finding_end])
                    if findings_out is not None
                    else ()
                ),
                observed_touch_results=(
                    tuple(
                        observed_touch_results_out[
                            draft_touch_start:draft_touch_end
                        ]
                    )
                    if observed_touch_results_out is not None
                    else ()
                ),
                write_receipts=tuple(
                    write_receipts_out[
                        draft_receipt_start:draft_receipt_end
                    ]
                ),
                write_audits=tuple(
                    write_audits_out[draft_audit_start:draft_audit_end]
                ),
            )
        )

    return state


def _with_amendment_temporal_source(
    rop: "ResolvedOp",
    *,
    amendment_id: str,
    source_title: str,
    amendment_issue_date: dt.date | None,
    amendment_effective_date: dt.date | None,
) -> "ResolvedOp":
    """Fill missing source dates before mutation and migration recording."""

    enacted = amendment_issue_date.isoformat() if amendment_issue_date else ""
    effective = (
        amendment_effective_date.isoformat()
        if amendment_effective_date
        else ""
    )
    activation_effective = (
        rop.temporal_activation.effective_date
        if rop.temporal_activation is not None
        else ""
    )
    original_source = rop.resolved_op_source
    source = original_source
    template_source = rop.op.lo.source if rop.op.lo is not None else None
    if source is None:
        source = template_source or OperationSource(
            statute_id=amendment_id,
            title=source_title,
        )
    source = dc_replace(
        source,
        statute_id=(
            source.statute_id
            or (template_source.statute_id if template_source is not None else "")
            or amendment_id
        ),
        title=(
            source.title
            or (template_source.title if template_source is not None else "")
            or source_title
        ),
        enacted=(
            source.enacted
            or (template_source.enacted if template_source is not None else "")
            or enacted
        ),
        effective=(
            source.effective
            or (template_source.effective if template_source is not None else "")
            or activation_effective
            or effective
        ),
    )
    canonical_op = rop.op
    source_carriers_agreed_before_fill = (
        original_source is None
        or template_source is None
        or original_source == template_source
    )
    if (
        canonical_op.lo is not None
        and source_carriers_agreed_before_fill
        and canonical_op.lo.source != source
    ):
        canonical_op = dc_replace(
            canonical_op,
            lo=dc_replace(canonical_op.lo, source=source),
        )
    if (
        source == original_source
        and canonical_op is rop.op
    ):
        return rop
    return dc_replace(
        rop,
        op=canonical_op,
        _op_source_override=source,
        _source_statute_override=source.statute_id,
    )
