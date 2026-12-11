"""Assemble Finland replay products after amendment replay has folded."""
from collections.abc import MutableMapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal, cast
from collections.abc import Callable

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.certificate_hashing import leaf_hash
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.effect_lifecycle import (
    append_unique_effect_lifecycle_events,
    append_unique_effect_refs,
    append_unique_effect_relations,
)
from lawvm.core.phase_result import Finding
from lawvm.core.selected_legal_state_cut import MaterializationCompleted
from lawvm.core.address_occupancy_materialization import AddressOccupancyMaterializationCompleted
from lawvm.core.timeline_results import (
    GenesisInitialHistory,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineParentCompositionReceivingInput,
    VerifiedTimelineCompilation,
    timeline_issues_to_findings,
)
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.metadata import _chapter_expiry_from_base
from lawvm.finland.helpers import fi_label_norm
from lawvm.finland.effect_lifecycle_projection import (
    build_finland_effect_lifecycle,
    check_cross_act_commencement_candidate,
)
from lawvm.finland.effect_terminal_account import (
    assess_fi_sv_effect_terminal_coverage,
    build_fi_sv_effect_terminal_account,
)
from lawvm.finland.effect_lifecycle_signals import EffectLifecycleOverride
from lawvm.finland.ops import (
    AmendmentOp,
    ReplayProfile,
    _apply_law_level_text_patches_with_observations,
)
from lawvm.finland.corpus import (
    get_consolidated_oracle_inspection,
    get_consolidated_oracle_absent_repeal_target_versions,
    get_consolidated_oracle_reflected_section_original_versions,
    get_consolidated_oracle_reflected_section_versions,
    get_consolidated_oracle_single_future_repeal_overlay_versions,
)
from lawvm.finland.replay_capture import ReplayCaptureSinks
from lawvm.finland.replay_horizon import ReplayHorizonRequest, choose_replay_horizon
from lawvm.finland.replay_pipeline import ReplayPlan, ReplaySignalBuffers
from lawvm.finland.checked_transition_history_ingress import (
    FinlandParentCompositionReceivingDisagreement,
    FinlandParentOutsideCompositionAgreement,
    FinlandParentOutsideCompositionDisagreement,
    FinlandParentOutsideOrdinaryCompositionAgreement,
    FinlandParentOutsideOrdinaryCompositionDisagreement,
)
from lawvm.finland.checked_transition_history_ingress_check import (
    FinlandParentCompositionReceivingAgreement,
    FinlandParentCompositionReceivingCheckResult,
)
from lawvm.finland.replay_product_projection import (
    ReplayProductProjectionRequest,
    project_replay_products,
)
from lawvm.finland.selected_legal_state_projection import (
    selected_legal_state_positive_value,
    selected_legal_state_tombstones,
)
from lawvm.finland.replay_findings import (
    materialized_attachments_wrapper_split_finding,
    materialized_provisions_wrapper_projection_finding,
)
from lawvm.finland.replay_products import (
    PrivateHistoryVerifiedCompilationUnavailableRefusal,
    ReplayProducts,
    project_materialized_provisions_wrapper,
    _split_operatives_from_attachments_wrapper,
    build_replay_products,
    selected_legal_state_materialization_stage,
    selected_legal_state_timeline_population_projection,
    validate_replay_products,
)
from lawvm.finland.transparent_direct_section_family_assembly import (
    TransparentDirectSectionFamilyAssemblyRefusal,
    TransparentFamilyAssemblyBinding,
    _binding_mismatch_fields,
    _declared_binding,
    _evaluate_transparent_family_selected_state_admitted,
    evaluate_transparent_direct_section_family_assembly,
    protected_family_may_compile_private_history,
    refuse_protected_transparent_family_assembly,
)
from lawvm.finland.replay_timeline_diagnostics import (
    fi_bench_timeline_invariants_enabled,
    fi_timeline_invariants_opt_in_enabled,
)
from lawvm.finland.replay_tree_normalize import hoist_trailing_wrapup_ir
from lawvm.finland.source_adjudication import (
    assess_oracle_checkpoint,
    build_source_adjudication,
)
from lawvm.finland.post_process import _consolidate_kumottu_range
from lawvm.finland.temporal_rewrites import _base_chapter_expiry_temporal_events
from lawvm.finland.original_enactment_source_completeness.absence import ReplayOriginalSourceCapture

_FI_MATERIALIZED_ATTACHMENTS_WRAPPER_SPLIT_RULE = "fi_materialized_attachments_wrapper_split_v1"
_FI_MATERIALIZED_PROVISIONS_WRAPPER_PROJECTION_RULE = (
    "fi_materialized_provisions_wrapper_projection_v1"
)
_FI_PLANNED_GENESIS_BRANCH_ID = "actual"

if TYPE_CHECKING:
    from lawvm.finland.fixed_term_expiry import FixedTermExtraction
    from lawvm.finland.original_enactment_source_completeness.absence import (
        CapturedOriginalPopulation,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        GenesisBaseSeedLocusCrosswalk,
        GenesisBaseSeedProjectionReceipt,
    )
    from lawvm.finland.replay_request import _OrdinaryDatedSectionRead, _StockSectionRead
    from lawvm.finland.statute import StatuteContext


def _farchive_original_source_capture(
    *,
    corpus: object,
    work_id: str,
) -> "CapturedOriginalPopulation | None":
    """Capture the farchive main-XML original population for this attempt.

    The farchive ``fin/main.xml`` census is the source boundary: it is captured
    here as one backend read snapshot and forwarded as owned bytes to the scope
    owner.
    """
    supports = getattr(corpus, "supports_original_source_capture", None)
    if not callable(supports) or not supports():
        return None
    capture = getattr(corpus, "capture_original_source_population", None)
    if not callable(capture):
        return None
    return cast("CapturedOriginalPopulation", capture(work_id))


