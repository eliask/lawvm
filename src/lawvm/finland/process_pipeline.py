"""Typed per-amendment process pipeline for Finland.

This module owns the end-to-end processing of one amendment act over a replay
state.  The individual phases remain in the focused ``process_*`` modules; this
file is only the coordinator that wires acquisition, frontend normalization,
compile projection, apply, temporal postprocessing, and failed-op governance.
"""

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from typing import TYPE_CHECKING, NoReturn, Protocol, TypeVar

if TYPE_CHECKING:
    from lawvm.core.ir import IRNode
    from lawvm.core.stage_result import StageResult
    from lawvm.finland.amendment_member_effect import (
        FinlandAmendmentMemberEffectPopulation,
    )
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandSourceCompilationHistoryAccountPair,
    )
    from lawvm.finland.fi_section_apply_capture import FiSectionApplyObservation
    from lawvm.finland.fi_local_execution_admission import (
        FiLocalAdmissionResult,
        FiLocalCommitResult,
        FiMainFoldPublicationResult,
    )
    from lawvm.finland.fi_dry_run_shadow import (
        FiDryRunTransitionVerificationResult,
    )
    from lawvm.finland.fi_substitutions_occurrence import FiOccurrenceResult
    from lawvm.finland.ordinary_candidate_population import (
        FiOrdinaryCandidateDossierResult,
    )
    from lawvm.finland.source_group_binding import FiSourceGroupBinding
    from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
        CanonicalStageUnavailableForAmendmentVerticalV0,
        CompileDerivedSignalProfileAbsentForAmendmentVerticalV0,
        OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0,
        SourceGroupBindingUnavailable,
    )
    from lawvm.finland.structural_replace_transition import (
        FinlandStructuralReplaceTransitionContext,
        FinlandStructuralReplaceTransitionPopulation,
        FinlandStructuralReplaceTransitionSealResult,
    )
    from lawvm.core.timeline_results import (
        TimelineCheckedTransitionHistoryInputAccount,
        TimelineHistoryCompositionExpectedWave,
    )
    from lawvm.finland.structural_replace_transition_consumer import (
        FinlandStructuralReplaceConsumerBlocked,
        FinlandStructuralReplaceConsumerResult,
    )
    from lawvm.finland.structural_replace_transition_consumer_check import (
        FinlandStructuralReplaceConsumerAgreement,
    )
    from lawvm.finland.compiler_source_selection.process_handoff import (
        SelectedCompilationAttemptBinding,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumption,
    )

from lawvm.core.compile_result import StrictProfile
from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
from lawvm.core.invariant_surface_matrix import (
    FI_REPLAY_FOLD_SURFACE,
    project_transition_detector_findings,
)
from lawvm.core.mutation_accounting import MutationAccountingResult
from lawvm.core.phase_result import (
    Finding,
    PhaseResult,
    phase_detail_nested_mapping,
)
from lawvm.core.semantic_types import StructuralAction, is_text_patch_delete
from lawvm.core.promotion_chain_carriers.execution_subject import (
    closed_ir_projection,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    OwnedStateSnapshots,
)
from lawvm.core.promotion_chain_carriers.hashing import canonical_json_hash
from lawvm.core.source_acquisition import SourceBundleAdmission
from lawvm.core.source_read_result import (
    SourceReadDisposition,
    SourceReadProduced,
    SourceReadResult,
    SourceReadUnavailable,
)
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.stage_result import (
    AuthoritySurface,
    CoverageCertificate,
    EvidenceBundle,
)
from lawvm.core.effect_lifecycle import (
    append_unique_effect_lifecycle_events,
    append_unique_effect_refs,
    append_unique_effect_relations,
)
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.finland.acquisition import amendment_lacks_operative_structure as _amendment_lacks_operative_structure
from lawvm.finland.apply_ops_boundary import (
    ApplyOpsRequest,
    ApplyOpsSinks,
)
from lawvm.finland.apply_loop_state import (
    AppliedGroupMemberEvidence,
    AmendmentTransactionRollback,
    AmendmentOpIdPopulationAccount,
    PrimaryTimelineOwnership,
    TimelineCandidateIdentityAdmission,
    admit_final_timeline_candidates,
)
from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
from lawvm.finland.citation_routing import (
    _single_target_title_names_other_statute,
    johtolause_cited_target_ids,
)
from lawvm.finland.compile_amendment import compile_amendment_ops
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
    FinlandActualEnactedFixedDateFactInput,
    FinlandActualEnactedFixedDateFactPopulation,
    FinlandActualEnactedFixedDateClosureProposition,
    FinlandActualEnactedFixedDateClosureReason,
    FinlandActualEnactedFixedDateClosedInput,
    FinlandActualEnactedFixedDateClosureAdmissionError,
    FinlandActualEnactedFixedDatePlan,
    FinlandActualEnactedFixedDatePlanAccount,
    FinlandActualEnactedFixedDatePlanInput,
    FinlandActualEnactedFixedDateW2ABinding,
    FinlandPlanComputationStatus,
    ExcludedHistoryDomain,
    IncludedFixedDateOccurrence,
    FinlandActualEnactedFixedDateProgrammeReceipt,
    PlanContradicted,
    PlanUnavailable,
    Produced,
    close_finland_actual_enacted_fixed_date_plan_input,
    produce_finland_actual_enacted_fixed_date_plan,
)
from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
    FinlandActualEnactedFixedDatePlanVerificationAgreement,
    FinlandActualEnactedFixedDatePlanVerificationDisagreement,
    FinlandCheckedActualEnactedFixedDatePlan,
    verify_finland_actual_enacted_fixed_date_plan,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationDisagreement,
)
from lawvm.finland.constraints import muutos_node_lookup_cache_scope
from lawvm.finland.elaboration_rule_dispatch import (
    PROCESS_AMENDMENT_PIPELINE,
    UNCOVERED_BODY_RECOVERY_PIPELINE,
    emit_elaboration_pipeline_observation,
    run_registered_elaboration_stage,
    validate_elaboration_pipeline,
)
from lawvm.finland.effective_date_authority import (
    FixedEntryIntoForceAuthority,
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
)
from lawvm.finland.effect_lifecycle_projection import build_finland_effect_lifecycle
from lawvm.finland.frontend_compile import (
    FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND,
    FiOriginalOperationCaptureDenominatorHashUnbound,
    FiOriginalOperationCaptureRefusalCustody,
    build_target_version_recovery_binding_set,
    _enrich_ops_from_amendment_tree,
    _tree_title,
    normalize_and_compile_ops,
)
from lawvm.finland.johtolause import parse_clause
from lawvm.finland.johtolause.api import ClauseParseResult, ClauseParserEvidenceTape
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionPopulation,
)
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAbsence,
    SourceExpressionDenominatorAccount,
)
from lawvm.finland.johtolause.source_expression_denominator_check import (
    check_source_expression_denominator,
)
from lawvm.finland.johtolause.totality import (
    PARSE_TOTALITY_FULL,
    PARSE_TOTALITY_SAMPLED,
)
from lawvm.finland.metadata import FinlandOperativeClauseSelection
from lawvm.finland.ops import AmendmentOp, FailedOp, OpType, ResolvedOp
from lawvm.finland.parser_denominator_eligibility import (
    EligibleExactWholeSectionReplace,
    FinlandExactWholeSectionReplaceEligibilityAccount,
    classify_finland_parser_denominator_eligibility,
)
from lawvm.finland.parser_operation_partition import propose_parser_operation_partition
from lawvm.finland.parser_operation_partition_check import (
    PARSER_OPERATION_PARTITION_RULE_ID,
    ParserOperationPartitionAgreement,
    ParserOperationOutsideFamilyAgreement,
    ParserOperationPartitionDisagreement,
    ParserOperationPartitionInputs,
    check_parser_operation_partition,
)
from lawvm.finland.parser_denominator_eligibility_check import (
    FinlandParserDenominatorEligibilityAgreement,
    FinlandParserDenominatorEligibilityDisagreement,
    FinlandParserDenominatorEligibilityResult,
    FinlandParserDenominatorEligibilityObserver,
    check_finland_parser_denominator_eligibility,
)
from lawvm.finland.parser_denominator_receiving import (
    FinlandParserDenominatorAccountCheckUnavailable,
    FinlandParserDenominatorReceivingRelation,
    build_finland_parser_denominator_receiving_relation,
    retain_finland_parser_denominator_emitted_account_check,
)
from lawvm.finland.parser_denominator_receiving_check import (
    FinlandParserDenominatorReceivingAgreement,
    FinlandParserDenominatorReceivingDisagreement,
    FinlandParserDenominatorReceivingDisagreementCode,
    FinlandParserDenominatorReceivingResult,
    check_finland_parser_denominator_receiving,
)
from lawvm.finland.process_acquisition import (
    FiSourceWitnessProjection,
    ProcessAcquisitionContext,
    ProcessAcquisitionResult,
)
from lawvm.finland.process_apply_fold import normalize_process_apply_fold
from lawvm.finland.process_apply_projection import ProcessApplyProjectionContext
from lawvm.finland.process_call import ResolvedProcessAmendmentCall, resolve_process_amendment_call
from lawvm.finland.process_compile_signals import (
    ProcessCompileSignalsContext,
    project_process_compile_signals_without_temporal_authority,
)
from lawvm.finland.process_failed_op_governance import ProcessFailedOpGovernance
from lawvm.finland.process_frontend_normalization import (
    FrontendNormalizationResult,
    ParserPartitionDescendantContext,
    ProcessFrontendNormalizationContext,
)
from lawvm.finland.process_precompile_selection import ProcessPrecompileSelectionContext
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
    FinlandCompositionProcessEvidence,
    FinlandCompiledExactSectionReplaceHandoffDisagreement,
    FinlandCompiledExactSectionReplaceUnknownVerificationResult,
    FinlandFixedDatePlanRouteAdmissionError,
    FinlandFixedDatePlanRouteBlockReason,
    FinlandFixedDatePlanRouteBlocked,
    FinlandFixedDatePlanRouteDisagreement,
    FinlandCheckedTransitionHistoryProcessEvidence,
    FinlandProcessPhaseResult,
    ProcessAmendmentSinks,
    ProcessResultBuilder,
)
from lawvm.finland.process_route_rejection import ProcessRouteRejectionContext
from lawvm.finland.process_runtime import build_process_runtime
from lawvm.finland.process_structural_prepare import ProcessStructuralPrepareContext
from lawvm.finland.process_temporal_authority import (
    AmendmentTemporalAuthority,
    ProcessTemporalAuthorityContext,
)
from lawvm.finland.process_temporal_postprocessing import ProcessTemporalPostprocessContext
from lawvm.finland.fi_validation_traversal import validation_traversal_boundary
from lawvm.finland.payload_realization_audit import payload_realization_findings
from lawvm.finland.replay_notices import replay_print as _replay_print
from lawvm.finland.replay_capture import ReplayLegalOperationCaptureList
from lawvm.finland.replay_cache_scope import fi_amendment_cache_scope
from lawvm.finland.replay_history_emission import (
    FiAppliedMemberEmissionCapture,
    FiUnjoinedEmissionPopulationResidual,
)
from lawvm.finland.source_model import (
    AmendmentSourceModel,
)
from lawvm.finland.source_normalize import strip_fi_projection_markers
from lawvm.finland.sparse_emission_projection import (
    FiEmissionSanitizerPair,
    FiProcessEmissionProjectionAccount,
    projected_captures,
    projection_regions,
    sanitize_with_custody,
    emission_projection_findings,
)
from lawvm.finland.statute_id import engine_statute_id
from lawvm.finland.source_group_binding import (
    FI_SOURCE_GROUP_BINDING_PILOT_AMENDMENT_ID,
    bind_fi_source_groups_to_canonical_stage,
)
from lawvm.finland.fi_creation_population import (
    project_fi_creation_canonical_member,
)
from lawvm.finland.ordinary_candidate_population import (
    FiOrdinaryCandidateDossier,
    FiOrdinaryCandidateDossierRejection,
    _build_fi_2026_87_ordinary_candidate_dossier_production,
)
from lawvm.finland.ordinary_apply_subject_crosswalk import (
    FiOrdinaryApplySubjectCrosswalkCode,
    FiOrdinaryApplySubjectCrosswalkRejection,
)
from lawvm.finland.source_history_qualification import (
    FI_2026_87_AFFECTED_WORK_ID,
    FI_2026_87_AFFECTING_WORK_ID,
    FI_2026_87_AFFECTED_SOURCE_LOCATOR,
    FI_2026_87_AFFECTING_SOURCE_LOCATOR,
    FI_2026_87_AFFECTED_RAW_WITNESS_HASH,
    FI_2026_87_AFFECTING_RAW_WITNESS_HASH,
    FI_HISTORICAL_FETCHED_AT_NOT_RECORDED,
    FiHistoricalSourceResidual,
    FiHistoricalSourceResidualCode,
    build_fi_2026_87_source_history_population,
)
from lawvm.finland.statute import ReplayState
from lawvm.finland.amendment_member_effect import (
    FinlandMemberEffectCompileInputs,
    _member_effect_compile_inputs_from_checked_subject,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaObserverFailure,
    FinlandSourceFormulaOccurrenceRequest,
    attach_source_formula_cleanup_note,
    build_finland_source_formula_occurrence_withheld_result,
    complete_finland_source_formula_occurrence_slot,
    validate_finland_source_formula_occurrence_account,
    validate_finland_source_formula_occurrence_request,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    FinlandSourceFormulaOccurrenceAccount,
    build_finland_source_formula_occurrence,
    build_finland_source_formula_occurrence_terminal_account,
)
from lawvm.finland.transparent_store import (
    FiStagedSourceBindingInvalid,
    fi_source_bundle_admission,
    validate_fi_staged_source_binding,
)
from lawvm.finland.vts import extract_vts_repeals_fallback

logger = logging.getLogger(__name__)

T = TypeVar("T")


class _CheckedSubjectMemberEffectCompileInputsFn(Protocol):
    def __call__(
        self,
        *,
        amendment_id: str,
        parent_id: str,
        acquisition: ProcessAcquisitionResult,
        parse_result: ClauseParseResult,
        receiving_agreement: FinlandParserDenominatorReceivingAgreement,
        eligibility_agreement: FinlandParserDenominatorEligibilityAgreement,
        selected_terminal: EligibleExactWholeSectionReplace,
    ) -> FinlandMemberEffectCompileInputs: ...


def _route_checked_subject_member_effect_compile_inputs(
    *,
    amendment_id: str,
    parent_id: str,
    acquisition: ProcessAcquisitionResult,
    parse_result: ClauseParseResult,
    receiving_agreement: FinlandParserDenominatorReceivingAgreement,
    eligibility_agreement: FinlandParserDenominatorEligibilityAgreement,
    selected_terminal: EligibleExactWholeSectionReplace,
) -> FinlandMemberEffectCompileInputs:
    """Process waist entry for the canonical checked-subject member helper.

    The call surface accepts no checker or helper injection. Canonical helper
    binding is retained at definition time inside the private implementation.
    """

    return _route_checked_subject_member_effect_compile_inputs_impl(
        amendment_id=amendment_id,
        parent_id=parent_id,
        acquisition=acquisition,
        parse_result=parse_result,
        receiving_agreement=receiving_agreement,
        eligibility_agreement=eligibility_agreement,
        selected_terminal=selected_terminal,
    )


def _route_checked_subject_member_effect_compile_inputs_impl(
    *,
    amendment_id: str,
    parent_id: str,
    acquisition: ProcessAcquisitionResult,
    parse_result: ClauseParseResult,
    receiving_agreement: FinlandParserDenominatorReceivingAgreement,
    eligibility_agreement: FinlandParserDenominatorEligibilityAgreement,
    selected_terminal: EligibleExactWholeSectionReplace,
    _compile_inputs: _CheckedSubjectMemberEffectCompileInputsFn = (
        _member_effect_compile_inputs_from_checked_subject
    ),
) -> FinlandMemberEffectCompileInputs:
    """Private implementation with definition-time retained helper default."""

    return _compile_inputs(
        amendment_id=amendment_id,
        parent_id=parent_id,
        acquisition=acquisition,
        parse_result=parse_result,
        receiving_agreement=receiving_agreement,
        eligibility_agreement=eligibility_agreement,
        selected_terminal=selected_terminal,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _FixedDatePlanRouteOccurrenceIdentity:
    """One occurrence/action identity used for multiplicity joins."""

    occurrence_id: str
    replace_action_root: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _FixedDatePlanRouteOrderRow:
    """One source-order coordinate and its occurrence/action identity."""

    source_order: int
    occurrence: _FixedDatePlanRouteOccurrenceIdentity


def _payload_free_operation_for_expression_gap(rop: ResolvedOp) -> bool:
    """Return whether a typed FI operation needs no missing body payload.

    The decision is made only from the canonical ``LegalOperation`` carried by
    ``ResolvedOp``.  Raw Finnish text, rendered descriptions, and operation
    labels are deliberately not consulted at this late boundary.
    """

    legal_op = rop.op.lo
    if legal_op is None:
        return False
    if legal_op.action is StructuralAction.REPEAL:
        payload = legal_op.payload
        return payload is None or payload.attrs.get("lawvm_repeal_placeholder") == "1"
    if legal_op.action in {
        StructuralAction.RENUMBER,
        StructuralAction.MOVE,
        StructuralAction.META,
    }:
        return legal_op.payload is None
    return legal_op.action is StructuralAction.TEXT_PATCH and is_text_patch_delete(legal_op)


def _run_process_stage(
    rule_id: str,
    stage_fn: Callable[[], T],
    *,
    process_findings: list[Finding],
    parent_id: str,
    amendment_id: str,
) -> T:
    return run_registered_elaboration_stage(
        rule_id,
        stage_fn,
        findings_out=process_findings,
        source_statute=parent_id,
        amendment_id=amendment_id,
    )


def _record_source_formula_cleanup_failure(
    result: PhaseResult[ReplayState],
    *,
    error: BaseException,
    amendment_id: str,
) -> PhaseResult[ReplayState]:
    """Keep optional observer cleanup failure in the returned phase ledger."""

    failure = FinlandSourceFormulaObserverFailure.from_exception(
        boundary="cleanup",
        error=error,
    )
    findings = (
        *result.findings(),
        Finding(
            kind="ELAB.SOURCE_PATHOLOGY",
            role="observation",
            stage="source_formula_observation_cleanup",
            source_statute=amendment_id,
            detail={
                "rule_id": "FI_SOURCE_FORMULA_CLEANUP_FAILURE",
                "boundary": failure.boundary,
                "exception_type": failure.exception_type,
                "exception_message": failure.exception_message,
                "detail": failure.detail,
                "replay_authorized": False,
            },
        ),
    )
    if type(result) is FinlandProcessPhaseResult:
        return FinlandProcessPhaseResult(
            output=result.output,
            findings=findings,
            temporal_events=result.temporal_events,
            migration_events=result.migration_events,
            source_effects=result.source_effects,
            effect_relations=result.effect_relations,
            effect_lifecycle_events=result.effect_lifecycle_events,
            expected_source_waves=result.expected_source_waves,
            checked_transition_history_evidence=(
                result.checked_transition_history_evidence
            ),
            composition_process_evidence=(
                result.composition_process_evidence
            ),
            source_formula_construction_accounts=result.source_formula_construction_accounts,
            selected_compiler_source_compilation_accounts=(
                result.selected_compiler_source_compilation_accounts
            ),
            parser_operation_partition_results=(
                result.parser_operation_partition_results
            ),
            original_operation_capture_refusal_accounts=(
                result.original_operation_capture_refusal_accounts
            ),
            parent_source_slots=result.parent_source_slots,
            source_compilation_history_accounts=(
                result.source_compilation_history_accounts
            ),
            amendment_vertical_shadow_observations=(
                result.amendment_vertical_shadow_observations
            ),
        )
    return PhaseResult(
        output=result.output,
        findings=findings,
        temporal_events=result.temporal_events,
        migration_events=result.migration_events,
        source_effects=result.source_effects,
        effect_relations=result.effect_relations,
        effect_lifecycle_events=result.effect_lifecycle_events,
    )


def _verify_staged_source_identity(
    *,
    amendment_id: str,
    source_bytes: bytes,
    read_witness: SourceWitness | DigestWitness,
    admission: SourceBundleAdmission | None,
) -> None:
    """Consume the staged source read's evidence + authority (WAIST #1).

    This pre-acquisition boundary validates the complete explicit source profile,
    including exact artifact/role/digest identity and, when present, the exact FI
    Farchive locator, lane, policy projection, and admission detail. Source-bundle
    admission is footing, never replay authority.
    """
    if read_witness is None:
        raise FiStagedSourceBindingInvalid(
            f"staged source read for {amendment_id} returned no content witness; "
            "the source identity account must be present"
        )
    validate_fi_staged_source_binding(
        artifact_id=amendment_id,
        source_bytes=source_bytes,
        staged_source_witness=read_witness,
        source_admission=admission,
    )


def _validate_source_read_result_profile(
    source_staged: object,
    *,
    amendment_id: str,
) -> SourceReadResult:
    """Validate the exact request/provider profile before any terminal branch."""
    from lawvm.finland.archive_store import statute_url

    if type(source_staged) is not SourceReadResult:
        raise FiStagedSourceBindingInvalid(
            "FI staged source read must return exactly SourceReadResult"
        )
    if amendment_id:
        claim = source_staged.claim
        if claim.request_id != amendment_id:
            raise FiStagedSourceBindingInvalid(
                "FI staged source claim request id differs from the requested amendment"
            )
        if claim.source_role != "amendment_source_xml":
            raise FiStagedSourceBindingInvalid(
                "FI staged source claim source role is not amendment_source_xml"
            )
        admission = source_staged.account.authority.source_admission
        fi_profile = fi_source_bundle_admission(amendment_id)
        is_fi_profile = (
            claim.provider_profile_id == fi_profile.policy_id
            and claim.locator == statute_url(amendment_id)
            and claim.source_lane == fi_profile.source_lane
        )
        if admission is None and not is_fi_profile:
            expected_profile = "lawvm.corpus_store.read_source_staged.v1"
            expected_producer = "CorpusStore.read_source_staged"
            expected_revision = expected_profile
            if claim.locator is not None or claim.source_lane is not None:
                raise FiStagedSourceBindingInvalid(
                    "generic staged source claim unexpectedly carries a locator or source lane"
                )
        else:
            expected_profile = fi_profile.policy_id
            expected_producer = "TransparentCorpusStore.read_source_staged"
            expected_revision = expected_profile
            if claim.locator != statute_url(amendment_id):
                raise FiStagedSourceBindingInvalid(
                    "FI staged source claim locator differs from the requested source"
                )
            expected_lane = fi_profile.source_lane
            if claim.source_lane != expected_lane:
                raise FiStagedSourceBindingInvalid(
                    "FI staged source claim lane differs from its admission"
                )
        if claim.provider_profile_id != expected_profile:
            raise FiStagedSourceBindingInvalid(
                "FI staged source claim provider profile differs from its producer"
            )
        producer = source_staged.producer
        if (
            producer.producer_id != expected_producer
            or producer.producer_revision != expected_revision
        ):
            raise FiStagedSourceBindingInvalid(
                "FI staged source producer identity or revision is not the registered owner"
            )
    return source_staged


def _consume_staged_source_result(
    source_staged: object,
    *,
    amendment_id: str | None = None,
) -> tuple[bytes, SourceWitness | DigestWitness, SourceBundleAdmission | None]:
    """Consume the complete source-read account without silently dropping a lane."""

    if amendment_id is not None:
        source_staged = _validate_source_read_result_profile(
            source_staged,
            amendment_id=amendment_id,
        )
    elif type(source_staged) is not SourceReadResult:
        raise FiStagedSourceBindingInvalid(
            "FI staged source read must return exactly SourceReadResult"
        )
    try:
        if type(source_staged.value) is not SourceReadProduced:
            raise FiStagedSourceBindingInvalid(
                "FI staged source result must carry SourceReadProduced before parsing"
            )
        if type(source_staged.account.evidence) is not EvidenceBundle:
            raise FiStagedSourceBindingInvalid(
                "FI staged source evidence must be exactly EvidenceBundle"
            )
        witnesses = source_staged.account.evidence.witnesses
        if type(witnesses) is not tuple or len(witnesses) != 1:
            raise FiStagedSourceBindingInvalid(
                "staged source read returned no content witness or multiple witnesses; "
                "FI evidence must contain exactly one"
            )
        if (
            type(source_staged.account.residuals) is not tuple
            or source_staged.account.residuals
        ):
            raise FiStagedSourceBindingInvalid(
                "FI staged source residual lane is not empty and cannot be silently dropped"
            )
        if (
            type(source_staged.account.findings) is not tuple
            or source_staged.account.findings
        ):
            raise FiStagedSourceBindingInvalid(
                "FI staged source finding lane is not empty and cannot be silently dropped"
            )
        coverage = source_staged.account.coverage
        if (
            type(coverage) is not CoverageCertificate
            or coverage.unit != "source_request"
            or coverage.total != 1
            or coverage.owned != 1
            or coverage.benign != 0
            or coverage.residual != 0
            or coverage.violation != 0
            or coverage.totality_claimed is not True
        ):
            raise FiStagedSourceBindingInvalid("FI staged source coverage is not one-request total")
        authority = source_staged.account.authority
        if type(authority) is not AuthoritySurface:
            raise FiStagedSourceBindingInvalid(
                "FI staged source authority must be exactly AuthoritySurface"
            )
        if authority.authorization is not None:
            raise FiStagedSourceBindingInvalid(
                "FI staged source footing must not carry execution authorization"
            )
        admission = authority.source_admission
        if admission is not None and type(admission) is not SourceBundleAdmission:
            raise FiStagedSourceBindingInvalid(
                "FI staged source admission has a noncanonical carrier type"
            )
        return source_staged.value.data, witnesses[0], admission
    except AttributeError as exc:
        raise FiStagedSourceBindingInvalid(
            "FI staged source result is missing a required account field"
        ) from exc


def _verify_acquired_source_model_identity(
    *,
    amendment_id: str,
    source_bytes: bytes,
    source_model: AmendmentSourceModel,
) -> None:
    """Bind the acquired model's pre-correction identity to the staged bytes."""

    # The read returns the pre-correction bytes acquisition consumes; the model's
    # pre_correction_digest is set iff a correction changed bytes, else the bytes
    # are unchanged and source_digest is over those same bytes.
    expected = source_model.pre_correction_digest or source_model.source_digest
    if (
        type(expected) is not DigestWitness
        or type(expected.digest_algorithm) is not str
        or expected.digest_algorithm != "sha256"
        or type(expected.digest) is not str
        or expected.digest != hashlib.sha256(source_bytes).hexdigest()
    ):
        raise ValueError(
            f"acquired source model digest for {amendment_id} diverges from "
            "the exact staged pre-correction bytes"
        )


def _apply_dispositions_by_op_id(
    process_findings: list[Finding],
    *,
    amendment_id: str,
) -> dict[str, str]:
    dispositions: dict[str, str] = {}
    for finding in process_findings:
        if finding.kind != "APPLY.RESOLVED_OP_AUDIT":
            continue
        if finding.source_statute and finding.source_statute != amendment_id:
            continue
        detail = phase_detail_nested_mapping(finding.detail, "detail")
        op_id = str(detail.get("op_id") or "")
        disposition = str(detail.get("disposition") or "")
        if op_id and disposition:
            dispositions[op_id] = disposition
    return dispositions


def _is_draft_armed_uncovered_registry_finding(
    finding: Finding,
    *,
    amendment_id: str,
) -> bool:
    """True for uncovered-recovery REGISTRY rows armed only by draft sinks.

    Draft sinks retain selected ops in the ordinary stream (mode B), which can
    run supplemental uncovered-body recovery and emit
    ``ELAB.REGISTRY_PIPELINE`` / ``ELAB.REGISTRY_STAGE`` rows the sink-absent
    fold never produces. On ``CLOSED_OPERATION_REJECTED`` refuse, strip only
    those uncovered registry rows — never the ordinary process-amendment
    REGISTRY observations both paths share.
    """

    detail = finding.detail
    try:
        detail_amendment_id = str(detail.get("amendment_id") or "")
        pipeline_family = str(detail.get("pipeline_family") or "")
        rule_id = str(detail.get("rule_id") or "")
    except (AttributeError, TypeError):
        return False
    if detail_amendment_id != amendment_id:
        return False
    if finding.kind == "ELAB.REGISTRY_PIPELINE":
        return pipeline_family == "uncovered_body_recovery"
    if finding.kind == "ELAB.REGISTRY_STAGE":
        return rule_id in UNCOVERED_BODY_RECOVERY_PIPELINE
    return False


def _finish_process_amendment(
    state: ReplayState,
    *,
    result_builder: ProcessResultBuilder,
    process_findings: list[Finding],
    parent_id: str,
    amendment_id: str,
) -> PhaseResult[ReplayState]:
    _run_process_stage(
        "fi.process.pipeline",
        lambda: None,
        process_findings=process_findings,
        parent_id=parent_id,
        amendment_id=amendment_id,
    )
    result = _run_process_stage(
        "fi.process.result_builder",
        lambda: result_builder.build(state),
        process_findings=process_findings,
        parent_id=parent_id,
        amendment_id=amendment_id,
    )
    return result


def _construct_checked_compiled_exact_section_replace(
    *,
    population: "FinlandAmendmentMemberEffectPopulation",
    scope_base: "IRNode | None" = None,
) -> FinlandCheckedCompiledExactSectionReplace:
    """Residual non-unit-owned constructor; adapts only via the unit owner.

    Unit-owned selected Replace (plan AGREED + ready scaffolding) must not call
    this peer: it builds
    ``build_finland_checked_compiled_exact_section_replace_from_unit_value``.
    This residual path remains for non-AGREED / non-scaffolded selected
    populations so reserved history meanings do not change. Member-product
    adaptation is owned solely by
    ``amendment_source_unit.member_population_product``.
    """

    from lawvm.finland.amendment_member_effect import (
        FinlandAmendmentMemberEffectPopulation,
    )
    from lawvm.finland.amendment_member_effect_check import (
        check_finland_amendment_member_effect_population,
    )
    from lawvm.finland.amendment_source_unit.member_population_product import (
        build_finland_checked_compiled_exact_section_replace_from_population,
    )

    if type(population) is not FinlandAmendmentMemberEffectPopulation:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_POPULATION_SPECIES",
            "population",
            "supply FinlandAmendmentMemberEffectPopulation",
        )
    if not population.members:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_EMPTY_POPULATION",
            "population.members",
            "supply the complete non-empty selected member-effect population",
            0,
        )
    _ = check_finland_amendment_member_effect_population(population)
    checked, verification = (
        build_finland_checked_compiled_exact_section_replace_from_population(
            checked_population=population,
            scope_base=scope_base,
        )
    )
    if type(checked) is FinlandCheckedCompiledExactSectionReplace:
        return checked
    if type(verification) is FinlandCompiledExactSectionReplaceVerificationDisagreement:
        raise FinlandCompiledExactSectionReplaceHandoffDisagreement(verification)
    raise FinlandCompiledExactSectionReplaceUnknownVerificationResult(
        "FI_COMPILED_EXACT_SECTION_REPLACE_UNKNOWN_VERIFICATION_RESULT: "
        f"checker returned {type(verification).__module__}."
        f"{type(verification).__qualname__}"
    )


def _base_unique_part_chapter_projection_matches(
    terminal: CompiledExactSectionReplace,
    selected_operation: AmendmentOp | None,
    *,
    scope_base: "IRNode | None",
) -> bool:
    """Admit only the checked parser form that omits an immutable Part prefix."""

    from lawvm.core.ir import LegalAddress, LegalOperation
    from lawvm.finland.ops import (
        ScopeConfidence,
        ScopeResolutionConfidence,
        ScopeResolutionSource,
    )
    from lawvm.finland.scope import checked_whole_section_replace_address

    construction = terminal.occurrence.construction
    source_target = construction.target.address
    if (
        scope_base is None
        or source_target.root is not None
        or source_target.special is not None
        or source_target.ordinals
        or tuple(kind for kind, _label in source_target.path)
        != ("part", "chapter", "section")
        or type(selected_operation) is not AmendmentOp
        or selected_operation.op_type is not OpType.REPLACE
        or type(selected_operation.lo) is not LegalOperation
        or selected_operation.lo.action is not StructuralAction.REPLACE
    ):
        return False

    part, chapter, section = source_target.path
    base_target = checked_whole_section_replace_address(
        LegalAddress(path=(("section", section[1]),)),
        scope_base,
    )
    if base_target != source_target:
        return False

    tag = "chapter_scope_from_base_unique_section"
    expected_confidence = ScopeConfidence(
        tag=tag,
        source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
        confidence=ScopeResolutionConfidence.INFERRED,
        resolved_chapter=chapter[1],
    )
    return (
        part[0] == "part"
        and chapter[0] == "chapter"
        and section[0] == "section"
        and selected_operation.lo.target == LegalAddress(path=(chapter, section))
        and selected_operation.scope_provenance_tags == (tag,)
        and selected_operation.scope_confidence == expected_confidence
        and selected_operation.lo.provenance_tags == (tag,)
        and selected_operation.lo.scope_confidence == expected_confidence
    )


def _check_compiled_section_scope_partition(
    handoff: FinlandCheckedCompiledExactSectionReplace,
    partition: ParserOperationPartitionAgreement | None,
    *,
    expected_affecting_work_id: str,
    expected_affected_work_id: str,
) -> None:
    """Join a scoped compiled target to the same selected parser occurrence."""

    selected = partition.selected_operations if partition is not None else ()
    if handoff.account.scope_base is None and not any(
        op.lo is not None and len(op.lo.target.path) > 1 for op in selected
    ):
        return
    source_revision = partition.evidence.inputs.source_revision if partition is not None else None
    population_request = handoff.account.source_population.request
    process_identity_matches = (
        partition is not None
        and population_request.affecting_work_id == expected_affecting_work_id
        and population_request.affected_work_id == expected_affected_work_id
        and partition.evidence.inputs.affecting_work_id == expected_affecting_work_id
        and partition.evidence.inputs.affected_work_id == expected_affected_work_id
    )
    for terminal in handoff.account.member_terminals:
        if type(terminal) is not CompiledExactSectionReplace:
            continue
        occurrence = terminal.occurrence
        coordinate = occurrence.source.coordinate
        start, end = coordinate.parser_token_span
        order = coordinate.source_order
        op = selected[order].lo if order < len(selected) else None
        span = op.parse_witness.source_span if op is not None and op.parse_witness is not None else None
        if (
            len(selected) != len(handoff.account.member_terminals)
            or source_revision is None
            or source_revision.record_leaf_hash != occurrence.source.formula_account.source_witness_record_leaf_hash
            or not process_identity_matches
            or op is None
            or span is None
            or not span[0] <= start < end <= span[1]
            or (
                op.target != occurrence.construction.target.address
                and not _base_unique_part_chapter_projection_matches(
                    terminal,
                    selected[order] if order < len(selected) else None,
                    scope_base=handoff.account.scope_base,
                )
            )
        ):
            _raise_fixed_date_plan_route_admission(
                "FI_FIXED_DATE_PLAN_ROUTE_CHAPTER_SCOPE_MISMATCH",
                "checked_handoff.account.member_terminals",
                "join the compiled target to the selected parser occurrence, current work pair, and unique immutable-base scope",
            )


def _amendment_vertical_unit_owns_selected_subject(
    *,
    selected_binding: "SelectedCompilationAttemptBinding | None",
    member_effect_inputs: FinlandMemberEffectCompileInputs | None,
    vts_ops_enrich_done: bool,
) -> bool:
    """True when the checked unit product owns selected-family member meaning."""

    if vts_ops_enrich_done or member_effect_inputs is None or selected_binding is None:
        return False
    from lawvm.finland.source_compilation_plan.check_source_compilation_plan import (
        FinlandSourceCompilationPlanCheckOutcome,
    )

    plan_check = selected_binding.amendment_vertical_plan_check
    return (
        selected_binding.amendment_vertical_plan_account is not None
        and plan_check is not None
        and plan_check.outcome is FinlandSourceCompilationPlanCheckOutcome.AGREED
        and selected_binding.selected_handoff_ready is not None
        and selected_binding.selected_family_handoff_bundle is not None
    )


def _complete_maintained_selected_family_handoff(
    compiler_source_handoff: object | None,
) -> bool:
    """True only for the complete maintained bundle carrier (not bare admission)."""

    from lawvm.finland.source_compilation_plan.handoff_bundle import (
        FinlandSelectedFamilyProcessHandoffBundle,
    )

    return type(compiler_source_handoff) is FinlandSelectedFamilyProcessHandoffBundle


def _maintained_selected_family_blocks_predecessor_member_meaning(
    *,
    selected_binding: "SelectedCompilationAttemptBinding | None",
    vts_ops_enrich_done: bool,
) -> bool:
    """True when a maintained handoff attempt must poison predecessor meaning.

    Independent of plan AGREED / unit PRODUCED and of whether member/formula
    inputs were successfully constructed. A failed or incomplete maintained
    attempt stays fail-closed: normalize, compile, and the residual constructor
    cannot restore selected-family member meaning or fold.
    """

    if vts_ops_enrich_done or selected_binding is None:
        return False
    # Complete bundle is the maintained custody carrier. Bare staged admission
    # leaves selected_family_handoff_bundle None and is refused earlier by the
    # missing-binding terminal when the pair is maintained-obligated.
    return selected_binding.selected_family_handoff_bundle is not None


def _maintained_selected_family_missing_binding_blocks(
    *,
    amendment_id: str,
    parent_id: str,
    compiler_source_handoff: object | None,
) -> bool:
    """True when maintained obligation lacks a complete maintained handoff.

    Obligation is owned by ``maintained_selected_family_requirement_set``.
    Caller disclosure and optional formula-request custody do not waive it.
    Bare ``StagedCompilerSourceAdmission`` is not complete maintained custody.
    """

    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        maintained_selected_family_requirement_set,
    )

    if (
        maintained_selected_family_requirement_set(
            amendment_id=amendment_id,
            parent_id=parent_id,
        )
        is None
    ):
        return False
    return not _complete_maintained_selected_family_handoff(compiler_source_handoff)


