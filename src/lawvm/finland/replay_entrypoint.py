"""Typed Finland replay entrypoint.

This module owns the public replay boundary for one Finnish parent statute.
The lower-level stages live in ``replay_pipeline``, ``replay_capture``,
``replay_base_evidence``, ``replay_evidence_projection``,
``replay_fold_projection``, and ``replay_product_assembly``.
"""

import logging
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Any, cast

from lawvm.core.ir import IRStatute, LegalOperation
from lawvm.core.phase_result import Finding, OBLIGATION_ROLE
from lawvm.core.replay_contracts import ReplayCheckpoint
from lawvm.core.selected_legal_state_cut import (
    CheckedBaseLegalState,
    MaterializationCompleted,
    SelectedLegalStateRequest,
    selected_legal_state_request_root,
)
from lawvm.core.timeline import TimelineCheckedHistoryCompositionRefusal

if TYPE_CHECKING:
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
    )
from lawvm.core.timeline_results import (
    TimelineParentCompositionDisagreement,
    TimelineParentCompositionReceivingInput,
    TimelineInfluenceActivation,
    TimelineInfluenceQuery,
    TimelineInfluenceQueryType,
    classify_timeline_required_effect_influence_account,
)
from lawvm.finland.checked_transition_history_ingress import (
    FinlandParentCompositionReceivingDisagreement,
    FinlandParentSourcePlanSlot,
    FinlandParentSourcePopulation,
    FinlandParentSourceProcessTerminal,
    FinlandParentSourceTerminalKind,
)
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
from lawvm.finland.ordinary_repeal_read import require_checked_repeal
from lawvm.finland.statute_id import engine_statute_id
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
from lawvm.finland.fi_timeline_pit_inclusion import (
    FiReplayEntrypointInclusionRejectionCode,
    FiReplayEntrypointInclusionRejected,
    FiTimelinePitInclusionVerified as _FiTimelinePitInclusionVerified,
    reject_fi_draft_replay_entrypoint_inclusion,
    verify_fi_draft_replay_entrypoint_inclusion,
    verify_fi_draft_timeline_pit_inclusion as _verify_fi_draft_timeline_pit_inclusion,
)
from lawvm.finland.fi_substitutions_occurrence import (
    FI_DRAFT_AMENDING_WORK_ID,
    FI_DRAFT_TARGET_WORK_ID,
)
from lawvm.finland.enactment_genesis.whole_work_original_consumption import CheckedFinlandBaseOrigin
from lawvm.finland.original_enactment_source_completeness.absence import (
    CapturedOriginalAbsenceAssessment,
    CapturedReadCompartmentAssessment,
)
from lawvm.finland.replay_products import (
    _receive_installed_checked_replace_writes,
    aggregate_canonical_op_stage,
    aggregate_structural_stage,
    FiSourceCompilationProduct,
)
from lawvm.finland.process_result_builder import FinlandFixedDatePlanRouteBlocked
from lawvm.finland.fi_creation_population import (
    FiCreationApplyObservation,
    build_fi_creation_population_account,
    project_fi_creation_c1_observations,
)
from lawvm.finland.replay_request import (
    ReplayXmlRequest,
    ReplayXmlSinks,
    dated_whole_work_replay_request,
    resolve_replay_xml_request,
)
from lawvm.finland.statute import (
    FiReplayRunAccount,
    FiReplayRunSubject,
    OracleSelectorInfo,
    ReplayResult,
    StatuteContext,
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

FiTimelinePitInclusionVerified = _FiTimelinePitInclusionVerified
verify_fi_draft_timeline_pit_inclusion = (
    _verify_fi_draft_timeline_pit_inclusion
)


class FinlandParentCompositionReceivingRefusal(ValueError):
    """Retain the original FI disagreement beside the actual Core refusal."""

    __slots__ = ("finland_disagreement", "core_refusal")

    def __init__(
        self,
        *,
        finland_disagreement: FinlandParentCompositionReceivingDisagreement,
        core_refusal: TimelineCheckedHistoryCompositionRefusal,
    ) -> None:
        if type(finland_disagreement) is not FinlandParentCompositionReceivingDisagreement:
            raise TypeError("FI receiving refusal requires its original typed disagreement")
        if type(core_refusal) is not TimelineCheckedHistoryCompositionRefusal:
            raise TypeError("FI receiving refusal requires the actual Core refusal")
        if type(core_refusal.evidence.disagreement) is not TimelineParentCompositionDisagreement:
            raise TypeError("FI receiving refusal requires the exact Core parent refusal")
        if core_refusal.evidence.parent_receiving_input is None:
            raise ValueError("Core refusal does not retain parent receiving footing")
        self.finland_disagreement = finland_disagreement
        self.core_refusal = core_refusal
        super().__init__(
            "FI_PARENT_COMPOSITION_RECEIVING_REFUSED: "
            f"{core_refusal.evidence.disagreement.code.value}"
        )


class FinlandParentCompositionReceivingOutcomeRefusal(ValueError):
    """Retain an FI-only parent disagreement before entering Core compilation."""

    __slots__ = ("finland_disagreement", "parent_receiving_input")

    def __init__(
        self,
        *,
        finland_disagreement: FinlandParentCompositionReceivingDisagreement,
        parent_receiving_input: TimelineParentCompositionReceivingInput,
    ) -> None:
        if type(finland_disagreement) is not FinlandParentCompositionReceivingDisagreement:
            raise TypeError("FI outcome refusal requires the exact typed disagreement")
        if type(parent_receiving_input) is not TimelineParentCompositionReceivingInput:
            raise TypeError("FI outcome refusal requires the exact neutral original subject")
        if not finland_disagreement.findings:
            raise ValueError("FI outcome refusal requires its retained primary finding")
        self.finland_disagreement = finland_disagreement
        self.parent_receiving_input = parent_receiving_input
        primary_finding = finland_disagreement.findings[0]
        super().__init__(
            "FI_PARENT_COMPOSITION_RECEIVING_OUTCOME_REFUSED: "
            f"{primary_finding.code.value}:{primary_finding.path}"
        )


class FinlandParentCompositionProcessAbort(RuntimeError):
    """Retain a failed source terminal and the unprocessed frozen suffix."""

    __slots__ = (
        "expected_population",
        "source_terminals",
        "unprocessed_source_slots",
        "original_failure",
    )

    def __init__(
        self,
        *,
        expected_population: FinlandParentSourcePopulation,
        source_terminals: tuple[FinlandParentSourceProcessTerminal, ...],
        unprocessed_source_slots: tuple[FinlandParentSourcePlanSlot, ...],
        original_failure: FinlandFixedDatePlanRouteBlocked,
    ) -> None:
        if type(expected_population) is not FinlandParentSourcePopulation:
            raise TypeError("parent process abort requires the frozen source population")
        if type(source_terminals) is not tuple or not all(
            type(terminal) is FinlandParentSourceProcessTerminal
            for terminal in source_terminals
        ):
            raise TypeError("parent process abort requires exact actual source terminals")
        if type(unprocessed_source_slots) is not tuple or not all(
            type(slot) is FinlandParentSourcePlanSlot
            for slot in unprocessed_source_slots
        ):
            raise TypeError("parent process abort requires exact unprocessed source slots")
        if type(original_failure) is not FinlandFixedDatePlanRouteBlocked:
            raise TypeError("parent process abort requires the original typed route failure")
        processed_slots = expected_population.source_slots[: len(source_terminals)]
        if len(processed_slots) != len(source_terminals) or any(
            terminal.source_work_id != slot.source_work_id
            or terminal.order_index != slot.order_index
            for slot, terminal in zip(processed_slots, source_terminals, strict=True)
        ):
            raise ValueError("parent process abort terminals are not the frozen plan prefix")
        expected_unprocessed = expected_population.source_slots[len(source_terminals) :]
        if len(expected_unprocessed) != len(unprocessed_source_slots) or any(
            actual is not expected
            for actual, expected in zip(
                unprocessed_source_slots,
                expected_unprocessed,
                strict=True,
            )
        ):
            raise ValueError("parent process abort lost the exact unprocessed plan suffix")
        if not source_terminals or (
            source_terminals[-1].terminal_kind
            is not FinlandParentSourceTerminalKind.UNRESOLVED
        ):
            raise ValueError("parent process abort has no retained failed source terminal")
        self.expected_population = expected_population
        self.source_terminals = source_terminals
        self.unprocessed_source_slots = unprocessed_source_slots
        self.original_failure = original_failure
        super().__init__(
            "FI_PARENT_PROCESS_ABORTED: "
            f"{original_failure.reason.value}:{original_failure.field_path}"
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
    capture_fi_creation_population = capture_policy.fi_creation_population
    ordinary_candidate_dossiers_out = (
        replay_call.ordinary_candidate_dossiers_out
    )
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
    draft_inclusions_out = replay_call.draft_timeline_pit_inclusions_out
    draft_inclusions_capture = [] if draft_inclusions_out is not None else None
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
    draft_inputs = replay_call.draft_evidence_inputs
    if draft_inputs is not None and draft_inclusions_out is None:
        raise TypeError(
            "FI pilot replay evidence inputs require the typed inclusion "
            "terminal sink"
        )

    verbose_token = _set_replay_verbose(not quiet)
    ordinary_candidate_dossiers_exported = False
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
        from lawvm.finland.process_pipeline import process_muutoslaki

        prepare_plan = partial(
            prepare_replay_plan,
            requested_parent_id,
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
            get_consolidated_oracle_suspect=partial(
                get_consolidated_oracle_suspect, corpus=corpus, selector=oracle_selector,
            ),
            include_attachment_supplements=include_attachment_supplements,
            expression_lane=expression_lane,
        )
        repeal_read = replay_call._ordinary_repeal_read
        repeal_transition = None
        plan = None
        if (
            repeal_read is not None
            and replay_call._ordinary_cli_bound_amendment_policy
            and mode == "official_consolidation"
            and strict_profile is None
            and build_full_products
            and expression_lane is None
            and not as_of and not stop_before
            and oracle_selector is None
            and repeal_read.matches_request(engine_statute_id(requested_parent_id), corpus)
        ):
            proposed_plan = prepare_plan(mode="legal_pit")
            repeal_transition = repeal_read.qualified_transition(proposed_plan)
            if repeal_transition is not None:
                mode = "legal_pit"
                plan = proposed_plan
        if plan is None:
            plan = prepare_plan(mode=mode)
        profile = get_replay_profile(mode)
        # ``prepare_replay_plan`` is the single FI work-id normalization
        # boundary. Every semantic/evidence consumer after that waist uses its
        # canonical engine identity, never the caller's surface alias.
        parent_id = plan.parent_id
        parent_base = IRStatute(
            statute_id=parent_id,
            title=plan.ctx.title,
            body=plan.ctx.base_ir,
        )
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
            if transition_artifacts_out is None:
                raise AssertionError("invariant violated: transition_artifacts_out is not None")
            if transition_residuals_out is None:
                raise AssertionError("invariant violated: transition_residuals_out is not None")
            if transition_artifacts_capture is None:
                raise AssertionError("invariant violated: transition_artifacts_capture is not None")
            if transition_artifact_residuals_capture is None:
                raise AssertionError("invariant violated: transition_artifact_residuals_capture is not None")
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
        signals.findings.extend(plan.data_input_findings)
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
        draft_execution_inputs = (
            draft_inputs
            if (
                plan.parent_id == FI_DRAFT_TARGET_WORK_ID
                and mode == "legal_pit"
                and build_full_products
                and FI_DRAFT_AMENDING_WORK_ID in plan.amendment_ids
            )
            else None
        )

        ordinary_dated_read = replay_call._ordinary_dated_section_read
        if not (
            ordinary_dated_read is not None
            and replay_call._ordinary_cli_bound_amendment_policy
            and not replay_call._dated_whole_work_amendment_policy
            and replay_call._stock_section_read is None and replay_call._ordinary_repeal_read is None
            and mode == "legal_pit" and as_of and build_full_products and not stop_before
            and strict_profile is None and expression_lane is None and oracle_selector is None
            and ordinary_dated_read.work_id == parent_id and ordinary_dated_read.instant == as_of
            and ordinary_dated_read.covers(parent_id, as_of, ordinary_dated_read.address)
        ):
            ordinary_dated_read = None

        try:
            replay_fold_state = execute_replay_plan(
                plan,
                corpus=corpus,
                process_muutoslaki=process_muutoslaki,
                seed_missing_chapters=_seed_missing_chapters,
                pre_scan_repeal_targets=_pre_scan_repeal_targets,
                future_repeals_for_index=build_future_repeal_suffix,
                post_process_tree=post_process_tree,
                compiled_ops_out=capture_sinks.compiled_ops,
                lo_ops_out=capture_sinks.legal_operations,
                failed_ops_out=capture_sinks.failed_ops,
                strict_profile=strict_profile,
                _ordinary_cli_bound_amendment_policy=(
                    replay_call._ordinary_cli_bound_amendment_policy
                    and build_full_products
                    and not as_of
                    and not stop_before
                ),
                _ordinary_dated_amendment_policy=ordinary_dated_read is not None,
                _dated_whole_work_amendment_policy=(
                    replay_call._dated_whole_work_amendment_policy
                    and mode == "legal_pit"
                    and bool(as_of)
                    and build_full_products
                    and not stop_before
                ),
                logger=logger,
                checkpoint_callback=effective_checkpoint_callback,
                signal_buffers=signals,
                draft_evidence_inputs=draft_execution_inputs,
                capture_source_group_bindings=(
                    capture_source_group_bindings
                ),
                capture_ordinary_candidate_dossiers=(
                    capture_ordinary_candidate_dossiers
                ),
                retain_history_composition_process_evidence=(
                    # Ordinary checked composition retains process evidence for
                    # every prepared parent population; private routes are not
                    # the semantic selector.
                    True
                ),
                _parent_source_formula_routes=(
                    replay_call._parent_source_formula_routes
                ),
                ordinary_apply_subject_crosswalk_rejections_out=(
                    signals.ordinary_apply_subject_crosswalk_rejections
                ),
                promotion_apply_terminal_residuals_out=(
                    signals.promotion_apply_terminal_residuals
                ),
            )
        except FinlandFixedDatePlanRouteBlocked as error:
            population = signals.parent_source_population
            if population is None:
                raise
            terminals = tuple(signals.parent_source_terminals)
            raise FinlandParentCompositionProcessAbort(
                expected_population=population,
                source_terminals=terminals,
                unprocessed_source_slots=population.source_slots[len(terminals) :],
                original_failure=error,
            ) from error
        if signals.parent_source_population is not None:
            if (
                signals.parent_pre_process_state is None
                or signals.parent_pre_process_revision is None
                or signals.parent_finalization_observation is None
            ):
                raise RuntimeError(
                    "FI_PARENT_RECEIVING_CUSTODY_MISSING: the live parent run "
                    "did not retain its pre-loop and one-call finalizer bodies"
                )
            from lawvm.finland.checked_transition_history_ingress import (
                FinlandParentCompositionReceivingCandidate,
            )
            signals.parent_receiving_candidate = (
                FinlandParentCompositionReceivingCandidate(
                    base=parent_base,
                    source_terminals=tuple(signals.parent_source_terminals),
                    pre_process_state=signals.parent_pre_process_state,
                    pre_process_revision=signals.parent_pre_process_revision,
                    finalization=signals.parent_finalization_observation,
                )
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
        try:
            # In-family / route-unknown subjects may raise
            # TransparentDirectSectionFamilyAssemblyRefusal before fold-backed
            # product build; that typed refusal propagates unchanged. Route
            # protection is always active; there is no caller disable escape.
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
                    checked_transition_history_input=(
                        replay_call.checked_transition_history_input
                    ),
                    base=parent_base,
                    allow_base_source_corrections=(
                        strict_profile is None or strict_profile.allows_source_correction_rules
                    ),
                    parent_composition_receiving_input=(
                        signals.parent_receiving_input
                    ),
                    ordinary_dated_section_read=ordinary_dated_read,
                    stock_section_read=replay_call._stock_section_read,
                    transparent_family_expected_binding=(
                        replay_call.transparent_family_expected_binding
                    ),
                )
            )
        except TimelineCheckedHistoryCompositionRefusal as error:
            fi_disagreement = signals.parent_receiving_disagreement
            if fi_disagreement is None:
                raise
            if type(error.evidence.disagreement) is not TimelineParentCompositionDisagreement:
                raise
            if signals.parent_receiving_input is None:
                raise RuntimeError(
                    "FI_PARENT_RECEIVING_REFUSAL_MISSING: neutral input was not retained"
                ) from error
            if (
                error.evidence.parent_receiving_input
                is not signals.parent_receiving_input
            ):
                raise RuntimeError(
                    "FI_PARENT_RECEIVING_REFUSAL_JOIN: Core refused a foreign neutral input"
                ) from error
            raise FinlandParentCompositionReceivingRefusal(
                finland_disagreement=fi_disagreement,
                core_refusal=error,
            ) from error
        if repeal_transition is not None:
            require_checked_repeal(signals, products, repeal_transition)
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

        source_compilation = FiSourceCompilationProduct(
            stages=tuple(signals.source_compilation_stages),
        )
        source_read_results = tuple(signals.source_read_results)
        products._installed_checked_replace_writes = _receive_installed_checked_replace_writes(
            products.verified_parent_receiving_subject,
            signals.parent_receiving_check_result,
            source_read_results,
        )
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
                    strict_johto_temporal=strict_johto_temporal,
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
        if draft_inclusions_capture is not None:
            if draft_inputs is None:
                draft_terminal = reject_fi_draft_replay_entrypoint_inclusion(
                    code=(
                        FiReplayEntrypointInclusionRejectionCode
                        .INPUTS_MISSING
                    ),
                    diagnostic=(
                        "FI pilot replay inclusion was requested without the "
                        "caller-owned evidence inputs"
                    ),
                    parent_id=parent_id,
                )
            else:
                draft_terminal = verify_fi_draft_replay_entrypoint_inclusion(
                    parent_id=plan.parent_id,
                    replay_mode=mode,
                    build_full_products=build_full_products,
                    amendment_ids=tuple(plan.amendment_ids),
                    execution_terminals=tuple(
                        signals.draft_local_transition_commits
                    ),
                    publications=tuple(
                        signals.draft_main_fold_publications
                    ),
                    operations=cast(
                        tuple[LegalOperation, ...],
                        tuple(capture_sinks.legal_operations or ()),
                    ),
                    products=products,
                )
            draft_inclusions_capture.append(draft_terminal)
            if (
                type(draft_terminal)
                is FiReplayEntrypointInclusionRejected
                and draft_terminal.code
                in {
                    FiReplayEntrypointInclusionRejectionCode
                    .EXECUTION_TERMINAL_NOT_UNIQUE,
                }
            ):
                raise RuntimeError(
                    "FI pilot replay execution rejected after emitting its "
                    f"typed terminal: {draft_terminal.code.value}"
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
        if ordinary_operation_accounts_capture is not None:
            if replay_call.ordinary_operation_account_results_out is None:
                raise AssertionError("invariant violated: replay_call.ordinary_operation_account_results_out is not None")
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
            if fi_creation_population_accounts_out is None:
                raise AssertionError("invariant violated: fi_creation_population_accounts_out is not None")
            _record_replay_projection(
                projection_failures,
                fi_creation_population_accounts_out,
                fi_creation_population_accounts_capture,
                destination_name="fi_creation_population_accounts_out",
            )
        if fi_creation_c1_projections_capture is not None:
            if fi_creation_c1_projections_out is None:
                raise AssertionError("invariant violated: fi_creation_c1_projections_out is not None")
            _record_replay_projection(
                projection_failures,
                fi_creation_c1_projections_out,
                fi_creation_c1_projections_capture,
                destination_name="fi_creation_c1_projections_out",
            )
        if draft_inclusions_capture is not None:
            if draft_inclusions_out is None:
                raise AssertionError("invariant violated: draft_inclusions_out is not None")
            _record_replay_projection(
                projection_failures,
                draft_inclusions_out,
                draft_inclusions_capture,
                destination_name="draft_timeline_pit_inclusions_out",
            )
        if transition_artifacts_capture is not None:
            if transition_artifacts_out is None:
                raise AssertionError("invariant violated: transition_artifacts_out is not None")
            _record_replay_projection(
                projection_failures,
                transition_artifacts_out,
                transition_artifacts_capture,
                destination_name="fi_transition_artifacts_out",
            )
        if transition_artifact_residuals_capture is not None:
            if transition_artifact_residuals_out is None:
                raise AssertionError("invariant violated: transition_artifact_residuals_out is not None")
            _record_replay_projection(
                projection_failures,
                transition_artifact_residuals_out,
                transition_artifact_residuals_capture,
                destination_name="fi_transition_artifact_residuals_out",
            )
        batch_read = request._reconcile_batch_read
        if batch_read is not None and replay_call._dated_whole_work_amendment_policy:
            from lawvm.finland.checked_reconcile_batch import _ReconcileBatchReceipt

            custody = result.products._checked_dated_cut_custody
            if custody is not None and result.run_account is not None:
                result.products._checked_dated_cut_custody = replace(
                    custody, reconcile_batch_receipt=_ReconcileBatchReceipt(
                        read=batch_read, run_account=result.run_account,
                    ),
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
            if draft_inclusions_out is not None and draft_inclusions_capture is not None:
                _record_replay_projection(
                    projection_failures,
                    draft_inclusions_out,
                    draft_inclusions_capture,
                    destination_name="draft_timeline_pit_inclusions_out",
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


def supports_checked_dated_whole_work(work_id: str) -> bool:
    """Whether the existing dated whole-work policy covers this work."""
    from lawvm.finland.compiler_source_selection.requirement import FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0

    return work_id == FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.affected_work_id


@dataclass(frozen=True, slots=True)
class _CheckedDatedWholeWork:
    """The dated reader's value and exact producer inputs, for internal comparison."""

    request: SelectedLegalStateRequest
    selection: MaterializationCompleted
    context: StatuteContext
    original: CapturedOriginalAbsenceAssessment
    main_original: CapturedReadCompartmentAssessment
    original_origin: CheckedFinlandBaseOrigin | None
    run_account: FiReplayRunAccount


def compile_checked_dated_whole_work(*, work_id: str, as_of: str) -> MaterializationCompleted | None:
    """Read the positive cut from the same checked parent attempt as dated show."""
    read = _read_checked_dated_whole_work(
        request=dated_whole_work_replay_request(parent_id=work_id, as_of=as_of),
    )
    return read.selection if read is not None else None


def _read_checked_dated_whole_work(*, request: ReplayXmlRequest) -> _CheckedDatedWholeWork | None:
    """Attempt one admitted dated whole-work read.

    The reviewed work population keeps its own gate. Every other work must
    first qualify from its own archived original scope; that decision admits
    the attempt and never authorizes its value.
    """
    if request.mode != "legal_pit":
        return None
    if not supports_checked_dated_whole_work(request.parent_id):
        from lawvm.corpus_store import get_corpus_store
        from lawvm.finland.dated_read_eligibility import (
            CheckedDatedReadEligibilityDecision,
            checked_dated_read_eligibility,
        )

        with closing(get_corpus_store(readonly=True)) as corpus:
            eligibility = checked_dated_read_eligibility(
                work_id=request.parent_id,
                as_of=request.as_of,
                corpus=corpus,
            )
        if eligibility.decision is not CheckedDatedReadEligibilityDecision.ELIGIBLE:
            logger.info(
                "Finnish dated read withheld before replay for %s at %s: %s%s",
                request.parent_id,
                request.as_of,
                eligibility.rule_id,
                "" if eligibility.withhold_reason is None else f" ({eligibility.withhold_reason})",
            )
            return None
    result = _attempt_checked_dated_replay(request=request)
    return _receive_checked_dated_whole_work(result, request=request) if result is not None else None


def _is_stock_parent_composition_diagnostic(
    refusal: (
        TransparentDirectSectionFamilyAssemblyRefusal
        | FinlandParentCompositionReceivingRefusal
        | FinlandParentCompositionReceivingOutcomeRefusal
        | FinlandParentCompositionProcessAbort
    ),
) -> bool:
    """Whether this dated-attempt refusal is the stock reader's own diagnostic.

    The stock section reader is a CLI consumer: it must hand the typed parent
    refusal to the command boundary, which renders its finding and source
    attribution.  ``TransparentDirectSectionFamilyAssemblyRefusal`` retains the
    parent refusal as its cause for exactly that formatter.  Other dated callers
    keep the API's log-and-withhold reading of these refusals.
    """
    if isinstance(
        refusal, (FinlandParentCompositionReceivingRefusal, FinlandParentCompositionReceivingOutcomeRefusal)
    ):
        return True
    return isinstance(
        refusal.__cause__,
        (FinlandParentCompositionReceivingRefusal, FinlandParentCompositionReceivingOutcomeRefusal),
    )


def _attempt_checked_dated_replay(*, request: ReplayXmlRequest) -> ReplayResult | None:
    """Run the dated attempt after its consumer has admitted the use."""
    from lawvm.corpus_store import get_corpus_store
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
    )

    try:
        # The CLI singleton owns a thread-affine SQLite connection. Each HTTP
        # worker opens and closes its own archive in the replay attempt.
        with closing(get_corpus_store(readonly=True)) as corpus:
            return replay_xml(request=replace(request, corpus=corpus))
    except (
        TransparentDirectSectionFamilyAssemblyRefusal,
        FinlandParentCompositionReceivingRefusal,
        FinlandParentCompositionReceivingOutcomeRefusal,
        FinlandParentCompositionProcessAbort,
    ) as refusal:
        ordinary_read = request._ordinary_dated_section_read
        if (
            ordinary_read is not None and not ordinary_read.requires_fixed_term_proof
            and isinstance(refusal, (
                TransparentDirectSectionFamilyAssemblyRefusal,
                FinlandParentCompositionReceivingRefusal,
                FinlandParentCompositionReceivingOutcomeRefusal,
            ))
        ):
            raise
        if request._stock_section_read is not None and _is_stock_parent_composition_diagnostic(refusal):
            raise
        logger.info("Finnish dated read withheld for %s at %s: %s", request.parent_id, request.as_of, refusal)
        return None

def _receive_checked_dated_whole_work(
    result: ReplayResult, *, request: ReplayXmlRequest,
) -> _CheckedDatedWholeWork | None:
    """Receive the exact checked assembly, not an outcome with merely equal roots."""
    from lawvm.core.address_closed_legal_state import LegalStateScope
    from lawvm.finland.checked_permanent_section_read import (
        CheckedPermanentSectionUnavailable,
        _checked_main_original,
        _require_checked_fixed_term_section,
    )

    work_id, as_of = request.parent_id, request.as_of
    products = result.products
    selection = products.selected_legal_state
    selected_request = products._selected_legal_state_request
    custody = products._checked_dated_cut_custody
    run_account = result.run_account
    receiving = products.verified_parent_receiving_subject
    if (
        type(selection) is not MaterializationCompleted
        or custody is None
        or custody.ordinary_dated_section_read is not request._ordinary_dated_section_read
        or custody.outcome is not selection
        or custody.request is not selected_request
        or custody.context is not result.ctx
        or run_account is None
        or run_account.source_read_results is not result.source_read_results
        or run_account.subject.replay_mode != "legal_pit"
        or run_account.subject.parent_id != work_id
        or run_account.subject.as_of != as_of
        or selected_request is None
        or receiving is None
        or selected_request.receiving_subject is not receiving
        or selected_request.history is not receiving.compiled
        or selected_request.scope is not LegalStateScope.FULL_WORK
        or selected_request.work_id != work_id
        or selected_request.instant != as_of
    ):
        return None
    base = selected_request.base
    if type(base) is not CheckedBaseLegalState:
        logger.info(
            "Finnish dated read withheld for %s at %s: REPLAY.CHECKED_BASE_PREMISE_UNAVAILABLE", work_id, as_of,
        )
        return None
    try:
        main_original = _checked_main_original(
            work_id=work_id, payload=custody.context.operative_body_xml_bytes, assessment=custody.original,
            origin=custody.original_origin, base=base,
        )
    except CheckedPermanentSectionUnavailable as refusal:
        if request._stock_section_read is not None:
            raise
        logger.info(
            "Finnish dated read withheld for %s at %s: REPLAY.CHECKED_BASE_ORIGIN_UNAVAILABLE: %s",
            work_id, as_of, refusal,
        )
        return None
    # Custody identifies the attempt; the cut must also commit its semantic subject.
    if (
        selection.cut.request_root != selected_legal_state_request_root(selected_request)
        or selection.cut.base_value_root != base.value.value_root
    ):
        logger.info(
            "Finnish dated read withheld for %s at %s: REPLAY.CHECKED_DATED_CUT_SUBJECT_MISMATCH", work_id, as_of,
        )
        return None
    # As in show, a required effect can withhold the entire dated work.
    account = products.required_effect_influence_account
    if account is not None:
        if account.affected_work_id != work_id:
            return None
        influence = classify_timeline_required_effect_influence_account(
            account=account,
            query=TimelineInfluenceQuery(
                affected_work_id=work_id,
                instant=as_of,
                query_type=TimelineInfluenceQueryType.GOVERNING,
                requested_path=None,
            ),
        )
        if influence.activation is not TimelineInfluenceActivation.INACTIVE:
            return None
    checked = _CheckedDatedWholeWork(
        request=selected_request, selection=selection, context=custody.context,
        original=custody.original, main_original=main_original, original_origin=custody.original_origin,
        run_account=run_account,
    )
    ordinary_read = request._ordinary_dated_section_read
    if ordinary_read is not None and ordinary_read.requires_fixed_term_proof:
        _require_checked_fixed_term_section(checked, result=result, custody=custody)
    return checked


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
        cast(CorpusStore | None, corpus),
        selector=cast(ConsolidatedArtifactSelector | None, oracle_selector),
    )
    if provenance is None:
        return None
    return OracleSelectorInfo(
        selector_mode=provenance.selector_mode,
        chosen_artifact_version=provenance.chosen_version_tag,
        tolerance_applied=provenance.tolerance_applied,
        rejected_candidates=provenance.rejected_version_tags,
    )
