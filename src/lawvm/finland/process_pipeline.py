"""Typed per-amendment process pipeline for Finland.

This module owns the end-to-end processing of one amendment act over a replay
state.  The individual phases remain in the focused ``process_*`` modules; this
file is only the coordinator that wires acquisition, frontend normalization,
compile projection, apply, temporal postprocessing, and failed-op governance.
"""

import hashlib
import logging
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, TypeVar

if TYPE_CHECKING:
    from lawvm.finland.amendment_member_effect import (
        FinlandAmendmentMemberEffectPopulation,
    )
    from lawvm.finland.johtolause.api import ClauseParseResult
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

from lawvm.core.compile_result import StrictProfile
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
    StageResult,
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
    AmendmentTransactionRollback,
    AmendmentOpIdPopulationAccount,
    PrimaryTimelineOwnership,
    admit_final_timeline_candidates,
    coalesce_final_timeline_history_candidates,
    timeline_history_coalescence_findings,
)
from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
from lawvm.finland.citation_routing import (
    _single_target_title_names_other_statute,
    johtolause_cited_target_ids,
)
from lawvm.finland.compile_amendment import compile_amendment_ops
from lawvm.finland.compiled_exact_section_replace import (
    adapt_finland_amendment_member_effect_population,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    FinlandCompiledExactSectionReplaceVerificationDisagreement,
    verify_finland_compiled_exact_section_replace,
)
from lawvm.finland.constraints import muutos_node_lookup_cache_scope
from lawvm.finland.elaboration_rule_dispatch import (
    PROCESS_AMENDMENT_PIPELINE,
    emit_elaboration_pipeline_observation,
    run_registered_elaboration_stage,
    validate_elaboration_pipeline,
)
from lawvm.finland.effect_lifecycle_projection import build_finland_effect_lifecycle
from lawvm.finland.frontend_compile import (
    build_target_version_recovery_binding_set,
    _enrich_ops_from_amendment_tree,
    _tree_title,
    normalize_and_compile_ops,
)
from lawvm.finland.johtolause import parse_clause
from lawvm.finland.johtolause.totality import (
    PARSE_TOTALITY_FULL,
    PARSE_TOTALITY_SAMPLED,
)
from lawvm.finland.ops import AmendmentOp, FailedOp, ResolvedOp
from lawvm.finland.process_acquisition import ProcessAcquisitionContext
from lawvm.finland.process_apply_fold import normalize_process_apply_fold
from lawvm.finland.process_apply_projection import ProcessApplyProjectionContext
from lawvm.finland.process_call import ResolvedProcessAmendmentCall, resolve_process_amendment_call
from lawvm.finland.process_compile_signals import ProcessCompileSignalsContext
from lawvm.finland.process_failed_op_governance import ProcessFailedOpGovernance
from lawvm.finland.process_frontend_normalization import ProcessFrontendNormalizationContext
from lawvm.finland.process_precompile_selection import ProcessPrecompileSelectionContext
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
    FinlandCompiledExactSectionReplaceHandoffDisagreement,
    FinlandCompiledExactSectionReplaceUnknownVerificationResult,
    ProcessAmendmentSinks,
    ProcessResultBuilder,
)
from lawvm.finland.process_route_rejection import ProcessRouteRejectionContext
from lawvm.finland.process_runtime import build_process_runtime
from lawvm.finland.process_structural_prepare import ProcessStructuralPrepareContext
from lawvm.finland.process_temporal_authority import ProcessTemporalAuthorityContext
from lawvm.finland.process_temporal_postprocessing import ProcessTemporalPostprocessContext
from lawvm.finland.fi_validation_traversal import validation_traversal_boundary
from lawvm.finland.payload_realization_audit import payload_realization_findings
from lawvm.finland.replay_notices import replay_print as _replay_print
from lawvm.finland.replay_capture import ReplayLegalOperationCaptureList
from lawvm.finland.replay_cache_scope import fi_amendment_cache_scope
from lawvm.finland.replay_history_emission import (
    sanitize_timeline_projection_operation,
)
from lawvm.finland.source_model import (
    AmendmentSourceModel,
)
from lawvm.finland.source_normalize import strip_fi_projection_markers
from lawvm.finland.statute_id import engine_statute_id
from lawvm.finland.source_group_binding import (
    FI_SOURCE_GROUP_BINDING_PILOT_AMENDMENT_ID,
    bind_fi_source_groups_to_canonical_stage,
)
from lawvm.finland.fi_member_slot_scope_account import (
    FI_MEMBER_SLOT_AFFECTING_WORK_ID,
    FiMemberSlotScopeAccount,
    build_fi_member_slot_scope_account,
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
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaObserverFailure,
    attach_source_formula_cleanup_note,
    build_finland_source_formula_occurrence_withheld_result,
    complete_finland_source_formula_occurrence_slot,
    observe_finland_source_formula_occurrence_into_sink,
    validate_finland_source_formula_occurrence_request,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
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
    return PhaseResult(
        output=result.output,
        findings=(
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
        ),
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


def _retain_checked_compiled_exact_section_replace(
    *,
    population: "FinlandAmendmentMemberEffectPopulation",
    result_builder: ProcessResultBuilder,
) -> None:
    """Construct, independently check, and retain one process-local result."""

    from lawvm.finland.amendment_member_effect import (
        FinlandAmendmentMemberEffectPopulation,
    )
    from lawvm.finland.amendment_member_effect_check import (
        check_finland_amendment_member_effect_population,
    )

    if type(population) is not FinlandAmendmentMemberEffectPopulation:
        raise TypeError("compiled Replace route population must be exactly typed")
    check_finland_amendment_member_effect_population(population)
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    verification = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=account,
    )
    if type(verification) is FinlandCompiledExactSectionReplaceVerificationAgreement:
        result_builder.retain_checked_compiled_exact_section_replace(
            FinlandCheckedCompiledExactSectionReplace(
                account=account,
                agreement=verification,
            )
        )
        return
    if type(verification) is FinlandCompiledExactSectionReplaceVerificationDisagreement:
        raise FinlandCompiledExactSectionReplaceHandoffDisagreement(verification)
    raise FinlandCompiledExactSectionReplaceUnknownVerificationResult(
        "FI_COMPILED_EXACT_SECTION_REPLACE_UNKNOWN_VERIFICATION_RESULT: "
        f"checker returned {type(verification).__module__}."
        f"{type(verification).__qualname__}"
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
        try:
            process_call = resolve_process_amendment_call(request, sinks)
            result = process_muutoslaki_resolved(process_call)
        except BaseException as upstream_error:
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
        return result


# Pinned-case proof carriers are immutable and may be visited repeatedly by the
# process-local admission graph.  Scope traversal-local validation reuse to one
# amendment call; no validation result survives into the next amendment or
# becomes replay authority.
@validation_traversal_boundary
def process_muutoslaki_resolved(
    process_call: ResolvedProcessAmendmentCall,
) -> PhaseResult[ReplayState]:
    """Process one amendment statute end-to-end.

    Returns a ``PhaseResult`` where:
    - ``output`` is the updated replay state after applying this amendment;
    - ``findings`` carry source pathologies, elaboration observations, replay
      warnings/rejections, and failed-op obligations;
    - ``temporal_events`` carry timeline/PIT selection evidence, not a
      serving permit.
    """

    amendment_id = process_call.amendment_id
    amendment_edge_kind = process_call.amendment_edge_kind
    state = process_call.state
    ctx = process_call.ctx
    replay_mode = process_call.replay_mode
    compiled_ops_out = process_call.compiled_ops_out
    lo_ops_out = process_call.lo_ops_out
    parent_id = process_call.parent_id
    source_formula_request = process_call.source_formula_occurrence_request
    source_formula_sink = process_call.source_formula_occurrence_sink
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
    fi_member_slot_accounts_out = process_call.fi_member_slot_accounts_out
    ordinary_candidate_dossier_for_apply: FiOrdinaryCandidateDossier | None = None
    fi_member_slot_account_for_apply: FiMemberSlotScopeAccount | None = None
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
                assert isinstance(
                    result,
                    (
                        FiRepeatedShadowRejected,
                        TransitionAccountPreflightResult,
                    ),
                )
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
    # The registered 2022/526→2021/978 member-slot owner also feeds the
    # apply-owned occurrence sink.  Requesting that sink alone must still
    # build and wire the account for apply; the accounts sink remains the
    # only destination that retains the account itself.
    fi_member_slot_account_requested = (
        (
            fi_member_slot_accounts_out is not None
            or promotion_apply_occurrences_out is not None
        )
        and amendment_id == FI_MEMBER_SLOT_AFFECTING_WORK_ID
        and parent_id == "2021/978"
        and engine_statute_id(ctx.id) == "2021/978"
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

    try:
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
        draft_parse_result: "ClauseParseResult | None" = None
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
        source_staged = corpus.read_source_staged(amendment_id)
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
                return _finish_process_amendment(
                    state,
                    result_builder=result_builder,
                    process_findings=process_findings,
                    parent_id=parent_id,
                    amendment_id=amendment_id,
                )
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
                return _finish_process_amendment(
                    state,
                    result_builder=result_builder,
                    process_findings=process_findings,
                    parent_id=parent_id,
                    amendment_id=amendment_id,
                )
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
            return _finish_process_amendment(
                state,
                result_builder=result_builder,
                process_findings=process_findings,
                parent_id=parent_id,
                amendment_id=amendment_id,
            )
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
        def _parse_operative_formula() -> "ClauseParseResult":
            if source_formula_request_for_route is None:
                return parse_clause(
                    johto,
                    statute_id=amendment_id,
                    totality_policy=parse_totality_policy,
                )
            return parse_clause(
                johto,
                statute_id=amendment_id,
                totality_policy=parse_totality_policy,
                source_expression_request=(
                    source_formula_request_for_route.source_expression_request
                ),
            )

        canonical_parse_result = _run_process_stage(
            "fi.process.parse_operative_formula",
            _parse_operative_formula,
            process_findings=process_findings,
            parent_id=parent_id,
            amendment_id=amendment_id,
        )
        if (
            source_formula_request_for_route is not None
            and source_formula_sink is not None
            and source_formula_observer_failure is None
        ):
            observe_finland_source_formula_occurrence_into_sink(
                request=source_formula_request_for_route,
                amendment_id=amendment_id,
                parent_id=parent_id,
                raw_bytes=source_model.source_bytes,
                source_witness=acquired.source_witness_projection.record,
                selection=acquired.operative_clause_selection,
                parser_evidence=canonical_parse_result.parser_evidence,
                source_expression_population=(
                    canonical_parse_result.source_expression_population
                ),
                sink=source_formula_sink,
            )
        member_effect_inputs = None
        if (
            source_formula_request_for_route is not None
            and source_formula_sink is not None
            and source_formula_sink.output
        ):
            formula_account_for_route = source_formula_sink.output[0].account
            # Sealed Replace spine activates only on a verified formula account.
            # Withheld / mismatch / invalid rows stay on the ordinary path so
            # residual formula carriage completes without entering seal+consume
            # on UNAVAILABLE zero-root transition outcomes.
            if (
                formula_account_for_route.disposition
                is FinlandPhysicalOccurrenceDisposition.VERIFIED
            ):
                from lawvm.finland.amendment_member_effect import (
                    member_effect_compile_inputs_from_formula_products,
                )

                member_effect_inputs = member_effect_compile_inputs_from_formula_products(
                    request=source_formula_request_for_route,
                    formula_account=formula_account_for_route,
                    source_expression_population=(
                        canonical_parse_result.source_expression_population
                    ),
                    raw_bytes=source_model.source_bytes,
                    source_witness=acquired.source_witness_projection.record,
                    selection=acquired.operative_clause_selection,
                    parser_evidence=canonical_parse_result.parser_evidence,
                )
        draft_parse_result = canonical_parse_result
        target_version_recovery_bindings = build_target_version_recovery_binding_set(
            parse_result=canonical_parse_result,
            amendment_id=amendment_id,
            source_language_witness=amendment_tree_metadata.source_language_witness,
        )

        frontend_normalization_findings: tuple[Finding, ...] = ()
        if not vts_ops_enrich_done:
            phase2_result = _run_process_stage(
                "fi.process.frontend_normalization",
                lambda: ProcessFrontendNormalizationContext(
                    johto=johto,
                    parse_result=canonical_parse_result,
                    source_model=source_model,
                    state=state,
                    base_ir=ctx.base_ir,
                    amendment_id=amendment_id,
                    source_title=source_title,
                    used_preamble_body_fallback=used_preamble_body_fallback,
                    parent_id=parent_id,
                    strict_profile=strict_profile,
                    regex_recognition_coverage_out=regex_recognition_coverage_out,
                    normalize_and_compile_ops=normalize_and_compile_ops,
                    amendment_metadata=amendment_tree_metadata,
                ).run(),
                process_findings=process_findings,
                parent_id=parent_id,
                amendment_id=amendment_id,
            )
            ops = list(phase2_result.ops)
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
        canonical_stage_capture: list[StageResult[list[ResolvedOp]]] | None = (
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
            or fi_member_slot_account_requested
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
        with muutos_node_lookup_cache_scope():
            compile_result = compile_amendment_ops(
                state,
                ops,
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
            )
        structural_replace_consumer_account = None
        if call_member_effect_populations is not None:
            if member_effect_populations_out is not None:
                member_effect_populations_out.extend(call_member_effect_populations)
            if call_member_effect_populations:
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
                    consume_finland_structural_replace_transition_outcomes,
                )
                from lawvm.finland.structural_replace_transition_consumer_check import (
                    check_finland_structural_replace_consumer_account,
                )

                # One population per matching source-formula route (witness: 2).
                if len(call_member_effect_populations) != 1:
                    raise ValueError(
                        "FI_STRUCTURAL_REPLACE_CONSUMER_POPULATION_CARDINALITY: "
                        "selected-family consumer expects exactly one member-effect "
                        f"population, got {len(call_member_effect_populations)}"
                    )
                population = call_member_effect_populations[0]
                _retain_checked_compiled_exact_section_replace(
                    population=population,
                    result_builder=result_builder,
                )
                before_root = _ConsumerBeforeSnapshot(
                    exclusively_owned_root=state.ir
                ).snapshot_root
                transition_context = FinlandStructuralReplaceTransitionContext(
                    before_state_root=before_root,
                    initial_state_revision=state.revision,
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
                check_finland_structural_replace_transition_population(
                    sealed_population
                )
                if structural_replace_transition_populations_out is not None:
                    structural_replace_transition_populations_out.append(
                        sealed_population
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
                structural_replace_consumer_account = (
                    consume_finland_structural_replace_transition_outcomes(
                        sealed_population=sealed_population,
                        attempt_population=seal_result.attempt_population,
                        fold_state=fold_state,
                        expected_before_state_root=before_root,
                        member_effect_population=population,
                        live_witnesses=live_witness_population,
                        transition_context=transition_context,
                    )
                )
                check_finland_structural_replace_consumer_account(
                    structural_replace_consumer_account,
                    transition_context=transition_context,
                )
                if structural_replace_consumer_accounts_out is not None:
                    structural_replace_consumer_accounts_out.append(
                        structural_replace_consumer_account
                    )
                if fold_state is not None and (
                    structural_replace_consumer_account.folded_after_state_root
                    != before_root
                ):
                    state = state.with_ir(fold_state)
                elif fold_state is not None:
                    # Benign no-write fold: keep serving revision unchanged.
                    # Selected-family ResolvedOp mint is already omitted.
                    pass
        resolved = compile_result.output
        if structural_replace_consumer_account is not None:
            from lawvm.finland.structural_replace_transition_consumer import (
                reject_selected_family_resolved_op_reconstruction,
            )

            # Deletion guard: covered paths must not appear as ResolvedOp.
            # Empty resolved is not totality proof — sealed account owns the
            # accepted/rejected selected-family terminals.
            resolved = reject_selected_family_resolved_op_reconstruction(
                list(resolved),
                structural_replace_consumer_account,
            )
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
        if fi_member_slot_account_requested:
            fi_member_slot_account_for_apply = (
                build_fi_member_slot_scope_account(
                    canonical_parse_result,
                    tuple(canonical_stage_capture or ()),
                    source_artifact_hash=(
                        "sha256:" + hashlib.sha256(xml_bytes).hexdigest()
                    ),
                )
            )
            if fi_member_slot_accounts_out is not None:
                fi_member_slot_accounts_out.append(
                    fi_member_slot_account_for_apply
                )
        if source_group_binding_requested:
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
        if ordinary_candidate_dossier_requested:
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

        _run_process_stage(
            "fi.process.compile_signals",
            lambda: ProcessCompileSignalsContext(
                amendment_id=amendment_id,
                parent_id=parent_id,
                resolved=resolved,
                compile_result=compile_result,
                temporal_authority=temporal_authority,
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
        before_apply_ir = state.ir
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
        final_state = _apply_ops_to_tree_typed(
            ApplyOpsRequest(
                state=state,
                ctx=ctx,
                resolved=resolved,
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
                vts_ops_enrich_done=vts_ops_enrich_done,
                future_repeals=future_repeals,
                source_pathologies=tuple(compat_source_pathologies),
                replay_history_ops=lo_ops_out,
                temporal_events=apply_temporal_events,
                temporal_target_statute=process_call.parent_id,
                draft_prewrite_required=(
                    draft_prewrite_commit_results is not None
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
                fi_member_slot_account=fi_member_slot_account_for_apply,
                target_version_recovery_bindings=target_version_recovery_bindings,
                expression_source_gap=process_call.expression_source_gap,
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
                assert type(prewrite_terminal) is FiLocalAdmissionRejected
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
                assert type(observations[0]) is FiSectionApplyExecutionInput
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
                        assert type(committed) is FiLocalAdmissionRejected
                        append_draft_admission_terminal(committed)
            else:
                assert draft_admitted_attempts_out is not None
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
        temporal_postprocess = ProcessTemporalPostprocessContext(
            amendment_id=amendment_id,
            parent_id=parent_id,
            ctx_id=ctx.id,
            source_title=source_title,
            johto=johto,
            source_model=source_model,
            base_ir=ctx.base_ir,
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
        timeline_history_coalescence = (
            coalesce_final_timeline_history_candidates(
                tuple(amendment_timeline_candidates),
                parent_statute_id=parent_id,
                amendment_id=amendment_id,
            )
        )
        process_findings.extend(
            timeline_history_coalescence_findings(
                timeline_history_coalescence,
                amendment_id=amendment_id,
            )
        )
        amendment_timeline_candidates[:] = (
            timeline_history_coalescence.candidates
        )
        final_candidate_admission = admit_final_timeline_candidates(
            tuple(amendment_timeline_candidates),
            amendment_id=amendment_id,
        )
        rollback_account = None
        if final_candidate_admission.rejected_items:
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
        else:
            process_findings.extend(final_candidate_admission.findings)
        amendment_timeline_candidates[:] = tuple(
            sanitize_timeline_projection_operation(operation)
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
                returned_snapshot = ImmutableIRStateSnapshot(
                    exclusively_owned_root=final_state.ir
                )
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
        append_draft_execution_terminal_if_unowned(
            "pilot process completed without producing the requested execution terminal"
        )
        return _finish_process_amendment(
            final_state,
            result_builder=result_builder,
            process_findings=process_findings,
            parent_id=parent_id,
            amendment_id=amendment_id,
        )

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