def _emit_amendment_vertical_unavailable_stage_terminals(
    *,
    amendment_id: str,
    process_findings: list[Finding],
    source_group_binding_requested: bool,
    source_group_binding_results_out: (
        list[
            "StageResult[tuple[FiSourceGroupBinding, ...]] | SourceGroupBindingUnavailable"
        ]
        | None
    ),
    ordinary_candidate_dossier_requested: bool,
    ordinary_candidate_dossiers_out: (
        list[
            "FiOrdinaryCandidateDossierResult | OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0"
        ]
        | None
    ),
    stage_observation_requested: bool,
) -> "CanonicalStageUnavailableForAmendmentVerticalV0 | None":
    """Emit unavailable stage/binding/dossier terminals; never empty-stage success."""

    from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
        CANONICAL_STAGE_UNAVAILABLE_FINDING_KIND,
        CanonicalStageUnavailableForAmendmentVerticalV0,
        OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0,
        SourceGroupBindingUnavailable,
    )

    if not stage_observation_requested:
        return None
    terminal = CanonicalStageUnavailableForAmendmentVerticalV0.build(
        amendment_id=amendment_id,
        reason_code="unit_owned_canonical_stage_unavailable",
        detail=(
            "canonical-stage observation is unavailable under the unit-owned "
            "amendment vertical; compile_amendment_ops stays poisoned"
        ),
        evidence_refs=(amendment_id,),
    )
    process_findings.append(
        Finding(
            kind=CANONICAL_STAGE_UNAVAILABLE_FINDING_KIND,
            role="observation",
            stage="amendment_vertical_observation",
            source_statute=amendment_id,
            blocking=False,
            detail={
                "reason_code": terminal.reason_code,
                "terminal_id": terminal.terminal_id,
                "detail": terminal.detail,
                "evidence_refs": terminal.evidence_refs,
                "strict_disposition": "observe",
            },
        )
    )
    if source_group_binding_requested and source_group_binding_results_out is not None:
        source_group_binding_results_out.append(
            SourceGroupBindingUnavailable.build(
                amendment_id=amendment_id,
                detail=(
                    "source-group binding withheld: canonical stages unavailable "
                    "under the unit-owned amendment vertical"
                ),
                evidence_refs=(amendment_id, terminal.terminal_id),
            )
        )
    if (
        ordinary_candidate_dossier_requested
        and ordinary_candidate_dossiers_out is not None
    ):
        ordinary_candidate_dossiers_out.append(
            OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0.build(
                amendment_id=amendment_id,
                detail=(
                    "ordinary-candidate dossier observation unavailable under "
                    "the unit-owned amendment vertical; empty capture is not "
                    "observed success"
                ),
                evidence_refs=(amendment_id, terminal.terminal_id),
            )
        )
    return terminal


def _emit_amendment_vertical_compile_derived_signal_profile_absence(
    *,
    amendment_id: str,
    process_findings: list[Finding],
) -> "CompileDerivedSignalProfileAbsentForAmendmentVerticalV0":
    """Record profile-absent compile-derived commencement/lifecycle signals."""

    from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
        COMPILE_DERIVED_SIGNAL_PROFILE_ABSENT_FINDING_KIND,
        CompileDerivedSignalProfileAbsentForAmendmentVerticalV0,
    )

    terminal = CompileDerivedSignalProfileAbsentForAmendmentVerticalV0.build(
        amendment_id=amendment_id,
        detail=(
            "compile-derived commencement and lifecycle signals are profile-"
            "absent under the unit-owned amendment vertical; empty compile "
            "PhaseResult is not observed product. Fixed-date/history continues "
            "from existing temporal-authority inputs only."
        ),
        evidence_refs=(amendment_id,),
    )
    process_findings.append(
        Finding(
            kind=COMPILE_DERIVED_SIGNAL_PROFILE_ABSENT_FINDING_KIND,
            role="observation",
            stage="amendment_vertical_observation",
            source_statute=amendment_id,
            blocking=False,
            detail={
                "reason_code": terminal.reason_code,
                "terminal_id": terminal.terminal_id,
                "detail": terminal.detail,
                "evidence_refs": terminal.evidence_refs,
                "strict_disposition": "observe",
            },
        )
    )
    return terminal


def _raise_fixed_date_plan_route_block(
    *,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    reason: FinlandFixedDatePlanRouteBlockReason,
    field_path: str,
    detail: str,
    sealed_population: "FinlandStructuralReplaceTransitionPopulation | None" = None,
    consumer_blocked: "FinlandStructuralReplaceConsumerBlocked | None" = None,
    history_evidence: FinlandCheckedTransitionHistoryProcessEvidence | None = None,
) -> NoReturn:
    """Raise the one typed refusal used by the fixed-date route gate."""

    if sealed_population is None and consumer_blocked is None:
        raise FinlandFixedDatePlanRouteBlocked(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=reason,
            field_path=field_path,
            detail=detail,
            history_evidence=history_evidence,
        )
    from lawvm.finland.structural_replace_transition import (
        FinlandStructuralReplaceTransitionPopulation,
    )

    if type(sealed_population) is not FinlandStructuralReplaceTransitionPopulation:
        raise TypeError("sealed population must be exactly typed")
    from lawvm.finland.structural_replace_transition_consumer import (
        FinlandStructuralReplaceConsumerBlocked,
    )

    if type(consumer_blocked) is not FinlandStructuralReplaceConsumerBlocked:
        raise TypeError("blocked consumer must be exactly typed")
    raise FinlandFixedDatePlanRouteBlocked(
        checked_handoff=checked_handoff,
        checked_plan=checked_plan,
        reason=reason,
        field_path=field_path,
        detail=detail,
        sealed_population=sealed_population,
        consumer_blocked=consumer_blocked,
        history_evidence=history_evidence,
    )


def _retain_source_compilation_history_account(
    *,
    result_builder: ProcessResultBuilder,
    expected_account: "TimelineCheckedTransitionHistoryInputAccount | None",
    proposed_account: "TimelineCheckedTransitionHistoryInputAccount | None",
    allow_replace: bool = False,
) -> None:
    """Bind adapter output to independent reconstruction, then retain custody."""

    from lawvm.core.timeline_results import (
        TimelineCheckedTransitionHistoryInputAccount,
        TimelineCompleteHistoryInputAgreement,
        check_timeline_complete_history_input_account,
    )
    from lawvm.finland.checked_transition_history_ingress_check import (
        FinlandSourceCompilationHistoryBindingAgreement,
        check_finland_source_compilation_history_binding,
    )
    from lawvm.finland.process_result_builder import ProcessResultBuilder

    if type(result_builder) is not ProcessResultBuilder:
        raise TypeError("source-compilation retention requires the process result builder")
    binding = check_finland_source_compilation_history_binding(
        proposed=proposed_account,
        expected=expected_account,
    )
    if type(binding) is not FinlandSourceCompilationHistoryBindingAgreement:
        raise TypeError(
            "source-compilation retention requires the FI binding agreement"
        )
    if proposed_account is None:
        return
    if type(proposed_account) is not TimelineCheckedTransitionHistoryInputAccount:
        raise TypeError(
            "source-compilation retention requires the exact history input account"
        )
    source_compilation_check = check_timeline_complete_history_input_account(
        proposed_account
    )
    if type(source_compilation_check) is not TimelineCompleteHistoryInputAgreement:
        raise ValueError(
            "FI_SOURCE_COMPILATION_HISTORY_INPUT_REFUSED: "
            f"{source_compilation_check.code.value}:"
            f"{source_compilation_check.path}:"
            f"{source_compilation_check.detail}"
        )
    if result_builder.source_compilation_history_accounts:
        if not allow_replace:
            raise RuntimeError(
                "FI_SOURCE_COMPILATION_HISTORY_DUPLICATE: "
                "one process invocation already retained its "
                "source-compilation history account"
            )
        if len(result_builder.source_compilation_history_accounts) != 1:
            raise RuntimeError(
                "FI_SOURCE_COMPILATION_HISTORY_DUPLICATE: "
                "source-compilation history account cardinality is not singleton"
            )
    result_builder.source_compilation_history_accounts = (proposed_account,)


def _rebuild_and_adapt_eligible_pre_occurrence_source_compilation(
    *,
    eligibility_account: FinlandExactWholeSectionReplaceEligibilityAccount,
    receiving_relation: FinlandParserDenominatorReceivingRelation,
    acquired_source_bytes: bytes,
    denominator: SourceExpressionDenominatorAccount,
    blocked_upstream_root: str,
    reason_code: str,
) -> "FinlandSourceCompilationHistoryAccountPair":
    """Rebuild and adapt an eligible pre-occurrence blocker history pair."""

    from lawvm.finland.checked_transition_history_ingress import (
        FinlandSourceCompilationHistoryAccountPair,
        adapt_finland_source_compilation_eligible_pre_occurrence_block_to_history_input,
        rebuild_finland_source_compilation_eligible_pre_occurrence_block_history_input,
    )

    if type(eligibility_account) is not FinlandExactWholeSectionReplaceEligibilityAccount:
        raise TypeError("eligible pre-occurrence rebuild requires the eligibility account")
    if type(receiving_relation) is not FinlandParserDenominatorReceivingRelation:
        raise TypeError("eligible pre-occurrence rebuild requires the receiving relation")
    if type(denominator) is not SourceExpressionDenominatorAccount:
        raise TypeError("eligible pre-occurrence rebuild requires the denominator account")

    expected = (
        rebuild_finland_source_compilation_eligible_pre_occurrence_block_history_input(
            eligibility_account=eligibility_account,
            receiving_relation=receiving_relation,
            acquired_source_bytes=acquired_source_bytes,
            denominator=denominator,
            blocked_upstream_root=blocked_upstream_root,
            reason_code=reason_code,
        )
    )
    proposed = (
        adapt_finland_source_compilation_eligible_pre_occurrence_block_to_history_input(
            eligibility_account=eligibility_account,
            receiving_relation=receiving_relation,
            acquired_source_bytes=acquired_source_bytes,
            denominator=denominator,
            blocked_upstream_root=blocked_upstream_root,
            reason_code=reason_code,
        )
    )
    return FinlandSourceCompilationHistoryAccountPair(
        expected_account=expected,
        proposed_account=proposed,
    )


def _build_checked_transition_history_process_evidence(
    *,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    expected_source_wave: "TimelineHistoryCompositionExpectedWave",
    seal_result: "FinlandStructuralReplaceTransitionSealResult",
    transition_context: "FinlandStructuralReplaceTransitionContext",
    member_effect_population: "FinlandAmendmentMemberEffectPopulation",
    consumer_result: "FinlandStructuralReplaceConsumerResult",
    initial_snapshot: ImmutableIRStateSnapshot,
    process_post_state: ReplayState,
    whole_work_programme: "WholeWorkOriginalConsumption | None" = None,
) -> FinlandCheckedTransitionHistoryProcessEvidence:
    """Independently receive checked transitions against process-owned checkpoints."""

    from lawvm.finland.checked_transition_history_ingress import (
        FinlandCheckedTransitionHistoryIngressInput,
        FinlandCheckedTransitionOutcomeBodies,
        HistoryIngressProcessCheckpointExpectation,
        adapt_finland_checked_transitions_to_history_input,
    )
    from lawvm.finland.checked_transition_history_ingress_check import (
        FinlandCheckedTransitionHistoryIngressAgreement,
        FinlandCheckedTransitionHistoryIngressDisagreement,
        check_finland_checked_transition_history_ingress,
    )
    from lawvm.finland.structural_replace_transition import (
        FinlandStructuralReplaceTransitionSealResult,
        FinlandStructuralReplaceTransitionContext,
        TransitionApplied,
        TransitionBenignNoWrite,
        FinlandStructuralReplaceTransitionComputation,
    )
    from lawvm.finland.structural_replace_transition_consumer import (
        FinlandStructuralReplaceConsumerAccount,
        FinlandStructuralReplaceConsumerBlocked,
    )
    from lawvm.finland.amendment_member_effect import (
        FinlandAmendmentMemberEffectPopulation,
    )
    from lawvm.core.timeline_results import (
        TimelineCheckedTransitionHistoryInputAccount,
        TimelineBenignNoWriteInput,
        TimelineCommittedVersionInput,
        TimelineCompositionConsumerDisposition,
        TimelineCompositionMemberDisposition,
        TimelineHistoryCompositionExpectedWave,
        TimelineHistoryCompositionMemberEvidence,
        TimelineHistoryCompositionWaveEvidence,
        TimelineInvalidOrUnreadableInput,
        TimelineProvedExclusionInput,
        TimelineRequiredEffectUnresolvedInput,
        _terminal_input_owner_ref,
        _terminal_source_member_order,
    )

    if type(seal_result) is not FinlandStructuralReplaceTransitionSealResult:
        raise TypeError("checked transition evidence requires the exact seal result")
    if type(transition_context) is not FinlandStructuralReplaceTransitionContext:
        raise TypeError("checked transition evidence requires the exact transition context")
    if type(member_effect_population) is not FinlandAmendmentMemberEffectPopulation:
        raise TypeError("checked transition evidence requires the exact member population")
    if type(consumer_result) not in {
        FinlandStructuralReplaceConsumerAccount,
        FinlandStructuralReplaceConsumerBlocked,
    }:
        raise TypeError("checked transition evidence requires a checked consumer result")
    if type(initial_snapshot) is not ImmutableIRStateSnapshot:
        raise TypeError("checked transition evidence requires the exact initial snapshot")
    if type(process_post_state) is not ReplayState:
        raise TypeError("checked transition evidence requires the exact process poststate")
    if type(expected_source_wave) is not TimelineHistoryCompositionExpectedWave:
        raise TypeError("checked transition evidence requires the pre-outcome source/plan denominator")
    process_post_snapshot = ImmutableIRStateSnapshot(
        exclusively_owned_root=process_post_state.ir
    )
    checkpoint = HistoryIngressProcessCheckpointExpectation(
        pre_w2c_state_root=initial_snapshot.snapshot_root,
        pre_w2c_revision=transition_context.initial_state_revision,
        post_w2c_state_root=process_post_snapshot.snapshot_root,
        post_w2c_revision=process_post_state.revision,
    )
    ingress = FinlandCheckedTransitionHistoryIngressInput(
        checked_handoff=checked_handoff,
        checked_plan=checked_plan,
        transition_bodies=FinlandCheckedTransitionOutcomeBodies(
            transition_context=transition_context,
            checked_population=seal_result.checked_population,
            attempt_population=seal_result.attempt_population,
            member_effect_population=member_effect_population,
            consumer_result=consumer_result,
            initial_snapshot=initial_snapshot,
            final_private_fold_snapshot=(
                None
                if seal_result.fold_state is None
                else ImmutableIRStateSnapshot(
                    exclusively_owned_root=seal_result.fold_state
                )
            ),
        ),
        checkpoint=checkpoint,
    )
    account = adapt_finland_checked_transitions_to_history_input(ingress)
    if type(account) is not TimelineCheckedTransitionHistoryInputAccount:
        raise TypeError("checked transition adapter returned an unknown account species")
    bodies = ingress.transition_bodies
    if bodies is None:
        raise RuntimeError("checked transition evidence lost its sealed bodies")
    computations = bodies.checked_population.population.computations
    ordered_computations = tuple(
        sorted(computations, key=lambda computation: computation.attempt.attempt_order)
    )
    if tuple(
        computation.attempt.attempt_order
        for computation in ordered_computations
    ) != tuple(range(len(ordered_computations))):
        raise ValueError("checked transition attempts must retain their exact private order")
    computation_by_plan_ref: dict[str, FinlandStructuralReplaceTransitionComputation] = {}
    for computation in ordered_computations:
        plan_ref = computation.subject.plan_member.member_ref
        if plan_ref in computation_by_plan_ref:
            raise ValueError("checked transition sequence duplicates a plan member")
        computation_by_plan_ref[plan_ref] = computation

    member_evidence: list[TimelineHistoryCompositionMemberEvidence] = []
    terminal_rows = (*account.member_terminals, *account.account_residual_terminals)
    for terminal in terminal_rows:
        if type(terminal) is TimelineCommittedVersionInput:
            plan_member_ref = terminal.plan_member_ref
            checked_transition_outcome_root = (
                terminal.checked_transition_outcome_root
            )
        elif type(terminal) is TimelineBenignNoWriteInput:
            plan_member_ref = terminal.plan_member_ref
            checked_transition_outcome_root = (
                terminal.checked_transition_outcome_root
            )
        elif type(terminal) is TimelineRequiredEffectUnresolvedInput:
            plan_member_ref = terminal.plan_member_ref
            checked_transition_outcome_root = (
                terminal.checked_transition_outcome_root
            )
        elif type(terminal) is TimelineProvedExclusionInput:
            plan_member_ref = None
            checked_transition_outcome_root = None
        elif type(terminal) is TimelineInvalidOrUnreadableInput:
            plan_member_ref = None
            checked_transition_outcome_root = None
        else:
            raise TypeError("history terminal is outside the closed terminal union")
        computation = (
            None
            if plan_member_ref is None
            or checked_transition_outcome_root is None
            else computation_by_plan_ref.get(plan_member_ref)
        )
        if computation is None:
            disposition = TimelineCompositionMemberDisposition.NOT_ATTEMPTED
            sequence_index = None
            private_before_root = None
            private_after_root = None
            private_revision = None
        else:
            outcome = computation.result.outcome
            if outcome.outcome_root != checked_transition_outcome_root:
                raise ValueError("history terminal outcome differs from sealed computation")
            if type(computation.result) is TransitionApplied:
                disposition = TimelineCompositionMemberDisposition.APPLIED
            elif type(computation.result) is TransitionBenignNoWrite:
                disposition = TimelineCompositionMemberDisposition.BENIGN
            else:
                disposition = TimelineCompositionMemberDisposition.NEGATIVE
            sequence_index = outcome.attempt_order
            private_before_root = outcome.before_state_root
            private_after_root = outcome.after_state_root
            private_revision = outcome.state_revision
        member_evidence.append(
            TimelineHistoryCompositionMemberEvidence(
                source_terminal_kind=terminal.source_terminal_kind,
                input_unit_ref=terminal.input_unit_ref,
                input_owner_ref=_terminal_input_owner_ref(terminal),
                source_member_order=_terminal_source_member_order(terminal),
                terminal_root=terminal.terminal_root,
                plan_member_ref=plan_member_ref,
                checked_transition_outcome_root=(
                    checked_transition_outcome_root
                ),
                disposition=disposition,
                sequence_index=sequence_index,
                private_before_state_root=private_before_root,
                private_after_state_root=private_after_root,
                private_pre_attempt_revision=private_revision,
            )
        )
    if type(consumer_result) is FinlandStructuralReplaceConsumerAccount:
        consumer_result_root = consumer_result.account_root
        consumer_disposition = (
            TimelineCompositionConsumerDisposition.INSTALLED_CHANGED
            if checkpoint.post_w2c_state_root != checkpoint.pre_w2c_state_root
            else TimelineCompositionConsumerDisposition.INSTALLED_UNCHANGED
        )
    elif type(consumer_result) is FinlandStructuralReplaceConsumerBlocked:
        consumer_result_root = consumer_result.blocked_root
        consumer_disposition = TimelineCompositionConsumerDisposition.BLOCKED
    else:
        raise TypeError("checked transition evidence requires a checked consumer result")
    wave_evidence = TimelineHistoryCompositionWaveEvidence(
        source_subject_root=expected_source_wave.source_subject_root,
        account=account,
        process_pre_state_root=checkpoint.pre_w2c_state_root,
        process_pre_revision=checkpoint.pre_w2c_revision,
        process_post_state_root=checkpoint.post_w2c_state_root,
        process_post_revision=checkpoint.post_w2c_revision,
        consumer_disposition=consumer_disposition,
        consumer_result_root=consumer_result_root,
        members=tuple(member_evidence),
    )
    receiving = check_finland_checked_transition_history_ingress(
        ingress=ingress,
        account=account,
        expected_source_wave=expected_source_wave,
        proposed_wave_evidence=wave_evidence,
    )
    if type(receiving) is FinlandCheckedTransitionHistoryIngressDisagreement:
        raise ValueError(
            "FI_CHECKED_TRANSITION_HISTORY_INGRESS_DISAGREEMENT: "
            f"{receiving.code.value}:{receiving.path}:{receiving.detail}"
        )
    if type(receiving) is not FinlandCheckedTransitionHistoryIngressAgreement:
        raise TypeError("checked transition receiver returned an unknown result species")
    programme_consumption = None
    if whole_work_programme is not None:
        from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
            WholeWorkOriginalConsumption,
        )

        if type(whole_work_programme) is not WholeWorkOriginalConsumption:
            raise TypeError("planner requires the whole-work programme receipt")
        planned = produce_finland_actual_enacted_fixed_date_plan(
            checked_plan.closed_input,
            whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(
                programme=whole_work_programme,
                history_account=account,
                source_owned_closure=whole_work_programme.source_owned_closure,
                sentence3_supersession_observation=whole_work_programme.sentence3_supersession_observation,
            ),
        )
        if planned.account.account_root != checked_plan.product.account.account_root:
            raise ValueError(
                "FI_EFFECTIVE_TIME_PLANNER_FORKED_ACCOUNT: "
                "history-joined planner changed the fixed-date account"
            )
        programme_consumption = planned.programme_consumption
    return FinlandCheckedTransitionHistoryProcessEvidence(
        expected_source_wave=expected_source_wave,
        ingress=ingress,
        account=account,
        receiving_agreement=receiving,
        wave_evidence=wave_evidence,
        programme_consumption=programme_consumption,
    )


def _raise_fixed_date_plan_route_admission(
    diagnostic_code: str,
    field_path: str,
    repair: str,
    actual_cardinality: int | None = None,
) -> NoReturn:
    raise FinlandFixedDatePlanRouteAdmissionError(
        diagnostic_code,
        field_path,
        repair,
        actual_cardinality,
    )


def _build_checked_fixed_date_plan(
    *,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
    source_model: AmendmentSourceModel,
    source_witness_projection: FiSourceWitnessProjection,
    qualification: FixedEntryIntoForceQualification | None,
    temporal_authority: AmendmentTemporalAuthority,
    whole_work_programme: "WholeWorkOriginalConsumption | None" = None,
    history_account: "TimelineCheckedTransitionHistoryInputAccount | None" = None,
) -> FinlandCheckedActualEnactedFixedDatePlan:
    """Close, produce, verify once, and wrap one exact local W2A input."""

    if type(checked_handoff) is not FinlandCheckedCompiledExactSectionReplace:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_HANDOFF_SPECIES",
            "checked_handoff",
            "supply the exact checked W2A handoff before closing the plan",
        )
    if type(source_model) is not AmendmentSourceModel:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_SOURCE_MODEL_SPECIES",
            "source_model",
            "supply the acquired AmendmentSourceModel before closing the plan",
        )
    if type(source_witness_projection) is not FiSourceWitnessProjection:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_SOURCE_WITNESS_SPECIES",
            "source_witness_projection",
            "supply the acquired FiSourceWitnessProjection before closing the plan",
        )
    if qualification is not None and type(qualification) is not FixedEntryIntoForceQualification:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_QUALIFICATION_SPECIES",
            "qualification",
            "supply the source-model FixedEntryIntoForceQualification or None",
        )
    if type(temporal_authority) is not AmendmentTemporalAuthority:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_TEMPORAL_AUTHORITY_SPECIES",
            "temporal_authority",
            "supply the current AmendmentTemporalAuthority before closing the plan",
        )

    facts = tuple(
        FinlandActualEnactedFixedDateFactInput.from_occurrence(
            occurrence=terminal,
            source_witness=source_witness_projection,
            qualification=qualification,
        )
        for terminal in checked_handoff.account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
    )
    plan_input = FinlandActualEnactedFixedDatePlanInput(
        checked_handoff=checked_handoff,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(facts),
        law_wide_effective_date=temporal_authority.effective_date,
        profile=FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
        policy=DEFAULT_ENACTED_CONTEXT,
    )
    closed_input = close_finland_actual_enacted_fixed_date_plan_input(plan_input)
    if type(closed_input) is not FinlandActualEnactedFixedDateClosedInput:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_CLOSED_INPUT_SPECIES",
            "closed_input",
            "return the exact FinlandActualEnactedFixedDateClosedInput",
        )
    programme_receipt = None
    if whole_work_programme is not None:
        from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
            WholeWorkOriginalConsumption,
        )

        if type(whole_work_programme) is not WholeWorkOriginalConsumption:
            _raise_fixed_date_plan_route_admission(
                "FI_FIXED_DATE_PLAN_ROUTE_PROGRAMME_SPECIES",
                "whole_work_programme",
                "supply the whole-work programme receipt or None",
            )
        from lawvm.core.timeline_results import (
            TimelineCheckedTransitionHistoryInputAccount,
        )

        if (
            history_account is not None
            and type(history_account) is not TimelineCheckedTransitionHistoryInputAccount
        ):
            _raise_fixed_date_plan_route_admission(
                "FI_FIXED_DATE_PLAN_ROUTE_HISTORY_SPECIES",
                "history_account",
                "supply the checked transition history account or None",
            )
        programme_receipt = FinlandActualEnactedFixedDateProgrammeReceipt(
            programme=whole_work_programme,
            history_account=history_account,
            source_owned_closure=whole_work_programme.source_owned_closure,
            sentence3_supersession_observation=whole_work_programme.sentence3_supersession_observation,
        )
    product = produce_finland_actual_enacted_fixed_date_plan(
        closed_input,
        whole_work_programme=programme_receipt,
    )
    if (
        type(product) is not Produced
        and type(product) is not PlanUnavailable
        and type(product) is not PlanContradicted
    ):
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_PRODUCT_SPECIES",
            "product",
            "return Produced, PlanUnavailable, or PlanContradicted before verification",
        )
    try:
        verification = verify_finland_actual_enacted_fixed_date_plan(
            closed_input=closed_input,
            product=product,
        )
    except FinlandFixedDatePlanRouteAdmissionError:
        raise
    except ValueError as verify_error:
        # Checked-plan verification refusals belong to the route-admission
        # surface; the typed family keeps their verbatim detail so the
        # selected-binding exception completer can pass them through
        # instead of masking them as compilation failures.
        raise FinlandFixedDatePlanRouteAdmissionError(
            "FI_FIXED_DATE_PLAN_ROUTE_CHECKED_PLAN_VERIFY",
            "checked_plan.verification",
            str(verify_error),
        ) from verify_error
    if type(verification) is FinlandActualEnactedFixedDatePlanVerificationDisagreement:
        raise FinlandFixedDatePlanRouteDisagreement(
            disagreement=verification,
            checked_handoff=checked_handoff,
            closed_input=closed_input,
            product=product,
        )
    if type(verification) is not FinlandActualEnactedFixedDatePlanVerificationAgreement:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_UNKNOWN_VERIFICATION_RESULT",
            "plan_verification",
            "return the exact typed plan Agreement or Disagreement",
        )
    programme_consumption = product.programme_consumption
    try:
        checked_plan = FinlandCheckedActualEnactedFixedDatePlan(
            closed_input=closed_input,
            product=product,
            agreement=verification,
            programme_consumption=programme_consumption,
        )
    except FinlandFixedDatePlanRouteAdmissionError:
        raise
    except ValueError as checked_error:
        # The checked report's own consistency guard belongs to the same
        # route-admission surface; verbatim detail is preserved.
        raise FinlandFixedDatePlanRouteAdmissionError(
            "FI_FIXED_DATE_PLAN_ROUTE_CHECKED_PLAN_SUBJECT",
            "checked_plan.agreement",
            str(checked_error),
        ) from checked_error
    return checked_plan


def _fixed_date_plan_is_all_excluded_live_positives(
    *,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
) -> bool:
    """True when the empty plan accounts for every live positive as excluded."""

    from lawvm.finland.compiled_exact_section_replace import (
        CompiledExactSectionReplace,
    )

    product = checked_plan.product
    if type(product) is not Produced or product.plan.members:
        return False
    live = tuple(
        terminal
        for terminal in checked_handoff.account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
    )
    if not live:
        return False
    live_identities = {
        (
            terminal.occurrence.occurrence_id,
            terminal.occurrence.construction.replace_action_root,
        )
        for terminal in live
    }
    excluded_identities = {
        (relation.terminal.occurrence_id, relation.terminal.replace_action_root)
        for relation in checked_plan.closed_input.canonical_relations()
        if type(relation.terminal) is ExcludedHistoryDomain
    }
    return live_identities == excluded_identities


