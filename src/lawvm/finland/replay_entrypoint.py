"""Typed Finland replay entrypoint.

This module owns the public replay boundary for one Finnish parent statute.
The lower-level stages live in ``replay_pipeline``, ``replay_capture``,
``replay_base_evidence``, ``replay_evidence_projection``,
``replay_fold_projection``, and ``replay_product_assembly``.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace

from typing import Any, Optional, cast

from lawvm.core.ir import LegalOperation
from lawvm.core.phase_result import Finding, OBLIGATION_ROLE
from lawvm.core.replay_contracts import ReplayCheckpoint
from lawvm.core.tree_ops import check_invariants as _check_tree_invariants
from lawvm.core.ir_helpers import (
    irnode_to_text,
    structural_subtree_hash,
    with_structural_subtree_hash_cache,
)
from lawvm.core.payload_realization import drop_materialized_payload_realization_false_positives
from lawvm.finland.amendment_selection import resolve_applicable_amendment_records
from lawvm.finland.apply_replay_authorization import (
    assess_apply_outcome_consistency,
    landed_non_applied_write_dispositions,
)
from lawvm.finland.chapter_seed import seed_missing_chapters as _seed_missing_chapters
from lawvm.finland.consolidated_store import ConsolidatedArtifactSelector
from lawvm.finland.corpus import (
    CorpusStore,
    _get_corpus_store,
    _selected_consolidated_locator_and_provenance_for_statute,
    get_consolidated_oracle_suspect,
)
from lawvm.finland.future_repeal import build_future_repeal_suffix
from lawvm.finland.future_repeal_prescan import _pre_scan_repeal_targets
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.ops import get_replay_profile
from lawvm.finland.payload_realization_audit import attach_payload_gap_apply_dispositions
from lawvm.finland.post_process import post_process_tree
from lawvm.finland.replay_base_evidence import (
    ReplayBaseEvidenceSeedRequest,
    seed_replay_base_evidence_signals,
)
from lawvm.finland.replay_capture import (
    ReplayCaptureRequest,
    ReplayProjectionFailure,
    project_replay_list,
    resolve_replay_capture_sinks,
)
from lawvm.finland.replay_metadata import FiReplayMetadataSink
from lawvm.finland.replay_evidence_projection import (
    ReplayEvidenceProjectionRequest,
    project_replay_evidence,
)
from lawvm.finland.replay_fold_projection import ReplayFoldProjectionRequest, project_replay_fold
from lawvm.finland.tree_invariant_allowances import base_final_provisions_section_labels
from lawvm.finland.replay_notices import (
    replay_print as _replay_print,
    reset_replay_verbose as _reset_replay_verbose,
    set_replay_verbose as _set_replay_verbose,
)
from lawvm.finland.replay_cache_scope import clear_fi_replay_local_caches
from lawvm.finland.source_model import clear_source_model_detached_caches
from lawvm.finland.replay_pipeline import (
    ReplaySignalBuffers,
    build_amendment_selection_source_pathologies,
    build_stop_before_replay_notice,
    execute_replay_plan,
    populate_replay_meta,
    prepare_replay_plan,
)
from lawvm.finland.fi_fi_checkpoints import (
    FiFiReplayTransitionArtifactCollector,
)
from lawvm.finland.metadata import with_separate_commencement_witness_batch_scope
from lawvm.finland.frontend_compile import with_cited_scope_topology_cache
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.finland.replay_product_assembly import (
    ReplayProductAssemblyRequest,
    assemble_replay_products,
)
from lawvm.finland.pilot_timeline_pit_inclusion import (
    FiPilotReplayEntrypointInclusionRejectionCode,
    FiPilotReplayEntrypointInclusionRejected,
    FiPilotTimelinePitInclusionVerified as _FiPilotTimelinePitInclusionVerified,
    reject_fi_pilot_replay_entrypoint_inclusion,
    verify_fi_pilot_replay_entrypoint_inclusion,
    verify_fi_pilot_timeline_pit_inclusion as _verify_fi_pilot_timeline_pit_inclusion,
)
from lawvm.finland.pilot_text_occurrence import (
    FI_PILOT_AMENDING_WORK_ID,
    FI_PILOT_TARGET_WORK_ID,
)
from lawvm.finland.replay_products import (
    aggregate_canonical_op_stage,
    aggregate_structural_stage,
    FiSourceCompilationProduct,
)
from lawvm.finland.fi_creation_population import (
    FiCreationApplyObservation,
    build_fi_creation_population_account,
    project_fi_creation_c1_observations,
)
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks, resolve_replay_xml_request
from lawvm.finland.statute import (
    FiReplayRunSubject,
    OracleSelectorInfo,
    ReplayResult,
    build_fi_replay_run_account,
)

logger = logging.getLogger(__name__)


def _record_replay_projection(
    failures: list[ReplayProjectionFailure],
    destination: list[Any],
    values: Sequence[object],
    *,
    destination_name: str,
) -> None:
    """Copy a terminal projection without masking the replay result."""

    failure = project_replay_list(
        destination,
        values,
        destination_name=destination_name,
    )
    if failure is not None:
        failures.append(failure)

FiPilotTimelinePitInclusionVerified = _FiPilotTimelinePitInclusionVerified
verify_fi_pilot_timeline_pit_inclusion = (
    _verify_fi_pilot_timeline_pit_inclusion
)


@with_separate_commencement_witness_batch_scope
@with_cited_scope_topology_cache
@with_structural_subtree_hash_cache
def replay_xml(
    *,
    request: ReplayXmlRequest,
    sinks: ReplayXmlSinks | None = None,
) -> ReplayResult:
    """Replay all applicable amendments for one parent statute.

    ``mode`` controls the meaning of "applicable":

    - ``official_consolidation`` tries to reproduce the selected Finlex
      consolidated XML artifact for benchmarking.
    - ``legal_pit`` applies a point-in-time rule based on legal effective dates.

    The return value is a ``ReplayResult`` whose products include the replay
    fold state and the materialized point-in-time state.
    """

    replay_call = resolve_replay_xml_request(request=request, sinks=sinks)
    requested_parent_id = replay_call.parent_id
    mode = replay_call.mode
    compiled_ops_out = replay_call.compiled_ops_out
    replay_meta_out = replay_call.replay_meta_out
    # The caller-backed metadata map is a terminal projection.  All replay
    # writers below use this private snapshot and it is copied only after the
    # immutable ReplayResult has been assembled.
    replay_meta_capture = (
        FiReplayMetadataSink.wrap({}) if replay_meta_out is not None else None
    )
    lo_ops_out = replay_call.lo_ops_out
    stop_before = replay_call.stop_before
    failed_ops_out = replay_call.failed_ops_out
    strict_profile = replay_call.strict_profile
    corpus = replay_call.corpus or _get_corpus_store()
    quiet = replay_call.quiet
    build_full_products = replay_call.build_full_products
    include_attachment_supplements = replay_call.include_attachment_supplements
    checkpoint_callback = replay_call.checkpoint_callback
    as_of = replay_call.as_of
    strict_johto_temporal = replay_call.strict_johto_temporal
    oracle_selector = replay_call.oracle_selector
    expression_lane = replay_call.expression_lane
    capture_policy = replay_call.capture_policy
    capture_source_group_bindings = capture_policy.source_group_bindings
    capture_ordinary_candidate_dossiers = (
        capture_policy.ordinary_candidate_dossiers
    )
    capture_fi_s2_member_accounts = capture_policy.fi_s2_member_accounts
    capture_fi_r4b_selection_accounts = (
        capture_policy.fi_r4b_selection_accounts
    )
    capture_fi_creation_population = capture_policy.fi_creation_population
    ordinary_candidate_dossiers_out = (
        replay_call.ordinary_candidate_dossiers_out
    )
    fi_s2_member_accounts_out = replay_call.fi_s2_member_accounts_out
    fi_s2_group_apply_accounts_out = replay_call.fi_s2_group_apply_accounts_out
    ordinary_operation_account_results_out = (
        replay_call.ordinary_operation_account_results_out
    )
    fi_creation_observations_out = replay_call.fi_creation_observations_out
    fi_creation_population_accounts_out = (
        replay_call.fi_creation_population_accounts_out
    )
    fi_creation_c1_projections_out = (
        replay_call.fi_creation_c1_projections_out
    )
    pilot_inclusions_out = replay_call.pilot_timeline_pit_inclusions_out
    pilot_inclusions_capture = [] if pilot_inclusions_out is not None else None
    transition_artifacts_out = replay_call.fi_transition_artifacts_out
    transition_artifact_residuals_out = (
        replay_call.fi_transition_artifact_residuals_out
    )
    transition_artifacts_capture = (
        [] if transition_artifacts_out is not None else None
    )
    transition_artifact_residuals_capture = (
        [] if transition_artifact_residuals_out is not None else None
    )
    fi_r4b_selection_accounts_capture = (
        []
        if (
            capture_fi_r4b_selection_accounts
            and replay_call.fi_r4b_selection_accounts_out is not None
        )
        else None
    )
    fi_s2_group_apply_accounts_capture = (
        []
        if (
            capture_fi_s2_member_accounts
            and replay_call.fi_s2_group_apply_accounts_out is not None
        )
        else None
    )
    ordinary_operation_accounts_capture = (
        []
        if (
            capture_ordinary_candidate_dossiers
            and replay_call.ordinary_operation_account_results_out is not None
        )
        else None
    )
    fi_creation_population_accounts_capture = (
        []
        if (
            capture_fi_creation_population
            and replay_call.fi_creation_population_accounts_out is not None
        )
        else None
    )
    fi_creation_c1_projections_capture = (
        []
        if capture_fi_creation_population and fi_creation_c1_projections_out is not None
        else None
    )
    pilot_inputs = replay_call.pilot_evidence_inputs
    if pilot_inputs is not None and pilot_inclusions_out is None:
        raise TypeError(
            "FI pilot replay evidence inputs require the typed inclusion "
            "terminal sink"
        )

    verbose_token = _set_replay_verbose(not quiet)
    ordinary_candidate_dossiers_exported = False
    fi_s2_member_accounts_exported = False
    fi_s2_group_apply_accounts_exported = False
    ordinary_operation_accounts_exported = False
    replay_result_exported = False
    projection_failures: list[ReplayProjectionFailure] = []
    signals = ReplaySignalBuffers.empty()
    checkpoint_capture: list[ReplayCheckpoint] | None = (
        [] if checkpoint_callback is not None else None
    )
    # Resolve the capture policy before any preparation can fail.  The sink
    # object owns private run-local buffers; caller destinations are exported
    # only at the terminal boundary below (or as typed partial evidence on an
    # exceptional run).
    capture_sinks = resolve_replay_capture_sinks(
        ReplayCaptureRequest(
            compiled_ops_out=compiled_ops_out,
            lo_ops_out=lo_ops_out,
            failed_ops_out=failed_ops_out,
            build_full_products=build_full_products,
        )
    )
    fi_creation_observation_capture: list[FiCreationApplyObservation] | None = None
    try:
        from lawvm.finland.corrigendum import extract_inline_corrections as _extract_inline_corr
        from lawvm.finland.process_pipeline import process_muutoslaki

        profile = get_replay_profile(mode)
        plan = prepare_replay_plan(
            requested_parent_id,
            mode=mode,
            strict_profile=strict_profile,
            corpus=corpus,
            stop_before=stop_before,
            label_postprocessor=_fi_label_postprocessor,
            get_replay_profile=get_replay_profile,
            resolve_applicable_amendment_records=(
                lambda resolved_parent_id, resolved_mode, corpus=None, residuals_out=None, apply_source_corrections=True: resolve_applicable_amendment_records(
                    resolved_parent_id,
                    resolved_mode,
                    corpus=corpus,
                    selector=oracle_selector,
                    residuals_out=residuals_out,
                    apply_source_corrections=apply_source_corrections,
                )
            ),
            get_consolidated_oracle_suspect=(
                lambda resolved_parent_id, corpus=None, *, lang="fi", effective_date_language=None: get_consolidated_oracle_suspect(
                    resolved_parent_id,
                    corpus=corpus,
                    selector=oracle_selector,
                    lang=lang,
                    effective_date_language=effective_date_language,
                )
            ),
            extract_inline_corrections=_extract_inline_corr,
            include_attachment_supplements=include_attachment_supplements,
            expression_lane=expression_lane,
        )
        # ``prepare_replay_plan`` is the single FI work-id normalization
        # boundary. Every semantic/evidence consumer after that waist uses its
        # canonical engine identity, never the caller's surface alias.
        parent_id = plan.parent_id
        transition_provider = replay_call.fi_transition_account_root_provider
        transition_residuals_out = transition_artifact_residuals_out
        transition_outputs_requested = (
            transition_artifacts_out is not None
            or transition_residuals_out is not None
        )
        if transition_provider is None and transition_outputs_requested:
            raise TypeError(
                "FI transition artifact sinks require the complete typed "
                "fi_transition_account_root_provider"
            )
        if transition_provider is not None and (
            transition_artifacts_out is None
            or transition_residuals_out is None
        ):
            raise TypeError(
                "FI transition artifact provider requires both typed artifact "
                "and residual sinks"
            )
        effective_checkpoint_callback = checkpoint_callback
        if transition_provider is not None:
            assert transition_artifacts_out is not None
            assert transition_residuals_out is not None
            assert transition_artifacts_capture is not None
            assert transition_artifact_residuals_capture is not None
            transition_collector = FiFiReplayTransitionArtifactCollector(
                parent_id=parent_id,
                initial_replay_state_root=structural_subtree_hash(
                    plan.initial_state.ir
                ),
                account_root_provider=transition_provider,
                artifacts_out=transition_artifacts_capture,
                residuals_out=transition_artifact_residuals_capture,
            )

            def observe_checkpoint_with_transition_artifact(
                checkpoint: ReplayCheckpoint,
            ) -> None:
                transition_collector(checkpoint)
                if checkpoint_capture is not None:
                    checkpoint_capture.append(checkpoint)

            effective_checkpoint_callback = (
                observe_checkpoint_with_transition_artifact
            )
        elif checkpoint_callback is not None:

            def capture_checkpoint(checkpoint: ReplayCheckpoint) -> None:
                if checkpoint_capture is None:
                    raise RuntimeError(
                        "checkpoint capture was not initialized for the "
                        "requested replay observer"
                    )
                checkpoint_capture.append(checkpoint)

            effective_checkpoint_callback = capture_checkpoint
        fi_creation_population_requested = (
            capture_fi_creation_population
        )
        fi_creation_observation_capture = (
            [] if fi_creation_population_requested else None
        )
        fi_creation_canonical_member_capture = (
            [] if fi_creation_population_requested else None
        )
        # All signal streams are private run-local buffers.  The older
        # ``from_legacy_sinks`` adapter remains for direct execute_replay_plan
        # tests and lower-level callers, but the public entrypoint never lets a
        # caller-owned list participate in folding, accounting, or checkpoint
        # identity.
        signals = ReplaySignalBuffers.empty()
        signals.fi_creation_capture_enabled = fi_creation_population_requested
        if fi_creation_observation_capture is not None:
            signals.fi_creation_observations = fi_creation_observation_capture
        if fi_creation_canonical_member_capture is not None:
            signals.fi_creation_canonical_members = (
                fi_creation_canonical_member_capture
            )
        seed_replay_base_evidence_signals(
            ReplayBaseEvidenceSeedRequest(parent_id=parent_id, ctx=plan.ctx),
            signals=signals,
        )
        signals.source_pathologies.extend(
            build_amendment_selection_source_pathologies(
                plan.amendment_selection_residuals,
                parent_id=parent_id,
            )
        )
        _replay_print(f"Master {parent_id} rehydrated. Title: {plan.ctx.title}")
        stop_before_notice = build_stop_before_replay_notice(stop_before, plan.amendment_records)
        if stop_before_notice is not None:
            _replay_print(stop_before_notice.message)
        populate_replay_meta(plan, replay_meta_capture)
        if mode == "legal_pit" and plan.oracle_suspect:
            _replay_print(f"WARNING oracle suspect: {plan.oracle_suspect}")
        logger.debug(
            "Replay mode=%s cutoff=%s version=%s",
            mode,
            plan.cutoff_date.isoformat() if plan.cutoff_date else "-",
            plan.oracle_version_amendment_id or "-",
        )
        _replay_print(f"Applying {len(plan.amendment_ids)} muutoslait...")
        pilot_execution_inputs = (
            pilot_inputs
            if (
                plan.parent_id == FI_PILOT_TARGET_WORK_ID
                and mode == "legal_pit"
                and build_full_products
                and FI_PILOT_AMENDING_WORK_ID in plan.amendment_ids
            )
            else None
        )

        replay_fold_state = execute_replay_plan(
            plan,
            corpus=corpus,
            process_muutoslaki=process_muutoslaki,
            seed_missing_chapters=_seed_missing_chapters,
            pre_scan_repeal_targets=_pre_scan_repeal_targets,
            future_repeals_for_index=build_future_repeal_suffix,
            post_process_tree=post_process_tree,
            check_tree_invariants=_check_tree_invariants,
            compiled_ops_out=capture_sinks.compiled_ops,
            lo_ops_out=capture_sinks.legal_operations,
            failed_ops_out=capture_sinks.failed_ops,
            strict_profile=strict_profile,
            logger=logger,
            checkpoint_callback=effective_checkpoint_callback,
            signal_buffers=signals,
            pilot_evidence_inputs=pilot_execution_inputs,
            capture_source_group_bindings=(
                capture_source_group_bindings
            ),
            capture_ordinary_candidate_dossiers=(
                capture_ordinary_candidate_dossiers
            ),
            capture_fi_s2_member_accounts=(
                capture_fi_s2_member_accounts
            ),
            ordinary_apply_subject_crosswalk_rejections_out=(
                signals.ordinary_apply_subject_crosswalk_rejections
            ),
            promotion_apply_terminal_residuals_out=(
                signals.promotion_apply_terminal_residuals
            ),
        )
        base_final_provisions_labels = base_final_provisions_section_labels(
            plan.ctx.base_ir
        )
        replay_fold_state = project_replay_fold(
            ReplayFoldProjectionRequest(
                state=replay_fold_state,
                parent_id=parent_id,
                replay_findings=signals.findings,
                replay_meta_out=replay_meta_capture,
                replay_print=_replay_print,
                base_final_provisions_labels=base_final_provisions_labels,
            )
        )
        products = assemble_replay_products(
            ReplayProductAssemblyRequest(
                parent_id=parent_id,
                mode=mode,
                as_of=as_of,
                profile=profile,
                plan=plan,
                corpus=corpus,
                oracle_selector=oracle_selector,
                replay_fold_state=replay_fold_state,
                capture_sinks=capture_sinks,
                signals=signals,
                build_full_products=build_full_products,
                strict_johto_temporal=strict_johto_temporal,
                replay_meta_out=replay_meta_capture,
                replay_print=_replay_print,
                debug_enabled=logger.isEnabledFor(logging.DEBUG),
                debug_log=logger.debug,
                quiet=quiet,
            )
        )
        # Evidence projection is the final replay-stage accounting seam. Product
        # assembly can emit typed timeline, lifecycle-authorization, and product
        # invariant findings, so projecting earlier would omit those final
        # dispositions from the monotone dossier.
        project_replay_evidence(
            ReplayEvidenceProjectionRequest(
                parent_id=parent_id,
                replay_findings=signals.findings,
                source_pathologies=signals.source_pathologies,
                elaboration_observations=signals.elaboration_observations,
                sparse_slot_bindings=signals.sparse_slot_bindings,
                sparse_leftovers=signals.sparse_leftovers,
                regex_recognition_coverages=signals.regex_recognition_coverages,
                commencement_expiry_overrides=signals.commencement_expiry_overrides,
                write_audits=signals.write_audits,
                mutation_events=signals.mutation_events,
                restructure_plans=signals.restructure_plans,
                source_pathologies_out=None,
                replay_meta_out=replay_meta_capture,
                strict_profile=strict_profile,
                replay_print=_replay_print,
                mutation_invariant_reports=signals.mutation_invariant_reports,
            )
        )
        findings = drop_materialized_payload_realization_false_positives(
            tuple(signals.findings),
            materialized_text=irnode_to_text(products.materialized_state.ir),
        )
        findings = attach_payload_gap_apply_dispositions(
            findings,
            materialized_as_of=(
                products.materialization_spec.as_of
                if products.materialization_spec is not None
                else ""
            ),
        )
        from lawvm.finland.selected_family_predecessor_deletion import (
            refuse_selected_family_apply_outcome_consistency,
            refuse_selected_family_certificate_clean_claim,
            refuse_selected_family_compile_timelines_permit,
            refuse_selected_family_replay_pit_release,
            refuse_selected_family_materialize_pit_permit,
            refuse_selected_family_cnf_replay_dossier,
            refuse_selected_family_source_history_qualification,
            refuse_selected_family_source_compilation,
            refuse_selected_family_cnf_owner_frontier,
            refuse_selected_family_source_read_results,
            refuse_selected_family_write_receipts,
            refuse_selected_family_oracle_selector_info,
            refuse_selected_family_identity_ledger,
            refuse_selected_family_temporal_events,
            refuse_selected_family_amendment_temporal_authority,
            refuse_selected_family_fixed_entry_into_force_authority,
            refuse_selected_family_excluded_target_state_commencement,
            refuse_selected_family_source_bundle_admission,
            refuse_selected_family_cross_source_commencement_trigger,
            refuse_selected_family_activation_rule,
            refuse_selected_family_temporal_postprocessing,
            refuse_selected_family_effect_lifecycle_override,
            refuse_selected_family_cross_act_commencement,
            refuse_selected_family_fold_timeline_authority_residuals,
            refuse_selected_family_serving_write_withheld,
            refuse_selected_family_cutover_completeness,
            refuse_selected_family_source_effects,
            refuse_selected_family_amendment_transaction_rollback,
            refuse_selected_family_fold_timeline_authority_audit,
            refuse_selected_family_statute_graph,
            refuse_selected_family_post_pit_projections,
            refuse_selected_family_unproved_roots,
            refuse_selected_family_compile_phase_result,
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
            refuse_selected_family_section_expiry_override,
            refuse_selected_family_primary_timeline_ownership,
            refuse_selected_family_source_anchor,
            refuse_selected_family_amendment_op_id_account,
            refuse_selected_family_replay_result,
            refuse_selected_family_replay_run_account,
            refuse_selected_family_retained_route,
            refuse_selected_family_stage_result,
            refuse_selected_family_transition_account_totality,
        )

        refuse_selected_family_replay_pit_release(
            findings=findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )

        # StageResult endgame WAIST #7: assess the per-replay apply-outcome
        # CONSISTENCY over every landed write (authority containment S0: EVIDENCE,
        # never authority). Carried on ReplayProducts so the per-replay clean-claim
        # the dry-run certificate branches on is type-carried, not convention-
        # bridged. CONSISTENT iff a write was observed AND every landed receipt's
        # boundary is explained AND no apply-boundary touch-outside-target
        # violation finding fired; a zero-write replay is NO_WRITE_OBSERVED (not
        # trivially clean). It can never authorize a strict consolidated-law write.
        #
        # SINGLE-SOURCED from the POST-filter ``findings`` — the SAME findings set
        # carried on ``ReplayResult`` and re-derived by the certificate fallback
        # (``_fi_apply_outcome_consistency``). Assessing from ``signals.findings``
        # (pre-filter) would let the carried evidence diverge from the fallback
        # whenever ``drop_materialized_payload_realization_false_positives`` dropped
        # a finding, so the carrier↔fallback agreement would hold only by accident.
        products.apply_outcome_consistency = assess_apply_outcome_consistency(
            write_receipts=signals.write_receipts,
            findings=findings,
            # P2-S0-02: a landed non-APPLIED write is structurally NOT CONSISTENT
            # from its disposition alone. Sourced from the SAME post-filter ledger
            # the certificate re-derivation reads, so carrier↔rederivation stay
            # byte-identical (0-delta on the green corpus, where every landed write
            # is APPLIED so this is the vacuous empty tuple).
            landed_write_dispositions=landed_non_applied_write_dispositions(findings),
        )
        refuse_selected_family_apply_outcome_consistency(
            consistency=products.apply_outcome_consistency,
            findings=findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )

        # StageResult endgame WAIST #3: aggregate the per-op structural
        # write-footprint accounts over every landed WriteReceipt of this replay
        # (the same receipts that feed ``apply_outcome_consistency``). Carried on
        # ReplayProducts so the certificate dossier routes the structural stage
        # into a per-stage account subroot instead of re-deriving it. The
        # aggregate is a pure fold over the landed receipts: union footprint
        # coverage (all owned) + the union of any blocking unexplained-divergence
        # residuals (EMPTY on the green corpus, where every container write
        # explains its boundary). The structural value is the replay's
        # materialized IR tree (always present, even when the materialization
        # stage account itself is not built on the plain path).
        products.structural_stage = aggregate_structural_stage(
            materialized_ir=products.materialized_state.ir,
            write_receipts=tuple(signals.write_receipts),
        )

        # StageResult endgame WAIST #6: aggregate the per-amendment canonical-op
        # compile accounts over every amendment of this replay. Each
        # ``compile_amendment_ops`` already builds one canonical-op ``StageResult``
        # and APPENDS it to replay's private ``signals.canonical_op_stages``
        # buffer (threaded through the process sinks).
        # The aggregate is a pure fold over those per-amendment accounts (union
        # candidate-op coverage partition + the union of the per-amendment compile
        # declines). Carried on ReplayProducts so the certificate dossier routes
        # the canonical-op stage into a per-stage account subroot instead of
        # re-deriving it from the stage-tagless union findings. FAITHFUL: the
        # carried accounts ARE the producer's own stages, not a reconstruction.
        # The decline VERDICT stays on the existing #6 single-channel.
        products.canonical_op_stage = aggregate_canonical_op_stage(
            tuple(signals.canonical_op_stages),
        )
        refuse_selected_family_stage_result(
            stages=(
                products.structural_stage,
                products.canonical_op_stage,
                products.materialization_stage,
            ),
            findings=findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )

        source_compilation = FiSourceCompilationProduct(
            stages=tuple(signals.source_compilation_stages),
        )
        source_read_results = tuple(signals.source_read_results)
        result = ReplayResult(
            ctx=plan.ctx,
            products=products,
            source_compilation=source_compilation,
            source_read_results=source_read_results,
            run_account=build_fi_replay_run_account(
                subject=FiReplayRunSubject(
                    parent_id=requested_parent_id,
                    replay_mode=mode,
                    as_of=as_of,
                    stop_before=stop_before,
                    build_full_products=build_full_products,
                ),
                source_read_results=source_read_results,
                source_compilation=source_compilation,
                products=products,
                findings=findings,
                strict_profile=strict_profile,
            ),
            base_expression_source_pair=plan.base_expression_source_pair,
            base_expression_payload_source_ir=(
                plan.base_expression_payload_source_ir
            ),
            findings=findings,
            oracle_selector_info=_oracle_selector_info(
                corpus=corpus,
                parent_id=parent_id,
                oracle_selector=oracle_selector,
            ),
            write_receipts=tuple(signals.write_receipts),
        )
        checkpoint_observer_findings: list[Finding] = []
        if checkpoint_callback is not None:
            for checkpoint in tuple(checkpoint_capture or ()):
                try:
                    checkpoint_callback(checkpoint)
                except Exception as exc:
                    checkpoint_observer_findings.append(
                        Finding(
                            kind="UNEXPECTED_PHASE_FAILURE",
                            role=OBLIGATION_ROLE,
                            stage="replay_checkpoint_observer",
                            blocking=True,
                            source_statute=parent_id,
                            detail={
                                "rule_id": "fi.replay.checkpoint_observer.v1",
                                "failure_boundary": "post_result_checkpoint_observer",
                                "exception_type": type(exc).__name__,
                                "exception_message": str(exc)[:400],
                                "amendment_id": checkpoint.amendment_id,
                                "step_index": checkpoint.step_index,
                            },
                        )
                    )
        if checkpoint_observer_findings:
            result = replace(
                result,
                findings=(*result.findings, *checkpoint_observer_findings),
            )
        if fi_r4b_selection_accounts_capture is not None:
            # Build only after the complete replay result exists.  The R4b
            # adapter is an evidence-plane projection over owned timelines and
            # temporal events; it is never fed back into the fold or selector.
            from lawvm.finland.selection_dossier import (
                build_fi_2026_87_relative_selection_account,
            )

            fi_r4b_selection_accounts_capture.append(
                build_fi_2026_87_relative_selection_account(result)
            )
        if pilot_inclusions_capture is not None:
            if pilot_inputs is None:
                pilot_terminal = reject_fi_pilot_replay_entrypoint_inclusion(
                    code=(
                        FiPilotReplayEntrypointInclusionRejectionCode
                        .INPUTS_MISSING
                    ),
                    diagnostic=(
                        "FI pilot replay inclusion was requested without the "
                        "caller-owned evidence inputs"
                    ),
                    parent_id=parent_id,
                )
            else:
                pilot_terminal = verify_fi_pilot_replay_entrypoint_inclusion(
                    parent_id=plan.parent_id,
                    replay_mode=mode,
                    build_full_products=build_full_products,
                    amendment_ids=tuple(plan.amendment_ids),
                    execution_terminals=tuple(
                        signals.pilot_local_transition_commits
                    ),
                    publications=tuple(
                        signals.pilot_main_fold_publications
                    ),
                    operations=cast(
                        tuple[LegalOperation, ...],
                        tuple(capture_sinks.legal_operations or ()),
                    ),
                    products=products,
                )
            pilot_inclusions_capture.append(pilot_terminal)
            if (
                type(pilot_terminal)
                is FiPilotReplayEntrypointInclusionRejected
                and pilot_terminal.code
                in {
                    FiPilotReplayEntrypointInclusionRejectionCode
                    .EXECUTION_TERMINAL_NOT_UNIQUE,
                }
            ):
                raise RuntimeError(
                    "FI pilot replay execution rejected after emitting its "
                    f"typed terminal: {pilot_terminal.code.value}"
                )
        if fi_s2_group_apply_accounts_capture is not None:
            from lawvm.finland.fi_s2_member_account import (
                build_fi_s2_group_apply_account,
            )

            fi_s2_group_apply_accounts_capture.extend(
                build_fi_s2_group_apply_account(
                    account,
                    tuple(signals.promotion_apply_occurrences),
                )
                for account in signals.fi_s2_member_accounts
            )
        if ordinary_operation_accounts_capture is not None:
            from lawvm.finland.ordinary_candidate_population import (
                FiOrdinaryCandidateDossier,
                FiOrdinaryCandidateDossierRejection,
            )
            from lawvm.finland.ordinary_operation_account import (
                FI_ORDINARY_OPERATION_ACCOUNT_RULE_ID,
                FiOrdinaryOperationBatchRejected,
                FiOrdinaryOperationBatchRejectionCode,
                build_fi_ordinary_operation_batch_account,
            )

            valid_dossiers = tuple(
                dossier
                for dossier in signals.ordinary_candidate_dossiers
                if type(dossier) is FiOrdinaryCandidateDossier
            )
            if valid_dossiers:
                for dossier in valid_dossiers:
                    ordinary_operation_accounts_capture.append(
                        build_fi_ordinary_operation_batch_account(
                            dossier=dossier,
                            occurrences=tuple(signals.promotion_apply_occurrences),
                            crosswalk_rejections=tuple(
                                signals.ordinary_apply_subject_crosswalk_rejections
                            ),
                            terminal_residuals=tuple(
                                signals.promotion_apply_terminal_residuals
                            ),
                        )
                    )
            elif signals.ordinary_candidate_dossiers:
                rejection = signals.ordinary_candidate_dossiers[0]
                if type(rejection) is FiOrdinaryCandidateDossierRejection:
                    ordinary_operation_accounts_capture.append(
                        FiOrdinaryOperationBatchRejected(
                            dossier_id=rejection.amendment_id,
                            code=FiOrdinaryOperationBatchRejectionCode.DOSSIER_INVALID,
                            detail=(
                                f"{FI_ORDINARY_OPERATION_ACCOUNT_RULE_ID}: "
                                f"A3 dossier terminal {rejection.code}"
                            ),
                        )
                    )
                else:
                    raise TypeError(
                        "ordinary candidate dossier sink contains an unknown terminal"
                    )
            else:
                ordinary_operation_accounts_capture.append(
                    FiOrdinaryOperationBatchRejected(
                        dossier_id=requested_parent_id,
                        code=FiOrdinaryOperationBatchRejectionCode.DOSSIER_INVALID,
                        detail=(
                            f"{FI_ORDINARY_OPERATION_ACCOUNT_RULE_ID}: "
                            "no A3 dossier terminal was emitted"
                        ),
                    )
                )
            ordinary_operation_accounts_exported = True
        if (
            fi_creation_population_accounts_capture is not None
            or fi_creation_c1_projections_capture is not None
        ):
            canonical_members = signals.fi_creation_canonical_members
            if canonical_members is None:
                raise RuntimeError(
                    "FI-C0B canonical operation capture was unavailable at the "
                    "population-account boundary"
                )
            account = build_fi_creation_population_account(
                tuple(canonical_members),
                tuple(signals.fi_creation_observations),
                source_population_complete=True,
            )
            if fi_creation_population_accounts_capture is not None:
                fi_creation_population_accounts_capture.append(account)
            if fi_creation_c1_projections_capture is not None:
                fi_creation_c1_projections_capture.extend(
                    project_fi_creation_c1_observations(account)
                )

        # Terminal projection boundary (SINK-1A): every caller-owned
        # destination is written only after ``result`` has been fully
        # assembled and all replay/evidence consumers have run.  These copies
        # are deliberately boring projections; none is read by the fold,
        # planner, materializer, or identity/account roots.
        projection_failures.extend(capture_sinks.export_legacy_destinations())
        if replay_meta_out is not None and replay_meta_capture is not None:
            try:
                replay_meta_out.clear()
                for key in replay_meta_capture.legacy_mapping:
                    replay_meta_out[key] = replay_meta_capture.legacy_mapping[key]
            except Exception as exc:
                projection_failures.append(
                    ReplayProjectionFailure(
                        destination="replay_meta_out",
                        exception_type=type(exc).__name__,
                        exception_message=str(exc)[:400],
                        attempted_count=len(replay_meta_capture.legacy_mapping),
                    )
                )
        if replay_call.temporal_events_out is not None:
            _record_replay_projection(
                projection_failures,
                replay_call.temporal_events_out,
                signals.temporal_events,
                destination_name="temporal_events_out",
            )
        if replay_call.source_pathologies_out is not None:
            _record_replay_projection(
                projection_failures,
                replay_call.source_pathologies_out,
                signals.source_pathologies,
                destination_name="source_pathologies_out",
            )
        if replay_call.mutation_events_out is not None:
            _record_replay_projection(
                projection_failures,
                replay_call.mutation_events_out,
                signals.mutation_events,
                destination_name="mutation_events_out",
            )
        if replay_call.migration_ledger is not None:
            _record_replay_projection(
                projection_failures,
                replay_call.migration_ledger,
                signals.migration_events,
                destination_name="migration_ledger",
            )
        if replay_call.restructure_plans_out is not None:
            _record_replay_projection(
                projection_failures,
                replay_call.restructure_plans_out,
                signals.restructure_plans,
                destination_name="restructure_plans_out",
            )
        if replay_call.observations_out is not None:
            _record_replay_projection(
                projection_failures,
                replay_call.observations_out,
                signals.elaboration_observations,
                destination_name="observations_out",
            )
        if replay_call.findings_out is not None:
            _record_replay_projection(
                projection_failures,
                replay_call.findings_out,
                result.findings,
                destination_name="findings_out",
            )
        if replay_call.checkpoint_findings_out is not None:
            _record_replay_projection(
                projection_failures,
                replay_call.checkpoint_findings_out,
                signals.findings,
                destination_name="checkpoint_findings_out",
            )
        if replay_call.write_audits_out is not None:
            _record_replay_projection(
                projection_failures,
                replay_call.write_audits_out,
                signals.write_audits,
                destination_name="write_audits_out",
            )
        if replay_call.write_receipts_out is not None:
            _record_replay_projection(
                projection_failures,
                replay_call.write_receipts_out,
                signals.write_receipts,
                destination_name="write_receipts_out",
            )
        if (
            capture_source_group_bindings
            and replay_call.source_group_binding_results_out is not None
        ):
            _record_replay_projection(
                projection_failures,
                replay_call.source_group_binding_results_out,
                signals.source_group_binding_results,
                destination_name="source_group_binding_results_out",
            )
        if (
            capture_ordinary_candidate_dossiers
            and replay_call.ordinary_candidate_dossiers_out is not None
        ):
            _record_replay_projection(
                projection_failures,
                replay_call.ordinary_candidate_dossiers_out,
                signals.ordinary_candidate_dossiers,
                destination_name="ordinary_candidate_dossiers_out",
            )
            ordinary_candidate_dossiers_exported = True
        if (
            capture_fi_s2_member_accounts
            and replay_call.fi_s2_member_accounts_out is not None
        ):
            _record_replay_projection(
                projection_failures,
                replay_call.fi_s2_member_accounts_out,
                signals.fi_s2_member_accounts,
                destination_name="fi_s2_member_accounts_out",
            )
            fi_s2_member_accounts_exported = True
        if fi_s2_group_apply_accounts_capture is not None:
            assert replay_call.fi_s2_group_apply_accounts_out is not None
            _record_replay_projection(
                projection_failures,
                replay_call.fi_s2_group_apply_accounts_out,
                fi_s2_group_apply_accounts_capture,
                destination_name="fi_s2_group_apply_accounts_out",
            )
            fi_s2_group_apply_accounts_exported = True
        if replay_call.source_witness_projections_out is not None:
            _record_replay_projection(
                projection_failures,
                replay_call.source_witness_projections_out,
                signals.source_witness_projections,
                destination_name="source_witness_projections_out",
            )
        if (
            capture_ordinary_candidate_dossiers
            and replay_call.promotion_apply_occurrences_out is not None
        ):
            _record_replay_projection(
                projection_failures,
                replay_call.promotion_apply_occurrences_out,
                signals.promotion_apply_occurrences,
                destination_name="promotion_apply_occurrences_out",
            )
        if (
            capture_ordinary_candidate_dossiers
            and replay_call.ordinary_apply_subject_crosswalk_rejections_out
            is not None
        ):
            _record_replay_projection(
                projection_failures,
                replay_call.ordinary_apply_subject_crosswalk_rejections_out,
                signals.ordinary_apply_subject_crosswalk_rejections,
                destination_name="ordinary_apply_subject_crosswalk_rejections_out",
            )
        if (
            capture_ordinary_candidate_dossiers
            and replay_call.promotion_apply_terminal_residuals_out is not None
        ):
            _record_replay_projection(
                projection_failures,
                replay_call.promotion_apply_terminal_residuals_out,
                signals.promotion_apply_terminal_residuals,
                destination_name="promotion_apply_terminal_residuals_out",
            )
        if (
            capture_fi_r4b_selection_accounts
            and replay_call.fi_r4b_selection_accounts_out is not None
        ):
            assert fi_r4b_selection_accounts_capture is not None
            _record_replay_projection(
                projection_failures,
                replay_call.fi_r4b_selection_accounts_out,
                fi_r4b_selection_accounts_capture,
                destination_name="fi_r4b_selection_accounts_out",
            )
        if ordinary_operation_accounts_capture is not None:
            assert replay_call.ordinary_operation_account_results_out is not None
            _record_replay_projection(
                projection_failures,
                replay_call.ordinary_operation_account_results_out,
                ordinary_operation_accounts_capture,
                destination_name="ordinary_operation_account_results_out",
            )
            ordinary_operation_accounts_exported = True
        if fi_creation_observation_capture is not None:
            if fi_creation_observations_out is not None:
                _record_replay_projection(
                    projection_failures,
                    fi_creation_observations_out,
                    fi_creation_observation_capture,
                    destination_name="fi_creation_observations_out",
                )
        if fi_creation_population_accounts_capture is not None:
            assert fi_creation_population_accounts_out is not None
            _record_replay_projection(
                projection_failures,
                fi_creation_population_accounts_out,
                fi_creation_population_accounts_capture,
                destination_name="fi_creation_population_accounts_out",
            )
        if fi_creation_c1_projections_capture is not None:
            assert fi_creation_c1_projections_out is not None
            _record_replay_projection(
                projection_failures,
                fi_creation_c1_projections_out,
                fi_creation_c1_projections_capture,
                destination_name="fi_creation_c1_projections_out",
            )
        if pilot_inclusions_capture is not None:
            assert pilot_inclusions_out is not None
            _record_replay_projection(
                projection_failures,
                pilot_inclusions_out,
                pilot_inclusions_capture,
                destination_name="pilot_timeline_pit_inclusions_out",
            )
        if transition_artifacts_capture is not None:
            assert transition_artifacts_out is not None
            _record_replay_projection(
                projection_failures,
                transition_artifacts_out,
                transition_artifacts_capture,
                destination_name="fi_transition_artifacts_out",
            )
        if transition_artifact_residuals_capture is not None:
            assert transition_artifact_residuals_out is not None
            _record_replay_projection(
                projection_failures,
                transition_artifact_residuals_out,
                transition_artifact_residuals_capture,
                destination_name="fi_transition_artifact_residuals_out",
            )
        refuse_selected_family_replay_result(
            result=result,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_retained_route(
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
            timelines=result.products.timelines,
        )
        refuse_selected_family_materialize_pit_permit(
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
            materialization_spec=result.products.materialization_spec,
        )
        refuse_selected_family_compile_timelines_permit(
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
            timelines=result.products.timelines,
        )
        refuse_selected_family_certificate_clean_claim(
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
            consistency=result.products.apply_outcome_consistency,
        )
        refuse_selected_family_transition_account_totality(
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
            account=result.run_account,
        )
        refuse_selected_family_replay_run_account(
            account=result.run_account,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_cnf_replay_dossier(
            dossier=result.cnf_replay_dossier,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_source_history_qualification(
            qualification=result.source_history_qualification,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_source_compilation(
            product=result.source_compilation,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        from lawvm.finland.cnf_replay_dossier import (
            replay_result_to_cnf_owner_frontier,
        )

        refuse_selected_family_cnf_owner_frontier(
            frontier=replay_result_to_cnf_owner_frontier(result),
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_source_read_results(
            source_read_results=result.source_read_results,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_write_receipts(
            receipts=result.write_receipts,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_oracle_selector_info(
            info=result.oracle_selector_info,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_identity_ledger(
            ledger=result.identity_ledger,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_temporal_events(
            temporal_events=result.temporal_events,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_amendment_temporal_authority(
            authority=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_fixed_entry_into_force_authority(
            authority=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_excluded_target_state_commencement(
            authority=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_source_bundle_admission(
            admission=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_cross_source_commencement_trigger(
            authority=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_activation_rule(
            authority=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_temporal_postprocessing(
            context=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_effect_lifecycle_override(
            overrides=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_cross_act_commencement(
            carriers=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_fold_timeline_authority_residuals(
            residuals=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_serving_write_withheld(
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_cutover_completeness(
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_source_effects(
            streams=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_amendment_transaction_rollback(
            account=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_fold_timeline_authority_audit(
            audit=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_statute_graph(
            graph=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_post_pit_projections(
            products=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_unproved_roots(
            account=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_compile_phase_result(
            compile_result=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_source_adjudication(
            adjudication=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_replay_metadata_sink(
            sink=replay_meta_capture,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_effect_relations(
            relations=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_expression_source_pair(
            pair=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_expression_payload_source_ir(
            payload_ir=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_absence_admission_context(
            context=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_fi_sv_effect_terminals(
            products=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_materialization_coverage(
            products=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_replay_product_states(
            states=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_migration_events(
            events=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_statute_context(
            context=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_work_identity_binding(
            binding=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_original_body_tree(
            tree=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_serialize_text(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_replay_result_ir(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_attachment_supplements(
            supplements=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_physical_occurrences(
            occurrences=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_source_normalization_facts(
            evidence=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_ingest_metadata(
            metadata=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_projection_rows(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_find_section(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_indexed_snapshot(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_replay_state_indexes(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_replay_result_identity(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_replay_state_lookups(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_materialization_spec(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_find_section_path(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_materialized_timeline_population(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_indexed_lookups(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_replay_result_timelines(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_duplicate_section_labels(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_materialization_stage(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_replay_state_revision(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_structural_canonical_stages(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_apply_outcome_consistency_owner(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_strict_assessment_owner(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_replay_result_findings(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_lookup_caches_and_products(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_replay_state_ir_and_component_accounts(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_run_subject_and_component_coverage(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_run_and_component_status(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_run_component_and_authority_surface(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_execution_authorization_and_neutral(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_authorization_status_and_source_admission(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_authorization_rule_and_admission_status(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_disposition_and_policy_id(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_validator_defaults_and_source_lane(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_detail_and_admission_attestations(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_admission_detail_and_stage_evidence(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_stage_findings_coverage_and_value(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_blocking_residual_and_replay_state(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_chapter_part_and_materialized_state(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_replay_fold_state_accessor(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_replaced_provision_subtree_index(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_apply_runtime_subtree_index(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_apply_runtime_label_and_path_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_group_path_hint_and_identity_ledger(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_placeholder_path_and_structural_aggregate(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_unique_section_path_and_canonical_aggregate(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_snapshot_source_and_identity(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_live_fold_snapshot_and_timeline_safe_ops(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_snapshot_path_tuple_and_label_norm(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_slot_identity_norm_and_child_snapshot_ids(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_snapshot_ownership_classifiers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_snapshot_stamp_and_identity(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_snapshot_lookup_and_index(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_committed_history_snapshot_recognizers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_expired_temporary_snapshot_merge(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_merge_base_and_history(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_base_ir_history(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_timeline_target_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_timeline_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_snapshot_payload_surface(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_destination_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_target_scope_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_scope_kind_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_insert_parent_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_subsection_slot_assignment(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_slot_assignment(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_slot_inputs(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_mixed_sparse(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_row_anchors(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_row_tables(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_province_tables(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_table_row_rewrites(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_ordered_list_rewrites(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_named_row_repeals(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_ordered_list_keys(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_live_elaboration(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_intro_list_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_intro_fold_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_split_target_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_carried_subsection_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_container_pruning_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_frontend_split_rebase_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_sparse_rebase_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_omission_split_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_redundant_item_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_slot_assign_internals(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_item_matched_slot_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_dense_lettered_slot_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_numbered_table_fallback_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_intro_insert_slot_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_remaining_insert_renumber_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_intro_subparagraph_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_flattened_list_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_heading_normalization_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_heading_adjacent_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_flattened_list_collapse_internals(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_append_tail_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_single_item_tail_classifiers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_intro_list_subsection_classifiers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_numbered_paragraph_sequence_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_list_item_sentence_split_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_subsection_label_shift_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_intro_list_ir_classifiers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_text_table_row_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_content_only_table_row_collectors(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_sparse_plain_shell_continuation_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_omission_node_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_completeness_classification_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_payload_normalize_unsupported_payload_helpers(
            product=result,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_section_expiry_override(
            overrides=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_primary_timeline_ownership(
            ownership=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_source_anchor(
            anchor=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        refuse_selected_family_amendment_op_id_account(
            account=None,
            findings=result.findings,
            parent_id=plan.parent_id,
            amendment_ids=plan.amendment_ids,
        )
        replay_result_exported = True
        return result
    finally:
        if not replay_result_exported:
            # A failed run has no immutable ReplayResult to anchor the normal
            # terminal projection.  Preserve the historical typed residual and
            # partial-evidence contract, but still export only the private
            # buffers (never let the destination become a working alias).
            projection_failures.extend(capture_sinks.export_legacy_destinations())
            if replay_call.temporal_events_out is not None:
                _record_replay_projection(
                    projection_failures,
                    replay_call.temporal_events_out,
                    signals.temporal_events,
                    destination_name="temporal_events_out",
                )
            if replay_call.source_pathologies_out is not None:
                _record_replay_projection(
                    projection_failures,
                    replay_call.source_pathologies_out,
                    signals.source_pathologies,
                    destination_name="source_pathologies_out",
                )
            if replay_call.mutation_events_out is not None:
                _record_replay_projection(
                    projection_failures,
                    replay_call.mutation_events_out,
                    signals.mutation_events,
                    destination_name="mutation_events_out",
                )
            if replay_call.migration_ledger is not None:
                _record_replay_projection(
                    projection_failures,
                    replay_call.migration_ledger,
                    signals.migration_events,
                    destination_name="migration_ledger",
                )
            if replay_call.restructure_plans_out is not None:
                _record_replay_projection(
                    projection_failures,
                    replay_call.restructure_plans_out,
                    signals.restructure_plans,
                    destination_name="restructure_plans_out",
                )
            if replay_call.observations_out is not None:
                _record_replay_projection(
                    projection_failures,
                    replay_call.observations_out,
                    signals.elaboration_observations,
                    destination_name="observations_out",
                )
            if replay_call.checkpoint_findings_out is not None:
                _record_replay_projection(
                    projection_failures,
                    replay_call.checkpoint_findings_out,
                    signals.findings,
                    destination_name="checkpoint_findings_out",
                )
            if replay_call.write_audits_out is not None:
                _record_replay_projection(
                    projection_failures,
                    replay_call.write_audits_out,
                    signals.write_audits,
                    destination_name="write_audits_out",
                )
            if replay_call.write_receipts_out is not None:
                _record_replay_projection(
                    projection_failures,
                    replay_call.write_receipts_out,
                    signals.write_receipts,
                    destination_name="write_receipts_out",
                )
            if (
                capture_source_group_bindings
                and replay_call.source_group_binding_results_out is not None
            ):
                _record_replay_projection(
                    projection_failures,
                    replay_call.source_group_binding_results_out,
                    signals.source_group_binding_results,
                    destination_name="source_group_binding_results_out",
                )
            if replay_call.source_witness_projections_out is not None:
                _record_replay_projection(
                    projection_failures,
                    replay_call.source_witness_projections_out,
                    signals.source_witness_projections,
                    destination_name="source_witness_projections_out",
                )
            if (
                capture_ordinary_candidate_dossiers
                and replay_call.promotion_apply_occurrences_out is not None
            ):
                _record_replay_projection(
                    projection_failures,
                    replay_call.promotion_apply_occurrences_out,
                    signals.promotion_apply_occurrences,
                    destination_name="promotion_apply_occurrences_out",
                )
            if (
                capture_ordinary_candidate_dossiers
                and replay_call.ordinary_apply_subject_crosswalk_rejections_out
                is not None
            ):
                _record_replay_projection(
                    projection_failures,
                    replay_call.ordinary_apply_subject_crosswalk_rejections_out,
                    signals.ordinary_apply_subject_crosswalk_rejections,
                    destination_name="ordinary_apply_subject_crosswalk_rejections_out",
                )
            if (
                capture_ordinary_candidate_dossiers
                and replay_call.promotion_apply_terminal_residuals_out
                is not None
            ):
                _record_replay_projection(
                    projection_failures,
                    replay_call.promotion_apply_terminal_residuals_out,
                    signals.promotion_apply_terminal_residuals,
                    destination_name="promotion_apply_terminal_residuals_out",
                )
            if capture_fi_creation_population and fi_creation_observations_out is not None:
                if fi_creation_observation_capture is not None:
                    _record_replay_projection(
                        projection_failures,
                        fi_creation_observations_out,
                        fi_creation_observation_capture,
                        destination_name="fi_creation_observations_out",
                    )
            if pilot_inclusions_out is not None and pilot_inclusions_capture is not None:
                _record_replay_projection(
                    projection_failures,
                    pilot_inclusions_out,
                    pilot_inclusions_capture,
                    destination_name="pilot_timeline_pit_inclusions_out",
                )
            if transition_artifacts_out is not None and transition_artifacts_capture is not None:
                _record_replay_projection(
                    projection_failures,
                    transition_artifacts_out,
                    transition_artifacts_capture,
                    destination_name="fi_transition_artifacts_out",
                )
            if (
                transition_artifact_residuals_out is not None
                and transition_artifact_residuals_capture is not None
            ):
                _record_replay_projection(
                    projection_failures,
                    transition_artifact_residuals_out,
                    transition_artifact_residuals_capture,
                    destination_name="fi_transition_artifact_residuals_out",
                )
        # A requested evidence sink must also observe a typed pre-builder
        # rejection if the process raises after appending it (for example a
        # staged-source identity failure).  This export is evidence-only and
        # does not turn a partial replay into a successful result.
        if (
            capture_ordinary_candidate_dossiers
            and ordinary_candidate_dossiers_out is not None
            and not ordinary_candidate_dossiers_exported
            and signals.ordinary_candidate_dossiers
        ):
            _record_replay_projection(
                projection_failures,
                ordinary_candidate_dossiers_out,
                signals.ordinary_candidate_dossiers,
                destination_name="ordinary_candidate_dossiers_out",
            )
        if (
            capture_fi_s2_member_accounts
            and fi_s2_member_accounts_out is not None
            and not fi_s2_member_accounts_exported
            and signals.fi_s2_member_accounts
        ):
            _record_replay_projection(
                projection_failures,
                fi_s2_member_accounts_out,
                signals.fi_s2_member_accounts,
                destination_name="fi_s2_member_accounts_out",
            )
        if (
            capture_fi_s2_member_accounts
            and fi_s2_group_apply_accounts_out is not None
            and not fi_s2_group_apply_accounts_exported
            and signals.fi_s2_member_accounts
        ):
            from lawvm.finland.fi_s2_member_account import (
                build_fi_s2_group_apply_account,
            )

            _record_replay_projection(
                projection_failures,
                fi_s2_group_apply_accounts_out,
                [
                    build_fi_s2_group_apply_account(
                        account,
                        tuple(signals.promotion_apply_occurrences),
                    )
                    for account in signals.fi_s2_member_accounts
                ],
                destination_name="fi_s2_group_apply_accounts_out",
            )
            fi_s2_group_apply_accounts_exported = True
        if (
            capture_ordinary_candidate_dossiers
            and ordinary_operation_account_results_out is not None
            and not ordinary_operation_accounts_exported
            and signals.ordinary_candidate_dossiers
        ):
            from lawvm.finland.ordinary_candidate_population import (
                FiOrdinaryCandidateDossier,
            )
            from lawvm.finland.ordinary_operation_account import (
                build_fi_ordinary_operation_batch_account,
            )

            for dossier in signals.ordinary_candidate_dossiers:
                if type(dossier) is FiOrdinaryCandidateDossier:
                    _record_replay_projection(
                        projection_failures,
                        ordinary_operation_account_results_out,
                        [
                            build_fi_ordinary_operation_batch_account(
                                dossier=dossier,
                                occurrences=tuple(signals.promotion_apply_occurrences),
                                crosswalk_rejections=tuple(
                                    signals.ordinary_apply_subject_crosswalk_rejections
                                ),
                                terminal_residuals=tuple(
                                    signals.promotion_apply_terminal_residuals
                                ),
                            )
                        ],
                        destination_name="ordinary_operation_account_results_out",
                    )
        # Scope indexes and metadata helpers are replay-local optimizations.
        # Their values can retain an entire immutable IR/source root, so the
        # one-statute replay boundary must release them before a long-running
        # bench worker accepts its next row.  The transparent oracle store has
        # the same lifecycle for its selected PIT locators.
        clear_fi_replay_local_caches()
        clear_source_model_detached_caches()
        if isinstance(corpus, TransparentCorpusStore):
            corpus.clear_replay_caches()
        _reset_replay_verbose(verbose_token)


def _oracle_selector_info(
    *,
    corpus: object,
    parent_id: str,
    oracle_selector: object | None,
) -> OracleSelectorInfo | None:
    if oracle_selector is None:
        return None
    archive = getattr(corpus, "_archive", None)
    if archive is None or not hasattr(archive, "locators"):
        return None
    _locator, provenance = _selected_consolidated_locator_and_provenance_for_statute(
        parent_id,
        cast(Optional[CorpusStore], corpus),
        selector=cast(Optional[ConsolidatedArtifactSelector], oracle_selector),
    )
    if provenance is None:
        return None
    return OracleSelectorInfo(
        selector_mode=provenance.selector_mode,
        chosen_artifact_version=provenance.chosen_version_tag,
        tolerance_applied=provenance.tolerance_applied,
        rejected_candidates=provenance.rejected_version_tags,
    )
