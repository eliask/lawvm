"""Supplemental recovery tail for Finland resolved-op replay apply."""
import datetime as dt
import logging
from dataclasses import dataclass, field, replace as dc_replace
from typing import TYPE_CHECKING, Literal, final

from lawvm.core import tree_ops as _tops
from lawvm.core.compile_result import SourcePathology, StrictProfile
from lawvm.core.ir import IRNode, LegalOperation, OperationSource
from lawvm.core.mutation_accounting import MutationAccountingResult
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.phase_result import Finding
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.statute_validity import expires_on_from_valid_until
from lawvm.finland.amendment_chapter_precreate import (
    ChapterMembershipResidual,
    ChapterMembershipMigration,
    ChapterRef,
    _chapterization_required_labels,
    _johto_chapter_labels,
    _partition_required_real_chapters,
    _source_chapter_label_occurrences,
    _source_chapter_label_parts,
    state_has_scoped_chapter,
)
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.apply_loop_state import (
    AppliedGroupMemberEvidence,
    PrimaryTimelineOwnership,
)
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    apply_resolved_op_with_audit,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiMutationBoundaryAccount,
    FiMutationBoundaryDisposition,
)
from lawvm.finland.apply_runtime_support import _emit_section_snapshot
from lawvm.finland.replay_history_emission import (
    FiAppliedMemberEmissionCapture,
    emit_granular_subsection_timeline_ops,
    emit_uncovered_section_replace_member_captures,
)
from lawvm.finland.future_repeal import RepealTargetRef
from lawvm.finland.uncovered_body_recovery import (
    UncoveredBodyRecoveryRequest,
    UncoveredBodyRecoverySinks,
    recover_uncovered_body_ops,
)
from lawvm.finland.uncovered_recovery_findings import (
    _strict_rejected_uncovered_body_finding,
)
from lawvm.finland.uncovered_chapter_scaffold import (
    UncoveredChapterMigratedSectionSnapshotDraft,
    UncoveredChapterScaffoldDraft,
    build_uncovered_chapter_migrated_section_snapshot_lo,
    prove_uncovered_chapter_migrated_section_snapshot_omissions,
    build_uncovered_chapter_scaffold_lo,
    uncovered_chapter_migrated_section_snapshot_failure_reason,
)
from lawvm.finland.uncovered_kumotaan_recovery import (
    KumotaanRecoveryRequest,
    KumotaanRecoverySinks,
    _apply_uncovered_kumotaan_typed,
)
from lawvm.finland.group_ops import append_compiled_group_ops as _append_compiled_group_ops
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.ops import AmendmentOp, FailedOp
from lawvm.finland.replay_notices import replay_print as _replay_print
from lawvm.finland.replay_capture import ReplayLegalOperationCaptureList
from lawvm.finland.restructure_plan import StructuralTransformPlan
from lawvm.finland.restructure_plan_replay import (
    ChapterPartMoveTimelineRequest as _ChapterPartMoveTimelineRequest,
    ExecuteRestructurePlanRequest as _ExecuteRestructurePlanRequest,
    ExecuteRestructurePlanSinks as _ExecuteRestructurePlanSinks,
    build_chapter_part_move_timeline_ops as _build_chapter_part_move_timeline_ops,
    chapter_part_move_label_reuse_guard_finding as _chapter_part_move_label_reuse_guard_finding,
    execute_restructure_plan_with_evidence as _execute_restructure_plan_with_evidence,
)
from lawvm.finland.source_pathology import (
    build_destructive_shape_loss_risk_pathology,
    build_timeline_export_authority_unresolved_pathology,
)
from lawvm.finland.standalone_targets import StandaloneSectionTarget
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.helpers import _norm_num_token, canonical_structural_label
from lawvm.finland.target_version_recovery import TargetVersionRecoveryBindingSet
from lawvm.finland.scoped_section_resolver import find_unique_part_path
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.source_normalize import project_source_semantic_resolved_op

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from lawvm.core.stage_result import StageResult
    from lawvm.finland.ops import ResolvedOp