def _planned_genesis_base_seed_projection_receipt(
    *,
    base: IRStatute,
    ctx: "StatuteContext",
    statute_id: str,
    base_date: str,
    crosswalk: "GenesisBaseSeedLocusCrosswalk",
    history: VerifiedTimelineCompilation,
) -> "GenesisBaseSeedProjectionReceipt":
    """Bind the planned-origin crosswalk to the history's exact base-seed inputs."""

    from lawvm.core.timeline import (
        _build_timeline_base_seed_account as build_timeline_base_seed_account,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        build_finland_genesis_base_seed_projection_receipt,
        check_finland_genesis_base_seed_projection_receipt,
    )
    from lawvm.finland.helpers import fi_label_norm
    from lawvm.finland.replay_products import _base_enacted_date_for_products

    base_enacted_date = _base_enacted_date_for_products(
        ctx=ctx,
        statute_id=statute_id,
        cache=None,
    )
    base_seed_account = build_timeline_base_seed_account(
        base,
        input_account=history.execution_account.input_account(),
        effective_seed_date=(
            base_date or base.metadata.get("enacted_date") or "0000-00-00"
        ),
        enacted_seed_date=(
            base_enacted_date
            or base_date
            or base.metadata.get("enacted_date")
            or "0000-00-00"
        ),
        label_norm=fi_label_norm,
    )
    receipt = build_finland_genesis_base_seed_projection_receipt(
        crosswalk,
        base=base,
        base_seed_account=base_seed_account,
    )
    violations = check_finland_genesis_base_seed_projection_receipt(
        receipt,
        crosswalk,
        base=base,
        base_seed_account=base_seed_account,
    )
    if violations:
        raise RuntimeError(
            "planned genesis base-seed projection receipt failed: "
            + ",".join(violations)
        )
    return receipt


@dataclass(frozen=True, slots=True)
class ReplayProductAssemblyRequest:
    parent_id: str
    mode: str
    as_of: str | None
    profile: Any
    plan: ReplayPlan
    corpus: Any
    oracle_selector: Any
    replay_fold_state: Any
    capture_sinks: ReplayCaptureSinks
    signals: ReplaySignalBuffers
    build_full_products: bool
    strict_johto_temporal: bool
    replay_meta_out: MutableMapping[str, object] | None
    replay_print: Callable[[str], None]
    debug_enabled: bool
    debug_log: Callable[[str, object], None]
    quiet: bool = True
    checked_transition_history_input: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None
    parent_composition_receiving_input: (
        TimelineParentCompositionReceivingInput | None
    ) = None
    # Exact expected route footing for the transparent-family refusal gate.
    # Absence means compare against the declared binding from owned bytes only.
    # Mismatch refuses protectively; it never becomes outside-family.
    transparent_family_expected_binding: TransparentFamilyAssemblyBinding | None = None
    # One process-owned full base object is forwarded through the parent
    # receiving cut.  It is not a wire/root field or a serving permit.
    base: IRStatute | None = None
    allow_base_source_corrections: bool | None = None
    ordinary_dated_section_read: "_OrdinaryDatedSectionRead | None" = None
    stock_section_read: "_StockSectionRead | None" = None


