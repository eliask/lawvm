"""Typed resolution for one Finland amendment-processing call."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from collections.abc import Iterable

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
    expression_source_pair: "FinlandExpressionSourcePair" | None
    expression_source_gap: FinlandExpressionSourceGap | None
    amendment_edge_kind: str
    # Private WAIST #6 carrier: the per-amendment canonical-op StageResult
    # population used by replay assembly; it is not a caller sink.
    canonical_op_stages: list["StageResult[list[ResolvedOp]]"] | None
    source_group_binding_results_out: list["StageResult[tuple[FiSourceGroupBinding, ...]]"] | None
    ordinary_candidate_dossiers_out: list["FiOrdinaryCandidateDossierResult"] | None
    fi_s2_member_accounts_out: list["FiS2MemberSlotScopeAccount"] | None
    source_witness_projections_out: list["FiSourceWitnessProjection"] | None
    # Private returned-owner carrier for the exact staged source-read account.
    source_read_results_out: list["SourceReadResult"] | None
    pilot_occurrence_scopes_out: list["FiPilotOccurrenceResult"] | None
    pilot_target_cue_accounts_out: list["FiPilotCueAccountResult"] | None
    pilot_candidate_accounts_out: list["FiPilotCandidateAccountResult"] | None
    pilot_label_trust_policy: "FiPilotLabelTrustPolicy" | None
    pilot_closed_label_attestation: "FiPilotClosedLabelAttestation" | None
    pilot_promotion_assessment_policy: "FiPilotPromotionAssessmentPolicy" | None
    pilot_transition_context: "TransitionContextDescriptorV2" | None
    pilot_transition_selection: "TransitionSelectionCoordinates" | None
    pilot_local_namespace_owner: "FiPilotLocalNamespaceHeadOwner" | None
    pilot_closed_label_accounts_out: list["FiPilotClosedLabelAccountResult"] | None
    pilot_label_attestation_verifications_out: list["FiPilotLabelAttestationVerificationResult"] | None
    pilot_candidate_population_qualifications_out: list["FiPilotCandidatePopulationQualificationResult"] | None
    pilot_candidate_apply_joins_out: list["FiPilotCandidateApplyJoinResult"] | None
    pilot_repeated_shadows_out: list["FiPilotDryRunTransitionVerificationResult"] | None
    promotion_dossier_projection_results_out: list["FiPilotPromotionDossierProjectionResult"] | None
    pilot_admitted_attempts_out: list["FiPilotLocalAdmissionResult"] | None
    pilot_local_transition_commits_out: list["FiPilotLocalCommitResult"] | None
    pilot_main_fold_publications_out: list["FiPilotMainFoldPublicationResult"] | None
    pilot_authorization_assessments_out: list["FiPilotAuthorizationAssessmentResult"] | None
    promotion_apply_occurrences_out: list["FiPromotionApplyOccurrence"] | None
    ordinary_apply_subject_crosswalk_rejections_out: list["FiOrdinaryApplySubjectCrosswalkRejection"] | None
    promotion_apply_terminal_residuals_out: list["FiPromotionApplyTerminalResidual"] | None
    fi_creation_observations_out: list["FiCreationApplyObservation"] | None
    fi_creation_canonical_members_out: list["FiCreationCanonicalMember"] | None
    source_formula_occurrence_request: "FinlandSourceFormulaOccurrenceRequest" | None = None
    source_formula_occurrence_sink: "_FinlandSourceFormulaOccurrenceSink" | None = None
    member_effect_populations_out: list["FinlandAmendmentMemberEffectPopulation"] | None = None
    member_admission_accounts_out: list["FinlandMemberAdmissionAccount"] | None = None
    member_apply_accounts_out: list["FinlandMemberApplyAccount"] | None = None
    member_parity_accounts_out: list["FinlandMemberParityAccount"] | None = None
    selected_family_cutover_accounts_out: list["FinlandSelectedFamilyCutoverAssessment"] | None = None


def resolve_process_amendment_call(
    request: ProcessAmendmentRequest,
    sinks: ProcessAmendmentSinks | None = None,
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
