"""Finnish replay adapter for transition-graph exports."""
from typing import Any

from lawvm.core.compile_result import SourcePathology
from lawvm.substrate.transition_graph_replay import (
    ReplayBundle,
    ReplayMaterializationCache,
    compute_change_dates,
    resolve_commencement_date,
)
from lawvm.substrate.transition_graph_export_profile import TransitionGraphExportProfile
from lawvm.finland.expression_lane import FinlandExpressionLane

def clear_fi_transition_graph_task_caches() -> None:
    """Release FI replay-local indexes after one export task.

    The normal replay entrypoint already invokes these hooks in its own
    ``finally`` block.  The exporter calls this second, explicit task-boundary
    hook so teardown also covers failures in post-replay materialization and
    keeps the serial (workers=1) exporter path safe.
    """
    from lawvm.finland.replay_cache_scope import clear_fi_replay_local_caches
    from lawvm.finland.source_model import clear_source_model_detached_caches

    clear_fi_replay_local_caches()
    clear_source_model_detached_caches()


def run_fi_transition_graph_replay(
    statute_id_yearnum: str,
    *,
    profile: TransitionGraphExportProfile,
    expression_lane: FinlandExpressionLane | None = None,
    as_of: str = "9999-12-31",
) -> ReplayBundle:
    """Run the Finnish engine once and capture L2 ops plus timelines.

    ``expression_lane`` is optional so the ordinary Finnish export remains
    unchanged.  The FI→SV viewer export uses the existing witnessed bilingual
    source-pair seam; it does not introduce a second replay kernel.

    ``as_of`` selects the checked replay instant. It defaults to the historical
    final horizon. The certificate boundary writer passes its declared boundary
    date so every materialization borrows the checked inputs for that exact
    instant instead of relabeling the final-horizon subject.
    """
    from lawvm.finland.replay_capture import ReplayLegalOperationCaptureList
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks, call_replay_xml

    lo_ops: list[Any] = ReplayLegalOperationCaptureList()
    replay_findings: list[Any] = []
    failed_ops: list[Any] = []
    source_pathologies: list[SourcePathology] = []
    far_result = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id=statute_id_yearnum,
            mode="legal_pit",
            as_of=as_of,
            quiet=True,
            expression_lane=expression_lane,
        ),
        sinks=ReplayXmlSinks(
            lo_ops_out=lo_ops,
            findings_out=replay_findings,
            failed_ops_out=failed_ops,
            source_pathologies_out=source_pathologies,
        ),
    )
    timelines = far_result.timelines or {}
    commencement = resolve_commencement_date(timelines, profile=profile)
    change_dates = compute_change_dates(
        timelines, profile=profile, resolved_commencement=commencement,
    )
    # A bilingual viewer export may deliberately continue past an amendment
    # whose payload-language source is absent.  Keep that effective date on the
    # shared work clock even though no replay transition can be certified for
    # it; the exporter/viewer will render an explicit source gap rather than
    # silently compressing the interval away.
    gap_dates: set[str] = set()
    for pathology in source_pathologies:
        if pathology.code != "fi.expression_lane.amendment_payload_source_gap":
            continue
        effective_date = pathology.detail.get("effective_date", "")
        if effective_date:
            gap_dates.add(str(effective_date))
    change_dates = sorted({*change_dates, *(date for date in gap_dates if date)})
    return ReplayBundle(
        statute_id=profile.canonical_statute_id(statute_id_yearnum),
        engine_id=statute_id_yearnum,
        title=far_result.title,
        result=far_result,
        lo_ops=lo_ops,
        timelines=timelines,
        change_dates=change_dates,
        commencement_date=commencement or None,
        # ``ReplayXmlSinks.findings_out`` is a legacy side-channel.  The
        # replay entrypoint deliberately applies its final evidence filters
        # after product assembly and carries that authoritative ledger on the
        # typed result.  Exporting the side-channel alone therefore loses
        # process/source findings (including FI/SV structure-divergence
        # observations) from the transition-graph evidence surface.
        replay_findings=list(far_result.findings),
        failed_ops=failed_ops,
        source_pathologies=source_pathologies,
    )