def assemble_replay_products(request: ReplayProductAssemblyRequest) -> ReplayProducts:
    """Build, normalize, patch, and optionally validate replay products.

    Subjects on the transparent direct-section family route attempt a private
    verified-history build. When the existing selected-cut owner produces a
    completed value that its independent checker accepts, that value is served
    whole; a non-positive or checker-disagreeing route still refuses typed
    assembly admission after the private attempt, before any product is served.
    Protection is owned by the exact typed route: there is no caller
    enable/disable escape that restores predecessors for a protected subject.
    Independently established outside-family subjects continue on the
    predecessor path.
    """
    if type(request.profile) is not ReplayProfile:
        raise TypeError("parent population requires the exact maintained ReplayProfile")
    plan = request.plan
    constructed_base = IRStatute(
        statute_id=plan.parent_id,
        title=plan.ctx.title,
        body=plan.ctx.base_ir,
    )
    retained_candidate = request.signals.parent_receiving_candidate
    if request.base is not None:
        if type(request.base) is not IRStatute:
            raise TypeError("replay assembly base custody requires the exact IRStatute")
        if request.base != constructed_base:
            raise ValueError(
                "replay assembly base custody differs from the prepared plan base"
            )
        base_ir = request.base
    elif retained_candidate is not None:
        if retained_candidate.base != constructed_base:
            raise ValueError(
                "parent receiving candidate base differs from the prepared plan base"
            )
        base_ir = retained_candidate.base
    else:
        base_ir = constructed_base
    if retained_candidate is not None and retained_candidate.base is not base_ir:
        raise ValueError(
            "parent receiving candidate lost the exact replay base custody"
        )
    expression_language = (
        plan.expression_lane.payload_language.value
        if plan.expression_lane is not None
        else "fi"
    )
    oracle_inspection = get_consolidated_oracle_inspection(
        request.parent_id,
        corpus=request.corpus,
        selector=request.oracle_selector,
        lang=expression_language,
    )
    source_head = (
        str(plan.amendment_records[-1].get("statute_id") or "")
        if plan.amendment_records
        else request.parent_id
    )
    observed_manifestation_id = (
        oracle_inspection.locator or oracle_inspection.version_tag
    )
    effect_event_id = (
        oracle_inspection.oracle_version_amendment_id
        or plan.oracle_version_amendment_id
        or ""
    )
    pairing_policy = (
        plan.expression_lane.rule_id
        if plan.expression_lane is not None
        else "fi_native_expression"
    )
    checkpoint = assess_oracle_checkpoint(
        work_id=request.parent_id,
        language=expression_language,
        legal_as_of=plan.cutoff_date.isoformat() if plan.cutoff_date else "",
        effect_event_id=effect_event_id,
        source_account_head=source_head,
        included_amendment_root=request.parent_id,
        observed_manifestation_id=observed_manifestation_id,
        observed_manifestation_digest=oracle_inspection.manifestation_digest,
        keeper_version_tag=oracle_inspection.version_tag,
        keeper_date_consolidated=(
            oracle_inspection.cutoff_date.isoformat()
            if oracle_inspection.cutoff_date
            else ""
        ),
        pairing_policy=pairing_policy,
        oracle_suspect=plan.oracle_suspect or "",
        lineage=plan.amendment_records,
        selection_residuals=plan.amendment_selection_residuals,
    )
    commensurability = checkpoint.commensurability
    source_adjudication = build_source_adjudication(
        request.parent_id,
        request.mode,
        cutoff_date=plan.cutoff_date.isoformat() if plan.cutoff_date else "",
        oracle_version_amendment_id=plan.oracle_version_amendment_id or "",
        oracle_suspect=plan.oracle_suspect or "",
        lineage=plan.amendment_records,
        commensurability=commensurability,
    )
    horizon = choose_replay_horizon(
        ReplayHorizonRequest(
            mode=cast(Literal["official_consolidation", "legal_pit"], request.mode),
            as_of=request.as_of or "",
            cutoff_date=plan.cutoff_date,
            amendment_records=plan.amendment_records,
            oracle_version_amendment_id=plan.oracle_version_amendment_id or "",
            compiled_ops=request.capture_sinks.compiled_ops or (),
            legal_operations=request.capture_sinks.legal_operations or (),
            oracle_reflected_section_original_versions=(
                get_consolidated_oracle_reflected_section_original_versions(
                    request.parent_id,
                    corpus=request.corpus,
                    selector=request.oracle_selector,
                )
            ),
            oracle_single_future_repeal_overlay_versions=(
                get_consolidated_oracle_single_future_repeal_overlay_versions(
                    request.parent_id,
                    corpus=request.corpus,
                    selector=request.oracle_selector,
                )
            ),
            oracle_absent_repeal_target_versions=(
                get_consolidated_oracle_absent_repeal_target_versions(
                    request.parent_id,
                    tuple(request.capture_sinks.legal_operations or ()),
                    corpus=request.corpus,
                    selector=request.oracle_selector,
                )
            ),
            replay_print=request.replay_print,
        )
    )

    # Per-section oracle reflection map: keep an oracle-reflected temporary section
    # version alive past its shared sunset when the published consolidation reflects
    # that section to that exact source version. Confined to the official
    # consolidation path, which is already oracle-anchored by design.
    oracle_reflected_section_versions: dict[tuple[str, str], frozenset[str]] = {}
    if request.mode == "official_consolidation":
        oracle_reflected_section_versions = {
            key: frozenset(sources)
            for key, sources in get_consolidated_oracle_reflected_section_versions(
                request.parent_id,
                corpus=request.corpus,
                selector=request.oracle_selector,
            ).items()
        }

    base_chapter_expiries = _base_chapter_expiries_from_base(
        plan.ctx.operative_body_xml_bytes,
        request.replay_print,
    )
    request.signals.temporal_events.extend(
        _base_chapter_expiry_temporal_events(
            target_statute=request.parent_id,
            chapter_expiries=base_chapter_expiries,
        )
    )
    _project_final_cross_act_commencement_changes(request)
    # Layer A route + Layer B non-positive admission before any fold reconcile /
    # projection / split. Owned by the typed route: loss of
    # topology/fragment/state/temporal evidence must not restore predecessor
    # placement for an already protected subject.
    expected_binding = request.transparent_family_expected_binding
    if expected_binding is not None and type(expected_binding) is not TransparentFamilyAssemblyBinding:
        raise TypeError(
            "transparent_family_expected_binding must be "
            "TransparentFamilyAssemblyBinding or None"
        )
    read = request.stock_section_read
    if read is not None:
        from lawvm.finland.checked_permanent_section_read import (
            CheckedPermanentSectionUnavailable,
            _is_direct_section,
        )

        if (
            read.work_id != plan.parent_id or read.work_id != request.parent_id
            or not read.instant or read.instant != request.as_of or request.mode != "legal_pit"
            or not _is_direct_section(read.address)
        ):
            raise CheckedPermanentSectionUnavailable("checked_original_request_binding_unavailable")
        declared = _declared_binding(work_id=plan.parent_id, payload=plan.ctx.operative_body_xml_bytes)
        if expected_binding is not None and _binding_mismatch_fields(declared=declared, required=expected_binding):
            raise CheckedPermanentSectionUnavailable("binding_profile_or_revision_mismatch")
        expected_binding = declared
    original_source = ReplayOriginalSourceCapture(
        population=_farchive_original_source_capture(corpus=request.corpus, work_id=plan.parent_id),
        allow_corrections=request.allow_base_source_corrections,
        application=plan.base_source_correction,
    )
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id=plan.parent_id,
        owned_bytes=plan.ctx.operative_body_xml_bytes,
        require_profiles=expected_binding,
        # The base ``build_replay_products`` compiles history against.
        # Not a second parse: ``plan.ctx.base_ir`` is already that base.
        replay_base=base_ir,
        replay_source=original_source,
        genesis_branch_id=_FI_PLANNED_GENESIS_BRANCH_ID,
    )
    if read is not None:
        from lawvm.finland.checked_permanent_section_read import (
            CheckedPermanentSectionUnavailable,
            _check_original_boundary,
        )
        if expected_binding is None:
            raise CheckedPermanentSectionUnavailable("checked_original_request_binding_unavailable")
        _check_original_boundary(
            evaluation, source=original_source, expected=expected_binding, context=plan.ctx, read=read,
        )
    parent_expected_population = request.signals.parent_source_population
    if parent_expected_population is not None:
        parent_expected_population = replace(
            parent_expected_population,
            normalization_captures=tuple(request.signals.parent_normalization_captures),
        )
    planned_genesis_origin = evaluation.planned_genesis_origin
    if evaluation.checked_origin is not None and planned_genesis_origin is None:
        raise RuntimeError(
            "checked original retained without its planned genesis origin"
        )
    base_seed_crosswalk = evaluation.genesis_base_seed_crosswalk
    if planned_genesis_origin is not None:
        if base_seed_crosswalk is None:
            raise RuntimeError(
                "planned genesis origin retained without its base-seed crosswalk"
            )
        if base_seed_crosswalk.origin_root != planned_genesis_origin.origin_root:
            raise RuntimeError(
                "base-seed crosswalk names a different planned genesis origin"
            )
    genesis_base_date = (
        planned_genesis_origin.single_wave_instant()
        if planned_genesis_origin is not None
        else None
    )
    if (
        genesis_base_date is not None
        and evaluation.checked_commencement not in (None, genesis_base_date)
    ):
        raise RuntimeError(
            "planned genesis wave disagrees with the checked commencement"
        )
    if (
        parent_expected_population is not None
        and genesis_base_date is not None
    ):
        # The planned genesis origin's single source-owned wave dates the base
        # the history is compiled over. A multi-wave or withheld-member origin
        # has no single seed instant and is not collapsed to one. This is a
        # base-origin fact, not a later source outcome, so it is substituted
        # before the compiler relation is built.
        parent_expected_population = replace(
            parent_expected_population,
            base_date=genesis_base_date,
        )
    parent_candidate = request.signals.parent_receiving_candidate
    base_date = genesis_base_date or ""
    genesis_initial_history = None
    if (
        request.parent_composition_receiving_input is None
        and (
            parent_expected_population is None
            or not parent_expected_population.source_slots
        )
        and (
            parent_candidate is None
            or not parent_candidate.source_terminals
        )
    ):
        # A checked original with no source terminals is a base-only history.
        # There is no parent composition to receive; seed the checked base
        # through the ordinary compile instead of the checked-parent arm.
        parent_expected_population = None
        parent_candidate = None
        if request.checked_transition_history_input is None:
            genesis_initial_history = evaluation.genesis_initial_history

    def _build_products(
        *,
        build_full_products: bool,
        parent_check_result_out: list[FinlandParentCompositionReceivingCheckResult],
        parent_receiving_input_out: list[TimelineParentCompositionReceivingInput],
        timeline_compilation_out: list[VerifiedTimelineCompilation] | None = None,
        base_date: str = "",
        require_timeline_safety_audits: bool = False,
        genesis_initial_history: GenesisInitialHistory | None = None,
    ) -> ReplayProducts:
        return build_replay_products(
            ctx=plan.ctx,
            statute_id=request.parent_id,
            base=base_ir,
            replay_fold_state=request.replay_fold_state,
            lo_ops_out=request.capture_sinks.legal_operations,
            source_adjudication=source_adjudication,
            as_of=horizon.materialize_as_of,
            materialization_mode=cast(
                Literal["legal_pit", "official_consolidation"], request.mode
            ),
            synthesize_repeal_placeholders=request.profile.synthesize_repeal_placeholders,
            repeal_placeholder_normalizer=cast(Callable[[object], object], _consolidate_kumottu_range),
            build_full_products=build_full_products,
            temporal_events=tuple(request.signals.temporal_events),
            strict_johto_temporal=request.strict_johto_temporal,
            migration_events=tuple(request.signals.migration_events),
            source_effects=tuple(request.signals.source_effects),
            effect_relations=tuple(request.signals.effect_relations),
            effect_lifecycle_events=tuple(request.signals.effect_lifecycle_events),
            expires_as_of=horizon.expires_as_of,
            oracle_reflected_section_versions=oracle_reflected_section_versions,
            checked_transition_history_input=request.checked_transition_history_input,
            parent_composition_receiving_input=(
                request.parent_composition_receiving_input
            ),
            finland_parent_expected_population=parent_expected_population,
            finland_parent_candidate=parent_candidate,
            parent_receiving_check_result_out=parent_check_result_out,
            parent_receiving_input_out=parent_receiving_input_out,
            timeline_compilation_out=timeline_compilation_out,
            base_date=base_date,
            require_timeline_safety_audits=require_timeline_safety_audits,
            genesis_initial_history=genesis_initial_history,
        )

    if protected_family_may_compile_private_history(evaluation):
        # Private history construction for the protected family.  The
        # selected-cut owner decides whether a positive value exists; the
        # publication guard below still owns the outward terminal.
        from lawvm.core.timeline import (
            TimelineCheckedHistoryCompositionRefusal,
            TimelineCheckedHistoryOutputBindingRefusal,
            TimelineOutputVerificationRefusal,
            VerifiedTimelineCompilationRefusal,
        )
        from lawvm.finland.checked_transition_history_ingress_check import (
            FinlandParentOutsideCompositionOutcomeRefusal,
            FinlandParentOutsideOrdinaryCompositionOutcomeRefusal,
        )
        from lawvm.finland.replay_entrypoint import (
            FinlandParentCompositionReceivingRefusal,
            FinlandParentCompositionReceivingOutcomeRefusal,
        )

        private_history: list[VerifiedTimelineCompilation] = []
        private_parent_check_results: list[
            FinlandParentCompositionReceivingCheckResult
        ] = []
        private_parent_receiving_inputs: list[
            TimelineParentCompositionReceivingInput
        ] = []
        private_products: ReplayProducts | None = None
        try:
            # Compile the checked history once. materialize_*_pit_ex is not
            # the served tree when the cut completes.
            private_products = _build_products(
                build_full_products=False,
                parent_check_result_out=private_parent_check_results,
                parent_receiving_input_out=private_parent_receiving_inputs,
                timeline_compilation_out=private_history,
                base_date=base_date,
                require_timeline_safety_audits=True,
                genesis_initial_history=genesis_initial_history,
            )
        except (
            TimelineCheckedHistoryCompositionRefusal,
            TimelineCheckedHistoryOutputBindingRefusal,
            TimelineOutputVerificationRefusal,
            VerifiedTimelineCompilationRefusal,
            FinlandParentCompositionReceivingRefusal,
            FinlandParentCompositionReceivingOutcomeRefusal,
            FinlandParentOutsideCompositionOutcomeRefusal,
            FinlandParentOutsideOrdinaryCompositionOutcomeRefusal,
            PrivateHistoryVerifiedCompilationUnavailableRefusal,
        ) as exc:
            from lawvm.finland.transparent_direct_section_family_assembly import (
                PrivateHistoryAttemptRefusal,
                PrivateHistoryRefusalKind,
            )

            message = str(exc)
            try:
                refusal_kind = PrivateHistoryRefusalKind(type(exc).__name__)
            except ValueError as error:
                raise TypeError(
                    "private history raised an unrecognized refusal type: "
                    f"{type(exc).__name__}"
                ) from error
            refusal = PrivateHistoryAttemptRefusal(
                refusal_kind=refusal_kind,
                detail=message[:1000],
                detail_root=leaf_hash(
                    "lawvm.fi.private_history_refusal.v1",
                    {"kind": refusal_kind.value, "detail": message},
                ),
            )
            # The attempted build now supplies the cause of the missing history.
            # Keep the independent source-scope facts recorded after the first clause.
            _, separator, scope = evaluation.reason_code.partition(";")
            cause = refusal.detail or refusal.refusal_kind.value
            raise TransparentDirectSectionFamilyAssemblyRefusal(
                evaluation=replace(
                    evaluation,
                    private_history_refusal=refusal,
                    reason_code=(
                        f"selected_legal_state_cut_unavailable:private_history_refused:"
                        f"{cause}{separator}{scope}"
                    ),
                )
            ) from exc
        checked_original_expiry: "FixedTermExtraction | None" = None
        checked_seed_receipt: "GenesisBaseSeedProjectionReceipt | None" = None
        if private_history:
            if planned_genesis_origin is not None:
                if base_seed_crosswalk is None:
                    raise RuntimeError(
                        "planned genesis origin has no base-seed crosswalk"
                    )
                checked_seed_receipt = _planned_genesis_base_seed_projection_receipt(
                    base=base_ir,
                    ctx=plan.ctx,
                    statute_id=plan.parent_id,
                    base_date=base_date,
                    crosswalk=base_seed_crosswalk,
                    history=private_history[0],
                )
                evaluation = replace(
                    evaluation,
                    genesis_base_seed_projection_receipt=checked_seed_receipt,
                )
                # The source evaluation already prepared this existing
                # extraction from the same origin and crosswalk. Runtime sees
                # it only after this attempt's base-seed receipt succeeded.
                checked_original_expiry = (
                    evaluation.checked_original_fixed_term_expiry
                )
                if private_products is not None:
                    private_products = replace(
                        private_products,
                        genesis_base_seed_projection_receipt=checked_seed_receipt,
                    )
            receiving_input = (
                private_parent_receiving_inputs[0]
                if len(private_parent_receiving_inputs) == 1
                else None
            )
            receiving_subject = (
                private_products.verified_parent_receiving_subject
                if private_products is not None
                else None
            )
            if (
                receiving_subject is None
                and len(private_history) == 1
                and len(private_parent_receiving_inputs) == 1
            ):
                # The reduced path needs the admitted finish, not a PIT value.
                from lawvm.core.timeline import _admit_verified_parent_subject

                receiving_subject = _admit_verified_parent_subject(
                    private_history[0],
                    private_parent_receiving_inputs[0],
                    base=base_ir,
                    label_norm=fi_label_norm,
                )
                if private_products is None:
                    raise RuntimeError(
                        "verified parent admission lost its reduced products"
                    )
                private_products = replace(
                    private_products,
                    verified_parent_receiving_subject=receiving_subject,
                )
            evaluation = _evaluate_transparent_family_selected_state_admitted(
                evaluation,
                history=private_history[0],
                instant=horizon.materialize_as_of,
                receiving_input=receiving_input,
                receiving_base=base_ir if receiving_input is not None else None,
                receiving_subject=receiving_subject,
                label_norm=fi_label_norm,
                dated_context=plan.ctx if request.mode == "legal_pit" else None,
            )
        dated_custody = evaluation._checked_dated_cut_custody
        if read is not None and dated_custody is not None:
            dated_custody = replace(dated_custody, stock_section_read=read, stock_source_binding=expected_binding)
        ordinary_read = request.ordinary_dated_section_read
        if ordinary_read is not None and dated_custody is not None:
            dated_custody = replace(
                dated_custody, ordinary_dated_section_read=ordinary_read,
                original_fixed_term_expiry=checked_original_expiry,
                original_condition_receipt=checked_seed_receipt if ordinary_read.requires_conditioned_original_proof else None,
            )
        if (
            private_products is not None
            and evaluation.selected_legal_state_present
            and (
                type(evaluation.selected_legal_state_outcome) is MaterializationCompleted
                or type(evaluation.selected_legal_state_outcome) is AddressOccupancyMaterializationCompleted
            )
        ):
            served = evaluation.selected_legal_state_outcome
            if len(private_parent_check_results) == 1:
                request.signals.parent_receiving_check_result = (
                    private_parent_check_results[0]
                )
            if len(private_parent_receiving_inputs) == 1:
                request.signals.parent_receiving_input = (
                    private_parent_receiving_inputs[0]
                )
            from lawvm.core.address_closed_legal_state import (
                project_address_closed_value_to_ir_statute,
            )

            projected_statute = project_address_closed_value_to_ir_statute(
                selected_legal_state_positive_value(served.value)
            )
            if projected_statute.statute_id != request.parent_id:
                raise ValueError(
                    "selected-state full-work projection names a different work"
                )
            # The cut's served tree is the full-work projection, not the PIT
            # materializer. History was compiled once above. A full-products
            # request still keeps that compile's timelines.
            served_timelines = private_products.timelines
            population_timelines = served_timelines or {}
            served_spec = private_products.materialization_spec
            if request.build_full_products:
                from lawvm.finland.replay_products import MaterializationSpec

                selected_request = evaluation.selected_legal_state_request
                receiving_subject = (
                    selected_request.receiving_subject
                    if selected_request is not None
                    else None
                )
                if receiving_subject is None:
                    raise RuntimeError(
                        "selected-state full products lost verified parent receiving custody"
                    )
                # Keep the public/API timeline projection on the same
                # immutable receiving snapshot used by PIT and selection;
                # never reread the mutable compiler map at this consumer.
                served_timelines = dict(receiving_subject.serving_timelines)
                population_timelines = served_timelines
                if served_spec is None:
                    served_spec = MaterializationSpec(
                        as_of=horizon.materialize_as_of,
                    )
            elif evaluation.selected_legal_state_request is not None:
                selected_request = evaluation.selected_legal_state_request
                receiving_subject = selected_request.receiving_subject
                if receiving_subject is not None:
                    # The selected-state population is evidence for the
                    # completed value even when the public full-PIT facade is
                    # intentionally unbuilt. Keep it on the same owner
                    # snapshot without exposing those timelines as products.
                    population_timelines = dict(receiving_subject.serving_timelines)
            occupancy_outcome = (
                evaluation.selected_legal_state_occupancy_outcome
                if not evaluation.selected_legal_state_occupancy_check_violations
                else None
            )
            served_products = replace(
                private_products,
                materialized_state=private_products.replay_fold_state.with_ir(
                    projected_statute.body
                ),
                timelines=served_timelines,
                materialization_spec=served_spec,
                materialized_timeline_population=(
                    selected_legal_state_timeline_population_projection(
                        work_id=request.parent_id,
                        timelines=population_timelines,
                        as_of=horizon.materialize_as_of,
                    )
                ),
                materialization_stage=selected_legal_state_materialization_stage(
                    work_id=request.parent_id,
                    value=served.value,
                    outcome=served,
                ),
                selected_legal_state=served,
                _selected_legal_state_request=evaluation.selected_legal_state_request,
                _checked_dated_cut_custody=dated_custody,
                tombstones=selected_legal_state_tombstones(served.value),
                selected_legal_state_occupancy=occupancy_outcome,
                selected_legal_state_occupancy_check_violations=(
                    evaluation.selected_legal_state_occupancy_check_violations
                ),
                selected_legal_state_residuals=(
                    evaluation.outside_fragment_residuals
                ),
                selected_legal_state_documentary_residuals=(
                    evaluation.documentary_outside_value_residuals
                ),
            )
            request.signals.findings.extend(
                timeline_issues_to_findings(
                    served_products.materialization_issues
                )
            )
            # check_selected_legal_state is empty on this arm. The validator
            # still runs; its hits are findings on the projection below and
            # do not withhold the cut.
            if evaluation.selected_legal_state_check_violations:
                raise RuntimeError(
                    "completed selected-state cut retained checker violations"
                )
            validate_replay_products(
                plan.ctx,
                served_products,
                statute_id=request.parent_id,
                deep_materialization_check=False,
            )
            served_products = project_replay_products(
                ReplayProductProjectionRequest(
                    ctx=plan.ctx,
                    products=served_products,
                    parent_id=request.parent_id,
                    replay_findings=request.signals.findings,
                    replay_meta_out=request.replay_meta_out,
                    replay_print=request.replay_print,
                    debug_enabled=request.debug_enabled,
                    debug_log=request.debug_log,
                )
            )
            served_products._checked_original_fixed_term_expiry = checked_original_expiry
            if ordinary_read is not None and dated_custody is not None and dated_custody.original_condition_receipt is not None:
                # The cut checker used the very history checked against the seed
                # receipt above. Retain the joined result on the original selector
                # before the replay return can be reassembled by a caller.
                if ordinary_read._conditioned_original.cut is not None:
                    from lawvm.finland.checked_permanent_section_read import CheckedPermanentSectionUnavailable

                    raise CheckedPermanentSectionUnavailable("checked_condition_genesis_custody_unavailable")
                ordinary_read._conditioned_original.cut = dated_custody
            return served_products
    refuse_protected_transparent_family_assembly(evaluation)
    if request.ordinary_dated_section_read is not None:
        from lawvm.finland.checked_permanent_section_read import CheckedPermanentSectionUnavailable

        raise CheckedPermanentSectionUnavailable(evaluation.reason_code)
    parent_check_results: list[FinlandParentCompositionReceivingCheckResult] = []
    parent_receiving_inputs: list[TimelineParentCompositionReceivingInput] = []
    try:
        products = _build_products(
            build_full_products=request.build_full_products,
            parent_check_result_out=parent_check_results,
            parent_receiving_input_out=parent_receiving_inputs,
            base_date=base_date,
        )
    finally:
        if parent_check_results or parent_receiving_inputs:
            if len(parent_check_results) != 1:
                raise RuntimeError(
                    "parent compiler refinement produced partial result custody"
                )
            parent_result = parent_check_results[0]
            if type(parent_result) is FinlandParentOutsideCompositionAgreement:
                if parent_receiving_inputs:
                    raise RuntimeError(
                        "Outside parent arm retained unexpected Core receiving inputs"
                    )
                request.signals.parent_receiving_check_result = parent_result
                request.signals.parent_receiving_disagreement = None
                request.signals.parent_receiving_input = None
            elif type(parent_result) is FinlandParentOutsideCompositionDisagreement:
                if parent_receiving_inputs:
                    raise RuntimeError(
                        "Outside parent disagreement retained unexpected Core inputs"
                    )
                request.signals.parent_receiving_check_result = parent_result
                request.signals.parent_receiving_disagreement = None
                request.signals.parent_receiving_input = None
            elif type(parent_result) is FinlandParentOutsideOrdinaryCompositionAgreement:
                if len(parent_receiving_inputs) != 1:
                    raise RuntimeError(
                        "Outside-ordinary parent arm requires exactly one Core receiving input"
                    )
                request.signals.parent_receiving_check_result = parent_result
                request.signals.parent_receiving_disagreement = None
                request.signals.parent_receiving_input = parent_receiving_inputs[0]
            elif type(parent_result) is FinlandParentOutsideOrdinaryCompositionDisagreement:
                if parent_receiving_inputs:
                    raise RuntimeError(
                        "Outside-ordinary parent disagreement retained unexpected Core inputs"
                    )
                request.signals.parent_receiving_check_result = parent_result
                request.signals.parent_receiving_disagreement = None
                request.signals.parent_receiving_input = None
            elif type(parent_result) is FinlandParentCompositionReceivingAgreement:
                if len(parent_receiving_inputs) != 1:
                    raise RuntimeError(
                        "checked parent arm requires exactly one Core receiving input"
                    )
                request.signals.parent_receiving_check_result = parent_result
                request.signals.parent_receiving_disagreement = None
                request.signals.parent_receiving_input = parent_receiving_inputs[0]
            elif type(parent_result) is FinlandParentCompositionReceivingDisagreement:
                if len(parent_receiving_inputs) > 1:
                    raise RuntimeError(
                        "checked parent disagreement retained multiple Core inputs"
                    )
                request.signals.parent_receiving_check_result = parent_result
                request.signals.parent_receiving_disagreement = parent_result
                request.signals.parent_receiving_input = (
                    parent_receiving_inputs[0] if parent_receiving_inputs else None
                )
            else:
                raise TypeError(
                    "parent compiler refinement returned an unknown FI result"
                )
    request.signals.findings.extend(
        timeline_issues_to_findings(products.materialization_issues)
    )
    products = _normalize_product_trees(products)
    products = _apply_law_level_patches_if_needed(products, request)
    projected_materialized_ir = project_materialized_provisions_wrapper(
        products.materialized_state.ir,
        products.replay_fold_state.ir,
    )
    if projected_materialized_ir is not products.materialized_state.ir:
        request.signals.findings.append(
            materialized_provisions_wrapper_projection_finding(
                source_statute=request.parent_id,
                witness_rule_id=_FI_MATERIALIZED_PROVISIONS_WRAPPER_PROJECTION_RULE,
            )
        )
        products.materialized_state = products.materialized_state.with_ir(
            projected_materialized_ir
        )
    if request.build_full_products:
        if request.replay_meta_out is not None and (
            fi_timeline_invariants_opt_in_enabled()
            or fi_bench_timeline_invariants_enabled(diagnostic_replay=not request.quiet)
        ):
            request.replay_meta_out["enable_timeline_invariants"] = True
        products = project_replay_products(
            ReplayProductProjectionRequest(
                ctx=plan.ctx,
                products=products,
                parent_id=request.parent_id,
                replay_findings=request.signals.findings,
                replay_meta_out=request.replay_meta_out,
                replay_print=request.replay_print,
                debug_enabled=request.debug_enabled,
                debug_log=request.debug_log,
            )
        )
    split_materialized_ir = _split_operatives_from_attachments_wrapper(
        products.materialized_state.ir,
        products.replay_fold_state.ir,
    )
    if split_materialized_ir is not products.materialized_state.ir:
        request.signals.findings.append(
            materialized_attachments_wrapper_split_finding(
                source_statute=request.parent_id,
                moved_section_labels=_split_provisions_section_labels(split_materialized_ir),
                witness_rule_id=_FI_MATERIALIZED_ATTACHMENTS_WRAPPER_SPLIT_RULE,
            )
        )
        products.materialized_state = products.materialized_state.with_ir(split_materialized_ir)
    if (
        plan.expression_lane is not None
        and plan.expression_lane.payload_language.value == "sv"
    ):
        resolved_operations = tuple(
            operation
            for stage in request.signals.canonical_op_stages
            for operation in stage.value
        )
        terminal_account = build_fi_sv_effect_terminal_account(
            legal_operations=tuple(request.capture_sinks.legal_operations or ()),
            resolved_operations=resolved_operations,
            source_effects=tuple(products.source_effects),
            canonical_op_residuals=tuple(
                residual
                for stage in request.signals.canonical_op_stages
                for residual in stage.residuals
            ),
            observations=tuple(request.signals.elaboration_observations),
            findings=tuple(request.signals.findings),
        )
        terminal_coverage = assess_fi_sv_effect_terminal_coverage(
            legal_operations=tuple(request.capture_sinks.legal_operations or ()),
            resolved_operations=resolved_operations,
            source_effects=tuple(products.source_effects),
            canonical_op_residuals=tuple(
                residual
                for stage in request.signals.canonical_op_stages
                for residual in stage.residuals
            ),
            observations=tuple(request.signals.elaboration_observations),
            findings=tuple(request.signals.findings),
            terminals=terminal_account,
        )
        request.signals.elaboration_observations.extend(
            cast(dict[str, object], row.to_observation()) for row in terminal_account
        )
        request.signals.elaboration_observations.append(
            cast(
                dict[str, object],
                terminal_coverage.to_observation(source_statute=request.parent_id),
            )
        )
        products = replace(
            products,
            fi_sv_effect_terminal_account=terminal_account,
            fi_sv_effect_terminal_coverage=terminal_coverage,
        )
    return products


