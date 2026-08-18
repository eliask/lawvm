"""Typed boundary for applying one Finland amendment's resolved operations."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Dict, List, Literal, Optional, Set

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
    from lawvm.finland.pilot_authorization_assessment import (
        FiPilotAuthorizationAssessmentResult,
        FiPilotPromotionAssessmentPolicy,
    )
    from lawvm.finland.pilot_candidate_population_qualification import (
        FiPilotCandidatePopulationQualificationResult,
    )
    from lawvm.finland.pilot_execution_admission import (
        FiPilotLocalCommitResult,
        FiPilotLocalNamespaceHeadOwner,
        FiPilotMainFoldPublicationResult,
    )
    from lawvm.finland.ordinary_candidate_population import (
        FiOrdinaryCandidateDossier,
    )
    from lawvm.finland.fi_s2_member_account import (
        FiS2MemberSlotScopeAccount,
    )
    from lawvm.finland.promotion_apply_occurrence import (
        FiPromotionApplyOccurrence,
        FiPromotionApplyTerminalResidual,
    )
    from lawvm.finland.ordinary_apply_subject_crosswalk import (
        FiOrdinaryApplySubjectCrosswalkRejection,
    )
    from lawvm.finland.amendment_member_admission import FinlandMemberAdmissionAccount
    from lawvm.finland.amendment_member_effect import (
        FinlandAmendmentMemberEffectPopulation,
    )
    from lawvm.finland.fi_creation_population import FiCreationApplyObservation


@dataclass(frozen=True, slots=True)
class ApplyOpsRequest:
    """Semantic inputs for the resolved-op apply fold.

    Mutable diagnostics and replay artifacts belong in ``ApplyOpsSinks``.
    """

    state: ReplayState
    ctx: StatuteContext
    resolved: List[ResolvedOp]
    ops: List[AmendmentOp]
    source_model: AmendmentSourceModel
    johto: str
    amendment_id: str
    source_title: str
    amendment_issue_date: Optional[dt.date]
    amendment_effective_date: Optional[dt.date]
    amendment_expiry_date: Optional[dt.date]
    replay_mode: Literal["official_consolidation", "legal_pit"]
    strict_profile: Optional[StrictProfile]
    vts_ops_enrich_done: bool
    future_repeals: Optional[Set[RepealTargetRef]] = None
    source_pathologies: tuple[SourcePathology, ...] = ()
    replay_history_ops: Optional[List[LegalOperation]] = None
    # Canonical temporal authority prefix + current amendment events.  Apply
    # may use this only to bind evidence; executable timing remains owned by
    # the core temporal selector.
    temporal_events: tuple[TemporalEvent, ...] = ()
    temporal_target_statute: str = ""
    pilot_prewrite_required: bool = False
    pilot_candidate_population_qualification: Optional[
        "FiPilotCandidatePopulationQualificationResult"
    ] = None
    pilot_authorization_assessment: Optional[
        "FiPilotAuthorizationAssessmentResult"
    ] = None
    pilot_promotion_assessment_policy: Optional[
        "FiPilotPromotionAssessmentPolicy"
    ] = None
    pilot_transition_context: Optional["TransitionContextDescriptorV2"] = None
    pilot_transition_selection: Optional["TransitionSelectionCoordinates"] = None
    pilot_local_namespace_owner: Optional[
        "FiPilotLocalNamespaceHeadOwner"
    ] = None
    # Private process-owned A3 evidence used only to reconstruct an apply-local
    # A5 subject crosswalk. Callers cannot supply this carrier directly.
    ordinary_candidate_dossier: Optional["FiOrdinaryCandidateDossier"] = None
    # Private process-owned S2 denominator used only to reconstruct an
    # apply-local singleton evidence subject. It never selects or authorizes a
    # mutation; the live apply resolver still owns the binding.
    fi_s2_member_account: Optional["FiS2MemberSlotScopeAccount"] = None
    target_version_recovery_bindings: TargetVersionRecoveryBindingSet = field(
        default_factory=TargetVersionRecoveryBindingSet,
    )
    # When the selected expression payload is absent, supplemental recovery
    # must not mine Finnish source text for replacement bodies.
    expression_source_gap: Optional[FinlandExpressionSourceGap] = None
    selected_family_population: Optional[
        "FinlandAmendmentMemberEffectPopulation"
    ] = None
    selected_family_admission: Optional["FinlandMemberAdmissionAccount"] = None
    selected_family_unique_labels: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class ApplyOpsSinks:
    """Mutable evidence/artifact channels for the resolved-op apply fold.

    ``write_receipts_out`` and ``write_audits_out`` are NON-Optional: the apply
    fold always collects one conservation receipt + observed-write audit per
    landed write. A caller cannot drive the fold without supplying the receipt
    accumulator (it defaults to a fresh list), so no production path can mutate
    the legal-state tree and leave the write un-accounted.
    """

    write_receipts_out: List[WriteReceipt] = field(default_factory=list)
    write_audits_out: List[ObservedWriteAudit] = field(default_factory=list)
    compiled_ops_out: Optional[List[Dict[str, object]]] = None
    lo_ops_out: Optional[List[LegalOperation]] = None
    # Supplemental recovery mints typed ResolvedOps after the ordinary
    # canonical-op compile stage.  Carry them into that same evidence stream;
    # otherwise their apply audits become orphaned and the terminal account
    # cannot prove payload/target ownership.
    canonical_op_stages: Optional[
        List["StageResult[list[ResolvedOp]]"]
    ] = None
    failed_ops_out: Optional[List[FailedOp]] = None
    source_pathologies_out: Optional[List[SourcePathology]] = None
    mutation_events_out: Optional[List[ApplyMutationEvent]] = None
    migration_ledger: Optional[MigrationLedger] = None
    restructure_plans_out: Optional[List[StructuralTransformPlan]] = None
    observations_out: Optional[List[Dict[str, object]]] = None
    findings_out: Optional[List[Finding]] = None
    observed_touch_results_out: Optional[List[MutationAccountingResult]] = None
    primary_timeline_ownership_out: List[PrimaryTimelineOwnership] = field(
        default_factory=list
    )
    same_effective_target_partitions_out: List[
        "SameEffectiveTargetPartition"
    ] = field(default_factory=list)
    amendment_op_id_accounts_out: List[
        AmendmentOpIdPopulationAccount
    ] = field(default_factory=list)
    section_attempt_recorder: Optional[FiSectionResolverAttemptRecorder] = None
    pilot_prewrite_commit_results_out: Optional[
        List["FiPilotLocalCommitResult"]
    ] = None
    pilot_main_fold_publications_out: Optional[
        List["FiPilotMainFoldPublicationResult"]
    ] = None
    # Evidence-only member-bound terminal apply occurrences.  The apply
    # boundary already owns these records; carrying the caller's list through
    # the ordinary replay fold keeps D5 no-write observations joinable without
    # re-deriving them from receipts or rendered text.
    promotion_apply_occurrences_out: Optional[
        List["FiPromotionApplyOccurrence"]
    ] = None
    # A5 crosswalk construction is an observation seam.  A rejected member is
    # retained here even though the ordinary legal write continues unchanged.
    ordinary_apply_subject_crosswalk_rejections_out: Optional[
        List["FiOrdinaryApplySubjectCrosswalkRejection"]
    ] = None
    # Rich occurrence projection failures are already typed at the resolved-op
    # seam. Keep the terminal residuals on the batch boundary instead of
    # letting the per-op default list discard them.
    promotion_apply_terminal_residuals_out: List[
        "FiPromotionApplyTerminalResidual"
    ] = field(default_factory=list)
    # FI-C0B compact creation observations emitted at the exact resolved-op
    # apply result boundary; observation-only and never replay input.
    fi_creation_observations_out: Optional[
        List["FiCreationApplyObservation"]
    ] = None