class FiRematerializationSubjectRefusal(ValueError):
    """A retained influence-bearing subject must not be rebuilt or projected."""


def fi_replay_subject_for_instant(bundle: ReplayBundle, as_of: str):
    """Return the carried products for this instant, or None if a rebuild is allowed.

    ``None`` keeps the caller's existing ``build_replay_products`` arguments.
    A retained required-effect influence account is not rebuilt for a different
    instant or for a missing materialized-timeline population.
    """
    from lawvm.finland.replay_products import ReplayProducts, MaterializationSpec, _fi_timeline_presentation_context
    from lawvm.finland.statute_id import engine_statute_id

    products = bundle.result.products
    if type(products) is not ReplayProducts:
        raise TypeError(
            "fi replay subject requires an exact ReplayProducts "
            f"(got {type(products).__name__})"
        )
    population = products.materialized_timeline_population
    influence = products.required_effect_influence_account
    from lawvm.core.timeline_selection import TimelineRawQueryObservation, TimelineRawQueryRejection

    if type(population) in {TimelineRawQueryObservation, TimelineRawQueryRejection}:
        request = population.request
        spec = products.materialization_spec
        if (type(spec) is MaterializationSpec and request.query.instant == as_of == spec.as_of
            and request.query.query_type.value == spec.query_type
            and request.query.affected_work_id == engine_statute_id(bundle.engine_id)
            and products.timelines is not None and request.presentation_context_root is not None):
            context, _migration = _fi_timeline_presentation_context(
                statute_id=request.query.affected_work_id, timelines=products.timelines,
                migration_events=products.migration_events, materialization_spec=spec,
                query_type=spec.query_type, as_of=spec.as_of,
                pit_input_source="raw" if spec.lineage_mode == "raw_with_migrations" else "rekeyed",
                pit_input_adjustment=spec.pit_input_adjustment,
            )
            if context == request.presentation_context_root:
                return products
    elif population is not None and population.as_of == as_of:
        return products
    if influence is not None:
        raise FiRematerializationSubjectRefusal(
            "the rematerialization will not rebuild a different subject while "
            "required-effect influence is retained"
        )
    return None


def materialize_fi_transition_graph_tree(
    bundle: ReplayBundle,
    as_of: str,
    materialization_cache: ReplayMaterializationCache,
):
    """Materialize the Finnish replay products at one point in time.

    The same instant reuses the carried tree. A nonpositive influence-bearing
    materialization is not projected as the legal tree. A different subject is
    rebuilt only when no required-effect influence account is retained.
    """
    subject = fi_replay_subject_for_instant(bundle, as_of)
    if subject is not None:
        if subject.required_effect_influence_account is None:
            return subject.materialized_state.ir
        stage = subject.materialization_stage
        if (
            stage is not None
            and stage.coverage.violation == 0
            and not stage.has_blocking_residual()
        ):
            return subject.materialized_state.ir
        raise FiRematerializationSubjectRefusal(
            "the transition-graph tree will not project a nonpositive "
            "influence-bearing materialization as the legal tree"
        )

    from lawvm.finland.replay_products import build_replay_products

    result = bundle.result
    products = build_replay_products(
        ctx=result.ctx,
        statute_id=bundle.engine_id,
        replay_fold_state=result.products.replay_fold_state,
        lo_ops_out=bundle.lo_ops,
        as_of=as_of,
        expires_as_of=as_of,
        synthesize_repeal_placeholders=True,
        temporal_events=result.products.temporal_events,
        migration_events=result.products.migration_events,
        fold_backfill_preview_cache=materialization_cache.entry_cache,
    )
    return products.materialized_state.ir