def _project_final_cross_act_commencement_changes(
    request: ReplayProductAssemblyRequest,
) -> None:
    """Bind route-deferred candidates against the final canonical op stream."""

    candidates = tuple(
        row
        for row in request.signals.commencement_expiry_overrides
        if row.cross_act_candidate is not None
    )
    if not candidates:
        return
    canonical_ops = tuple(request.capture_sinks.legal_operations or ())
    disposition_overrides: list[EffectLifecycleOverride] = []
    for candidate_row in candidates:
        candidate = candidate_row.cross_act_candidate
        if candidate is None:
            raise ValueError("typed cross-act candidate disappeared")
        disposition = check_cross_act_commencement_candidate(
            candidate,
            target_statute=request.parent_id,
            canonical_ops=canonical_ops,
            canonical_op_stages=tuple(
                request.signals.canonical_op_stages
            ),
            mutation_events=tuple(request.signals.mutation_events),
            temporal_events=tuple(request.signals.temporal_events),
        )
        disposition_row = (
            EffectLifecycleOverride.from_cross_act_disposition(
                disposition
            )
        )
        if disposition_row not in request.signals.commencement_expiry_overrides:
            request.signals.commencement_expiry_overrides.append(
                disposition_row
            )
        disposition_overrides.append(disposition_row)
        request.signals.findings.append(
            Finding(
                kind=(
                    "APPLY.PENDING_AMENDMENT_COMPOSED_ON_PROCESSED_TARGET"
                    if disposition.accepted
                    else "APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED"
                ),
                role=(
                    "observation"
                    if disposition.accepted
                    else "obligation"
                ),
                stage="finland.replay_product_assembly.cross_act_commencement",
                detail={
                    "message": (
                        "Cross-act commencement candidate accepted by the "
                        "final canonical-operation validator."
                        if disposition.accepted
                        else "Cross-act commencement candidate rejected by "
                        "the final canonical-operation validator."
                    ),
                    **disposition.to_meta_row(),
                },
                source_statute=candidate.change.source_ref,
                blocking=not disposition.accepted,
            )
        )
    lifecycle_projection = build_finland_effect_lifecycle(
        target_statute=request.parent_id,
        canonical_ops=canonical_ops,
        temporal_events=tuple(request.signals.temporal_events),
        lifecycle_overrides=tuple(disposition_overrides),
        known_source_effects=tuple(request.signals.source_effects),
        canonical_op_stages=tuple(request.signals.canonical_op_stages),
        mutation_events=tuple(request.signals.mutation_events),
    )
    source_effects = lifecycle_projection.source_effects
    relations = lifecycle_projection.relations
    lifecycle_events = lifecycle_projection.lifecycle_events
    append_unique_effect_refs(
        request.signals.source_effects,
        source_effects,
        subject="final cross-act commencement projection",
    )
    append_unique_effect_relations(
        request.signals.effect_relations,
        relations,
        subject="final cross-act commencement projection",
    )
    append_unique_effect_lifecycle_events(
        request.signals.effect_lifecycle_events,
        lifecycle_events,
        subject="final cross-act commencement projection",
    )


