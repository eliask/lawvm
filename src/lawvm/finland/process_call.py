"""Typed resolution for one Finland amendment-processing call."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, Iterable, Literal, Optional, Set

if TYPE_CHECKING:
    from lawvm.core.source_read_result import SourceReadResult
    from lawvm.core.promotion_chain_carriers.commitments import (
        TransitionContextDescriptorV2,
    )
    from lawvm.core.promotion_chain_carriers.transition_account_validation import (
        TransitionSelectionCoordinates,
    )
    from lawvm.finland.pilot_authorization_assessment import (
        FiPilotAuthorizationAssessmentResult,
        FiPilotPromotionAssessmentPolicy,
    )
    from lawvm.core.stage_result import StageResult
    from lawvm.finland.ops import ResolvedOp
    from lawvm.finland.source_group_binding import FiSourceGroupBinding
    from lawvm.finland.ordinary_candidate_population import (
        FiOrdinaryCandidateDossierResult,
    )
    from lawvm.finland.fi_s2_member_account import FiS2MemberSlotScopeAccount
    from lawvm.finland.process_acquisition import FiSourceWitnessProjection
    from lawvm.finland.pilot_candidate_account import FiPilotCandidateAccountResult
    from lawvm.finland.pilot_candidate_population_qualification import (
        FiPilotCandidatePopulationQualificationResult,
    )
    from lawvm.finland.pilot_candidate_apply_join import (
        FiPilotCandidateApplyJoinResult,
    )
    from lawvm.finland.pilot_repeated_shadow import (
        FiPilotDryRunTransitionVerificationResult,
        FiPilotPromotionDossierProjectionResult,
    )
    from lawvm.finland.pilot_execution_admission import (
        FiPilotLocalAdmissionResult,
        FiPilotLocalCommitResult,
        FiPilotLocalNamespaceHeadOwner,
        FiPilotMainFoldPublicationResult,
    )
    from lawvm.finland.pilot_closed_label_account import (
        FiPilotClosedLabelAccountResult,
        FiPilotClosedLabelAttestation,
        FiPilotLabelAttestationVerificationResult,
        FiPilotLabelTrustPolicy,
    )
    from lawvm.finland.pilot_target_cue_account import FiPilotCueAccountResult
    from lawvm.finland.pilot_text_occurrence import FiPilotOccurrenceResult
    from lawvm.finland.promotion_apply_occurrence import (
        FiPromotionApplyOccurrence,
        FiPromotionApplyTerminalResidual,
    )
    from lawvm.finland.ordinary_apply_subject_crosswalk import (
        FiOrdinaryApplySubjectCrosswalkRejection,
    )
    from lawvm.finland.fi_creation_population import FiCreationApplyObservation
    from lawvm.finland.fi_creation_population import FiCreationCanonicalMember

from lawvm.corpus_store import CorpusStore
from lawvm.core.compile_result import SourcePathology, StrictProfile
from lawvm.core.ir import LegalOperation
from lawvm.core.mutation_accounting import MutationInvariantReport as ApplyMutationInvariantReport
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.provenance import MigrationEvent
from lawvm.core.temporal import TemporalEvent
from lawvm.core.regex_recognition_coverage import RegexRecognitionCoverage
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.chapter_seed_targets import ChapterSeedSkipInput
from lawvm.finland.effect_lifecycle_signals import EffectLifecycleOverride
from lawvm.finland.future_repeal import RepealTargetRef
from lawvm.finland.ops import FailedOp
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.restructure_plan import StructuralTransformPlan
from lawvm.finland.source_model import SourceMetadataSeed
from lawvm.finland.expression_lane import (
    FinlandExpressionSourceGap,
    FinlandExpressionSourcePair,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.source_formula_carriage import (
    FI_SOURCE_FORMULA_SINK_ALIAS,
    FinlandSourceFormulaOccurrenceRequest,
    _FinlandSourceFormulaOccurrenceSink,
    validate_finland_source_formula_occurrence_request,
)

if TYPE_CHECKING:
    from lawvm.finland.amendment_member_admission import FinlandMemberAdmissionAccount
    from lawvm.finland.amendment_member_apply import FinlandMemberApplyAccount
    from lawvm.finland.amendment_member_effect import (
        FinlandAmendmentMemberEffectPopulation,
    )
    from lawvm.finland.amendment_member_parity import (
        FinlandMemberParityAccount,
        FinlandSelectedFamilyCutoverAssessment,
    )


@dataclass(frozen=True, slots=True)
class ResolvedProcessAmendmentCall:
    """Fully resolved ``process_muutoslaki`` call boundary."""

    amendment_id: str
    state: ReplayState
    ctx: StatuteContext
    replay_mode: Literal["official_consolidation", "legal_pit"]
    compiled_ops_out: Optional[list[dict[str, object]]]
    lo_ops_out: Optional[list[LegalOperation]]
    parent_id: str
    failed_ops_out: Optional[list[FailedOp]]
    strict_profile: Optional[StrictProfile]
    chapter_seed_skip: Optional[Set[ChapterSeedSkipInput]]
    corpus: Optional[CorpusStore]
    future_repeals: Optional[Set[RepealTargetRef]]
    source_pathologies_out: Optional[list[SourcePathology]]
    elaboration_observations_out: Optional[list[Dict[str, object]]]
    sparse_slot_bindings_out: Optional[list[Dict[str, object]]]
    sparse_leftovers_out: Optional[list[Dict[str, object]]]
    regex_recognition_coverage_out: Optional[list[RegexRecognitionCoverage]]
    commencement_expiry_overrides_out: Optional[list[EffectLifecycleOverride]]
    mutation_events_out: Optional[list[ApplyMutationEvent]]
    mutation_invariant_reports_out: Optional[list[ApplyMutationInvariantReport]]
    write_audits_out: Optional[list[ObservedWriteAudit]]
    write_receipts_out: Optional[list[WriteReceipt]]
    migration_events_out: Optional[list[MigrationEvent]]
    temporal_events_out: Optional[list[TemporalEvent]]
    prior_migration_events: Optional[Iterable[MigrationEvent]]
    prior_temporal_events: tuple[TemporalEvent, ...]
    restructure_plans_out: Optional[list[StructuralTransformPlan]]
    processed_amendment_titles: Optional[Dict[str, str]]
    selection_metadata: Optional[SourceMetadataSeed]
    expression_source_pair: Optional["FinlandExpressionSourcePair"]
    expression_source_gap: Optional[FinlandExpressionSourceGap]
    amendment_edge_kind: str
    # Private WAIST #6 carrier: the per-amendment canonical-op StageResult
    # population used by replay assembly; it is not a caller sink.
    canonical_op_stages: Optional[
        list["StageResult[list[ResolvedOp]]"]
    ]
    source_group_binding_results_out: Optional[
        list["StageResult[tuple[FiSourceGroupBinding, ...]]"]
    ]
    ordinary_candidate_dossiers_out: Optional[
        list["FiOrdinaryCandidateDossierResult"]
    ]
    fi_s2_member_accounts_out: Optional[list["FiS2MemberSlotScopeAccount"]]
    source_witness_projections_out: Optional[
        list["FiSourceWitnessProjection"]
    ]
    # Private returned-owner carrier for the exact staged source-read account.
    source_read_results_out: Optional[list["SourceReadResult"]]
    pilot_occurrence_scopes_out: Optional[list["FiPilotOccurrenceResult"]]
    pilot_target_cue_accounts_out: Optional[list["FiPilotCueAccountResult"]]
    pilot_candidate_accounts_out: Optional[list["FiPilotCandidateAccountResult"]]
    pilot_label_trust_policy: Optional["FiPilotLabelTrustPolicy"]
    pilot_closed_label_attestation: Optional["FiPilotClosedLabelAttestation"]
    pilot_promotion_assessment_policy: Optional[
        "FiPilotPromotionAssessmentPolicy"
    ]
    pilot_transition_context: Optional["TransitionContextDescriptorV2"]
    pilot_transition_selection: Optional["TransitionSelectionCoordinates"]
    pilot_local_namespace_owner: Optional["FiPilotLocalNamespaceHeadOwner"]
    pilot_closed_label_accounts_out: Optional[
        list["FiPilotClosedLabelAccountResult"]
    ]
    pilot_label_attestation_verifications_out: Optional[
        list["FiPilotLabelAttestationVerificationResult"]
    ]
    pilot_candidate_population_qualifications_out: Optional[
        list["FiPilotCandidatePopulationQualificationResult"]
    ]
    pilot_candidate_apply_joins_out: Optional[
        list["FiPilotCandidateApplyJoinResult"]
    ]
    pilot_repeated_shadows_out: Optional[
        list["FiPilotDryRunTransitionVerificationResult"]
    ]
    promotion_dossier_projection_results_out: Optional[
        list["FiPilotPromotionDossierProjectionResult"]
    ]
    pilot_admitted_attempts_out: Optional[list["FiPilotLocalAdmissionResult"]]
    pilot_local_transition_commits_out: Optional[
        list["FiPilotLocalCommitResult"]
    ]
    pilot_main_fold_publications_out: Optional[
        list["FiPilotMainFoldPublicationResult"]
    ]
    pilot_authorization_assessments_out: Optional[
        list["FiPilotAuthorizationAssessmentResult"]
    ]
    promotion_apply_occurrences_out: Optional[
        list["FiPromotionApplyOccurrence"]
    ]
    ordinary_apply_subject_crosswalk_rejections_out: Optional[
        list["FiOrdinaryApplySubjectCrosswalkRejection"]
    ]
    promotion_apply_terminal_residuals_out: Optional[
        list["FiPromotionApplyTerminalResidual"]
    ]
    fi_creation_observations_out: Optional[list["FiCreationApplyObservation"]]
    fi_creation_canonical_members_out: Optional[list["FiCreationCanonicalMember"]]
    source_formula_occurrence_request: Optional[
        "FinlandSourceFormulaOccurrenceRequest"
    ] = None
    source_formula_occurrence_sink: Optional[
        "_FinlandSourceFormulaOccurrenceSink"
    ] = None
    member_effect_populations_out: Optional[
        list["FinlandAmendmentMemberEffectPopulation"]
    ] = None
    member_admission_accounts_out: Optional[
        list["FinlandMemberAdmissionAccount"]
    ] = None
    member_apply_accounts_out: Optional[list["FinlandMemberApplyAccount"]] = None
    member_parity_accounts_out: Optional[list["FinlandMemberParityAccount"]] = None
    selected_family_cutover_accounts_out: Optional[
        list["FinlandSelectedFamilyCutoverAssessment"]
    ] = None


def resolve_process_amendment_call(
    request: ProcessAmendmentRequest,
    sinks: Optional[ProcessAmendmentSinks] = None,
) -> ResolvedProcessAmendmentCall:
    """Project the public typed boundary into the internal runtime carrier."""
    sinks = sinks or ProcessAmendmentSinks()
    source_formula_request = request.source_formula_occurrence_request
    source_formula_sink: _FinlandSourceFormulaOccurrenceSink | None = None
    if source_formula_request is not None:
        validate_finland_source_formula_occurrence_request(source_formula_request)
        if sinks.source_formula_occurrence_results_out is None:
            raise ValueError(
                "FI_SOURCE_FORMULA_SINK_REQUIRED: explicit source formula "
                "carriage requires its typed result sink"
            )
        if type(sinks.source_formula_occurrence_results_out) is not list:
            raise TypeError(
                "source_formula_occurrence_results_out must be exactly list"
            )
        source_formula_output = sinks.source_formula_occurrence_results_out
        other_sinks = (
            ("compiled_ops_out", sinks.compiled_ops_out),
            ("lo_ops_out", sinks.lo_ops_out),
            ("failed_ops_out", sinks.failed_ops_out),
            ("source_pathologies_out", sinks.source_pathologies_out),
            (
                "elaboration_observations_out",
                sinks.elaboration_observations_out,
            ),
            ("sparse_slot_bindings_out", sinks.sparse_slot_bindings_out),
            ("sparse_leftovers_out", sinks.sparse_leftovers_out),
            (
                "regex_recognition_coverage_out",
                sinks.regex_recognition_coverage_out,
            ),
            (
                "commencement_expiry_overrides_out",
                sinks.commencement_expiry_overrides_out,
            ),
            ("mutation_events_out", sinks.mutation_events_out),
            (
                "mutation_invariant_reports_out",
                sinks.mutation_invariant_reports_out,
            ),
            ("write_audits_out", sinks.write_audits_out),
            ("write_receipts_out", sinks.write_receipts_out),
            ("migration_events_out", sinks.migration_events_out),
            ("temporal_events_out", sinks.temporal_events_out),
            ("restructure_plans_out", sinks.restructure_plans_out),
            ("canonical_op_stages", sinks.canonical_op_stages),
            (
                "source_group_binding_results_out",
                sinks.source_group_binding_results_out,
            ),
            (
                "ordinary_candidate_dossiers_out",
                sinks.ordinary_candidate_dossiers_out,
            ),
            ("fi_s2_member_accounts_out", sinks.fi_s2_member_accounts_out),
            (
                "source_witness_projections_out",
                sinks.source_witness_projections_out,
            ),
            ("source_read_results_out", sinks.source_read_results_out),
            ("pilot_occurrence_scopes_out", sinks.pilot_occurrence_scopes_out),
            (
                "pilot_target_cue_accounts_out",
                sinks.pilot_target_cue_accounts_out,
            ),
            ("pilot_candidate_accounts_out", sinks.pilot_candidate_accounts_out),
            (
                "pilot_closed_label_accounts_out",
                sinks.pilot_closed_label_accounts_out,
            ),
            (
                "pilot_label_attestation_verifications_out",
                sinks.pilot_label_attestation_verifications_out,
            ),
            (
                "pilot_candidate_population_qualifications_out",
                sinks.pilot_candidate_population_qualifications_out,
            ),
            (
                "pilot_candidate_apply_joins_out",
                sinks.pilot_candidate_apply_joins_out,
            ),
            ("pilot_repeated_shadows_out", sinks.pilot_repeated_shadows_out),
            (
                "promotion_dossier_projection_results_out",
                sinks.promotion_dossier_projection_results_out,
            ),
            ("pilot_admitted_attempts_out", sinks.pilot_admitted_attempts_out),
            (
                "pilot_local_transition_commits_out",
                sinks.pilot_local_transition_commits_out,
            ),
            (
                "pilot_main_fold_publications_out",
                sinks.pilot_main_fold_publications_out,
            ),
            (
                "pilot_authorization_assessments_out",
                sinks.pilot_authorization_assessments_out,
            ),
            (
                "promotion_apply_occurrences_out",
                sinks.promotion_apply_occurrences_out,
            ),
            (
                "ordinary_apply_subject_crosswalk_rejections_out",
                sinks.ordinary_apply_subject_crosswalk_rejections_out,
            ),
            (
                "promotion_apply_terminal_residuals_out",
                sinks.promotion_apply_terminal_residuals_out,
            ),
            ("fi_creation_observations_out", sinks.fi_creation_observations_out),
            (
                "fi_creation_canonical_members_out",
                sinks.fi_creation_canonical_members_out,
            ),
            (
                "member_effect_populations_out",
                sinks.member_effect_populations_out,
            ),
            (
                "member_admission_accounts_out",
                sinks.member_admission_accounts_out,
            ),
            (
                "member_apply_accounts_out",
                sinks.member_apply_accounts_out,
            ),
            (
                "member_parity_accounts_out",
                sinks.member_parity_accounts_out,
            ),
            (
                "selected_family_cutover_accounts_out",
                sinks.selected_family_cutover_accounts_out,
            ),
        )
        for sink_name, sink in other_sinks:
            if sink is source_formula_output:
                raise ValueError(
                    f"{FI_SOURCE_FORMULA_SINK_ALIAS}: source formula result "
                    f"sink aliases {sink_name}"
                )
        source_formula_sink = _FinlandSourceFormulaOccurrenceSink(
            source_formula_output
        )
        source_formula_sink.seed(source_formula_request)
    if request.expression_source_pair is not None and request.expression_source_gap is not None:
        raise ValueError(
            "FI_EXPRESSION_SOURCE_PAIR_GAP_CONFLICT: an amendment may carry "
            "either an exact paired source or an operation-only source gap, not both"
        )

    return ResolvedProcessAmendmentCall(
        amendment_id=request.amendment_id,
        state=request.state,
        ctx=request.ctx,
        replay_mode=request.replay_mode,
        compiled_ops_out=sinks.compiled_ops_out,
        lo_ops_out=sinks.lo_ops_out,
        parent_id=request.parent_id,
        failed_ops_out=sinks.failed_ops_out,
        strict_profile=request.strict_profile,
        chapter_seed_skip=request.chapter_seed_skip,
        corpus=request.corpus,
        future_repeals=request.future_repeals,
        source_pathologies_out=sinks.source_pathologies_out,
        elaboration_observations_out=sinks.elaboration_observations_out,
        sparse_slot_bindings_out=sinks.sparse_slot_bindings_out,
        sparse_leftovers_out=sinks.sparse_leftovers_out,
        regex_recognition_coverage_out=sinks.regex_recognition_coverage_out,
        commencement_expiry_overrides_out=sinks.commencement_expiry_overrides_out,
        mutation_events_out=sinks.mutation_events_out,
        mutation_invariant_reports_out=sinks.mutation_invariant_reports_out,
        write_audits_out=sinks.write_audits_out,
        write_receipts_out=sinks.write_receipts_out,
        migration_events_out=sinks.migration_events_out,
        temporal_events_out=sinks.temporal_events_out,
        prior_migration_events=request.prior_migration_events,
        prior_temporal_events=request.prior_temporal_events,
        restructure_plans_out=sinks.restructure_plans_out,
        processed_amendment_titles=request.processed_amendment_titles,
        selection_metadata=request.selection_metadata,
        expression_source_pair=request.expression_source_pair,
        expression_source_gap=request.expression_source_gap,
        amendment_edge_kind=request.amendment_edge_kind,
        canonical_op_stages=sinks.canonical_op_stages,
        source_group_binding_results_out=(
            sinks.source_group_binding_results_out
        ),
        ordinary_candidate_dossiers_out=sinks.ordinary_candidate_dossiers_out,
        fi_s2_member_accounts_out=sinks.fi_s2_member_accounts_out,
        source_witness_projections_out=sinks.source_witness_projections_out,
        source_read_results_out=sinks.source_read_results_out,
        pilot_occurrence_scopes_out=sinks.pilot_occurrence_scopes_out,
        pilot_target_cue_accounts_out=sinks.pilot_target_cue_accounts_out,
        pilot_candidate_accounts_out=sinks.pilot_candidate_accounts_out,
        pilot_label_trust_policy=request.pilot_label_trust_policy,
        pilot_closed_label_attestation=request.pilot_closed_label_attestation,
        pilot_promotion_assessment_policy=(
            request.pilot_promotion_assessment_policy
        ),
        pilot_transition_context=request.pilot_transition_context,
        pilot_transition_selection=request.pilot_transition_selection,
        pilot_local_namespace_owner=request.pilot_local_namespace_owner,
        pilot_closed_label_accounts_out=sinks.pilot_closed_label_accounts_out,
        pilot_label_attestation_verifications_out=(
            sinks.pilot_label_attestation_verifications_out
        ),
        pilot_candidate_population_qualifications_out=(
            sinks.pilot_candidate_population_qualifications_out
        ),
        pilot_candidate_apply_joins_out=sinks.pilot_candidate_apply_joins_out,
        pilot_repeated_shadows_out=sinks.pilot_repeated_shadows_out,
        promotion_dossier_projection_results_out=(
            sinks.promotion_dossier_projection_results_out
        ),
        pilot_admitted_attempts_out=sinks.pilot_admitted_attempts_out,
        pilot_local_transition_commits_out=(
            sinks.pilot_local_transition_commits_out
        ),
        pilot_main_fold_publications_out=(
            sinks.pilot_main_fold_publications_out
        ),
        pilot_authorization_assessments_out=(
            sinks.pilot_authorization_assessments_out
        ),
        promotion_apply_occurrences_out=sinks.promotion_apply_occurrences_out,
        ordinary_apply_subject_crosswalk_rejections_out=(
            sinks.ordinary_apply_subject_crosswalk_rejections_out
        ),
        promotion_apply_terminal_residuals_out=(
            sinks.promotion_apply_terminal_residuals_out
        ),
        fi_creation_observations_out=sinks.fi_creation_observations_out,
        fi_creation_canonical_members_out=(
            sinks.fi_creation_canonical_members_out
        ),
        source_formula_occurrence_request=source_formula_request,
        source_formula_occurrence_sink=source_formula_sink,
        member_effect_populations_out=sinks.member_effect_populations_out,
        member_admission_accounts_out=sinks.member_admission_accounts_out,
        member_apply_accounts_out=sinks.member_apply_accounts_out,
        member_parity_accounts_out=sinks.member_parity_accounts_out,
        selected_family_cutover_accounts_out=(
            sinks.selected_family_cutover_accounts_out
        ),
    )