def _check_fixed_date_plan_route_entry(
    *,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
    population: "FinlandAmendmentMemberEffectPopulation",
    source_model: AmendmentSourceModel,
    source_witness_projection: FiSourceWitnessProjection,
    qualification: FixedEntryIntoForceQualification | None,
    temporal_authority: AmendmentTemporalAuthority,
    current_amendment_id: str,
    current_affected_work_id: str,
) -> None:
    """Admit the checked fixed-date route against the live W2A population.

    This is an entry gate, not a capability.  It checks the pre-seal
    relations; transition checking and consumer checking own the remaining
    realization relations after sealing.  No input population is sorted or
    filtered for the seal.
    """

    from lawvm.finland.amendment_member_effect import (
        FinlandAmendmentMemberEffectPopulation,
        FinlandAmendmentMemberDisposition,
    )
    from lawvm.finland.compiled_exact_section_replace import (
        CompiledExactSectionReplace,
        FinlandCompiledExactSectionReplaceAccount,
    )

    if type(checked_plan) is not FinlandCheckedActualEnactedFixedDatePlan:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_CHECKED_PLAN_SPECIES",
            "checked_plan",
            "supply FinlandCheckedActualEnactedFixedDatePlan",
        )
    if type(checked_handoff) is not FinlandCheckedCompiledExactSectionReplace:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_HANDOFF_SPECIES",
            "checked_handoff",
            "supply FinlandCheckedCompiledExactSectionReplace",
        )
    if type(population) is not FinlandAmendmentMemberEffectPopulation:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_POPULATION_SPECIES",
            "population",
            "supply FinlandAmendmentMemberEffectPopulation",
        )
    if type(source_model) is not AmendmentSourceModel:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_SOURCE_MODEL_SPECIES",
            "source_model",
            "supply the acquired AmendmentSourceModel",
        )
    if type(source_witness_projection) is not FiSourceWitnessProjection:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_SOURCE_WITNESS_SPECIES",
            "source_witness_projection",
            "supply the acquired FiSourceWitnessProjection",
        )
    if qualification is not None and type(qualification) is not FixedEntryIntoForceQualification:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_QUALIFICATION_SPECIES",
            "qualification",
            "supply the source-model FixedEntryIntoForceQualification or None",
        )
    if type(temporal_authority) is not AmendmentTemporalAuthority:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_TEMPORAL_AUTHORITY_SPECIES",
            "temporal_authority",
            "supply the current AmendmentTemporalAuthority",
        )
    if type(current_amendment_id) is not str or not current_amendment_id.strip():
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_CURRENT_AMENDMENT_SPECIES",
            "current_amendment_id",
            "supply the acquired amendment identifier",
        )
    if type(current_affected_work_id) is not str or not current_affected_work_id.strip():
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_CURRENT_WORK_SPECIES",
            "current_affected_work_id",
            "supply the current target work identifier",
        )

    account = checked_handoff.account
    checked_input = checked_plan.closed_input
    product = checked_plan.product
    agreement = checked_plan.agreement
    if type(account) is not FinlandCompiledExactSectionReplaceAccount:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_ACCOUNT_SPECIES",
            "checked_handoff.account",
            "supply the exact compiled Replace account",
        )
    if type(checked_input) is not FinlandActualEnactedFixedDateClosedInput:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_CLOSED_INPUT_SPECIES",
            "checked_plan.closed_input",
            "supply the exact closed fixed-date plan input",
        )
    binding = checked_input.w2a_binding
    if type(binding) is not FinlandActualEnactedFixedDateW2ABinding:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_W2A_BINDING_SPECIES",
            "checked_plan.closed_input.w2a_binding",
            "supply the exact fixed-date W2A binding",
        )
    if (
        type(product) is not Produced
        and type(product) is not PlanUnavailable
        and type(product) is not PlanContradicted
    ):
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_PRODUCT_SPECIES",
            "checked_plan.product",
            "supply Produced, PlanUnavailable, or PlanContradicted",
        )
    if type(product.account) is not FinlandActualEnactedFixedDatePlanAccount:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_PLAN_ACCOUNT_SPECIES",
            "checked_plan.product.account",
            "supply the exact fixed-date plan account",
        )
    if type(agreement) is not FinlandActualEnactedFixedDatePlanVerificationAgreement:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_PLAN_AGREEMENT_SPECIES",
            "checked_plan.agreement",
            "supply the exact fixed-date plan verification Agreement",
        )

    # Live W2A subject: the three roots/four cardinalities carried by the
    # closed binding must all name this exact population.
    if account.source_population.population_root != population.population_root:
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
            field_path="route_entry.live_w2a_subject.account_source_population_root",
            detail="compiled account source population is not the live population",
        )
    live_binding = FinlandActualEnactedFixedDateW2ABinding(
        checked_population_root=population.population_root,
        successful_population_root=account.successful_population_root,
        account_root=account.account_root,
        input_member_total=account.coverage.input_member_total,
        positive_terminal_total=account.coverage.positive_terminal_total,
        non_positive_terminal_total=account.coverage.non_positive_terminal_total,
        upstream_residual_terminal_total=account.coverage.upstream_residual_terminal_total,
    )
    binding_values = FinlandActualEnactedFixedDateW2ABinding(
        checked_population_root=binding.checked_population_root,
        successful_population_root=binding.successful_population_root,
        account_root=binding.account_root,
        input_member_total=binding.input_member_total,
        positive_terminal_total=binding.positive_terminal_total,
        non_positive_terminal_total=binding.non_positive_terminal_total,
        upstream_residual_terminal_total=binding.upstream_residual_terminal_total,
    )
    if binding_values != live_binding:
        if binding_values.checked_population_root != live_binding.checked_population_root:
            field_path = "route_entry.live_w2a_subject.checked_population_root"
        elif binding_values.successful_population_root != live_binding.successful_population_root:
            field_path = "route_entry.live_w2a_subject.successful_population_root"
        elif binding_values.account_root != live_binding.account_root:
            field_path = "route_entry.live_w2a_subject.account_root"
        elif binding_values.input_member_total != live_binding.input_member_total:
            field_path = "route_entry.live_w2a_subject.input_member_total"
        elif binding_values.positive_terminal_total != live_binding.positive_terminal_total:
            field_path = "route_entry.live_w2a_subject.positive_terminal_total"
        elif binding_values.non_positive_terminal_total != live_binding.non_positive_terminal_total:
            field_path = "route_entry.live_w2a_subject.non_positive_terminal_total"
        else:
            field_path = "route_entry.live_w2a_subject.upstream_residual_terminal_total"
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
            field_path=field_path,
            detail="closed W2A binding does not name the live population",
        )
    handoff_binding = FinlandActualEnactedFixedDateW2ABinding(
        checked_population_root=checked_handoff.agreement.checked_population_root,
        successful_population_root=checked_handoff.agreement.successful_population_root,
        account_root=checked_handoff.agreement.account_root,
        input_member_total=checked_handoff.agreement.input_member_total,
        positive_terminal_total=checked_handoff.agreement.positive_terminal_total,
        non_positive_terminal_total=checked_handoff.agreement.non_positive_terminal_total,
        upstream_residual_terminal_total=checked_handoff.agreement.upstream_residual_terminal_total,
    )
    if binding_values != handoff_binding:
        if binding_values.checked_population_root != handoff_binding.checked_population_root:
            field_path = "route_entry.live_w2a_report.checked_population_root"
        elif binding_values.successful_population_root != handoff_binding.successful_population_root:
            field_path = "route_entry.live_w2a_report.successful_population_root"
        elif binding_values.account_root != handoff_binding.account_root:
            field_path = "route_entry.live_w2a_report.account_root"
        elif binding_values.input_member_total != handoff_binding.input_member_total:
            field_path = "route_entry.live_w2a_report.input_member_total"
        elif binding_values.positive_terminal_total != handoff_binding.positive_terminal_total:
            field_path = "route_entry.live_w2a_report.positive_terminal_total"
        elif binding_values.non_positive_terminal_total != handoff_binding.non_positive_terminal_total:
            field_path = "route_entry.live_w2a_report.non_positive_terminal_total"
        else:
            field_path = "route_entry.live_w2a_report.upstream_residual_terminal_total"
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
            field_path=field_path,
            detail="closed W2A binding does not join its checked report",
        )

    # Current source/work context comes from the acquired source model and
    # witness, never from detached planner facts.
    request = population.request
    record = source_witness_projection.record
    if (
        request.affecting_work_id != current_amendment_id
        or request.affected_work_id != current_affected_work_id
        or source_model.source_ref != current_amendment_id
        or source_witness_projection.source_statute != current_amendment_id
    ):
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
            field_path="route_entry.current_source_work",
            detail="population, acquired source, and witness do not join the current amendment/work",
        )
    # A Produced plan requires the current acquired record before any optional
    # record join.  Non-produced plans retain their outer-result diagnostic;
    # an unavailable current witness cannot admit an earlier Produced plan.
    if record is None and type(product) is Produced:
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
            field_path="route_entry.current_source_work.source_witness_projection.record",
            detail=(
                "Produced plan requires the current acquired source-witness record; "
                f"source_witness_projection.residuals={source_witness_projection.residuals!r}"
            ),
        )
    if record is not None:
        from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord

        if type(record) is not SourceWitnessRecord:
            _raise_fixed_date_plan_route_admission(
                "FI_FIXED_DATE_PLAN_ROUTE_SOURCE_RECORD_SPECIES",
                "source_witness_projection.record",
                "supply the exact acquired SourceWitnessRecord or an owned residual",
            )
        if record.record_leaf_hash != record.recompute_leaf_hash():
            _raise_fixed_date_plan_route_block(
                checked_handoff=checked_handoff,
                checked_plan=checked_plan,
                reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
                field_path="route_entry.current_source_work.source_record_leaf_hash",
                detail="acquired source-witness record leaf is not reproducible",
            )
        if (
            record.source_record.logical_key != current_amendment_id
            or record.source_record.work_id_hint != current_amendment_id
            or record.source_unit.work_id != current_amendment_id
            or record.source_unit.source_locator.source_id != current_amendment_id
        ):
            _raise_fixed_date_plan_route_block(
                checked_handoff=checked_handoff,
                checked_plan=checked_plan,
                reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
                field_path="route_entry.current_source_work.source_record_work",
                detail="acquired source-witness record does not name the current amendment",
            )
    if qualification is not None and qualification.authority is not None:
        if type(qualification.authority) is not FixedEntryIntoForceAuthority:
            _raise_fixed_date_plan_route_admission(
                "FI_FIXED_DATE_PLAN_ROUTE_AUTHORITY_SPECIES",
                "qualification.authority",
                "supply the exact fixed entry-into-force authority or None",
            )
        authority = qualification.authority
        if (
            authority.source_ref != current_amendment_id
            or authority.source_anchor.source_artifact_id != current_amendment_id
        ):
            _raise_fixed_date_plan_route_block(
                checked_handoff=checked_handoff,
                checked_plan=checked_plan,
                reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
                field_path="route_entry.current_source_work.authority_source_root",
                detail="fixed authority source root does not name the current amendment",
            )

    for terminal in account.member_terminals:
        if type(terminal) is not CompiledExactSectionReplace:
            continue
        occurrence = terminal.occurrence
        formula_account = occurrence.source.formula_account
        if (
            occurrence.source.request != request
            or occurrence.source.request.affecting_work_id != current_amendment_id
            or occurrence.source.request.affected_work_id != current_affected_work_id
        ):
            _raise_fixed_date_plan_route_block(
                checked_handoff=checked_handoff,
                checked_plan=checked_plan,
                reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
                field_path="route_entry.current_source_work.occurrence_request",
                detail="W2A occurrence source/work does not join the current route",
            )
        if record is not None and (
            formula_account.source_witness_record_leaf_hash != record.record_leaf_hash
            or formula_account.source_witness_record_leaf_hash
            != record.recompute_leaf_hash()
        ):
            _raise_fixed_date_plan_route_block(
                checked_handoff=checked_handoff,
                checked_plan=checked_plan,
                reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
                field_path="route_entry.current_source_work.formula_witness_record_leaf_hash",
                detail="occurrence formula witness is not the acquired witness record leaf",
            )

    # Report binding: the repaired checked-plan wrapper carries the exact scalar
    # binding.  The route joins it to the local closed/product roots without a
    # second plan-verifier invocation.
    if (
        agreement.closed_input_root != checked_input.closed_input_root
        or agreement.closed_input_root != product.account.closed_input_root
        or agreement.account_root != product.account.account_root
        or agreement.plan_value_root != product.account.plan_value_root
        or (
            type(product) is Produced
            and agreement.plan_value_root != product.plan.plan_value_root
        )
    ):
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.WRONG_CONTEXT,
            field_path="route_entry.report_binding",
            detail="checked plan report does not join its local closed input/product",
        )

    # The outer result is deliberately tested only after live context binding,
    # so a coherent wrong-context unavailable/contradicted plan cannot mask the
    # live-subject error.
    if type(product) is PlanUnavailable:
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.PLAN_UNAVAILABLE,
            field_path="route_entry.outer_result",
            detail="checked fixed-date plan is unavailable",
        )
    if type(product) is PlanContradicted:
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.PLAN_CONTRADICTED,
            field_path="route_entry.outer_result",
            detail="checked fixed-date plan is contradicted",
        )
    if type(product) is not Produced:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_PRODUCT_SPECIES",
            "checked_plan.product",
            "supply Produced, PlanUnavailable, or PlanContradicted",
        )

    # Upstream and non-positive residuals retain every denominator.  A positive subset is not a selected
    # transition when any non-positive member or upstream residual exists.
    if account.coverage.upstream_residual_terminal_total != 0 or account.upstream_residuals:
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.UPSTREAM_RESIDUALS,
            field_path="route_entry.upstream_residuals",
            detail="W2A upstream residual terminals remain in the conserved account",
        )
    if account.coverage.non_positive_terminal_total != 0 or any(
        terminal.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED
        for terminal in account.member_terminals
        if type(terminal) is not CompiledExactSectionReplace
    ):
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.NON_POSITIVE_MEMBERS,
            field_path="route_entry.non_positive_members",
            detail="W2A contains conserved non-positive member terminals",
        )

    if type(product) is not Produced:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_PRODUCED_REQUIRED",
            "checked_plan.product",
            "supply a Produced plan after the outer result gate",
        )
    if type(product.plan) is not FinlandActualEnactedFixedDatePlan:
        _raise_fixed_date_plan_route_admission(
            "FI_FIXED_DATE_PLAN_ROUTE_PLAN_SPECIES",
            "checked_plan.product.plan",
            "supply the exact FinlandActualEnactedFixedDatePlan",
        )
    planned = product.plan

    # The account is checked as a complete population.  Build an index from
    # each checked source relation, then read it in source-coordinate order;
    # never use account storage order as the route's order or repair a mismatch
    # by filtering the population passed to the unchanged seal.
    positive_by_source_order: dict[int, CompiledExactSectionReplace] = {}
    for terminal in account.member_terminals:
        if type(terminal) is not CompiledExactSectionReplace:
            continue
        source_order = terminal.source_relation.source_order
        if source_order in positive_by_source_order:
            _raise_fixed_date_plan_route_block(
                checked_handoff=checked_handoff,
                checked_plan=checked_plan,
                reason=FinlandFixedDatePlanRouteBlockReason.ORDER_MISMATCH,
                field_path="route_entry.order.live_source_relation",
                detail="live W2A source relations contain a duplicate source coordinate",
            )
        positive_by_source_order[source_order] = terminal
    expected_source_orders = frozenset(range(len(population.members)))
    if frozenset(positive_by_source_order) != expected_source_orders:
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.MEMBERSHIP_MISMATCH,
            field_path="route_entry.membership.live_source_coordinates",
            detail="live positive source relations do not cover the complete W2A coordinates",
        )
    live_positive = tuple(
        positive_by_source_order[source_order]
        for source_order in range(len(population.members))
    )
    for source_order, terminal in positive_by_source_order.items():
        if terminal.source_relation.member_effect != population.members[source_order]:
            _raise_fixed_date_plan_route_block(
                checked_handoff=checked_handoff,
                checked_plan=checked_plan,
                reason=FinlandFixedDatePlanRouteBlockReason.MEMBERSHIP_MISMATCH,
                field_path="route_entry.membership.live_source_relation_member",
                detail="live source relation does not join its W2A population coordinate",
            )

    closed_included = tuple(
        relation.terminal
        for relation in checked_input.canonical_relations()
        if type(relation.terminal) is IncludedFixedDateOccurrence
    )
    live_identities = tuple(
        _FixedDatePlanRouteOccurrenceIdentity(
            occurrence_id=terminal.occurrence.occurrence_id,
            replace_action_root=terminal.occurrence.construction.replace_action_root,
        )
        for terminal in live_positive
    )
    planned_identities = tuple(
        _FixedDatePlanRouteOccurrenceIdentity(
            occurrence_id=member.occurrence_id,
            replace_action_root=member.replace_action_root,
        )
        for member in planned.members
    )
    included_identities = tuple(
        _FixedDatePlanRouteOccurrenceIdentity(
            occurrence_id=terminal.occurrence_id,
            replace_action_root=terminal.replace_action_root,
        )
        for terminal in closed_included
    )
    if (
        len(planned_identities) != len(live_identities)
        or len(included_identities) != len(live_identities)
        or tuple(sorted(planned_identities, key=lambda item: (item.occurrence_id, item.replace_action_root)))
        != tuple(sorted(live_identities, key=lambda item: (item.occurrence_id, item.replace_action_root)))
        or tuple(sorted(included_identities, key=lambda item: (item.occurrence_id, item.replace_action_root)))
        != tuple(sorted(live_identities, key=lambda item: (item.occurrence_id, item.replace_action_root)))
    ):
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.MEMBERSHIP_MISMATCH,
            field_path="route_entry.membership",
            detail="plan, Included terminals, and live positive terminals are not a one-to-one pair",
        )

    # Member meaning: paired work identities and explicitly leveled whole-
    # section write regions remain tied to the exact source relation.
    live_by_identity = {
        _FixedDatePlanRouteOccurrenceIdentity(
            occurrence_id=terminal.occurrence.occurrence_id,
            replace_action_root=terminal.occurrence.construction.replace_action_root,
        ): terminal
        for terminal in live_positive
    }
    for member in planned.members:
        member_identity = _FixedDatePlanRouteOccurrenceIdentity(
            occurrence_id=member.occurrence_id,
            replace_action_root=member.replace_action_root,
        )
        terminal = live_by_identity[member_identity]
        occurrence = terminal.occurrence
        if (
            member.affecting_work_id != occurrence.source.request.affecting_work_id
            or member.affected_work_id != occurrence.source.request.affected_work_id
            or member.write_region.address != occurrence.construction.target.address
        ):
            _raise_fixed_date_plan_route_block(
                checked_handoff=checked_handoff,
                checked_plan=checked_plan,
                reason=FinlandFixedDatePlanRouteBlockReason.MEMBERSHIP_MISMATCH,
                field_path="route_entry.member_meaning",
                detail="plan member work, write region, or source relation does not join W2A",
            )
        source_order = terminal.source_relation.source_order
        if member.source_member_order != source_order:
            _raise_fixed_date_plan_route_block(
                checked_handoff=checked_handoff,
                checked_plan=checked_plan,
                reason=FinlandFixedDatePlanRouteBlockReason.ORDER_MISMATCH,
                field_path="route_entry.order.member_source_relation",
                detail="plan member source order does not equal its W2A source relation",
            )
        if source_order < 0 or source_order >= len(population.members):
            _raise_fixed_date_plan_route_block(
                checked_handoff=checked_handoff,
                checked_plan=checked_plan,
                reason=FinlandFixedDatePlanRouteBlockReason.ORDER_MISMATCH,
                field_path="route_entry.order.population_coordinate",
                detail="W2A source relation points outside the live population coordinate range",
            )
        live_member = population.members[source_order]
        if terminal.source_relation.member_effect != live_member:
            _raise_fixed_date_plan_route_block(
                checked_handoff=checked_handoff,
                checked_plan=checked_plan,
                reason=FinlandFixedDatePlanRouteBlockReason.MEMBERSHIP_MISMATCH,
                field_path="route_entry.member_meaning.population_member",
                detail="W2A source relation does not equal its live population member",
            )
        member_reference = live_member.member_reference
        if member_reference is None or member_reference.source_order != source_order:
            _raise_fixed_date_plan_route_block(
                checked_handoff=checked_handoff,
                checked_plan=checked_plan,
                reason=FinlandFixedDatePlanRouteBlockReason.ORDER_MISMATCH,
                field_path="route_entry.order.population_member_reference",
                detail="live population member reference does not carry its source coordinate",
            )

    # Ordered sequence: compare source-order coordinates and paired identities
    # without changing the population that the unchanged seal will consume.
    live_sequence = tuple(
        _FixedDatePlanRouteOrderRow(
            source_order=terminal.source_relation.source_order,
            occurrence=_FixedDatePlanRouteOccurrenceIdentity(
                occurrence_id=terminal.occurrence.occurrence_id,
                replace_action_root=terminal.occurrence.construction.replace_action_root,
            ),
        )
        for terminal in live_positive
    )
    plan_sequence = tuple(
        _FixedDatePlanRouteOrderRow(
            source_order=member.source_member_order,
            occurrence=_FixedDatePlanRouteOccurrenceIdentity(
                occurrence_id=member.occurrence_id,
                replace_action_root=member.replace_action_root,
            ),
        )
        for member in planned.members
    )
    if plan_sequence != live_sequence:
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.ORDER_MISMATCH,
            field_path="route_entry.order",
            detail="checked plan sequence does not equal the live source-order sequence",
        )

    # Instant/profile: bind the exact first profile, policy observation, one
    # wave and its qualified law-wide date.  Event, migration and contribution
    # arms remain the constructor-owned empty arms.
    observation_reasons = {
        observation.proposition: observation.reason_code
        for observation in checked_input.population_observations
    }
    if (
        planned.profile_id != FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE.profile_id
        or planned.profile_root != checked_input.profile_root
        or planned.policy_root != checked_input.policy_root
        or observation_reasons[
            FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE
        ]
        is not FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_ADMITTED
        or observation_reasons[
            FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY
        ]
        is not FinlandActualEnactedFixedDateClosureReason.POLICY_ADMITTED
        or len(planned.waves) != 1
        or not planned.members
        or planned.waves[0].member_refs
        != tuple(member.member_ref for member in planned.members)
        or qualification is None
        or type(qualification) is not FixedEntryIntoForceQualification
        or qualification.qualification_status is not FixedEntryIntoForceQualificationStatus.QUALIFIED
        or qualification.authority is None
        or type(qualification.authority) is not FixedEntryIntoForceAuthority
        or temporal_authority.fixed_entry_into_force_authority is None
        or type(temporal_authority.fixed_entry_into_force_authority)
        is not FixedEntryIntoForceAuthority
        or qualification.authority != temporal_authority.fixed_entry_into_force_authority
        or type(temporal_authority.effective_date) is not date
        or checked_input.law_wide_effective_date != temporal_authority.effective_date.isoformat()
        or qualification.authority.effective_date != temporal_authority.effective_date
        or planned.waves[0].effective_dates != (temporal_authority.effective_date.isoformat(),)
        or any(
            member.effective_date != temporal_authority.effective_date.isoformat()
            for member in planned.members
        )
        or checked_input.whole_work_programme
        is not FinlandPlanComputationStatus.NOT_COMPUTED
        or checked_input.base_origin is not FinlandPlanComputationStatus.NOT_COMPUTED
        or product.account.event_population_root != checked_input.event_population_root
        or product.account.migration_population_root
        != checked_input.migration_population_root
        or product.account.committed_contribution_population_root
        != checked_input.committed_contribution_population_root
    ):
        _raise_fixed_date_plan_route_block(
            checked_handoff=checked_handoff,
            checked_plan=checked_plan,
            reason=FinlandFixedDatePlanRouteBlockReason.INSTANT_MISMATCH,
            field_path="route_entry.instant_profile",
            detail="plan profile, policy, wave, or fixed-date authority does not join current context",
        )


def _require_structural_replace_consumer_agreement_binding(
    *,
    consumer_check: "FinlandStructuralReplaceConsumerAgreement",
    consumer_result: "FinlandStructuralReplaceConsumerResult",
    checked_transition_root: str,
) -> None:
    """Bind the final consumer agreement to the exact install candidates."""

    from lawvm.finland.structural_replace_transition_consumer import (
        FinlandStructuralReplaceConsumerAccount,
        FinlandStructuralReplaceConsumerBlocked,
        ReplaceSuccessorInput,
    )

    expected_result_root = (
        consumer_result.account_root
        if type(consumer_result) is FinlandStructuralReplaceConsumerAccount
        else consumer_result.blocked_root
        if type(consumer_result) is FinlandStructuralReplaceConsumerBlocked
        else None
    )
    if (
        expected_result_root is None
        or consumer_check.result_root != expected_result_root
        or consumer_check.checked_transition_root != checked_transition_root
    ):
        raise ValueError(
            "FI_STRUCTURAL_REPLACE_CONSUMER_AGREEMENT_UNBOUND: "
            "consumer check result does not bind the supplied bodies"
        )
    if type(consumer_result) is FinlandStructuralReplaceConsumerAccount:
        for disposition in consumer_result.dispositions:
            if (
                type(disposition) is ReplaceSuccessorInput
                and disposition.resolved_target_path
                != disposition.subject.target.address.path
            ):
                raise ValueError(
                    "FI_STRUCTURAL_REPLACE_CONSUMER_AGREEMENT_UNBOUND: "
                    "install candidate canonical address differs from declared target"
                )


def _accepted_route_should_use_vts_side_repeal_only(
    *,
    amendment_id: str,
    parent_id: str,
    parent_title: str,
    source_title: str,
    johto: str,
    amendment_edge_kind: str,
    source_model: AmendmentSourceModel,
    strict_profile: StrictProfile | None,
) -> bool:
    """Detect accepted routes whose only parent effect is a VTS side repeal."""
    try:
        source_year = int(str(amendment_id).split("/", 1)[0])
    except (TypeError, ValueError, IndexError):
        return False
    cited_ids = tuple(johtolause_cited_target_ids(johto, source_year))
    if amendment_edge_kind == "source_vts_explicit":
        if parent_id in cited_ids:
            return False
    elif not _single_target_title_names_other_statute(source_title, parent_title):
        return False
    elif cited_ids:
        return False
    return bool(
        source_model.extract_vts_cross_statute_repeals(
            parent_id=parent_id,
            parent_title=parent_title,
            strict_profile=strict_profile,
            skipped_targets_out=None,
        )
    )


@dataclass(frozen=True, slots=True)
class SelectedPartitionOrdinaryRouting:
    """Custody-first routing for selected-family partition Agreement rows."""

    strip_selected_from_ordinary: bool


def route_selected_partition_ordinary_ops(
    *,
    selected_operation_count: int,
    member_effect_inputs_present: bool,
    source_compilation_history_account_count: int,
    draft_sink_requested: bool,
) -> SelectedPartitionOrdinaryRouting:
    """Choose ordinary-stream routing after selected-family partition Agreement.

    Required checked custody is established before any strip-or-retain choice.
    Missing custody raises rather than retaining selected operations in the
    ordinary list. When checked custody exists, selected-family ops are always
    stripped from the ordinary compile/apply stream — draft observer sinks must
    not re-widen that population (observation stays on the checked spine /
    canonical stage capture).
    """

    if type(selected_operation_count) is not int or selected_operation_count < 0:
        raise TypeError("selected_operation_count must be a non-negative int")
    if type(member_effect_inputs_present) is not bool:
        raise TypeError("member_effect_inputs_present must be bool")
    if (
        type(source_compilation_history_account_count) is not int
        or source_compilation_history_account_count < 0
    ):
        raise TypeError(
            "source_compilation_history_account_count must be a non-negative int"
        )
    if type(draft_sink_requested) is not bool:
        raise TypeError("draft_sink_requested must be bool")
    has_selected_checked_custody = (
        member_effect_inputs_present
        or source_compilation_history_account_count > 0
    )
    if selected_operation_count > 0 and not has_selected_checked_custody:
        raise RuntimeError(
            "FI_SELECTED_PARTITION_CUSTODY_LOSS: "
            "partition Agreement selected occurrences without a "
            "checked member-effect spine or retained "
            "source-compilation history account"
        )
    _ = draft_sink_requested  # Observer arming must not alter ordinary ops.
    return SelectedPartitionOrdinaryRouting(
        strip_selected_from_ordinary=has_selected_checked_custody
    )


def process_muutoslaki(
    request: ProcessAmendmentRequest,
    sinks: ProcessAmendmentSinks | None = None,
) -> PhaseResult[ReplayState]:
    """Process one amendment through the typed amendment-processing boundary."""

    with fi_amendment_cache_scope():
        source_formula_request = request.source_formula_occurrence_request
        source_formula_output = (
            None if sinks is None else sinks.source_formula_occurrence_results_out
        )
        terminal_detail = (
            "source formula occurrence was not produced by the "
            "completed process path"
        )
        selected_binding = None
        if request.compiler_source_handoff is not None:
            from lawvm.finland.compiler_source_selection.process_handoff import (
                complete_selected_binding_for_exception,
                mirror_selected_account_to_sink,
                seed_selected_compilation_binding,
            )
            from lawvm.finland.compiler_source_selection.selected_compilation_account import (
                SelectedSourceCompilationOutcome,
            )
            from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
                SelectedCompilerSourceCompilationFailure,
            )

            selected_binding = seed_selected_compilation_binding(
                request.compiler_source_handoff,
                amendment_id=request.amendment_id,
                parent_id=request.parent_id,
            )
        selected_accounts_sink = (
            None
            if sinks is None
            else sinks.selected_compiler_source_compilation_accounts_out
        )
        try:
            process_call = resolve_process_amendment_call(request, sinks)
            if (
                selected_binding is not None
                and process_call.selected_compilation_binding_out is not None
            ):
                process_call.selected_compilation_binding_out.append(selected_binding)
            result = process_muutoslaki_resolved(process_call)
        except Exception as upstream_error:
            try:
                complete_finland_source_formula_occurrence_slot(
                    source_formula_request,
                    source_formula_output,
                    detail=terminal_detail,
                )
            # Cleanup failure becomes a named note while the original process
            # exception remains the raised result.
            # lawvm-failloud: note attachment cannot mask the upstream error.
            except BaseException as cleanup_error:
                attach_source_formula_cleanup_note(
                    upstream_error,
                    cleanup_error,
                )
            if selected_binding is not None:
                from lawvm.finland.compiler_source_selection.process_handoff import (
                    complete_selected_binding_for_exception,
                    mirror_selected_account_to_sink,
                )
                from lawvm.finland.compiler_source_selection.selected_compilation_account import (
                    SelectedSourceCompilationOutcome,
                )
                from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
                    SelectedCompilerSourceCompilationFailure,
                )

                if type(upstream_error) is SelectedCompilerSourceCompilationFailure:
                    if selected_binding.account is None:
                        selected_binding.account = upstream_error.account
                        selected_binding.unpublished_terminal = None
                    mirror_selected_account_to_sink(
                        selected_binding, selected_accounts_sink
                    )
                    raise
                if isinstance(
                    upstream_error,
                    (
                        FinlandFixedDatePlanRouteBlocked,
                        FinlandFixedDatePlanRouteAdmissionError,
                        FinlandFixedDatePlanRouteDisagreement,
                        FinlandActualEnactedFixedDateClosureAdmissionError,
                        FinlandCompiledExactSectionReplaceHandoffDisagreement,
                        FinlandCompiledExactSectionReplaceUnknownVerificationResult,
                        AssertionError,
                        KeyError,
                        TypeError,
                        IndexError,
                        AttributeError,
                        RuntimeError,
                        OSError,
                    ),
                ):
                    # Typed fixed-date route refusals are not compilation
                    # failures: complete the still-open attempt for total
                    # seed->terminal accounting, then propagate the original
                    # surface so route consumers keep the advertised block.
                    complete_selected_binding_for_exception(
                        selected_binding, upstream_error
                    )
                    mirror_selected_account_to_sink(
                        selected_binding, selected_accounts_sink
                    )
                    raise
                if (
                    type(upstream_error) is ValueError
                    and "FI_EXPRESSION_SOURCE_PAIR_GAP_CONFLICT" in str(upstream_error)
                ):
                    selected_binding.unpublished_terminal = None
                    account = selected_binding.complete(
                        outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
                        detail=str(upstream_error)[:400],
                    )
                else:
                    account = complete_selected_binding_for_exception(
                        selected_binding, upstream_error
                    )
                mirror_selected_account_to_sink(
                    selected_binding, selected_accounts_sink
                )
                raise SelectedCompilerSourceCompilationFailure(
                    account=account,
                    staged_result=selected_binding.staged_result,
                    read_account=selected_binding.read_account,
                    detail=account.detail,
                ) from upstream_error
            raise
        try:
            complete_finland_source_formula_occurrence_slot(
                source_formula_request,
                source_formula_output,
                detail=terminal_detail,
            )
        except Exception as cleanup_error:
            result = _record_source_formula_cleanup_failure(
                result,
                error=cleanup_error,
                amendment_id=request.amendment_id,
            )
        if (
            selected_binding is not None
            and selected_binding.account is not None
            and type(result) is FinlandProcessPhaseResult
        ):
            from lawvm.finland.compiler_source_selection.process_handoff import (
                mirror_selected_account_to_sink,
            )

            mirror_selected_account_to_sink(
                selected_binding, selected_accounts_sink
            )
            if not result.selected_compiler_source_compilation_accounts:
                result = FinlandProcessPhaseResult(
                    output=result.output,
                    findings=result.findings(),
                    temporal_events=result.temporal_events,
                    migration_events=result.migration_events,
                    source_effects=result.source_effects,
                    effect_relations=result.effect_relations,
                    effect_lifecycle_events=result.effect_lifecycle_events,
                    expected_source_waves=result.expected_source_waves,
                    checked_transition_history_evidence=(
                        result.checked_transition_history_evidence
                    ),
                    composition_process_evidence=(
                        result.composition_process_evidence
                    ),
                    source_formula_construction_accounts=(
                        result.source_formula_construction_accounts
                    ),
                    selected_compiler_source_compilation_accounts=(
                        selected_binding.account,
                    ),
                    parser_operation_partition_results=(
                        result.parser_operation_partition_results
                    ),
                    original_operation_capture_refusal_accounts=(
                        result.original_operation_capture_refusal_accounts
                    ),
                    parent_source_slots=result.parent_source_slots,
                    source_compilation_history_accounts=(
                        result.source_compilation_history_accounts
                    ),
                    amendment_vertical_shadow_observations=(
                        result.amendment_vertical_shadow_observations
                    ),
                )
        return result


# Pinned-case proof carriers are immutable and may be visited repeatedly by the
# process-local admission graph.  Scope traversal-local validation reuse to one
# amendment call; no validation result survives into the next amendment or
# becomes replay authority.
@validation_traversal_boundary
def process_muutoslaki_resolved(
    process_call: ResolvedProcessAmendmentCall,
    *,
    parser_denominator_receiving_results_out: (
        list[FinlandParserDenominatorReceivingResult] | None
    ) = None,
    parser_denominator_eligibility_observer: (
        FinlandParserDenominatorEligibilityObserver | None
    ) = None,
) -> PhaseResult[ReplayState]:
    """Process one amendment statute end-to-end.

    Returns a ``PhaseResult`` where:
    - ``output`` is the updated replay state after applying this amendment;
    - ``findings`` carry source pathologies, elaboration observations, replay
      warnings/rejections, and failed-op obligations;
    - ``temporal_events`` carry timeline/PIT selection evidence, not a
      serving permit.
    """

    selected_binding = None
    selected_accounts_sink = (
        process_call.selected_compiler_source_compilation_accounts_out
    )
    if process_call.compiler_source_handoff is not None:
        from lawvm.finland.compiler_source_selection.process_handoff import (
            complete_selected_binding_for_exception,
            mirror_selected_account_to_sink,
            seed_selected_compilation_binding,
        )
        from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
            SelectedCompilerSourceCompilationFailure,
        )

        binding_out = process_call.selected_compilation_binding_out
        if binding_out and len(binding_out) == 1:
            selected_binding = binding_out[0]
        else:
            selected_binding = seed_selected_compilation_binding(
                process_call.compiler_source_handoff,
                amendment_id=process_call.amendment_id,
                parent_id=process_call.parent_id,
            )
            if binding_out is not None and len(binding_out) == 0:
                binding_out.append(selected_binding)
    try:
        return _process_muutoslaki_resolved_body(
            process_call,
            parser_denominator_receiving_results_out=(
                parser_denominator_receiving_results_out
            ),
            parser_denominator_eligibility_observer=(
                parser_denominator_eligibility_observer
            ),
            selected_binding=selected_binding,
        )
    except Exception as upstream_error:
        if selected_binding is None:
            raise
        from lawvm.finland.compiler_source_selection.process_handoff import (
            complete_selected_binding_for_exception,
            mirror_selected_account_to_sink,
        )
        from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
            SelectedCompilerSourceCompilationFailure,
        )

        if type(upstream_error) is SelectedCompilerSourceCompilationFailure:
            if selected_binding.account is None:
                selected_binding.account = upstream_error.account
                selected_binding.unpublished_terminal = None
            mirror_selected_account_to_sink(
                selected_binding, selected_accounts_sink
            )
            raise
        account = complete_selected_binding_for_exception(
            selected_binding, upstream_error
        )
        mirror_selected_account_to_sink(selected_binding, selected_accounts_sink)
        if isinstance(
            upstream_error,
            (
                FinlandFixedDatePlanRouteBlocked,
                FinlandFixedDatePlanRouteAdmissionError,
                FinlandFixedDatePlanRouteDisagreement,
                FinlandActualEnactedFixedDateClosureAdmissionError,
                FinlandCompiledExactSectionReplaceHandoffDisagreement,
                FinlandCompiledExactSectionReplaceUnknownVerificationResult,
                AssertionError,
                KeyError,
                TypeError,
                IndexError,
                AttributeError,
                RuntimeError,
                OSError,
            ),
        ):
            # Typed fixed-date route refusals keep their original surface
            # after accounting; they are not compilation failures.
            raise
        raise SelectedCompilerSourceCompilationFailure(
            account=account,
            staged_result=selected_binding.staged_result,
            read_account=selected_binding.read_account,
            detail=account.detail,
        ) from upstream_error


