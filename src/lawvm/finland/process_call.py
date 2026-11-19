"""Typed resolution for one Finland amendment-processing call."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from collections.abc import Callable, Iterable

if TYPE_CHECKING:
    from lawvm.finland.process_frontend_normalization import FrontendNormalizationCapture
    from lawvm.finland.subsection_context_account import SparseReplacementReplayPrefix
    from lawvm.finland.checked_transition_history_ingress import FinlandParentSourcePlanSlot
    from lawvm.core.source_read_result import SourceReadResult
    from lawvm.core.promotion_chain_carriers.commitments import (
        TransitionContextDescriptorV2,
    )
    from lawvm.core.promotion_chain_carriers.transition_account_validation import (
        TransitionSelectionCoordinates,
    )
    from lawvm.finland.fi_dry_run_admission_assessment import (
        FiAuthorizationAssessmentResult,
        FiPromotionAssessmentPolicy,
    )
    from lawvm.core.stage_result import StageResult
    from lawvm.finland.ops import ResolvedOp
    from lawvm.finland.source_group_binding import FiSourceGroupBinding
    from lawvm.finland.ordinary_candidate_population import (
        FiOrdinaryCandidateDossierResult,
    )
    from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
        OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0,
        SourceGroupBindingUnavailable,
    )
    from lawvm.finland.process_acquisition import FiSourceWitnessProjection
    from lawvm.finland.fi_candidate_account import FiCandidateAccountResult
    from lawvm.finland.fi_candidate_qualification import (
        FiCandidatePopulationQualificationResult,
    )
    from lawvm.finland.fi_candidate_apply_join import (
        FiCandidateApplyJoinResult,
    )
    from lawvm.finland.fi_dry_run_shadow import (
        FiDryRunTransitionVerificationResult,
        FiPromotionDossierProjectionResult,
    )
    from lawvm.finland.fi_local_execution_admission import (
        FiLocalAdmissionResult,
        FiLocalCommitResult,
        FiLocalNamespaceHeadOwner,
        FiMainFoldPublicationResult,
    )
    from lawvm.finland.fi_closed_label_account import (
        FiClosedLabelAccountResult,
        FiClosedLabelAttestation,
        FiLabelAttestationVerificationResult,
        FiLabelTrustPolicy,
    )
    from lawvm.finland.fi_machine_cue_account import FiCueAccountResult
    from lawvm.finland.fi_substitutions_occurrence import FiOccurrenceResult
    from lawvm.finland.promotion_apply_occurrence import (
        FiPromotionApplyOccurrence,
        FiPromotionApplyTerminalResidual,
    )
    from lawvm.finland.ordinary_apply_subject_crosswalk import (
        FiOrdinaryApplySubjectCrosswalkRejection,
    )
    from lawvm.finland.fi_creation_population import FiCreationApplyObservation
    from lawvm.finland.fi_creation_population import FiCreationCanonicalMember
    from lawvm.finland.amendment_source_unit.selected_unit_partition import (
        FinlandSourcePartitionResult,
    )
    from lawvm.finland.compiler_source_selection.admit_staged_input import (
        StagedCompilerSourceAdmission,
    )
    from lawvm.finland.source_compilation_plan.handoff_bundle import (
        FinlandSelectedFamilyProcessHandoffBundle,
    )
    from lawvm.finland.source_compilation_plan.shadow_observation import (
        FinlandAmendmentVerticalShadowObservation,
    )
    from lawvm.finland.compiler_source_selection.process_handoff import (
        SelectedCompilationAttemptBinding,
    )
    from lawvm.finland.compiler_source_selection.selected_compilation_account import (
        SelectedCompilerSourceCompilationAccount,
    )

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
    from lawvm.finland.amendment_member_effect import (
        FinlandAmendmentMemberEffectPopulation,
    )
    from lawvm.finland.phase_local_admission import (
        FinlandReplaceAttemptPopulation,
    )
    from lawvm.finland.structural_replace_transition import (
        FinlandStructuralReplaceTransitionPopulation,
    )
    from lawvm.finland.structural_replace_transition_consumer import (
        FinlandStructuralReplaceConsumerAccount,
    )
    from lawvm.finland.e2_shadow_history import FinlandE2ShadowHistory

@dataclass(frozen=True, slots=True)
class ResolvedProcessAmendmentCall:
    """Fully resolved ``process_muutoslaki`` call boundary."""

    amendment_id: str
    state: ReplayState
    ctx: StatuteContext
    replay_mode: Literal["official_consolidation", "legal_pit"]
    compiled_ops_out: list[dict[str, object]] | None
    lo_ops_out: list[LegalOperation] | None
    parent_id: str
    failed_ops_out: list[FailedOp] | None
    strict_profile: StrictProfile | None
    chapter_seed_skip: set[ChapterSeedSkipInput] | None
    corpus: CorpusStore | None
    future_repeals: set[RepealTargetRef] | None
    source_pathologies_out: list[SourcePathology] | None
    elaboration_observations_out: list[dict[str, object]] | None
    sparse_slot_bindings_out: list[dict[str, object]] | None
    sparse_leftovers_out: list[dict[str, object]] | None
    regex_recognition_coverage_out: list[RegexRecognitionCoverage] | None
    commencement_expiry_overrides_out: list[EffectLifecycleOverride] | None
    mutation_events_out: list[ApplyMutationEvent] | None
    mutation_invariant_reports_out: list[ApplyMutationInvariantReport] | None
    write_audits_out: list[ObservedWriteAudit] | None
    write_receipts_out: list[WriteReceipt] | None
    migration_events_out: list[MigrationEvent] | None
    temporal_events_out: list[TemporalEvent] | None
    prior_migration_events: Iterable[MigrationEvent] | None
    prior_temporal_events: tuple[TemporalEvent, ...]
    restructure_plans_out: list[StructuralTransformPlan] | None
    processed_amendment_titles: dict[str, str] | None
    selection_metadata: SourceMetadataSeed | None
    expression_source_pair: FinlandExpressionSourcePair | None
    expression_source_gap: FinlandExpressionSourceGap | None
    amendment_edge_kind: str
    # Private WAIST #6 carrier: the per-amendment canonical-op StageResult
    # population used by replay assembly; it is not a caller sink.
    canonical_op_stages: list["StageResult[list[ResolvedOp]]"] | None
    source_group_binding_results_out: list[
        "StageResult[tuple[FiSourceGroupBinding, ...]] | SourceGroupBindingUnavailable"
    ] | None
    ordinary_candidate_dossiers_out: list[
        "FiOrdinaryCandidateDossierResult | OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0"
    ] | None
    source_witness_projections_out: list["FiSourceWitnessProjection"] | None
    # Private returned-owner carrier for the exact staged source-read account.
    source_read_results_out: list["SourceReadResult"] | None
    draft_occurrence_scopes_out: list["FiOccurrenceResult"] | None
    draft_target_cue_accounts_out: list["FiCueAccountResult"] | None
    draft_candidate_accounts_out: list["FiCandidateAccountResult"] | None
    draft_label_trust_policy: "FiLabelTrustPolicy | None"
    draft_closed_label_attestation: "FiClosedLabelAttestation | None"
    draft_promotion_assessment_policy: "FiPromotionAssessmentPolicy | None"
    draft_transition_context: "TransitionContextDescriptorV2 | None"
    draft_transition_selection: "TransitionSelectionCoordinates | None"
    draft_local_namespace_owner: "FiLocalNamespaceHeadOwner | None"
    draft_closed_label_accounts_out: list["FiClosedLabelAccountResult"] | None
    draft_label_attestation_verifications_out: list["FiLabelAttestationVerificationResult"] | None
    draft_candidate_population_qualifications_out: list["FiCandidatePopulationQualificationResult"] | None
    draft_candidate_apply_joins_out: list["FiCandidateApplyJoinResult"] | None
    draft_repeated_shadows_out: list["FiDryRunTransitionVerificationResult"] | None
    promotion_dossier_projection_results_out: list["FiPromotionDossierProjectionResult"] | None
    draft_admitted_attempts_out: list["FiLocalAdmissionResult"] | None
    draft_local_transition_commits_out: list["FiLocalCommitResult"] | None
    draft_main_fold_publications_out: list["FiMainFoldPublicationResult"] | None
    draft_authorization_assessments_out: list["FiAuthorizationAssessmentResult"] | None
    promotion_apply_occurrences_out: list["FiPromotionApplyOccurrence"] | None
    ordinary_apply_subject_crosswalk_rejections_out: list["FiOrdinaryApplySubjectCrosswalkRejection"] | None
    promotion_apply_terminal_residuals_out: list["FiPromotionApplyTerminalResidual"] | None
    fi_creation_observations_out: list["FiCreationApplyObservation"] | None
    fi_creation_canonical_members_out: list["FiCreationCanonicalMember"] | None
    source_formula_occurrence_request: FinlandSourceFormulaOccurrenceRequest | None = None
    source_formula_occurrence_sink: _FinlandSourceFormulaOccurrenceSink | None = None
    parser_operation_partition_results_out: list["FinlandSourcePartitionResult"] | None = None
    normalization_capture_out: list[FrontendNormalizationCapture] | None = None
    member_effect_populations_out: list["FinlandAmendmentMemberEffectPopulation"] | None = None
    replace_attempt_populations_out: list["FinlandReplaceAttemptPopulation"] | None = None
    structural_replace_transition_populations_out: (
        list["FinlandStructuralReplaceTransitionPopulation"] | None
    ) = None
    structural_replace_consumer_accounts_out: (
        list["FinlandStructuralReplaceConsumerAccount"] | None
    ) = None
    e2_shadow_histories_out: list["FinlandE2ShadowHistory"] | None = None
    retain_history_composition_process_evidence: bool = False
    parent_source_slot: "FinlandParentSourcePlanSlot | None" = None
    capture_sparse_replay_prefix: "Callable[[], SparseReplacementReplayPrefix] | None" = None
    compiler_source_handoff: (
        "FinlandSelectedFamilyProcessHandoffBundle | StagedCompilerSourceAdmission | None"
    ) = None
    explicit_outside_selected_family_compatibility: bool = False
    # Mutable selected-attempt owner (length 0 unbound; length 1 when seeded).
    # The list object is the private returned-owner / attachment seam so the
    # frozen call can still receive a pre-resolve binding from the wrapper.
    selected_compilation_binding_out: list["SelectedCompilationAttemptBinding"] | None = None
    selected_compiler_source_compilation_accounts_out: (
        list["SelectedCompilerSourceCompilationAccount"] | None
    ) = None
    amendment_vertical_shadow_observations_out: (
        list["FinlandAmendmentVerticalShadowObservation"] | None
    ) = None


def resolve_process_amendment_call(
    request: ProcessAmendmentRequest,
    sinks: ProcessAmendmentSinks | None = None,
) -> ResolvedProcessAmendmentCall:
    """Project the public typed boundary into the internal runtime carrier."""
    sinks = sinks or ProcessAmendmentSinks()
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
        ("parser_operation_partition_results_out", sinks.parser_operation_partition_results_out),
        ("normalization_capture_out", sinks.normalization_capture_out),
        ("canonical_op_stages", sinks.canonical_op_stages),
        (
            "source_group_binding_results_out",
            sinks.source_group_binding_results_out,
        ),
        (
            "ordinary_candidate_dossiers_out",
            sinks.ordinary_candidate_dossiers_out,
        ),
        (
            "source_witness_projections_out",
            sinks.source_witness_projections_out,
        ),
        ("source_read_results_out", sinks.source_read_results_out),
        ("draft_occurrence_scopes_out", sinks.draft_occurrence_scopes_out),
        (
            "draft_target_cue_accounts_out",
            sinks.draft_target_cue_accounts_out,
        ),
        ("draft_candidate_accounts_out", sinks.draft_candidate_accounts_out),
        (
            "draft_closed_label_accounts_out",
            sinks.draft_closed_label_accounts_out,
        ),
        (
            "draft_label_attestation_verifications_out",
            sinks.draft_label_attestation_verifications_out,
        ),
        (
            "draft_candidate_population_qualifications_out",
            sinks.draft_candidate_population_qualifications_out,
        ),
        (
            "draft_candidate_apply_joins_out",
            sinks.draft_candidate_apply_joins_out,
        ),
        ("draft_repeated_shadows_out", sinks.draft_repeated_shadows_out),
        (
            "promotion_dossier_projection_results_out",
            sinks.promotion_dossier_projection_results_out,
        ),
        ("draft_admitted_attempts_out", sinks.draft_admitted_attempts_out),
        (
            "draft_local_transition_commits_out",
            sinks.draft_local_transition_commits_out,
        ),
        (
            "draft_main_fold_publications_out",
            sinks.draft_main_fold_publications_out,
        ),
        (
            "draft_authorization_assessments_out",
            sinks.draft_authorization_assessments_out,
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
            "replace_attempt_populations_out",
            sinks.replace_attempt_populations_out,
        ),
        (
            "structural_replace_transition_populations_out",
            sinks.structural_replace_transition_populations_out,
        ),
        (
            "structural_replace_consumer_accounts_out",
            sinks.structural_replace_consumer_accounts_out,
        ),
        (
            "e2_shadow_histories_out",
            sinks.e2_shadow_histories_out,
        ),
        (
            "selected_compiler_source_compilation_accounts_out",
            sinks.selected_compiler_source_compilation_accounts_out,
        ),
        (
            "amendment_vertical_shadow_observations_out",
            sinks.amendment_vertical_shadow_observations_out,
        ),
    )
    parser_partition_output = sinks.parser_operation_partition_results_out
    if parser_partition_output is not None:
        if type(parser_partition_output) is not list:
            raise TypeError("parser_operation_partition_results_out must be exactly list")
        if parser_partition_output:
            raise ValueError("FI_PARSER_OPERATION_PARTITION_SINK_NOT_EMPTY: one source process requires an empty result list")
        for sink_name, sink in (
            *other_sinks,
            ("source_formula_occurrence_results_out", sinks.source_formula_occurrence_results_out),
        ):
            if sink_name != "parser_operation_partition_results_out" and parser_partition_output is sink:
                raise ValueError(
                    f"FI_PARSER_OPERATION_PARTITION_SINK_ALIAS: result sink aliases {sink_name}"
                )
    source_formula_request = request.source_formula_occurrence_request
    if type(request.retain_history_composition_process_evidence) is not bool:
        raise TypeError(
            "retain_history_composition_process_evidence must be exactly bool"
        )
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
        parent_source_slot=request.parent_source_slot,
        capture_sparse_replay_prefix=request.capture_sparse_replay_prefix,
        canonical_op_stages=sinks.canonical_op_stages,
        source_group_binding_results_out=(
            sinks.source_group_binding_results_out
        ),
        ordinary_candidate_dossiers_out=sinks.ordinary_candidate_dossiers_out,
        source_witness_projections_out=sinks.source_witness_projections_out,
        source_read_results_out=sinks.source_read_results_out,
        draft_occurrence_scopes_out=sinks.draft_occurrence_scopes_out,
        draft_target_cue_accounts_out=sinks.draft_target_cue_accounts_out,
        draft_candidate_accounts_out=sinks.draft_candidate_accounts_out,
        draft_label_trust_policy=request.draft_label_trust_policy,
        draft_closed_label_attestation=request.draft_closed_label_attestation,
        draft_promotion_assessment_policy=(
            request.draft_promotion_assessment_policy
        ),
        draft_transition_context=request.draft_transition_context,
        draft_transition_selection=request.draft_transition_selection,
        draft_local_namespace_owner=request.draft_local_namespace_owner,
        draft_closed_label_accounts_out=sinks.draft_closed_label_accounts_out,
        draft_label_attestation_verifications_out=(
            sinks.draft_label_attestation_verifications_out
        ),
        draft_candidate_population_qualifications_out=(
            sinks.draft_candidate_population_qualifications_out
        ),
        draft_candidate_apply_joins_out=sinks.draft_candidate_apply_joins_out,
        draft_repeated_shadows_out=sinks.draft_repeated_shadows_out,
        promotion_dossier_projection_results_out=(
            sinks.promotion_dossier_projection_results_out
        ),
        draft_admitted_attempts_out=sinks.draft_admitted_attempts_out,
        draft_local_transition_commits_out=(
            sinks.draft_local_transition_commits_out
        ),
        draft_main_fold_publications_out=(
            sinks.draft_main_fold_publications_out
        ),
        draft_authorization_assessments_out=(
            sinks.draft_authorization_assessments_out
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
        parser_operation_partition_results_out=sinks.parser_operation_partition_results_out,
        normalization_capture_out=sinks.normalization_capture_out,
        member_effect_populations_out=sinks.member_effect_populations_out,
        replace_attempt_populations_out=sinks.replace_attempt_populations_out,
        structural_replace_transition_populations_out=(
            sinks.structural_replace_transition_populations_out
        ),
        structural_replace_consumer_accounts_out=(
            sinks.structural_replace_consumer_accounts_out
        ),
        e2_shadow_histories_out=sinks.e2_shadow_histories_out,
        retain_history_composition_process_evidence=(
            request.retain_history_composition_process_evidence
        ),
        compiler_source_handoff=request.compiler_source_handoff,
        explicit_outside_selected_family_compatibility=(
            request.explicit_outside_selected_family_compatibility
        ),
        selected_compilation_binding_out=(
            [] if request.compiler_source_handoff is not None else None
        ),
        selected_compiler_source_compilation_accounts_out=(
            sinks.selected_compiler_source_compilation_accounts_out
        ),
        amendment_vertical_shadow_observations_out=(
            sinks.amendment_vertical_shadow_observations_out
        ),
    )