@dataclass(frozen=True, slots=True)
class ApplySupplementalRecoveryRequest:
    """Semantic inputs for post-fold supplemental replay recovery."""

    state: ReplayState
    ctx: StatuteContext
    ops: list[AmendmentOp]
    source_model: AmendmentSourceModel
    johto: str
    amendment_id: str
    source_title: str
    amendment_issue_date: dt.date | None
    amendment_effective_date: dt.date | None
    amendment_expiry_date: dt.date | None
    replay_mode: Literal["official_consolidation", "legal_pit"]
    strict_profile: StrictProfile | None
    vts_ops_enrich_done: bool
    future_repeals: set[RepealTargetRef] | None
    base_ir: IRNode
    pre_real_chapter_refs: tuple[ChapterRef, ...]
    pre_pseudo_chapter_refs: tuple[ChapterRef, ...]
    pre_chapter_membership_migrations: tuple[ChapterMembershipMigration, ...]
    ch_to_part_before: dict[str, str]
    parts_before: set[str]
    executed_restructure_plan_ids: set[str]
    standalone_section_targets: frozenset[StandaloneSectionTarget]
    migration_ledger: MigrationLedger | None
    primary_timeline_ownership: tuple[PrimaryTimelineOwnership, ...] = ()
    replay_history_ops: (
        tuple[LegalOperation, ...] | ReplayLegalOperationCaptureList | None
    ) = None
    target_version_recovery_bindings: TargetVersionRecoveryBindingSet = field(
        default_factory=TargetVersionRecoveryBindingSet,
    )


@dataclass(frozen=True, slots=True)
class ApplySupplementalRecoverySinks:
    """Mutable evidence/artifact channels for supplemental replay recovery."""

    compiled_ops_out: list[dict[str, object]] | None = None
    lo_ops_out: list[LegalOperation] | None = None
    canonical_op_stages: list["StageResult[list[ResolvedOp]]"] | None = None
    failed_ops_out: list[FailedOp] | None = None
    source_pathologies_out: list[SourcePathology] | None = None
    mutation_events_out: list[ApplyMutationEvent] | None = None
    restructure_plans_out: list[StructuralTransformPlan] | None = None
    observations_out: list[dict[str, object]] | None = None
    findings_out: list[Finding] | None = None
    observed_touch_results_out: list[MutationAccountingResult] | None = None
    write_audits_out: list[ObservedWriteAudit] | None = None
    write_receipts_out: list[WriteReceipt] | None = None
    group_member_evidence_out: list[AppliedGroupMemberEvidence] | None = None
    member_emission_captures_out: list[FiAppliedMemberEmissionCapture] | None = None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ApplySupplementalRecoveryResult:
    state: ReplayState
    executed_restructure_plan_ids: frozenset[str]


def _operation_source_for_uncovered_recovery(
    request: ApplySupplementalRecoveryRequest,
    *,
    lo_ops_out: list[LegalOperation] | None,
) -> OperationSource | None:
    if lo_ops_out is None:
        return None
    return OperationSource(
        statute_id=request.amendment_id,
        title=request.source_title,
        effective=request.amendment_effective_date.isoformat()
        if request.amendment_effective_date
        else "",
        enacted=request.amendment_issue_date.isoformat()
        if request.amendment_issue_date
        else "",
        # amendment_expiry_date is the prose-inclusive last in-force day; the
        # kernel `expires` field is an exclusive cutoff.
        expires=(
            expires_on_from_valid_until(request.amendment_expiry_date).isoformat()
            if request.amendment_expiry_date
            else ""
        ),
        # The uncovered-body recovery is still lowering the same operative
        # formula. Carry that exact witness so the canonical scope parser can
        # distinguish a descendant-scoped body wrapper from a whole-section op.
        raw_text=request.johto,
    )


