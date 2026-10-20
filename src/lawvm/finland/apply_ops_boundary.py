"""Typed boundary for applying one Finland amendment's resolved operations."""

import datetime as dt
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from lawvm.core.compile_result import SourcePathology, StrictProfile
from lawvm.core.ir import LegalOperation
from lawvm.core.mutation_accounting import MutationAccountingResult
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.phase_result import Finding
from lawvm.core.temporal import TemporalEvent
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.apply_loop_state import (
    AmendmentOpIdPopulationAccount,
    AppliedGroupMemberEvidence,
    PrimaryTimelineOwnership,
)
from lawvm.finland.future_repeal import RepealTargetRef
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.ops import AmendmentOp, FailedOp, ResolvedOp
from lawvm.finland.apply_policy import FiSectionResolverAttemptRecorder
from lawvm.finland.restructure_plan import StructuralTransformPlan
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.expression_lane import FinlandExpressionSourceGap
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.target_version_recovery import TargetVersionRecoveryBindingSet

if TYPE_CHECKING:
    from lawvm.core.promotion_chain_carriers.transition_account_validation import (
        TransitionSelectionCoordinates,
    )
    from lawvm.core.promotion_chain_carriers.commitments import (
        TransitionContextDescriptorV2,
    )
    from lawvm.core.stage_result import StageResult
    from lawvm.finland.apply_group_replay import SameEffectiveTargetPartition
    from lawvm.finland.replay_history_emission import (
        FiAppliedMemberEmissionCapture,
    )
    from lawvm.finland.fi_dry_run_admission_assessment import (
        FiAuthorizationAssessmentResult,
        FiPromotionAssessmentPolicy,
    )
    from lawvm.finland.fi_candidate_qualification import (
        FiCandidatePopulationQualificationResult,
    )
    from lawvm.finland.fi_local_execution_admission import (
        FiLocalCommitResult,
        FiLocalNamespaceHeadOwner,
        FiMainFoldPublicationResult,
    )
    from lawvm.finland.ordinary_candidate_population import (
        FiOrdinaryCandidateDossier,
    )
    from lawvm.finland.fi_member_slot_scope_account import (
        FiMemberSlotScopeAccount,
    )
    from lawvm.finland.promotion_apply_occurrence import (
        FiPromotionApplyOccurrence,
        FiPromotionApplyTerminalResidual,
    )
    from lawvm.finland.ordinary_apply_subject_crosswalk import (
        FiOrdinaryApplySubjectCrosswalkRejection,
    )
    from lawvm.finland.fi_creation_population import FiCreationApplyObservation
    from lawvm.finland.subsection_context_account import (
        SubsectionReplaceCompileEvidenceBundle,
    )

@dataclass(frozen=True, slots=True)
class ApplyOpsRequest:
    """Semantic inputs for the resolved-op apply fold.

    Mutable diagnostics and replay artifacts belong in ``ApplyOpsSinks``.
    """

    state: ReplayState
    ctx: StatuteContext
    resolved: list[ResolvedOp]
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
    future_repeals: set[RepealTargetRef] | None = None
    source_pathologies: tuple[SourcePathology, ...] = ()
    replay_history_ops: list[LegalOperation] | None = None
    # Canonical temporal authority prefix + current amendment events.  Apply
    # may use this only to bind evidence; executable timing remains owned by
    # the core temporal selector.
    temporal_events: tuple[TemporalEvent, ...] = ()
    temporal_target_statute: str = ""
    draft_prewrite_required: bool = False
    draft_candidate_population_qualification: "FiCandidatePopulationQualificationResult | None" = None
    draft_authorization_assessment: "FiAuthorizationAssessmentResult | None" = None
    draft_promotion_assessment_policy: "FiPromotionAssessmentPolicy | None" = None
    draft_transition_context: "TransitionContextDescriptorV2 | None" = None
    draft_transition_selection: "TransitionSelectionCoordinates | None" = None
    draft_local_namespace_owner: "FiLocalNamespaceHeadOwner | None" = None
    # When ordinary apply is stripped of selected-family ops, main-fold
    # pre-write admission still binds the observer-selected singleton.
    draft_prewrite_resolved_op: ResolvedOp | None = None
    # Private process-owned A3 evidence used only to reconstruct an apply-local
    # A5 subject crosswalk. Callers cannot supply this carrier directly.
    ordinary_candidate_dossier: "FiOrdinaryCandidateDossier | None" = None
    # Private process-owned S2 denominator used only to reconstruct an
    # apply-local singleton evidence subject. It never selects or authorizes a
    # mutation; the live apply resolver still owns the binding.
    fi_member_slot_account: "FiMemberSlotScopeAccount | None" = None
    target_version_recovery_bindings: TargetVersionRecoveryBindingSet = field(
        default_factory=TargetVersionRecoveryBindingSet,
    )
    # When the selected expression payload is absent, supplemental recovery
    # must not mine Finnish source text for replacement bodies.
    expression_source_gap: FinlandExpressionSourceGap | None = None
    # Private process-owned preparation evidence from the main compile call.
    # Observation-only; never selects or authorizes a mutation.
    subsection_replace_compile_evidence: (
        "SubsectionReplaceCompileEvidenceBundle | None"
    ) = None
    # Sealed process anchors for the compile call that produced the bundle.
    # The attachment helper requires the supplied bundle to join these exact
    # objects/values; a substituted bundle with a fresh internal token cannot
    # forge the sealed process call.
    subsection_replace_sealed_process_call_token: object | None = None
    subsection_replace_sealed_compile_tree: object | None = None
    subsection_replace_sealed_compile_revision: int | None = None