def _process_muutoslaki_resolved_body(
    process_call: ResolvedProcessAmendmentCall,
    *,
    parser_denominator_receiving_results_out: (
        list[FinlandParserDenominatorReceivingResult] | None
    ) = None,
    parser_denominator_eligibility_observer: (
        FinlandParserDenominatorEligibilityObserver | None
    ) = None,
    selected_binding: "SelectedCompilationAttemptBinding | None" = None,
) -> PhaseResult[ReplayState]:
    """Process one amendment statute end-to-end (internal body)."""

    if (
        parser_denominator_receiving_results_out is not None
        and type(parser_denominator_receiving_results_out) is not list
    ):
        raise TypeError(
            "parser_denominator_receiving_results_out must be exactly list"
        )
    if (
        parser_denominator_eligibility_observer is not None
        and type(parser_denominator_eligibility_observer)
        is not FinlandParserDenominatorEligibilityObserver
    ):
        raise TypeError(
            "parser_denominator_eligibility_observer must be exactly "
            "FinlandParserDenominatorEligibilityObserver"
        )
    amendment_id = process_call.amendment_id
    amendment_edge_kind = process_call.amendment_edge_kind
    state = process_call.state
    retain_composition_process_evidence = (
        process_call.retain_history_composition_process_evidence
    )
    parent_source_slot = process_call.parent_source_slot
    if parent_source_slot is not None:
        from lawvm.finland.checked_transition_history_ingress import FinlandParentSourcePlanSlot

        if type(parent_source_slot) is not FinlandParentSourcePlanSlot:
            raise TypeError("FINLAND_PARENT_SOURCE_SLOT_TYPE: require the exact plan slot")
        if (
            not retain_composition_process_evidence
            or parent_source_slot.source_work_id != process_call.amendment_id
            or parent_source_slot.source_parent_id != process_call.parent_id
            or parent_source_slot.edge_kind != process_call.amendment_edge_kind
            or parent_source_slot.source_formula_request
            is not process_call.source_formula_occurrence_request
        ):
            raise ValueError(
                "FINLAND_PARENT_SOURCE_SLOT_CALL_MISMATCH: preserve the actual "
                "retained call work pair, edge kind, and observation request"
            )
    composition_snapshots = OwnedStateSnapshots()
    composition_initial_snapshot = (
        composition_snapshots.capture(state.ir)
        if retain_composition_process_evidence
        else None
    )
    composition_member_evidence: list[AppliedGroupMemberEvidence] | None = (
        [] if retain_composition_process_evidence else None
    )
    composition_member_emission_captures: list[
        FiAppliedMemberEmissionCapture
    ] | None = ([] if retain_composition_process_evidence else None)
    from lawvm.finland.subsection_context_account import (
        SubsectionReplaceCompileEvidenceBundle,
    )
    # Main-fold only: process-local preparation evidence for the Approach A
    # carried-context account. Observer compiles must not populate this.
    subsection_context_compile_evidence: list[SubsectionReplaceCompileEvidenceBundle] = []
    sparse_replay_prefix = None
    ctx = process_call.ctx
    replay_mode = process_call.replay_mode
    compiled_ops_out = process_call.compiled_ops_out
    lo_ops_out = process_call.lo_ops_out
    parent_id = process_call.parent_id
    source_formula_request = process_call.source_formula_occurrence_request
    source_formula_sink = process_call.source_formula_occurrence_sink
    parser_operation_partition_results_out = process_call.parser_operation_partition_results_out
    normalization_capture_out = process_call.normalization_capture_out
    if normalization_capture_out is not None:
        if type(normalization_capture_out) is not list:
            raise TypeError("normalization capture sink must be exactly list")
        if normalization_capture_out or normalization_capture_out is parser_operation_partition_results_out:
            raise ValueError("normalization capture requires a separate empty sink")
    if parser_operation_partition_results_out is not None:
        if type(parser_operation_partition_results_out) is not list:
            raise TypeError("parser operation partition result sink must be exactly list")
        if parser_operation_partition_results_out:
            raise ValueError("parser operation partition result sink must start empty")
    if (
        parser_denominator_receiving_results_out is not None
        and source_formula_sink is not None
        and parser_denominator_receiving_results_out
        is source_formula_sink.output
    ):
        raise ValueError(
            "FI_PARSER_DENOMINATOR_RECEIVING_SINK_ALIAS: "
            "receiving results require an independent process-local list"
        )
    if source_formula_request is not None and source_formula_sink is not None:
        validate_finland_source_formula_occurrence_request(source_formula_request)
        source_formula_sink.seed(source_formula_request)
    source_formula_request_for_route = (
        source_formula_request
        if source_formula_request is not None
        and source_formula_request.matches_route(
            amendment_id=amendment_id,
            parent_id=parent_id,
        )
        else None
    )
    if (
        source_formula_request is not None
        and source_formula_request_for_route is None
        and source_formula_sink is not None
    ):
        source_formula_sink.replace(
            source_formula_request,
            build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_PROFILE_INVALID,
                detail="source formula request route does not match this process call",
            ),
        )
    strict_profile = process_call.strict_profile
    chapter_seed_skip = process_call.chapter_seed_skip
    corpus = process_call.corpus
    future_repeals = process_call.future_repeals
    regex_recognition_coverage_out = process_call.regex_recognition_coverage_out
    mutation_events_out = process_call.mutation_events_out
    write_audits_out = process_call.write_audits_out
    write_receipts_out = process_call.write_receipts_out
    migration_events_out = process_call.migration_events_out
    canonical_op_stages = process_call.canonical_op_stages
    member_effect_populations_out = process_call.member_effect_populations_out
    replace_attempt_populations_out = process_call.replace_attempt_populations_out
    structural_replace_transition_populations_out = (
        process_call.structural_replace_transition_populations_out
    )
    structural_replace_consumer_accounts_out = (
        process_call.structural_replace_consumer_accounts_out
    )
    e2_shadow_histories_out = process_call.e2_shadow_histories_out
    source_group_binding_results_out = (
        process_call.source_group_binding_results_out
    )
    ordinary_candidate_dossiers_out = (
        process_call.ordinary_candidate_dossiers_out
    )
    ordinary_candidate_dossier_for_apply: FiOrdinaryCandidateDossier | None = None
    source_witness_projections_out = (
        process_call.source_witness_projections_out
    )
    source_read_results_out = process_call.source_read_results_out
    draft_candidate_accounts_out = process_call.draft_candidate_accounts_out
    draft_closed_label_accounts_out = (
        process_call.draft_closed_label_accounts_out
    )
    draft_label_attestation_verifications_out = (
        process_call.draft_label_attestation_verifications_out
    )
    draft_candidate_population_qualifications_out = (
        process_call.draft_candidate_population_qualifications_out
    )
    draft_candidate_apply_joins_out = process_call.draft_candidate_apply_joins_out
    draft_repeated_shadow_output_sink = process_call.draft_repeated_shadows_out
    promotion_dossier_projection_results_out = (
        process_call.promotion_dossier_projection_results_out
    )
    draft_admitted_attempts_out = process_call.draft_admitted_attempts_out
    draft_local_transition_commits_out = (
        process_call.draft_local_transition_commits_out
    )
    draft_main_fold_publications_out = (
        process_call.draft_main_fold_publications_out
    )
    promotion_apply_occurrences_out = (
        process_call.promotion_apply_occurrences_out
    )
    ordinary_apply_subject_crosswalk_rejections_out = (
        process_call.ordinary_apply_subject_crosswalk_rejections_out
    )
    promotion_apply_terminal_residuals_out = (
        process_call.promotion_apply_terminal_residuals_out
    )
    fi_creation_observations_out = process_call.fi_creation_observations_out
    fi_creation_canonical_members_out = (
        process_call.fi_creation_canonical_members_out
    )
    draft_repeated_shadows_out: (
        "list[FiDryRunTransitionVerificationResult] | None"
    ) = (
        []
        if (
            draft_admitted_attempts_out is not None
            or draft_local_transition_commits_out is not None
            or draft_main_fold_publications_out is not None
            or promotion_dossier_projection_results_out is not None
        )
        else draft_repeated_shadow_output_sink
    )
    draft_transition_context = process_call.draft_transition_context
    draft_transition_selection = process_call.draft_transition_selection
    draft_authorization_assessment_output_sink = (
        process_call.draft_authorization_assessments_out
    )
    runtime = build_process_runtime(process_call)
    amendment_temporal_events = runtime.amendment_temporal_events
    process_findings = runtime.process_findings
    _run_process_stage(
        "fi.process.runtime",
        lambda: runtime,
        process_findings=process_findings,
        parent_id=parent_id,
        amendment_id=amendment_id,
    )
    compat_failed_ops = runtime.compat_failed_ops
    compat_source_pathologies = runtime.compat_source_pathologies
    compat_elaboration_observations = runtime.compat_elaboration_observations
    compat_sparse_slot_bindings = runtime.compat_sparse_slot_bindings
    compat_sparse_leftovers = runtime.compat_sparse_leftovers
    commencement_expiry_override_notes = runtime.commencement_expiry_override_notes
    vts_skipped_targets = runtime.vts_skipped_targets
    effective_restructure_plans_out = runtime.effective_restructure_plans_out
    processed_amendment_titles = runtime.processed_amendment_titles

    finding_recorder = runtime.finding_recorder
    record_process_finding = runtime.record_process_finding
    corpus = runtime.corpus
    migration_ledger = runtime.migration_ledger
    migration_ledger_initial_len = runtime.migration_ledger_initial_len
    result_builder = runtime.result_builder
    result_builder.parent_source_slots = (
        () if parent_source_slot is None else (parent_source_slot,)
    )
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        maintained_selected_family_requirement_set,
    )

    maintained_requirement = maintained_selected_family_requirement_set(
        amendment_id=amendment_id,
        parent_id=parent_id,
    )
    if _maintained_selected_family_missing_binding_blocks(
        amendment_id=amendment_id,
        parent_id=parent_id,
        compiler_source_handoff=process_call.compiler_source_handoff,
    ):
        from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
            MAINTAINED_BINDING_MISSING_FINDING_KIND,
            MaintainedSelectedFamilyBindingMissingV0,
        )

        missing = MaintainedSelectedFamilyBindingMissingV0.build(
            amendment_id=amendment_id,
            parent_id=parent_id,
            detail=(
                "maintained selected-family requirement applies, but the "
                "complete FinlandSelectedFamilyProcessHandoffBundle is absent "
                "(missing handoff or bare staged admission only); caller "
                "outside-profile disclosure and optional formula-request "
                "custody do not waive the obligation; predecessor member "
                "meaning and selected-family fold stay withheld"
            ),
            evidence_refs=(amendment_id, parent_id),
        )
        process_findings.append(
            Finding(
                kind=MAINTAINED_BINDING_MISSING_FINDING_KIND,
                role="obligation",
                stage="amendment_vertical_observation",
                source_statute=amendment_id,
                blocking=True,
                detail={
                    "code": missing.code,
                    "parent_id": missing.parent_id,
                    "terminal_id": missing.terminal_id,
                    "detail": missing.detail,
                    "evidence_refs": missing.evidence_refs,
                    "strict_disposition": "block",
                    "explicit_outside_selected_family_compatibility": (
                        process_call.explicit_outside_selected_family_compatibility
                    ),
                    "complete_maintained_handoff": False,
                },
            )
        )
        # Complete any already-seeded selected-compilation slot before the
        # early finish so seed→terminal accounting stays total.
        if selected_binding is not None and selected_binding.account is None:
            from lawvm.finland.compiler_source_selection.process_handoff import (
                mirror_selected_account_to_sink,
            )
            from lawvm.finland.compiler_source_selection.selected_compilation_account import (
                SelectedSourceCompilationOutcome,
                complete_open_selected_compilation_account,
            )

            withheld_detail = (
                "maintained selected-family obligation lacks complete "
                "FinlandSelectedFamilyProcessHandoffBundle custody; "
                "selected compilation withheld"
            )
            if selected_binding.unpublished_terminal is None:
                staged_refusal = complete_open_selected_compilation_account(
                    selected_binding.slot,
                    outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
                    detail=withheld_detail,
                    staged_result=selected_binding.staged_result,
                    read_account=selected_binding.read_account,
                )
                selected_binding.stage_terminal(staged_refusal)
            staged_terminal = selected_binding.unpublished_terminal
            if staged_terminal is None:
                raise RuntimeError(
                    "maintained missing-binding refusal must stage a "
                    "selected-compilation terminal before finish"
                )
            result_builder.selected_compiler_source_compilation_accounts = (
                staged_terminal,
            )
            finished = _finish_process_amendment(
                state,
                result_builder=result_builder,
                process_findings=process_findings,
                parent_id=parent_id,
                amendment_id=amendment_id,
            )
            selected_binding.publish_staged_terminal()
            mirror_selected_account_to_sink(
                selected_binding,
                process_call.selected_compiler_source_compilation_accounts_out,
            )
            return finished
        return _finish_process_amendment(
            state,
            result_builder=result_builder,
            process_findings=process_findings,
            parent_id=parent_id,
            amendment_id=amendment_id,
        )
    if maintained_requirement is None:
        # Genuine outside pair: return bounded compatibility disposition
        # through the owned amendment-vertical observation finding. Caller
        # disclosure is recorded and remains non-authorizing.
        from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
            OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND,
            OutsideSelectedFamilyCompatibilityDispositionV0,
        )

        disclosed = process_call.explicit_outside_selected_family_compatibility
        outside = OutsideSelectedFamilyCompatibilityDispositionV0.build(
            amendment_id=amendment_id,
            parent_id=parent_id,
            explicit_outside_selected_family_compatibility=disclosed,
            detail=(
                "maintained_selected_family_requirement_set reports no "
                "bounded maintained claim for this amendment/parent pair; "
                "retained compatibility disposition returned with "
                f"caller disclosure={disclosed}; disclosure does not mint "
                "unit authority"
            ),
            evidence_refs=(amendment_id, parent_id),
        )
        process_findings.append(
            Finding(
                kind=OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND,
                role="observation",
                stage="amendment_vertical_observation",
                source_statute=amendment_id,
                blocking=False,
                detail={
                    "code": outside.code,
                    "parent_id": outside.parent_id,
                    "terminal_id": outside.terminal_id,
                    "detail": outside.detail,
                    "evidence_refs": outside.evidence_refs,
                    "maintained_requirement_membership": False,
                    "explicit_outside_selected_family_compatibility": (
                        outside.explicit_outside_selected_family_compatibility
                    ),
                    "complete_maintained_handoff": False,
                    "strict_disposition": "info",
                },
            )
        )
    draft_candidate_sink_start = (
        len(draft_candidate_accounts_out)
        if draft_candidate_accounts_out is not None
        else 0
    )
    draft_candidate_apply_join_sink_start = (
        len(draft_candidate_apply_joins_out)
        if draft_candidate_apply_joins_out is not None
        else 0
    )
    draft_repeated_shadow_sink_start = (
        len(draft_repeated_shadows_out)
        if draft_repeated_shadows_out is not None
        else 0
    )
    draft_admission_terminal_emitted = False
    draft_local_commit_terminal_emitted = False
    draft_repeated_shadow_terminal_emitted = False
    draft_publication_terminal_emitted = False

    def append_draft_admission_terminal(
        result: "FiLocalAdmissionResult",
    ) -> None:
        nonlocal draft_admission_terminal_emitted
        if draft_admitted_attempts_out is None:
            return
        draft_admitted_attempts_out.append(result)
        draft_admission_terminal_emitted = True

    def append_draft_local_commit_terminal(
        result: "FiLocalCommitResult",
    ) -> None:
        nonlocal draft_local_commit_terminal_emitted
        if draft_local_transition_commits_out is None:
            return
        draft_local_transition_commits_out.append(result)
        draft_local_commit_terminal_emitted = True

    def append_draft_main_fold_publication_terminal(
        result: "FiMainFoldPublicationResult",
    ) -> None:
        nonlocal draft_publication_terminal_emitted
        if draft_main_fold_publications_out is None:
            return
        draft_main_fold_publications_out.append(result)
        draft_publication_terminal_emitted = True

    def append_draft_execution_terminal_if_unowned(diagnostic: str) -> None:
        """Conserve each requested pilot execution sink across every exit."""

        from lawvm.finland.fi_substitutions_occurrence import FI_DRAFT_AMENDING_WORK_ID

        if amendment_id != FI_DRAFT_AMENDING_WORK_ID:
            return
        from lawvm.finland.fi_local_execution_admission import (
            FiLocalAdmissionRejected,
            FiLocalAdmissionRejectionCode,
        )
        from lawvm.finland.fi_dry_run_shadow import (
            FiRepeatedShadowRejected,
            FiRepeatedShadowRejectionCode,
        )

        rejection = FiLocalAdmissionRejected(
            code=(
                FiLocalAdmissionRejectionCode
                .UPSTREAM_VERIFICATION_REJECTED
            ),
            diagnostic=diagnostic[:400],
        )
        if not draft_admission_terminal_emitted:
            append_draft_admission_terminal(rejection)
        if not draft_local_commit_terminal_emitted:
            append_draft_local_commit_terminal(rejection)
        if not draft_publication_terminal_emitted:
            append_draft_main_fold_publication_terminal(rejection)
        if not draft_repeated_shadow_terminal_emitted:
            append_draft_repeated_shadow(
                FiRepeatedShadowRejected(
                    code=FiRepeatedShadowRejectionCode.INPUT_MISMATCH,
                    diagnostic=diagnostic[:400],
                )
            )

    def append_draft_repeated_shadow(
        result: "FiDryRunTransitionVerificationResult",
    ) -> None:
        nonlocal draft_repeated_shadow_terminal_emitted
        if draft_repeated_shadows_out is None:
            return
        draft_repeated_shadows_out.append(result)
        draft_repeated_shadow_terminal_emitted = True
        if (
            draft_repeated_shadow_output_sink is not None
            and draft_repeated_shadow_output_sink
            is not draft_repeated_shadows_out
        ):
            draft_repeated_shadow_output_sink.append(result)
        if promotion_dossier_projection_results_out is not None:
            from lawvm.finland.fi_dry_run_shadow import (
                FiDryRunTransitionVerified,
                FiRepeatedShadowRejected,
                project_fi_draft_promotion_dossier,
            )
            from lawvm.core.promotion_chain_carriers.transition_account_validation import (
                TransitionAccountPreflightResult,
            )

            if type(result) is FiDryRunTransitionVerified:
                promotion_dossier_projection_results_out.append(
                    project_fi_draft_promotion_dossier(result)
                )
            else:
                if not isinstance(
                    result,
                    (
                        FiRepeatedShadowRejected,
                        TransitionAccountPreflightResult,
                    ),
                ):
                    raise AssertionError("invariant violated: isinstance(result, (FiRepeatedShadowRejected, TransitionAccountPreflightResult))")
                promotion_dossier_projection_results_out.append(result)
    draft_closed_label_sink_start = (
        len(draft_closed_label_accounts_out)
        if draft_closed_label_accounts_out is not None
        else 0
    )
    draft_label_verification_sink_start = (
        len(draft_label_attestation_verifications_out)
        if draft_label_attestation_verifications_out is not None
        else 0
    )
    pipeline_specs = validate_elaboration_pipeline(PROCESS_AMENDMENT_PIPELINE)
    emit_elaboration_pipeline_observation(
        process_findings,
        rule_ids=tuple(spec.rule_id for spec in pipeline_specs),
        source_statute=parent_id,
        amendment_id=amendment_id,
        pipeline_family="process_amendment",
        stage="process",
    )
    draft_qualification_output_sink = (
        draft_candidate_population_qualifications_out
    )
    draft_authorization_assessment_sink = (
        []
        if draft_repeated_shadows_out is not None
        else draft_authorization_assessment_output_sink
    )
    draft_authorization_assessment_sink_start = (
        len(draft_authorization_assessment_sink)
        if draft_authorization_assessment_sink is not None
        else 0
    )
    draft_authorization_assessment_emitted = False
    draft_qualification_sink = (
        []
        if (
            draft_candidate_apply_joins_out is not None
            or draft_repeated_shadows_out is not None
            or draft_admitted_attempts_out is not None
            or draft_local_transition_commits_out is not None
            or draft_main_fold_publications_out is not None
            or draft_authorization_assessment_sink is not None
        )
        else draft_qualification_output_sink
    )
    draft_qualification_sink_start = (
        len(draft_qualification_sink)
        if draft_qualification_sink is not None
        else 0
    )
    draft_qualification_emitted = False

    # A requested A3b sink is an observation contract, not a best-effort
    # callback.  Establish intent before acquisition so every pre-builder
    # terminal can retain a typed blocked result instead of looking identical
    # to an intentionally disabled sink.
    ordinary_candidate_dossier_requested = (
        ordinary_candidate_dossiers_out is not None
        and amendment_id == FI_2026_87_AFFECTING_WORK_ID
    )
    ordinary_candidate_dossier_terminal_emitted = False

    def append_ordinary_candidate_rejection(
        code: str,
        detail: str,
        evidence_refs: tuple[str, ...] = (),
    ) -> None:
        nonlocal ordinary_candidate_dossier_terminal_emitted
        if not ordinary_candidate_dossier_requested:
            return
        if ordinary_candidate_dossiers_out is None:
            return
        ordinary_candidate_dossiers_out.append(
            FiOrdinaryCandidateDossierRejection(
                amendment_id=amendment_id,
                code=code,
                detail=detail[:400],
                evidence_refs=tuple(ref[:400] for ref in evidence_refs),
            )
        )
        ordinary_candidate_dossier_terminal_emitted = True

    def append_draft_qualification_rejection(
        rejection_code: str,
        reason: str,
        source_snippet: str = "",
    ) -> None:
        nonlocal draft_qualification_emitted
        if (
            draft_qualification_sink is None
            or draft_qualification_emitted
        ):
            return
        from lawvm.finland.fi_candidate_qualification import (
            FiCandidatePopulationQualificationRejection,
        )

        rejection = FiCandidatePopulationQualificationRejection(
            rejection_code=rejection_code,
            reason=reason[:300],
            source_snippet=source_snippet[:400],
        )
        draft_qualification_sink.append(rejection)
        if (
            draft_qualification_output_sink is not None
            and draft_qualification_output_sink is not draft_qualification_sink
        ):
            draft_qualification_output_sink.append(rejection)
        draft_qualification_emitted = True

    draft_sink = process_call.draft_occurrence_scopes_out
    draft_cue_sink = process_call.draft_target_cue_accounts_out
    draft_candidate_sink = draft_candidate_accounts_out
    draft_closed_label_sink = draft_closed_label_accounts_out
    draft_label_verification_sink = (
        draft_label_attestation_verifications_out
    )
    draft_candidate_apply_join_sink = draft_candidate_apply_joins_out
    if (
        draft_repeated_shadows_out is not None
        and draft_candidate_apply_join_sink is None
    ):
        draft_candidate_apply_join_sink = []
    draft_sink_requested = False
    if (
        draft_sink is not None
        or draft_cue_sink is not None
        or draft_candidate_sink is not None
        or draft_closed_label_sink is not None
        or draft_label_verification_sink is not None
        or draft_qualification_sink is not None
        or draft_candidate_apply_join_sink is not None
        or draft_repeated_shadows_out is not None
        or draft_authorization_assessment_sink is not None
        or draft_main_fold_publications_out is not None
    ):
        from lawvm.finland.fi_substitutions_occurrence import FI_DRAFT_AMENDING_WORK_ID

        draft_sink_requested = amendment_id == FI_DRAFT_AMENDING_WORK_ID
        if (
            draft_candidate_apply_joins_out is not None
            and not draft_sink_requested
        ):
            from lawvm.finland.fi_section_apply_capture import (
                FiSectionApplyCaptureRejected,
                FiSectionApplyCaptureRejectionCode,
            )

            draft_candidate_apply_joins_out.append(
                FiSectionApplyCaptureRejected(
                    code=(
                        FiSectionApplyCaptureRejectionCode.OUT_OF_SCOPE
                    ),
                    diagnostic=(
                        "candidate/apply join is scoped only to the exact "
                        "FI 2000/1021 pilot"
                    ),
                )
            )
        if (
            draft_repeated_shadows_out is not None
            and not draft_sink_requested
        ):
            from lawvm.finland.fi_dry_run_shadow import (
                FiRepeatedShadowRejected,
                FiRepeatedShadowRejectionCode,
            )

            append_draft_repeated_shadow(
                FiRepeatedShadowRejected(
                    code=FiRepeatedShadowRejectionCode.OUT_OF_SCOPE,
                    diagnostic=(
                        "repeated shadow is scoped only to the exact "
                        "FI 2000/1021 pilot"
                    ),
                )
            )
        if (
            draft_admitted_attempts_out is not None
            and not draft_sink_requested
        ):
            from lawvm.finland.fi_local_execution_admission import (
                FiLocalAdmissionRejected,
                FiLocalAdmissionRejectionCode,
            )

            append_draft_admission_terminal(
                FiLocalAdmissionRejected(
                    code=FiLocalAdmissionRejectionCode.OUT_OF_SCOPE,
                    diagnostic=(
                        "exact-head admission is scoped only to the exact "
                        "FI 2000/1021 pilot"
                    ),
                )
            )
        if (
            draft_local_transition_commits_out is not None
            and not draft_sink_requested
        ):
            from lawvm.finland.fi_local_execution_admission import (
                FiLocalAdmissionRejected,
                FiLocalAdmissionRejectionCode,
            )

            append_draft_local_commit_terminal(
                FiLocalAdmissionRejected(
                    code=FiLocalAdmissionRejectionCode.OUT_OF_SCOPE,
                    diagnostic=(
                        "isolated namespace commit is scoped only to the "
                        "exact FI 2000/1021 pilot"
                    ),
                )
            )
        if (
            draft_authorization_assessment_sink is not None
            and not draft_sink_requested
        ):
            from lawvm.finland.fi_dry_run_admission_assessment import (
                FiAuthorizationAssessmentRejected,
            )

            assessment_rejection = FiAuthorizationAssessmentRejected(
                rejection_code=(
                    "fi_pilot_authorization_assessment_out_of_scope"
                ),
                diagnostic=(
                    "authorization assessment is scoped only to the "
                    "exact FI 2000/1021 pilot"
                ),
            )
            draft_authorization_assessment_sink.append(
                assessment_rejection
            )
            if (
                draft_authorization_assessment_output_sink is not None
                and draft_authorization_assessment_output_sink
                is not draft_authorization_assessment_sink
            ):
                draft_authorization_assessment_output_sink.append(
                    assessment_rejection
                )
            draft_authorization_assessment_emitted = True
    draft_occurrence_result: "FiOccurrenceResult | None" = None
    draft_parse_result: ClauseParseResult | None = None
    draft_closed_label_result = None
    draft_label_verification_result = None
    draft_candidate_result = None
    draft_qualification_result = None
    draft_authorization_assessment_result = None

    def append_draft_candidate_rejection(
        code: str,
        message: str,
        *,
        source_root: str = "source_unavailable",
        source_snippet: str = "",
    ) -> None:
        if not draft_sink_requested:
            return
        from lawvm.finland.fi_candidate_account import (
            FiCandidateAccountRejection,
        )

        if (
            draft_candidate_sink is not None
            and len(draft_candidate_sink) == draft_candidate_sink_start
        ):
            draft_candidate_sink.append(
                FiCandidateAccountRejection(
                    code=code,
                    source_root=source_root,
                    message=message,
                    source_snippet=source_snippet[:400],
                )
            )
        append_draft_qualification_rejection(
            "fi_pilot_candidate_population_qualification_unavailable",
            message,
            source_snippet,
        )

    def append_draft_closed_label_rejections(
        *,
        account_code: str,
        verification_code: str,
        message: str,
        source_snippet: str = "",
    ) -> None:
        if not draft_sink_requested:
            return
        from lawvm.finland.fi_closed_label_account import (
            FiClosedLabelAccountRejection,
        )

        if (
            draft_closed_label_sink is not None
            and len(draft_closed_label_sink)
            == draft_closed_label_sink_start
        ):
            draft_closed_label_sink.append(
                FiClosedLabelAccountRejection(
                    code=account_code,
                    message=message,
                    source_snippet=source_snippet[:400],
                )
            )
        if (
            draft_label_verification_sink is not None
            and len(draft_label_verification_sink)
            == draft_label_verification_sink_start
        ):
            draft_label_verification_sink.append(
                FiClosedLabelAccountRejection(
                    code=verification_code,
                    message=message,
                    source_snippet=source_snippet[:400],
                )
            )

    if (
        not draft_sink_requested
        and (
            draft_closed_label_sink is not None
            or draft_label_verification_sink is not None
            or draft_qualification_sink is not None
        )
    ):
        from lawvm.finland.fi_closed_label_account import (
            FiClosedLabelAccountRejection,
        )

        if draft_closed_label_sink is not None:
            draft_closed_label_sink.append(
                FiClosedLabelAccountRejection(
                    code="fi_pilot_closed_label_amendment_out_of_scope",
                    message=(
                        "closed label accounting is pinned to amendment "
                        "2000/1021 and cannot observe this amendment"
                    ),
                    source_snippet=amendment_id[:400],
                )
            )
        if draft_label_verification_sink is not None:
            draft_label_verification_sink.append(
                FiClosedLabelAccountRejection(
                    code="fi_pilot_label_attestation_amendment_out_of_scope",
                    message=(
                        "label attestation checking is pinned to amendment "
                        "2000/1021 and cannot observe this amendment"
                    ),
                    source_snippet=amendment_id[:400],
                )
            )
        append_draft_qualification_rejection(
            "fi_pilot_candidate_population_qualification_out_of_scope",
            (
                "candidate-population qualification is pinned to amendment "
                "2000/1021 and cannot observe this amendment"
            ),
            amendment_id,
        )

    # Staged source read (WAIST #1): the dominant amendment-source consumer.
    # Reads .value as the bytes AND the additive accounts — the content
    # SourceWitness/DigestWitness (.evidence) and the SourceBundleAdmission
    # (.authority.source_admission) — so the source identity is type-carried,
    # not convention-bridged. read_source_staged is the production consumer
    # that un-severs the previously-dead read_source_witness asset.
    # Only the archive read may report a missing source key. Later stages
    # must propagate lookup failures through the public process boundary.
    #
    # Bound selected handoff: skip corpus staged/raw reread; validate the
    # request handoff relation; inject verified bytes into PAC. Attempt seed
    # ownership is established by the public wrapper / resolved entry boundary.
    _selected_handoff_ready = False
    xml_bytes = b""
    source_read_witness: SourceWitness | DigestWitness | None = None
    source_admission: SourceBundleAdmission | None = None
    if process_call.compiler_source_handoff is not None:
        from lawvm.finland.compiler_source_selection.process_handoff import (
            SelectedHandoffGateRefusal,
            SelectedHandoffReady,
            evaluate_selected_process_handoff_gates,
            mirror_selected_account_to_sink,
            seed_selected_compilation_binding,
        )

        if selected_binding is None:
            binding_out = process_call.selected_compilation_binding_out
            if binding_out and len(binding_out) == 1:
                selected_binding = binding_out[0]
            else:
                selected_binding = seed_selected_compilation_binding(
                    process_call.compiler_source_handoff,
                    amendment_id=amendment_id,
                    parent_id=parent_id,
                )
                if binding_out is not None and len(binding_out) == 0:
                    binding_out.append(selected_binding)

        gate = evaluate_selected_process_handoff_gates(
            binding=selected_binding,
            amendment_id=amendment_id,
            parent_id=parent_id,
            ctx=ctx,
            strict_profile=strict_profile,
            expression_source_pair=process_call.expression_source_pair,
            expression_source_gap=process_call.expression_source_gap,
        )
        if type(gate) is SelectedHandoffGateRefusal:
            from lawvm.finland.compiler_source_selection.selected_compilation_account import (
                complete_open_selected_compilation_account,
            )

            # Refusal-plan shadow: construct non-positive plan when bundle retained.
            if selected_binding.selected_family_handoff_bundle is not None:
                from lawvm.finland.source_compilation_plan.check_source_compilation_plan import (
                    check_finland_source_compilation_plan,
                )
                from lawvm.finland.source_compilation_plan.construct_amendment_vertical_plan import (
                    construct_finland_amendment_vertical_plan_from_refusal,
                )
                from lawvm.finland.source_compilation_plan.shadow_observation import (
                    FinlandAmendmentVerticalShadowObservation,
                )

                refusal_plan = construct_finland_amendment_vertical_plan_from_refusal(
                    bundle=selected_binding.selected_family_handoff_bundle,
                    refusal=gate,
                    binding=selected_binding,
                )
                refusal_check = check_finland_source_compilation_plan(
                    bundle=selected_binding.selected_family_handoff_bundle,
                    plan_account=refusal_plan,
                    binding=selected_binding,
                    ready=None,
                )
                selected_binding.amendment_vertical_plan_account = refusal_plan
                selected_binding.amendment_vertical_plan_check = refusal_check
                shadow = FinlandAmendmentVerticalShadowObservation.build(
                    plan_account=refusal_plan,
                    plan_check=refusal_check,
                    unit_account=None,
                    unit_check=None,
                    ordinary_remainder_account=None,
                    incumbent_comparison_account=None,
                )
                result_builder.amendment_vertical_shadow_observations = (shadow,)
                if (
                    process_call.amendment_vertical_shadow_observations_out
                    is not None
                ):
                    process_call.amendment_vertical_shadow_observations_out.append(
                        shadow
                    )

            staged_refusal = complete_open_selected_compilation_account(
                selected_binding.slot,
                outcome=gate.outcome,
                detail=gate.detail,
                staged_result=selected_binding.staged_result,
                read_account=selected_binding.read_account,
            )
            selected_binding.stage_terminal(staged_refusal)
            result_builder.selected_compiler_source_compilation_accounts = (
                staged_refusal,
            )
            if source_read_results_out is not None:
                source_read_results_out.append(selected_binding.staged_result)
            _replay_print(
                f"  [{amendment_id}] SELECTED handoff refused — {gate.detail[:120]}"
            )
            finished = _finish_process_amendment(
                state,
                result_builder=result_builder,
                process_findings=process_findings,
                parent_id=parent_id,
                amendment_id=amendment_id,
            )
            selected_binding.publish_staged_terminal()
            mirror_selected_account_to_sink(
                selected_binding,
                process_call.selected_compiler_source_compilation_accounts_out,
            )
            return finished
        if type(gate) is not SelectedHandoffReady:
            raise TypeError("selected handoff gate returned an unregistered carrier")
        xml_bytes = gate.xml_bytes
        source_read_witness = gate.source_read_witness
        source_admission = gate.source_admission
        strict_profile = gate.effective_profile
        source_staged = selected_binding.staged_result
        if source_read_results_out is not None:
            source_read_results_out.append(source_staged)
        _selected_handoff_ready = True
        # Ready-path plan construct + check (shadow; incumbent compile retained).
        if selected_binding.selected_family_handoff_bundle is not None:
            from lawvm.finland.source_compilation_plan.check_source_compilation_plan import (
                check_finland_source_compilation_plan,
            )
            from lawvm.finland.source_compilation_plan.construct_amendment_vertical_plan import (
                construct_finland_amendment_vertical_plan,
            )

            ready_plan = construct_finland_amendment_vertical_plan(
                bundle=selected_binding.selected_family_handoff_bundle,
                ready=gate,
                binding=selected_binding,
            )
            ready_plan_check = check_finland_source_compilation_plan(
                bundle=selected_binding.selected_family_handoff_bundle,
                plan_account=ready_plan,
                binding=selected_binding,
                ready=gate,
            )
            selected_binding.amendment_vertical_plan_account = ready_plan
            selected_binding.amendment_vertical_plan_check = ready_plan_check
            selected_binding.selected_handoff_ready = gate
            # Plan-only observation on Ready, independent of formula/unit
            # invocation. Unit path enriches the same public slot later.
            # CONSUMED remains distinct from unit completion.
            from lawvm.finland.source_compilation_plan.shadow_observation import (
                FinlandAmendmentVerticalShadowObservation as _ReadyShadow,
            )

            ready_shadow = _ReadyShadow.build(
                plan_account=ready_plan,
                plan_check=ready_plan_check,
                unit_account=None,
                unit_check=None,
                ordinary_remainder_account=None,
                incumbent_comparison_account=None,
            )
            result_builder.amendment_vertical_shadow_observations = (ready_shadow,)
            if process_call.amendment_vertical_shadow_observations_out is not None:
                sink = process_call.amendment_vertical_shadow_observations_out
                if sink:
                    sink[-1] = ready_shadow
                else:
                    sink.append(ready_shadow)

    # Filled after operative parse / formula route for §13.3 occurrence bind.
    @dataclass(slots=True)
    class _SelectedOccurrenceBindState:
        source_expression_population: SourceExpressionPopulation | None = None
        formula_account: (
            FinlandSourceFormulaOccurrenceAccount | None
        ) = None
        parser_input_text: str | None = None
        surface_profile_labels: tuple[str, ...] | None = None
        retained_denominator: SourceExpressionDenominatorAccount | None = None

    _selected_occurrence_bind = _SelectedOccurrenceBindState()

    def _stage_open_selected_terminal(
        *,
        outcome: "SelectedSourceCompilationOutcome",
        detail: str,
    ) -> None:
        """Stage one terminal for result construction; publish only after finish."""
        if selected_binding is None:
            return
        from lawvm.finland.compiler_source_selection.selected_compilation_account import (
            SelectedSourceCompilationOutcome as _SelectedOutcome,
            SelectedSourceParseFooting,
            bind_occurrence_population_on_open_slot,
            complete_occurrence_population_from_formula_occurrence_account,
            complete_occurrence_population_from_source_expression_population,
            complete_open_selected_compilation_account,
        )
        from lawvm.finland.source_revision_physical_occurrence import (
            FinlandPhysicalOccurrenceDisposition,
            FinlandSourceFormulaOccurrenceAccount,
        )

        if type(outcome) is not _SelectedOutcome:
            raise TypeError(
                "selected terminal outcome must be SelectedSourceCompilationOutcome"
            )
        if selected_binding.account is not None:
            result_builder.selected_compiler_source_compilation_accounts = (
                selected_binding.account,
            )
            return
        if selected_binding.unpublished_terminal is not None:
            result_builder.selected_compiler_source_compilation_accounts = (
                selected_binding.unpublished_terminal,
            )
            return
        slot = selected_binding.slot
        if outcome is _SelectedOutcome.CONSUMED:
            formula_accounts = result_builder.source_formula_construction_accounts
            formula_account = (
                formula_accounts[0]
                if formula_accounts
                else _selected_occurrence_bind.formula_account
            )
            source_population = (
                _selected_occurrence_bind.source_expression_population
            )
            if (
                type(formula_account) is FinlandSourceFormulaOccurrenceAccount
                and formula_account.disposition
                is FinlandPhysicalOccurrenceDisposition.VERIFIED
            ):
                commitment = (
                    complete_occurrence_population_from_formula_occurrence_account(
                        formula_account
                    )
                )
            elif type(source_population) is SourceExpressionPopulation:
                parse_text = _selected_occurrence_bind.parser_input_text
                profile_labels = _selected_occurrence_bind.surface_profile_labels
                retained_denominator = (
                    _selected_occurrence_bind.retained_denominator
                )
                if (
                    parse_text is None
                    or profile_labels is None
                    or retained_denominator is None
                ):
                    raise ValueError(
                        "consumed selected compilation requires selected "
                        "parse footing beside SourceExpressionPopulation"
                    )
                commitment = (
                    complete_occurrence_population_from_source_expression_population(
                        source_population,
                        parse_footing=SelectedSourceParseFooting(
                            selected_amendment_id=amendment_id,
                            parser_input_text=parse_text,
                            surface_profile_labels=profile_labels,
                            retained_denominator=retained_denominator,
                        ),
                    )
                )
            else:
                raise ValueError(
                    "consumed selected compilation requires a complete "
                    "source-occurrence population from "
                    "SourceExpressionPopulation or a verified "
                    "FinlandSourceFormulaOccurrenceAccount"
                )
            slot = bind_occurrence_population_on_open_slot(
                slot,
                occurrence_population_root=commitment.population_root,
                occurrence_owner_commitment_root=commitment.owner_commitment_root,
                occurrence_ids=commitment.occurrence_ids,
            )
            selected_binding.slot = slot
        staged = complete_open_selected_compilation_account(
            slot,
            outcome=outcome,
            detail=detail,
            staged_result=selected_binding.staged_result,
            read_account=selected_binding.read_account,
        )
        selected_binding.stage_terminal(staged)
        result_builder.selected_compiler_source_compilation_accounts = (staged,)

    def _finish_and_publish_selected(
        finish_state: ReplayState,
    ) -> PhaseResult[ReplayState]:
        finished = _finish_process_amendment(
            finish_state,
            result_builder=result_builder,
            process_findings=process_findings,
            parent_id=parent_id,
            amendment_id=amendment_id,
        )
        if selected_binding is not None:
            from lawvm.finland.compiler_source_selection.process_handoff import (
                mirror_selected_account_to_sink,
            )

            if selected_binding.unpublished_terminal is not None:
                selected_binding.publish_staged_terminal()
            if selected_binding.account is not None:
                mirror_selected_account_to_sink(
                    selected_binding,
                    process_call.selected_compiler_source_compilation_accounts_out,
                )
        return finished

    consumed_staged_read: SourceReadResult | None = None
    if not _selected_handoff_ready:
        try:
            source_staged = corpus.read_source_staged(amendment_id)
        except KeyError as exc:
            if not ordinary_candidate_dossier_terminal_emitted:
                append_ordinary_candidate_rejection(
                    "FI_ORDINARY_A3B_KEY_ERROR_BEFORE_DOSSIER_TERMINAL",
                    f"process ended on a missing typed source key before the dossier terminal: {exc}",
                    (amendment_id,),
                )
            from lawvm.finland.fi_substitutions_occurrence import FI_DRAFT_AMENDING_WORK_ID

            if (
                draft_candidate_accounts_out is not None
                and len(draft_candidate_accounts_out) == draft_candidate_sink_start
            ):
                from lawvm.finland.fi_candidate_account import (
                    FiCandidateAccountRejection,
                )

                if amendment_id == FI_DRAFT_AMENDING_WORK_ID:
                    draft_candidate_accounts_out.append(
                        FiCandidateAccountRejection(
                            code="fi_pilot_candidate_key_error",
                            source_root="source_unavailable",
                            message=(
                                "pilot process ended on a missing source key before candidate closure"
                            ),
                        )
                    )
            if amendment_id == FI_DRAFT_AMENDING_WORK_ID:
                from lawvm.finland.fi_closed_label_account import (
                    FiClosedLabelAccountRejection,
                )

                if (
                    draft_closed_label_accounts_out is not None
                    and len(draft_closed_label_accounts_out)
                    == draft_closed_label_sink_start
                ):
                    draft_closed_label_accounts_out.append(
                        FiClosedLabelAccountRejection(
                            code="fi_pilot_closed_label_key_error",
                            message=(
                                "pilot process ended on a missing source key before "
                                "the closed label account"
                            ),
                            source_snippet="",
                        )
                    )
                if (
                    draft_label_attestation_verifications_out is not None
                    and len(draft_label_attestation_verifications_out)
                    == draft_label_verification_sink_start
                ):
                    draft_label_attestation_verifications_out.append(
                        FiClosedLabelAccountRejection(
                            code="fi_pilot_label_attestation_key_error",
                            message=(
                                "pilot process ended on a missing source key before "
                                "attestation verification"
                            ),
                            source_snippet="",
                        )
                    )
                append_draft_qualification_rejection(
                    "fi_pilot_candidate_population_qualification_key_error",
                    (
                        "pilot process ended on a missing source key before "
                        "candidate-population qualification"
                    ),
                )
                if (
                    draft_authorization_assessment_sink is not None
                    and not draft_authorization_assessment_emitted
                ):
                    from lawvm.finland.fi_dry_run_admission_assessment import (
                        FiAuthorizationAssessmentRejected,
                    )

                    assessment_rejection = FiAuthorizationAssessmentRejected(
                        rejection_code=(
                            "fi_pilot_authorization_assessment_key_error"
                        ),
                        diagnostic=(
                            "pilot process ended on a missing source key before "
                            "authorization assessment"
                        ),
                    )
                    draft_authorization_assessment_sink.append(
                        assessment_rejection
                    )
                    if (
                        draft_authorization_assessment_output_sink is not None
                        and draft_authorization_assessment_output_sink
                        is not draft_authorization_assessment_sink
                    ):
                        draft_authorization_assessment_output_sink.append(
                            assessment_rejection
                        )
                    draft_authorization_assessment_emitted = True
            _replay_print(f"  [{amendment_id}] SKIPPED — not found in zip")
            append_draft_execution_terminal_if_unowned(
                "pilot process ended on a missing source key before execution verification"
            )
            return _finish_process_amendment(
                state,
                result_builder=result_builder,
                process_findings=process_findings,
                parent_id=parent_id,
                amendment_id=amendment_id,
            )
        if type(source_staged) is not SourceReadResult:
            raise FiStagedSourceBindingInvalid(
                "FI staged source read must return exactly SourceReadResult; "
                "outer None is no longer a source terminal"
            )
        _validate_source_read_result_profile(
            source_staged,
            amendment_id=amendment_id,
        )
        if source_read_results_out is not None:
            source_read_results_out.append(source_staged)
        source_unavailable = source_staged.value
        if type(source_unavailable) is SourceReadUnavailable:
            source_missing = (
                source_unavailable.disposition
                is SourceReadDisposition.SOURCE_NOT_PRESENT
            )
            ordinary_source_code = (
                "FI_ORDINARY_A3B_STAGED_SOURCE_MISSING"
                if source_missing
                else "FI_ORDINARY_A3B_STAGED_SOURCE_UNAVAILABLE"
            )
            ordinary_source_message = (
                "requested A3b source was absent at the staged acquisition boundary"
                if source_missing
                else (
                    "requested A3b source reached a typed unavailable terminal: "
                    + source_unavailable.reason
                )
            )
            append_ordinary_candidate_rejection(
                ordinary_source_code,
                ordinary_source_message,
                (amendment_id,),
            )
            if draft_sink is not None and draft_sink_requested:
                from lawvm.finland.fi_substitutions_occurrence import (
                    FiOccurrenceRejection,
                )

                draft_sink.append(
                    FiOccurrenceRejection(
                        code=(
                            "fi_pilot_staged_source_missing"
                            if source_missing
                            else "fi_pilot_staged_source_unavailable"
                        ),
                        source_ref=amendment_id,
                        source_root="source_unavailable",
                        message=ordinary_source_message,
                        source_snippet="",
                    )
                )
            if draft_cue_sink is not None and draft_sink_requested:
                from lawvm.finland.fi_machine_cue_account import (
                    FiCueAccountRejection,
                )

                draft_cue_sink.append(
                    FiCueAccountRejection(
                        code=(
                            "fi_pilot_cue_staged_source_missing"
                            if source_missing
                            else "fi_pilot_cue_staged_source_unavailable"
                        ),
                        source_ref=amendment_id,
                        source_root="source_unavailable",
                        message=(
                            "requested pilot cue account had no usable staged source occurrence"
                        ),
                        source_snippet="",
                    )
                )
            append_draft_candidate_rejection(
                (
                    "fi_pilot_candidate_staged_source_missing"
                    if source_missing
                    else "fi_pilot_candidate_staged_source_unavailable"
                ),
                "requested pilot candidate account had no staged source occurrence",
            )
            append_draft_closed_label_rejections(
                account_code=(
                    "fi_pilot_closed_label_staged_source_missing"
                    if source_missing
                    else "fi_pilot_closed_label_staged_source_unavailable"
                ),
                verification_code=(
                    "fi_pilot_label_attestation_staged_source_missing"
                    if source_missing
                    else "fi_pilot_label_attestation_staged_source_unavailable"
                ),
                message=(
                    "requested pilot label account had no usable staged source occurrence"
                ),
            )

            _replay_print(f"  [{amendment_id}] not found in corpus — skipping")
            append_draft_execution_terminal_if_unowned(
                "pilot process ended before execution verification because "
                "the staged source was unavailable"
            )
            return _finish_process_amendment(
                state,
                result_builder=result_builder,
                process_findings=process_findings,
                parent_id=parent_id,
                amendment_id=amendment_id,
            )
        # Validate staged bytes and their complete provenance BEFORE parsing.
        # This makes the requested pilot sink total even when acquisition later
        # rejects malformed XML: the source occurrence result is owned first.
        diagnostic_source_value: object = None
        try:
            if type(source_staged) is SourceReadResult and type(
                source_staged.value
            ) is SourceReadProduced:
                diagnostic_source_value = source_staged.value.data
            (
                xml_bytes,
                source_read_witness,
                source_admission,
            ) = _consume_staged_source_result(
                source_staged,
                amendment_id=amendment_id,
            )
            _verify_staged_source_identity(
                amendment_id=amendment_id,
                source_bytes=xml_bytes,
                read_witness=source_read_witness,
                admission=source_admission,
            )
            consumed_staged_read = source_staged
            expression_source_gap = process_call.expression_source_gap
            if expression_source_gap is not None:
                observed_operation_digest = hashlib.sha256(xml_bytes).hexdigest()
                if observed_operation_digest != expression_source_gap.operation_digest:
                    raise ValueError(
                        "FI_EXPRESSION_OPERATION_ONLY_GAP_SOURCE_MISMATCH: "
                        f"{amendment_id}: operation source digest "
                        f"{observed_operation_digest} does not match the "
                        f"preflight witness {expression_source_gap.operation_digest}"
                    )
        except FiStagedSourceBindingInvalid as exc:
            diagnostic_source_ref = (
                f"sha256:{hashlib.sha256(diagnostic_source_value).hexdigest()}"
                if type(diagnostic_source_value) is bytes
                else f"type:{type(diagnostic_source_value).__name__}"
            )
            append_ordinary_candidate_rejection(
                "FI_ORDINARY_A3B_STAGED_SOURCE_VERIFICATION_FAILED",
                f"staged source failed the typed identity boundary: {exc}",
                (amendment_id, diagnostic_source_ref),
            )
            if draft_sink is not None and draft_sink_requested:
                from lawvm.finland.fi_substitutions_occurrence import (
                    FiOccurrenceRejection,
                )

                draft_sink.append(
                    FiOccurrenceRejection(
                        code="fi_pilot_staged_source_verification_failed",
                        source_ref=amendment_id,
                        source_root=(
                            f"sha256:{hashlib.sha256(diagnostic_source_value).hexdigest()}"
                            if type(diagnostic_source_value) is bytes
                            else "source_value_not_exact_bytes"
                        ),
                        message="staged pilot source witness or admission failed production verification",
                        source_snippet=(
                            diagnostic_source_value.decode(
                                "utf-8", errors="replace"
                            )[:400]
                            if type(diagnostic_source_value) is bytes
                            else (
                                "staged source value type="
                                f"{type(diagnostic_source_value).__name__}"
                            )
                        ),
                    )
                )
            if draft_cue_sink is not None and draft_sink_requested:
                from lawvm.finland.fi_machine_cue_account import (
                    FiCueAccountRejection,
                )

                draft_cue_sink.append(
                    FiCueAccountRejection(
                        code="fi_pilot_cue_staged_source_verification_failed",
                        source_ref=amendment_id,
                        source_root=(
                            f"sha256:{hashlib.sha256(diagnostic_source_value).hexdigest()}"
                            if type(diagnostic_source_value) is bytes
                            else "source_value_not_exact_bytes"
                        ),
                        message=(
                            "staged pilot source failed before a cue account could be built"
                        ),
                        source_snippet=(
                            diagnostic_source_value.decode(
                                "utf-8", errors="replace"
                            )[:400]
                            if type(diagnostic_source_value) is bytes
                            else (
                                "staged source value type="
                                f"{type(diagnostic_source_value).__name__}"
                            )
                        ),
                    )
                )
            append_draft_candidate_rejection(
                "fi_pilot_candidate_staged_source_verification_failed",
                "staged pilot source failed before the candidate join",
                source_root=(
                    f"sha256:{hashlib.sha256(diagnostic_source_value).hexdigest()}"
                    if type(diagnostic_source_value) is bytes
                    else "source_value_not_exact_bytes"
                ),
                source_snippet=(
                    diagnostic_source_value.decode("utf-8", errors="replace")
                    if type(diagnostic_source_value) is bytes
                    else f"staged source value type={type(diagnostic_source_value).__name__}"
                ),
            )
            append_draft_closed_label_rejections(
                account_code=(
                    "fi_pilot_closed_label_staged_source_verification_failed"
                ),
                verification_code=(
                    "fi_pilot_label_attestation_staged_source_verification_failed"
                ),
                message=(
                    "staged pilot source failed before the closed label account"
                ),
                source_snippet=(
                    diagnostic_source_value.decode(
                        "utf-8", errors="replace"
                    )
                    if type(diagnostic_source_value) is bytes
                    else (
                        "staged source value type="
                        f"{type(diagnostic_source_value).__name__}"
                    )
                ),
            )
            raise

    if type(xml_bytes) is not bytes or not xml_bytes or source_read_witness is None:
        raise RuntimeError(
            "FI_WAIST1_SOURCE_UNBOUND: staged or selected handoff failed to bind "
            "exact source bytes and witness before acquisition"
        )

    if draft_sink_requested:
        # The source-occurrence adapter runs before general XML acquisition.
        # It therefore owns a conservative result even when a later frontend
        # parser fails, and it consumes the exact already-validated carriers.
        from lawvm.finland.fi_substitutions_occurrence import (
            build_fi_2000_1021_occurrence_scope,
        )

        draft_occurrence_result = build_fi_2000_1021_occurrence_scope(
            xml_bytes,
            staged_source_witness=source_read_witness,
            source_admission=source_admission,
        )
        if draft_sink is not None:
            draft_sink.append(draft_occurrence_result)
        if (
            draft_cue_sink is not None
            or draft_closed_label_sink is not None
            or draft_label_verification_sink is not None
            or draft_qualification_sink is not None
        ):
            from lawvm.finland.fi_machine_cue_account import (
                build_fi_2000_1021_machine_cue_account,
            )

            draft_cue_result = build_fi_2000_1021_machine_cue_account(
                xml_bytes,
                draft_occurrence_result,
            )
            if draft_cue_sink is not None:
                draft_cue_sink.append(draft_cue_result)
            if (
                draft_closed_label_sink is not None
                or draft_label_verification_sink is not None
                or draft_qualification_sink is not None
            ):
                from lawvm.finland.fi_closed_label_account import (
                    FiClosedLabelAccount,
                    FiClosedLabelAccountRejection,
                    build_fi_2000_1021_closed_label_account,
                    verify_fi_draft_closed_label_attestation,
                )

                draft_closed_label_result = (
                    build_fi_2000_1021_closed_label_account(
                        draft_occurrence_result,
                        draft_cue_result,
                    )
                )
                if draft_closed_label_sink is not None:
                    draft_closed_label_sink.append(
                        draft_closed_label_result
                    )
                if (
                    draft_label_verification_sink is not None
                    or draft_qualification_sink is not None
                ):
                    if type(draft_closed_label_result) is FiClosedLabelAccount:
                        draft_label_verification_result = (
                            verify_fi_draft_closed_label_attestation(
                                draft_closed_label_result,
                                process_call.draft_label_trust_policy,
                                process_call.draft_closed_label_attestation,
                            )
                        )
                        if draft_label_verification_sink is not None:
                            draft_label_verification_sink.append(
                                draft_label_verification_result
                            )
                    elif (
                        type(draft_closed_label_result)
                        is FiClosedLabelAccountRejection
                    ):
                        draft_label_verification_result = draft_closed_label_result
                        if draft_label_verification_sink is not None:
                            draft_label_verification_sink.append(
                                draft_closed_label_result
                            )
                    else:
                        raise TypeError(
                            "closed label builder returned an unregistered "
                            "result carrier"
                        )

    acquired = _run_process_stage(
        "fi.process.acquisition",
        lambda: ProcessAcquisitionContext(
            amendment_id=amendment_id,
            parent_id=parent_id,
            parent_title=ctx.title,
            parent_issue_date=ctx.issue_date,
            xml_bytes=xml_bytes,
            strict_profile=strict_profile,
            processed_amendment_titles=processed_amendment_titles,
            effect_relation_signals=runtime.effect_relation_signals,
            finding_recorder=finding_recorder,
            record_finding=record_process_finding,
            replay_print=_replay_print,
            tree_title=_tree_title,
            amendment_lacks_operative_structure=_amendment_lacks_operative_structure,
            selection_metadata=process_call.selection_metadata,
            expression_source_pair=process_call.expression_source_pair,
            source_read_witness=source_read_witness,
            source_admission=source_admission,
            source_formula_occurrence_request=source_formula_request_for_route,
        ).acquire(),
        process_findings=process_findings,
        parent_id=parent_id,
        amendment_id=amendment_id,
    )
    source_formula_observer_failure = (
        acquired.source_formula_observer_failure
    )
    source_model = acquired.source_model
    acquired_source_bytes = source_model.source_bytes
    if type(acquired_source_bytes) is not bytes:
        raise TypeError(
            "acquired Finland source model must retain exact source bytes"
        )
    if source_witness_projections_out is not None:
        source_witness_projections_out.append(
            acquired.source_witness_projection
        )
    lacks_operative_structure = acquired.lacks_operative_structure
    operative_tags = list(acquired.operative_tags)
    johto = acquired.johto
    source_title = acquired.source_title
    acquisition = acquired.acquisition
    used_preamble_body_fallback = acquired.used_preamble_body_fallback
    # Do not publish Consumed merely because PAC succeeded; retain an open
    # attempt until fallible result construction succeeds, then publish once.
    if (
        source_formula_request_for_route is not None
        and source_formula_sink is not None
        and source_formula_observer_failure is not None
    ):
        source_formula_sink.replace(
            source_formula_request_for_route,
            build_finland_source_formula_occurrence_withheld_result(
                request=source_formula_request_for_route,
                failure=source_formula_observer_failure,
            ).account,
        )

    # Acquisition may apply an owned correction. Its pre-correction digest
    # (or source digest when unchanged) must still bind to the staged bytes.
    try:
        _verify_acquired_source_model_identity(
            amendment_id=amendment_id,
            source_bytes=xml_bytes,
            source_model=source_model,
        )
    except ValueError as exc:
        append_ordinary_candidate_rejection(
            "FI_ORDINARY_A3B_ACQUIRED_SOURCE_IDENTITY_FAILED",
            f"acquired source model diverged from staged bytes: {exc}",
            (amendment_id,),
        )
        raise

    should_apply = acquisition.decision.should_apply
    route_reason = acquisition.decision.route_reason
    scoped_commencement = source_model.scoped_commencement_effective_overrides(amendment_id)
    if should_apply and scoped_commencement.refusals:
        message = "Scoped commencement could not be fully established. The amendment was withheld."
        for refusal in scoped_commencement.refusals:
            record_process_finding(
                kind="TIME.SCOPED_COMMENCEMENT_REFUSED",
                message=message,
                source_statute=amendment_id,
                detail={"rule_id": refusal.rule_id, "reason": refusal.reason_code, "clause_text": refusal.clause_text},
                role="obligation",
                blocking=True,
            )
        append_ordinary_candidate_rejection("FI_SCOPED_COMMENCEMENT_REFUSED", message, (amendment_id, parent_id))
        append_draft_candidate_rejection(
            "fi_scoped_commencement_refused", message,
            source_root=f"sha256:{hashlib.sha256(xml_bytes).hexdigest()}", source_snippet=johto,
        )
        append_draft_execution_terminal_if_unowned(message)
        from lawvm.finland.compiler_source_selection.selected_compilation_account import SelectedSourceCompilationOutcome

        _stage_open_selected_terminal(outcome=SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE, detail=message)
        return _finish_and_publish_selected(state)
    if should_apply and (unit := scoped_commencement.source_unit) is not None:
        source_digest = source_model.source_digest
        if source_digest is None:
            raise RuntimeError("FI_SCOPED_COMMENCEMENT_SOURCE_DIGEST_UNAVAILABLE")
        record_process_finding(
            kind="TIME.SCOPED_COMMENCEMENT_SOURCE_BOUNDARY",
            message="A separate enacted commencement paragraph was bound to this amendment.",
            source_statute=amendment_id,
            detail={
                "rule_id": unit.rule_id,
                "source_locator": unit.source_locator,
                "source_sha256": source_digest.digest,
                "excluded_from_section": unit.payload_section,
                "clause_text": unit.text[:400],
            },
            role="observation",
            blocking=False,
        )
    ops: list[AmendmentOp] = []
    vts_ops_enrich_done = False
    if not should_apply:
        route_rejection = _run_process_stage(
            "fi.process.route_rejection",
            lambda: ProcessRouteRejectionContext(
                amendment_id=amendment_id,
                parent_id=parent_id,
                parent_title=ctx.title,
                source_title=source_title,
                johto=johto,
                source_model=source_model,
                route_reason=route_reason,
                route_target_amendment_id=acquisition.decision.route_target_amendment_id,
                strict_profile=strict_profile,
                replay_mode=replay_mode,
                lo_ops_out=lo_ops_out,
                vts_skipped_targets=vts_skipped_targets,
                commencement_expiry_override_notes=commencement_expiry_override_notes,
                effect_relation_signals=runtime.effect_relation_signals,
                record_finding=record_process_finding,
                replay_print=_replay_print,
                temporal_events_out=process_call.temporal_events_out,
            ).handle(),
            process_findings=process_findings,
            parent_id=parent_id,
            amendment_id=amendment_id,
        )
        if route_rejection.should_return_state:
            append_ordinary_candidate_rejection(
                "FI_ORDINARY_A3B_ROUTE_REJECTED_BEFORE_CANONICAL_STAGE",
                "the amendment route ended before a canonical operation stage existed",
                (amendment_id, parent_id),
            )
            append_draft_candidate_rejection(
                "fi_pilot_candidate_route_rejected",
                "pilot route ended before canonical candidate compilation",
                source_root=f"sha256:{hashlib.sha256(xml_bytes).hexdigest()}",
                source_snippet=johto,
            )
            append_draft_execution_terminal_if_unowned(
                "pilot process route rejected before execution verification"
            )
            from lawvm.finland.compiler_source_selection.selected_compilation_account import (
                SelectedSourceCompilationOutcome,
            )

            _stage_open_selected_terminal(
                outcome=SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE,
                detail="selected source acquired but route rejected before compilation",
            )
            return _finish_and_publish_selected(state)
        ops = list(route_rejection.ops)
        vts_ops_enrich_done = route_rejection.vts_ops_enrich_done
        skip_to_compile = route_rejection.skip_to_compile
    elif _accepted_route_should_use_vts_side_repeal_only(
        amendment_id=amendment_id,
        parent_id=parent_id,
        parent_title=ctx.title,
        source_title=source_title,
        johto=johto,
        amendment_edge_kind=amendment_edge_kind,
        source_model=source_model,
        strict_profile=strict_profile,
    ):
        route_rejection = _run_process_stage(
            "fi.process.route_rejection",
            lambda: ProcessRouteRejectionContext(
                amendment_id=amendment_id,
                parent_id=parent_id,
                parent_title=ctx.title,
                source_title=source_title,
                johto=johto,
                source_model=source_model,
                route_reason="citation_mismatch_skip",
                route_target_amendment_id="",
                strict_profile=strict_profile,
                replay_mode=replay_mode,
                lo_ops_out=lo_ops_out,
                vts_skipped_targets=vts_skipped_targets,
                commencement_expiry_override_notes=commencement_expiry_override_notes,
                effect_relation_signals=runtime.effect_relation_signals,
                record_finding=record_process_finding,
                replay_print=_replay_print,
                temporal_events_out=process_call.temporal_events_out,
            ).handle(),
            process_findings=process_findings,
            parent_id=parent_id,
            amendment_id=amendment_id,
        )
        if route_rejection.should_return_state:
            append_ordinary_candidate_rejection(
                "FI_ORDINARY_A3B_ROUTE_REJECTED_BEFORE_CANONICAL_STAGE",
                "the citation route ended before a canonical operation stage existed",
                (amendment_id, parent_id),
            )
            append_draft_candidate_rejection(
                "fi_pilot_candidate_route_rejected",
                "pilot route ended before canonical candidate compilation",
                source_root=f"sha256:{hashlib.sha256(xml_bytes).hexdigest()}",
                source_snippet=johto,
            )
            append_draft_execution_terminal_if_unowned(
                "pilot citation route rejected before execution verification"
            )
            from lawvm.finland.compiler_source_selection.selected_compilation_account import (
                SelectedSourceCompilationOutcome,
            )

            _stage_open_selected_terminal(
                outcome=SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE,
                detail=(
                    "selected source acquired but citation route rejected "
                    "before compilation"
                ),
            )
            return _finish_and_publish_selected(state)
        ops = list(route_rejection.ops)
        vts_ops_enrich_done = route_rejection.vts_ops_enrich_done
        skip_to_compile = route_rejection.skip_to_compile
    else:
        skip_to_compile = False

    amendment_tree_metadata = source_model.amendment_tree_metadata(amendment_id)
    # Stamp the byte-level source anchor captured at acquisition (which owns
    # the raw bytes + chosen operative clause) onto the frontend metadata so
    # it reaches OperationSource -> WriteReceipt. None stays fail-loud.
    if acquired.source_anchor is not None:
        amendment_tree_metadata = replace(
            amendment_tree_metadata, source_anchor=acquired.source_anchor
        )

    precompile_selection = _run_process_stage(
        "fi.process.precompile_selection",
        lambda: ProcessPrecompileSelectionContext(
            amendment_id=amendment_id,
            parent_id=parent_id,
            parent_title=ctx.title,
            source_title=source_title,
            johto=johto,
            source_model=source_model,
            strict_profile=strict_profile,
            acquisition=acquisition,
            skip_to_compile=skip_to_compile,
            ops=ops,
            vts_ops_enrich_done=vts_ops_enrich_done,
            lacks_operative_structure=lacks_operative_structure,
            operative_tags=operative_tags,
            source_pathologies=compat_source_pathologies,
            vts_skipped_targets=vts_skipped_targets,
            finding_recorder=finding_recorder,
            replay_print=_replay_print,
            extract_vts_repeals=extract_vts_repeals_fallback,
            enrich_ops_from_amendment_tree=_enrich_ops_from_amendment_tree,
            amendment_metadata=amendment_tree_metadata,
        ).select(),
        process_findings=process_findings,
        parent_id=parent_id,
        amendment_id=amendment_id,
    )
    if precompile_selection.should_return_state:
        append_ordinary_candidate_rejection(
            "FI_ORDINARY_A3B_PRECOMPILE_REJECTED_BEFORE_CANONICAL_STAGE",
            "precompile selection ended before a canonical operation stage existed",
            (amendment_id, parent_id),
        )
        append_draft_candidate_rejection(
            "fi_pilot_candidate_precompile_rejected",
            "pilot precompile selection ended before the canonical candidate stage",
            source_root=f"sha256:{hashlib.sha256(xml_bytes).hexdigest()}",
            source_snippet=johto,
        )
        append_draft_execution_terminal_if_unowned(
            "pilot precompile selection rejected before execution verification"
        )
        from lawvm.finland.compiler_source_selection.selected_compilation_account import (
            SelectedSourceCompilationOutcome,
        )

        _stage_open_selected_terminal(
            outcome=SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE,
            detail=(
                "selected source acquired but precompile selection rejected "
                "before compilation"
            ),
        )
        return _finish_and_publish_selected(state)
    ops = list(precompile_selection.ops)
    vts_ops_enrich_done = precompile_selection.vts_ops_enrich_done

    # The ordinary compiler keeps its deterministic sampled telemetry policy.
    # A requested candidate account for the pinned real pilot needs an
    # occurrence-local totality result, however: a sampled-out check cannot
    # support that account's omission claim.  FULL is the existing warn-only
    # checker over the same canonical parser; it neither selects another
    # parser nor changes replay semantics.
    parse_totality_policy = (
        PARSE_TOTALITY_FULL
        if (
            draft_candidate_sink is not None
            or draft_qualification_sink is not None
            or draft_candidate_apply_join_sink is not None
        )
        and draft_sink_requested
        else PARSE_TOTALITY_SAMPLED
    )
    def _parse_operative_formula() -> ClauseParseResult:
        # Canonical process parse is request-independent: one parse_clause
        # call with the same johto, statute_id, and totality_policy whether or
        # not a source-formula request is present. Standalone parser explicit
        # request roots remain available outside this process waist.
        return parse_clause(
            johto,
            statute_id=amendment_id,
            totality_policy=parse_totality_policy,
        )

    canonical_parse_result = _run_process_stage(
        "fi.process.parse_operative_formula",
        _parse_operative_formula,
        process_findings=process_findings,
        parent_id=parent_id,
        amendment_id=amendment_id,
    )
    if selected_binding is not None:
        parse_input_text = canonical_parse_result.parser_input_text
        if type(parse_input_text) is not str or not parse_input_text:
            raise ValueError(
                "selected occurrence bind requires non-empty parser_input_text"
            )
        if parse_input_text != johto:
            raise ValueError(
                "parser_input_text disagrees with acquired selected "
                "operative formula"
            )
        surface_clause = canonical_parse_result.surface_clause
        if surface_clause is None:
            raise ValueError(
                "selected occurrence bind requires surface_clause parse footing"
            )
        if surface_clause.source_text != parse_input_text:
            raise ValueError(
                "surface_clause.source_text disagrees with parser_input_text"
            )
        if len(surface_clause.verb_groups) != 1:
            raise ValueError(
                "selected occurrence bind requires exactly one surface verb group"
            )
        from lawvm.finland.johtolause.surface_model import SurfaceTargetRef

        surface_profile_labels_list: list[str] = []
        for node in surface_clause.verb_groups[0].nodes:
            if type(node) is not SurfaceTargetRef:
                raise ValueError(
                    "selected occurrence bind requires SurfaceTargetRef "
                    "surface profile nodes"
                )
            surface_profile_labels_list.append(node.label)
        surface_profile_labels = tuple(surface_profile_labels_list)
        if not surface_profile_labels:
            raise ValueError(
                "selected occurrence bind requires non-empty surface profile labels"
            )
        _selected_occurrence_bind.source_expression_population = (
            canonical_parse_result.source_expression_population
        )
        _selected_occurrence_bind.parser_input_text = parse_input_text
        _selected_occurrence_bind.surface_profile_labels = surface_profile_labels
    received_denominator = (
        canonical_parse_result.source_expression_denominator
    )
    if type(received_denominator) is SourceExpressionDenominatorAccount:
        emitted_denominator_check = (
            retain_finland_parser_denominator_emitted_account_check(
                check_source_expression_denominator(
                    received_denominator,
                    parser_input_text=johto,
                )
            )
        )
        if selected_binding is not None:
            # Retain the accepted denominator beside SEP for CONSUMED join;
            # complete_ re-checks BOUND_TO_PARSER_INPUT against parse footing.
            _selected_occurrence_bind.retained_denominator = received_denominator
    elif type(received_denominator) is SourceExpressionDenominatorAbsence:
        emitted_denominator_check = (
            FinlandParserDenominatorAccountCheckUnavailable
            .RECEIVED_TYPED_ABSENCE
        )
    else:
        raise TypeError(
            "parse-result denominator is outside the accepted closed union"
        )
    parser_evidence = canonical_parse_result.parser_evidence
    if type(parser_evidence) is ClauseParserEvidenceTape:
        normalized_parser_text: str | None = parser_evidence.parser_text
        parser_tokens = parser_evidence.parser_tokens
        normalization_rule_ids = parser_evidence.normalization_rule_ids
    else:
        normalized_parser_text = None
        parser_tokens = None
        normalization_rule_ids = None
    parser_denominator_receiving_relation = (
        build_finland_parser_denominator_receiving_relation(
            raw_source_bytes=acquired_source_bytes,
            acquired_clause_text=johto,
            acquisition_raw_clause_text=(
                acquisition.decision.chosen_operative_text
            ),
            acquisition_preamble_text=acquisition.preamble_text,
            acquisition_selected_lane=acquisition.decision.selected_lane,
            selection=acquired.operative_clause_selection,
            received_denominator=received_denominator,
            parse_result=canonical_parse_result,
            emitted_account_check=emitted_denominator_check,
            affecting_work_id=amendment_id,
            affected_work_id=parent_id,
        )
    )
    parser_denominator_receiving_result = (
        check_finland_parser_denominator_receiving(
            parser_denominator_receiving_relation,
            raw_source_bytes=acquired_source_bytes,
            acquired_clause_text=johto,
            acquisition_raw_clause_text=(
                acquisition.decision.chosen_operative_text
            ),
            acquisition_preamble_text=acquisition.preamble_text,
            acquisition_selected_lane=acquisition.decision.selected_lane,
            selection=acquired.operative_clause_selection,
            received_denominator=received_denominator,
            parser_input_text=canonical_parse_result.parser_input_text,
            normalized_parser_text=normalized_parser_text,
            parser_tokens=parser_tokens,
            normalization_rule_ids=normalization_rule_ids,
            emitted_account_check=emitted_denominator_check,
            affecting_work_id=amendment_id,
            affected_work_id=parent_id,
        )
    )
    if type(parser_denominator_receiving_result) not in (
        FinlandParserDenominatorReceivingAgreement,
        FinlandParserDenominatorReceivingDisagreement,
    ):
        raise TypeError(
            "FI_PARSER_DENOMINATOR_RECEIVING_RESULT_SPECIES: "
            "receiving checker must return exactly Agreement or Disagreement"
        )
    if parser_denominator_receiving_results_out is not None:
        parser_denominator_receiving_results_out.append(
            parser_denominator_receiving_result
        )
    # Retain receiving and complete eligibility locally. Absence is not a
    # successful empty account. Eligibility Agreement owns family selection for
    # the checked exact whole-section Replace route; disagreement fails loud
    # and does not authorize ordinary selected-family fallback. The dedicated
    # eligibility observer retains an immutable sequence and rebinds it, so
    # that append shares no storage with any sink of this call.
    parser_denominator_eligibility_account: (
        FinlandExactWholeSectionReplaceEligibilityAccount | None
    ) = None
    parser_denominator_eligibility_result: (
        FinlandParserDenominatorEligibilityResult | None
    ) = None
    if (
        type(parser_denominator_receiving_result)
        is FinlandParserDenominatorReceivingAgreement
    ):
        accepted_denominator = (
            parser_denominator_receiving_result.relation.received_denominator
        )
        if type(accepted_denominator) is not SourceExpressionDenominatorAccount:
            raise TypeError(
                "accepted parser-denominator receiving result requires an account"
            )
        parser_denominator_eligibility_account = (
            classify_finland_parser_denominator_eligibility(
                accepted_denominator,
                receiving_relation_root=(
                    parser_denominator_receiving_result.relation_root
                ),
                selection_disposition=(
                    parser_denominator_receiving_result.selection_disposition
                ),
                affecting_work_id=(
                    parser_denominator_receiving_result.affecting_work_id
                ),
                affected_work_id=(
                    parser_denominator_receiving_result.affected_work_id
                ),
            )
        )
        parser_denominator_eligibility_result = (
            check_finland_parser_denominator_eligibility(
                parser_denominator_eligibility_account,
                denominator=accepted_denominator,
                receiving_relation_root=(
                    parser_denominator_receiving_result.relation_root
                ),
                selection_disposition=(
                    parser_denominator_receiving_result.selection_disposition
                ),
                affecting_work_id=(
                    parser_denominator_receiving_result.affecting_work_id
                ),
                affected_work_id=(
                    parser_denominator_receiving_result.affected_work_id
                ),
            )
        )
        if type(parser_denominator_eligibility_result) not in (
            FinlandParserDenominatorEligibilityAgreement,
            FinlandParserDenominatorEligibilityDisagreement,
        ):
            raise TypeError(
                "FI_PARSER_DENOMINATOR_ELIGIBILITY_RESULT_SPECIES: "
                "eligibility checker must return exactly Agreement or Disagreement"
            )
        if parser_denominator_eligibility_observer is not None:
            parser_denominator_eligibility_observer.record(
                parser_denominator_eligibility_result
            )
    eligible_pre_occurrence_block_retained = False
    if (
        type(parser_denominator_eligibility_result)
        is FinlandParserDenominatorEligibilityAgreement
        and parser_denominator_eligibility_result.account.eligible_count > 0
    ):
        # Producer-owned eligibility is the family-selection owner. Caller
        # source-formula request/sink presence is non-authorizing custody only.
        # Exactly one eligible terminal enters the checked subject helper;
        # in-family negatives must not fall through to ordinary lowering.
        member_effect_inputs = None
        route_publication = None
        derived_source_formula_request = None
        owned_source_formula_request = None
        receiving_for_route = parser_denominator_receiving_result
        eligibility_for_route = parser_denominator_eligibility_result
        if (
            type(receiving_for_route)
            is not FinlandParserDenominatorReceivingAgreement
        ):
            if (
                type(receiving_for_route)
                is FinlandParserDenominatorReceivingDisagreement
            ):
                finding = receiving_for_route.findings[0]
                footing_detail = (
                    "parser-denominator receiving disagreed: "
                    f"{finding.code.value}: {finding.detail}"
                )
            else:
                footing_detail = (
                    "parser-denominator receiving agreement is "
                    "unavailable for the requested source-formula route"
                )
            route_publication = (
                build_finland_source_formula_occurrence_terminal_account(
                    disposition=(
                        FinlandPhysicalOccurrenceDisposition
                        .SOURCE_OCCURRENCE_WITHHELD
                    ),
                    detail=footing_detail,
                )
            )
        elif (
            type(eligibility_for_route)
            is not FinlandParserDenominatorEligibilityAgreement
        ):
            if (
                type(eligibility_for_route)
                is FinlandParserDenominatorEligibilityDisagreement
            ):
                finding = eligibility_for_route.findings[0]
                footing_detail = (
                    "parser-denominator eligibility disagreed: "
                    f"{finding.code.value}: {finding.detail}"
                )
            else:
                footing_detail = (
                    "parser-denominator eligibility agreement is "
                    "unavailable for the requested source-formula route"
                )
            route_publication = (
                build_finland_source_formula_occurrence_terminal_account(
                    disposition=(
                        FinlandPhysicalOccurrenceDisposition
                        .SOURCE_OCCURRENCE_WITHHELD
                    ),
                    detail=footing_detail,
                )
            )
        else:
            eligible_terminals = tuple(
                terminal
                for terminal in eligibility_for_route.account.terminals
                if type(terminal) is EligibleExactWholeSectionReplace
            )
            if len(eligible_terminals) != 1:
                route_publication = (
                    build_finland_source_formula_occurrence_terminal_account(
                        disposition=(
                            FinlandPhysicalOccurrenceDisposition
                            .SOURCE_FORMULA_PROFILE_MISMATCH
                        ),
                        detail=(
                            "checked eligibility account does not contain "
                            "exactly one EligibleExactWholeSectionReplace "
                            "terminal"
                        ),
                    )
                )
            else:
                (selected_terminal,) = eligible_terminals
                owned_request = (
                    FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                        affecting_work_id=selected_terminal.subject.affecting_work_id,
                        affected_work_id=selected_terminal.subject.affected_work_id,
                        labels=selected_terminal.subject.profile.target_labels,
                    )
                )
                owned_source_formula_request = owned_request
                compile_inputs = (
                    _route_checked_subject_member_effect_compile_inputs(
                        amendment_id=amendment_id,
                        parent_id=parent_id,
                        acquisition=acquired,
                        parse_result=canonical_parse_result,
                        receiving_agreement=receiving_for_route,
                        eligibility_agreement=eligibility_for_route,
                        selected_terminal=selected_terminal,
                    )
                )
                if type(compile_inputs) is not FinlandMemberEffectCompileInputs:
                    raise TypeError(
                        "checked-subject member inputs must return "
                        "FinlandMemberEffectCompileInputs"
                    )
                if (
                    compile_inputs.source_expression_population
                    is not (
                        canonical_parse_result
                        .source_expression_population
                    )
                ):
                    raise TypeError(
                        "checked-subject member inputs must retain the "
                        "original source_expression_population identity"
                    )
                derived_source_formula_request = compile_inputs.request
                validate_finland_source_formula_occurrence_account(
                    compile_inputs.formula_account,
                    request=derived_source_formula_request,
                )
                if (
                    compile_inputs.formula_account.disposition
                    is FinlandPhysicalOccurrenceDisposition.VERIFIED
                ):
                    from lawvm.core.promotion_chain_carriers.source_set import (
                        SourceWitnessRecord,
                    )

                    selection = acquired.operative_clause_selection
                    parser_evidence = canonical_parse_result.parser_evidence
                    source_witness = (
                        acquired.source_witness_projection.record
                    )
                    raw_bytes = acquired.source_model.source_bytes
                    population = (
                        canonical_parse_result
                        .source_expression_population
                    )
                    coordinate_observation = (
                        compile_inputs.coordinate_observation
                    )
                    if (
                        type(selection)
                        is not FinlandOperativeClauseSelection
                        or type(parser_evidence)
                        is not ClauseParserEvidenceTape
                        or type(source_witness) is not SourceWitnessRecord
                        or type(raw_bytes) is not bytes
                        or type(population)
                        is not SourceExpressionPopulation
                        or coordinate_observation is None
                    ):
                        raise TypeError(
                            "verified checked-subject formula return "
                            "lacks original acquired products needed "
                            "for physical occurrence reconstruction"
                        )
                    rebuilt_account = (
                        build_finland_source_formula_occurrence(
                            profile=owned_request.profile,
                            source_witness=source_witness,
                            coordinate_observation=(
                                coordinate_observation
                            ),
                            raw_bytes=raw_bytes,
                            selection=selection,
                            parser_evidence=parser_evidence,
                            source_expression_population=population,
                        )
                    )
                    rebuild_mismatch = (
                        rebuilt_account.disposition
                        is not (
                            FinlandPhysicalOccurrenceDisposition.VERIFIED
                        )
                        or rebuilt_account
                        != compile_inputs.formula_account
                    )
                    mismatch_details: list[str] = []
                    if derived_source_formula_request != owned_request:
                        mismatch_details.append(
                            "checked-subject request does not match the "
                            "producer-owned eligible subject"
                        )
                    if rebuild_mismatch:
                        mismatch_details.append(
                            "returned formula account does not match physical "
                            "reconstruction from original acquired inputs"
                        )
                    if mismatch_details:
                        route_publication = (
                            build_finland_source_formula_occurrence_terminal_account(
                                disposition=(
                                    FinlandPhysicalOccurrenceDisposition
                                    .SOURCE_FORMULA_PROFILE_MISMATCH
                                ),
                                detail="; ".join(mismatch_details),
                            )
                        )
                    else:
                        # Verified producer-owned eligible subject. Production
                        # follows that subject when the required handoff is
                        # complete. An observation request may change the
                        # published account. It does not decide execution.
                        # The claim list is not extended.
                        required_handoff_complete = (
                            maintained_requirement is None
                            or _complete_maintained_selected_family_handoff(
                                process_call.compiler_source_handoff
                            )
                        )
                        if required_handoff_complete:
                            member_effect_inputs = compile_inputs
                        route_publication = (
                            compile_inputs.formula_account
                        )
                else:
                    if derived_source_formula_request == owned_request:
                        route_publication = compile_inputs.formula_account
                    else:
                        route_publication = (
                            build_finland_source_formula_occurrence_terminal_account(
                                disposition=(
                                    FinlandPhysicalOccurrenceDisposition
                                    .SOURCE_FORMULA_PROFILE_MISMATCH
                                ),
                                detail=(
                                    "checked-subject request does not match the "
                                    "producer-owned eligible subject"
                                ),
                            )
                        )
        if route_publication is None:
            raise AssertionError(
                "eligibility-owned checked route produced no publication account"
            )
        if type(route_publication) is not FinlandSourceFormulaOccurrenceAccount:
            raise TypeError(
                "FI_SOURCE_FORMULA_CONSTRUCTION_RESULT_SPECIES: "
                "producer construction must return exactly FinlandSourceFormulaOccurrenceAccount"
            )
        if result_builder.source_formula_construction_accounts:
            raise RuntimeError(
                "FI_SOURCE_FORMULA_CONSTRUCTION_RESULT_DUPLICATE: "
                "one process invocation already retained its construction result"
            )
        result_builder.source_formula_construction_accounts = (route_publication,)
        sink_request = (
            source_formula_request_for_route
            if source_formula_request is not None
            else owned_source_formula_request
        )
        sink_account = route_publication
        if (
            source_formula_request_for_route is not None
            and owned_source_formula_request is not None
            and source_formula_request_for_route != owned_source_formula_request
        ):
            sink_account = build_finland_source_formula_occurrence_terminal_account(
                disposition=(
                    FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
                ),
                detail=(
                    "producer-derived checked subject does not match the "
                    "original validated caller request"
                ),
            )
            route_publication = sink_account
            result_builder.source_formula_construction_accounts = (sink_account,)
            # Caller near-miss changes the published observation only.
            # Production keeps the verified producer-owned subject.
        if (
            source_formula_request is not None
            and source_formula_request_for_route is None
        ):
            # The caller request does not name this route. That changes the
            # published observation. It does not clear production custody.
            if (
                route_publication.disposition
                is FinlandPhysicalOccurrenceDisposition.VERIFIED
            ):
                route_publication = (
                    build_finland_source_formula_occurrence_terminal_account(
                        disposition=(
                            FinlandPhysicalOccurrenceDisposition
                            .SOURCE_FORMULA_PROFILE_MISMATCH
                        ),
                        detail=(
                            "source formula request route does not match "
                            "this process call"
                        ),
                    )
                )
                result_builder.source_formula_construction_accounts = (
                    route_publication,
                )
                sink_account = route_publication
        if (
            source_formula_sink is not None
            and sink_request is not None
            and source_formula_observer_failure is None
        ):
            source_formula_sink.replace(sink_request, sink_account)
    else:
        member_effect_inputs = None
        if (
            source_formula_sink is not None
            and source_formula_request_for_route is not None
            and source_formula_observer_failure is None
            and type(parser_denominator_eligibility_result) is FinlandParserDenominatorEligibilityAgreement
            and parser_denominator_eligibility_result.account.eligible_count == 0
        ):
            account = parser_denominator_eligibility_result.account
            source_formula_sink.replace(
                source_formula_request_for_route,
                build_finland_source_formula_occurrence_terminal_account(
                    disposition=(
                        FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
                        if account.denominator_unit_count > 0 and account.outside_count == account.denominator_unit_count
                        else FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
                    ),
                    detail="complete eligibility has no eligible exact whole-section Replace source subject",
                ),
            )
        if (
            source_formula_sink is not None
            and source_formula_request_for_route is not None
            and source_formula_observer_failure is None
            and (
                type(parser_denominator_receiving_result) is FinlandParserDenominatorReceivingDisagreement
                or type(parser_denominator_eligibility_result) is FinlandParserDenominatorEligibilityDisagreement
            )
        ):
            if type(parser_denominator_receiving_result) is FinlandParserDenominatorReceivingDisagreement:
                finding = parser_denominator_receiving_result.findings[0]
                footing_detail = f"parser-denominator receiving disagreed: {finding.code.value}: {finding.detail}"
            else:
                if type(parser_denominator_eligibility_result) is not FinlandParserDenominatorEligibilityDisagreement:
                    raise TypeError("source negative projection requires a typed eligibility disagreement")
                finding = parser_denominator_eligibility_result.findings[0]
                footing_detail = f"parser-denominator eligibility disagreed: {finding.code.value}: {finding.detail}"
            source_formula_sink.replace(
                source_formula_request_for_route,
                build_finland_source_formula_occurrence_terminal_account(
                    disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
                    detail=footing_detail,
                ),
            )
    if (
        member_effect_inputs is None
        and type(parser_denominator_eligibility_result)
        is FinlandParserDenominatorEligibilityAgreement
        and type(parser_denominator_receiving_result)
        is FinlandParserDenominatorReceivingAgreement
        and parser_denominator_eligibility_result.account.eligible_count > 0
        and result_builder.source_formula_construction_accounts
    ):
        # Eligible subject existed but typed construction left member inputs
        # absent before plan/transition roots exist. Cover every domain
        # refusal disposition, not only SOURCE_OCCURRENCE_WITHHELD.
        accepted_denominator_for_source_negatives = (
            parser_denominator_receiving_result.relation.received_denominator
        )
        if type(accepted_denominator_for_source_negatives) is not (
            SourceExpressionDenominatorAccount
        ):
            raise TypeError(
                "source-compilation negative custody requires the accepted "
                "denominator account"
            )
        construction_accounts = result_builder.source_formula_construction_accounts
        if len(construction_accounts) != 1:
            raise RuntimeError(
                "eligible pre-occurrence block requires the retained "
                "construction account"
            )
        construction_account = construction_accounts[0]
        if (
            construction_account.disposition
            is FinlandPhysicalOccurrenceDisposition.VERIFIED
        ):
            raise RuntimeError(
                "FI_SOURCE_FORMULA_CONSTRUCTION_MEMBER_INPUTS_MISSING: "
                "verified construction must produce member effect inputs"
            )
        # Verified Replace already took the checked-transition ingress.
        # A non-verified eligible subject has no sealed outcome. Retain the
        # same unresolved source-compilation history for maintained and
        # unregistered subjects, and do not execute the selected operation
        # on the ordinary compiler.
        history_pair = (
            _rebuild_and_adapt_eligible_pre_occurrence_source_compilation(
                eligibility_account=parser_denominator_eligibility_result.account,
                receiving_relation=parser_denominator_receiving_result.relation,
                acquired_source_bytes=acquired_source_bytes,
                denominator=accepted_denominator_for_source_negatives,
                blocked_upstream_root=construction_account.evidence_root,
                reason_code=(
                    "eligible_pre_occurrence_block:"
                    f"{construction_account.disposition.value}"
                ),
            )
        )
        _retain_source_compilation_history_account(
            result_builder=result_builder,
            expected_account=history_pair.expected_account,
            proposed_account=history_pair.proposed_account,
        )
        eligible_pre_occurrence_block_retained = True
    if (
        not eligible_pre_occurrence_block_retained
        and type(parser_denominator_eligibility_result)
        is FinlandParserDenominatorEligibilityAgreement
        and type(parser_denominator_receiving_result)
        is FinlandParserDenominatorReceivingAgreement
        and (
            parser_denominator_eligibility_result.account.unavailable_count
            + parser_denominator_eligibility_result.account.contradicted_count
            + parser_denominator_eligibility_result.account.invalid_count
        )
        > 0
    ):
        from lawvm.finland.checked_transition_history_ingress import (
            adapt_finland_source_compilation_eligibility_negatives_to_history_input,
            rebuild_finland_source_compilation_eligibility_negatives_history_input,
        )

        accepted_denominator_for_source_negatives = (
            parser_denominator_receiving_result.relation.received_denominator
        )
        if type(accepted_denominator_for_source_negatives) is not (
            SourceExpressionDenominatorAccount
        ):
            raise TypeError(
                "source-compilation negative custody requires the accepted "
                "denominator account"
            )
        expected_source_compilation_account = (
            rebuild_finland_source_compilation_eligibility_negatives_history_input(
                eligibility_account=parser_denominator_eligibility_result.account,
                receiving_relation=parser_denominator_receiving_result.relation,
                acquired_source_bytes=acquired_source_bytes,
                denominator=accepted_denominator_for_source_negatives,
            )
        )
        proposed_source_compilation_account = (
            adapt_finland_source_compilation_eligibility_negatives_to_history_input(
                eligibility_account=parser_denominator_eligibility_result.account,
                receiving_relation=parser_denominator_receiving_result.relation,
                acquired_source_bytes=acquired_source_bytes,
                denominator=accepted_denominator_for_source_negatives,
            )
        )
        _retain_source_compilation_history_account(
            result_builder=result_builder,
            expected_account=expected_source_compilation_account,
            proposed_account=proposed_source_compilation_account,
        )
    draft_parse_result = canonical_parse_result
    target_version_recovery_bindings = build_target_version_recovery_binding_set(
        parse_result=canonical_parse_result,
        amendment_id=amendment_id,
        source_language_witness=amendment_tree_metadata.source_language_witness,
    )

    frontend_normalization_findings: tuple[Finding, ...] = ()
    observer_full_normalized_ops: list[AmendmentOp] | None = None
    observer_selected_partition_ops: tuple[AmendmentOp, ...] = ()
    observer_selected_resolved: list[ResolvedOp] | None = None
    original_operation_capture_refusal_active = False
    parser_partition_refused = False
    unit_owned_selected_path = _amendment_vertical_unit_owns_selected_subject(
        selected_binding=selected_binding,
        member_effect_inputs=member_effect_inputs,
        vts_ops_enrich_done=vts_ops_enrich_done,
    )
    # Maintained handoff attempts poison predecessor member meaning even when
    # plan check / unit compile is non-AGREED (no-predecessor-restore).
    selected_family_blocks_predecessor = (
        unit_owned_selected_path
        or _maintained_selected_family_blocks_predecessor_member_meaning(
            selected_binding=selected_binding,
            vts_ops_enrich_done=vts_ops_enrich_done,
        )
    )
    if selected_family_blocks_predecessor:
        # Poison ProcessFrontendNormalizationContext.run as authority for
        # member meaning on maintained selected-family attempts (success or
        # fail-closed). Outside-profile compatibility retains normalize.
        ops = []
        frontend_normalization_findings = ()
        observer_full_normalized_ops = None
        observer_selected_partition_ops = ()
        observer_selected_resolved = None
        original_operation_capture_refusal_active = False
    elif not vts_ops_enrich_done:
        normalization_captures = normalization_capture_out if normalization_capture_out is not None else []
        normalization_base = ctx.base_ir
        descendant_context = ParserPartitionDescendantContext(
            affected_work_id=(
                ctx.work_identity_binding.engine_work_id
                if ctx.work_identity_binding is not None
                else engine_statute_id(ctx.id)
            ),
            base_ir=normalization_base,
            live_ir=state.ir,
            live_revision=state.revision,
        )
        try:
            phase2_result = _run_process_stage(
                "fi.process.frontend_normalization",
                lambda: ProcessFrontendNormalizationContext(
                    johto=johto,
                    parse_result=canonical_parse_result,
                    source_model=source_model,
                    state=state,
                    base_ir=normalization_base,
                    amendment_id=amendment_id,
                    source_title=source_title,
                    used_preamble_body_fallback=used_preamble_body_fallback,
                    parent_id=parent_id,
                    strict_profile=strict_profile,
                    regex_recognition_coverage_out=regex_recognition_coverage_out,
                    normalize_and_compile_ops=normalize_and_compile_ops,
                    amendment_metadata=amendment_tree_metadata,
                    source_revision=acquired.source_witness_projection.record,
                    normalization_capture_out=normalization_captures,
                    partition_context=descendant_context,
                    source_slot=process_call.parent_source_slot,
                    checked_clause=(
                        parser_denominator_receiving_result
                        if type(parser_denominator_receiving_result)
                        is FinlandParserDenominatorReceivingAgreement
                        else None
                    ),
                ).run(),
                process_findings=process_findings,
                parent_id=parent_id,
                amendment_id=amendment_id,
            )
        except FiOriginalOperationCaptureDenominatorHashUnbound as capture_refusal:
            receiving_has_account_check = (
                type(parser_denominator_receiving_result)
                is FinlandParserDenominatorReceivingDisagreement
                and any(
                    finding.code
                    is FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK
                    for finding in parser_denominator_receiving_result.findings
                )
            )
            if not receiving_has_account_check:
                raise
            capture_finding = Finding(
                kind=FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND,
                role="obligation",
                stage="original_operation_capture",
                source_statute=amendment_id,
                blocking=True,
                detail={
                    "capture_code": (
                        FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
                    ),
                    "parser_input_hash": capture_refusal.parser_input_hash,
                    "account_source_hash": capture_refusal.account_source_hash,
                    "account_root": capture_refusal.account_root,
                    "clause_text": capture_refusal.clause_text,
                    "corrective_action": capture_refusal.corrective_action,
                    "operation_count": len(capture_refusal.operations),
                    "lowering_diagnostic_count": len(
                        capture_refusal.lowering_diagnostics
                    ),
                    "strict_disposition": "block",
                },
            )
            if type(parser_denominator_receiving_result) is not FinlandParserDenominatorReceivingDisagreement:
                raise AssertionError("invariant violated: type(parser_denominator_receiving_result) is FinlandParserDenominatorReceivingDisagreement")
            custody = FiOriginalOperationCaptureRefusalCustody(
                parse_result=canonical_parse_result,
                operations=capture_refusal.operations,
                lowering_diagnostics=capture_refusal.lowering_diagnostics,
                parser_input_hash=capture_refusal.parser_input_hash,
                account_source_hash=capture_refusal.account_source_hash,
                account_root=capture_refusal.account_root,
                clause_text=capture_refusal.clause_text,
                corrective_action=capture_refusal.corrective_action,
                capture_finding=capture_finding,
                receiving_result=parser_denominator_receiving_result,
            )
            result_builder.original_operation_capture_refusal_accounts = (
                custody,
            )
            process_findings.append(capture_finding)
            for diagnostic in capture_refusal.lowering_diagnostics:
                compat_elaboration_observations.append(
                    {
                        "kind": diagnostic.kind,
                        "stage": "frontend_compile",
                        "source_statute": amendment_id,
                        "message": diagnostic.reason,
                        "node_kind": diagnostic.node_kind,
                        "rule_id": diagnostic.rule_id,
                        "sequence": diagnostic.sequence,
                        "scope": (
                            str(diagnostic.scope)
                            if diagnostic.scope is not None
                            else ""
                        ),
                        "detail": diagnostic.detail or "",
                    }
                )
            for parse_finding in canonical_parse_result.findings:
                if parse_finding.role == "observation":
                    compat_elaboration_observations.append(
                        {
                            **dict(parse_finding.detail),
                            "kind": parse_finding.kind,
                            "stage": parse_finding.stage,
                            "source_statute": (
                                parse_finding.source_statute or amendment_id
                            ),
                        }
                    )
                elif parse_finding.role in ("obligation", "violation"):
                    process_findings.append(parse_finding)
            ops = []
            member_effect_inputs = None
            original_operation_capture_refusal_active = True
        else:
            if type(phase2_result) is not FrontendNormalizationResult:
                raise TypeError(
                    "frontend normalization success requires "
                    "FrontendNormalizationResult"
                )
            producer_capture = normalization_captures[0] if len(normalization_captures) == 1 else None
            parser_operation_partition_inputs = ParserOperationPartitionInputs(
                parse_result=canonical_parse_result,
                normalization=phase2_result,
                received_denominator=received_denominator,
                emitted_account_check=emitted_denominator_check,
                receiving_relation=parser_denominator_receiving_relation,
                receiving_result=parser_denominator_receiving_result,
                eligibility_account=parser_denominator_eligibility_account,
                eligibility_result=parser_denominator_eligibility_result,
                raw_source_bytes=acquired_source_bytes,
                source_revision=acquired.source_witness_projection.record,
                acquired_clause_text=johto,
                acquisition_raw_clause_text=acquisition.decision.chosen_operative_text,
                acquisition_preamble_text=acquisition.preamble_text,
                acquisition_selected_lane=acquisition.decision.selected_lane,
                selection=acquired.operative_clause_selection,
                affecting_work_id=amendment_id,
                affected_work_id=parent_id,
                metadata=amendment_tree_metadata,
                descendant_context=descendant_context,
                normalization_capture=producer_capture,
                consumed_staged_read=consumed_staged_read,
            )
            parser_operation_partition_proposal = propose_parser_operation_partition(
                parse_result=canonical_parse_result,
                original_product=phase2_result.original_legal_operation_product,
                normalized_operations=phase2_result.ops,
            )
            parser_operation_partition_result = check_parser_operation_partition(
                inputs=parser_operation_partition_inputs,
                proposal=parser_operation_partition_proposal,
                producer_capture=producer_capture,
            )
            # Anchor the original returned-body partition result once, before
            # structural prep mutates the working op list. Optional sink receives
            # the same occurrence.
            if result_builder.parser_operation_partition_results:
                raise RuntimeError(
                    "FI_PARSER_OPERATION_PARTITION_RESULT_DUPLICATE: "
                    "one process invocation already retained its partition result"
                )
            result_builder.parser_operation_partition_results = (
                parser_operation_partition_result,
            )
            if parser_operation_partition_results_out is not None:
                parser_operation_partition_results_out.append(
                    parser_operation_partition_result
                )
            if type(parser_operation_partition_result) is ParserOperationPartitionAgreement:
                selected_partition_ops = (
                    parser_operation_partition_result.selected_operations
                )
                ordinary_partition_ops = (
                    parser_operation_partition_result.ordinary_operations
                )
                if selected_partition_ops and any(
                    any(selected is ordinary for ordinary in ordinary_partition_ops)
                    for selected in selected_partition_ops
                ):
                    raise RuntimeError(
                        "FI_SELECTED_PARTITION_ORDINARY_LEAK: "
                        "selected-family partition occurrences also appear in "
                        "ordinary_operations"
                    )
                selected_ordinary_routing = route_selected_partition_ordinary_ops(
                    selected_operation_count=len(selected_partition_ops),
                    member_effect_inputs_present=member_effect_inputs is not None,
                    source_compilation_history_account_count=len(
                        result_builder.source_compilation_history_accounts
                    ),
                    draft_sink_requested=draft_sink_requested,
                )
                if selected_ordinary_routing.strip_selected_from_ordinary:
                    ops = list(ordinary_partition_ops)
                    # Draft observer still needs canonical stages over the full
                    # normalized population; apply/fold keep the stripped ordinary
                    # stream so selected-family ops are not double-carried.
                    if draft_sink_requested:
                        observer_full_normalized_ops = list(phase2_result.ops)
                        observer_selected_partition_ops = tuple(
                            selected_partition_ops
                        )
                else:
                    ops = list(phase2_result.ops)
            elif type(parser_operation_partition_result) is ParserOperationOutsideFamilyAgreement:
                if parser_operation_partition_result.normalized_operations is not phase2_result.ops:
                    raise ValueError("FI_OUTSIDE_FAMILY_NORMALIZED_CUSTODY: dispatch lost the actual normalized tuple")
                ops = list(phase2_result.ops)
                member_effect_inputs = None
            elif type(parser_operation_partition_result) is ParserOperationPartitionDisagreement:
                parser_partition_refused = True
                ops = []
                member_effect_inputs = None
                partition_findings = parser_operation_partition_result.findings
                checked_withheld = parser_operation_partition_result.checked_withheld_annex_effects
                reason = "source-to-normalized operation partition did not reconstruct"
                if checked_withheld:
                    reason = (
                        "checked annex effects are withheld from replay"
                        if len(checked_withheld) == len(partition_findings)
                        else "checked annex effects are withheld and other partition checks failed"
                    )
                process_findings.append(Finding(
                    kind="ELAB.STRICT_REJECTED_OPERATION",
                    role="obligation",
                    stage="parser_operation_partition",
                    source_statute=amendment_id,
                    blocking=True,
                    detail={
                        "rule_id": PARSER_OPERATION_PARTITION_RULE_ID,
                        "clause_text": johto[:400],
                        "reason": reason,
                        "codes": [finding.code.value for finding in partition_findings],
                        "subjects": [finding.subject for finding in partition_findings],
                        "details": [finding.detail for finding in partition_findings],
                        "original_operation_count": len(phase2_result.original_legal_operation_product.operations),
                        "normalized_operation_count": len(phase2_result.ops),
                        "strict_disposition": "block",
                    },
                ))
                if (
                    maintained_requirement is not None
                    and not eligible_pre_occurrence_block_retained
                    and type(parser_denominator_eligibility_result)
                    is FinlandParserDenominatorEligibilityAgreement
                    and type(parser_denominator_receiving_result)
                    is FinlandParserDenominatorReceivingAgreement
                    and parser_denominator_eligibility_result.account.eligible_count > 0
                ):
                    from lawvm.finland.checked_transition_history_ingress import (
                        parser_operation_partition_disagreement_upstream_root,
                    )

                    accepted_denominator_for_source_negatives = (
                        parser_denominator_receiving_result.relation.received_denominator
                    )
                    if type(accepted_denominator_for_source_negatives) is not (
                        SourceExpressionDenominatorAccount
                    ):
                        raise TypeError(
                            "source-compilation negative custody requires the accepted "
                            "denominator account"
                        )
                    history_pair = (
                        _rebuild_and_adapt_eligible_pre_occurrence_source_compilation(
                            eligibility_account=(
                                parser_denominator_eligibility_result.account
                            ),
                            receiving_relation=(
                                parser_denominator_receiving_result.relation
                            ),
                            acquired_source_bytes=acquired_source_bytes,
                            denominator=accepted_denominator_for_source_negatives,
                            blocked_upstream_root=(
                                parser_operation_partition_disagreement_upstream_root(
                                    parser_operation_partition_result
                                )
                            ),
                            reason_code="eligible_pre_occurrence_partition_refusal",
                        )
                    )
                    _retain_source_compilation_history_account(
                        result_builder=result_builder,
                        expected_account=history_pair.expected_account,
                        proposed_account=history_pair.proposed_account,
                        allow_replace=True,
                    )
                    eligible_pre_occurrence_block_retained = True
            else:
                raise TypeError("partition checker returned outside its closed result union")
            frontend_normalization_findings = (
                phase2_result.canonical_stage_findings
            )
            amendment_temporal_events.extend(phase2_result.temporal_events)
            append_unique_effect_refs(
                runtime.source_effects,
                phase2_result.source_effects,
                subject="process frontend normalization",
            )
            append_unique_effect_relations(
                runtime.effect_relations,
                phase2_result.effect_relations,
                subject="process frontend normalization",
            )
            append_unique_effect_lifecycle_events(
                runtime.effect_lifecycle_events,
                phase2_result.effect_lifecycle_events,
                subject="process frontend normalization",
            )
            compat_elaboration_observations.extend(phase2_result.elaboration_observations)
            process_findings.extend(phase2_result.process_findings)
    else:
        # The VTS lane legitimately skips structural frontend compilation,
        # but the shared canonical parse still owns its diagnostics.  The
        # normal lane receives these through frontend_compile exactly once.
        process_findings.extend(canonical_parse_result.findings)

    ops = _run_process_stage(
        "fi.process.structural_prepare",
        lambda: ProcessStructuralPrepareContext(
            amendment_id=amendment_id,
            target_statute=ctx.id,
            ops=ops,
            chapter_seed_skip=chapter_seed_skip,
            restructure_plans=effective_restructure_plans_out,
            elaboration_observations=compat_elaboration_observations,
            replay_print=_replay_print,
        ).prepare(),
        process_findings=process_findings,
        parent_id=parent_id,
        amendment_id=amendment_id,
    )

    if original_operation_capture_refusal_active:
        temporal_authority: AmendmentTemporalAuthority | None = None
        amendment_effective_date = None
        amendment_expiry_date = None
        amendment_issue_date = None
    else:
        temporal_authority = _run_process_stage(
            "fi.process.temporal_authority",
            lambda: ProcessTemporalAuthorityContext(
                amendment_id=amendment_id,
                parse_result=canonical_parse_result,
                source_model=source_model,
                record_finding=record_process_finding,
            ).derive(),
            process_findings=process_findings,
            parent_id=parent_id,
            amendment_id=amendment_id,
        )

        amendment_effective_date = temporal_authority.effective_date
        amendment_expiry_date = temporal_authority.expiry_date
        amendment_issue_date = temporal_authority.issue_date

    source_group_binding_requested = (
        source_group_binding_results_out is not None
        and amendment_id == FI_SOURCE_GROUP_BINDING_PILOT_AMENDMENT_ID
    )
    ordinary_candidate_profile_bound = (
        ordinary_candidate_dossier_requested
        and parent_id == FI_2026_87_AFFECTED_WORK_ID
        and engine_statute_id(ctx.id) == FI_2026_87_AFFECTED_WORK_ID
    )
    stage_observation_requested = (
        (
            (
                draft_candidate_sink is not None
                or draft_qualification_sink is not None
                or draft_candidate_apply_join_sink is not None
            )
            and draft_sink_requested
        )
        or source_group_binding_requested
        or ordinary_candidate_dossier_requested
        or canonical_op_stages is not None
    )
    amendment_vertical_stage_unavailable_emitted = False
    if selected_family_blocks_predecessor:
        # Do not arm empty capture as observed success; poison compile.
        canonical_stage_capture = None
        canonical_stage_sink = None
        _emit_amendment_vertical_unavailable_stage_terminals(
            amendment_id=amendment_id,
            process_findings=process_findings,
            source_group_binding_requested=source_group_binding_requested,
            source_group_binding_results_out=source_group_binding_results_out,
            ordinary_candidate_dossier_requested=ordinary_candidate_dossier_requested,
            ordinary_candidate_dossiers_out=ordinary_candidate_dossiers_out,
            stage_observation_requested=stage_observation_requested,
        )
        if stage_observation_requested:
            amendment_vertical_stage_unavailable_emitted = True
            if ordinary_candidate_dossier_requested:
                ordinary_candidate_dossier_terminal_emitted = True
    else:
        canonical_stage_capture = (
            []
            if (
                (
                    draft_candidate_sink is not None
                    or draft_qualification_sink is not None
                    or draft_candidate_apply_join_sink is not None
                )
                and draft_sink_requested
            )
            or source_group_binding_requested
            or ordinary_candidate_dossier_requested
            else None
        )
        canonical_stage_sink = (
            canonical_stage_capture
            if canonical_stage_capture is not None
            else canonical_op_stages
        )
    call_member_effect_populations: list | None = None
    if member_effect_inputs is not None:
        # Verified selected-family source-formula route: always build the
        # closed member-effect population so the direct consumer can seal
        # and fold (sink append remains optional).
        call_member_effect_populations = []
    compile_result: PhaseResult[list[ResolvedOp]] | None = None
    if selected_family_blocks_predecessor:
        from lawvm.finland.amendment_member_effect import (
            observe_finland_member_effect_population,
        )

        # Poison compile_amendment_ops as member-meaning authority. When
        # member/formula inputs were established, build the population from
        # those inputs only. When inputs failed or were omitted, withhold
        # population/compile entirely — do not restore predecessor meaning.
        if member_effect_inputs is not None:
            if call_member_effect_populations is None:
                raise AssertionError("invariant violated: call_member_effect_populations is not None")
            population_from_unit_inputs = observe_finland_member_effect_population(
                member_effect_inputs=member_effect_inputs,
                source_model=source_model,
            )
            call_member_effect_populations.append(population_from_unit_inputs)
    else:
        from lawvm.core.parse_witness import ParseWitness

        def _eligible_exact_whole_section_replace_ops(
            operations: list[AmendmentOp],
        ) -> tuple[AmendmentOp, ...]:
            """Ops whose witness is an EligibleExactWholeSectionReplace terminal."""

            eligibility = parser_denominator_eligibility_result
            if type(eligibility) is not FinlandParserDenominatorEligibilityAgreement:
                return ()
            eligible_roots = {
                terminal.source_unit_root
                for terminal in eligibility.account.terminals
                if type(terminal) is EligibleExactWholeSectionReplace
            }
            if not eligible_roots:
                return ()
            denominator = canonical_parse_result.source_expression_denominator
            if type(denominator) is not SourceExpressionDenominatorAccount:
                return ()
            expressions = tuple(
                expression
                for expression in denominator.expressions
                if expression.root in eligible_roots
            )
            if not expressions:
                return ()
            blocked: list[AmendmentOp] = []
            for operation in operations:
                legal_operation = operation.lo
                if legal_operation is None:
                    continue
                witness = legal_operation.parse_witness
                if type(witness) is not ParseWitness:
                    continue
                if any(
                    witness.rule_id == expression.draft.witness_rule_id
                    and witness.source_span == expression.draft.span
                    for expression in expressions
                ):
                    blocked.append(operation)
            return tuple(blocked)

        def _without_eligible_exact_replaces(
            operations: list[AmendmentOp],
        ) -> list[AmendmentOp]:
            """Keep every other amendment on the ordinary compiler."""

            blocked = _eligible_exact_whole_section_replace_ops(operations)
            retained: list[AmendmentOp] = []
            removed = False
            for operation in operations:
                if any(operation is item for item in blocked) or any(
                    operation is selected
                    for selected in observer_selected_partition_ops
                ):
                    removed = True
                    continue
                retained.append(operation)
            if not removed:
                return operations
            return retained

        if (
            observer_full_normalized_ops is not None
            and canonical_stage_capture is not None
        ):
            # Observation-only compile. Eligible exact whole-section Replace
            # stays off this argument list; other normalized ops stay on it.
            observer_compile_ops = _without_eligible_exact_replaces(
                observer_full_normalized_ops
            )
            pre_observer_revision = state.revision
            with muutos_node_lookup_cache_scope():
                observer_compile_result = compile_amendment_ops(
                    state,
                    observer_compile_ops,
                    source_model,
                    johto,
                    replay_mode,
                    compiled_ops_out=None,
                    strict_profile=strict_profile,
                    source_ref=amendment_id,
                    source_title=source_title,
                    target_statute=ctx.id,
                    canonical_op_stage_out=canonical_stage_capture,
                    upstream_findings=frontend_normalization_findings,
                    parse_result=canonical_parse_result,
                    member_effect_inputs=None,
                    member_effect_populations_out=None,
                )
            if state.revision != pre_observer_revision:
                raise RuntimeError(
                    "FI_DRAFT_OBSERVER_COMPILE_MUTATION: "
                    "observation-only full-normalized compile must not mutate "
                    "process state revision"
                )
            selected_op_ids = {
                op.op_id for op in observer_selected_partition_ops if op.op_id
            }
            compiled_selected_ids = {
                op.op_id
                for op in observer_compile_ops
                if op.op_id and op.op_id in selected_op_ids
            }
            observer_selected_resolved = [
                resolved_op
                for resolved_op in observer_compile_result.output
                if (resolved_op.op.op_id or resolved_op.op_id)
                in compiled_selected_ids
            ]
            if compiled_selected_ids and not observer_selected_resolved:
                raise RuntimeError(
                    "FI_DRAFT_OBSERVER_SELECTED_RESOLVED_MISSING: "
                    "observation-only full-normalized compile retained no "
                    "selected-family ResolvedOp for draft section capture"
                )
            # Main compile must not re-append into the draft capture sink, and must
            # not publish an empty strip-main stage that later sits beside the
            # observer-populated capture when both sinks are armed.
            canonical_stage_sink = None
        ordinary_compile_ops = _without_eligible_exact_replaces(ops)
        sparse_replay_prefix = (
            process_call.capture_sparse_replay_prefix()
            if process_call.capture_sparse_replay_prefix is not None
            and any(op.target_version_statute_id for op in ordinary_compile_ops)
            else None
        )
        with muutos_node_lookup_cache_scope():
            compile_result = compile_amendment_ops(
                state,
                ordinary_compile_ops,
                source_model,
                johto,
                replay_mode,
                compiled_ops_out=compiled_ops_out,
                strict_profile=strict_profile,
                source_ref=amendment_id,
                source_title=source_title,
                target_statute=ctx.id,
                canonical_op_stage_out=canonical_stage_sink,
                upstream_findings=frontend_normalization_findings,
                parse_result=canonical_parse_result,
                member_effect_inputs=member_effect_inputs,
                member_effect_populations_out=call_member_effect_populations,
                sparse_replay_prefix=sparse_replay_prefix,
                subsection_context_compile_evidence_out=(
                    subsection_context_compile_evidence
                ),
            )
    structural_replace_consumer_account = None
    if call_member_effect_populations is not None:
        if member_effect_populations_out is not None:
            member_effect_populations_out.extend(call_member_effect_populations)
        # Exactly one selected population is required before any checked
        # handoff, seal, consumer, or fold side effect is entered.
        if len(call_member_effect_populations) != 1:
            _raise_fixed_date_plan_route_admission(
                "FI_FIXED_DATE_PLAN_ROUTE_POPULATION_CARDINALITY",
                "call_member_effect_populations",
                "compile exactly one selected member-effect population",
                len(call_member_effect_populations),
            )
        from lawvm.core.promotion_chain_carriers.state_snapshot import (
            ImmutableIRStateSnapshot as _ConsumerBeforeSnapshot,
        )
        from lawvm.finland.structural_replace_transition import (
            FinlandStructuralReplaceTransitionContext,
            seal_finland_structural_replace_transition_population,
        )
        from lawvm.finland.structural_replace_transition_check import (
            check_finland_structural_replace_transition_population,
        )
        from lawvm.finland.structural_replace_transition_consumer import (
            FinlandStructuralReplaceConsumerAccount,
            FinlandStructuralReplaceConsumerBlocked,
            consume_finland_structural_replace_transition_outcomes,
        )
        from lawvm.finland.structural_replace_transition_consumer_check import (
            FinlandStructuralReplaceConsumerAgreement,
            FinlandStructuralReplaceConsumerDisagreement,
            check_finland_structural_replace_consumer_result,
        )

        population = call_member_effect_populations[0]
        if type(temporal_authority) is not AmendmentTemporalAuthority:
            raise TypeError(
                "fixed-date plan route requires exact AmendmentTemporalAuthority"
            )
        qualification = source_model.effective_date_qualification()
        checked_handoff: FinlandCheckedCompiledExactSectionReplace | None = None
        if selected_family_blocks_predecessor:
            from lawvm.finland.amendment_source_unit.build_checked_handoff_from_unit import (
                build_finland_checked_compiled_exact_section_replace_from_unit_value,
            )
            from lawvm.finland.amendment_source_unit.compile_whole_section_replace import (
                FinlandAmendmentUnitCompileRequest,
                compile_finland_amendment_whole_section_replace,
            )
            from lawvm.finland.amendment_source_unit.incumbent_comparison import (
                compare_finland_amendment_unit_to_incumbent,
            )
            from lawvm.finland.amendment_source_unit.unit_closed_evidence import (
                FinlandAmendmentUnitClosedEvidence,
            )
            from lawvm.finland.amendment_source_unit.compilation_account import (
                FinlandAmendmentUnitCompilationOutcome,
            )
            from lawvm.finland.amendment_source_unit.selected_unit_partition import (
                FinlandSelectedUnitPartitionAgreement,
                FinlandSelectedUnitPartitionDisagreement,
                FinlandSelectedUnitPartitionInputs,
                check_finland_selected_unit_partition,
            )
            from lawvm.finland.source_compilation_plan.shadow_observation import (
                FinlandAmendmentVerticalShadowObservation,
            )
            from lawvm.core.source_witness import SourceWitness as _SourceWitness

            if selected_binding is None:
                raise AssertionError("invariant violated: selected_binding is not None")
            plan_account = selected_binding.amendment_vertical_plan_account
            plan_check = selected_binding.amendment_vertical_plan_check
            ready_gate = selected_binding.selected_handoff_ready
            handoff_bundle = selected_binding.selected_family_handoff_bundle
            if plan_account is None:
                raise AssertionError("invariant violated: plan_account is not None")
            if plan_check is None:
                raise AssertionError("invariant violated: plan_check is not None")
            if ready_gate is None:
                raise AssertionError("invariant violated: ready_gate is not None")
            if handoff_bundle is None:
                raise AssertionError("invariant violated: handoff_bundle is not None")
            req_id = (
                handoff_bundle.selection_computation.requirement_set.requirements[
                    0
                ].requirement_id
            )
            closed_evidence = FinlandAmendmentUnitClosedEvidence(
                receiving_agreement=(
                    parser_denominator_receiving_result
                    if type(parser_denominator_receiving_result)
                    is FinlandParserDenominatorReceivingAgreement
                    else None
                ),
                eligibility_agreement=(
                    parser_denominator_eligibility_result
                    if type(parser_denominator_eligibility_result)
                    is FinlandParserDenominatorEligibilityAgreement
                    else None
                ),
                formula_account=(
                    None
                    if member_effect_inputs is None
                    else member_effect_inputs.formula_account
                ),
            )
            unit_value, unit_account = compile_finland_amendment_whole_section_replace(
                FinlandAmendmentUnitCompileRequest(
                    plan_account=plan_account,
                    plan_check=plan_check,
                    selected_input_root=ready_gate.selected_input.input_root,
                    member_population=population,
                    requirement_id=req_id,
                    closed_evidence=closed_evidence,
                )
            )
            ready_witness = ready_gate.source_read_witness
            if type(ready_witness) is not _SourceWitness:
                raise TypeError(
                    "selected Ready path requires SourceWitness for unit check"
                )
            # The selected unit is this invocation's parser/operation
            # partition: one owning checker recomputes plan, unit and
            # ordinary-remainder relations from the operands supplied above,
            # and the same retained operands are rechecked at the parent
            # receiving boundary.
            selected_partition = check_finland_selected_unit_partition(
                FinlandSelectedUnitPartitionInputs(
                    amendment_id=amendment_id,
                    parent_id=parent_id,
                    handoff_bundle=handoff_bundle,
                    ready=ready_gate,
                    plan_account=plan_account,
                    requirement_id=req_id,
                    closed_evidence=closed_evidence,
                    unit_value=unit_value,
                    unit_account=unit_account,
                )
            )
            if type(selected_partition) is FinlandSelectedUnitPartitionDisagreement:
                _raise_fixed_date_plan_route_admission(
                    "FI_FIXED_DATE_PLAN_ROUTE_SELECTED_UNIT_PARTITION_DISAGREEMENT",
                    "selected_partition.violations",
                    "fail closed: selected unit partition disagreed "
                    f"({'; '.join(selected_partition.violations)})",
                )
            unit_check = selected_partition.unit_check
            remainder = selected_partition.ordinary_remainder
            if unit_check is None or remainder is None:
                raise TypeError(
                    "selected unit partition lost its unit check on a witnessed read"
                )
            if result_builder.parser_operation_partition_results:
                raise RuntimeError(
                    "FI_PARSER_OPERATION_PARTITION_RESULT_DUPLICATE: "
                    "one process invocation already retained its partition result"
                )
            result_builder.parser_operation_partition_results = (selected_partition,)
            # The optional sink receives the same occurrence so an exception
            # terminal retains the attempted selected partition.
            if parser_operation_partition_results_out is not None:
                parser_operation_partition_results_out.append(selected_partition)
            selected_binding.amendment_source_unit_account = unit_account
            selected_binding.amendment_source_unit_check = unit_check
            selected_binding.ordinary_remainder_account = remainder
            unit_ok = (
                type(selected_partition) is FinlandSelectedUnitPartitionAgreement
                and unit_value is not None
            )
            if unit_ok and unit_value is not None:
                checked_handoff = (
                    build_finland_checked_compiled_exact_section_replace_from_unit_value(
                        value=unit_value,
                        account=unit_account,
                    )
                )
                population = unit_value.member_population
            # No incumbent handoff is computed on the unit-owned path
            # (predecessor constructor stays poisoned). Do not feed unit
            # roots as both sides of incumbent agreement.
            comparison = compare_finland_amendment_unit_to_incumbent(
                incumbent_compiled_account_root=None,
                unit_compiled_account_root=(
                    None
                    if unit_value is None
                    else unit_value.compiled_product.account_root
                ),
                incumbent_population_root=None,
                unit_population_root=(
                    None
                    if unit_value is None
                    else unit_value.member_population.population_root
                ),
                unit_produced=(
                    unit_account.outcome
                    is FinlandAmendmentUnitCompilationOutcome.PRODUCED
                ),
            )
            selected_binding.unit_incumbent_comparison_account = comparison
            shadow = FinlandAmendmentVerticalShadowObservation.build(
                plan_account=plan_account,
                plan_check=plan_check,
                unit_account=unit_account,
                unit_check=unit_check,
                ordinary_remainder_account=remainder,
                incumbent_comparison_account=comparison,
            )
            result_builder.amendment_vertical_shadow_observations = (shadow,)
            if process_call.amendment_vertical_shadow_observations_out is not None:
                sink = process_call.amendment_vertical_shadow_observations_out
                if sink:
                    sink[-1] = shadow
                else:
                    sink.append(shadow)
            if unit_ok and type(checked_handoff) is not (
                FinlandCheckedCompiledExactSectionReplace
            ):
                _raise_fixed_date_plan_route_admission(
                    "FI_FIXED_DATE_PLAN_ROUTE_HANDOFF_SPECIES",
                    "checked_handoff",
                    "supply the exact checked W2A handoff before closing the plan",
                )
        else:
            checked_handoff = _construct_checked_compiled_exact_section_replace(
                population=population,
                scope_base=ctx.base_ir,
            )
            partitions = result_builder.parser_operation_partition_results
            _check_compiled_section_scope_partition(
                checked_handoff,
                partitions[0] if len(partitions) == 1 and type(partitions[0]) is ParserOperationPartitionAgreement else None,
                expected_affecting_work_id=amendment_id,
                expected_affected_work_id=engine_statute_id(ctx.id),
            )
            # Non-redirect retention: unit compile as public shadow beside incumbent.
            if (
                selected_binding is not None
                and selected_binding.amendment_vertical_plan_account is not None
                and selected_binding.amendment_vertical_plan_check is not None
                and selected_binding.selected_handoff_ready is not None
                and selected_binding.selected_family_handoff_bundle is not None
            ):
                from lawvm.finland.amendment_source_unit.check_whole_section_replace_compilation import (
                    check_finland_amendment_whole_section_replace_compilation,
                )
                from lawvm.finland.amendment_source_unit.compile_whole_section_replace import (
                    FinlandAmendmentUnitCompileRequest,
                    compile_finland_amendment_whole_section_replace,
                )
                from lawvm.finland.amendment_source_unit.incumbent_comparison import (
                    compare_finland_amendment_unit_to_incumbent,
                )
                from lawvm.finland.amendment_source_unit.unit_closed_evidence import (
                    FinlandAmendmentUnitClosedEvidence,
                )
                from lawvm.finland.amendment_source_unit.compilation_account import (
                    FinlandAmendmentUnitCompilationOutcome,
                )
                from lawvm.finland.source_compilation_plan.ordinary_remainder import (
                    check_finland_amendment_vertical_ordinary_remainder_v0,
                )
                from lawvm.finland.source_compilation_plan.shadow_observation import (
                    FinlandAmendmentVerticalShadowObservation,
                )

                plan_account = selected_binding.amendment_vertical_plan_account
                plan_check = selected_binding.amendment_vertical_plan_check
                ready_gate = selected_binding.selected_handoff_ready
                handoff_bundle = selected_binding.selected_family_handoff_bundle
                if plan_account is None:
                    raise AssertionError("invariant violated: plan_account is not None")
                if plan_check is None:
                    raise AssertionError("invariant violated: plan_check is not None")
                if ready_gate is None:
                    raise AssertionError("invariant violated: ready_gate is not None")
                if handoff_bundle is None:
                    raise AssertionError("invariant violated: handoff_bundle is not None")
                req_id = (
                    handoff_bundle.selection_computation.requirement_set.requirements[
                        0
                    ].requirement_id
                )
                closed_evidence = FinlandAmendmentUnitClosedEvidence(
                    receiving_agreement=(
                        parser_denominator_receiving_result
                        if type(parser_denominator_receiving_result)
                        is FinlandParserDenominatorReceivingAgreement
                        else None
                    ),
                    eligibility_agreement=(
                        parser_denominator_eligibility_result
                        if type(parser_denominator_eligibility_result)
                        is FinlandParserDenominatorEligibilityAgreement
                        else None
                    ),
                    formula_account=(
                        None
                        if member_effect_inputs is None
                        else member_effect_inputs.formula_account
                    ),
                )
                unit_value, unit_account = (
                    compile_finland_amendment_whole_section_replace(
                        FinlandAmendmentUnitCompileRequest(
                            plan_account=plan_account,
                            plan_check=plan_check,
                            selected_input_root=ready_gate.selected_input.input_root,
                            member_population=population,
                            requirement_id=req_id,
                            closed_evidence=closed_evidence,
                        )
                    )
                )
                from lawvm.core.source_witness import SourceWitness as _SourceWitness

                ready_witness = ready_gate.source_read_witness
                if type(ready_witness) is not _SourceWitness:
                    raise TypeError(
                        "selected Ready path requires SourceWitness for unit shadow check"
                    )
                unit_check = check_finland_amendment_whole_section_replace_compilation(
                    plan_account=plan_account,
                    plan_check=plan_check,
                    ready=ready_gate,
                    input_computation=(
                        selected_binding.handoff.input_computation
                    ),
                    owned_bytes=ready_gate.xml_bytes,
                    source_witness=ready_witness,
                    producer_value=unit_value,
                    producer_account=unit_account,
                    requirement_id=req_id,
                    closed_evidence=closed_evidence,
                )
                selected_binding.amendment_source_unit_account = unit_account
                selected_binding.amendment_source_unit_check = unit_check
                remainder = check_finland_amendment_vertical_ordinary_remainder_v0(
                    plan_account=plan_account,
                    plan_check=plan_check,
                    unit_account=unit_account,
                    unit_check=unit_check,
                    receiving_agreement=closed_evidence.receiving_agreement,
                    eligibility_agreement=closed_evidence.eligibility_agreement,
                    ordinary_op_count=0,
                )
                selected_binding.ordinary_remainder_account = remainder
                comparison = compare_finland_amendment_unit_to_incumbent(
                    incumbent_compiled_account_root=checked_handoff.account.account_root,
                    unit_compiled_account_root=(
                        None
                        if unit_value is None
                        else unit_value.compiled_product.account_root
                    ),
                    incumbent_population_root=population.population_root,
                    unit_population_root=(
                        None
                        if unit_value is None
                        else unit_value.member_population.population_root
                    ),
                    unit_produced=(
                        unit_account.outcome
                        is FinlandAmendmentUnitCompilationOutcome.PRODUCED
                    ),
                )
                selected_binding.unit_incumbent_comparison_account = comparison
                shadow = FinlandAmendmentVerticalShadowObservation.build(
                    plan_account=plan_account,
                    plan_check=plan_check,
                    unit_account=unit_account,
                    unit_check=unit_check,
                    ordinary_remainder_account=remainder,
                    incumbent_comparison_account=comparison,
                )
                result_builder.amendment_vertical_shadow_observations = (shadow,)
                if process_call.amendment_vertical_shadow_observations_out is not None:
                    sink = process_call.amendment_vertical_shadow_observations_out
                    if sink:
                        sink[-1] = shadow
                    else:
                        sink.append(shadow)
        checked_plan = None
        whole_work_programme = None
        if checked_handoff is not None:
            # The operative body on the admitted statute context owns the base
            # IR. A second corpus read is not that source and is not a checked
            # origin.
            owned_original = ctx.operative_body_xml_bytes
            if type(owned_original) is bytes and owned_original:
                from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
                    compose_owned_whole_work_original,
                    owned_original_source_universe,
                )

                # The 2023/127 candidate population is not a source for another
                # parent. It does not mint a checked origin.
                whole_work_programme = compose_owned_whole_work_original(
                    work_id=parent_id,
                    payload=owned_original,
                    source_universe=owned_original_source_universe(parent_id),
                )
            checked_plan = _build_checked_fixed_date_plan(
                checked_handoff=checked_handoff,
                source_model=source_model,
                source_witness_projection=acquired.source_witness_projection,
                qualification=qualification,
                temporal_authority=temporal_authority,
                whole_work_programme=whole_work_programme,
            )
            if type(checked_plan) is not FinlandCheckedActualEnactedFixedDatePlan:
                _raise_fixed_date_plan_route_admission(
                    "FI_FIXED_DATE_PLAN_ROUTE_CHECKED_PLAN_SPECIES",
                    "checked_plan",
                    "supply FinlandCheckedActualEnactedFixedDatePlan",
                )
        if (
            checked_handoff is not None
            and checked_plan is not None
            and not _fixed_date_plan_is_all_excluded_live_positives(
                checked_plan=checked_plan,
                checked_handoff=checked_handoff,
            )
        ):
            from lawvm.finland.checked_transition_history_ingress import (
                expected_history_composition_wave_from_checked_plan,
            )

            expected_source_wave = expected_history_composition_wave_from_checked_plan(
                checked_handoff=checked_handoff,
                checked_plan=checked_plan,
            )
            result_builder.expected_source_wave = expected_source_wave
            _check_fixed_date_plan_route_entry(
                checked_plan=checked_plan,
                checked_handoff=checked_handoff,
                population=population,
                source_model=source_model,
                source_witness_projection=acquired.source_witness_projection,
                qualification=qualification,
                temporal_authority=temporal_authority,
                current_amendment_id=amendment_id,
                current_affected_work_id=engine_statute_id(ctx.id),
            )
            initial_snapshot = _ConsumerBeforeSnapshot(
                exclusively_owned_root=state.ir
            )
            before_root = initial_snapshot.snapshot_root
            transition_context = FinlandStructuralReplaceTransitionContext(
                before_state_root=before_root,
                initial_state_revision=state.revision,
                checked_plan=checked_plan,
                scope_base=ctx.base_ir,
            )
            e2_capture = None
            if e2_shadow_histories_out is not None:
                from lawvm.finland.e2_shadow_history import (
                    begin_finland_e2_capture_buffer,
                )

                e2_capture = begin_finland_e2_capture_buffer(
                    member_effect_population=population,
                    base_ir=state.ir,
                    transition_context=transition_context,
                    temporal=None,
                )
            seal_result = seal_finland_structural_replace_transition_population(
                checked_handoff=checked_handoff,
                member_effect_population=population,
                immediate_state=state.ir,
                state_revision=state.revision,
                transition_context=transition_context,
                admission_mode="observe",
                e2_capture=e2_capture,
                replace_attempt_populations_out=replace_attempt_populations_out,
            )
            sealed_population = seal_result.population
            fold_state = seal_result.fold_state
            live_witness_population = seal_result.live_witnesses
            _ = check_finland_structural_replace_transition_population(
                sealed_population
            )
            if structural_replace_transition_populations_out is not None:
                structural_replace_transition_populations_out.append(
                    sealed_population
                )
            consumer_result = consume_finland_structural_replace_transition_outcomes(
                checked_population=seal_result.checked_population,
                checked_plan=checked_plan,
                checked_handoff=checked_handoff,
                attempt_population=seal_result.attempt_population,
                fold_state=fold_state,
                expected_before_state_root=before_root,
                member_effect_population=population,
                live_witnesses=live_witness_population,
                transition_context=transition_context,
            )
            final_private_fold_snapshot = (
                None
                if fold_state is None
                else _ConsumerBeforeSnapshot(exclusively_owned_root=fold_state)
            )
            consumer_check = check_finland_structural_replace_consumer_result(
                checked_population=seal_result.checked_population,
                checked_plan=checked_plan,
                checked_handoff=checked_handoff,
                attempt_population=seal_result.attempt_population,
                member_effect_population=population,
                transition_context=transition_context,
                initial_snapshot=initial_snapshot,
                final_private_fold_snapshot=final_private_fold_snapshot,
                result=consumer_result,
            )
            if type(consumer_check) is FinlandStructuralReplaceConsumerDisagreement:
                disagreement = consumer_check
                raise ValueError(
                    "FI_STRUCTURAL_REPLACE_CONSUMER_DISAGREEMENT: "
                    f"{disagreement.path}: {disagreement.detail}"
                )
            if type(consumer_check) is not FinlandStructuralReplaceConsumerAgreement:
                raise TypeError("consumer checker returned an unknown result species")
            _require_structural_replace_consumer_agreement_binding(
                consumer_check=consumer_check,
                consumer_result=consumer_result,
                checked_transition_root=seal_result.checked_population.checked_root,
            )
            if e2_shadow_histories_out is not None:
                from lawvm.finland.e2_shadow_history import (
                    seal_finland_e2_shadow_history as _seal_e2_shadow,
                )
                from lawvm.finland.e2_index_projector import (
                    content_resolver_from_shadow as _e2_resolver,
                    project_e2_index as _project_e2,
                )

                if e2_capture is None:
                    raise RuntimeError(
                        "FI_E2_CAPTURE_BUFFER_MISSING: shadow sink requires "
                        "a capture buffer opened before seal"
                    )
                shadow_history = _seal_e2_shadow(
                    e2_capture,
                    sealed_population_root=sealed_population.population_root,
                )
                # Production-path projector liveness (observation only).
                # Result is discarded; serving B is unchanged.
                _ = _project_e2(
                    shadow_history,
                    _e2_resolver(shadow_history),
                )
                e2_shadow_histories_out.append(shadow_history)
            if type(consumer_result) is FinlandStructuralReplaceConsumerBlocked:
                # Selected-domain unresolved required effects continue as history
                # evidence: keep the original unchanged process state, withhold the
                # fold, and retain genuine positive/negative terminals. Selected-
                # family AmendmentOps were already excluded by partition.
                result_builder.checked_transition_history_evidence = (
                    _build_checked_transition_history_process_evidence(
                        checked_handoff=checked_handoff,
                        checked_plan=checked_plan,
                        expected_source_wave=expected_source_wave,
                        seal_result=seal_result,
                        transition_context=transition_context,
                        member_effect_population=population,
                        consumer_result=consumer_result,
                        initial_snapshot=initial_snapshot,
                        process_post_state=state,
                        whole_work_programme=whole_work_programme,
                    )
                )
            elif type(consumer_result) is FinlandStructuralReplaceConsumerAccount:
                structural_replace_consumer_account = consumer_result
                if structural_replace_consumer_accounts_out is not None:
                    structural_replace_consumer_accounts_out.append(
                        structural_replace_consumer_account
                    )
                if (
                    structural_replace_consumer_account.folded_state.snapshot_root
                    != before_root
                ):
                    # The consumer check bound this fold's snapshot to the
                    # agreed account. Install the witnessed tree itself so
                    # disjoint occurrences survive the copy-on-write wave.
                    if fold_state is None:
                        raise AssertionError("invariant violated: fold_state is not None")
                    state = state.with_ir(fold_state)
                else:
                    # Benign no-write fold: keep serving revision unchanged.
                    # Selected-family ops were already excluded by partition.
                    pass
                result_builder.checked_transition_history_evidence = (
                    _build_checked_transition_history_process_evidence(
                        checked_handoff=checked_handoff,
                        checked_plan=checked_plan,
                        expected_source_wave=expected_source_wave,
                        seal_result=seal_result,
                        transition_context=transition_context,
                        member_effect_population=population,
                        consumer_result=consumer_result,
                        initial_snapshot=initial_snapshot,
                        process_post_state=state,
                        whole_work_programme=whole_work_programme,
                    )
                )
            else:
                raise TypeError("checked consumer result has unknown species")
    if selected_family_blocks_predecessor:
        # Profile-absent compile product: no ResolvedOp list from
        # compile_amendment_ops on the unit-owned selected path.
        resolved = []
    else:
        if compile_result is None:
            raise AssertionError("invariant violated: compile_result is not None")
        resolved = compile_result.output
    # Selected-family ResolvedOp exclusion is owned by eligibility→partition
    # typed unit-to-lowered-operation correspondence before compile. Ordinary
    # ops reaching compile mint ordinarily; no request-label omit or
    # post-compile reconstruction reject remains.
    expression_source_gap = process_call.expression_source_gap
    if expression_source_gap is not None:
        if expression_source_gap.statute_id != amendment_id:
            raise ValueError(
                "FI_EXPRESSION_OPERATION_ONLY_GAP_STATUTE_MISMATCH: "
                "the source-gap carrier must bind the current amendment"
            )
        allowed_resolved: list[ResolvedOp] = []
        blocked_resolved: list[ResolvedOp] = []
        for resolved_op in resolved:
            if _payload_free_operation_for_expression_gap(resolved_op):
                allowed_resolved.append(resolved_op)
            else:
                blocked_resolved.append(resolved_op)
        allowed_ids = {
            resolved_op.op_id or resolved_op.op.op_id
            for resolved_op in allowed_resolved
        }
        blocked_ids = tuple(
            resolved_op.op_id or resolved_op.op.op_id
            for resolved_op in blocked_resolved
        )
        ops = [op for op in ops if op.op_id in allowed_ids]
        resolved = allowed_resolved
        process_findings.append(
            Finding(
                kind="SOURCE.EXPRESSION_OPERATION_ONLY_GAP",
                role="observation",
                stage="amendment_source_acquisition",
                blocking=False,
                source_statute=amendment_id,
                detail={
                    **expression_source_gap.as_detail(),
                    "accepted_operation_ids": tuple(sorted(allowed_ids)),
                    "blocked_operation_ids": blocked_ids,
                    "accepted_operation_count": len(allowed_resolved),
                    "blocked_operation_count": len(blocked_resolved),
                    "strict_disposition": (
                        "retain_payload_free_and_reject_payload_bound"
                    ),
                },
            )
        )
        for blocked_op in blocked_resolved:
            op_id = blocked_op.op_id or blocked_op.op.op_id
            process_findings.append(
                Finding(
                    kind="SOURCE.EXPRESSION_SOURCE_MISSING",
                    role="obligation",
                    stage="amendment_source_acquisition",
                    blocking=True,
                    source_statute=amendment_id,
                    detail={
                        **expression_source_gap.as_detail(),
                        "code": "SV_SOURCE_MISSING",
                        "op_id": op_id,
                        "action": blocked_op.op.lo.action.value
                        if blocked_op.op.lo is not None
                        else "unknown",
                        "reason": (
                            "payload-bearing FI operation withheld because "
                            "the selected Swedish expression is absent"
                        ),
                    },
                )
            )
            if compat_failed_ops is not None:
                compat_failed_ops.append(
                    FailedOp.from_scope(
                        amendment_id=amendment_id,
                        description=blocked_op.description(),
                        action_type=blocked_op.resolved_action_type,
                        reason=(
                            "selected Swedish payload expression is absent; "
                            "payload-bearing operation was withheld"
                        ),
                        reason_code="FI_EXPRESSION_SV_SOURCE_MISSING",
                        target_section=(
                            blocked_op.resolved_target_section_label
                            or blocked_op.resolved_target_label
                        ),
                        target_chapter=(
                            blocked_op.resolved_target_scope_chapter_label
                        ),
                        target_part=blocked_op.resolved_target_scope_part_label,
                        target_subsection=blocked_op.resolved_target_subsection_label,
                        target_item=blocked_op.resolved_target_item_label,
                        target_unit_kind=blocked_op.target_unit_kind,
                    )
                )
    if source_group_binding_requested and not amendment_vertical_stage_unavailable_emitted:
        source_group_binding_result = (
            bind_fi_source_groups_to_canonical_stage(
                canonical_parse_result,
                tuple(canonical_stage_capture or ()),
                amendment_id=amendment_id,
                source_artifact_hash=(
                    "sha256:" + hashlib.sha256(xml_bytes).hexdigest()
                ),
            )
        )
        process_findings.extend(source_group_binding_result.findings)
        source_group_binding_results_out.append(
            source_group_binding_result
        )
    if ordinary_candidate_dossier_requested and not amendment_vertical_stage_unavailable_emitted:
        # A3b is deliberately an observation-only sink.  It reconstructs
        # the exact registered 2026/87→2023/127 source population from the
        # bytes already owned by acquisition/context and the canonical
        # ResolvedOp stage; no replay/apply path consumes the dossier.
        canonical_resolved_ops = tuple(
            resolved_op
            for stage in tuple(canonical_stage_capture or ())
            for resolved_op in stage.value
        )
        source_operations = tuple(
            resolved_op.op.lo
            for resolved_op in canonical_resolved_ops
            if resolved_op.op.lo is not None
        )
        affecting_source_witness_bound = (
            type(source_read_witness) is SourceWitness
            and source_read_witness.locator
            == FI_2026_87_AFFECTING_SOURCE_LOCATOR
            and source_read_witness.digest is not None
            and source_read_witness.digest.digest
            == FI_2026_87_AFFECTING_RAW_WITNESS_HASH.removeprefix(
                "sha256:"
            )
            and (
                "sha256:" + hashlib.sha256(xml_bytes).hexdigest()
                == FI_2026_87_AFFECTING_RAW_WITNESS_HASH
            )
        )
        source_population = build_fi_2026_87_source_history_population(
            affecting_bytes=xml_bytes,
            affected_bytes=ctx.base_xml_bytes,
            operations=source_operations,
            affecting_locator=FI_2026_87_AFFECTING_SOURCE_LOCATOR,
            affected_locator=FI_2026_87_AFFECTED_SOURCE_LOCATOR,
            affecting_fetched_at=FI_HISTORICAL_FETCHED_AT_NOT_RECORDED,
            affected_fetched_at=FI_HISTORICAL_FETCHED_AT_NOT_RECORDED,
        )
        profile_residuals: list[FiHistoricalSourceResidual] = []
        actual_affecting_hash = (
            "sha256:" + hashlib.sha256(xml_bytes).hexdigest()
        )
        actual_affected_hash = (
            "sha256:" + hashlib.sha256(ctx.base_xml_bytes).hexdigest()
        )
        if actual_affecting_hash != FI_2026_87_AFFECTING_RAW_WITNESS_HASH:
            profile_residuals.append(
                FiHistoricalSourceResidual(
                    code=FiHistoricalSourceResidualCode.BYTE_DIGEST_MISMATCH,
                    subject=FI_2026_87_AFFECTING_WORK_ID,
                    detail=(
                        "A3b fixed production profile affecting bytes differ "
                        f"from the registered witness: expected "
                        f"{FI_2026_87_AFFECTING_RAW_WITNESS_HASH}, "
                        f"observed {actual_affecting_hash}"
                    ),
                    evidence_refs=(
                        FI_2026_87_AFFECTING_RAW_WITNESS_HASH,
                        actual_affecting_hash,
                    ),
                )
            )
        if actual_affected_hash != FI_2026_87_AFFECTED_RAW_WITNESS_HASH:
            profile_residuals.append(
                FiHistoricalSourceResidual(
                    code=FiHistoricalSourceResidualCode.BYTE_DIGEST_MISMATCH,
                    subject=FI_2026_87_AFFECTED_WORK_ID,
                    detail=(
                        "A3b fixed production profile affected bytes differ "
                        f"from the registered witness: expected "
                        f"{FI_2026_87_AFFECTED_RAW_WITNESS_HASH}, "
                        f"observed {actual_affected_hash}"
                    ),
                    evidence_refs=(
                        FI_2026_87_AFFECTED_RAW_WITNESS_HASH,
                        actual_affected_hash,
                    ),
                )
            )
        if not ordinary_candidate_profile_bound:
            profile_residuals.append(
                FiHistoricalSourceResidual(
                    code=FiHistoricalSourceResidualCode.WORK_ID_MISMATCH,
                    subject=FI_2026_87_AFFECTED_WORK_ID,
                    detail=(
                        "A3b fixed production dossier requires the exact "
                        f"parent/context {FI_2026_87_AFFECTED_WORK_ID}; "
                        f"observed parent={parent_id!r}, ctx.id={ctx.id!r}"
                    ),
                    evidence_refs=(parent_id, ctx.id),
                )
            )
        if not affecting_source_witness_bound:
            profile_residuals.append(
                FiHistoricalSourceResidual(
                    code=FiHistoricalSourceResidualCode.SOURCE_METADATA_MISSING,
                    subject=FI_2026_87_AFFECTING_WORK_ID,
                    detail=(
                        "A3b affecting source witness does not match the "
                        "registered farchive locator/digest metadata"
                    ),
                    evidence_refs=(
                        FI_2026_87_AFFECTING_SOURCE_LOCATOR,
                        FI_2026_87_AFFECTING_RAW_WITNESS_HASH,
                    ),
                )
            )
        if profile_residuals:
            source_population = replace(
                source_population,
                residuals=tuple(
                    (*source_population.residuals, *profile_residuals)
                ),
            )
        ordinary_candidate_dossier = (
            _build_fi_2026_87_ordinary_candidate_dossier_production(
                canonical_parse_result,
                tuple(canonical_stage_capture or ()),
                source_population=source_population,
                source_artifact_hash=(
                    "sha256:" + hashlib.sha256(xml_bytes).hexdigest()
                ),
            )
        )
        ordinary_candidate_dossiers_out.append(ordinary_candidate_dossier)
        # The A3b dossier is an observation-plane result.  It is not an
        # apply admission and must never become a mutation input merely
        # because a caller requested its output sink.  A5's exact
        # resolver/apply binding remains a separately ratified owner; until
        # that owner exists, the ordinary apply path receives no dossier.
        if (
            type(ordinary_candidate_dossier) is FiOrdinaryCandidateDossier
            and ordinary_candidate_dossier.valid
        ):
            if ordinary_apply_subject_crosswalk_rejections_out is not None:
                ordinary_apply_subject_crosswalk_rejections_out.extend(
                    FiOrdinaryApplySubjectCrosswalkRejection(
                        dossier_id=ordinary_candidate_dossier.dossier_id,
                        member_id=member.member_id,
                        code=FiOrdinaryApplySubjectCrosswalkCode.APPLY_OWNER_UNAVAILABLE,
                        detail=(
                            "A5 apply subject owner is not ratified; the "
                            "A3 observation dossier remains evidence-only"
                        ),
                    )
                    for member in ordinary_candidate_dossier.members
                )
        ordinary_candidate_dossier_terminal_emitted = True
    if (
        canonical_stage_capture is not None
        and canonical_op_stages is not None
    ):
        canonical_op_stages.extend(canonical_stage_capture)
    if (
        draft_candidate_sink is not None
        or draft_qualification_sink is not None
        or draft_candidate_apply_join_sink is not None
    ) and draft_sink_requested:
        if original_operation_capture_refusal_active:
            append_draft_candidate_rejection(
                "fi_original_operation_capture_refusal_temporal_authority_unavailable",
                (
                    "original-operation capture refused unbound denominator; "
                    "temporal authority unavailable for draft candidate account"
                ),
                source_snippet=johto[:400],
            )
            if (
                draft_authorization_assessment_sink is not None
                and not draft_authorization_assessment_emitted
            ):
                from lawvm.finland.fi_dry_run_admission_assessment import (
                    FiAuthorizationAssessmentRejected,
                )

                assessment_rejection = FiAuthorizationAssessmentRejected(
                    rejection_code=(
                        "fi_original_operation_capture_refusal_"
                        "authorization_assessment_unavailable"
                    ),
                    diagnostic=(
                        "original-operation capture refused unbound "
                        "denominator; authorization assessment unavailable"
                    ),
                )
                draft_authorization_assessment_sink.append(
                    assessment_rejection
                )
                if (
                    draft_authorization_assessment_output_sink is not None
                    and draft_authorization_assessment_output_sink
                    is not draft_authorization_assessment_sink
                ):
                    draft_authorization_assessment_output_sink.append(
                        assessment_rejection
                    )
                draft_authorization_assessment_emitted = True
        else:
            from lawvm.finland.fi_candidate_account import (
                build_fi_2000_1021_candidate_account,
            )

            draft_candidate_result = build_fi_2000_1021_candidate_account(
                draft_occurrence_result,
                draft_parse_result,
                tuple(canonical_stage_capture or ()),
                temporal_authority,
            )
            if draft_candidate_sink is not None:
                draft_candidate_sink.append(draft_candidate_result)
            if draft_qualification_sink is not None:
                from lawvm.finland.fi_candidate_qualification import (
                    qualify_fi_2000_1021_candidate_population,
                )

                qualification_result = (
                    qualify_fi_2000_1021_candidate_population(
                        draft_candidate_result,
                        draft_closed_label_result,
                        draft_label_verification_result,
                        process_call.draft_label_trust_policy,
                        process_call.draft_closed_label_attestation,
                    )
                )
                draft_qualification_result = qualification_result
                draft_qualification_sink.append(qualification_result)
                if (
                    draft_qualification_output_sink is not None
                    and draft_qualification_output_sink
                    is not draft_qualification_sink
                ):
                    draft_qualification_output_sink.append(qualification_result)
                draft_qualification_emitted = True
                if draft_authorization_assessment_sink is not None:
                    from lawvm.finland.fi_dry_run_admission_assessment import (
                        assess_fi_draft_dry_run_eligibility,
                    )

                    assessment_result = assess_fi_draft_dry_run_eligibility(
                        qualification_result,
                        process_call.draft_promotion_assessment_policy,
                    )
                    draft_authorization_assessment_result = assessment_result
                    draft_authorization_assessment_sink.append(
                        assessment_result
                    )
                    if (
                        draft_authorization_assessment_output_sink is not None
                        and draft_authorization_assessment_output_sink
                        is not draft_authorization_assessment_sink
                    ):
                        draft_authorization_assessment_output_sink.append(
                            assessment_result
                        )
                    draft_authorization_assessment_emitted = True

    if original_operation_capture_refusal_active:
        if compile_result is None:
            raise AssertionError("invariant violated: compile_result is not None")
        refused_compile_temporal_events = (
            project_process_compile_signals_without_temporal_authority(
                amendment_id=amendment_id,
                parent_id=parent_id,
                compile_result=compile_result,
                source_effects=runtime.source_effects,
                effect_relations=runtime.effect_relations,
                effect_lifecycle_events=runtime.effect_lifecycle_events,
                source_pathologies=compat_source_pathologies,
                elaboration_observations=compat_elaboration_observations,
                sparse_slot_bindings=compat_sparse_slot_bindings,
                sparse_leftovers=compat_sparse_leftovers,
                process_findings=process_findings,
                record_finding=record_process_finding,
            )
        )
        prior_refusal_accounts = (
            result_builder.original_operation_capture_refusal_accounts
        )
        if len(prior_refusal_accounts) != 1:
            raise RuntimeError(
                "FI_ORIGINAL_OPERATION_CAPTURE_REFUSAL_CUSTODY_CARDINALITY: "
                "refusal continuation requires exactly one custody account "
                "before compile-signals enrichment"
            )
        from dataclasses import replace as _dc_replace

        result_builder.original_operation_capture_refusal_accounts = (
            _dc_replace(
                prior_refusal_accounts[0],
                refused_compile_temporal_events=refused_compile_temporal_events,
            ),
        )
    else:
        if type(temporal_authority) is not AmendmentTemporalAuthority:
            raise TypeError(
                "ordinary compile-signals projection requires exact "
                "AmendmentTemporalAuthority"
            )
        ordinary_temporal_authority = temporal_authority
        if selected_family_blocks_predecessor:
            # Do not project an empty PhaseResult as observed compile product.
            # Fixed-date/history already consumed real temporal-authority inputs.
            _emit_amendment_vertical_compile_derived_signal_profile_absence(
                amendment_id=amendment_id,
                process_findings=process_findings,
            )
        else:
            if compile_result is None:
                raise AssertionError("invariant violated: compile_result is not None")
            _run_process_stage(
                "fi.process.compile_signals",
                lambda: ProcessCompileSignalsContext(
                    amendment_id=amendment_id,
                    parent_id=parent_id,
                    resolved=resolved,
                    compile_result=compile_result,
                    temporal_authority=ordinary_temporal_authority,
                    amendment_temporal_events=amendment_temporal_events,
                    source_effects=runtime.source_effects,
                    effect_relations=runtime.effect_relations,
                    effect_lifecycle_events=runtime.effect_lifecycle_events,
                    source_pathologies=compat_source_pathologies,
                    elaboration_observations=compat_elaboration_observations,
                    sparse_slot_bindings=compat_sparse_slot_bindings,
                    sparse_leftovers=compat_sparse_leftovers,
                    process_findings=process_findings,
                    record_finding=record_process_finding,
                ).project(),
                process_findings=process_findings,
                parent_id=parent_id,
                amendment_id=amendment_id,
            )

    observed_touch_results: list[MutationAccountingResult] = []
    primary_timeline_ownership: list[PrimaryTimelineOwnership] = []
    amendment_op_id_accounts: list[
        AmendmentOpIdPopulationAccount
    ] = []
    # Keep the per-amendment history on the LawVM-owned capture list so
    # snapshot/timeline readers can extend their typed indexes instead of
    # rebuilding a plain-list scan for every temporary-section lookup.
    amendment_timeline_candidates = ReplayLegalOperationCaptureList()
    apply_write_audits = (
        write_audits_out if write_audits_out is not None else []
    )
    apply_write_receipts = (
        write_receipts_out if write_receipts_out is not None else []
    )
    apply_mutation_events = (
        mutation_events_out if mutation_events_out is not None else []
    )
    mutation_event_start = len(apply_mutation_events)
    write_audit_start = len(apply_write_audits)
    write_receipt_start = len(apply_write_receipts)
    migration_event_start = len(migration_events_out or ())
    migration_ledger_apply_start = len(migration_ledger)
    process_finding_start = len(process_findings)
    elaboration_observation_start = len(compat_elaboration_observations)
    before_apply_ir = state.ir
    before_apply_revision = state.revision
    draft_closed_operation_capture_rejected = False
    draft_section_apply_observations: (
        "list[FiSectionApplyObservation] | None"
    ) = None
    draft_section_attempt_recorder = None
    draft_prewrite_commit_results = (
        []
        if (
            draft_main_fold_publications_out is not None
            and draft_sink_requested
        )
        else None
    )
    draft_main_fold_publications: (
        "list[FiMainFoldPublicationResult] | None"
    ) = (
        []
        if draft_prewrite_commit_results is not None
        else None
    )
    if (
        draft_candidate_apply_join_sink is not None
        and draft_sink_requested
    ):
        from lawvm.finland.fi_section_apply_capture import (
            FiSectionApplyRecorder,
        )

        draft_section_apply_observations = []
        draft_section_attempt_recorder = FiSectionApplyRecorder(
            draft_section_apply_observations
        )
    apply_temporal_events = tuple(process_call.prior_temporal_events) + tuple(
        amendment_temporal_events
    )
    # The current amendment's commencement carrier is often lowered during
    # temporal postprocessing, which runs after apply.  Lower the already
    # typed current LegalOperation carriers now using the same bounded FI
    # temporal producer used by product assembly, so apply proofs receive a
    # complete prefix + current event frame without consulting source dates.
    current_temporal_ops = tuple(
        rop.op.lo
        for rop in resolved
        if rop.op.lo is not None
    )
    if current_temporal_ops:
        from lawvm.finland.replay_products import (
            _merge_temporal_events,
            _temporal_events_from_lo_ops,
        )

        apply_temporal_events = _merge_temporal_events(
            apply_temporal_events,
            _temporal_events_from_lo_ops(
                list(current_temporal_ops),
                target_statute=process_call.parent_id,
                covered_commence_group_ids=frozenset(
                    event.group_id
                    for event in apply_temporal_events
                    if event.kind == "commence" and event.group_id
                ),
                covered_expiry_signatures=frozenset(
                    (
                        str(event.group_id or ""),
                        (
                            legal_address_identity_token(
                                next(iter(event.scope.exact_addresses))
                            )
                            if event.scope.exact_addresses
                            else ""
                        ),
                        str(event.expires or ""),
                    )
                    for event in apply_temporal_events
                    if event.kind == "expire"
                    and event.group_id
                    and event.expires
                ),
            ),
        )
    if (
        draft_section_attempt_recorder is not None
        and observer_selected_resolved
        and observer_selected_partition_ops
    ):
        # Observation-only selected apply: fill the draft section-apply
        # recorder without mutating the ordinary process state (selected
        # family already folded on the checked spine; ordinary apply below
        # stays stripped).
        import copy as _copy

        shadow_state = replace(
            state,
            ir=_copy.deepcopy(state.ir),
            revision=state.revision,
            _index=None,
            _provision_index=None,
            _duplicate_section_labels=None,
            _section_path_cache=None,
            _resolve_cache=None,
            _indexed_snapshot=None,
        )
        shadow_findings: list[Finding] = []
        shadow_observations: list = []
        shadow_failed: list = []
        shadow_pathologies: list = []
        shadow_mutations: list = []
        shadow_audits: list = []
        shadow_receipts: list = []
        _ = _apply_ops_to_tree_typed(
            ApplyOpsRequest(
                state=shadow_state,
                ctx=ctx,
                resolved=list(observer_selected_resolved),
                ops=list(observer_selected_partition_ops),
                source_model=source_model,
                johto=johto,
                amendment_id=amendment_id,
                source_title=source_title,
                amendment_issue_date=amendment_issue_date,
                amendment_effective_date=amendment_effective_date,
                amendment_expiry_date=amendment_expiry_date,
                replay_mode=replay_mode,
                strict_profile=strict_profile,
                vts_ops_enrich_done=vts_ops_enrich_done,
                future_repeals=future_repeals,
                source_pathologies=(),
                # Bind the caller's current replay-history prefix so the
                # observation capture records the exact seed at apply request.
                replay_history_ops=lo_ops_out,
                temporal_events=apply_temporal_events,
                temporal_target_statute=process_call.parent_id,
                draft_prewrite_required=False,
                draft_candidate_population_qualification=(
                    draft_qualification_result
                ),
                draft_authorization_assessment=(
                    draft_authorization_assessment_result
                ),
                draft_promotion_assessment_policy=(
                    process_call.draft_promotion_assessment_policy
                ),
                draft_transition_context=draft_transition_context,
                draft_transition_selection=draft_transition_selection,
                draft_local_namespace_owner=(
                    process_call.draft_local_namespace_owner
                ),
                ordinary_candidate_dossier=ordinary_candidate_dossier_for_apply,
                target_version_recovery_bindings=target_version_recovery_bindings,
                expression_source_gap=process_call.expression_source_gap,
            ),
            ApplyOpsSinks(
                write_audits_out=shadow_audits,
                write_receipts_out=shadow_receipts,
                failed_ops_out=shadow_failed,
                source_pathologies_out=shadow_pathologies,
                mutation_events_out=shadow_mutations,
                observations_out=shadow_observations,
                findings_out=shadow_findings,
                section_attempt_recorder=draft_section_attempt_recorder,
            ),
        )
        # Ordinary apply must not re-record selected captures.
        draft_section_attempt_recorder = None
    # Prewrite / main-fold publication still needs the exact selected
    # post-scheduling operation. Observation strip keeps ordinary compile
    # and ledger draft-neutral; re-feed observer-selected ops only when the
    # publication prewrite sink is armed so admission is not starved.
    apply_resolved = resolved
    apply_ops = ops
    if (
        draft_prewrite_commit_results is not None
        and observer_selected_resolved
        and observer_selected_partition_ops
    ):
        apply_resolved = list(observer_selected_resolved)
        apply_ops = list(observer_selected_partition_ops)
    if selected_family_blocks_predecessor or parser_partition_refused:
        # Chapter precreation and recovery also run on an empty apply tail.
        # Only a partition agreement may enter that fold on the parser route.
        amendment_op_id_accounts.append(
            AmendmentOpIdPopulationAccount.from_resolved(apply_resolved)
        )
        final_state = state
        if parser_partition_refused and draft_prewrite_commit_results is not None:
            from lawvm.finland.fi_local_execution_admission import (
                FiLocalAdmissionRejected,
                FiLocalAdmissionRejectionCode,
            )

            draft_prewrite_commit_results.append(
                FiLocalAdmissionRejected(
                    code=FiLocalAdmissionRejectionCode.UPSTREAM_VERIFICATION_REJECTED,
                    diagnostic="source-to-normalized operation partition disagreed before apply",
                )
            )
    else:
        final_state = _apply_ops_to_tree_typed(
            ApplyOpsRequest(
                state=state,
                ctx=ctx,
                resolved=apply_resolved,
                ops=apply_ops,
                source_model=source_model,
                johto=johto,
                amendment_id=amendment_id,
                source_title=source_title,
                amendment_issue_date=amendment_issue_date,
                amendment_effective_date=amendment_effective_date,
                amendment_expiry_date=amendment_expiry_date,
                replay_mode=replay_mode,
                strict_profile=strict_profile,
                vts_ops_enrich_done=vts_ops_enrich_done,
                future_repeals=future_repeals,
                source_pathologies=tuple(compat_source_pathologies),
                replay_history_ops=lo_ops_out,
                temporal_events=apply_temporal_events,
                temporal_target_statute=process_call.parent_id,
                draft_prewrite_required=(
                    draft_prewrite_commit_results is not None
                ),
                draft_prewrite_resolved_op=(
                    observer_selected_resolved[0]
                    if (
                        draft_prewrite_commit_results is not None
                        and observer_selected_resolved is not None
                        and len(observer_selected_resolved) == 1
                    )
                    else None
                ),
                draft_candidate_population_qualification=(
                    draft_qualification_result
                ),
                draft_authorization_assessment=(
                    draft_authorization_assessment_result
                ),
                draft_promotion_assessment_policy=(
                    process_call.draft_promotion_assessment_policy
                ),
                draft_transition_context=draft_transition_context,
                draft_transition_selection=draft_transition_selection,
                draft_local_namespace_owner=(
                    process_call.draft_local_namespace_owner
                ),
                ordinary_candidate_dossier=ordinary_candidate_dossier_for_apply,
                target_version_recovery_bindings=target_version_recovery_bindings,
                expression_source_gap=process_call.expression_source_gap,
                sparse_replay_prefix=sparse_replay_prefix,
                subsection_replace_compile_evidence=(
                    subsection_context_compile_evidence[0]
                    if len(subsection_context_compile_evidence) == 1
                    else None
                ),
                subsection_replace_sealed_process_call_token=(
                    subsection_context_compile_evidence[0].process_call_token
                    if len(subsection_context_compile_evidence) == 1
                    else None
                ),
                subsection_replace_sealed_compile_tree=(
                    subsection_context_compile_evidence[0].compile_tree
                    if len(subsection_context_compile_evidence) == 1
                    else None
                ),
                subsection_replace_sealed_compile_revision=(
                    subsection_context_compile_evidence[0].compile_revision
                    if len(subsection_context_compile_evidence) == 1
                    else None
                ),
            ),
            ApplyOpsSinks(
                compiled_ops_out=compiled_ops_out,
                lo_ops_out=amendment_timeline_candidates,
                canonical_op_stages=canonical_op_stages,
                failed_ops_out=compat_failed_ops,
                source_pathologies_out=compat_source_pathologies,
                mutation_events_out=apply_mutation_events,
                migration_ledger=migration_ledger,
                restructure_plans_out=effective_restructure_plans_out,
                observations_out=compat_elaboration_observations,
                findings_out=process_findings,
                observed_touch_results_out=observed_touch_results,
                primary_timeline_ownership_out=primary_timeline_ownership,
                amendment_op_id_accounts_out=amendment_op_id_accounts,
                # write_audits_out / write_receipts_out are NON-Optional on
                # ApplyOpsSinks; pass the caller's concrete list when present,
                # else a fresh one (the fold always accounts every landed
                # write). Threading write_receipts_out up carries the landed
                # WriteReceipts into ReplayResult so the certificate stage can
                # cross-check covering-state transitions against them.
                write_audits_out=apply_write_audits,
                write_receipts_out=apply_write_receipts,
                section_attempt_recorder=draft_section_attempt_recorder,
                draft_prewrite_commit_results_out=(
                    draft_prewrite_commit_results
                ),
                draft_main_fold_publications_out=(
                    draft_main_fold_publications
                ),
                promotion_apply_occurrences_out=(
                    promotion_apply_occurrences_out
                ),
                ordinary_apply_subject_crosswalk_rejections_out=(
                    ordinary_apply_subject_crosswalk_rejections_out
                ),
                promotion_apply_terminal_residuals_out=(
                    promotion_apply_terminal_residuals_out
                    if promotion_apply_terminal_residuals_out is not None
                    else []
                ),
                fi_creation_observations_out=fi_creation_observations_out,
                group_member_evidence_out=composition_member_evidence,
                member_emission_captures_out=(
                    composition_member_emission_captures
                ),
            ),
        )
    if draft_main_fold_publications is not None:
        if len(draft_main_fold_publications) > 1:
            raise RuntimeError(
                "FI_DRAFT_MAIN_FOLD_PUBLICATION_CARDINALITY: executor "
                "emitted more than one publication receipt"
            )
    if draft_prewrite_commit_results is not None:
        from lawvm.finland.fi_local_execution_admission import (
            FiLocalAdmissionRejected,
            FiLocalCommitRejected,
            FiLocalNamespaceHeadSwapReceipt,
        )

        if len(draft_prewrite_commit_results) != 1:
            raise RuntimeError(
                "FI_DRAFT_PREWRITE_TERMINAL_CARDINALITY: required "
                "pre-write admission emitted anything other than one terminal"
            )
        prewrite_terminal = draft_prewrite_commit_results[0]
        if type(prewrite_terminal) is FiLocalNamespaceHeadSwapReceipt:
            verification = prewrite_terminal.admitted_attempt.verification
            if draft_candidate_apply_join_sink is not None:
                draft_candidate_apply_join_sink.append(
                    verification.agreement.upstream_join
                )
            append_draft_repeated_shadow(verification)
            append_draft_admission_terminal(
                prewrite_terminal.admitted_attempt
            )
            append_draft_local_commit_terminal(prewrite_terminal)
        elif type(prewrite_terminal) is FiLocalCommitRejected:
            append_draft_admission_terminal(
                prewrite_terminal.admitted_attempt
            )
            append_draft_local_commit_terminal(prewrite_terminal)
            if not draft_main_fold_publications:
                append_draft_main_fold_publication_terminal(prewrite_terminal)
        else:
            if type(prewrite_terminal) is not FiLocalAdmissionRejected:
                raise AssertionError("invariant violated: type(prewrite_terminal) is FiLocalAdmissionRejected")
            append_draft_admission_terminal(prewrite_terminal)
            append_draft_local_commit_terminal(prewrite_terminal)
            if not draft_main_fold_publications:
                append_draft_main_fold_publication_terminal(prewrite_terminal)
    if (
        draft_section_apply_observations is not None
        and len(draft_section_apply_observations) == 1
    ):
        from lawvm.finland.fi_section_apply_capture import (
            FiSectionApplyCaptureRejected,
            FiSectionApplyCaptureRejectionCode,
            FiSectionApplyExecutionInput,
        )

        observed_apply = draft_section_apply_observations[0]
        if (
            type(observed_apply) is FiSectionApplyExecutionInput
            and observed_apply.apply_result is None
        ):
            draft_section_apply_observations[0] = (
                FiSectionApplyCaptureRejected(
                    code=(
                        FiSectionApplyCaptureRejectionCode.TERMINAL_RESULT_REJECTED
                    ),
                    diagnostic=(
                        "canonical section apply returned without one "
                        "correlated typed terminal"
                    ),
                )
            )
            observed_apply = draft_section_apply_observations[0]
        if (
            type(observed_apply) is FiSectionApplyCaptureRejected
            and observed_apply.code
            is FiSectionApplyCaptureRejectionCode.CLOSED_OPERATION_REJECTED
        ):
            # Mark for the shared amendment-transaction rollback below. IR-only
            # restore here was incomplete: mutation/audit/receipt/effect/finding
            # slices and later temporal postprocess inputs stayed polluted.
            draft_closed_operation_capture_rejected = True
            if ImmutableIRStateSnapshot(
                exclusively_owned_root=before_apply_ir
            ) != ImmutableIRStateSnapshot(
                exclusively_owned_root=final_state.ir
            ) or final_state.revision != before_apply_revision:
                final_state = replace(
                    final_state,
                    ir=before_apply_ir,
                    revision=before_apply_revision,
                    _index=None,
                    _provision_index=None,
                    _duplicate_section_labels=None,
                    _section_path_cache=None,
                    _resolve_cache=None,
                    _indexed_snapshot=None,
                )
    if (
        draft_candidate_apply_join_sink
        is draft_qualification_output_sink
        or draft_candidate_apply_join_sink
        is draft_authorization_assessment_output_sink
    ):
        draft_candidate_apply_join_sink_start = len(
            draft_candidate_apply_join_sink or ()
        )
    if (
        draft_candidate_apply_join_sink is not None
        and draft_sink_requested
        and len(draft_candidate_apply_join_sink)
        == draft_candidate_apply_join_sink_start
    ):
        from lawvm.finland.fi_section_apply_capture import (
            FiSectionApplyCaptureRejected,
            FiSectionApplyCaptureRejectionCode,
            FiSectionApplyExecutionInput,
        )
        from lawvm.finland.fi_candidate_apply_join import (
            build_fi_draft_candidate_apply_join,
        )
        from lawvm.finland.fi_candidate_account import (
            FiCandidateAccount,
        )
        from lawvm.finland.fi_candidate_qualification import (
            FiCandidatePopulationQualification,
        )

        observations = draft_section_apply_observations or []
        qualifications = (draft_qualification_sink or [])[
            draft_qualification_sink_start:
        ]
        if len(observations) != 1:
            draft_candidate_apply_join_sink.append(
                FiSectionApplyCaptureRejected(
                    code=(
                        FiSectionApplyCaptureRejectionCode.CAPTURE_CARDINALITY_REJECTED
                    ),
                    diagnostic=(
                        "exact FI pilot requires one canonical section "
                        f"apply observation; observed {len(observations)}"
                    ),
                )
            )
        elif type(observations[0]) is FiSectionApplyCaptureRejected:
            draft_candidate_apply_join_sink.append(observations[0])
        elif type(draft_candidate_result) is not FiCandidateAccount:
            draft_candidate_apply_join_sink.append(
                FiSectionApplyCaptureRejected(
                    code=(
                        FiSectionApplyCaptureRejectionCode.CANDIDATE_JOIN_REJECTED
                    ),
                    diagnostic=(
                        "candidate account or canonical section capture "
                        "remained unresolved"
                    ),
                )
            )
        elif (
            len(qualifications) != 1
            or type(qualifications[0])
            is not FiCandidatePopulationQualification
        ):
            draft_candidate_apply_join_sink.append(
                FiSectionApplyCaptureRejected(
                    code=(
                        FiSectionApplyCaptureRejectionCode.CANDIDATE_JOIN_REJECTED
                    ),
                    diagnostic=(
                        "candidate/apply join requires exactly one fresh "
                        "candidate-population qualification"
                    ),
                )
            )
        else:
            if type(observations[0]) is not FiSectionApplyExecutionInput:
                raise AssertionError("invariant violated: type(observations[0]) is FiSectionApplyExecutionInput")
            draft_candidate_apply_join_sink.append(
                build_fi_draft_candidate_apply_join(
                    qualifications[0],
                    observations[0].capture,
                )
            )
    if (
        draft_repeated_shadows_out is not None
        and (
            draft_repeated_shadows_out
            is draft_qualification_output_sink
            or draft_repeated_shadows_out
            is draft_candidate_apply_joins_out
            or draft_repeated_shadows_out
            is draft_authorization_assessment_output_sink
        )
    ):
        draft_repeated_shadow_sink_start = len(
            draft_repeated_shadows_out or ()
        )
    if (
        draft_repeated_shadows_out is not None
        and draft_sink_requested
        and len(draft_repeated_shadows_out)
        == draft_repeated_shadow_sink_start
    ):
        from lawvm.finland.fi_section_apply_capture import (
            FiSectionApplyExecutionInput,
        )
        from lawvm.finland.fi_candidate_apply_join import (
            FiCandidateApplyJoin,
        )
        from lawvm.core.promotion_chain_carriers.evidence import (
            AuthorizationAssessment,
        )
        from lawvm.finland.fi_dry_run_shadow import (
            FiRepeatedShadowRejected,
            FiRepeatedShadowRejectionCode,
            verify_fi_draft_dry_run_transition,
        )

        observations = draft_section_apply_observations or []
        joined = (draft_candidate_apply_join_sink or [])[
            draft_candidate_apply_join_sink_start:
        ]
        assessments = (draft_authorization_assessment_sink or [])[
            draft_authorization_assessment_sink_start:
        ]
        if (
            len(observations) != 1
            or type(observations[0]) is not FiSectionApplyExecutionInput
            or len(joined) != 1
            or type(joined[0]) is not FiCandidateApplyJoin
            or len(assessments) != 1
            or type(assessments[0]) is not AuthorizationAssessment
        ):
            append_draft_repeated_shadow(
                FiRepeatedShadowRejected(
                    code=FiRepeatedShadowRejectionCode.INPUT_MISMATCH,
                    diagnostic=(
                        "exact FI pilot dry-run verifier requires one live "
                        "execution input, one candidate/apply join, and one "
                        "authorization assessment"
                    ),
                    upstream_join_result=(
                        joined[0] if len(joined) == 1 else None
                    ),
                )
            )
        else:
            append_draft_repeated_shadow(
                verify_fi_draft_dry_run_transition(
                    observed_input=observations[0],
                    join=joined[0],
                    authorization_assessment=assessments[0],
                    assessment_policy=(
                        process_call.draft_promotion_assessment_policy
                    ),
                    context=ctx,
                    amendment_id=amendment_id,
                    replay_mode=replay_mode,
                    strict_profile=strict_profile,
                    transition_context=draft_transition_context,
                    selection=draft_transition_selection,
                )
            )
    if (
        (
            draft_admitted_attempts_out is not None
            or draft_local_transition_commits_out is not None
        )
        and draft_sink_requested
        and not draft_admission_terminal_emitted
        and not draft_local_commit_terminal_emitted
    ):
        from lawvm.finland.fi_local_execution_admission import (
            FiLocalAdmissionRejected,
            FiLocalAdmissionRejectionCode,
            FiLocalCommitRejected,
            FiLocalNamespaceHeadSwapReceipt,
            try_admit_and_commit_fi_draft_transition,
            try_admit_fi_draft_transition,
        )
        from lawvm.finland.fi_dry_run_shadow import (
            FiDryRunTransitionVerified,
        )

        verification_rows = (draft_repeated_shadows_out or [])[
            draft_repeated_shadow_sink_start:
        ]
        if (
            len(verification_rows) != 1
            or type(verification_rows[0])
            is not FiDryRunTransitionVerified
        ):
            rejection = FiLocalAdmissionRejected(
                code=(
                    FiLocalAdmissionRejectionCode.UPSTREAM_VERIFICATION_REJECTED
                ),
                diagnostic=(
                    "exact-head admission or isolated commit requires one "
                    "fresh verified FI dry-run transition"
                ),
            )
            if draft_admitted_attempts_out is not None:
                append_draft_admission_terminal(rejection)
            if draft_local_transition_commits_out is not None:
                append_draft_local_commit_terminal(rejection)
        elif draft_local_transition_commits_out is not None:
            committed = try_admit_and_commit_fi_draft_transition(
                owner=process_call.draft_local_namespace_owner,
                verification=verification_rows[0],
                context=ctx,
                strict_profile=strict_profile,
            )
            append_draft_local_commit_terminal(committed)
            if draft_admitted_attempts_out is not None:
                if type(committed) is FiLocalNamespaceHeadSwapReceipt:
                    append_draft_admission_terminal(
                        committed.admitted_attempt
                    )
                elif type(committed) is FiLocalCommitRejected:
                    append_draft_admission_terminal(
                        committed.admitted_attempt
                    )
                else:
                    if type(committed) is not FiLocalAdmissionRejected:
                        raise AssertionError("invariant violated: type(committed) is FiLocalAdmissionRejected")
                    append_draft_admission_terminal(committed)
        else:
            if draft_admitted_attempts_out is None:
                raise AssertionError("invariant violated: draft_admitted_attempts_out is not None")
            append_draft_admission_terminal(
                try_admit_fi_draft_transition(
                    owner=process_call.draft_local_namespace_owner,
                    verification=verification_rows[0],
                    context=ctx,
                    strict_profile=strict_profile,
                )
            )
    if len(amendment_op_id_accounts) != 1:
        raise RuntimeError(
            "FI_AMENDMENT_OP_ID_ACCOUNT_CARDINALITY: apply must "
            "emit exactly one canonical amendment identity account"
        )
    amendment_op_id_account = amendment_op_id_accounts[0]
    amendment_lo_ops = tuple(amendment_timeline_candidates)
    project_transition_detector_findings(
        before_ir=before_apply_ir,
        operations=amendment_lo_ops,
        profile=FI_REPLAY_FOLD_SURFACE.replay_profile,
        surface=FI_REPLAY_FOLD_SURFACE,
        replay_findings=process_findings,
        replay_meta_out=None,
        replay_print=_replay_print,
        source_statute=parent_id,
        phase="replay_apply",
    )
    _run_process_stage(
        "fi.process.apply_projection",
        lambda: ProcessApplyProjectionContext(
            amendment_id=amendment_id,
            observed_touch_results=observed_touch_results,
            elaboration_observations=compat_elaboration_observations,
            migration_ledger=migration_ledger,
            migration_ledger_initial_len=migration_ledger_initial_len,
            migration_events_out=migration_events_out,
            logger=logger,
        ).project(),
        process_findings=process_findings,
        parent_id=parent_id,
        amendment_id=amendment_id,
    )
    if (
        not original_operation_capture_refusal_active
        and not selected_family_blocks_predecessor
    ):
        temporal_postprocess = ProcessTemporalPostprocessContext(
            amendment_id=amendment_id,
            parent_id=parent_id,
            ctx_id=ctx.id,
            source_title=source_title,
            johto=johto,
            source_model=source_model,
            scoped_commencement=scoped_commencement,
            state=state,
            replay_mode=replay_mode,
            amendment_issue_date=amendment_issue_date,
            amendment_effective_date=amendment_effective_date,
            lo_ops_out=amendment_timeline_candidates,
            compiled_ops_out=compiled_ops_out,
            amendment_temporal_events=amendment_temporal_events,
            commencement_expiry_override_notes=commencement_expiry_override_notes,
            process_findings=process_findings,
            record_finding=record_process_finding,
            replay_print=_replay_print,
            section_expiry_overrides=amendment_tree_metadata.section_expiry_overrides,
            primary_timeline_ownership=tuple(
                primary_timeline_ownership
            ),
            amendment_op_id_account=amendment_op_id_account,
            strict_profile=strict_profile,
            replay_history_ops=lo_ops_out,
            replay_history_temporal_events=process_call.temporal_events_out,
            source_anchor=amendment_tree_metadata.source_anchor,
        )
        _run_process_stage(
            "fi.process.temporal_postprocessing",
            temporal_postprocess.run,
            process_findings=process_findings,
            parent_id=parent_id,
            amendment_id=amendment_id,
        )
    final_candidate_admission = admit_final_timeline_candidates(
        tuple(amendment_timeline_candidates),
        amendment_id=amendment_id,
    )
    composition_attempted_state = final_state
    emission_sanitizer_pairs: list[FiEmissionSanitizerPair] = []
    rollback_account = None
    if (
        final_candidate_admission.rejected_items
        or draft_closed_operation_capture_rejected
    ):
        attempted_state = final_state
        attempted_mutation_events = tuple(
            apply_mutation_events[mutation_event_start:]
        )
        attempted_write_audits = tuple(
            apply_write_audits[write_audit_start:]
        )
        attempted_write_receipts = tuple(
            apply_write_receipts[write_receipt_start:]
        )
        attempted_temporal_events = tuple(amendment_temporal_events)
        attempted_legal_operations = tuple(
            amendment_timeline_candidates
        )
        attempted_source_effects = tuple(runtime.source_effects)
        attempted_effect_relations = tuple(runtime.effect_relations)
        attempted_effect_lifecycle_events = tuple(
            runtime.effect_lifecycle_events
        )
        attempted_effect_relation_signals = tuple(
            runtime.effect_relation_signals
        )
        attempted_effect_lifecycle_overrides = tuple(
            commencement_expiry_override_notes
        )
        rolled_back_migrations = migration_ledger.rollback_since(
            migration_ledger_apply_start
        )
        rollback_account = AmendmentTransactionRollback(
            mutation_events=attempted_mutation_events,
            write_audits=attempted_write_audits,
            write_receipts=attempted_write_receipts,
            migration_events=rolled_back_migrations,
            temporal_events=attempted_temporal_events,
            legal_operations=attempted_legal_operations,
            source_effects=attempted_source_effects,
            effect_relations=attempted_effect_relations,
            effect_lifecycle_events=attempted_effect_lifecycle_events,
            effect_relation_signals=attempted_effect_relation_signals,
            effect_lifecycle_overrides=(
                attempted_effect_lifecycle_overrides
            ),
        )
        del apply_mutation_events[mutation_event_start:]
        del apply_write_audits[write_audit_start:]
        del apply_write_receipts[write_receipt_start:]
        if migration_events_out is not None:
            del migration_events_out[migration_event_start:]
        amendment_temporal_events.clear()
        runtime.source_effects.clear()
        runtime.effect_relations.clear()
        runtime.effect_lifecycle_events.clear()
        runtime.effect_relation_signals.clear()
        commencement_expiry_override_notes.clear()
        final_state = state
        if draft_closed_operation_capture_rejected:
            # Drop only apply/coverage observation rows the refused capture
            # path appended, plus uncovered-recovery REGISTRY rows that draft
            # sinks arm by retaining selected ordinary ops. Keep ordinary
            # process-amendment REGISTRY findings the sink-absent fold emits.
            del compat_elaboration_observations[elaboration_observation_start:]
            process_findings[process_finding_start:] = [
                finding
                for finding in process_findings[process_finding_start:]
                if not (
                    finding.kind.startswith("APPLY.")
                    or finding.kind.startswith("COVERAGE.PAYLOAD")
                    or _is_draft_armed_uncovered_registry_finding(
                        finding,
                        amendment_id=amendment_id,
                    )
                )
            ]
        if final_candidate_admission.rejected_items:
            process_findings.extend(
                replace(
                    finding,
                    detail={
                        **finding.detail,
                        "amendment_transaction_disposition": "rolled_back",
                        "pre_apply_revision": state.revision,
                        "attempted_revision": attempted_state.revision,
                        "returned_revision": final_state.revision,
                        "pre_apply_state_hash": canonical_json_hash(
                            closed_ir_projection(state.ir)
                        ),
                        "attempted_state_hash": canonical_json_hash(
                            closed_ir_projection(attempted_state.ir)
                        ),
                        "returned_state_hash": canonical_json_hash(
                            closed_ir_projection(final_state.ir)
                        ),
                        "rollback_account": rollback_account.as_detail(),
                    },
                )
                for finding in final_candidate_admission.findings
            )
        if draft_closed_operation_capture_rejected:
            # Do not publish admitted timeline candidates from an apply that
            # the observational capture refused; keep the ordinary fold empty
            # of that attempt's ops/effects.
            amendment_timeline_candidates.clear()
        else:
            amendment_timeline_candidates[:] = tuple(
                sanitize_with_custody(operation, emission_sanitizer_pairs)
                for operation in final_candidate_admission.accepted_items
            )
    else:
        process_findings.extend(final_candidate_admission.findings)
        amendment_timeline_candidates[:] = tuple(
            sanitize_with_custody(operation, emission_sanitizer_pairs)
            for operation in final_candidate_admission.accepted_items
        )
    if fi_creation_canonical_members_out is not None:
        fi_creation_canonical_members_out.extend(
            project_fi_creation_canonical_member(operation)
            for operation in amendment_timeline_candidates
            if operation.action is StructuralAction.INSERT
        )
    if lo_ops_out is not None:
        # Final same-slot admission is deliberately banked until core
        # exposes its canonical typed temporal-selection account. The
        # current amendment ledger stays unavailable to apply/recovery and
        # is published only after temporal elaboration, preserving the
        # pre-seal output behavior without pretending source timestamps
        # prove precedence.
        lo_ops_out.extend(amendment_timeline_candidates)
    amendment_lo_ops = tuple(
        amendment_timeline_candidates or ()
    )
    lifecycle_projection = build_finland_effect_lifecycle(
        target_statute=parent_id,
        canonical_ops=amendment_lo_ops,
        temporal_events=tuple(amendment_temporal_events),
        lifecycle_overrides=tuple(commencement_expiry_override_notes),
        relation_signals=tuple(runtime.effect_relation_signals),
        known_source_effects=tuple(runtime.source_effects),
    )
    source_effects = lifecycle_projection.source_effects
    effect_relations = lifecycle_projection.relations
    lifecycle_events = lifecycle_projection.lifecycle_events
    append_unique_effect_refs(
        runtime.source_effects,
        source_effects,
        subject="process canonical operation projection",
    )
    append_unique_effect_relations(
        runtime.effect_relations,
        effect_relations,
        subject="process canonical operation projection",
    )
    append_unique_effect_lifecycle_events(
        runtime.effect_lifecycle_events,
        lifecycle_events,
        subject="process canonical operation projection",
    )
    _run_process_stage(
        "fi.process.failed_op_governance",
        lambda: ProcessFailedOpGovernance(
            amendment_id=amendment_id,
            failed_ops=compat_failed_ops,
            process_findings=process_findings,
            source_pathologies=compat_source_pathologies,
            migration_ledger=migration_ledger,
            migration_ledger_initial_len=migration_ledger_initial_len,
            record_finding=record_process_finding,
        ).govern_all(final_state),
        process_findings=process_findings,
        parent_id=parent_id,
        amendment_id=amendment_id,
    )
    final_state = _run_process_stage(
        "fi.process.apply_fold",
        lambda: normalize_process_apply_fold(
            final_state,
            amendment_id=amendment_id,
            process_findings=process_findings,
        ),
        process_findings=process_findings,
        parent_id=parent_id,
        amendment_id=amendment_id,
    )
    if (
        draft_main_fold_publications is not None
        and len(draft_main_fold_publications) == 1
        and draft_main_fold_publications_out is not None
    ):
        from lawvm.finland.fi_local_execution_admission import (
            FiLocalAdmissionRejected,
            FiLocalCommitRejected,
            FiLocalAdmissionRejectionCode,
            FiMainFoldPublicationReceipt,
        )

        publication = draft_main_fold_publications[0]
        if type(publication) in {
            FiLocalAdmissionRejected,
            FiLocalCommitRejected,
        }:
            append_draft_main_fold_publication_terminal(publication)
        elif type(publication) is FiMainFoldPublicationReceipt:
            returned_snapshot = composition_snapshots.capture(final_state.ir)
            if (
                returned_snapshot.snapshot_root
                == publication.executor_after_state_root
                and final_state.revision
                == publication.executor_after_revision
            ):
                append_draft_main_fold_publication_terminal(publication)
            else:
                # A sealed publication that no longer matches the returned
                # fold is not a publication.  Preserve the terminal as a
                # typed refusal instead of silently dropping the requested
                # publication sink item (AGENTS.md §1.8).
                append_draft_main_fold_publication_terminal(
                    FiLocalAdmissionRejected(
                        code=(
                            FiLocalAdmissionRejectionCode
                            .EXPECTED_ACTUAL_MISMATCH
                        ),
                        diagnostic=(
                            "FI pilot main-fold publication differs from "
                            "the returned state root or revision"
                        ),
                        head_checkpoint_id=(
                            publication.owner_before_checkpoint_id
                        ),
                    )
                )
        else:
            raise TypeError(
                "FI_DRAFT_PUBLICATION_RESULT_UNKNOWN: production "
                "publication returned an unregistered terminal type"
            )
    projected_ir = strip_fi_projection_markers(final_state.ir).node
    if projected_ir is not final_state.ir:
        # Source-order labels are source evidence, not legal-state
        # identity.  Publish the pilot fold first, then clear the native
        # witness before this state becomes the next amendment's base.
        final_state = replace(
            final_state,
            ir=projected_ir,
            _index=None,
            _provision_index=None,
            _duplicate_section_labels=None,
            _section_path_cache=None,
            _resolve_cache=None,
            _indexed_snapshot=None,
        )
    process_findings.extend(
        payload_realization_findings(
            resolved_ops=tuple(resolved),
            after_ir=final_state.ir,
            amendment_id=amendment_id,
            apply_dispositions_by_op_id=_apply_dispositions_by_op_id(
                process_findings,
                amendment_id=amendment_id,
            ),
        )
    )
    if draft_closed_operation_capture_rejected:
        # Late stages can re-append apply/coverage rows after the transaction
        # rollback; strip those again. Also drop stale compile-signal
        # commencement promotions (amendment_temporal_events were cleared),
        # draft-path-only parse/payload observations, and uncovered-recovery
        # REGISTRY rows that the sink-absent ordinary fold does not emit for
        # this pilot.
        del compat_elaboration_observations[elaboration_observation_start:]
        _draft_refuse_observation_kinds = {
            "PARSE.FRONTEND_DIAGNOSTIC",
            "ELAB.PAYLOAD_COMPLETENESS",
            "APPLY.RESOLVED_OP_AUDIT",
        }
        compat_elaboration_observations[:] = [
            observation
            for observation in compat_elaboration_observations
            if not (
                str(observation.get("kind") or "")
                in _draft_refuse_observation_kinds
                and str(observation.get("source_statute") or amendment_id)
                == amendment_id
            )
        ]
        process_findings[:] = [
            finding
            for finding in process_findings
            if not (
                (
                    finding.kind.startswith("APPLY.")
                    or finding.kind.startswith("COVERAGE.PAYLOAD")
                )
                or (
                    finding.source_statute == amendment_id
                    and finding.kind
                    in {
                        "TIME.TYPED_COMMENCEMENT_EVENT_PROMOTED",
                        "TIME.TYPED_COMMENCEMENT_EVENT_DUPLICATE_EQUIVALENT",
                        "PARSE.FRONTEND_DIAGNOSTIC",
                        "ELAB.PAYLOAD_COMPLETENESS",
                    }
                )
                or _is_draft_armed_uncovered_registry_finding(
                    finding,
                    amendment_id=amendment_id,
                )
            )
        ]
    append_draft_execution_terminal_if_unowned(
        "pilot process completed without producing the requested execution terminal"
    )
    if retain_composition_process_evidence:
        if (
            composition_initial_snapshot is None
            or composition_member_evidence is None
            or composition_member_emission_captures is None
        ):
            raise RuntimeError(
                "FI_COMPOSITION_PROCESS_CAPTURE_MISSING: opt-in capture was not initialized"
            )
        if type(final_candidate_admission) is not TimelineCandidateIdentityAdmission:
            raise RuntimeError(
                "FI_COMPOSITION_PROCESS_ADMISSION_MISSING: completed process lacks its owner result"
            )
        # Capture order follows the fold (before -> attempted -> returned) so
        # an unchanged root reuses the previous capture of the same object.
        before_apply_snapshot = composition_snapshots.capture(before_apply_ir)
        attempted_snapshot = composition_snapshots.capture(
            composition_attempted_state.ir
        )
        returned_snapshot = composition_snapshots.capture(final_state.ir)
        final_emission_captures = projected_captures(
            tuple(composition_member_emission_captures),
            tuple(emission_sanitizer_pairs),
        )
        emission_projection_account = FiProcessEmissionProjectionAccount(
            pairs=tuple(emission_sanitizer_pairs),
            regions=projection_regions(final_emission_captures),
            before_apply_state=before_apply_snapshot,
            before_apply_revision=before_apply_revision,
            attempted_state=attempted_snapshot,
            attempted_revision=composition_attempted_state.revision,
            returned_state=returned_snapshot,
            returned_revision=final_state.revision,
        ) if emission_sanitizer_pairs else None
        applied_source_rops: list[ResolvedOp] = []
        for member in composition_member_evidence:
            if member.source_rop is None:
                raise RuntimeError(
                    "FI_COMPOSITION_PROCESS_SOURCE_ROP_MISSING: an applied "
                    "member has no exact source ResolvedOp"
                )
            applied_source_rops.append(member.source_rop)
        result_builder.composition_process_evidence = FinlandCompositionProcessEvidence(
            initial_state=composition_initial_snapshot,
            before_apply_state=before_apply_snapshot,
            before_apply_revision=before_apply_revision,
            attempted_state=attempted_snapshot,
            attempted_revision=composition_attempted_state.revision,
            returned_state=returned_snapshot,
            returned_revision=final_state.revision,
            resolved_operations=tuple(applied_source_rops),
            applied_members=tuple(composition_member_evidence),
            candidate_admission=final_candidate_admission,
            emitted_operations=tuple(amendment_timeline_candidates),
            member_emission_captures=final_emission_captures,
            emission_projection_account=emission_projection_account,
            unjoined_emission_population=FiUnjoinedEmissionPopulationResidual(
                applied_members=tuple(composition_member_evidence),
                emitted_operations=tuple(amendment_timeline_candidates),
            ),
            attempted_mutation_events=(
                rollback_account.mutation_events
                if rollback_account is not None
                else tuple(apply_mutation_events[mutation_event_start:])
            ),
            attempted_write_audits=(
                rollback_account.write_audits
                if rollback_account is not None
                else tuple(apply_write_audits[write_audit_start:])
            ),
            attempted_write_receipts=(
                rollback_account.write_receipts
                if rollback_account is not None
                else tuple(apply_write_receipts[write_receipt_start:])
            ),
            attempted_temporal_events=(
                rollback_account.temporal_events
                if rollback_account is not None
                else tuple(amendment_temporal_events)
            ),
            attempted_migration_events=(
                rollback_account.migration_events
                if rollback_account is not None
                else tuple(migration_ledger.events[migration_ledger_apply_start:])
            ),
            rollback=rollback_account,
        )
        if any(
            member.rop.payload_completeness is not None
            and "unassigned_sparse_payload_slots"
            in member.rop.payload_completeness.reasons
            for member in composition_member_evidence
        ):
            process_findings.extend(
                emission_projection_findings(
                    result_builder.composition_process_evidence, amendment_id
                )
            )
    from lawvm.finland.compiler_source_selection.selected_compilation_account import (
        SelectedSourceCompilationOutcome,
    )

    _stage_open_selected_terminal(
        outcome=SelectedSourceCompilationOutcome.CONSUMED,
        detail="selected compiler source consumed by process compilation",
    )
    return _finish_and_publish_selected(final_state)