def _supplemental_required_label_census(
    request: ApplySupplementalRecoveryRequest,
) -> tuple[set[tuple[str, str]], tuple[ChapterMembershipResidual, ...]]:
    """Apply the main precreate required-label census to supplemental recovery.

    The main ``precreate_apply_chapters`` entry computes required chapter
    labels from resolved section targets and johtolause anchors. Supplemental
    recovery has raw ``AmendmentOp`` targets instead; use the same normalized
    target projection and the same duplicate-label partition so it cannot
    pre-create an ambiguous chapter shell.
    """

    source_chapters = request.source_model.source_chapters()
    source_pseudo_chapters = request.source_model.source_pseudo_chapters()

    parts_by_chapter: dict[str, set[str]] = {}
    for declared in (*source_chapters, *source_pseudo_chapters):
        parts_by_chapter.setdefault(declared.chapter_label, set()).add(
            declared.part_label
        )

    def _bound_part(chapter_label: str, target_part: str | None) -> str:
        if target_part:
            return canonical_structural_label("part", target_part)
        if chapter_label not in parts_by_chapter:
            return ""
        declared_parts = parts_by_chapter[chapter_label]
        return next(iter(declared_parts)) if len(declared_parts) == 1 else ""

    required: set[tuple[str, str]] = set()
    for op in request.ops:
        target = op.target_cols
        if target.target_unit_kind == "section" and target.target_chapter:
            chapter_label = _norm_num_token(target.target_chapter)
            required.add(
                (
                    _bound_part(chapter_label, target.target_part),
                    chapter_label,
                )
            )
        elif target.target_unit_kind == "chapter" and target.target_section:
            chapter_label = _norm_num_token(target.target_section)
            required.add(
                (
                    _bound_part(chapter_label, target.target_part),
                    chapter_label,
                )
            )
    for chapter_label in _johto_chapter_labels(request.johto):
        required.add((_bound_part(chapter_label, None), chapter_label))
    required.update(
        _chapterization_required_labels(
            request.state,
            source_chapters,
            source_pseudo_chapters,
            request.johto,
        )
    )
    required = {
        (part_label, chapter_label)
        for part_label, chapter_label in required
        if not state_has_scoped_chapter(
            request.state, part_label, chapter_label
        )
    }
    return _partition_required_real_chapters(
        required,
        occurrences=_source_chapter_label_occurrences(
            source_chapters, source_pseudo_chapters
        ),
        declaration_parts=_source_chapter_label_parts(
            source_chapters, source_pseudo_chapters
        ),
    )


def _precreate_supplemental_chapters(
    request: ApplySupplementalRecoveryRequest,
    *,
    state: ReplayState,
    findings_out: list[Finding] | None,
) -> tuple[ReplayState, tuple[ChapterRef, ...] | None]:
    """Pre-create only source chapters the supplemental ops actually require.

    ``None`` means the source model had no chapter declarations and the caller
    must skip its chapter scaffold lane. Otherwise the returned refs are the
    chapters actually created; withheld candidates are already on the findings
    sink.
    """

    required_labels, scope_residuals = _supplemental_required_label_census(
        request
    )
    late = request.source_model.pre_create_amendment_chapters(
        state,
        request.amendment_id,
        required_labels=required_labels,
    )
    residuals = (
        *scope_residuals,
        *(late.membership_residuals if late is not None else ()),
    )
    if residuals:
        from lawvm.finland.apply_ops_executor import (
            _record_chapter_membership_residuals,
        )

        _record_chapter_membership_residuals(
            residuals,
            findings_out=findings_out,
            amendment_id=request.amendment_id,
        )
    if late is None:
        return state, None
    return late.state, late.created_refs