def _base_chapter_expiries_from_base(
    base_xml_bytes: bytes,
    replay_print: Callable[[str], None],
) -> dict[str, str]:
    base_tree = parse_corpus_xml(base_xml_bytes)
    chapter_expiry = _chapter_expiry_from_base(base_tree)
    if chapter_expiry is None:
        return {}
    chapter_label, chapter_date = chapter_expiry
    replay_print(f"  base chapter expiry: luku {chapter_label} -> {chapter_date.isoformat()}")
    return {chapter_label: chapter_date.isoformat()}


def _normalize_product_trees(products: ReplayProducts) -> ReplayProducts:
    return replace(
        products,
        replay_fold_state=products.replay_fold_state.with_ir(
            hoist_trailing_wrapup_ir(products.replay_fold_state.ir)
        ),
        materialized_state=products.materialized_state.with_ir(
            hoist_trailing_wrapup_ir(products.materialized_state.ir)
        ),
    )


def _split_provisions_section_labels(ir: IRNode) -> tuple[str, ...]:
    for child in ir.children:
        if child.attrs.get("name") != "statuteProvisionsWrapper":
            continue
        labels = [
            str(grandchild.label)
            for grandchild in child.children
            if _is_section_node(grandchild)
            if str(grandchild.label or "")
        ]
        return tuple(labels)
    return ()


def _is_section_node(node: IRNode) -> bool:
    kind = node.kind
    return kind is IRNodeKind.SECTION or str(kind) == "section"


def _apply_law_level_patches_if_needed(
    products: ReplayProducts,
    request: ReplayProductAssemblyRequest,
) -> ReplayProducts:
    if not request.capture_sinks.legal_operations or not request.build_full_products:
        return products
    law_level_patches = AmendmentOp.extract_law_level_text_patches(
        request.capture_sinks.legal_operations
    )
    if not law_level_patches:
        return products
    request.replay_print(
        f"  Applying {len(law_level_patches)} law-level text replacement(s)"
    )
    patched_ir, observations = _apply_law_level_text_patches_with_observations(
        products.materialized_state.ir,
        law_level_patches,
    )
    if request.capture_sinks.text_patch_observations is not None:
        request.capture_sinks.text_patch_observations.extend(observations)
    products.materialized_state = products.materialized_state.with_ir(patched_ir)
    products = replace(
        products,
        law_level_text_patch_observations=tuple(
            request.capture_sinks.text_patch_observations or ()
        ),
    )
    return products
