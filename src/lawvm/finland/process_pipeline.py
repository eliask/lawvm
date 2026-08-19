"""Typed per-amendment process pipeline for Finland.

This module owns the end-to-end processing of one amendment act over a replay
state.  The individual phases remain in the focused ``process_*`` modules; this
file is only the coordinator that wires acquisition, frontend normalization,
compile projection, apply, temporal postprocessing, and failed-op governance.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, TypeVar

if TYPE_CHECKING:
    from lawvm.finland.johtolause.api import ClauseParseResult
    from lawvm.finland.pilot_apply_capture import FiPilotSectionApplyObservation
    from lawvm.finland.pilot_execution_admission import (
        FiPilotLocalAdmissionResult,
        FiPilotLocalCommitResult,
        FiPilotMainFoldPublicationResult,
    )
    from lawvm.finland.pilot_repeated_shadow import (
        FiPilotDryRunTransitionVerificationResult,
    )
    from lawvm.finland.pilot_text_occurrence import FiPilotOccurrenceResult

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
)
from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
from lawvm.finland.citation_routing import (
    _single_target_title_names_other_statute,
    johtolause_cited_target_ids,
)
from lawvm.finland.compile_amendment import compile_amendment_ops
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
from lawvm.finland.process_result_builder import ProcessAmendmentSinks, ProcessResultBuilder
from lawvm.finland.process_route_rejection import ProcessRouteRejectionContext
from lawvm.finland.process_runtime import build_process_runtime
from lawvm.finland.process_structural_prepare import ProcessStructuralPrepareContext
from lawvm.finland.process_temporal_authority import ProcessTemporalAuthorityContext
from lawvm.finland.process_temporal_postprocessing import ProcessTemporalPostprocessContext
from lawvm.finland.pilot_validation_traversal import validation_traversal_boundary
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
from lawvm.finland.fi_s2_member_account import (
    FI_S2_AFFECTING_WORK_ID,
    FiS2MemberSlotScopeAccount,
    build_fi_s2_member_slot_scope_account,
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
    from lawvm.finland.selected_family_predecessor_deletion import (
        SELECTED_FAMILY_AFFECTED_WORK_ID,
        SELECTED_FAMILY_AFFECTING_WORK_ID,
        refuse_selected_family_process_phase_result,
    )

    if (
        engine_statute_id(amendment_id) == SELECTED_FAMILY_AFFECTING_WORK_ID
        and engine_statute_id(parent_id)
        == SELECTED_FAMILY_AFFECTED_WORK_ID
    ):
        refuse_selected_family_process_phase_result(result)
    return result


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
        except Exception:
            # Observer cleanup cannot retract a completed legal result.
            pass
        return result


# Pilot proof carriers are immutable and may be visited repeatedly by the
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
    member_effect_populations_out = process_call.member_effect_populations_out
    member_admission_accounts_out = process_call.member_admission_accounts_out
    call_member_effect_populations: list = []
    call_member_admissions: list = []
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
    source_group_binding_results_out = (
        process_call.source_group_binding_results_out
    )
    ordinary_candidate_dossiers_out = (
        process_call.ordinary_candidate_dossiers_out
    )
    fi_s2_member_accounts_out = process_call.fi_s2_member_accounts_out
    ordinary_candidate_dossier_for_apply: FiOrdinaryCandidateDossier | None = None
    fi_s2_member_account_for_apply: FiS2MemberSlotScopeAccount | None = None
    source_witness_projections_out = (
        process_call.source_witness_projections_out
    )
    source_read_results_out = process_call.source_read_results_out
    pilot_candidate_accounts_out = process_call.pilot_candidate_accounts_out
    pilot_closed_label_accounts_out = (
        process_call.pilot_closed_label_accounts_out
    )
    pilot_label_attestation_verifications_out = (
        process_call.pilot_label_attestation_verifications_out
    )
    pilot_candidate_population_qualifications_out = (
        process_call.pilot_candidate_population_qualifications_out
    )
    pilot_candidate_apply_joins_out = process_call.pilot_candidate_apply_joins_out
    pilot_repeated_shadow_output_sink = process_call.pilot_repeated_shadows_out
    promotion_dossier_projection_results_out = (
        process_call.promotion_dossier_projection_results_out
    )
    pilot_admitted_attempts_out = process_call.pilot_admitted_attempts_out
    pilot_local_transition_commits_out = (
        process_call.pilot_local_transition_commits_out
    )
    pilot_main_fold_publications_out = (
        process_call.pilot_main_fold_publications_out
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
    pilot_repeated_shadows_out: (
        list[FiPilotDryRunTransitionVerificationResult] | None
    ) = (
        []
        if (
            pilot_admitted_attempts_out is not None
            or pilot_local_transition_commits_out is not None
            or pilot_main_fold_publications_out is not None
            or promotion_dossier_projection_results_out is not None
        )
        else pilot_repeated_shadow_output_sink
    )
    pilot_transition_context = process_call.pilot_transition_context
    pilot_transition_selection = process_call.pilot_transition_selection
    pilot_authorization_assessment_output_sink = (
        process_call.pilot_authorization_assessments_out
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
    pilot_candidate_sink_start = (
        len(pilot_candidate_accounts_out)
        if pilot_candidate_accounts_out is not None
        else 0
    )
    pilot_candidate_apply_join_sink_start = (
        len(pilot_candidate_apply_joins_out)
        if pilot_candidate_apply_joins_out is not None
        else 0
    )
    pilot_repeated_shadow_sink_start = (
        len(pilot_repeated_shadows_out)
        if pilot_repeated_shadows_out is not None
        else 0
    )
    pilot_admission_terminal_emitted = False
    pilot_local_commit_terminal_emitted = False
    pilot_repeated_shadow_terminal_emitted = False
    pilot_publication_terminal_emitted = False

    def append_pilot_admission_terminal(
        result: FiPilotLocalAdmissionResult,
    ) -> None:
        nonlocal pilot_admission_terminal_emitted
        if pilot_admitted_attempts_out is None:
            return
        pilot_admitted_attempts_out.append(result)
        pilot_admission_terminal_emitted = True

    def append_pilot_local_commit_terminal(
        result: FiPilotLocalCommitResult,
    ) -> None:
        nonlocal pilot_local_commit_terminal_emitted
        if pilot_local_transition_commits_out is None:
            return
        pilot_local_transition_commits_out.append(result)
        pilot_local_commit_terminal_emitted = True

    def append_pilot_main_fold_publication_terminal(
        result: FiPilotMainFoldPublicationResult,
    ) -> None:
        nonlocal pilot_publication_terminal_emitted
        if pilot_main_fold_publications_out is None:
            return
        pilot_main_fold_publications_out.append(result)
        pilot_publication_terminal_emitted = True

    def append_pilot_execution_terminal_if_unowned(diagnostic: str) -> None:
        """Conserve each requested pilot execution sink across every exit."""

        from lawvm.finland.pilot_text_occurrence import FI_PILOT_AMENDING_WORK_ID

        if amendment_id != FI_PILOT_AMENDING_WORK_ID:
            return
        from lawvm.finland.pilot_execution_admission import (
            FiPilotLocalAdmissionRejected,
            FiPilotLocalAdmissionRejectionCode,
        )
        from lawvm.finland.pilot_repeated_shadow import (
            FiPilotRepeatedShadowRejected,
            FiPilotRepeatedShadowRejectionCode,
        )

        rejection = FiPilotLocalAdmissionRejected(
            code=(
                FiPilotLocalAdmissionRejectionCode
                .UPSTREAM_VERIFICATION_REJECTED
            ),
            diagnostic=diagnostic[:400],
        )
        if not pilot_admission_terminal_emitted:
            append_pilot_admission_terminal(rejection)
        if not pilot_local_commit_terminal_emitted:
            append_pilot_local_commit_terminal(rejection)
        if not pilot_publication_terminal_emitted:
            append_pilot_main_fold_publication_terminal(rejection)
        if not pilot_repeated_shadow_terminal_emitted:
            append_pilot_repeated_shadow(
                FiPilotRepeatedShadowRejected(
                    code=FiPilotRepeatedShadowRejectionCode.INPUT_MISMATCH,
                    diagnostic=diagnostic[:400],
                )
            )

    def append_pilot_repeated_shadow(
        result: FiPilotDryRunTransitionVerificationResult,
    ) -> None:
        nonlocal pilot_repeated_shadow_terminal_emitted
        if pilot_repeated_shadows_out is None:
            return
        pilot_repeated_shadows_out.append(result)
        pilot_repeated_shadow_terminal_emitted = True
        if (
            pilot_repeated_shadow_output_sink is not None
            and pilot_repeated_shadow_output_sink
            is not pilot_repeated_shadows_out
        ):
            pilot_repeated_shadow_output_sink.append(result)
        if promotion_dossier_projection_results_out is not None:
            from lawvm.finland.pilot_repeated_shadow import (
                FiPilotDryRunTransitionVerified,
                FiPilotRepeatedShadowRejected,
                project_fi_pilot_promotion_dossier,
            )
            from lawvm.core.promotion_chain_carriers.transition_account_validation import (
                TransitionAccountPreflightResult,
            )

            if type(result) is FiPilotDryRunTransitionVerified:
                promotion_dossier_projection_results_out.append(
                    project_fi_pilot_promotion_dossier(result)
                )
            else:
                assert isinstance(
                    result,
                    (
                        FiPilotRepeatedShadowRejected,
                        TransitionAccountPreflightResult,
                    ),
                )
                promotion_dossier_projection_results_out.append(result)
    pilot_closed_label_sink_start = (
        len(pilot_closed_label_accounts_out)
        if pilot_closed_label_accounts_out is not None
        else 0
    )
    pilot_label_verification_sink_start = (
        len(pilot_label_attestation_verifications_out)
        if pilot_label_attestation_verifications_out is not None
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
    pilot_qualification_output_sink = (
        pilot_candidate_population_qualifications_out
    )
    pilot_authorization_assessment_sink = (
        []
        if pilot_repeated_shadows_out is not None
        else pilot_authorization_assessment_output_sink
    )
    pilot_authorization_assessment_sink_start = (
        len(pilot_authorization_assessment_sink)
        if pilot_authorization_assessment_sink is not None
        else 0
    )
    pilot_authorization_assessment_emitted = False
    pilot_qualification_sink = (
        []
        if (
            pilot_candidate_apply_joins_out is not None
            or pilot_repeated_shadows_out is not None
            or pilot_admitted_attempts_out is not None
            or pilot_local_transition_commits_out is not None
            or pilot_main_fold_publications_out is not None
            or pilot_authorization_assessment_sink is not None
        )
        else pilot_qualification_output_sink
    )
    pilot_qualification_sink_start = (
        len(pilot_qualification_sink)
        if pilot_qualification_sink is not None
        else 0
    )
    pilot_qualification_emitted = False

    # A requested A3b sink is an observation contract, not a best-effort
    # callback.  Establish intent before acquisition so every pre-builder
    # terminal can retain a typed blocked result instead of looking identical
    # to an intentionally disabled sink.
    ordinary_candidate_dossier_requested = (
        ordinary_candidate_dossiers_out is not None
        and amendment_id == FI_2026_87_AFFECTING_WORK_ID
    )
    fi_s2_member_account_requested = (
        fi_s2_member_accounts_out is not None
        and amendment_id == FI_S2_AFFECTING_WORK_ID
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

    def append_pilot_qualification_rejection(
        rejection_code: str,
        reason: str,
        source_snippet: str = "",
    ) -> None:
        nonlocal pilot_qualification_emitted
        if (
            pilot_qualification_sink is None
            or pilot_qualification_emitted
        ):
            return
        from lawvm.finland.pilot_candidate_population_qualification import (
            FiPilotCandidatePopulationQualificationRejection,
        )

        rejection = FiPilotCandidatePopulationQualificationRejection(
            rejection_code=rejection_code,
            reason=reason[:300],
            source_snippet=source_snippet[:400],
        )
        pilot_qualification_sink.append(rejection)
        if (
            pilot_qualification_output_sink is not None
            and pilot_qualification_output_sink is not pilot_qualification_sink
        ):
            pilot_qualification_output_sink.append(rejection)
        pilot_qualification_emitted = True

    try:
        pilot_sink = process_call.pilot_occurrence_scopes_out
        pilot_cue_sink = process_call.pilot_target_cue_accounts_out
        pilot_candidate_sink = pilot_candidate_accounts_out
        pilot_closed_label_sink = pilot_closed_label_accounts_out
        pilot_label_verification_sink = (
            pilot_label_attestation_verifications_out
        )
        pilot_candidate_apply_join_sink = pilot_candidate_apply_joins_out
        if (
            pilot_repeated_shadows_out is not None
            and pilot_candidate_apply_join_sink is None
        ):
            pilot_candidate_apply_join_sink = []
        pilot_sink_requested = False
        if (
            pilot_sink is not None
            or pilot_cue_sink is not None
            or pilot_candidate_sink is not None
            or pilot_closed_label_sink is not None
            or pilot_label_verification_sink is not None
            or pilot_qualification_sink is not None
            or pilot_candidate_apply_join_sink is not None
            or pilot_repeated_shadows_out is not None
            or pilot_authorization_assessment_sink is not None
            or pilot_main_fold_publications_out is not None
        ):
            from lawvm.finland.pilot_text_occurrence import FI_PILOT_AMENDING_WORK_ID

            pilot_sink_requested = amendment_id == FI_PILOT_AMENDING_WORK_ID
            if (
                pilot_candidate_apply_joins_out is not None
                and not pilot_sink_requested
            ):
                from lawvm.finland.pilot_apply_capture import (
                    FiPilotSectionApplyCaptureRejected,
                    FiPilotSectionApplyCaptureRejectionCode,
                )

                pilot_candidate_apply_joins_out.append(
                    FiPilotSectionApplyCaptureRejected(
                        code=(
                            FiPilotSectionApplyCaptureRejectionCode.OUT_OF_SCOPE
                        ),
                        diagnostic=(
                            "candidate/apply join is scoped only to the exact "
                            "FI 2000/1021 pilot"
                        ),
                    )
                )
            if (
                pilot_repeated_shadows_out is not None
                and not pilot_sink_requested
            ):
                from lawvm.finland.pilot_repeated_shadow import (
                    FiPilotRepeatedShadowRejected,
                    FiPilotRepeatedShadowRejectionCode,
                )

                append_pilot_repeated_shadow(
                    FiPilotRepeatedShadowRejected(
                        code=FiPilotRepeatedShadowRejectionCode.OUT_OF_SCOPE,
                        diagnostic=(
                            "repeated shadow is scoped only to the exact "
                            "FI 2000/1021 pilot"
                        ),
                    )
                )
            if (
                pilot_admitted_attempts_out is not None
                and not pilot_sink_requested
            ):
                from lawvm.finland.pilot_execution_admission import (
                    FiPilotLocalAdmissionRejected,
                    FiPilotLocalAdmissionRejectionCode,
                )

                append_pilot_admission_terminal(
                    FiPilotLocalAdmissionRejected(
                        code=FiPilotLocalAdmissionRejectionCode.OUT_OF_SCOPE,
                        diagnostic=(
                            "exact-head admission is scoped only to the exact "
                            "FI 2000/1021 pilot"
                        ),
                    )
                )
            if (
                pilot_local_transition_commits_out is not None
                and not pilot_sink_requested
            ):
                from lawvm.finland.pilot_execution_admission import (
                    FiPilotLocalAdmissionRejected,
                    FiPilotLocalAdmissionRejectionCode,
                )

                append_pilot_local_commit_terminal(
                    FiPilotLocalAdmissionRejected(
                        code=FiPilotLocalAdmissionRejectionCode.OUT_OF_SCOPE,
                        diagnostic=(
                            "isolated namespace commit is scoped only to the "
                            "exact FI 2000/1021 pilot"
                        ),
                    )
                )
            if (
                pilot_authorization_assessment_sink is not None
                and not pilot_sink_requested
            ):
                from lawvm.finland.pilot_authorization_assessment import (
                    FiPilotAuthorizationAssessmentRejected,
                )

                assessment_rejection = FiPilotAuthorizationAssessmentRejected(
                    rejection_code=(
                        "fi_pilot_authorization_assessment_out_of_scope"
                    ),
                    diagnostic=(
                        "authorization assessment is scoped only to the "
                        "exact FI 2000/1021 pilot"
                    ),
                )
                pilot_authorization_assessment_sink.append(
                    assessment_rejection
                )
                if (
                    pilot_authorization_assessment_output_sink is not None
                    and pilot_authorization_assessment_output_sink
                    is not pilot_authorization_assessment_sink
                ):
                    pilot_authorization_assessment_output_sink.append(
                        assessment_rejection
                    )
                pilot_authorization_assessment_emitted = True
        pilot_occurrence_result: FiPilotOccurrenceResult | None = None
        pilot_parse_result: ClauseParseResult | None = None
        pilot_closed_label_result = None
        pilot_label_verification_result = None
        pilot_candidate_result = None
        pilot_qualification_result = None
        pilot_authorization_assessment_result = None

        def append_pilot_candidate_rejection(
            code: str,
            message: str,
            *,
            source_root: str = "source_unavailable",
            source_snippet: str = "",
        ) -> None:
            if not pilot_sink_requested:
                return
            from lawvm.finland.pilot_candidate_account import (
                FiPilotCandidateAccountRejection,
            )

            if (
                pilot_candidate_sink is not None
                and len(pilot_candidate_sink) == pilot_candidate_sink_start
            ):
                pilot_candidate_sink.append(
                    FiPilotCandidateAccountRejection(
                        code=code,
                        source_root=source_root,
                        message=message,
                        source_snippet=source_snippet[:400],
                    )
                )
            append_pilot_qualification_rejection(
                "fi_pilot_candidate_population_qualification_unavailable",
                message,
                source_snippet,
            )

        def append_pilot_closed_label_rejections(
            *,
            account_code: str,
            verification_code: str,
            message: str,
            source_snippet: str = "",
        ) -> None:
            if not pilot_sink_requested:
                return
            from lawvm.finland.pilot_closed_label_account import (
                FiPilotClosedLabelAccountRejection,
            )

            if (
                pilot_closed_label_sink is not None
                and len(pilot_closed_label_sink)
                == pilot_closed_label_sink_start
            ):
                pilot_closed_label_sink.append(
                    FiPilotClosedLabelAccountRejection(
                        code=account_code,
                        message=message,
                        source_snippet=source_snippet[:400],
                    )
                )
            if (
                pilot_label_verification_sink is not None
                and len(pilot_label_verification_sink)
                == pilot_label_verification_sink_start
            ):
                pilot_label_verification_sink.append(
                    FiPilotClosedLabelAccountRejection(
                        code=verification_code,
                        message=message,
                        source_snippet=source_snippet[:400],
                    )
                )

        if (
            not pilot_sink_requested
            and (
                pilot_closed_label_sink is not None
                or pilot_label_verification_sink is not None
                or pilot_qualification_sink is not None
            )
        ):
            from lawvm.finland.pilot_closed_label_account import (
                FiPilotClosedLabelAccountRejection,
            )

            if pilot_closed_label_sink is not None:
                pilot_closed_label_sink.append(
                    FiPilotClosedLabelAccountRejection(
                        code="fi_pilot_closed_label_amendment_out_of_scope",
                        message=(
                            "closed label accounting is pinned to amendment "
                            "2000/1021 and cannot observe this amendment"
                        ),
                        source_snippet=amendment_id[:400],
                    )
                )
            if pilot_label_verification_sink is not None:
                pilot_label_verification_sink.append(
                    FiPilotClosedLabelAccountRejection(
                        code="fi_pilot_label_attestation_amendment_out_of_scope",
                        message=(
                            "label attestation checking is pinned to amendment "
                            "2000/1021 and cannot observe this amendment"
                        ),
                        source_snippet=amendment_id[:400],
                    )
                )
            append_pilot_qualification_rejection(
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
            if pilot_sink is not None and pilot_sink_requested:
                from lawvm.finland.pilot_text_occurrence import (
                    FiPilotOccurrenceRejection,
                )

                pilot_sink.append(
                    FiPilotOccurrenceRejection(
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
            if pilot_cue_sink is not None and pilot_sink_requested:
                from lawvm.finland.pilot_target_cue_account import (
                    FiPilotCueAccountRejection,
                )

                pilot_cue_sink.append(
                    FiPilotCueAccountRejection(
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
            append_pilot_candidate_rejection(
                (
                    "fi_pilot_candidate_staged_source_missing"
                    if source_missing
                    else "fi_pilot_candidate_staged_source_unavailable"
                ),
                "requested pilot candidate account had no staged source occurrence",
            )
            append_pilot_closed_label_rejections(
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
            append_pilot_execution_terminal_if_unowned(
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
            if pilot_sink is not None and pilot_sink_requested:
                from lawvm.finland.pilot_text_occurrence import (
                    FiPilotOccurrenceRejection,
                )

                pilot_sink.append(
                    FiPilotOccurrenceRejection(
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
            if pilot_cue_sink is not None and pilot_sink_requested:
                from lawvm.finland.pilot_target_cue_account import (
                    FiPilotCueAccountRejection,
                )

                pilot_cue_sink.append(
                    FiPilotCueAccountRejection(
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
            append_pilot_candidate_rejection(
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
            append_pilot_closed_label_rejections(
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

        if pilot_sink_requested:
            # The source-occurrence adapter runs before general XML acquisition.
            # It therefore owns a conservative result even when a later frontend
            # parser fails, and it consumes the exact already-validated carriers.
            from lawvm.finland.pilot_text_occurrence import (
                build_fi_2000_1021_occurrence_scope,
            )

            pilot_occurrence_result = build_fi_2000_1021_occurrence_scope(
                xml_bytes,
                staged_source_witness=source_read_witness,
                source_admission=source_admission,
            )
            if pilot_sink is not None:
                pilot_sink.append(pilot_occurrence_result)
            if (
                pilot_cue_sink is not None
                or pilot_closed_label_sink is not None
                or pilot_label_verification_sink is not None
                or pilot_qualification_sink is not None
            ):
                from lawvm.finland.pilot_target_cue_account import (
                    build_fi_2000_1021_machine_cue_account,
                )

                pilot_cue_result = build_fi_2000_1021_machine_cue_account(
                    xml_bytes,
                    pilot_occurrence_result,
                )
                if pilot_cue_sink is not None:
                    pilot_cue_sink.append(pilot_cue_result)
                if (
                    pilot_closed_label_sink is not None
                    or pilot_label_verification_sink is not None
                    or pilot_qualification_sink is not None
                ):
                    from lawvm.finland.pilot_closed_label_account import (
                        FiPilotClosedLabelAccount,
                        FiPilotClosedLabelAccountRejection,
                        build_fi_2000_1021_closed_label_account,
                        verify_fi_pilot_closed_label_attestation,
                    )

                    pilot_closed_label_result = (
                        build_fi_2000_1021_closed_label_account(
                            pilot_occurrence_result,
                            pilot_cue_result,
                        )
                    )
                    if pilot_closed_label_sink is not None:
                        pilot_closed_label_sink.append(
                            pilot_closed_label_result
                        )
                    if (
                        pilot_label_verification_sink is not None
                        or pilot_qualification_sink is not None
                    ):
                        if type(pilot_closed_label_result) is FiPilotClosedLabelAccount:
                            pilot_label_verification_result = (
                                verify_fi_pilot_closed_label_attestation(
                                    pilot_closed_label_result,
                                    process_call.pilot_label_trust_policy,
                                    process_call.pilot_closed_label_attestation,
                                )
                            )
                            if pilot_label_verification_sink is not None:
                                pilot_label_verification_sink.append(
                                    pilot_label_verification_result
                                )
                        elif (
                            type(pilot_closed_label_result)
                            is FiPilotClosedLabelAccountRejection
                        ):
                            pilot_label_verification_result = pilot_closed_label_result
                            if pilot_label_verification_sink is not None:
                                pilot_label_verification_sink.append(
                                    pilot_closed_label_result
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
                append_pilot_candidate_rejection(
                    "fi_pilot_candidate_route_rejected",
                    "pilot route ended before canonical candidate compilation",
                    source_root=f"sha256:{hashlib.sha256(xml_bytes).hexdigest()}",
                    source_snippet=johto,
                )
                append_pilot_execution_terminal_if_unowned(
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
                append_pilot_candidate_rejection(
                    "fi_pilot_candidate_route_rejected",
                    "pilot route ended before canonical candidate compilation",
                    source_root=f"sha256:{hashlib.sha256(xml_bytes).hexdigest()}",
                    source_snippet=johto,
                )
                append_pilot_execution_terminal_if_unowned(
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
            append_pilot_candidate_rejection(
                "fi_pilot_candidate_precompile_rejected",
                "pilot precompile selection ended before the canonical candidate stage",
                source_root=f"sha256:{hashlib.sha256(xml_bytes).hexdigest()}",
                source_snippet=johto,
            )
            append_pilot_execution_terminal_if_unowned(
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
                pilot_candidate_sink is not None
                or pilot_qualification_sink is not None
                or pilot_candidate_apply_join_sink is not None
            )
            and pilot_sink_requested
            else PARSE_TOTALITY_SAMPLED
        )
        def _parse_operative_formula() -> ClauseParseResult:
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
            from lawvm.finland.amendment_member_effect import (
                member_effect_compile_inputs_from_formula_products,
            )

            member_effect_inputs = member_effect_compile_inputs_from_formula_products(
                request=source_formula_request_for_route,
                formula_account=source_formula_sink.output[0].account,
                source_expression_population=(
                    canonical_parse_result.source_expression_population
                ),
                raw_bytes=source_model.source_bytes,
                source_witness=acquired.source_witness_projection.record,
                selection=acquired.operative_clause_selection,
                parser_evidence=canonical_parse_result.parser_evidence,
            )
        pilot_parse_result = canonical_parse_result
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
        from lawvm.finland.selected_family_predecessor_deletion import (
            SELECTED_FAMILY_AFFECTED_WORK_ID,
            SELECTED_FAMILY_AFFECTING_WORK_ID,
            refuse_selected_family_amendment_temporal_authority,
            refuse_selected_family_fixed_entry_into_force_authority,
            refuse_selected_family_excluded_target_state_commencement,
            refuse_selected_family_source_bundle_admission,
            refuse_selected_family_cross_source_commencement_trigger,
            refuse_selected_family_activation_rule,
        )

        if (
            engine_statute_id(amendment_id) == SELECTED_FAMILY_AFFECTING_WORK_ID
            and engine_statute_id(parent_id or ctx.id)
            == SELECTED_FAMILY_AFFECTED_WORK_ID
        ):
            refuse_selected_family_amendment_temporal_authority(
                authority=temporal_authority,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_fixed_entry_into_force_authority(
                authority=temporal_authority,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_excluded_target_state_commencement(
                authority=temporal_authority,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_source_bundle_admission(
                admission=source_admission,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_cross_source_commencement_trigger(
                authority=temporal_authority,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_activation_rule(
                authority=temporal_authority,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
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
                    pilot_candidate_sink is not None
                    or pilot_qualification_sink is not None
                    or pilot_candidate_apply_join_sink is not None
                )
                and pilot_sink_requested
            )
            or source_group_binding_requested
            or ordinary_candidate_dossier_requested
            or fi_s2_member_account_requested
            else None
        )
        canonical_stage_sink = (
            canonical_stage_capture
            if canonical_stage_capture is not None
            else canonical_op_stages
        )
        call_member_effect_populations: list = []
        call_member_admissions: list = []
        member_effect_populations_out = (
            call_member_effect_populations
            if member_effect_inputs is not None
            else None
        )
        member_admission_accounts_out = (
            call_member_admissions if member_effect_inputs is not None else None
        )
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
                member_effect_populations_out=member_effect_populations_out,
                member_admission_accounts_out=member_admission_accounts_out,
                member_apply_accounts_out=process_call.member_apply_accounts_out,
                member_parity_accounts_out=(
                    process_call.member_parity_accounts_out
                ),
            )
        if process_call.member_effect_populations_out is not None:
            process_call.member_effect_populations_out.extend(
                call_member_effect_populations
            )
        if process_call.member_admission_accounts_out is not None:
            process_call.member_admission_accounts_out.extend(
                call_member_admissions
            )
        resolved = compile_result.output
        from lawvm.finland.selected_family_predecessor_deletion import (
            SELECTED_FAMILY_AFFECTED_WORK_ID,
            SELECTED_FAMILY_AFFECTING_WORK_ID,
            refuse_selected_family_generic_families,
            refuse_selected_family_compile_phase_result,
        )

        if (
            engine_statute_id(amendment_id) == SELECTED_FAMILY_AFFECTING_WORK_ID
            and engine_statute_id(parent_id or ctx.id)
            == SELECTED_FAMILY_AFFECTED_WORK_ID
        ):
            refuse_selected_family_generic_families(
                compile_result=compile_result,
                findings=process_findings,
            )
            refuse_selected_family_compile_phase_result(
                compile_result=compile_result,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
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
        if fi_s2_member_account_requested and fi_s2_member_accounts_out is not None:
            fi_s2_member_account_for_apply = (
                build_fi_s2_member_slot_scope_account(
                    canonical_parse_result,
                    tuple(canonical_stage_capture or ()),
                    source_artifact_hash=(
                        "sha256:" + hashlib.sha256(xml_bytes).hexdigest()
                    ),
                )
            )
            fi_s2_member_accounts_out.append(fi_s2_member_account_for_apply)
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
            pilot_candidate_sink is not None
            or pilot_qualification_sink is not None
            or pilot_candidate_apply_join_sink is not None
        ) and pilot_sink_requested:
            from lawvm.finland.pilot_candidate_account import (
                build_fi_2000_1021_candidate_account,
            )

            pilot_candidate_result = build_fi_2000_1021_candidate_account(
                pilot_occurrence_result,
                pilot_parse_result,
                tuple(canonical_stage_capture or ()),
                temporal_authority,
            )
            if pilot_candidate_sink is not None:
                pilot_candidate_sink.append(pilot_candidate_result)
            if pilot_qualification_sink is not None:
                from lawvm.finland.pilot_candidate_population_qualification import (
                    qualify_fi_2000_1021_candidate_population,
                )

                qualification_result = (
                    qualify_fi_2000_1021_candidate_population(
                        pilot_candidate_result,
                        pilot_closed_label_result,
                        pilot_label_verification_result,
                        process_call.pilot_label_trust_policy,
                        process_call.pilot_closed_label_attestation,
                    )
                )
                pilot_qualification_result = qualification_result
                pilot_qualification_sink.append(qualification_result)
                if (
                    pilot_qualification_output_sink is not None
                    and pilot_qualification_output_sink
                    is not pilot_qualification_sink
                ):
                    pilot_qualification_output_sink.append(qualification_result)
                pilot_qualification_emitted = True
                if pilot_authorization_assessment_sink is not None:
                    from lawvm.finland.pilot_authorization_assessment import (
                        assess_fi_pilot_dry_run_eligibility,
                    )

                    assessment_result = assess_fi_pilot_dry_run_eligibility(
                        qualification_result,
                        process_call.pilot_promotion_assessment_policy,
                    )
                    pilot_authorization_assessment_result = assessment_result
                    pilot_authorization_assessment_sink.append(
                        assessment_result
                    )
                    if (
                        pilot_authorization_assessment_output_sink is not None
                        and pilot_authorization_assessment_output_sink
                        is not pilot_authorization_assessment_sink
                    ):
                        pilot_authorization_assessment_output_sink.append(
                            assessment_result
                        )
                    pilot_authorization_assessment_emitted = True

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
        pilot_section_apply_observations: (
            list[FiPilotSectionApplyObservation] | None
        ) = None
        pilot_section_attempt_recorder = None
        pilot_prewrite_commit_results = (
            []
            if (
                pilot_main_fold_publications_out is not None
                and pilot_sink_requested
            )
            else None
        )
        pilot_main_fold_publications: (
            list[FiPilotMainFoldPublicationResult] | None
        ) = (
            []
            if pilot_prewrite_commit_results is not None
            else None
        )
        if (
            pilot_candidate_apply_join_sink is not None
            and pilot_sink_requested
        ):
            from lawvm.finland.pilot_apply_capture import (
                FiPilotSectionApplyRecorder,
            )

            pilot_section_apply_observations = []
            pilot_section_attempt_recorder = FiPilotSectionApplyRecorder(
                pilot_section_apply_observations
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
        selected_family_population = (
            call_member_effect_populations[-1]
            if call_member_effect_populations
            else None
        )
        selected_family_admission = (
            call_member_admissions[-1] if call_member_admissions else None
        )
        from lawvm.finland.amendment_member_serving import (
            _bind_selected_family_serving_scope,
        )

        with _bind_selected_family_serving_scope(
            amendment_id=amendment_id,
            target_statute_id=ctx.id,
            population=selected_family_population,
            admission=selected_family_admission,
        ):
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
                pilot_prewrite_required=(
                    pilot_prewrite_commit_results is not None
                ),
                pilot_candidate_population_qualification=(
                    pilot_qualification_result
                ),
                pilot_authorization_assessment=(
                    pilot_authorization_assessment_result
                ),
                pilot_promotion_assessment_policy=(
                    process_call.pilot_promotion_assessment_policy
                ),
                pilot_transition_context=pilot_transition_context,
                pilot_transition_selection=pilot_transition_selection,
                pilot_local_namespace_owner=(
                    process_call.pilot_local_namespace_owner
                ),
                ordinary_candidate_dossier=ordinary_candidate_dossier_for_apply,
                fi_s2_member_account=fi_s2_member_account_for_apply,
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
                section_attempt_recorder=pilot_section_attempt_recorder,
                pilot_prewrite_commit_results_out=(
                    pilot_prewrite_commit_results
                ),
                pilot_main_fold_publications_out=(
                    pilot_main_fold_publications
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
        if process_call.selected_family_cutover_accounts_out is not None:
            if compiled_ops_out is None:
                raise ValueError(
                    "selected-family cutover requires compiled_ops_out"
                )
            opted_in = (
                process_call.source_formula_occurrence_request is not None
            )
            if opted_in and process_call.member_apply_accounts_out is None:
                raise ValueError(
                    "opted-in selected-family cutover requires "
                    "member_apply_accounts_out"
                )
            if opted_in and process_call.member_parity_accounts_out is None:
                raise ValueError(
                    "opted-in selected-family cutover requires "
                    "member_parity_accounts_out"
                )
            from lawvm.finland.amendment_member_parity import (
                assess_selected_family_cutover_from_process_call,
            )

            apply_accounts = process_call.member_apply_accounts_out or []
            parity_accounts = process_call.member_parity_accounts_out or []
            cutover = assess_selected_family_cutover_from_process_call(
                receipts=apply_write_receipts,
                compiled_ops=compiled_ops_out,
                apply_account=apply_accounts[-1] if apply_accounts else None,
                parity=parity_accounts[-1] if parity_accounts else None,
                route_live=bool(apply_accounts) and bool(parity_accounts),
                default_unpaid=not opted_in,
                resolved_ops=resolved,
                write_audits=apply_write_audits,
            )
            if cutover is not None:
                process_call.selected_family_cutover_accounts_out.append(cutover)
        from lawvm.finland.selected_family_predecessor_deletion import (
            SELECTED_FAMILY_AFFECTED_WORK_ID,
            SELECTED_FAMILY_AFFECTING_WORK_ID,
            refuse_selected_family_serving_release,
        )

        if (
            engine_statute_id(amendment_id) == SELECTED_FAMILY_AFFECTING_WORK_ID
            and engine_statute_id(parent_id or ctx.id)
            == SELECTED_FAMILY_AFFECTED_WORK_ID
        ):
            apply_accounts = process_call.member_apply_accounts_out or []
            parity_accounts = process_call.member_parity_accounts_out or []
            cutover_accounts = (
                process_call.selected_family_cutover_accounts_out or []
            )
            refuse_selected_family_serving_release(
                receipts=apply_write_receipts,
                compiled_ops=compiled_ops_out,
                opted_in=(
                    process_call.source_formula_occurrence_request is not None
                ),
                resolved_ops=resolved,
                apply_account=apply_accounts[-1] if apply_accounts else None,
                parity=parity_accounts[-1] if parity_accounts else None,
                cutover=cutover_accounts[-1] if cutover_accounts else None,
                admission=selected_family_admission,
                strict_profile=process_call.strict_profile,
                findings=process_findings,
                observations=compat_elaboration_observations,
                write_audits=apply_write_audits,
                operations=amendment_timeline_candidates,
            )
        if pilot_main_fold_publications is not None:
            if len(pilot_main_fold_publications) > 1:
                raise RuntimeError(
                    "FI_PILOT_MAIN_FOLD_PUBLICATION_CARDINALITY: executor "
                    "emitted more than one publication receipt"
                )
        if pilot_prewrite_commit_results is not None:
            from lawvm.finland.pilot_execution_admission import (
                FiPilotLocalAdmissionRejected,
                FiPilotLocalCommitRejected,
                FiPilotLocalNamespaceHeadSwapReceipt,
            )

            if len(pilot_prewrite_commit_results) != 1:
                raise RuntimeError(
                    "FI_PILOT_PREWRITE_TERMINAL_CARDINALITY: required "
                    "pre-write admission emitted anything other than one terminal"
                )
            prewrite_terminal = pilot_prewrite_commit_results[0]
            if type(prewrite_terminal) is FiPilotLocalNamespaceHeadSwapReceipt:
                verification = prewrite_terminal.admitted_attempt.verification
                if pilot_candidate_apply_join_sink is not None:
                    pilot_candidate_apply_join_sink.append(
                        verification.agreement.upstream_join
                    )
                append_pilot_repeated_shadow(verification)
                append_pilot_admission_terminal(
                    prewrite_terminal.admitted_attempt
                )
                append_pilot_local_commit_terminal(prewrite_terminal)
            elif type(prewrite_terminal) is FiPilotLocalCommitRejected:
                append_pilot_admission_terminal(
                    prewrite_terminal.admitted_attempt
                )
                append_pilot_local_commit_terminal(prewrite_terminal)
                if not pilot_main_fold_publications:
                    append_pilot_main_fold_publication_terminal(prewrite_terminal)
            else:
                assert type(prewrite_terminal) is FiPilotLocalAdmissionRejected
                append_pilot_admission_terminal(prewrite_terminal)
                append_pilot_local_commit_terminal(prewrite_terminal)
                if not pilot_main_fold_publications:
                    append_pilot_main_fold_publication_terminal(prewrite_terminal)
        if (
            pilot_section_apply_observations is not None
            and len(pilot_section_apply_observations) == 1
        ):
            from lawvm.finland.pilot_apply_capture import (
                FiPilotSectionApplyCaptureRejected,
                FiPilotSectionApplyCaptureRejectionCode,
                FiPilotSectionApplyExecutionInput,
            )

            observed_apply = pilot_section_apply_observations[0]
            if (
                type(observed_apply) is FiPilotSectionApplyExecutionInput
                and observed_apply.apply_result is None
            ):
                pilot_section_apply_observations[0] = (
                    FiPilotSectionApplyCaptureRejected(
                        code=(
                            FiPilotSectionApplyCaptureRejectionCode.TERMINAL_RESULT_REJECTED
                        ),
                        diagnostic=(
                            "canonical section apply returned without one "
                            "correlated typed terminal"
                        ),
                    )
                )
        if (
            pilot_candidate_apply_join_sink
            is pilot_qualification_output_sink
            or pilot_candidate_apply_join_sink
            is pilot_authorization_assessment_output_sink
        ):
            pilot_candidate_apply_join_sink_start = len(
                pilot_candidate_apply_join_sink or ()
            )
        if (
            pilot_candidate_apply_join_sink is not None
            and pilot_sink_requested
            and len(pilot_candidate_apply_join_sink)
            == pilot_candidate_apply_join_sink_start
        ):
            from lawvm.finland.pilot_apply_capture import (
                FiPilotSectionApplyCaptureRejected,
                FiPilotSectionApplyCaptureRejectionCode,
                FiPilotSectionApplyExecutionInput,
            )
            from lawvm.finland.pilot_candidate_apply_join import (
                build_fi_pilot_candidate_apply_join,
            )
            from lawvm.finland.pilot_candidate_account import (
                FiPilotCandidateAccount,
            )
            from lawvm.finland.pilot_candidate_population_qualification import (
                FiPilotCandidatePopulationQualification,
            )

            observations = pilot_section_apply_observations or []
            qualifications = (pilot_qualification_sink or [])[
                pilot_qualification_sink_start:
            ]
            if len(observations) != 1:
                pilot_candidate_apply_join_sink.append(
                    FiPilotSectionApplyCaptureRejected(
                        code=(
                            FiPilotSectionApplyCaptureRejectionCode.CAPTURE_CARDINALITY_REJECTED
                        ),
                        diagnostic=(
                            "exact FI pilot requires one canonical section "
                            f"apply observation; observed {len(observations)}"
                        ),
                    )
                )
            elif type(observations[0]) is FiPilotSectionApplyCaptureRejected:
                pilot_candidate_apply_join_sink.append(observations[0])
            elif type(pilot_candidate_result) is not FiPilotCandidateAccount:
                pilot_candidate_apply_join_sink.append(
                    FiPilotSectionApplyCaptureRejected(
                        code=(
                            FiPilotSectionApplyCaptureRejectionCode.CANDIDATE_JOIN_REJECTED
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
                is not FiPilotCandidatePopulationQualification
            ):
                pilot_candidate_apply_join_sink.append(
                    FiPilotSectionApplyCaptureRejected(
                        code=(
                            FiPilotSectionApplyCaptureRejectionCode.CANDIDATE_JOIN_REJECTED
                        ),
                        diagnostic=(
                            "candidate/apply join requires exactly one fresh "
                            "candidate-population qualification"
                        ),
                    )
                )
            else:
                assert type(observations[0]) is FiPilotSectionApplyExecutionInput
                pilot_candidate_apply_join_sink.append(
                    build_fi_pilot_candidate_apply_join(
                        qualifications[0],
                        observations[0].capture,
                    )
                )
        if (
            pilot_repeated_shadows_out is not None
            and (
                pilot_repeated_shadows_out
                is pilot_qualification_output_sink
                or pilot_repeated_shadows_out
                is pilot_candidate_apply_joins_out
                or pilot_repeated_shadows_out
                is pilot_authorization_assessment_output_sink
            )
        ):
            pilot_repeated_shadow_sink_start = len(
                pilot_repeated_shadows_out or ()
            )
        if (
            pilot_repeated_shadows_out is not None
            and pilot_sink_requested
            and len(pilot_repeated_shadows_out)
            == pilot_repeated_shadow_sink_start
        ):
            from lawvm.finland.pilot_apply_capture import (
                FiPilotSectionApplyExecutionInput,
            )
            from lawvm.finland.pilot_candidate_apply_join import (
                FiPilotCandidateApplyJoin,
            )
            from lawvm.core.promotion_chain_carriers.evidence import (
                AuthorizationAssessment,
            )
            from lawvm.finland.pilot_repeated_shadow import (
                FiPilotRepeatedShadowRejected,
                FiPilotRepeatedShadowRejectionCode,
                verify_fi_pilot_dry_run_transition,
            )

            observations = pilot_section_apply_observations or []
            joined = (pilot_candidate_apply_join_sink or [])[
                pilot_candidate_apply_join_sink_start:
            ]
            assessments = (pilot_authorization_assessment_sink or [])[
                pilot_authorization_assessment_sink_start:
            ]
            if (
                len(observations) != 1
                or type(observations[0]) is not FiPilotSectionApplyExecutionInput
                or len(joined) != 1
                or type(joined[0]) is not FiPilotCandidateApplyJoin
                or len(assessments) != 1
                or type(assessments[0]) is not AuthorizationAssessment
            ):
                append_pilot_repeated_shadow(
                    FiPilotRepeatedShadowRejected(
                        code=FiPilotRepeatedShadowRejectionCode.INPUT_MISMATCH,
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
                append_pilot_repeated_shadow(
                    verify_fi_pilot_dry_run_transition(
                        observed_input=observations[0],
                        join=joined[0],
                        authorization_assessment=assessments[0],
                        assessment_policy=(
                            process_call.pilot_promotion_assessment_policy
                        ),
                        context=ctx,
                        amendment_id=amendment_id,
                        replay_mode=replay_mode,
                        strict_profile=strict_profile,
                        transition_context=pilot_transition_context,
                        selection=pilot_transition_selection,
                    )
                )
        if (
            (
                pilot_admitted_attempts_out is not None
                or pilot_local_transition_commits_out is not None
            )
            and pilot_sink_requested
            and not pilot_admission_terminal_emitted
            and not pilot_local_commit_terminal_emitted
        ):
            from lawvm.finland.pilot_execution_admission import (
                FiPilotLocalAdmissionRejected,
                FiPilotLocalAdmissionRejectionCode,
                FiPilotLocalCommitRejected,
                FiPilotLocalNamespaceHeadSwapReceipt,
                try_admit_and_commit_fi_pilot_transition,
                try_admit_fi_pilot_transition,
            )
            from lawvm.finland.pilot_repeated_shadow import (
                FiPilotDryRunTransitionVerified,
            )

            verification_rows = (pilot_repeated_shadows_out or [])[
                pilot_repeated_shadow_sink_start:
            ]
            if (
                len(verification_rows) != 1
                or type(verification_rows[0])
                is not FiPilotDryRunTransitionVerified
            ):
                rejection = FiPilotLocalAdmissionRejected(
                    code=(
                        FiPilotLocalAdmissionRejectionCode.UPSTREAM_VERIFICATION_REJECTED
                    ),
                    diagnostic=(
                        "exact-head admission or isolated commit requires one "
                        "fresh verified FI dry-run transition"
                    ),
                )
                if pilot_admitted_attempts_out is not None:
                    append_pilot_admission_terminal(rejection)
                if pilot_local_transition_commits_out is not None:
                    append_pilot_local_commit_terminal(rejection)
            elif pilot_local_transition_commits_out is not None:
                committed = try_admit_and_commit_fi_pilot_transition(
                    owner=process_call.pilot_local_namespace_owner,
                    verification=verification_rows[0],
                    context=ctx,
                    strict_profile=strict_profile,
                )
                append_pilot_local_commit_terminal(committed)
                if pilot_admitted_attempts_out is not None:
                    if type(committed) is FiPilotLocalNamespaceHeadSwapReceipt:
                        append_pilot_admission_terminal(
                            committed.admitted_attempt
                        )
                    elif type(committed) is FiPilotLocalCommitRejected:
                        append_pilot_admission_terminal(
                            committed.admitted_attempt
                        )
                    else:
                        assert type(committed) is FiPilotLocalAdmissionRejected
                        append_pilot_admission_terminal(committed)
            else:
                assert pilot_admitted_attempts_out is not None
                append_pilot_admission_terminal(
                    try_admit_fi_pilot_transition(
                        owner=process_call.pilot_local_namespace_owner,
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
        from lawvm.finland.selected_family_predecessor_deletion import (
            SELECTED_FAMILY_AFFECTED_WORK_ID,
            SELECTED_FAMILY_AFFECTING_WORK_ID,
            refuse_selected_family_compile_envelope,
            refuse_selected_family_temporal_postprocessing,
            refuse_selected_family_effect_lifecycle_override,
            refuse_selected_family_cross_act_commencement,
            refuse_selected_family_fold_timeline_authority_residuals,
            refuse_selected_family_section_expiry_override,
            refuse_selected_family_primary_timeline_ownership,
            refuse_selected_family_source_anchor,
            refuse_selected_family_amendment_op_id_account,
        )

        if (
            engine_statute_id(amendment_id) == SELECTED_FAMILY_AFFECTING_WORK_ID
            and engine_statute_id(parent_id or ctx.id)
            == SELECTED_FAMILY_AFFECTED_WORK_ID
        ):
            refuse_selected_family_compile_envelope(
                receipts=apply_write_receipts,
                compiled_ops=compiled_ops_out,
                resolved_ops=resolved,
                opted_in=(
                    process_call.source_formula_occurrence_request is not None
                ),
                findings=process_findings,
            )
            refuse_selected_family_temporal_postprocessing(
                context=temporal_postprocess,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_effect_lifecycle_override(
                overrides=temporal_postprocess,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_cross_act_commencement(
                carriers=temporal_postprocess,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_fold_timeline_authority_residuals(
                residuals=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_section_expiry_override(
                overrides=temporal_postprocess,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_primary_timeline_ownership(
                ownership=temporal_postprocess,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_source_anchor(
                anchor=temporal_postprocess,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_amendment_op_id_account(
                account=temporal_postprocess,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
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
        from lawvm.finland.selected_family_predecessor_deletion import (
            SELECTED_FAMILY_AFFECTED_WORK_ID,
            SELECTED_FAMILY_AFFECTING_WORK_ID,
            refuse_selected_family_amendment_transaction_rollback,
            refuse_selected_family_fold_timeline_authority_audit,
            refuse_selected_family_statute_graph,
            refuse_selected_family_post_pit_projections,
            refuse_selected_family_unproved_roots,
            refuse_selected_family_source_adjudication,
            refuse_selected_family_replay_metadata_sink,
            refuse_selected_family_effect_relations,
            refuse_selected_family_expression_source_pair,
            refuse_selected_family_expression_payload_source_ir,
            refuse_selected_family_absence_admission_context,
            refuse_selected_family_fi_sv_effect_terminals,
            refuse_selected_family_materialization_coverage,
            refuse_selected_family_replay_product_states,
            refuse_selected_family_migration_events,
            refuse_selected_family_statute_context,
            refuse_selected_family_work_identity_binding,
            refuse_selected_family_original_body_tree,
            refuse_selected_family_serialize_text,
            refuse_selected_family_replay_result_ir,
            refuse_selected_family_attachment_supplements,
            refuse_selected_family_physical_occurrences,
            refuse_selected_family_source_normalization_facts,
            refuse_selected_family_ingest_metadata,
            refuse_selected_family_projection_rows,
            refuse_selected_family_find_section,
            refuse_selected_family_indexed_snapshot,
            refuse_selected_family_replay_state_indexes,
            refuse_selected_family_replay_result_identity,
            refuse_selected_family_replay_state_lookups,
            refuse_selected_family_materialization_spec,
            refuse_selected_family_find_section_path,
            refuse_selected_family_materialized_timeline_population,
            refuse_selected_family_indexed_lookups,
            refuse_selected_family_replay_result_timelines,
            refuse_selected_family_duplicate_section_labels,
            refuse_selected_family_materialization_stage,
            refuse_selected_family_replay_state_revision,
            refuse_selected_family_structural_canonical_stages,
            refuse_selected_family_apply_outcome_consistency_owner,
            refuse_selected_family_strict_assessment_owner,
            refuse_selected_family_replay_result_findings,
            refuse_selected_family_lookup_caches_and_products,
            refuse_selected_family_replay_state_ir_and_component_accounts,
            refuse_selected_family_run_subject_and_component_coverage,
            refuse_selected_family_run_and_component_status,
            refuse_selected_family_run_component_and_authority_surface,
            refuse_selected_family_execution_authorization_and_neutral,
            refuse_selected_family_authorization_status_and_source_admission,
            refuse_selected_family_authorization_rule_and_admission_status,
            refuse_selected_family_disposition_and_policy_id,
            refuse_selected_family_validator_defaults_and_source_lane,
            refuse_selected_family_detail_and_admission_attestations,
            refuse_selected_family_admission_detail_and_stage_evidence,
            refuse_selected_family_stage_findings_coverage_and_value,
            refuse_selected_family_blocking_residual_and_replay_state,
            refuse_selected_family_chapter_part_and_materialized_state,
            refuse_selected_family_replay_fold_state_accessor,
            refuse_selected_family_replaced_provision_subtree_index,
            refuse_selected_family_apply_runtime_subtree_index,
            refuse_selected_family_apply_runtime_label_and_path_helpers,
            refuse_selected_family_group_path_hint_and_identity_ledger,
            refuse_selected_family_placeholder_path_and_structural_aggregate,
            refuse_selected_family_unique_section_path_and_canonical_aggregate,
            refuse_selected_family_snapshot_source_and_identity,
            refuse_selected_family_live_fold_snapshot_and_timeline_safe_ops,
            refuse_selected_family_snapshot_path_tuple_and_label_norm,
            refuse_selected_family_slot_identity_norm_and_child_snapshot_ids,
            refuse_selected_family_snapshot_ownership_classifiers,
            refuse_selected_family_snapshot_stamp_and_identity,
            refuse_selected_family_snapshot_lookup_and_index,
            refuse_selected_family_committed_history_snapshot_recognizers,
            refuse_selected_family_expired_temporary_snapshot_merge,
            refuse_selected_family_merge_base_and_history,
            refuse_selected_family_base_ir_history,
            refuse_selected_family_timeline_target_helpers,
            refuse_selected_family_payload_timeline_helpers,
            refuse_selected_family_snapshot_payload_surface,
            refuse_selected_family_payload_destination_helpers,
            refuse_selected_family_target_scope_helpers,
            refuse_selected_family_scope_kind_helpers,
            refuse_selected_family_insert_parent_helpers,
            refuse_selected_family_subsection_slot_assignment,
            refuse_selected_family_payload_normalize_slot_assignment,
            refuse_selected_family_payload_normalize_slot_inputs,
            refuse_selected_family_payload_normalize_mixed_sparse,
            refuse_selected_family_payload_normalize_row_anchors,
            refuse_selected_family_payload_normalize_row_tables,
            refuse_selected_family_payload_normalize_province_tables,
            refuse_selected_family_payload_normalize_table_row_rewrites,
            refuse_selected_family_payload_normalize_ordered_list_rewrites,
            refuse_selected_family_payload_normalize_named_row_repeals,
            refuse_selected_family_payload_normalize_ordered_list_keys,
            refuse_selected_family_payload_normalize_live_elaboration,
            refuse_selected_family_payload_normalize_intro_list_helpers,
            refuse_selected_family_payload_normalize_intro_fold_helpers,
            refuse_selected_family_payload_normalize_split_target_helpers,
            refuse_selected_family_payload_normalize_carried_subsection_helpers,
            refuse_selected_family_payload_normalize_container_pruning_helpers,
            refuse_selected_family_payload_normalize_frontend_split_rebase_helpers,
            refuse_selected_family_payload_normalize_sparse_rebase_helpers,
            refuse_selected_family_payload_normalize_omission_split_helpers,
            refuse_selected_family_payload_normalize_redundant_item_helpers,
            refuse_selected_family_payload_normalize_slot_assign_internals,
            refuse_selected_family_payload_normalize_item_matched_slot_helpers,
            refuse_selected_family_payload_normalize_dense_lettered_slot_helpers,
            refuse_selected_family_payload_normalize_numbered_table_fallback_helpers,
            refuse_selected_family_payload_normalize_intro_insert_slot_helpers,
            refuse_selected_family_payload_normalize_remaining_insert_renumber_helpers,
            refuse_selected_family_payload_normalize_intro_subparagraph_helpers,
            refuse_selected_family_payload_normalize_flattened_list_helpers,
            refuse_selected_family_payload_normalize_heading_normalization_helpers,
            refuse_selected_family_payload_normalize_heading_adjacent_helpers,
            refuse_selected_family_payload_normalize_flattened_list_collapse_internals,
            refuse_selected_family_payload_normalize_append_tail_helpers,
            refuse_selected_family_payload_normalize_single_item_tail_classifiers,
            refuse_selected_family_payload_normalize_intro_list_subsection_classifiers,
            refuse_selected_family_payload_normalize_numbered_paragraph_sequence_helpers,
            refuse_selected_family_payload_normalize_list_item_sentence_split_helpers,
            refuse_selected_family_payload_normalize_subsection_label_shift_helpers,
            refuse_selected_family_payload_normalize_intro_list_ir_classifiers,
            refuse_selected_family_payload_normalize_text_table_row_helpers,
            refuse_selected_family_payload_normalize_content_only_table_row_collectors,
            refuse_selected_family_payload_normalize_sparse_plain_shell_continuation_helpers,
            refuse_selected_family_payload_normalize_omission_node_helpers,
            refuse_selected_family_payload_normalize_completeness_classification_helpers,
            refuse_selected_family_payload_normalize_unsupported_payload_helpers,
            refuse_selected_family_timeline_admission,
        )

        if (
            engine_statute_id(amendment_id) == SELECTED_FAMILY_AFFECTING_WORK_ID
            and engine_statute_id(parent_id or ctx.id)
            == SELECTED_FAMILY_AFFECTED_WORK_ID
        ):
            refuse_selected_family_timeline_admission(
                amendment_timeline_candidates
            )
            refuse_selected_family_amendment_transaction_rollback(
                account=rollback_account,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_fold_timeline_authority_audit(
                audit=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_statute_graph(
                graph=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_post_pit_projections(
                products=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_unproved_roots(
                account=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_source_adjudication(
                adjudication=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_replay_metadata_sink(
                sink=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_effect_relations(
                relations=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_expression_source_pair(
                pair=process_call.expression_source_pair,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_expression_payload_source_ir(
                payload_ir=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_absence_admission_context(
                context=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_fi_sv_effect_terminals(
                products=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_materialization_coverage(
                products=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_replay_product_states(
                states=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_migration_events(
                events=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_statute_context(
                context=ctx,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_work_identity_binding(
                binding=ctx,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_original_body_tree(
                tree=ctx,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_serialize_text(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_replay_result_ir(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_attachment_supplements(
                supplements=ctx,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_physical_occurrences(
                occurrences=ctx,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_source_normalization_facts(
                evidence=ctx,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_ingest_metadata(
                metadata=ctx,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_projection_rows(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_find_section(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_indexed_snapshot(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_replay_state_indexes(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_replay_result_identity(
                product=ctx,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_replay_state_lookups(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_materialization_spec(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_find_section_path(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_materialized_timeline_population(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_indexed_lookups(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_replay_result_timelines(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_duplicate_section_labels(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_materialization_stage(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_replay_state_revision(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_structural_canonical_stages(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_apply_outcome_consistency_owner(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_strict_assessment_owner(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_replay_result_findings(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_lookup_caches_and_products(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_replay_state_ir_and_component_accounts(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_run_subject_and_component_coverage(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_run_and_component_status(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_run_component_and_authority_surface(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_execution_authorization_and_neutral(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_authorization_status_and_source_admission(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_authorization_rule_and_admission_status(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_disposition_and_policy_id(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_validator_defaults_and_source_lane(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_detail_and_admission_attestations(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_admission_detail_and_stage_evidence(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_stage_findings_coverage_and_value(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_blocking_residual_and_replay_state(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_chapter_part_and_materialized_state(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_replay_fold_state_accessor(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_replaced_provision_subtree_index(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_apply_runtime_subtree_index(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_apply_runtime_label_and_path_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_group_path_hint_and_identity_ledger(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_placeholder_path_and_structural_aggregate(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_unique_section_path_and_canonical_aggregate(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_snapshot_source_and_identity(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_live_fold_snapshot_and_timeline_safe_ops(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_snapshot_path_tuple_and_label_norm(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_slot_identity_norm_and_child_snapshot_ids(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_snapshot_ownership_classifiers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_snapshot_stamp_and_identity(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_snapshot_lookup_and_index(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_committed_history_snapshot_recognizers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_expired_temporary_snapshot_merge(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_merge_base_and_history(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_base_ir_history(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_timeline_target_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_timeline_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_snapshot_payload_surface(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_destination_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_target_scope_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_scope_kind_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_insert_parent_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_subsection_slot_assignment(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_slot_assignment(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_slot_inputs(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_mixed_sparse(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_row_anchors(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_row_tables(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_province_tables(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_table_row_rewrites(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_ordered_list_rewrites(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_named_row_repeals(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_ordered_list_keys(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_live_elaboration(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_intro_list_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_intro_fold_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_split_target_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_carried_subsection_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_container_pruning_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_frontend_split_rebase_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_sparse_rebase_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_omission_split_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_redundant_item_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_slot_assign_internals(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_item_matched_slot_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_dense_lettered_slot_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_numbered_table_fallback_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_intro_insert_slot_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_remaining_insert_renumber_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_intro_subparagraph_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_flattened_list_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_heading_normalization_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_heading_adjacent_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_flattened_list_collapse_internals(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_append_tail_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_single_item_tail_classifiers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_intro_list_subsection_classifiers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_numbered_paragraph_sequence_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_list_item_sentence_split_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_subsection_label_shift_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_intro_list_ir_classifiers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_text_table_row_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_content_only_table_row_collectors(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_sparse_plain_shell_continuation_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_omission_node_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_completeness_classification_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
            )
            refuse_selected_family_payload_normalize_unsupported_payload_helpers(
                product=None,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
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
        from lawvm.finland.selected_family_predecessor_deletion import (
            SELECTED_FAMILY_AFFECTED_WORK_ID,
            SELECTED_FAMILY_AFFECTING_WORK_ID,
            refuse_selected_family_source_effects,
        )

        if (
            engine_statute_id(amendment_id) == SELECTED_FAMILY_AFFECTING_WORK_ID
            and engine_statute_id(parent_id or ctx.id)
            == SELECTED_FAMILY_AFFECTED_WORK_ID
        ):
            refuse_selected_family_source_effects(
                streams=runtime,
                findings=process_findings,
                parent_id=parent_id or ctx.id,
                amendment_ids=(amendment_id,),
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
            pilot_main_fold_publications is not None
            and len(pilot_main_fold_publications) == 1
            and pilot_main_fold_publications_out is not None
        ):
            from lawvm.finland.pilot_execution_admission import (
                FiPilotLocalAdmissionRejected,
                FiPilotLocalCommitRejected,
                FiPilotLocalAdmissionRejectionCode,
                FiPilotMainFoldPublicationReceipt,
            )

            publication = pilot_main_fold_publications[0]
            if type(publication) in {
                FiPilotLocalAdmissionRejected,
                FiPilotLocalCommitRejected,
            }:
                append_pilot_main_fold_publication_terminal(publication)
            elif type(publication) is FiPilotMainFoldPublicationReceipt:
                returned_snapshot = ImmutableIRStateSnapshot(
                    exclusively_owned_root=final_state.ir
                )
                if (
                    returned_snapshot.snapshot_root
                    == publication.executor_after_state_root
                    and final_state.revision
                    == publication.executor_after_revision
                ):
                    append_pilot_main_fold_publication_terminal(publication)
                else:
                    # A sealed publication that no longer matches the returned
                    # fold is not a publication.  Preserve the terminal as a
                    # typed refusal instead of silently dropping the requested
                    # publication sink item (AGENTS.md §1.8).
                    append_pilot_main_fold_publication_terminal(
                        FiPilotLocalAdmissionRejected(
                            code=(
                                FiPilotLocalAdmissionRejectionCode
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
                    "FI_PILOT_PUBLICATION_RESULT_UNKNOWN: production "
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
        append_pilot_execution_terminal_if_unowned(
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
        from lawvm.finland.pilot_text_occurrence import FI_PILOT_AMENDING_WORK_ID

        if (
            pilot_candidate_accounts_out is not None
            and len(pilot_candidate_accounts_out) == pilot_candidate_sink_start
        ):
            from lawvm.finland.pilot_candidate_account import (
                FiPilotCandidateAccountRejection,
            )

            if amendment_id == FI_PILOT_AMENDING_WORK_ID:
                pilot_candidate_accounts_out.append(
                    FiPilotCandidateAccountRejection(
                        code="fi_pilot_candidate_key_error",
                        source_root="source_unavailable",
                        message=(
                            "pilot process ended on a missing source key before candidate closure"
                        ),
                    )
                )
        if amendment_id == FI_PILOT_AMENDING_WORK_ID:
            from lawvm.finland.pilot_closed_label_account import (
                FiPilotClosedLabelAccountRejection,
            )

            if (
                pilot_closed_label_accounts_out is not None
                and len(pilot_closed_label_accounts_out)
                == pilot_closed_label_sink_start
            ):
                pilot_closed_label_accounts_out.append(
                    FiPilotClosedLabelAccountRejection(
                        code="fi_pilot_closed_label_key_error",
                        message=(
                            "pilot process ended on a missing source key before "
                            "the closed label account"
                        ),
                        source_snippet="",
                    )
                )
            if (
                pilot_label_attestation_verifications_out is not None
                and len(pilot_label_attestation_verifications_out)
                == pilot_label_verification_sink_start
            ):
                pilot_label_attestation_verifications_out.append(
                    FiPilotClosedLabelAccountRejection(
                        code="fi_pilot_label_attestation_key_error",
                        message=(
                            "pilot process ended on a missing source key before "
                            "attestation verification"
                        ),
                        source_snippet="",
                    )
                )
            append_pilot_qualification_rejection(
                "fi_pilot_candidate_population_qualification_key_error",
                (
                    "pilot process ended on a missing source key before "
                    "candidate-population qualification"
                ),
            )
            if (
                pilot_authorization_assessment_sink is not None
                and not pilot_authorization_assessment_emitted
            ):
                from lawvm.finland.pilot_authorization_assessment import (
                    FiPilotAuthorizationAssessmentRejected,
                )

                assessment_rejection = FiPilotAuthorizationAssessmentRejected(
                    rejection_code=(
                        "fi_pilot_authorization_assessment_key_error"
                    ),
                    diagnostic=(
                        "pilot process ended on a missing source key before "
                        "authorization assessment"
                    ),
                )
                pilot_authorization_assessment_sink.append(
                    assessment_rejection
                )
                if (
                    pilot_authorization_assessment_output_sink is not None
                    and pilot_authorization_assessment_output_sink
                    is not pilot_authorization_assessment_sink
                ):
                    pilot_authorization_assessment_output_sink.append(
                        assessment_rejection
                    )
                pilot_authorization_assessment_emitted = True
        _replay_print(f"  [{amendment_id}] SKIPPED — not found in zip")
        append_pilot_execution_terminal_if_unowned(
            "pilot process ended on a missing source key before execution verification"
        )
        return _finish_process_amendment(
            state,
            result_builder=result_builder,
            process_findings=process_findings,
            parent_id=parent_id,
            amendment_id=amendment_id,
        )