def _emit_chapter_scaffold_ops(
    *,
    state: ReplayState,
    chapter_refs: list[ChapterRef] | tuple[ChapterRef, ...],
    op_id_prefix: str,
    source: OperationSource,
    amendment_id: str,
    lo_ops_out: list[LegalOperation],
    source_pathologies_out: list[SourcePathology] | None,
    log_label: str,
    chapter_membership_migrations: tuple[ChapterMembershipMigration, ...] = (),
    base_ir: IRNode | None = None,
) -> None:
    for chapter_ref in chapter_refs:
        part_label = chapter_ref.part_label
        chapter_label = chapter_ref.chapter_label
        if part_label:
            part_path = find_unique_part_path(
                state.ir,
                part_label,
                provision_index=state.provision_index,
            )
            part_node = _tops.resolve(state.ir, part_path) if part_path is not None else None
            local_ch_path = (
                _tops.find(part_node, "chapter", chapter_label)
                if part_node is not None
                else None
            )
            ch_path = (
                part_path + local_ch_path
                if part_path is not None and local_ch_path is not None
                else None
            )
        else:
            ch_path = state.find("chapter", chapter_label)
        ch_node = _tops.resolve(state.ir, ch_path) if ch_path else None
        if ch_path is None or ch_node is None:
            continue
        ch_tl_path = tuple((kind, label) for kind, label in ch_path if label)
        lo_ops_out.append(
            build_uncovered_chapter_scaffold_lo(
                UncoveredChapterScaffoldDraft(
                    op_id=f"{op_id_prefix}_{part_label or 'root'}_{chapter_label}",
                    path=ch_tl_path,
                    payload=ch_node,
                    source=source,
                    amendment_id=amendment_id,
                )
            )
        )
        for migration in chapter_membership_migrations:
            destination = migration.to_legal_path
            if (
                len(destination) != len(ch_tl_path) + 1
                or destination[: len(ch_tl_path)] != ch_tl_path
                or destination[-1][0] != "section"
            ):
                continue
            migrated_section = _tops.resolve(state.ir, migration.to_path)
            op_id = (
                "uncov_chapter_migrated_section_snapshot_"
                f"{chapter_label}_{destination[-1][1]}"
            )
            if migrated_section is None:
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_timeline_export_authority_unresolved_pathology(
                            source_statute=source.statute_id or amendment_id,
                            target_path=destination,
                            op_id=op_id,
                            reason_code=(
                                "chapter_membership_migration_destination_absent"
                            ),
                            source_clause=source.raw_text,
                        )
                    )
                continue
            draft = UncoveredChapterMigratedSectionSnapshotDraft(
                migration=migration,
                payload=migrated_section,
                source=source,
                amendment_id=amendment_id,
            )
            failure_reason = (
                uncovered_chapter_migrated_section_snapshot_failure_reason(draft)
            )
            if failure_reason is not None:
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_timeline_export_authority_unresolved_pathology(
                            source_statute=source.statute_id or amendment_id,
                            target_path=destination,
                            op_id=op_id,
                            reason_code=(
                                "chapter_membership_migration_snapshot_"
                                f"{failure_reason}"
                            ),
                            source_clause=source.raw_text,
                        )
                    )
                continue
            snapshot_lo = build_uncovered_chapter_migrated_section_snapshot_lo(draft)
            if base_ir is not None and source_pathologies_out is not None:
                omission_proof = (
                    prove_uncovered_chapter_migrated_section_snapshot_omissions(
                        snapshot=snapshot_lo,
                        migration=migration,
                        base_ir=base_ir,
                    )
                )
                if omission_proof is not None:
                    source_pathologies_out.append(
                        build_destructive_shape_loss_risk_pathology(
                            source_statute=source.statute_id or amendment_id,
                            target_unit_kind="section",
                            target_label=destination[-1][1],
                            recovery_kind=(
                                RecoveryKind.SECTION_SNAPSHOT_REPEAL_ABSENT_COMPLETE_REPLACEMENT_SUBSECTION
                            ),
                            live_sibling_count=len(
                                omission_proof.base_subsection_labels
                            ),
                            payload_sibling_count=len(
                                omission_proof.payload_subsection_labels
                            ),
                            omitted_sibling_labels=(
                                omission_proof.omitted_subsection_labels
                            ),
                        )
                    )
            lo_ops_out.append(snapshot_lo)
        logger.debug(
            "  [%s] %s %s/%s (path=%s)",
            amendment_id,
            log_label,
            part_label or "-",
            chapter_label,
            ch_tl_path,
        )