@dataclass(frozen=True, slots=True)
class ApplyOpsSinks:
    """Mutable evidence/artifact channels for the resolved-op apply fold.

    ``write_receipts_out`` and ``write_audits_out`` are NON-Optional: the apply
    fold always collects one conservation receipt + observed-write audit per
    landed write. A caller cannot drive the fold without supplying the receipt
    accumulator (it defaults to a fresh list), so no production path can mutate
    the legal-state tree and leave the write un-accounted.
    """

    write_receipts_out: list[WriteReceipt] = field(default_factory=list)
    write_audits_out: list[ObservedWriteAudit] = field(default_factory=list)
    compiled_ops_out: list[dict[str, object]] | None = None
    lo_ops_out: list[LegalOperation] | None = None
    # Supplemental recovery mints typed ResolvedOps after the ordinary
    # canonical-op compile stage.  Carry them into that same evidence stream;
    # otherwise their apply audits become orphaned and the terminal account
    # cannot prove payload/target ownership.
    canonical_op_stages: list["StageResult[list[ResolvedOp]]"] | None = None
    failed_ops_out: list[FailedOp] | None = None
    source_pathologies_out: list[SourcePathology] | None = None
    mutation_events_out: list[ApplyMutationEvent] | None = None
    migration_ledger: MigrationLedger | None = None
    restructure_plans_out: list[StructuralTransformPlan] | None = None
    observations_out: list[dict[str, object]] | None = None
    findings_out: list[Finding] | None = None
    observed_touch_results_out: list[MutationAccountingResult] | None = None
    primary_timeline_ownership_out: list[PrimaryTimelineOwnership] = field(
        default_factory=list
    )
    same_effective_target_partitions_out: list[
        "SameEffectiveTargetPartition"
    ] = field(default_factory=list)
    amendment_op_id_accounts_out: list[
        AmendmentOpIdPopulationAccount
    ] = field(default_factory=list)
    # Optional internal transport for a composition run. The process owner
    # constructs this list and consumes the immutable records on return; an
    # external sink is never evidence or authority.
    group_member_evidence_out: list[AppliedGroupMemberEvidence] | None = None
    # Optional evidence-only capture from the actual landed timeline emitter.
    member_emission_captures_out: list[
        "FiAppliedMemberEmissionCapture"
    ] | None = None
    section_attempt_recorder: FiSectionResolverAttemptRecorder | None = None
    draft_prewrite_commit_results_out: list["FiLocalCommitResult"] | None = None
    draft_main_fold_publications_out: list["FiMainFoldPublicationResult"] | None = None
    # Evidence-only member-bound terminal apply occurrences.  The apply
    # boundary already owns these records; carrying the caller's list through
    # the ordinary replay fold keeps D5 no-write observations joinable without
    # re-deriving them from receipts or rendered text.
    promotion_apply_occurrences_out: list["FiPromotionApplyOccurrence"] | None = None
    # A5 crosswalk construction is an observation seam.  A rejected member is
    # retained here even though the ordinary legal write continues unchanged.
    ordinary_apply_subject_crosswalk_rejections_out: list["FiOrdinaryApplySubjectCrosswalkRejection"] | None = None
    # Rich occurrence projection failures are already typed at the resolved-op
    # seam. Keep the terminal residuals on the batch boundary instead of
    # letting the per-op default list discard them.
    promotion_apply_terminal_residuals_out: list[
        "FiPromotionApplyTerminalResidual"
    ] = field(default_factory=list)
    # FI-C0B compact creation observations emitted at the exact resolved-op
    # apply result boundary; observation-only and never replay input.
    fi_creation_observations_out: list["FiCreationApplyObservation"] | None = None