def run_apply_supplemental_recovery(
    request: ApplySupplementalRecoveryRequest,
    sinks: ApplySupplementalRecoverySinks,
) -> ApplySupplementalRecoveryResult:
    """Run uncovered-body, kumotaan, and chapter-move recovery after apply fold."""
    state = request.state
    executed_restructure_plan_ids = set(request.executed_restructure_plan_ids)
    lo_ops_out = sinks.lo_ops_out
    ops = request.ops

    if not ops and lo_ops_out is None:
        return ApplySupplementalRecoveryResult(
            state=state,
            executed_restructure_plan_ids=frozenset(executed_restructure_plan_ids),
        )

    uncov_src = _operation_source_for_uncovered_recovery(
        request,
        lo_ops_out=lo_ops_out,
    )
    uncov_allowed = not request.vts_ops_enrich_done and (
        request.strict_profile is None
        or request.strict_profile.allows_uncovered_body_recovery
    )

    if ops and uncov_allowed:
        new_chapter_refs = list(request.pre_real_chapter_refs)
        state, late_created_refs = _precreate_supplemental_chapters(
            request,
            state=state,
            findings_out=sinks.findings_out,
        )
        if late_created_refs is not None:
            new_chapter_refs = list(
                dict.fromkeys(
                    (*request.pre_real_chapter_refs, *late_created_refs)
                )
            )
            if lo_ops_out is not None and uncov_src is not None and new_chapter_refs:
                _emit_chapter_scaffold_ops(
                    state=state,
                    chapter_refs=new_chapter_refs,
                    op_id_prefix="uncov_chapter_create",
                    source=uncov_src,
                    amendment_id=request.amendment_id,
                    lo_ops_out=lo_ops_out,
                    source_pathologies_out=sinks.source_pathologies_out,
                    log_label="uncovered chapter LO INSERT",
                    chapter_membership_migrations=(
                        request.pre_chapter_membership_migrations
                    ),
                    base_ir=request.base_ir,
                )
            if (
                lo_ops_out is not None
                and uncov_src is not None
                and request.pre_pseudo_chapter_refs
            ):
                _emit_chapter_scaffold_ops(
                    state=state,
                    chapter_refs=request.pre_pseudo_chapter_refs,
                    op_id_prefix="pseudo_chapter_create",
                    source=uncov_src,
                    amendment_id=request.amendment_id,
                    lo_ops_out=lo_ops_out,
                    source_pathologies_out=sinks.source_pathologies_out,
                    log_label="pseudo-chapter LO INSERT",
                )

        new_chapter_labels = [ref.chapter_label for ref in new_chapter_refs]
        pre_pseudo_chapter_labels = [
            ref.chapter_label for ref in request.pre_pseudo_chapter_refs
        ]
        uncov_recovery = recover_uncovered_body_ops(
            UncoveredBodyRecoveryRequest(
                state=state,
                ctx=request.ctx,
                ops=ops,
                source_model=request.source_model,
                amendment_id=request.amendment_id,
                future_repeals=request.future_repeals,
                op_source=uncov_src,
                new_chapter_labels=set(new_chapter_labels)
                | set(pre_pseudo_chapter_labels),
                target_version_recovery_bindings=request.target_version_recovery_bindings,
            ),
            UncoveredBodyRecoverySinks(
                failed_ops_out=sinks.failed_ops_out,
                restructure_plans_out=sinks.restructure_plans_out,
                observations_out=sinks.observations_out,
                findings_out=sinks.findings_out,
            ),
        )
        uncov_rops = list(uncov_recovery.recovered_ops)
        if sinks.canonical_op_stages is not None and uncov_rops:
            # Recovery is a typed lowering lane, not an anonymous apply-side
            # mutation.  Publish its already-bound ResolvedOps into the same
            # canonical-op StageResult inventory used by ordinary compilation.
            # No findings are re-derived here: recovery observations/findings
            # remain on their existing channels, while this stage owns only the
            # emitted typed operation population.
            from lawvm.finland.compile_amendment import build_canonical_op_stage

            recovery_stage, _ = build_canonical_op_stage(uncov_rops, [])
            sinks.canonical_op_stages.append(recovery_stage)
        if sinks.observations_out is not None:
            sinks.observations_out.extend(
                dict[str, object](
                    audit.to_observation(source_statute=request.amendment_id)
                )
                for audit in uncov_recovery.candidate_audits
            )
        _append_compiled_group_ops(sinks.compiled_ops_out, uncov_rops)

        if sinks.restructure_plans_out:
            for plan in sinks.restructure_plans_out:
                if (
                    plan.amendment_id == request.amendment_id
                    and plan.has_unexecuted_ops
                    and plan.amendment_id not in executed_restructure_plan_ids
                ):
                    restructure_result = _execute_restructure_plan_with_evidence(
                        _ExecuteRestructurePlanRequest(
                            state=state,
                            plan=plan,
                            amendment_id=request.amendment_id,
                            source_title=request.source_title,
                            amendment_issue_date=request.amendment_issue_date,
                            amendment_effective_date=request.amendment_effective_date,
                            migration_ledger=request.migration_ledger,
                            log_label="restructure_plan",
                            source_model=request.source_model,
                        ),
                        _ExecuteRestructurePlanSinks(
                            lo_ops_out=lo_ops_out,
                            findings_out=sinks.findings_out,
                        ),
                    )
                    state = restructure_result.state
                    if restructure_result.executed:
                        executed_restructure_plan_ids.add(plan.amendment_id)

        replaced_labels: list[str] = []
        inserted_labels: list[str] = []
        for rop in uncov_rops:
            state_before = state
            _mutation_cursor = (
                len(sinks.mutation_events_out)
                if sinks.mutation_events_out is not None
                else 0
            )
            apply_result = apply_resolved_op_with_audit(
                ApplyResolvedOpRequest(
                    state=state,
                    ctx=request.ctx,
                    rop=rop,
                    amendment_id=request.amendment_id,
                    replay_mode=request.replay_mode,
                    migration_ledger=request.migration_ledger,
                    strict_profile=request.strict_profile,
                    error_prefix="uncovered rop",
                    force_apply_pass=True,
                    replay_history_ops=request.replay_history_ops,
                ),
                ApplyResolvedOpSinks(
                    write_receipts_out=(
                        sinks.write_receipts_out
                        if sinks.write_receipts_out is not None
                        else []
                    ),
                    write_audits_out=(
                        sinks.write_audits_out
                        if sinks.write_audits_out is not None
                        else []
                    ),
                    lo_ops_out=lo_ops_out,
                    failed_ops_out=sinks.failed_ops_out,
                    source_pathologies_out=sinks.source_pathologies_out,
                    mutation_events_out=sinks.mutation_events_out,
                    findings_out=sinks.findings_out,
                    observed_touch_results_out=sinks.observed_touch_results_out,
                ),
            )
            member_evidence: AppliedGroupMemberEvidence | None = None
            if sinks.group_member_evidence_out is not None:
                if type(sinks.group_member_evidence_out) is not list:
                    raise TypeError(
                        "group_member_evidence_out must be exactly list"
                    )
                landed = apply_result.landed_evidence
                source_rop = rop
                normalized_rop = project_source_semantic_resolved_op(
                    source_rop
                )
                full_tree_before = (
                    landed.full_tree_before
                    if landed is not None
                    else (
                        state_before.ir
                        if apply_result.disposition == "NO_APPLY_PASS"
                        else None
                    )
                )
                full_tree_after = (
                    landed.full_tree_after
                    if landed is not None
                    else (
                        apply_result.state.ir
                        if apply_result.disposition == "NO_APPLY_PASS"
                        else None
                    )
                )
                member_evidence = AppliedGroupMemberEvidence(
                        rop=normalized_rop,
                        source_rop=source_rop,
                        disposition=apply_result.disposition,
                        write_receipt=(
                            landed.receipt if landed is not None else None
                        ),
                        write_audit=landed.audit if landed is not None else None,
                        boundary_account=(
                            landed.boundary_account
                            if landed is not None
                            else FiMutationBoundaryAccount(
                                FiMutationBoundaryDisposition.CLEAR
                            )
                        ),
                        path_states=(
                            landed.path_states if landed is not None else ()
                        ),
                        exact_target_state=(
                            landed.exact_target_state
                            if landed is not None
                            else None
                        ),
                        migration_events=apply_result.migration_events,
                        mutation_events=(
                            tuple(
                                sinks.mutation_events_out[_mutation_cursor:]
                            )
                            if sinks.mutation_events_out is not None
                            else None
                        ),
                        apply_sequence=len(sinks.group_member_evidence_out) + 1,
                        process_before_revision=state_before.revision,
                        process_after_revision=apply_result.state.revision,
                        full_tree_before=full_tree_before,
                        full_tree_after=full_tree_after,
                        expired_temporary_section_insert_proof=(
                            landed.expired_temporary_section_insert_proof
                            if landed is not None
                            else None
                        ),
                        expired_temporary_section_history_frame=(
                            tuple(request.replay_history_ops or ())
                            if landed is not None
                            and landed.expired_temporary_section_insert_proof
                            is not None
                            else None
                        ),
                        expired_temporary_section_base_frame=(
                            request.base_ir
                            if landed is not None
                            and landed.expired_temporary_section_insert_proof
                            is not None
                            else None
                        ),
                        expired_temporary_section_migration_frame=(
                            tuple(request.migration_ledger.events)
                            if landed is not None
                            and landed.expired_temporary_section_insert_proof
                            is not None
                            and request.migration_ledger is not None
                            else (
                                ()
                                if landed is not None
                                and landed.expired_temporary_section_insert_proof
                                is not None
                                else None
                            )
                        ),
                        expired_temporary_section_temporal_events_frame=(
                            landed.expired_temporary_section_temporal_events_frame
                            if landed is not None
                            else None
                        ),
                        expired_temporary_section_temporal_selection_account=(
                            landed.expired_temporary_section_temporal_selection_account
                            if landed is not None
                            else None
                        ),
                )
                sinks.group_member_evidence_out.append(member_evidence)
            state = apply_result.state
            if sinks.observations_out is not None:
                sinks.observations_out.append(
                    dict[str, object](apply_result.audit.to_observation())
                )
            if apply_result.disposition == "APPLY_FAILED":
                continue
            snapshot_start = (
                len(lo_ops_out) if lo_ops_out is not None else 0
            )
            if lo_ops_out is not None:
                snapshot_group = rop.resolved_group_key_view
                scoped_commencement = request.source_model.scoped_commencement_effective_overrides(
                    request.amendment_id,
                )
                if not emit_granular_subsection_timeline_ops(
                    state,
                    [rop],
                    lo_ops_out,
                    request.amendment_id,
                    request.source_title,
                    request.amendment_issue_date,
                    request.amendment_effective_date,
                    source_pathologies_out=sinks.source_pathologies_out,
                    scoped_commencement=scoped_commencement,
                ):
                    _emit_section_snapshot(
                        state,
                        snapshot_group.unit_kind,
                        snapshot_group.target_norm,
                        snapshot_group.target_chapter,
                        snapshot_group.target_part,
                        [rop],
                        lo_ops_out,
                        request.amendment_id,
                        request.source_title,
                        request.amendment_issue_date,
                        request.amendment_effective_date,
                        base_ir=request.base_ir,
                        migration_ledger=request.migration_ledger,
                        standalone_section_targets=request.standalone_section_targets,
                        source_pathologies_out=sinks.source_pathologies_out,
                        # Preserve the LawVM-owned capture list so the
                        # snapshot index remains incremental.  This helper
                        # only reads the history; copying it to a plain list
                        # would force an O(N) rebuild for every recovered op.
                        replay_history_ops=(
                            request.replay_history_ops
                            if isinstance(
                                request.replay_history_ops,
                                ReplayLegalOperationCaptureList,
                            )
                            else (
                                list(request.replay_history_ops)
                                if request.replay_history_ops is not None
                                else None
                            )
                        ),
                    )
            if member_evidence is not None and lo_ops_out is not None:
                member_template = member_evidence.rop.op.lo
                member_path = (
                    member_evidence.exact_target_state.path
                    if member_evidence.exact_target_state is not None
                    else None
                )
                for index in range(snapshot_start, len(lo_ops_out)):
                    row = lo_ops_out[index]
                    if (
                        member_template is not None
                        and member_path is not None
                        and row.target.path == member_path
                        and row.action is StructuralAction.REPLACE
                    ):
                        lo_ops_out[index] = dc_replace(
                            member_template,
                            op_id=row.op_id,
                            sequence=member_evidence.apply_sequence,
                            action=row.action,
                            target=row.target,
                            payload=row.payload,
                            anchor=row.anchor,
                            destination=row.destination,
                            snapshot_ownership=row.snapshot_ownership,
                        )
                    else:
                        lo_ops_out[index] = dc_replace(
                            row,
                            sequence=member_evidence.apply_sequence,
                        )
            if (
                member_evidence is not None
                and sinks.member_emission_captures_out is not None
                and lo_ops_out is not None
            ):
                emit_uncovered_section_replace_member_captures(
                    (member_evidence,),
                    lo_ops_out,
                    sinks.member_emission_captures_out,
                    scoped_commencement=request.source_model.scoped_commencement_effective_overrides(
                        request.amendment_id,
                    ),
                )
            if rop.is_replace_action:
                replaced_labels.append(rop.target_norm)
            else:
                inserted_labels.append(rop.target_norm)
        if replaced_labels:
            _replay_print(
                f"  [{request.amendment_id}] uncovered section replaces: {replaced_labels}"
            )
        if inserted_labels:
            _replay_print(
                f"  [{request.amendment_id}] uncovered section inserts: {inserted_labels}"
            )
    elif ops and not request.vts_ops_enrich_done and not uncov_allowed:
        finding = _strict_rejected_uncovered_body_finding(
            source_statute=request.amendment_id,
            stage="apply",
        )
        if sinks.findings_out is not None:
            sinks.findings_out.append(finding)

    if uncov_allowed or request.vts_ops_enrich_done:
        kumotaan_recovery = _apply_uncovered_kumotaan_typed(
            KumotaanRecoveryRequest(
                state=state,
                ctx=request.ctx,
                ops=ops,
                johto=request.johto,
                amendment_id=request.amendment_id,
                op_source=uncov_src,
                primary_timeline_ownership=(
                    request.primary_timeline_ownership
                ),
                strict_profile=request.strict_profile,
                replay_history_ops=request.replay_history_ops,
            ),
            KumotaanRecoverySinks(
                lo_ops_out=lo_ops_out,
                findings_out=sinks.findings_out,
                source_pathologies_out=sinks.source_pathologies_out,
            ),
        )
        state = kumotaan_recovery.state

    if lo_ops_out is not None and uncov_src is not None and request.ch_to_part_before:
        pp_after = _tops.find_provisions_parent(state.ir)
        pp_after_node = _tops.resolve(state.ir, pp_after) if pp_after else state.ir
        if pp_after_node is not None:
            parts_after: set[str] = {
                part.label
                for part in pp_after_node.children
                if part.kind is IRNodeKind.PART and part.label
            }
            for part_node in pp_after_node.children:
                if part_node.kind is not IRNodeKind.PART or not part_node.label:
                    continue
                for chapter_node in part_node.children:
                    if (
                        chapter_node.kind is not IRNodeKind.CHAPTER
                        or not chapter_node.label
                    ):
                        continue
                    old_part = request.ch_to_part_before.get(chapter_node.label)
                    if old_part is None or old_part == part_node.label:
                        continue
                    if part_node.label in request.parts_before:
                        continue
                    if old_part not in parts_after:
                        continue
                    # Same chapter label under a different part is common when a
                    # genuinely new part is inserted (e.g. 1929/234 part V
                    # rebirth). Only emit part-move timeline LOs when the
                    # chapter no longer lives under its pre-amendment part —
                    # otherwise we silently repeal unrelated legal state.
                    old_part_path = _tops.find(state.ir, "part", old_part)
                    if old_part_path is not None:
                        old_part_node = _tops.resolve(state.ir, old_part_path)
                        if old_part_node is not None:
                            old_ch_local = _tops.find(
                                old_part_node,
                                "chapter",
                                chapter_node.label,
                            )
                            if old_ch_local is not None:
                                if sinks.findings_out is not None:
                                    sinks.findings_out.append(
                                        _chapter_part_move_label_reuse_guard_finding(
                                            source_statute=request.amendment_id,
                                            chapter_label=chapter_node.label,
                                            old_part_label=old_part,
                                            new_part_label=part_node.label,
                                        )
                                    )
                                continue
                    part_move_ops = _build_chapter_part_move_timeline_ops(
                        _ChapterPartMoveTimelineRequest(
                            amendment_id=request.amendment_id,
                            chapter_label=chapter_node.label,
                            old_part_label=old_part,
                            new_part_label=part_node.label,
                            payload=chapter_node,
                            source=uncov_src,
                        )
                    )
                    lo_ops_out.append(part_move_ops.repeal)
                    lo_ops_out.append(part_move_ops.insert)
                    logger.debug(
                        "  [%s] chapter part-move LO: ch:%s part:%s -> part:%s",
                        request.amendment_id,
                        chapter_node.label,
                        old_part,
                        part_node.label,
                    )

    return ApplySupplementalRecoveryResult(
        state=state,
        executed_restructure_plan_ids=frozenset(executed_restructure_plan_ids),
    )
