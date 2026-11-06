import copy
import datetime as dt
import hashlib
from collections.abc import Mapping
from contextlib import redirect_stdout
from dataclasses import dataclass, fields, replace as dc_replace
from io import StringIO
import os
from pathlib import Path
from typing import Any, cast

import lxml.etree as etree
import pytest

from lawvm.corpus_store import resolve_farchive_path
import lawvm.core.timeline as timeline_module
from lawvm.core.invariant_profiles import structural_product_hierarchical_profile
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.ir import IRStatute
from lawvm.core.ir import LegalAddress
from lawvm.core.ir import OperationSource
from lawvm.core.ir import ProvisionTimeline
from lawvm.core.ir import ProvisionVersion
from lawvm.core.effect_lifecycle import (
    EffectLifecycleEvent,
    EffectRef,
    EffectRelation,
    SourceInstrumentRef,
    SourceProvisionRef,
)
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.compile_result import SourcePathology
from lawvm.core.tree_ops import check_invariants
from lawvm.core.ir import LegalOperation
from lawvm.core.ir import TargetVersionDependency
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.phase_result import Finding
from lawvm.core.stage_result import StageResult
from lawvm.finland.replay_products import FiMaterializedTimelinePopulationProjection
from lawvm.core.provenance import MigrationEvent
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.operation_calculus import project_operation_identity_population
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.temporal import (
    TemporalEvent,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.finland.apply import apply_op
from lawvm.finland.frontend_compile import normalize_and_compile_ops
from lawvm.finland.compile_amendment import compile_amendment_ops
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.consolidated_store import pin_selection_as_of
from lawvm.finland.corpus import get_corpus
from lawvm.finland.metadata import get_johtolause
from lawvm.finland.kumotaan import (
    KumotaanSubsectionTarget,
    _extract_kumotaan_subsection_targets,
)
from lawvm.finland.kumotaan_replay import (
    FI_RECOVERY_PURE_KUMOTAAN_SUBSECTION_REPEAL_RULE_ID,
    _inject_pure_kumotaan_subsection_repeal_ops,
)
from lawvm.finland.process_temporal_postprocessing import (
    FI_KUMOTAAN_NUMERIC_RANGE_SUFFIX_MEMBERSHIP_RULE_ID,
)
from tests.corpus_pin_helpers import replay_xml_for_test
from lawvm.core.timeline import compile_timelines
from lawvm.core.timeline import materialize_pit_ex
from lawvm.core.timeline import select_active_version
from lawvm.core.timeline import materialize_pit
from lawvm.core.timeline_occurrence import (
    _closed_address_projection_value,
    _full_provision_version_projection,
)
from lawvm.core.timeline_results import (
    MaterializationLineagePlan,
    TimelineParentCompositionReceivingInput,
    Timelines,
    TombstoneRecord,
)
from lawvm.core.write_receipt import DivergenceKind, WriteReceipt
from lawvm.tools.section_keys import extract_ir_sections
from lawvm.finland.replay_products import ReplayProducts, aggregate_canonical_op_stage
from lawvm.finland.replay_products import FinlandLineageBridgeClassification
from lawvm.finland.replay_products import _MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR
from lawvm.finland.replay_products import _reconcile_materialized_fold_hcontainer_sections
from lawvm.finland.replay_products import _restore_replay_fold_repeal_placeholders
from lawvm.finland.replay_products import _prove_vts_repeal_placeholder_projections
from lawvm.finland.replay_products import _rekey_timelines_with_migration_events
from lawvm.finland.replay_products import _project_fi_migration_events_to_ir_storage
from lawvm.finland.replay_products import _renumber_source_prefix_may_match_cached
from lawvm.finland.replay_products import _classify_finland_lineage_bridge
from lawvm.finland.replay_products import _select_pit_lineage_inputs
from lawvm.finland.replay_products import _temporal_events_from_lo_ops
from lawvm.finland.replay_products import _merge_temporal_events
from lawvm.finland.replay_products import (
    _build_parent_compiler_temporal_event_occurrence_rows,
)
from lawvm.finland.replay_products import build_replay_products
from lawvm.finland.replay_products import fi_product_tree_invariant_dicts
from lawvm.finland.replay_products import project_materialized_provisions_wrapper
from lawvm.finland.replay_products import validate_replay_products
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.source_revision_physical_occurrence import FinlandPhysicalOccurrenceDisposition
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.finland.scope import (
    SourceDescendantScopeResult,
    source_descendant_scope_result_is_well_formed,
)
from lawvm.finland.replay_fold_projection import ReplayFoldProjectionRequest, project_replay_fold
from lawvm.finland.replay_history_emission import (
    FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID,
)
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.process_acquisition import FiSourceWitnessProjection
from lawvm.finland.source_group_binding import FiSourceGroupBinding
from lawvm.finland.ordinary_candidate_population import (
    FiOrdinaryCandidateDossier,
    FiOrdinaryCandidateDossierRejection,
)
from lawvm.finland.ops import FailedOp, ResolvedOp
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.johtolause.totality import ParseTotalityPolicy
from lawvm.core.timeline_addresses import _retarget_root_node
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.finland.apply_loop_state import (
    FI_TIMELINE_HISTORY_RECOGNIZER_EFFECT_COALESCENCE_FINDING_KIND,
    FI_TIMELINE_HISTORY_SNAPSHOT_OWNERSHIP_ASYMMETRY_FINDING_KIND,
    FI_TIMELINE_HISTORY_SOURCE_COMPLETE_SCAFFOLD_MERGE_FINDING_KIND,
    FinlandTimelineHistoryMigrationSubject,
    finland_timeline_history_migration_manifest,
)
from tests.corpus_pin_helpers import pinned_replay
from tests.test_frontend_compatibility_manifest_liveness import (
    CompatibilityLane,
    CompatibilityManifestEntry,
    CompatibilityManifestReachabilityWitness,
    require_compatibility_manifest_reachability,
)
from lawvm.finland.statute import ReplayResult, ReplayState, StatuteContext
from lawvm.finland.xml_ir import fi_xml_to_ir_node
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from tests.test_fi_checked_transition_history_ingress_check import (
    _ParentReceivingPositiveWitness,
    _build_parent_mixed_five_positive_witness,
)


def test_reduced_assembly_is_neutral_to_compiled_output_sink_presence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Synthetic upstream rows drive real assembly and Core, not source parsing.

    Source bytes must independently establish outside-family membership for the
    transparent direct-section route so the gate continues and these Core
    neutrality assertions still run. Unknown/empty topology remains a separate
    protective-refusal obligation.
    """
    from lawvm.core import timeline as _timeline
    from lawvm.finland import replay_product_assembly as _assembly
    from lawvm.finland.ops import ReplayProfile, get_replay_profile
    from lawvm.finland.replay_capture import (
        ReplayCaptureRequest,
        resolve_replay_capture_sinks,
    )
    from lawvm.finland.replay_pipeline import ReplayPlan, ReplaySignalBuffers
    from lawvm.finland.replay_product_assembly import (
        ReplayProductAssemblyRequest,
        assemble_replay_products,
    )

    source_id = "2005/886"
    parent_id = "synthetic/replay-capture-neutrality"
    cutoff = dt.date(2005, 11, 11)
    compiled_row: dict[str, object] = {
        "source_statute": source_id,
        "action": "repeal",
    }
    output_prefix: dict[str, object] = {"caller": "prefix"}
    compiled_output = [output_prefix]
    outside_family_bytes = get_corpus().read_source("2002/1248")
    assert outside_family_bytes is not None
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="19", text="Synthetic section 19"),),
    )
    ctx = StatuteContext(
        id=parent_id,
        title="Synthetic capture witness",
        base_ir=body,
        base_xml_bytes=outside_family_bytes,
    )
    plan = ReplayPlan(
        parent_id=parent_id,
        replay_mode="official_consolidation",
        replay_profile=ReplayProfile(
            mode="official_consolidation",
            synthesize_repeal_placeholders=True,
            replace_same_numbered_section_insert=True,
            replace_same_numbered_container_insert=True,
            normalize_replay_text=False,
        ),
        ctx=ctx,
        initial_state=ReplayState(ir=body),
        amendment_records=[{
            "statute_id": source_id,
            "included": True,
            "effective_date": dt.date(2006, 1, 1),
            "issue_date": cutoff,
        }],
        amendment_ids=[source_id],
        cutoff_date=cutoff,
        oracle_version_amendment_id=source_id,
        oracle_suspect="",
    )
    repeal = LegalOperation(
        op_id="synthetic_repeal_section_19",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "19"),)),
        source=OperationSource(statute_id=source_id, effective="2006-01-01"),
    )

    def request_for(output: list[dict[str, object]] | None) -> ReplayProductAssemblyRequest:
        capture = resolve_replay_capture_sinks(ReplayCaptureRequest(
            compiled_ops_out=output,
            lo_ops_out=None,
            failed_ops_out=None,
            build_full_products=False,
        ))
        assert capture.compiled_ops is not None
        capture.compiled_ops.append(dict(compiled_row))
        assert capture.legal_operations is not None
        capture.legal_operations.append(repeal)
        signals = ReplaySignalBuffers.empty()
        signals.temporal_events.append(TemporalEvent(
            event_id="capture-neutrality-missing-operation",
            kind="commence",
            effective="2006-01-01",
            scope=TemporalScope(
                target_statute=parent_id,
                exact_addresses=(LegalAddress(path=(("section", "19"),)),),
            ),
            source=OperationSource(statute_id=source_id, effective="2006-01-01"),
            target_operation=TemporalOperationSelector(
                source_statute=source_id,
                operation_id="missing-op",
            ),
        ))
        return ReplayProductAssemblyRequest(
            parent_id=parent_id,
            mode="official_consolidation",
            as_of=None,
            profile=get_replay_profile("legal_pit"),
            plan=plan,
            corpus=None,
            oracle_selector=None,
            replay_fold_state=ReplayState(ir=body),
            capture_sinks=capture,
            signals=signals,
            build_full_products=False,
            strict_johto_temporal=False,
            replay_meta_out=None,
            replay_print=lambda _message: None,
            debug_enabled=False,
            debug_log=lambda _label, _value: None,
        )

    requests = (request_for(None), request_for(compiled_output))
    real_horizon = _assembly.choose_replay_horizon
    real_compile = _timeline.compile_timelines_ex
    horizon_inputs = []
    horizons = []
    compile_operations = []
    compile_results = []

    def horizon_spy(request: Any) -> Any:
        horizon_inputs.append(tuple(request.compiled_ops))
        result = real_horizon(request)
        horizons.append(result)
        return result

    def compile_spy(base: Any, ops: Any, *args: Any, **kwargs: Any) -> Any:
        compile_operations.append(tuple(ops))
        result = real_compile(base, ops, *args, **kwargs)
        compile_results.append(result)
        return result

    monkeypatch.setattr(_assembly, "choose_replay_horizon", horizon_spy)
    monkeypatch.setattr(_timeline, "compile_timelines_ex", compile_spy)
    products = tuple(assemble_replay_products(request) for request in requests)
    assert horizon_inputs == [(compiled_row,), (compiled_row,)]
    assert horizons[0] == horizons[1]
    assert horizons[0].materialize_as_of == cutoff.isoformat()
    assert horizons[0].expires_as_of == cutoff.isoformat()
    assert compile_operations == [(repeal,), (repeal,)]
    assert compile_operations[0][0].provenance_tags == ()
    assert compile_results[0].issues == compile_results[1].issues
    for compiled in compile_results:
        assert sum(
            issue.kind == "temporal_operation_selector_unmatched"
            for issue in compiled.issues
        ) == 1
    first, second = (product.absence_admission_context for product in products)
    assert first is not None and second is not None
    assert first.input_account.account_root == second.input_account.account_root
    assert first.input_account.operation_root == second.input_account.operation_root
    assert first.accepted_operation_root == second.accepted_operation_root
    assert first.compile_context_root == second.compile_context_root
    assert first.operations == second.operations == (repeal,)
    assert products[0].timelines is products[1].timelines is None
    assert products[0].materialization_spec is products[1].materialization_spec is None
    assert products[0].materialization_issues == products[1].materialization_issues
    for request, product in zip(requests, products, strict=True):
        assert sum(
            issue.kind == "temporal_operation_selector_unmatched"
            for issue in product.materialization_issues
        ) == 1
        assert any(
            finding.kind == "TIME.TIMELINE_EXECUTION_ISSUE"
            and finding.detail["rule_id"] == "timeline.temporal_operation_selector_unmatched"
            for finding in request.signals.findings
        )
    assert compiled_output == [output_prefix]
    for request in requests:
        assert request.capture_sinks.export_legacy_destinations() == ()
    assert compiled_output == [output_prefix, compiled_row]


def test_unknown_topology_assembly_refusal_is_neutral_to_compiled_output_sink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty owned bytes remain protective UNKNOWN; sink presence must not diverge."""
    from lawvm.finland import replay_product_assembly as assembly_module
    from lawvm.finland.ops import get_replay_profile
    from lawvm.finland.replay_capture import (
        ReplayCaptureRequest,
        resolve_replay_capture_sinks,
    )
    from lawvm.finland.replay_pipeline import ReplayPlan, ReplaySignalBuffers
    from lawvm.finland.replay_product_assembly import (
        ReplayProductAssemblyRequest,
        assemble_replay_products,
    )
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
        TransparentFamilyAdmissionDisposition,
        TransparentFamilyRouteMembership,
    )

    parent_id = "synthetic/unknown-topology-sink-neutrality"
    body = IRNode(kind=IRNodeKind.BODY)
    ctx = StatuteContext(
        id=parent_id,
        title=parent_id,
        base_ir=body,
        base_xml_bytes=b"<body/>",
    )
    plan = ReplayPlan(
        parent_id=parent_id,
        replay_mode="legal_pit",
        replay_profile=get_replay_profile("legal_pit"),
        ctx=ctx,
        initial_state=ReplayState(ir=body),
        amendment_records=[],
        amendment_ids=[],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    empty_insp = cast(
        Any,
        type(
            "Insp",
            (),
            {
                "locator": "",
                "version_tag": "",
                "manifestation_digest": "",
                "oracle_version_amendment_id": "",
                "cutoff_date": None,
            },
        )(),
    )
    monkeypatch.setattr(
        assembly_module, "get_consolidated_oracle_inspection", lambda *a, **k: empty_insp
    )
    monkeypatch.setattr(
        assembly_module,
        "get_consolidated_oracle_absent_repeal_target_versions",
        lambda *a, **k: set(),
    )
    monkeypatch.setattr(
        assembly_module,
        "get_consolidated_oracle_reflected_section_original_versions",
        lambda *a, **k: {},
    )
    monkeypatch.setattr(
        assembly_module,
        "get_consolidated_oracle_single_future_repeal_overlay_versions",
        lambda *a, **k: set(),
    )
    monkeypatch.setattr(
        assembly_module,
        "get_consolidated_oracle_reflected_section_versions",
        lambda *a, **k: {},
    )
    monkeypatch.setattr(
        assembly_module, "_base_chapter_expiries_from_base", lambda *a, **k: {}
    )

    def _request(output: list[dict[str, object]] | None) -> ReplayProductAssemblyRequest:
        capture = resolve_replay_capture_sinks(
            ReplayCaptureRequest(
                compiled_ops_out=output,
                lo_ops_out=None,
                failed_ops_out=None,
                build_full_products=False,
            )
        )
        return ReplayProductAssemblyRequest(
            parent_id=parent_id,
            mode="legal_pit",
            as_of="2024-01-01",
            profile=get_replay_profile("legal_pit"),
            plan=plan,
            corpus=None,
            oracle_selector=None,
            replay_fold_state=plan.initial_state,
            capture_sinks=capture,
            signals=ReplaySignalBuffers.empty(),
            build_full_products=False,
            strict_johto_temporal=False,
            replay_meta_out=None,
            replay_print=lambda _message: None,
            debug_enabled=False,
            debug_log=lambda _label, _value: None,
        )

    refusals: list[TransparentDirectSectionFamilyAssemblyRefusal] = []
    sink_variants: tuple[list[dict[str, object]] | None, ...] = (
        None,
        [{"caller": "prefix"}],
    )
    for output in sink_variants:
        with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as raised:
            assemble_replay_products(_request(output))
        refusals.append(raised.value)
    first, second = refusals
    assert first.evaluation.route is TransparentFamilyRouteMembership.UNKNOWN
    assert second.evaluation.route is TransparentFamilyRouteMembership.UNKNOWN
    assert (
        first.evaluation.admission
        is second.evaluation.admission
        is TransparentFamilyAdmissionDisposition.UNAVAILABLE
    )
    assert first.evaluation.reason_code == second.evaluation.reason_code


@dataclass(frozen=True, slots=True)
class _ParentProductsBoundaryInputs:
    context: StatuteContext
    replay_state: ReplayState
    receiving_input: TimelineParentCompositionReceivingInput


@pytest.fixture(scope="session")
def parent_products_boundary_inputs() -> _ParentProductsBoundaryInputs:
    witness: _ParentReceivingPositiveWitness = (
        _build_parent_mixed_five_positive_witness()
    )
    receiving_input = witness.core_inputs[0]
    if not witness.fold_captures:
        raise AssertionError("positive parent product omitted its captured replay fold")
    captured_fold = witness.fold_captures[0]
    finalization = receiving_input.finalization
    if (
        captured_fold.state.to_ir_node()
        != finalization.returned_state.to_ir_node()
        or captured_fold.revision != finalization.returned_revision
    ):
        raise AssertionError("captured fold does not join the returned finalizer state")
    if (
        captured_fold.state.to_ir_node()
        != finalization.installed_state.to_ir_node()
        or captured_fold.revision != finalization.installed_revision
    ):
        raise AssertionError("captured fold does not join the installed parent state")
    base = witness.actual_base
    base_xml_bytes = get_corpus().read_source(base.statute_id)
    assert type(base_xml_bytes) is bytes and base_xml_bytes
    context = StatuteContext(
        id=base.statute_id,
        title=base.title,
        base_ir=copy.deepcopy(base.body),
        base_xml_bytes=base_xml_bytes,
    )
    replay_state = ReplayState(
        ir=captured_fold.state.to_ir_node(),
        revision=captured_fold.revision,
    )
    return _ParentProductsBoundaryInputs(
        context=context,
        replay_state=replay_state,
        receiving_input=receiving_input,
    )


def test_parent_receiving_custody_requires_original_fi_population_before_core(
    parent_products_boundary_inputs: _ParentProductsBoundaryInputs,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inputs = parent_products_boundary_inputs

    def downstream_must_not_run(
        *_args: object,
        **_kwargs: object,
    ) -> object:
        raise AssertionError("unbound parent custody reached Core, PIT, or timeline writes")

    monkeypatch.setattr(
        timeline_module,
        "compile_timelines_ex",
        downstream_must_not_run,
    )
    monkeypatch.setattr(
        timeline_module,
        "materialize_compiled_pit_ex",
        downstream_must_not_run,
    )
    monkeypatch.setattr(
        timeline_module,
        "TimelineMapWorkspace",
        downstream_must_not_run,
    )
    with pytest.raises(
        TypeError,
        match="parent compiler refinement requires the original FI selected population",
    ):
        build_replay_products(
            ctx=inputs.context,
            statute_id=inputs.context.id,
            replay_fold_state=inputs.replay_state,
            lo_ops_out=[],
            build_full_products=False,
            parent_composition_receiving_input=inputs.receiving_input,
        )


@pytest.mark.parametrize("preview_kind", ("raw", "cache"))
def test_parent_receiving_custody_keeps_preview_cache_bypass_guard(
    parent_products_boundary_inputs: _ParentProductsBoundaryInputs,
    preview_kind: str,
) -> None:
    inputs = parent_products_boundary_inputs
    with pytest.raises(
        ValueError,
        match="parent receiving custody cannot be bypassed by a fold-backfill preview",
    ):
        if preview_kind == "raw":
            build_replay_products(
                ctx=inputs.context,
                statute_id=inputs.context.id,
                replay_fold_state=inputs.replay_state,
                lo_ops_out=[],
                parent_composition_receiving_input=inputs.receiving_input,
                fold_backfill_preview_raw_timelines={},
            )
        else:
            build_replay_products(
                ctx=inputs.context,
                statute_id=inputs.context.id,
                replay_fold_state=inputs.replay_state,
                lo_ops_out=[],
                parent_composition_receiving_input=inputs.receiving_input,
                fold_backfill_preview_cache={},
            )


@pytest.mark.parametrize("preview_kind", ("raw", "cache"))
def test_no_parent_reduced_products_keep_preview_cache_inputs_inert(
    parent_products_boundary_inputs: _ParentProductsBoundaryInputs,
    preview_kind: str,
) -> None:
    inputs = parent_products_boundary_inputs
    if preview_kind == "raw":
        products = build_replay_products(
            ctx=inputs.context,
            statute_id=inputs.context.id,
            replay_fold_state=inputs.replay_state,
            lo_ops_out=[],
            build_full_products=False,
            fold_backfill_preview_raw_timelines={},
        )
    else:
        products = build_replay_products(
            ctx=inputs.context,
            statute_id=inputs.context.id,
            replay_fold_state=inputs.replay_state,
            lo_ops_out=[],
            build_full_products=False,
            fold_backfill_preview_cache={},
        )
    assert products.timelines is None
    assert products.materialization_spec is None


def test_reduced_products_recompile_absence_context_from_raw_and_warm_preview(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="base"),),
        ),),
    )
    ctx = StatuteContext(
        id="synthetic/reduced-preview-canonical-compile",
        title="Reduced preview canonical compile",
        base_ir=body,
        base_xml_bytes=b"<body/>",
    )
    source = OperationSource(statute_id="2020/1", effective="2020-01-01")
    target = LegalAddress(path=(("section", "1"),))
    event = TemporalEvent(
        event_id="reduced-preview-missing-operation",
        kind="commence",
        effective="2020-01-01",
        scope=TemporalScope(target_statute=ctx.id, exact_addresses=(target,)),
        source=source,
        target_operation=TemporalOperationSelector(
            source_statute="2020/1", operation_id="missing-op",
        ),
    )
    operations: list[LegalOperation] = []
    real_compile = timeline_module.compile_timelines_ex
    compile_results: list[Any] = []

    def compile_spy(base: Any, ops: Any, *args: Any, **kwargs: Any) -> Any:
        result = real_compile(base, ops, *args, **kwargs)
        compile_results.append(result)
        return result

    monkeypatch.setattr(timeline_module, "compile_timelines_ex", compile_spy)
    cache: dict[object, object] = {}

    def build(
        *,
        full: bool,
        preview_raw: dict[LegalAddress, ProvisionTimeline] | None = None,
        preview_cache: dict[object, object] | None = None,
    ) -> ReplayProducts:
        return build_replay_products(
            ctx=ctx,
            statute_id=ctx.id,
            replay_fold_state=ReplayState(ir=body),
            lo_ops_out=operations,
            as_of="2021-01-01",
            build_full_products=full,
            temporal_events=(event,),
            fold_backfill_preview_raw_timelines=preview_raw,
            fold_backfill_preview_cache=preview_cache,
        )

    # Actual full compilation supplies both preview forms; reduced consumers
    # must recover fresh compile-owned absence and residual context.
    build(full=True, preview_cache=cache)
    assert len(compile_results) == 1
    raw_preview = compile_results[0].timelines
    cached_reduced = build(full=False, preview_cache=cache)
    raw_reduced = build(full=False, preview_raw=raw_preview)
    assert len(compile_results) == 3
    expected_issue = tuple(
        issue for issue in compile_results[0].issues
        if issue.kind == "temporal_operation_selector_unmatched"
    )
    assert len(expected_issue) == 1
    for result in compile_results:
        assert tuple(
            issue for issue in result.issues
            if issue.kind == "temporal_operation_selector_unmatched"
        ) == expected_issue
    for products in (cached_reduced, raw_reduced):
        assert tuple(
            issue for issue in products.materialization_issues
            if issue.kind == "temporal_operation_selector_unmatched"
        ) == expected_issue
        assert products.timelines is None
        assert products.materialization_spec is None
        assert products.materialization_stage is None
        assert products.absence_admission_context is not None
        assert products.materialized_timeline_population is not None
        assert type(products.materialized_timeline_population) is FiMaterializedTimelinePopulationProjection
        assert products.materialized_timeline_population.pit_input_source == "unavailable"
    cached_context = cached_reduced.absence_admission_context
    raw_context = raw_reduced.absence_admission_context
    assert cached_context is not None and raw_context is not None
    assert cached_context.input_account.account_root == raw_context.input_account.account_root
    assert cached_context.input_account.operation_root == raw_context.input_account.operation_root
    assert cached_context.accepted_operation_root == raw_context.accepted_operation_root
    assert cached_context.compile_context_root == raw_context.compile_context_root


def _canonical_full_timeline_history_bytes(timelines: Timelines) -> bytes:
    """Match the accepted adjudication's complete serving-history projection."""

    rows: list[dict[str, JsonValue]] = []
    for address, timeline in timelines.items():
        rows.append(
            {
                "address": _closed_address_projection_value(address),
                "versions": [
                    _full_provision_version_projection(version)
                    for version in timeline.versions
                ],
            }
        )
    rows.sort(key=lambda row: canonical_json_bytes(row["address"]))
    return canonical_json_bytes(cast(JsonValue, rows))


def _canonical_materialized_ir_bytes(node: IRNode) -> bytes:
    return canonical_json_bytes(cast(JsonValue, node.to_jsonable_dict()))


def _finding_emissions(finding: Finding) -> tuple[Mapping[str, Any], ...]:
    emissions = finding.detail.get("emissions")
    assert type(emissions) is tuple
    assert all(isinstance(emission, Mapping) for emission in emissions)
    return cast(tuple[Mapping[str, Any], ...], emissions)


def _finding_operation(emission: Mapping[str, Any]) -> Mapping[str, Any]:
    operation = emission.get("operation")
    assert isinstance(operation, Mapping)
    return cast(Mapping[str, Any], operation)

def test_fi_label_norm_fast_path_keeps_trailing_decoration_contract() -> None:
    from lawvm.finland.replay_products import fi_label_norm

    assert fi_label_norm("9a") == "9a"
    # Leading whitespace still takes the incumbent strip path.
    assert fi_label_norm(" 9a") == "9a"
    assert fi_label_norm("9a ") == "9a"
    assert fi_label_norm("9a\u00a0") == "9a"
    assert fi_label_norm("") == ""


@dataclass(frozen=True, slots=True)
class _FiOrdinaryParityRow:
    """Named semantic row for the old/new FI observation crosswalk.

    The incumbent source-group member and the A3b member intentionally use
    different identity recipes.  Keeping the comparison in a named carrier
    prevents a positional zip from silently becoming the replacement proof.
    """

    target_path: tuple[tuple[str, str], ...]
    legacy_canonical_op_id: str
    dossier_operation_id: str
    legacy_action: str
    dossier_action: str
    legacy_rule_id: str
    dossier_rule_id: str
    legacy_source_span: tuple[int, int]
    dossier_source_span: tuple[int, int]
    legacy_parse_witness_hash: str
    dossier_parse_witness_hash: str
    legacy_intrinsic_operation_id: str
    dossier_intrinsic_operation_id: str
    legacy_closed_projection_hash: str
    dossier_closed_projection_hash: str
    legacy_semantic_projection_hash: str
    dossier_semantic_projection_hash: str
    dossier_member_id: str
    dossier_subject_root: str


@dataclass(frozen=True, slots=True)
class _FiOrdinaryParityMatrix:
    """Independent fixed-profile parity evidence, not a migration authority."""

    legacy_evidence_id: str
    dossier_id: str
    legacy_source_artifact_hash: str
    dossier_source_artifact_hash: str
    legacy_source_clause_hash: str
    legacy_source_group_id: str
    dossier_group_id: str
    dossier_group_context_id: str
    legacy_execution_status: str
    dossier_execution_status: str
    rows: tuple[_FiOrdinaryParityRow, ...]


@dataclass(frozen=True, slots=True)
class _FiObserverReplayCapture:
    """Detached replay outputs used by the source-formula interference guard."""

    result: ReplayResult
    compiled_ops: tuple[dict[str, object], ...]
    legal_operations: tuple[LegalOperation, ...]
    failed_ops: tuple[FailedOp, ...]
    source_pathologies: tuple[SourcePathology, ...]
    temporal_events: tuple[TemporalEvent, ...]
    migration_events: tuple[MigrationEvent, ...]
    mutation_events: tuple[object, ...]
    write_audits: tuple[object, ...]
    write_receipts: tuple[WriteReceipt, ...]
    findings: tuple[object, ...]


@dataclass(frozen=True, slots=True)
class _SourceDescendantScopeSemanticProjection:
    """Complete semantics retained when identity equality cannot be compared."""

    disposition: str
    root: str | None
    path: tuple[tuple[str, str], ...]
    ordinals: tuple[tuple[int, int], ...]
    special: str | None
    source_statute: str
    source_text_hash: str
    cue_text: str | None


@dataclass(frozen=True, slots=True)
class _ResolvedOpObserverProjection:
    """Resolved-op fields with source scope represented by owned semantics."""

    fields: tuple[tuple[str, object], ...]


@dataclass(frozen=True, slots=True)
class _SourceCompilationStageObserverProjection:
    """Complete stage account with projected operation values."""

    amendment_id: str
    value: tuple[_ResolvedOpObserverProjection, ...]
    evidence: object
    residuals: tuple[object, ...]
    findings: tuple[object, ...]
    coverage: object
    authority: object


@dataclass(frozen=True, slots=True)
class _RunAccountObserverProjection:
    """Complete run account with its separately projected source carrier."""

    subject: object
    source_read_results: tuple[object, ...]
    source_compilation: tuple[_SourceCompilationStageObserverProjection, ...]
    component_accounts: tuple[object, ...]
    findings: tuple[object, ...]
    strict_assessment: object
    strict_execution: object
    status: object


def _project_source_scope_result(
    result: object,
) -> _SourceDescendantScopeSemanticProjection | None:
    """Validate the private carrier, then compare its closed semantic fields.

    ``SourceDescendantScopeResult`` deliberately has identity equality because
    its parser-authenticated bytes are process-local.  The authentication tag
    is therefore checked only by ``source_descendant_scope_result_is_well_formed``;
    every replay-relevant semantic field remains in this projection.
    """

    if result is None:
        return None
    assert type(result) is SourceDescendantScopeResult
    assert source_descendant_scope_result_is_well_formed(result)
    address = result.target_address
    return _SourceDescendantScopeSemanticProjection(
        disposition=result.disposition.value,
        root=address.root,
        path=address.path,
        ordinals=address.ordinals,
        special=address.special.value if address.special is not None else None,
        source_statute=result.source_statute,
        source_text_hash=result.source_text_hash,
        cue_text=result.cue_text,
    )


def _project_resolved_op(
    operation: ResolvedOp,
) -> _ResolvedOpObserverProjection:
    assert type(operation) is ResolvedOp
    return _ResolvedOpObserverProjection(
        fields=tuple(
            (
                field.name,
                (
                    _project_source_scope_result(value)
                    if field.name == "_source_descendant_scope_result"
                    else value
                ),
            )
            for field in fields(ResolvedOp)
            for value in (getattr(operation, field.name),)
        )
    )


def _project_source_compilation_for_observer(
    result: ReplayResult,
) -> tuple[_SourceCompilationStageObserverProjection, ...]:
    return tuple(
        _SourceCompilationStageObserverProjection(
            amendment_id=entry.amendment_id,
            value=tuple(_project_resolved_op(op) for op in entry.stage.value),
            evidence=entry.stage.evidence,
            residuals=entry.stage.residuals,
            findings=entry.stage.findings,
            coverage=entry.stage.coverage,
            authority=entry.stage.authority,
        )
        for entry in result.source_compilation.stages
    )


def _project_run_account_for_observer(
    result: ReplayResult,
) -> _RunAccountObserverProjection | None:
    account = result.run_account
    if account is None:
        return None
    return _RunAccountObserverProjection(
        subject=account.subject,
        source_read_results=account.source_read_results,
        source_compilation=_project_source_compilation_for_observer(result),
        component_accounts=account.component_accounts,
        findings=account.findings,
        strict_assessment=account.strict_assessment,
        strict_execution=account.strict_execution,
        status=account.status,
    )


def _project_compiled_ops_for_source_observer(
    rows: tuple[dict[str, object], ...],
) -> tuple[tuple[tuple[str, object], ...], ...]:
    """Project source-scope carriers without exposing parser authentication."""

    return tuple(
        tuple(
            (
                key,
                (
                    _project_source_scope_result(value)
                    if key == "_source_descendant_scope_result"
                    else value
                ),
            )
            for key, value in row.items()
        )
        for row in rows
    )


def _capture_fi_observer_replay(corpus) -> _FiObserverReplayCapture:
    compiled_ops: list[dict[str, object]] = []
    legal_operations: list[LegalOperation] = []
    failed_ops: list[FailedOp] = []
    source_pathologies: list[SourcePathology] = []
    temporal_events: list[TemporalEvent] = []
    migration_events: list[MigrationEvent] = []
    mutation_events: list[object] = []
    write_audits: list[object] = []
    write_receipts: list[WriteReceipt] = []
    findings: list[object] = []
    result = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2023/127",
            mode="legal_pit",
            quiet=True,
            corpus=corpus,
        ),
        sinks=ReplayXmlSinks(
            compiled_ops_out=compiled_ops,
            lo_ops_out=legal_operations,
            failed_ops_out=failed_ops,
            source_pathologies_out=source_pathologies,
            temporal_events_out=temporal_events,
            migration_ledger=migration_events,
            mutation_events_out=mutation_events,
            write_audits_out=write_audits,
            write_receipts_out=write_receipts,
            findings_out=findings,
        ),
    )
    return _FiObserverReplayCapture(
        result=result,
        compiled_ops=tuple(dict(row) for row in compiled_ops),
        legal_operations=tuple(legal_operations),
        failed_ops=tuple(failed_ops),
        source_pathologies=tuple(source_pathologies),
        temporal_events=tuple(temporal_events),
        migration_events=tuple(migration_events),
        mutation_events=tuple(mutation_events),
        write_audits=tuple(write_audits),
        write_receipts=tuple(write_receipts),
        findings=tuple(findings),
    )


@pytest.mark.skipif(
    not os.environ.get("LAWVM_FARCHIVE_DB")
    or not Path(os.environ["LAWVM_FARCHIVE_DB"]).exists(),
    reason="LAWVM_FARCHIVE_DB archive is required for the real observer guard",
)
def test_real_2026_87_observation_sinks_preserve_checked_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Adding observer sinks preserves this archived checked replay."""

    corpus = get_corpus()
    baseline = _capture_fi_observer_replay(corpus)

    import lawvm.finland.process_pipeline as process_pipeline
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult

    original_process = process_pipeline.process_muutoslaki
    source_formula_rows: list[object] = []
    member_effect_populations: list[FinlandAmendmentMemberEffectPopulation] = []
    process_results: list[FinlandProcessPhaseResult] = []

    def process_with_observation_sinks(
        request: ProcessAmendmentRequest,
        sinks: ProcessAmendmentSinks | None = None,
    ):
        if request.amendment_id == "2026/87":
            assert request.source_formula_occurrence_request is None
            assert sinks is not None
            sinks = dc_replace(
                sinks,
                source_formula_occurrence_results_out=source_formula_rows,
                member_effect_populations_out=member_effect_populations,
            )
        result = original_process(request, sinks)
        if request.amendment_id == "2026/87":
            assert type(result) is FinlandProcessPhaseResult
            process_results.append(result)
        return result

    monkeypatch.setattr(
        process_pipeline,
        "process_muutoslaki",
        process_with_observation_sinks,
    )
    observed = _capture_fi_observer_replay(corpus)
    assert source_formula_rows == []
    assert len(member_effect_populations) == 1
    population = member_effect_populations[0]
    assert type(population) is FinlandAmendmentMemberEffectPopulation
    assert population.request == (
        FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()
    )
    assert population.formula_account is not None
    assert (
        population.formula_account.disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    assert tuple(member.label for member in population.members) == ("3", "4")
    member_ids = tuple(member.member_identity for member in population.members)
    assert len(set(member_ids)) == 2
    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED
        for member in population.members
    )
    assert (
        population.coverage_total,
        population.coverage_owned,
        population.coverage_residual,
    ) == (2, 2, 0)

    source_compiled_ids = tuple(
        row["op_id"]
        for row in observed.compiled_ops
        if row.get("source_statute") == "2026/87"
    )
    assert source_compiled_ids == ()
    source_stage_ops = tuple(
        op.op_id
        for entry in observed.result.source_compilation.stages
        for op in entry.stage.value
        if type(op) is ResolvedOp and op.resolved_source_statute == "2026/87"
    )
    assert source_stage_ops == ()
    assert len(process_results) == 1
    process_result = process_results[0]
    assert len(process_result.checked_transition_history_evidence) == 1
    history = process_result.checked_transition_history_evidence[0]
    bodies = history.ingress.transition_bodies
    assert bodies is not None
    assert bodies.member_effect_population is population
    computations = bodies.checked_population.population.computations
    assert tuple(item.attempt.member_identity for item in computations) == member_ids
    assert all(item.live_witness is not None for item in computations)
    assert all(
        sum(item.attempt.member_identity == member_id for item in computations) == 1
        for member_id in member_ids
    )
    assert tuple(
        item.live_witness.receipt.op_id
        for item in computations
        if item.live_witness is not None
    ) == member_ids

    assert _project_compiled_ops_for_source_observer(
        observed.compiled_ops
    ) == _project_compiled_ops_for_source_observer(baseline.compiled_ops)
    assert observed.legal_operations == baseline.legal_operations
    assert observed.failed_ops == baseline.failed_ops
    assert observed.source_pathologies == baseline.source_pathologies
    assert observed.temporal_events == baseline.temporal_events
    assert observed.migration_events == baseline.migration_events
    assert observed.mutation_events == baseline.mutation_events
    assert observed.write_audits == baseline.write_audits
    assert observed.write_receipts == baseline.write_receipts
    assert observed.findings == baseline.findings

    assert observed.result.ctx == baseline.result.ctx
    assert observed.result.products == baseline.result.products
    assert observed.result.replay_fold_state == baseline.result.replay_fold_state
    assert observed.result.materialized_state == baseline.result.materialized_state
    assert observed.result.timelines == baseline.result.timelines
    assert observed.result.findings == baseline.result.findings
    assert observed.result.write_receipts == baseline.result.write_receipts
    assert observed.result.source_read_results == baseline.result.source_read_results
    assert _project_source_compilation_for_observer(
        observed.result
    ) == _project_source_compilation_for_observer(baseline.result)
    assert observed.result.run_account is not None
    assert baseline.result.run_account is not None
    assert _project_run_account_for_observer(
        observed.result
    ) == _project_run_account_for_observer(baseline.result)


@pytest.mark.skipif(
    not os.environ.get("LAWVM_FARCHIVE_DB")
    or not Path(os.environ["LAWVM_FARCHIVE_DB"]).exists(),
    reason="LAWVM_FARCHIVE_DB archive is required for the hostile observer guard",
)
def test_real_2026_87_hostile_member_builder_refuses_replay_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A hostile member builder retains residuals and refuses checked replay."""

    corpus = get_corpus()
    import lawvm.finland.amendment_member_effect as member_effect
    import lawvm.finland.process_pipeline as process_pipeline
    from lawvm.core.promotion_chain_carriers.state_snapshot import (
        ImmutableIRStateSnapshot,
    )
    from lawvm.finland.process_result_builder import (
        FinlandFixedDatePlanRouteBlocked,
        FinlandFixedDatePlanRouteBlockReason,
    )
    from lawvm.finland.replay_entrypoint import FinlandParentCompositionProcessAbort
    from lawvm.finland.source_formula_carriage import (
        FinlandSourceFormulaOccurrenceRequest,
    )

    class HostileError(Exception):
        def __str__(self) -> str:
            raise AssertionError("hostile exception stringification")

    def hostile_builder(**_kwargs: object) -> object:
        raise HostileError()

    original_process = process_pipeline.process_muutoslaki
    source_formula_request = (
        FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()
    )
    source_formula_rows: list[object] = []
    populations: list[FinlandAmendmentMemberEffectPopulation] = []
    input_tree_content_hash: list[str] = []
    input_revision: list[int] = []
    input_snapshot_root: list[str] = []

    def process_with_hostile_observer(
        request: ProcessAmendmentRequest,
        sinks: ProcessAmendmentSinks | None = None,
    ):
        if request.amendment_id == "2026/87":
            request = dc_replace(
                request,
                source_formula_occurrence_request=source_formula_request,
            )
            assert sinks is not None
            sinks = dc_replace(
                sinks,
                source_formula_occurrence_results_out=source_formula_rows,
                member_effect_populations_out=populations,
            )
            input_tree_content_hash.append(irnode_content_hash(request.state.ir))
            input_revision.append(request.state.revision)
            input_snapshot_root.append(
                ImmutableIRStateSnapshot(
                    exclusively_owned_root=request.state.ir
                ).snapshot_root
            )
            original_tree = copy.deepcopy(request.state.ir)
            assert sinks.lo_ops_out is not None
            assert sinks.mutation_events_out is not None
            assert sinks.write_audits_out is not None
            assert sinks.write_receipts_out is not None
            original_operations = tuple(sinks.lo_ops_out)
            original_mutations = tuple(sinks.mutation_events_out)
            original_audits = tuple(sinks.write_audits_out)
            original_receipts = tuple(sinks.write_receipts_out)
            try:
                return original_process(request, sinks)
            finally:
                assert request.state.ir == original_tree
                assert irnode_content_hash(request.state.ir) == input_tree_content_hash[0]
                assert request.state.revision == input_revision[0]
                assert (
                    ImmutableIRStateSnapshot(
                        exclusively_owned_root=request.state.ir
                    ).snapshot_root
                    == input_snapshot_root[0]
                )
                assert tuple(sinks.lo_ops_out) == original_operations
                assert tuple(sinks.mutation_events_out) == original_mutations
                assert tuple(sinks.write_audits_out) == original_audits
                assert tuple(sinks.write_receipts_out) == original_receipts
        return original_process(request, sinks)

    monkeypatch.setattr(process_pipeline, "process_muutoslaki", process_with_hostile_observer)
    monkeypatch.setattr(
        member_effect,
        "build_finland_amendment_member_effect_population",
        hostile_builder,
    )
    with pytest.raises(FinlandParentCompositionProcessAbort) as aborted:
        _capture_fi_observer_replay(corpus)
    failure = aborted.value.original_failure
    assert aborted.value.__cause__ is failure
    assert type(failure) is FinlandFixedDatePlanRouteBlocked
    assert failure.diagnostic_code == "FI_FIXED_DATE_PLAN_ROUTE_BLOCKED"
    assert (
        failure.reason
        is FinlandFixedDatePlanRouteBlockReason.NON_POSITIVE_MEMBERS
    )
    assert failure.field_path == "route_entry.non_positive_members"
    assert len(input_tree_content_hash) == 1
    assert len(input_revision) == 1
    assert len(input_snapshot_root) == 1
    assert len(populations) == 1
    population = populations[0]
    assert type(population) is FinlandAmendmentMemberEffectPopulation
    assert tuple(member.label for member in population.members) == ("3", "4")
    assert (
        population.coverage_total,
        population.coverage_owned,
        population.coverage_residual,
    ) == (2, 0, 2)
    assert all(
        member.disposition
        is FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
        for member in population.members
    )
    attempts = population.payload_lookup_account.attempts
    assert len(attempts) == 2
    assert tuple(attempt.source_order for attempt in attempts) == (0, 1)
    assert tuple(attempt.member_label for attempt in attempts) == ("3", "4")
    assert all(
        attempt.failure is not None
        and attempt.failure.exception_type == "MemberEffectObserverFailure"
        and attempt.failure.detail == "member-effect observer failed"
        for attempt in attempts
    )


@pytest.fixture(scope="module")
def replay_1994_674_finlex_oracle() -> ReplayResult:
    return cast(ReplayResult, pinned_replay("1994/674", mode="official_consolidation", quiet=True))


@pytest.fixture(scope="module")
def replay_1999_488_legal_pit() -> ReplayResult:
    return cast(ReplayResult, pinned_replay("1999/488", mode="legal_pit", quiet=True))


@pytest.fixture(scope="module")
def replay_2012_916_finlex_oracle() -> ReplayResult:
    return cast(
        ReplayResult,
        pinned_replay(
            "2012/916",
            mode="official_consolidation",
            quiet=True,
            build_full_products=False,
        ),
    )


@pytest.fixture(scope="module")
def replay_2014_1429_finlex_oracle() -> ReplayResult:
    return cast(
        ReplayResult,
        pinned_replay(
            "2014/1429",
            mode="official_consolidation",
            quiet=True,
            build_full_products=False,
        ),
    )


@pytest.fixture(scope="module")
def replay_2006_395_finlex_oracle() -> ReplayResult:
    return cast(ReplayResult, pinned_replay("2006/395", mode="official_consolidation", quiet=True))


@pytest.fixture(scope="module")
def replay_2009_953_legal_pit() -> ReplayResult:
    return cast(ReplayResult, pinned_replay("2009/953", mode="legal_pit", quiet=True))


@pytest.fixture(scope="module")
def replay_1992_552_finlex_oracle() -> ReplayResult:
    return cast(
        ReplayResult,
        pinned_replay(
            "1992/552",
            mode="official_consolidation",
            quiet=True,
            build_full_products=False,
        ),
    )


@pytest.fixture(scope="module")
def replay_2014_938_finlex_oracle() -> ReplayResult:
    return cast(ReplayResult, pinned_replay("2014/938", mode="official_consolidation", quiet=True))


@pytest.fixture(scope="module")
def replay_1965_40_finlex_oracle() -> ReplayResult:
    return cast(
        ReplayResult,
        pinned_replay(
            "1965/40",
            mode="official_consolidation",
            quiet=True,
            build_full_products=False,
        ),
    )


@pytest.fixture(scope="module")
def replay_1929_234_finlex_oracle() -> ReplayResult:
    return cast(
        ReplayResult,
        pinned_replay(
            "1929/234",
            mode="official_consolidation",
            quiet=True,
            build_full_products=False,
        ),
    )


@pytest.fixture(scope="module")
def replay_1967_550_legal_pit_with_lo_ops() -> tuple[ReplayResult, list[LegalOperation]]:
    lo_ops: list[LegalOperation] = []
    replay = cast(
        ReplayResult,
        pinned_replay("1967/550", mode="legal_pit", quiet=True, lo_ops_out=lo_ops),
    )
    return replay, lo_ops


@pytest.fixture(scope="module")
def replay_2009_1672_finlex_oracle_with_lo_ops() -> tuple[ReplayResult, list[LegalOperation]]:
    lo_ops: list[LegalOperation] = []
    replay = cast(
        ReplayResult,
        pinned_replay("2009/1672", mode="official_consolidation", quiet=True, lo_ops_out=lo_ops),
    )
    return replay, lo_ops


@pytest.fixture(scope="module")
def replay_2010_76_finlex_oracle_with_lo_ops() -> tuple[ReplayResult, list[LegalOperation]]:
    lo_ops: list[LegalOperation] = []
    replay = cast(
        ReplayResult,
        pinned_replay("2010/76", mode="official_consolidation", quiet=True, lo_ops_out=lo_ops),
    )
    return replay, lo_ops


@pytest.fixture(scope="module")
def replay_1997_1339_finlex_oracle_full_products() -> ReplayResult:
    return cast(
        ReplayResult,
        pinned_replay("1997/1339", mode="official_consolidation", quiet=True, build_full_products=True),
    )


@pytest.fixture(scope="module")
def replay_2002_1244_finlex_oracle_full_products() -> ReplayResult:
    return cast(
        ReplayResult,
        pinned_replay("2002/1244", mode="official_consolidation", quiet=True, build_full_products=True),
    )


@pytest.fixture(scope="module")
def replay_1977_603_finlex_oracle() -> ReplayResult:
    return cast(ReplayResult, pinned_replay("1977/603", mode="official_consolidation", quiet=True))


@pytest.fixture(scope="module")
def replay_1990_845_finlex_oracle() -> ReplayResult:
    return cast(ReplayResult, pinned_replay("1990/845", mode="official_consolidation", quiet=True))


def test_replay_xml_exposes_typed_replay_products(replay_2009_953_legal_pit: ReplayResult) -> None:
    assert replay_2009_953_legal_pit.products.replay_fold_state is replay_2009_953_legal_pit.replay_fold_state
    assert replay_2009_953_legal_pit.products.materialized_state is replay_2009_953_legal_pit.materialized_state
    assert replay_2009_953_legal_pit.products.timelines is replay_2009_953_legal_pit.timelines
    assert replay_2009_953_legal_pit.materialization_spec is not None
    assert replay_2009_953_legal_pit.source_adjudication is not None
    assert (
        replay_2009_953_legal_pit.materialization_spec.as_of
        == replay_2009_953_legal_pit.source_adjudication.cutoff_date
    )
    assert replay_2009_953_legal_pit.materialization_spec.lineage_mode in {
        "rekeyed_with_migrations",
        "rekeyed_only",
        "raw_with_migrations",
    }
    assert (
        replay_2009_953_legal_pit.materialization_spec.lineage_plan.mode
        == replay_2009_953_legal_pit.materialization_spec.lineage_mode
    )
    assert replay_2009_953_legal_pit.materialization_spec.lineage_reason in {
        "default_migration_projection",
        "native_rebirth_after_renumber",
        "leaf_stable_scope_renumber",
        "destination_occupancy_collision",
        "scope_changing_migration_fallback",
    }
    assert isinstance(
        replay_2009_953_legal_pit.materialization_spec.bridge_classification,
        FinlandLineageBridgeClassification,
    )
    assert replay_2009_953_legal_pit.source_adjudication.statute_id == "2009/953"


def test_1998_805_materialized_state_restores_sections_after_expired_temporary_chain() -> None:
    replay = replay_xml_for_test("1998/805", mode="official_consolidation", quiet=True)

    sections = extract_ir_sections(replay.materialized_state.ir)
    assert "section:1" in sections
    assert "section:2" in sections
    assert "Kansanopiston ja valtakunnallisen liikunnan koulutuskeskuksen" in irnode_to_text(sections["section:1"])
    assert "Suoritteiden laskeminen" in irnode_to_text(sections["section:2"])


def test_reconcile_fold_sections_does_not_restore_into_attachments() -> None:
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Operative text"),),
    )
    attachment = IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"name": "attachments"},
        children=(
            IRNode(kind=IRNodeKind.HCONTAINER, attrs={"name": "attachment"}, text="Fee table"),
            section,
        ),
    )
    materialized = IRNode(
        kind=IRNodeKind.BODY,
        children=(attachment,),
    )
    replay_fold = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "statuteProvisionsWrapper"},
                children=(section,),
            ),
            attachment,
        ),
    )

    reconciled = _reconcile_materialized_fold_hcontainer_sections(materialized, replay_fold)

    assert len(reconciled.children) == 2
    provisions = reconciled.children[0]
    assert provisions.kind is IRNodeKind.HCONTAINER
    assert provisions.attrs.get("name") == "statuteProvisionsWrapper"
    assert [child.label for child in provisions.children if child.kind is IRNodeKind.SECTION] == ["1"]
    assert reconciled.children[1].attrs.get("name") == "attachments"
    assert all(child.kind is not IRNodeKind.SECTION for child in reconciled.children[1].children)


def test_reconcile_fold_sections_does_not_split_attachments_for_mixed_chapter_wrapper() -> None:
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="38",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Trailing direct section"),),
    )
    materialized = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.CHAPTER, label="8"),
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "attachments"},
                children=(section,),
            ),
        ),
    )
    replay_fold = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "statuteProvisionsWrapper"},
                children=(
                    IRNode(kind=IRNodeKind.CHAPTER, label="8"),
                    section,
                ),
            ),
        ),
    )

    reconciled = _reconcile_materialized_fold_hcontainer_sections(materialized, replay_fold)

    assert [child.attrs.get("name") for child in reconciled.children if child.kind is IRNodeKind.HCONTAINER] == [
        "attachments"
    ]
    attachments = next(child for child in reconciled.children if child.attrs.get("name") == "attachments")
    assert [child.label for child in attachments.children if child.kind is IRNodeKind.SECTION] == ["38"]


def test_reconcile_fold_sections_preserves_scoped_same_label_sections() -> None:
    body_section_4 = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Body-level section"),),
    )
    chapter_section_4 = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Chapter 3a section"),),
    )
    chapter_3a = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="3a",
        children=(chapter_section_4,),
    )
    materialized = IRNode(
        kind=IRNodeKind.BODY,
        children=(body_section_4, chapter_3a),
    )
    replay_fold = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "statuteProvisionsWrapper"},
                children=(body_section_4,),
            ),
            chapter_3a,
        ),
    )

    reconciled = _reconcile_materialized_fold_hcontainer_sections(materialized, replay_fold)
    sections = extract_ir_sections(reconciled)

    assert "section:4" in sections
    assert "chapter:3a/section:4" in sections
    assert "Body-level section" in irnode_to_text(sections["section:4"])
    assert "Chapter 3a section" in irnode_to_text(sections["chapter:3a/section:4"])


def test_reconcile_fold_sections_preserves_unowned_scoped_section_in_local_run() -> None:
    body_section_4 = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Body-level section"),),
    )
    chapter_3a = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="3a",
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="3"),
            IRNode(
                kind=IRNodeKind.SECTION,
                label="4",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Chapter 3a section"),),
            ),
            IRNode(kind=IRNodeKind.SECTION, label="5"),
        ),
    )
    materialized = IRNode(
        kind=IRNodeKind.BODY,
        children=(body_section_4, chapter_3a),
    )
    replay_fold = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "statuteProvisionsWrapper"},
                children=(body_section_4,),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3a",
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="3"),
                    IRNode(kind=IRNodeKind.SECTION, label="5"),
                ),
            ),
        ),
    )

    reconciled = _reconcile_materialized_fold_hcontainer_sections(materialized, replay_fold)
    sections = extract_ir_sections(reconciled)

    assert "section:4" in sections
    assert "chapter:3a/section:4" in sections
    assert "Chapter 3a section" in irnode_to_text(sections["chapter:3a/section:4"])


def test_reconcile_fold_sections_does_not_preserve_synthetic_same_label_sections() -> None:
    body_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="59a",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Body-level section"),),
    )
    synthetic_section_a = IRNode(
        kind=IRNodeKind.SECTION,
        label="59a",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Synthetic 4a section"),),
    )
    synthetic_section_b = IRNode(
        kind=IRNodeKind.SECTION,
        label="59a",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Synthetic 11 section"),),
    )
    materialized = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            body_section,
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="4a",
                attrs={"lawvm_synthesized_container": "active_descendant"},
                children=(synthetic_section_a,),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="11",
                attrs={"lawvm_synthesized_container": "active_descendant"},
                children=(synthetic_section_b,),
            ),
        ),
    )
    replay_fold = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "statuteProvisionsWrapper"},
                children=(body_section,),
            ),
            IRNode(kind=IRNodeKind.CHAPTER, label="11"),
        ),
    )

    reconciled = _reconcile_materialized_fold_hcontainer_sections(materialized, replay_fold)
    sections = extract_ir_sections(reconciled)

    assert "section:59a" in sections
    assert "chapter:4a/section:59a" not in sections
    assert "chapter:11/section:59a" not in sections
    assert "Body-level section" in irnode_to_text(sections["section:59a"])


def test_reconcile_fold_sections_does_not_preserve_unowned_real_scoped_collision() -> None:
    body_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="59a",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Body-level section"),),
    )
    collided_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="59a",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Wrong chapter section"),),
    )
    local_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="22a",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Local chapter section"),),
    )
    chapter_4a = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="4a",
        children=(local_section, collided_section),
    )
    materialized = IRNode(
        kind=IRNodeKind.BODY,
        children=(body_section, chapter_4a),
    )
    replay_fold = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "statuteProvisionsWrapper"},
                children=(body_section,),
            ),
            IRNode(kind=IRNodeKind.CHAPTER, label="4a"),
        ),
    )

    reconciled = _reconcile_materialized_fold_hcontainer_sections(materialized, replay_fold)
    sections = extract_ir_sections(reconciled)

    assert "section:59a" in sections
    assert "chapter:4a/section:22a" in sections
    assert "chapter:4a/section:59a" not in sections
    assert "Body-level section" in irnode_to_text(sections["section:59a"])


def test_project_materialized_provisions_wrapper_unwraps_direct_sections_without_chapters() -> None:
    section_1 = IRNode(kind=IRNodeKind.SECTION, label="1")
    section_2 = IRNode(kind=IRNodeKind.SECTION, label="2")
    materialized = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(section_1, section_2),
            ),
        ),
    )
    replay_fold = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "statuteProvisionsWrapper"},
                children=(section_1, section_2),
            ),
        ),
    )

    projected = project_materialized_provisions_wrapper(materialized, replay_fold)

    assert [child.kind for child in projected.children] == [
        IRNodeKind.SECTION,
        IRNodeKind.SECTION,
    ]
    assert [child.label for child in projected.children] == ["1", "2"]


def test_project_materialized_provisions_wrapper_preserves_orphans_within_hierarchical_wrapper() -> None:
    """Do not flatten a wrapper that owns parts/chapters and direct sections."""
    section_270 = IRNode(kind=IRNodeKind.SECTION, label="270")
    part_1 = IRNode(
        kind=IRNodeKind.PART,
        label="1",
        children=(IRNode(kind=IRNodeKind.CHAPTER, label="1"),),
    )
    materialized = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(part_1, section_270),
            ),
        ),
    )
    replay_fold = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "statuteProvisionsWrapper"},
                children=(part_1, section_270),
            ),
        ),
    )

    projected = project_materialized_provisions_wrapper(materialized, replay_fold)

    assert len(projected.children) == 1
    wrapper = projected.children[0]
    assert wrapper.kind is IRNodeKind.HCONTAINER
    assert [child.kind for child in wrapper.children] == [
        IRNodeKind.PART,
        IRNodeKind.SECTION,
    ]
    assert wrapper.children[-1].label == "270"


def test_restore_replay_fold_repeal_placeholders_preserves_editorial_notice_slots() -> None:
    replay_placeholder = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="3",
        attrs={"lawvm_repeal_placeholder": "1", "lawvm_restore_materialized_stale_item_slot": "1"},
        children=(IRNode(kind=IRNodeKind.CONTENT, text="3)"),),
    )
    unmarked_replay_placeholder = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="3",
        attrs={"lawvm_repeal_placeholder": "1"},
        children=(IRNode(kind=IRNodeKind.CONTENT, text="3)"),),
    )
    materialized_notice = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="3",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="3 kohta on kumottu L:lla 16.1.2026/45."),),
    )
    materialized_stale = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="3",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="3) stale substantive text"),),
    )
    materialized_parent_missing = IRNode(kind=IRNodeKind.SUBSECTION, label="1")
    replay_parent_with_missing_placeholder = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(replay_placeholder,),
    )

    assert _restore_replay_fold_repeal_placeholders(materialized_notice, replay_placeholder) is materialized_notice
    assert (
        _restore_replay_fold_repeal_placeholders(materialized_stale, unmarked_replay_placeholder) is materialized_stale
    )
    restored = _restore_replay_fold_repeal_placeholders(materialized_stale, replay_placeholder)
    projected_parent = _restore_replay_fold_repeal_placeholders(
        materialized_parent_missing,
        replay_parent_with_missing_placeholder,
    )

    assert restored is replay_placeholder
    assert projected_parent is materialized_parent_missing


def test_restore_replay_fold_repeal_placeholders_retains_exact_item_tombstone() -> None:
    """Official FI projection keeps a replay-owned item slot for a repeal.

    The item placeholder is already legal-state output from the typed apply
    path.  A matching sourced-repeal tombstone only makes that existing slot
    visible after PIT materialization; a temporary-expiry tombstone and an
    unmarked paragraph remain absent.
    """
    live_item = IRNode(kind=IRNodeKind.PARAGRAPH, label="1")
    item_placeholder = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="2",
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    materialized = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="10",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        children=(live_item,),
                    ),
                ),
            ),
        ),
    )
    replay_fold = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "statuteProvisionsWrapper"},
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="10",
                        children=(
                            IRNode(
                                kind=IRNodeKind.SUBSECTION,
                                label="1",
                                children=(live_item, item_placeholder),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    tombstone = TombstoneRecord(
        address=LegalAddress(
            path=(
                ("section", "10"),
                ("subsection", "1"),
                ("paragraph", "2"),
            )
        ),
        kind="paragraph",
        label="2",
        source_statute="2008/886",
        effective="2009-01-01",
        enacted="2008-12-19",
    )

    restored = _restore_replay_fold_repeal_placeholders(
        materialized,
        replay_fold,
        tombstones=(tombstone,),
    )
    restored_subsection = restored.children[0].children[0]
    assert [child.label for child in restored_subsection.children] == ["1", "2"]
    assert restored_subsection.children[1] is item_placeholder

    expired = dc_replace(
        tombstone,
        variant_kind="temporary",
        disposition="temporary_expiry",
    )
    not_restored = _restore_replay_fold_repeal_placeholders(
        materialized,
        replay_fold,
        tombstones=(expired,),
    )
    assert [child.label for child in not_restored.children[0].children[0].children] == ["1"]


def test_restore_replay_fold_repeal_placeholders_matches_projected_hcontainer() -> None:
    """Subsection tombstones survive when PIT projects the provisions wrapper.

    The materialized body keeps several unlabeled hcontainers and gives the
    provisions wrapper a different name.  Placeholder restoration may match
    that container by its typed child-coordinate overlap, but must not move or
    invent any other container content.
    """
    live = IRNode(kind=IRNodeKind.SUBSECTION, label="1")
    tombstone = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    replay_fold = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "statuteProvisionsWrapper"},
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="9", children=(live, tombstone)),
                ),
            ),
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "entryIntoForce"},
                children=(IRNode(kind=IRNodeKind.CONTENT, text="kumottu notice"),),
            ),
        ),
    )
    materialized = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "entryIntoForceStart"},
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="9", children=(live,)),
                ),
            ),
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "entryIntoForce"},
                children=(IRNode(kind=IRNodeKind.CONTENT, text="kumottu notice"),),
            ),
        ),
    )

    restored = _restore_replay_fold_repeal_placeholders(materialized, replay_fold)

    projected_section = restored.children[0].children[0]
    assert [child.label for child in projected_section.children] == ["1", "2"]
    assert projected_section.children[1] is tombstone
    assert restored.children[1] is materialized.children[1]


def test_restore_replay_fold_repeal_placeholders_requires_exact_typed_vts_proof() -> None:
    section_5 = IRNode(kind=IRNodeKind.SECTION, label="5")
    section_6_tombstone = IRNode(
        kind=IRNodeKind.SECTION,
        label="6",
        attrs={"lawvm_repeal_placeholder": "1"},
        children=(IRNode(kind=IRNodeKind.NUM, text="6 §"),),
    )
    section_7 = IRNode(kind=IRNodeKind.SECTION, label="7")
    unselected_section_8_tombstone = IRNode(
        kind=IRNodeKind.SECTION,
        label="8",
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    materialized = IRNode(
        kind=IRNodeKind.BODY,
        children=(section_5, section_7),
    )
    replay_fold = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "statuteProvisionsWrapper"},
                children=(
                    section_5,
                    section_6_tombstone,
                    section_7,
                    unselected_section_8_tombstone,
                ),
            ),
        ),
    )
    tombstone = TombstoneRecord(
        address=LegalAddress(path=(("section", "6"),)),
        kind="section",
        label="6",
        source_statute="1945/683",
        effective="1945-07-06",
        enacted="1945-07-06",
    )
    ordinary_repeal = LegalOperation(
        op_id="ordinary-repeal-6",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=tombstone.address,
        source=OperationSource(
            statute_id=tombstone.source_statute,
            effective=tombstone.effective,
            enacted=tombstone.enacted,
        ),
        witness_rule_id="fi.section_ref",
        parse_witness=ParseWitness(rule_id="fi.section_ref"),
    )

    ordinary_proofs = _prove_vts_repeal_placeholder_projections(
        tombstones=(tombstone,),
        legal_operations=(ordinary_repeal,),
    )
    ordinary_projection = _restore_replay_fold_repeal_placeholders(
        materialized,
        replay_fold,
        projection_proofs=ordinary_proofs,
    )

    assert ordinary_proofs == ()
    assert [child.label for child in ordinary_projection.children] == ["5", "7"]

    vts_rule_id = "fi.repeal_vts_voimaantulo"
    vts_repeal = dc_replace(
        ordinary_repeal,
        op_id="vts-repeal-6",
        witness_rule_id=vts_rule_id,
        parse_witness=ParseWitness(rule_id=vts_rule_id),
    )
    vts_proofs = _prove_vts_repeal_placeholder_projections(
        tombstones=(tombstone,),
        legal_operations=(vts_repeal,),
    )

    restored = _restore_replay_fold_repeal_placeholders(
        materialized,
        replay_fold,
        projection_proofs=vts_proofs,
    )

    assert len(vts_proofs) == 1
    assert vts_proofs[0].address == tombstone.address
    assert vts_proofs[0].operation_id == "vts-repeal-6"
    assert [child.label for child in restored.children] == ["5", "6", "7"]
    assert restored.children[1] is section_6_tombstone
    assert all(child.label != "8" for child in restored.children)


def test_editorial_repeal_notice_substring_path_is_witnessed_not_silent() -> None:
    from lawvm.finland.replay_products import (
        EditorialRepealNoticeSubstringWitness,
        FI_EDITORIAL_REPEAL_NOTICE_SUBSTRING_RULE_ID,
        _content_is_editorial_repeal_notice,
    )

    # Typed-first: a replay-minted placeholder is recognised by the typed attr
    # and never touches the substring path (no witness emitted).
    typed_placeholder = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="3",
        attrs={"lawvm_repeal_placeholder": "1"},
        children=(IRNode(kind=IRNodeKind.CONTENT, text="3) something"),),
    )
    typed_sink: list[EditorialRepealNoticeSubstringWitness] = []
    assert _content_is_editorial_repeal_notice(typed_placeholder, witness_sink=typed_sink) is True
    assert typed_sink == []

    # Residual substring path: no typed marker, but the consolidation text shows
    # "kumottu". The decision still fires (representation parity preserved) AND a
    # witness is recorded — the surface predicate is no longer silent.
    notice = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="3",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="3 kohta on kumottu L:lla 16.1.2026/45."),),
    )
    sink: list[EditorialRepealNoticeSubstringWitness] = []
    assert _content_is_editorial_repeal_notice(notice, witness_sink=sink) is True
    assert len(sink) == 1
    witness = sink[0]
    assert witness.label == "3"
    assert "kumottu" in witness.clause_text
    assert witness.witness_rule_id == FI_EDITORIAL_REPEAL_NOTICE_SUBSTRING_RULE_ID

    # Negative: ordinary substantive text is not misfired and emits no witness.
    plain = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="4",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="4) substantive in-force text"),),
    )
    plain_sink: list[EditorialRepealNoticeSubstringWitness] = []
    assert _content_is_editorial_repeal_notice(plain, witness_sink=plain_sink) is False
    assert plain_sink == []


def test_restore_replay_fold_repeal_placeholders_threads_substring_witness() -> None:
    from lawvm.finland.replay_products import EditorialRepealNoticeSubstringWitness

    replay_placeholder = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="3",
        attrs={"lawvm_repeal_placeholder": "1", "lawvm_restore_materialized_stale_item_slot": "1"},
        children=(IRNode(kind=IRNodeKind.CONTENT, text="3)"),),
    )
    materialized_notice = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="3",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="3 kohta on kumottu L:lla 16.1.2026/45."),),
    )
    sink: list[EditorialRepealNoticeSubstringWitness] = []
    result = _restore_replay_fold_repeal_placeholders(materialized_notice, replay_placeholder, witness_sink=sink)
    # Representation parity: still returns the materialized notice unchanged.
    assert result is materialized_notice
    assert len(sink) == 1
    assert sink[0].label == "3"


def test_project_materialized_provisions_wrapper_reparents_eid_sections_to_chapters() -> None:
    section_17g = IRNode(
        kind=IRNodeKind.SECTION,
        label="17g",
        attrs={"eId": "chp_3__sec_17g"},
    )
    section_2 = IRNode(kind=IRNodeKind.SECTION, label="2", attrs={"eId": "sec_2"})
    chapter_3 = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="3",
        attrs={"lawvm_synthesized_container": "active_descendant"},
        children=(IRNode(kind=IRNodeKind.NUM, text="3"),),
    )
    materialized = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            chapter_3,
            IRNode(kind=IRNodeKind.HCONTAINER, children=(section_2, section_17g)),
        ),
    )
    replay_fold = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                attrs={"name": "statuteProvisionsWrapper"},
                children=(section_2, section_17g),
            ),
        ),
    )

    projected = project_materialized_provisions_wrapper(materialized, replay_fold)

    projected_chapter = next(child for child in projected.children if child.kind is IRNodeKind.CHAPTER)
    assert [child.label for child in projected_chapter.children if child.kind is IRNodeKind.SECTION] == ["17g"]
    projected_wrapper = next(child for child in projected.children if child.kind is IRNodeKind.HCONTAINER)
    assert [child.label for child in projected_wrapper.children if child.kind is IRNodeKind.SECTION] == ["2"]


def test_2009_1182_materialized_text_keeps_operatives_outside_attachments() -> None:
    replay = replay_xml_for_test("2009/1182", mode="official_consolidation", quiet=True)

    text = replay.serialize_text()
    sections = extract_ir_sections(replay.materialized_state.ir)
    attachments = [child for child in replay.materialized_state.ir.children if child.attrs.get("name") == "attachments"]

    assert "Opetus- ja kulttuuriministeriön suoritteista" in text
    assert "section:1" in sections
    assert attachments
    assert all(child.kind is not IRNodeKind.SECTION for child in attachments[0].children)
    findings = [
        finding for finding in replay.findings if finding.kind == "REPLAY.MATERIALIZED_ATTACHMENTS_WRAPPER_SPLIT"
    ]
    assert findings
    assert findings[0].detail.get("witness_rule_id") == "fi_materialized_attachments_wrapper_split_v1"
    assert findings[0].detail.get("moved_section_labels") == ("1", "2", "3", "4")


def test_fi_xml_ingest_merges_unlabeled_heading_section_into_empty_numbered_shell() -> None:
    body = etree.fromstring(
        """
        <body>
          <hcontainer name="statuteProvisionsWrapper">
            <section eId="sec_11"><num>11 §</num></section>
            <section eId="entryIntoForce">
              <heading>Voimaantulo</heading>
              <subsection><content>Tämä asetus tulee voimaan 1 päivänä tammikuuta.</content></subsection>
            </section>
          </hcontainer>
        </body>
        """.encode()
    )

    ir = fi_xml_to_ir_node(body)

    wrapper = ir.children[0]
    sections = [child for child in wrapper.children if child.kind is IRNodeKind.SECTION]
    assert len(sections) == 1
    section = sections[0]
    assert section.label == "11"
    assert section.attrs.get("lawvm_source_normalization_rule") == "fi_empty_numbered_section_shell_merge_v1"
    assert "Voimaantulo" in irnode_to_text(section)


def test_fi_xml_ingest_does_not_merge_unlabeled_heading_section_after_nonempty_section() -> None:
    body = etree.fromstring(
        """
        <body>
          <hcontainer name="statuteProvisionsWrapper">
            <section><num>10 §</num><heading>Already complete</heading></section>
            <section><heading>Standalone heading</heading></section>
          </hcontainer>
        </body>
        """.encode()
    )

    ir = fi_xml_to_ir_node(body)

    wrapper = ir.children[0]
    sections = [child for child in wrapper.children if child.kind is IRNodeKind.SECTION]
    assert len(sections) == 2
    assert sections[0].label == "10"
    assert sections[1].label is None


def test_2001_621_materialized_state_keeps_operatives_outside_attachments_and_merges_section_11() -> None:
    replay = replay_xml_for_test("2001/621", mode="official_consolidation", quiet=True)

    section_11 = replay.materialized_state.find_section("11")
    attachments = [child for child in replay.materialized_state.ir.children if child.attrs.get("name") == "attachments"]
    root_subsections = [child for child in replay.materialized_state.ir.children if child.kind is IRNodeKind.SUBSECTION]

    assert section_11 is not None
    section_11_text = " ".join(irnode_to_text(section_11).split())
    assert section_11_text.startswith("11 § Voimaantulo")
    assert "Tämä asetus tulee voimaan 3 päivänä tammikuuta 2002." in section_11_text
    assert not root_subsections
    assert attachments
    assert all(child.kind is not IRNodeKind.SECTION for child in attachments[0].children)


def test_replay_xml_2001_1488_materialized_state_keeps_chapter_scoped_first_sections() -> None:
    """Unnumbered topical heading wrappers must not displace chapter ``1 §``."""
    replay = replay_xml_for_test("2001/1488", mode="official_consolidation", quiet=True)

    sections = extract_ir_sections(replay.materialized_state.ir)

    assert "chapter:2/section:1" in sections
    assert "chapter:10/section:1" in sections
    assert "section:1" in sections
    assert "Perustajat Osuuskunnan voi perustaa" in irnode_to_text(sections["chapter:2/section:1"])
    assert "Voimaantulo Tämän lain voimaantulosta" in irnode_to_text(sections["section:1"])


def test_replay_xml_1990_1295_materialized_state_keeps_chapter_scoped_transition_section() -> None:
    """Chapter 11 transition sections stay scoped once replay owns the chapter path."""
    replay = replay_xml_for_test("1990/1295", mode="official_consolidation", quiet=True)

    sections = extract_ir_sections(replay.materialized_state.ir)

    assert "chapter:4a/section:59a" not in sections
    assert "section:59a" not in sections
    assert "chapter:11/section:59a" in sections
    assert "edellä tässä luvussa" in irnode_to_text(sections["chapter:11/section:59a"])


def test_replay_xml_1993_1507_splits_treaty_protocol_second_moment() -> None:
    """1993/1508 section 1 source carries two momentti in one XML paragraph."""
    replay = replay_xml_for_test("1993/1507", mode="official_consolidation", quiet=True)

    section = replay.materialized_state.find_section("1")

    assert section is not None
    subsections = [child for child in section.children if child.kind is IRNodeKind.SUBSECTION]
    assert [subsection.label for subsection in subsections] == ["1", "2"]
    assert "2 momentissa tarkoitetulla tarkistuspöytäkirjalla." in irnode_to_text(subsections[0])
    assert irnode_to_text(subsections[1]).startswith("Brysselissä 17 päivänä maaliskuuta 1993")


def test_2017_236_materialized_state_drops_expired_exact_temporary_moments() -> None:
    replay = replay_xml_for_test("2017/236", mode="official_consolidation", quiet=True)

    sections = extract_ir_sections(replay.materialized_state.ir)
    section_4_text = irnode_to_text(sections["section:4"])
    section_7_text = irnode_to_text(sections["section:7"])

    assert "Poiketen siitä, mitä 1 momentissa säädetään" not in section_4_text
    assert "Edellä 3 momentin 1 kohdassa tarkoitetussa kalastuksessa" not in section_4_text
    assert "Kun 3 §:n 4 momentissa, 4 §:n 4 momentissa" not in section_7_text
    assert "Lounais-Suomen elinvoimakeskukselle" in section_7_text


def test_1996_931_materialized_state_drops_expired_applicability_window_sections() -> None:
    lo_ops = []
    replay = replay_xml_for_test(
        "1996/931",
        mode="official_consolidation",
        quiet=True,
        lo_ops_out=lo_ops,
    )

    window_ops = [
        op
        for op in lo_ops
        if op.source.statute_id == "2007/171" and str(op.target) in {"chapter:6/section:43b", "chapter:6/section:43c"}
    ]
    assert {str(op.target): op.source.expires for op in window_ops} == {
        "chapter:6/section:43b": "2013-01-01",
        "chapter:6/section:43c": "2013-01-01",
    }

    active_window_ops = [
        op
        for op in lo_ops
        if op.source.statute_id == "2023/1191"
        and str(op.target) == "chapter:6/section:43a"
        and op.witness_rule_id
        == RecoveryKind.SECTION_INSERT_CHAPTER_MERGE_ABSORB.value
    ]
    assert len(active_window_ops) == 1
    active_window = active_window_ops[0]
    assert active_window.op_id == "landed_recovery_timeline_op_7"
    assert active_window.source.effective == "2024-01-01"
    assert active_window.source.expires == "2031-01-01"
    assert active_window.payload is not None
    active_window_text = " ".join(
        irnode_to_text(active_window.payload).split()
    )
    assert "616/2021" in active_window_text
    assert "vuosina 2004" not in active_window_text
    assert not any(
        row.get("code") == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and row.get("source_statute") == "2023/1191"
        and (row.get("detail") or {}).get("op_id") == "op_7"
        for row in replay.source_pathology_rows()
    )
    assert not any(
        issue.kind == "temporal_event_not_matched"
        and issue.source_statute == "2023/1191"
        and str(issue.address) == "chapter:6/section:43a"
        for issue in replay.products.materialization_issues
    )

    sections = extract_ir_sections(replay.materialized_state.ir)
    assert "chapter:6/section:43b" not in sections
    assert "chapter:6/section:43c" not in sections
    assert "chapter:6/section:43a" in sections
    section_text = " ".join(
        irnode_to_text(sections["chapter:6/section:43a"]).split()
    )
    assert "616/2021" in section_text
    assert "vuosina 2004" not in section_text


@pytest.mark.slow
def test_1994_1540_vts_item_repeals_materialize_inside_unique_subsection() -> None:
    """FI VTS bare-item recovery must reach PIT timelines, not only live replay."""
    replay = replay_xml_for_test("1994/1540", mode="legal_pit", quiet=True)

    section = replay.materialized_state.find_section("2")
    assert section is not None
    subsection = next(
        child
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
    )
    paragraphs = tuple(
        child
        for child in subsection.children
        if child.kind is IRNodeKind.PARAGRAPH
    )
    assert tuple(paragraph.label for paragraph in paragraphs) == ("3",)

    pathology_rows = replay.source_pathology_rows()
    rebound_rows = tuple(
        row
        for row in pathology_rows
        if row.get("code") == "SUBSECTION_TARGET_REBOUND"
        and row.get("source_statute") == "2006/1149"
    )
    # The source-pathology ledger coalesces the repeated member observations;
    # the write-receipt ledger remains one row per typed operation below.
    assert len(rebound_rows) == 1
    assert rebound_rows[0]["target_label"] == "2 § 1 mom"
    vts_receipts = tuple(
        receipt
        for receipt in replay.write_receipts
        if receipt.op_id.startswith("vts_repeal_P_2_k")
    )
    assert len(vts_receipts) == 14
    assert all(
        receipt.divergence_kind is DivergenceKind.EXACT_MATCH
        for receipt in vts_receipts
    )
    assert not any(
        row.get("code") == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        and row.get("source_statute") == "2006/1149"
        for row in pathology_rows
    )

    assert replay.timelines is not None
    for label in ("1", "2", *[str(number) for number in range(4, 16)]):
        address = LegalAddress(
            path=(
                ("section", "2"),
                ("subsection", "1"),
                ("paragraph", label),
            )
        )
        version = select_active_version(replay.timelines[address], "2006-12-08")
        assert version is not None
        assert version.content is None


def test_2018_1069_whole_section_replace_keeps_owned_body_after_temporary_overlay() -> None:
    replay = replay_xml_for_test("2018/1069", mode="official_consolidation", quiet=True)

    section_4 = replay.materialized_state.find_section("4")
    section_6 = replay.materialized_state.find_section("6")

    assert section_4 is not None
    assert section_6 is not None
    section_4_text = " ".join(irnode_to_text(section_4).split())
    section_6_text = " ".join(irnode_to_text(section_6).split())

    assert "Valtionavustusta yksityistien rakentamiseen on haettava" in section_4_text
    assert "Avustusta ei makseta ilman erityistä syytä" in section_4_text
    assert "Tiekunnan on vuosittain haettava avustuksen maksatusta" in section_6_text
    assert "Työllisyys-, kehittämis- ja hallintokeskus maksaa" in section_6_text


def test_2006_1096_temporary_subsection_replace_preserves_untouched_base_subsection() -> None:
    replay = replay_xml_for_test("2006/1096", mode="official_consolidation", quiet=True)

    section = replay.materialized_state.find_section("1")

    assert section is not None
    text = " ".join(irnode_to_text(section).split())
    assert "Valtioneuvoston jäsenille maksetaan tehtävän asianmukaisen hoitamisen vaatima palkkio." in text
    assert "vähennettynä viidellä prosentilla" in text


def test_2019_1239_permanent_subsection_replace_rebases_over_active_temporary_parent() -> None:
    replay = replay_xml_for_test("2019/1239", mode="official_consolidation", quiet=True)

    section = replay.materialized_state.find_section("1")

    assert section is not None
    text = " ".join(irnode_to_text(section).split())
    assert "alueen pilaantuneisuuden selvittämisen ja pilaantuneen alueen puhdistamisen järjestämisessä" in text
    assert "Avustusta ei myönnetä yritykselle" in text


def test_2014_1444_subsection_group_rebase_drops_expired_temporary_child() -> None:
    migration_events: list[MigrationEvent] = []
    replay = replay_xml_for_test(
        "2014/1444",
        mode="official_consolidation",
        quiet=True,
        migration_ledger=migration_events,
    )

    section = replay.materialized_state.find_section("3", "1")

    assert section is not None
    subsections = [
        child
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION
    ]
    assert [child.label for child in subsections] == [
        "1",
        "2",
        "3",
        "4",
        "5",
        "6",
    ]
    subsection_text = {
        child.label: " ".join(irnode_to_text(child).split())
        for child in subsections
    }
    assert "Digitaalinen Eurooppa -ohjelman" in subsection_text["3"]
    assert "18 alakohdan" in subsection_text["4"]
    assert "komission aikaisempaan päätökseen perustuva" in subsection_text["5"]
    assert (
        "rahoitushakemuksen jättämisen jälkeen"
        in subsection_text["6"]
    )
    target_prefix = (("chapter", "1"), ("section", "3"))
    assert replay.timelines is not None
    subsection_6_timeline = replay.timelines[
        LegalAddress(path=target_prefix + (("subsection", "6"),))
    ]
    subsection_6_timeline_text = tuple(
        " ".join(irnode_to_text(version.content).split())
        for version in subsection_6_timeline.versions
        if version.content is not None
    )
    assert any(
        "Rahoitusta voidaan myöntää vain toimintaan"
        in version_text
        for version_text in subsection_6_timeline_text
    )
    assert any(
        version.variant_kind == "temporary"
        and version.expires == "2022-01-01"
        for version in subsection_6_timeline.versions
    )
    text = " ".join(irnode_to_text(section).split())
    assert "Rahoitusta voidaan myöntää vain toimintaan, joka tapahtuu rahoitushakemuksen jättämisen jälkeen." in text
    assert "Edellä 1 §:n 6 momentissa tarkoitettua rahoitusta voidaan myöntää" not in text
    target_migrations = [
        event
        for event in migration_events
        if (
            event.source_statute == "2023/1173"
            and event.from_address.path[:-1] == target_prefix
            and event.to_address.path[:-1] == target_prefix
        )
    ]
    assert {
        (
            event.from_address.path[-1],
            event.to_address.path[-1],
            event.effective,
        )
        for event in target_migrations
    } == {
        (("subsection", "3"), ("subsection", "4"), "2023-12-29"),
        (("subsection", "4"), ("subsection", "5"), "2023-12-29"),
        (("subsection", "5"), ("subsection", "6"), "2023-12-29"),
    }
    assert len(target_migrations) == 3
    target_op_ids = {"op_0", "op_1", "op_2"}
    assert not [
        finding
        for finding in replay.findings
        if (
            finding.source_statute == "2023/1173"
            and finding.detail.get("op_id") in target_op_ids
            and (
                "RELABEL_SKIPPED" in finding.kind
                or finding.kind
                == "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED"
            )
        )
    ]
    terminal_receipts = [
        receipt
        for receipt in replay.write_receipts
        if (
            "subsection_relabel_expired_temporary_destination_consume"
            in receipt.recovery_rule_ids
        )
    ]
    assert len(terminal_receipts) == 1
    terminal_receipt = terminal_receipts[0]
    assert terminal_receipt.op_id == "op_2"
    assert terminal_receipt.removed_paths == (
        target_prefix + (("subsection", "6"),),
    )
    assert terminal_receipt.renumbered_paths == (
        (
            target_prefix + (("subsection", "5"),),
            target_prefix + (("subsection", "6"),),
        ),
    )
    rebased_replace_path = target_prefix + (("subsection", "4"),)
    rebased_replace_receipts = [
        receipt
        for receipt in replay.write_receipts
        if (
            "subsection_replace_standalone_tail_append"
            in receipt.recovery_rule_ids
            and receipt.bound_target_path == rebased_replace_path
        )
    ]
    assert len(rebased_replace_receipts) == 1
    rebased_replace_landing = rebased_replace_path + (("content", ""),)
    assert rebased_replace_receipts[0].landed_primary_path == (
        rebased_replace_landing
    )
    assert rebased_replace_receipts[0].replaced_paths == (
        rebased_replace_landing,
    )


def test_2014_1444_atomic_subsection_wave_is_live_in_lightweight_replay() -> None:
    replay = replay_xml_for_test(
        "2014/1444",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )

    section = replay.replay_fold_state.find_section("3", "1")

    assert section is not None
    subsections = [
        child
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION
    ]
    assert [child.label for child in subsections] == [
        "1",
        "2",
        "3",
        "4",
        "5",
        "6",
    ]
    assert "Digitaalinen Eurooppa -ohjelman" in irnode_to_text(
        subsections[2]
    )
    assert not [
        finding
        for finding in replay.findings
        if finding.kind
        == "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED"
    ]


def test_replay_xml_2016_258_section_3_matches_oracle_version_anchor() -> None:
    """official_consolidation should anchor 2016/258 to the oracle-version amendment date.

    Oracle version ``fin@20211199`` is keyed by amendment ``2021/1199``, whose
    own entry-into-force date is ``2021-12-31``. On that anchored date the
    temporary 3 § text from 2019/1458 (valid through 2021-12-31, exclusive
    expires 2022-01-01) is STILL IN FORCE, and the Finlex consolidation keeps
    it — both moments (the 7 §:n 2 mom sairaankuljetus moment and the
    6 §:n 1 mom omakustannus moment) are present, matching the oracle.
    """
    replay = pinned_replay("2016/258", mode="official_consolidation", quiet=True)

    section = replay.materialized_state.find_section("3")
    assert section is not None
    text = " ".join(irnode_to_text(section).split())
    assert replay.materialization_spec is not None
    assert replay.materialization_spec.as_of == "2021-12-31"

    assert text.count("Valtion maksuperustelain 7 §:n 2 momentissa") == 1
    assert text.count("Valtion maksuperustelain 6 §:n 1 momentissa") == 1


def test_replay_xml_2016_769_keeps_replacements_after_same_wave_chapter_migration() -> None:
    """Migrated chapter-2a snapshots own completeness on the operation field.

    2017/52 rehomes §§14–16 into chapter 2a.  The uncovered migrated-section
    snapshots must keep those replacements and name ``complete_subtree`` on
    ``LegalOperation.snapshot_ownership`` rather than stamping payload attrs.
    """
    lo_ops: list[LegalOperation] = []
    replay = pinned_replay(
        "2016/769",
        oracle_version="20180012",
        mode="official_consolidation",
        quiet=True,
        build_full_products=True,
        lo_ops_out=lo_ops,
    )
    sections = extract_ir_sections(replay.materialized_state.ir)

    section_14 = " ".join(irnode_to_text(sections["chapter:2a/section:14"]).split())
    section_16 = " ".join(irnode_to_text(sections["chapter:2a/section:16"]).split())

    assert "seuraavat tiedot 4 §:ssä tarkoitetuista veroista" in section_14
    assert "7 §:ssä tarkoitettuja veroja koskevat tiedot" not in section_14
    assert "eikä 34 §:stä muuta johdu" in section_16
    assert "4 §:ssä tarkoitettuja veroja" in section_16
    migrated_snapshots = {
        str(op.target): op
        for op in lo_ops
        if op.witness_rule_id
        == "fi.recovery.uncovered_chapter_migrated_section_snapshot"
    }
    assert set(migrated_snapshots) == {
        "chapter:2a/section:14",
        "chapter:2a/section:15",
        "chapter:2a/section:16",
    }
    assert all(
        op.payload is not None
        and op.snapshot_ownership == "complete_subtree"
        and "lawvm_tail_policy" not in op.payload.attrs
        and "lawvm_payload_completeness_kind" not in op.payload.attrs
        for op in migrated_snapshots.values()
    )


def test_replay_xml_2022_213_keeps_future_repeal_at_oracle_cutoff() -> None:
    replay = pinned_replay("2022/213", mode="official_consolidation", quiet=True)

    section = replay.materialized_state.find_section("3")
    assert section is not None
    text = " ".join(irnode_to_text(section).split())

    assert replay.materialization_spec is not None
    assert replay.materialization_spec.as_of == "2026-01-16"
    assert "kuluttajansuojalain (38/1978) 6 a luvun 11 §:n 2 momenttia;" in text
    assert "3) 4)" not in text


def test_replay_xml_1992_110_does_not_project_mixed_future_repeal_insert() -> None:
    replay = pinned_replay("1992/110", mode="official_consolidation", quiet=True)

    assert replay.materialization_spec is not None
    assert replay.materialization_spec.as_of < "2027-01-01"
    section_15b = replay.materialized_state.find_section("15b")
    section_15k = replay.materialized_state.find_section("15k")

    assert section_15b is not None
    text_15b = " ".join(irnode_to_text(section_15b).split())
    assert "Poliisihenkilöstön täydentäminen" in text_15b
    assert section_15k is None


def test_replay_xml_2021_616_applies_corrigendum_without_collapsing_spacing() -> None:
    replay = pinned_replay("2021/616", mode="official_consolidation", quiet=True)

    section = replay.materialized_state.find_node("section", "69", "chapter", "8")
    assert section is not None

    text = " ".join(irnode_to_text(section).split())
    assert "Lain 2 § tulee kuitenkin voimaan vasta 1 päivänä tammikuuta 2023." in text
    assert "voimaavasta" not in text
    assert "voimaanvasta" not in text


def test_replay_xml_1982_91_repairs_source_sec_131_label() -> None:
    replay = pinned_replay("1982/91", mode="official_consolidation", quiet=True)

    section = replay.materialized_state.find_section("1")
    assert section is not None
    assert replay.materialized_state.find_section("131") is None

    text = " ".join(irnode_to_text(section).split())
    assert "Maa-aineslain 2 §:n 1 momentin 2 kohdassa" in text
    assert "rakennuslupaa;" in text
    assert "muuta näihin verrattavaa lupaa tai suunnitelmaa." in text
    assert "Täten kumotaan 5 päivänä helmikuuta 1982 annetun maa-ainesasetuksen" not in text


def test_replay_xml_1966_258_repairs_chapter_6_section_78_source_label() -> None:
    replay = replay_xml_for_test("1966/258", mode="official_consolidation", quiet=True)

    bogus = replay.materialized_state.find_node("section", "75", "chapter", "6")
    section = replay.materialized_state.find_node("section", "78", "chapter", "6")

    assert bogus is None
    assert section is not None
    text = " ".join(irnode_to_text(section).split())
    assert "Vuokrasopimusta koskeva riita voidaan saattaa" in text
    assert "heidän yhteisestä pyynnöstään sovittelun" not in text


def test_replay_xml_1995_386_uses_destination_payload_for_2003_relabels() -> None:
    from lawvm.core.timeline_addresses import (
        STRUCTURAL_RENUMBER_SNAPSHOT_ATTR,
    )

    replay = replay_xml_for_test(
        "1995/386",
        mode="official_consolidation",
        quiet=True,
        as_of="2003-09-01",
    )

    section_27g = replay.materialized_state.find_node("section", "27g", "chapter", "6a")
    section_27k = replay.materialized_state.find_node("section", "27k", "chapter", "6a")

    assert section_27g is not None
    text_27g = " ".join(irnode_to_text(section_27g).split())
    assert replay.timelines is not None
    timeline_27g = replay.timelines[
        LegalAddress(path=(("chapter", "6a"), ("section", "27g")))
    ]
    incoming_versions = tuple(
        version
        for version in timeline_27g.versions
        if version.content is not None
        and version.source is not None
        and version.source.statute_id == "2003/444"
        and version.content.attrs.get(STRUCTURAL_RENUMBER_SNAPSHOT_ATTR) == "1"
    )
    assert len(incoming_versions) == 1
    incoming_content = incoming_versions[0].content
    assert incoming_content is not None
    assert incoming_content.children[0].text == "27 g §"
    assert (
        "27 f §:ssä tarkoitettuun verkkopalvelun keskeytymiseen"
        in irnode_to_text(incoming_content)
    )
    assert text_27g.startswith("27 g § Vastuutahot")
    assert "27 f §:ssä tarkoitettuun verkkopalvelun keskeytymiseen" in text_27g
    assert "Sähköntoimituksen keskeyttäminen vähittäismyyjästä" not in text_27g

    assert section_27k is not None
    text_27k = " ".join(irnode_to_text(section_27k).split())
    assert text_27k.startswith("27 k § Jakeluverkonhaltijan oikeus purkaa sähköverkkosopimus")
    assert "Sähköverkkosopimuksen ja sähkönmyyntisopimuksen saa kuluttajan maksuviivästyksen" in text_27k
    assert "Vastuutahot" not in text_27k


def test_replay_xml_1973_36_materializes_live_missing_sections() -> None:
    """1973/36 must retain the live Finland bug-family sections end to end."""
    replay = pinned_replay(
        "1973/36",
        mode="official_consolidation",
        quiet=True,
    )

    def _section_text(chapter_label: str, section_label: str) -> str:
        section = replay.materialized_state.find_node("section", section_label, "chapter", chapter_label)
        assert section is not None, f"missing chapter {chapter_label} / section {section_label}"
        return " ".join(irnode_to_text(section).split())

    assert _section_text("3", "15").startswith("15 § Yksityisellä lasten päivähoidolla tarkoitetaan")
    assert _section_text("3", "16").startswith("16 § Jollei tässä laissa muuta säädetä")
    assert _section_text("3", "17").startswith("17 § Yksityisen lasten päivähoidon osalta")
    assert _section_text("3", "18").startswith("18 § Sosiaali- ja terveysalan lupa- ja valvontavirasto")
    assert _section_text("4", "27").startswith("27 § Kunnan on huolehdittava siitä")
    assert _section_text("4", "32").startswith("32 § Hallinto-oikeuden päätökseen ei saa hakea muutosta")
    timeline_27 = replay.timelines[
        LegalAddress(path=(("chapter", "4"), ("section", "27")))
    ]
    reinstatements = tuple(
        version
        for version in timeline_27.versions
        if version.content is not None
        and version.source is not None
        and version.source.statute_id == "2012/909"
    )
    assert len(reinstatements) == 1
    assert reinstatements[0].effective == "2013-01-01"


@pytest.mark.slow
def test_replay_xml_1987_1250_chapter_scoped_kumotaan_repeals_right_section() -> None:
    """A chapter-scoped kumotaan repeals the named chapter's section, not a homonym.

    2004/1320 declares "kumotaan ... 10 luvun 5 d ja 9 b § ...".  Section 5 d also
    exists in chapter 1, so an unscoped uncovered-kumotaan recovery resolved the
    bare label to the first 5 d in document order (chapter 1) and removed the wrong
    section, leaving the genuinely-repealed chapter:10/section:5d live.  The
    chapter-aware recovery must repeal chapter:10/section:5d and leave
    chapter:1/section:5d untouched.
    """
    replay = pinned_replay("1987/1250", mode="official_consolidation", quiet=True)

    repealed = replay.materialized_state.find_node("section", "5d", "chapter", "10")
    assert repealed is None, "10 luvun 5 d § must be repealed by 2004/1320"

    untouched = replay.materialized_state.find_node("section", "5d", "chapter", "1")
    assert untouched is not None, "1 luvun 5 d § must remain live"
    assert " ".join(irnode_to_text(untouched).split()).startswith("5 d § Pääomalainalle")


@pytest.mark.slow
def test_replay_xml_1996_931_temporary_whole_section_insert_snapshots_source_payload() -> None:
    """2023/1191 §43a is a temporary whole-section overlay, not stale fold text."""
    lo_ops: list[LegalOperation] = []
    replay = pinned_replay(
        "1996/931",
        mode="official_consolidation",
        quiet=True,
        lo_ops_out=lo_ops,
    )

    snapshot = next(
        op
        for op in lo_ops
        if op.op_id == "snapshot_section_43a" and op.source is not None and op.source.statute_id == "2023/1191"
    )
    assert snapshot.payload is not None
    snapshot_text = " ".join(irnode_to_text(snapshot.payload).split())
    assert "616/2021" in snapshot_text
    assert "vuosina 2004" not in snapshot_text

    section = replay.materialized_state.find_node("section", "43a", "chapter", "6")
    assert section is not None
    rendered = " ".join(irnode_to_text(section).split())
    assert "616/2021" in rendered
    assert "vuosina 2004" not in rendered


def test_replay_xml_2011_806_pure_kumotaan_subsection_keeps_chapter_scope() -> None:
    """2025/1104 repeals 8 luvun 21 §:n 3 momentti, not chapter 7's §21."""
    lo_ops: list[LegalOperation] = []
    replay = replay_xml_for_test(
        "2011/806",
        mode="legal_pit",
        quiet=True,
        lo_ops_out=lo_ops,
        as_of="2026-01-01",
    )

    repeal_ops = [
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2025/1104"
        and op.target
        == LegalAddress(
            path=(
                ("chapter", "8"),
                ("section", "21"),
                ("subsection", "3"),
            )
        )
    ]
    assert len(repeal_ops) == 1
    assert repeal_ops[0].action is StructuralAction.REPEAL
    assert repeal_ops[0].payload is None
    assert repeal_ops[0].parse_witness is not None

    chapter_7_section_21 = replay.materialized_state.find_section("21", "7")
    assert chapter_7_section_21 is not None
    chapter_7_subsection_3 = next(
        child for child in chapter_7_section_21.children if child.kind is IRNodeKind.SUBSECTION and child.label == "3"
    )
    assert chapter_7_subsection_3.attrs.get("lawvm_repeal_placeholder") is None
    chapter_8_section_21 = replay.materialized_state.find_section("21", "8")
    assert chapter_8_section_21 is not None
    assert not any(
        child.kind is IRNodeKind.SUBSECTION and child.label == "3"
        for child in chapter_8_section_21.children
    )


def test_replay_xml_2007_1175_pure_kumotaan_item_repeals_item_four() -> None:
    """2009/664 pure-kumotaan clause repeals 2 §:n 4 kohta with no body payload."""
    lo_ops: list[LegalOperation] = []
    cutoff_replay = pinned_replay(
        "2007/1175",
        oracle_version="20090664",
        mode="official_consolidation",
        quiet=True,
        lo_ops_out=lo_ops,
    )

    repeal_ops = [
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2009/664"
        and op.target
        == LegalAddress(
            path=(
                ("section", "2"),
                ("subsection", "1"),
                ("paragraph", "4"),
            )
        )
    ]
    assert len(repeal_ops) == 1
    assert repeal_ops[0].action is StructuralAction.REPEAL
    assert repeal_ops[0].payload is None
    assert repeal_ops[0].parse_witness is not None

    cutoff_section = cutoff_replay.materialized_state.find_section("2")
    assert cutoff_section is not None
    cutoff_text = " ".join(irnode_to_text(cutoff_section).split())
    assert "aikataulun mukainen yhteysalusliikenne (liite 4); sekä" in cutoff_text

    effective_replay = pinned_replay(
        "2007/1175",
        oracle_version="20090664",
        mode="legal_pit",
        quiet=True,
        as_of="2009-09-01",
    )
    section = effective_replay.materialized_state.find_section("2")
    assert section is not None
    subsection = next(child for child in section.children if child.kind is IRNodeKind.SUBSECTION and child.label == "1")
    assert not any(
        child.kind is IRNodeKind.PARAGRAPH and child.label == "4"
        for child in subsection.children
    )
    assert "aikataulun mukainen yhteysalusliikenne" not in " ".join(
        irnode_to_text(subsection).split()
    )


@pytest.mark.slow
def test_replay_xml_1980_55_sec1_keeper_repeal_list_reaches_section_12f() -> None:
    """2015/521 sec_1 fallback must not truncate parent-owned targets after a conjunction."""
    lo_ops: list[LegalOperation] = []
    replay = replay_xml_for_test(
        "1980/55",
        mode="official_consolidation",
        quiet=True,
        lo_ops_out=lo_ops,
    )

    repeal_markers = [
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2015/521"
        and op.target == LegalAddress(path=(("section", "12f"),))
        and op.payload is not None
        and op.payload.attrs.get("lawvm_repeal_placeholder") == "1"
    ]
    assert len(repeal_markers) == 1

    section = replay.materialized_state.find_node("section", "12f")
    assert section is not None
    assert section.attrs.get("lawvm_repeal_placeholder") == "1"
    assert " ".join(irnode_to_text(section).split()) == "12 f §"


def test_pure_kumotaan_subsection_injection_skips_unscoped_duplicate_sections() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="21",
                        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="3"),),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="8",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="21",
                        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="3"),),
                    ),
                ),
            ),
        ),
    )

    lo_ops: list[LegalOperation] = []
    result = _inject_pure_kumotaan_subsection_repeal_ops(
        lo_ops,
        amendment_id="2025/1104",
        source_title="",
        kumotaan_subsection_targets=(
            KumotaanSubsectionTarget(
                section_label="21",
                subsection_labels=("3",),
            ),
        ),
        amendment_effective_date=dt.date(2025, 12, 15),
        state=ReplayState(ir=body),
        source_raw_text="kumotaan 21 §:n 3 momentti",
    )

    assert result.injected_count == 0
    assert lo_ops == []
    assert len(result.skipped_targets) == 1
    skipped = result.skipped_targets[0]
    assert skipped.reason == "ambiguous_duplicate_section_label_without_source_scope"
    assert skipped.section_label == "21"
    assert skipped.subsection_labels == ("3",)
    assert {address.path for address in skipped.candidate_paths} == {
        (("chapter", "3"), ("section", "21")),
        (("chapter", "8"), ("section", "21")),
    }


def test_pure_kumotaan_subsection_injection_preserves_exact_chapter_scope() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=tuple(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label=chapter,
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="5",
                        children=(
                            IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                            IRNode(kind=IRNodeKind.SUBSECTION, label="2"),
                        ),
                    ),
                ),
            )
            for chapter in ("1", "2")
        ),
    )

    lo_ops: list[LegalOperation] = []
    result = _inject_pure_kumotaan_subsection_repeal_ops(
        lo_ops,
        amendment_id="2026/1",
        source_title="",
        kumotaan_subsection_targets=(
            KumotaanSubsectionTarget(
                chapter_label="1",
                section_label="5",
                subsection_labels=("1",),
            ),
            KumotaanSubsectionTarget(
                chapter_label="2",
                section_label="5",
                subsection_labels=("2",),
            ),
        ),
        amendment_effective_date=dt.date(2026, 1, 1),
        state=ReplayState(ir=body),
        source_raw_text=(
            "kumotaan 1 luvun 5 §:n 1 momentti ja "
            "2 luvun 5 §:n 2 momentti"
        ),
    )

    assert result.injected_count == 2
    assert {op.target.path for op in lo_ops} == {
        (
            ("chapter", "1"),
            ("section", "5"),
            ("subsection", "1"),
        ),
        (
            ("chapter", "2"),
            ("section", "5"),
            ("subsection", "2"),
        ),
    }


def test_pure_kumotaan_subsection_injection_skips_label_reused_by_same_group_snapshot() -> None:
    section_path = (("chapter", "5"), ("section", "32"))
    lo_ops: list[LegalOperation] = [
        LegalOperation(
            op_id="snapshot_section_32",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="32",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="32 §"),
                    IRNode(kind=IRNodeKind.SUBSECTION, label="3", text="moved old 2 mom"),
                ),
            ),
            source=OperationSource(statute_id="1991/1081"),
        )
    ]
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="5",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="32",
                        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="3"),),
                    ),
                ),
            ),
        ),
    )

    result = _inject_pure_kumotaan_subsection_repeal_ops(
        lo_ops,
        amendment_id="1991/1081",
        source_title="",
        kumotaan_subsection_targets=(
            KumotaanSubsectionTarget(
                section_label="32",
                subsection_labels=("3",),
            ),
        ),
        amendment_effective_date=dt.date(1991, 9, 1),
        state=ReplayState(ir=body),
        source_raw_text=(
            "kumotaan 32 §:n 3 momentti, lisätään 32 §:ään uusi 2 momentti, "
            "jolloin nykyinen 2 momentti siirtyy 3 momentiksi"
        ),
    )

    assert result.injected_count == 0
    assert [op.op_id for op in lo_ops] == ["snapshot_section_32"]


def test_pure_kumotaan_subsection_injection_withholds_unowned_snapshot_carry() -> None:
    section_path = (("chapter", "7"), ("section", "36"))
    lo_ops: list[LegalOperation] = [
        LegalOperation(
            op_id="snapshot_section_36",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="36",
                children=(
                    IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                    IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="stale carried text"),
                ),
            ),
            source=OperationSource(statute_id="2008/617"),
        )
    ]
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="7",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="36",
                        children=(
                            IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                            IRNode(kind=IRNodeKind.SUBSECTION, label="2"),
                        ),
                    ),
                ),
            ),
        ),
    )

    result = _inject_pure_kumotaan_subsection_repeal_ops(
        lo_ops,
        amendment_id="2008/617",
        source_title="",
        kumotaan_subsection_targets=(
            KumotaanSubsectionTarget(
                section_label="36",
                subsection_labels=("2",),
            ),
        ),
        amendment_effective_date=dt.date(2008, 10, 6),
        state=ReplayState(ir=body),
        source_raw_text="kumotaan 36 §:n 2 momentti, muutetaan 36 §:n 1 momentti seuraavasti:",
    )

    assert result.injected_count == 0
    assert [op.op_id for op in lo_ops] == ["snapshot_section_36"]
    assert len(result.skipped_targets) == 1
    assert result.skipped_targets[0].reason == (
        "snapshot_carried_subsection_without_typed_repeal_or_migration_owner"
    )


def test_extract_kumotaan_subsection_targets_normalizes_split_momentti_unit() -> None:
    johto = (
        "kumotaan työttömyysturvalain (602/84) 16 §:n 6 mo- mentti, "
        "26 §:n 3 momentti ja 48 §:n 4 momentti, muutetaan 12 §"
    )

    assert _extract_kumotaan_subsection_targets(johto) == (
        KumotaanSubsectionTarget(
            section_label="16",
            subsection_labels=("6",),
        ),
        KumotaanSubsectionTarget(
            section_label="26",
            subsection_labels=("3",),
        ),
        KumotaanSubsectionTarget(
            section_label="48",
            subsection_labels=("4",),
        ),
    )


def test_replay_xml_1984_602_pure_kumotaan_split_momentti_repeals_section_16_subsection_6() -> None:
    """1996/666 writes ``16 §:n 6 mo- mentti``; the split unit still repeals §16(6)."""
    lo_ops: list[LegalOperation] = []
    replay = replay_xml_for_test(
        "1984/602",
        mode="official_consolidation",
        quiet=True,
        lo_ops_out=lo_ops,
    )

    pure_ops = [
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "1996/666"
        and op.witness_rule_id == FI_RECOVERY_PURE_KUMOTAAN_SUBSECTION_REPEAL_RULE_ID
    ]
    assert {op.target for op in pure_ops} >= {
        LegalAddress(path=(("chapter", "4"), ("section", "16"), ("subsection", "6"))),
        LegalAddress(path=(("chapter", "6"), ("section", "26"), ("subsection", "3"))),
    }

    section = replay.products.materialized_state.find_section("16", "4")
    assert section is not None
    subsection = next(child for child in section.children if child.kind is IRNodeKind.SUBSECTION and child.label == "6")
    assert subsection.attrs.get("lawvm_repeal_placeholder") == "1"
    assert "Osa-aikaeläkettä saavan henkilön" not in " ".join(irnode_to_text(subsection).split())
    assert any(
        finding.kind == "PARSE.PURE_REPEAL_CLAUSE_RECONSTRUCTED"
        and finding.source_statute == "1996/666"
        and finding.detail.get("rule_id") == FI_RECOVERY_PURE_KUMOTAAN_SUBSECTION_REPEAL_RULE_ID
        and finding.detail.get("target_norm") == "16:6"
        for finding in replay.findings
    )


def test_replay_xml_cross_layout_wrapper_exclusion_reaches_full_process() -> None:
    replay = pinned_replay("1982/710", mode="official_consolidation", quiet=True)
    materialized_bytes = _canonical_materialized_ir_bytes(
        replay.products.materialized_state.ir
    )
    assert len(materialized_bytes) == 80_174
    assert hashlib.sha256(materialized_bytes).hexdigest() == (
        "779563ddeb2db0ae73df5112e4278dffae6ff735dfedaa411ea511c15074f040"
    )
    assert replay.timelines is not None
    timeline_bytes = _canonical_full_timeline_history_bytes(replay.timelines)
    assert len(timeline_bytes) == 759_126
    assert hashlib.sha256(timeline_bytes).hexdigest() == (
        "c1299de5d0c7d054fa8144d32a010b33c98e3230f4731b1bdabac4fbc7426107"
    )

    expected_history_rows = {
        "chapter:3/section:26a": (
            LegalAddress(path=(("chapter", "3"), ("section", "26a"))),
            "2015/263",
            "landed_exact_timeline_vts_repeal_P_26a",
            3,
            "fi-recovery:2015/263:f81f12038aad598d4f2f",
        ),
        "chapter:3/section:27a": (
            LegalAddress(path=(("chapter", "3"), ("section", "27a"))),
            "2005/937",
            "landed_exact_timeline_vts_repeal_P_27a",
            1,
            "fi-recovery:2005/937:752162084690f526830e",
        ),
        "chapter:3/section:27b": (
            LegalAddress(path=(("chapter", "3"), ("section", "27b"))),
            "2005/937",
            "landed_exact_timeline_vts_repeal_P_27b",
            2,
            "fi-recovery:2005/937:1023cf3fc4c64ea8bea8",
        ),
        "chapter:3/section:27c": (
            LegalAddress(path=(("chapter", "3"), ("section", "27c"))),
            "2005/937",
            "landed_exact_timeline_vts_repeal_P_27c",
            3,
            "fi-recovery:2005/937:1c5e9d210545ce7058ea",
        ),
    }
    history_findings = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "TIME.FI_RECOGNIZER_EFFECT_HISTORY_COALESCED"
    )
    assert len(history_findings) == 4
    findings_by_target = {
        cast(str, finding.detail["target"]): finding
        for finding in history_findings
    }
    assert set(findings_by_target) == set(expected_history_rows)
    for target, (
        address,
        source_statute,
        retained_op_id,
        retained_sequence,
        coalesced_op_id,
    ) in expected_history_rows.items():
        finding = findings_by_target[target]
        assert finding.source_statute == source_statute
        assert finding.detail["rule_id"] == (
            "fi.timeline_history.recognizer_effect_coalescence.v1"
        )
        assert finding.detail["input_emission_count"] == 2
        assert finding.detail["retained_version_count"] == 1
        assert finding.detail["coalesced_duplicate_count"] == 1
        assert finding.detail["contract_status"] == (
            "process_local_pending_owner_freeze_ratification"
        )
        assert finding.detail["replay_authorized"] is False
        emissions = {
            cast(str, emission["disposition"]): emission
            for emission in _finding_emissions(finding)
        }
        assert set(emissions) == {"retained", "coalesced"}
        retained = emissions["retained"]
        coalesced = emissions["coalesced"]
        assert retained["recognizer_rule_id"] == "fi.repeal_vts_voimaantulo"
        assert coalesced["recognizer_rule_id"] == (
            "fi.recovery.uncovered_kumotaan"
        )
        assert retained["effect_id"] == coalesced["effect_id"]
        retained_operation = _finding_operation(retained)
        coalesced_operation = _finding_operation(coalesced)
        assert retained_operation["op_id"] == retained_op_id
        assert retained_operation["sequence"] == retained_sequence
        assert coalesced_operation["op_id"] == coalesced_op_id
        assert retained_operation["source"] == coalesced_operation["source"]

        source_versions = tuple(
            version
            for version in replay.timelines[address].versions
            if version.source is not None
            and version.source.statute_id == source_statute
            and version.replay_origin is not None
            and version.replay_origin.action is StructuralAction.REPEAL
        )
        assert len(source_versions) == 1
        version = source_versions[0]
        assert version.replay_origin is not None
        assert version.replay_origin.op_id == retained_op_id
        assert version.operation_sequence == retained_sequence
        assert version.snapshot_ownership == "tombstone"
        assert select_active_version(
            replay.timelines[address],
            version.effective,
        ) is version

    wrapper_exclusions = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "TIME.TARGET_STATE_COMMENCEMENT_EXCLUDED"
        and finding.source_statute == "2008/1020"
    )
    assert len(wrapper_exclusions) == 1
    assert wrapper_exclusions[0].detail["scopes"] == ("target_provision",)
    assert wrapper_exclusions[0].detail["rule_ids"] == (
        "meta_parse:commencement_target_provision",
    )


def test_replay_xml_2007_829_pure_kumotaan_subsection_repeals_section_36_subsection_2() -> None:
    """2008/617 repeals 36 §:n 2 momentti even though the body rewrites §36."""
    lo_ops: list[LegalOperation] = []
    replay = replay_xml_for_test(
        "2007/829",
        mode="legal_pit",
        quiet=True,
        lo_ops_out=lo_ops,
        as_of="2008-10-06",
    )

    pure_ops = [
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2008/617"
        and op.witness_rule_id == FI_RECOVERY_PURE_KUMOTAAN_SUBSECTION_REPEAL_RULE_ID
    ]
    assert {op.target for op in pure_ops} >= {
        LegalAddress(path=(("chapter", "5"), ("section", "26"), ("subsection", "4"))),
        LegalAddress(path=(("chapter", "7"), ("section", "36"), ("subsection", "2"))),
    }

    section = replay.products.materialized_state.find_section("36", "7")
    assert section is not None
    subsection = next(child for child in section.children if child.kind is IRNodeKind.SUBSECTION and child.label == "2")
    assert subsection.attrs.get("lawvm_repeal_placeholder") == "1"
    assert "Leasingkustannuksilla tarkoitetaan" not in " ".join(irnode_to_text(subsection).split())
    assert any(
        finding.kind == "PARSE.PURE_REPEAL_CLAUSE_RECONSTRUCTED"
        and finding.source_statute == "2008/617"
        and finding.detail.get("rule_id") == FI_RECOVERY_PURE_KUMOTAAN_SUBSECTION_REPEAL_RULE_ID
        and finding.detail.get("target_norm") == "36:2"
        for finding in replay.findings
    )


def test_replay_xml_2021_947_definition_items_continue_after_tail_prose_wrapper() -> None:
    replay = replay_xml_for_test("2021/947", mode="official_consolidation", quiet=True)

    section = replay.products.materialized_state.find_section("2", "1")
    assert section is not None
    subsections = [child for child in section.children if child.kind == IRNodeKind.SUBSECTION]
    assert len(subsections) == 1

    paragraphs = [child for child in subsections[0].children if child.kind == IRNodeKind.PARAGRAPH]
    assert [paragraph.label for paragraph in paragraphs[-21:]] == [
        "20",
        "21",
        "22",
        "23",
        "24",
        "25",
        "26",
        "27",
        "28",
        "29",
        "30",
        "31",
        "32",
        "33",
        "34",
        "35",
        "36",
        "37",
        "38",
        "39",
        "40",
    ]
    kohta20 = next(paragraph for paragraph in paragraphs if paragraph.label == "20")
    tail_wrapups = [
        child
        for child in kohta20.children
        if child.kind == IRNodeKind.WRAP_UP and child.attrs.get("__tail_prose__") == "1"
    ]
    assert len(tail_wrapups) == 1
    assert "toiminta johtuu suoraan tästä tehtävästä" in (tail_wrapups[0].text or "")

    assert any(
        finding.kind == "BASE_TAIL_PROSE_ABSORB"
        and "numeric-list continuation wrapper" in str(finding.detail.get("before") or "")
        for finding in replay.findings
    )


def test_replay_xml_1998_132_sparse_osalta_omission_repeals_branch_row() -> None:
    replay_meta: dict[str, object] = {}
    replay = replay_xml_for_test("1998/132", mode="legal_pit", quiet=True, replay_meta_out=replay_meta)
    sections = extract_ir_sections(replay.materialized_state.ir)
    section_1_text = " ".join(irnode_to_text(sections["section:1"]).split())
    observations = cast(list[dict[str, object]], replay_meta.get("elaboration_observations") or [])

    assert "Oulunseutu (Oulussa)" in section_1_text
    assert "Pudasjärvi (st)" not in section_1_text
    assert any(
        isinstance(row, dict)
        and row.get("kind") == "ELAB.SPARSE_PARTIAL_SCOPE_ROW_OMISSION_REPEAL"
        and row.get("source_statute") == "1999/77"
        for row in observations
    )


def test_replay_xml_1953_317_routes_title_mismatch_to_vts_side_repeal_only() -> None:
    replay = pinned_replay("1953/317", mode="official_consolidation", quiet=True)
    sections = extract_ir_sections(replay.materialized_state.ir)
    section_5_text = " ".join(irnode_to_text(sections["chapter:2/section:5"]).split())

    assert "section:20" not in sections
    assert "Tasavallan presidentti määrää" in section_5_text


def test_replay_xml_1987_1203_preserves_jolloin_section_renumber_chain() -> None:
    replay = pinned_replay("1987/1203", mode="official_consolidation", quiet=True)

    section_11 = replay.materialized_state.find_section("11")
    section_12 = replay.materialized_state.find_section("12")

    assert section_11 is not None
    assert section_12 is not None

    text_11 = " ".join(irnode_to_text(section_11).split())
    text_12 = " ".join(irnode_to_text(section_12).split())

    assert text_11.startswith("11 § Tarkemmat määräykset")
    assert "valtiovarainministeriö" in text_11
    assert text_12.startswith("12 § Voimaantulo")
    assert "Tämä asetus tulee voimaan 1 päivänä tammikuuta 1988." in text_12
    inline_corrections = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "APPLY.SOURCE_CORRECTED_BY_PATCH"
        and finding.source_statute == "1997/1033"
        and finding.detail.get("corrected_by") == "inline_corrigendum"
    )
    assert len(inline_corrections) == 1
    assert str(inline_corrections[0].detail["op_id"]).startswith(
        "corr/inline/1997/1033/"
    )


@pytest.mark.slow
def test_replay_xml_1968_360_handles_temporary_tax_year_window_without_crashing() -> None:
    replay = pinned_replay("1968/360", mode="official_consolidation", quiet=True, build_full_products=False)

    section = replay.materialized_state.find_section("46b")
    assert section is not None
    text = " ".join(irnode_to_text(section).split()).lower()
    assert "vuodelta 1982 toimitettavassa verotuksessa" in text
    assert "vuodelta 1983 toimitettavassa verotuksessa" in text


@pytest.mark.slow
def test_replay_xml_1966_722_expires_temporary_current_tax_year_section() -> None:
    replay = pinned_replay("1966/722", mode="official_consolidation", quiet=True)
    addr = LegalAddress(path=(("section", "9a"),))

    assert replay.timelines is not None
    timeline = replay.timelines[addr]
    version = timeline.versions[-1]
    assert version.variant_kind == "temporary"
    assert version.source is not None
    assert version.source.statute_id == "2000/877"
    assert version.source.expires == "2001-01-01"
    assert select_active_version(timeline, "2000-12-31") is not None
    assert select_active_version(timeline, "2001-01-01") is None


@pytest.mark.slow
def test_replay_xml_1998_806_preserves_split_section_8_item_payload() -> None:
    replay = pinned_replay("1998/806", mode="official_consolidation", quiet=True)
    section = replay.materialized_state.find_node("section", "8", "chapter", "1")
    assert section is not None

    text = " ".join(irnode_to_text(section).split())
    assert "musiikkialan perustutkintoon johtavassa koulutuksessa 35 prosenttia" in text
    assert "elintarvikealan perustutkintoon johtavassa meijerialan koulutusohjelmassa" in text
    assert "kaikilla aloilla erityisopetuksessa 47 prosenttia" in text


def test_replay_xml_1987_322_repeals_sections_10a_to_10f_after_2023_741() -> None:
    replay = pinned_replay("1987/322", mode="official_consolidation", quiet=True)
    for label in ("10a", "10b", "10c", "10d", "10e", "10f"):
        section = replay.materialized_state.find_section(label)
        assert section is not None
        assert section.attrs.get("lawvm_repeal_placeholder") == "1"
        assert not any(child.kind == IRNodeKind.SUBSECTION for child in section.children)


def test_replay_xml_1992_772_applies_1994_1281_replace_to_section_6() -> None:
    replay = pinned_replay("1992/772", mode="official_consolidation", quiet=True)

    section = replay.materialized_state.find_section("6")
    assert section is not None

    text = " ".join(irnode_to_text(section).split())
    assert text.startswith("6 § Terveyshaitan arvioimiseksi tarvittavat lisätiedot")
    assert "terveydensuojelulain (763/94)" in text
    assert "terveydensuojeluasetuksen (1280/94)" in text
    assert "terveydenhoitolain (469/65)" not in text


def test_replay_xml_1992_371_preserves_section_6_table_on_johd_replace() -> None:
    replay = pinned_replay(
        "1992/371",
        oracle_version="20100130",
        mode="official_consolidation",
        quiet=True,
    )

    section = replay.materialized_state.find_section("6")
    assert section is not None

    text = " ".join(irnode_to_text(section).split())
    assert "mittanormaalijärjestelmästä annetun lain 3 §:n 1 momentissa" in text
    assert "mittaamisvälineiden vakaamisesta annetun lain 4 §:n 1 momentissa" not in text
    assert "Etuliite Tunnus Tekijä, jolla mittayksikkö tulee kerrotuksi" in text
    assert "jokto y 0,000 000 000 000 000 000 000 001 = 10 -24" in text


def test_build_amendment_bundle_2002_1000_does_not_collapse_dotted_kohta_repeal_to_section_repeal() -> None:
    from lawvm.tools.inspect_amendment import build_amendment_bundle
    bundle = build_amendment_bundle("2002/1000", "2007/180", "official_consolidation")
    all_ops = [op for group in bundle["groups"] for op in group["ops_final"]]
    assert "REPEAL 1 §" not in all_ops


def test_build_amendment_bundle_1954_243_routes_selaisena_typo_provenance() -> None:
    from lawvm.tools.inspect_amendment import build_amendment_bundle
    bundle = build_amendment_bundle("1954/243", "1978/676", "official_consolidation")

    assert bundle["route"]["should_apply"] is True
    assert bundle["route"]["reason"] == "references_parent"

    all_ops = [op for group in bundle["groups"] for op in group["ops_final"]]
    assert all_ops == ["REPLACE 1 luku 11 § 2 mom 1 kohta"]


def test_replay_xml_2002_1000_keeps_section_1_after_dotted_kohta_repeal_clause() -> None:
    replay = pinned_replay("2002/1000", mode="official_consolidation", quiet=True)

    section = replay.materialized_state.find_section("1")
    assert section is not None
    assert section.attrs.get("lawvm_repeal_placeholder") != "1"


def test_build_amendment_bundle_1992_552_keeps_heading_and_subsection_scope_separate() -> None:
    from lawvm.tools.inspect_amendment import build_amendment_bundle
    bundle = build_amendment_bundle("1992/552", "2016/784", "official_consolidation")
    group8 = next(group for group in bundle["groups"] if group["target_norm"] == "8")

    # The johtolause says "8 §:n otsikko ja 3 momentti" — both the heading and
    # the subsection appear as separate ops at the raw stage.
    assert group8["ops_raw"] == ["REPEAL 8 § 1 mom", "REPLACE 8 § otsikko", "REPLACE 8 § 3 mom"]
    assert "REPLACE 8 §" not in group8["ops_final"]
    assert "REPLACE 8 § otsikko" in group8["ops_final"]


def test_build_amendment_bundle_1973_692_1979_229_keeps_valiotsake_subsection_insert() -> None:
    from lawvm.tools.inspect_amendment import build_amendment_bundle
    bundle = build_amendment_bundle("1973/692", "1979/229", "legal_pit")
    group19 = next(group for group in bundle["groups"] if group["target_norm"] == "19")

    assert "INSERT 19 § 2 mom" in bundle["compiled_ops"]
    assert "INSERT 19 § 2 mom" in group19["ops_final"]
    assert "RENUMBER 19 § 2 mom" in group19["ops_final"]
    assert "RENUMBER 19 § 3 mom" in group19["ops_final"]


def test_replay_xml_1992_552_preserves_section_8_subsection_4(
    replay_1992_552_finlex_oracle: ReplayResult,
) -> None:
    section = replay_1992_552_finlex_oracle.materialized_state.find_section("8")
    assert section is not None
    subsection_labels = [child.label for child in section.children if child.kind is IRNodeKind.SUBSECTION]
    assert "4" in subsection_labels


def test_replay_xml_1992_552_updates_section_8_subsection_3_intro_text(
    replay_1992_552_finlex_oracle: ReplayResult,
) -> None:
    section = replay_1992_552_finlex_oracle.materialized_state.find_section("8")
    assert section is not None
    subsection = next(child for child in section.children if child.kind is IRNodeKind.SUBSECTION and child.label == "3")
    text = " ".join(irnode_to_text(subsection).split())

    assert text.startswith("Vero kohdistetaan sille kalenterikuukaudelle:")
    assert "Kalenterikuukaudeksi, jolta vero suoritetaan" not in text


def test_build_amendment_bundle_2000_755_rebinds_cited_version_owned_section_paths() -> None:
    from lawvm.tools.inspect_amendment import build_amendment_bundle
    bundle = build_amendment_bundle("2000/755", "2018/945", "official_consolidation")
    all_ops = [op for group in bundle["groups"] for op in group["ops_final"]]

    assert "REPLACE 6 luku 23 §" in all_ops
    assert "REPLACE 6 luku 24c §" in all_ops
    assert "REPLACE 6 luku 30b §" in all_ops
    assert "REPLACE 3 luku 34a §" in all_ops
    assert "REPLACE 30b §" not in all_ops


def test_build_amendment_bundle_2022_972_2024_70_parses_plural_section_marker() -> None:
    from lawvm.tools.inspect_amendment import build_amendment_bundle
    bundle = build_amendment_bundle("2022/972", "2024/70", "legal_pit")

    assert bundle["compiled_ops"] == [
        "REPLACE 2 luku 3 §",
        "REPLACE 4 luku 18 §",
        "REPLACE 4 luku 22 §",
        "REPLACE 5 luku 24 §",
        "REPLACE 5 luku 32 §",
        "REPLACE 5 luku 35 §",
        "REPLACE 9 luku 52 §",
        "INSERT 5 luku 34a §",
        "INSERT 6 luku 40a §",
    ]
    final_ops_by_target = {group["target_norm"]: group["ops_final"] for group in bundle["groups"]}
    assert final_ops_by_target["34a"] == ["INSERT 5 luku 34a §"]
    assert final_ops_by_target["40a"] == ["INSERT 6 luku 40a §"]


def test_replay_xml_1960_282_1965_667_materializes_bare_lisataan_momentti_inserts() -> None:
    replay = replay_xml_for_test("1960/282", mode="official_consolidation", quiet=True)
    section_by_label = {
        child.label: child for child in replay.materialized_state.ir.children if child.kind is IRNodeKind.SECTION
    }

    section_17_subsections = {
        child.label: " ".join(irnode_to_text(child).split())
        for child in section_by_label["17"].children
        if child.kind is IRNodeKind.SUBSECTION
    }
    assert set(section_17_subsections) >= {"1", "2", "3", "4", "5"}
    assert "Maata älköön 1 momentissa tarkoitetuin tavoin" in section_17_subsections["2"]
    assert "Aikaisemmassa maanmittaustoimituksessa erotettu yhteinen tiealue" in section_17_subsections["4"]
    assert (
        "Uusjaossa voidaan aikaisemmassa maanmittaustoimituksessa erotetun muun yhteisen alueen"
        in section_17_subsections["5"]
    )

    section_44_subsections = {
        child.label: " ".join(irnode_to_text(child).split())
        for child in section_by_label["44"].children
        if child.kind is IRNodeKind.SUBSECTION
    }
    assert set(section_44_subsections) == {"1", "2"}
    assert "alle tuhat markkaa" in section_44_subsections["1"]
    assert "Rajakaistan käyttöoikeuden menetyksestä" in section_44_subsections["2"]


def test_replay_xml_2000_755_applies_2018_945_to_cited_pending_version_paths() -> None:
    replay = pinned_replay("2000/755", mode="legal_pit", quiet=True, as_of="2020-01-02")

    sec24c = replay.materialized_state.find_node("section", "24c", "chapter", "6")
    sec30b = replay.materialized_state.find_node("section", "30b", "chapter", "6")
    sec34a = replay.materialized_state.find_node("section", "34a", "chapter", "3")

    assert sec24c is not None
    assert sec30b is not None
    assert sec34a is not None

    text24c = " ".join(irnode_to_text(sec24c).split())
    text30b = " ".join(irnode_to_text(sec30b).split())
    text34a = " ".join(irnode_to_text(sec34a).split())

    assert "Liikenne- ja viestintäviraston" in text24c
    assert "Liikenne- ja viestintäviraston" in text30b
    assert "Liikenne- ja viestintäviraston" in text34a
    assert "Liikenneviraston" not in text24c
    assert "Liikenneviraston" not in text30b
    assert "Liikenneviraston" not in text34a

    timeline_24c = replay.timelines[LegalAddress(path=(("chapter", "6"), ("section", "24c")))]
    timeline_30b = replay.timelines[LegalAddress(path=(("chapter", "6"), ("section", "30b")))]
    timeline_34a = replay.timelines[LegalAddress(path=(("chapter", "3"), ("section", "34a")))]

    assert any(
        version.source is not None and version.source.statute_id == "2018/945" and version.effective == "2019-01-01"
        for version in timeline_24c.versions
    )
    assert any(
        version.source is not None and version.source.statute_id == "2018/945" and version.effective == "2019-01-01"
        for version in timeline_30b.versions
    )
    assert any(
        version.source is not None and version.source.statute_id == "2018/945" and version.effective == "2019-01-01"
        for version in timeline_34a.versions
    )

    root_30b = replay.timelines.get(LegalAddress(path=(("section", "30b"),)))
    assert root_30b is None or select_active_version(root_30b, "2020-01-02") is None


def test_replay_xml_2005_623_applies_2018_947_after_separate_commencement_law() -> None:
    replay = replay_xml_for_test("2005/623", mode="legal_pit", quiet=True, as_of="2026-01-01")
    section = replay.materialized_state.find_section("2")

    assert section is not None
    text = " ".join(irnode_to_text(section).split())
    assert "Liikenne- ja viestintävirastoa" in text
    assert "Väylävirastoa" in text
    assert "Liikenteen turvallisuusvirastoa" not in text

    resolved = [
        finding
        for finding in replay.findings
        if finding.kind == "TIME.RESOLVED_CONTINGENT_EFFECTIVE_DATE" and finding.source_statute == "2018/947"
    ]
    assert resolved
    assert resolved[0].detail.get("target_amendment") == "2018/947"
    assert resolved[0].detail.get("effective_date") == "2019-01-01"
    assert resolved[0].detail.get("witness_statute") == "2018/937"
    assert resolved[0].detail.get("witness_ref") == "2018/937/1"


def test_replay_xml_1991_1707_delays_scoped_2006_application_date() -> None:
    lo_ops: list[LegalOperation] = []
    replay = replay_xml_for_test(
        "1991/1707",
        mode="official_consolidation",
        quiet=True,
        lo_ops_out=lo_ops,
    )
    section = replay.materialized_state.find_section("4")

    assert section is not None
    text = " ".join(irnode_to_text(section).split())
    assert "97 prosenttia yleisesti verovelvollisen merenkulkijan" in text
    assert "1 päivän tammikuuta 2007 ja 31 päivän joulukuuta 2009 väliseltä ajalta" not in text

    retimed_2006_ops = [
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2006/1322"
        and op.source.effective == "2007-01-01"
    ]
    assert [
        (str(op.target), op.action)
        for op in retimed_2006_ops
    ] == [("section:4/subsection:2", StructuralAction.REPLACE)]


def test_replay_xml_2011_1552_composes_pending_amendment_children() -> None:
    replay = pinned_replay("2011/1552", mode="official_consolidation", quiet=True)

    sec88 = replay.materialized_state.find_section("88")
    sec109 = replay.materialized_state.find_section("109")
    sec126 = replay.materialized_state.find_section("126")

    assert sec88 is not None
    assert sec109 is not None
    assert sec126 is not None

    text88 = " ".join(irnode_to_text(sec88).split())
    text109 = " ".join(irnode_to_text(sec109).split())
    text126 = " ".join(irnode_to_text(sec126).split())

    assert "3 §:n 1 ja 4–6 kohdassa" in text88
    assert "(1301/2014)" not in text88
    assert "mukaiseen" in text88
    assert "1, 2 ja 4–6 kohdassa" in text109
    assert "Rajavartiolaitoksen" in text126


def test_replay_xml_2014_938_composes_pending_amendment_children(
    replay_2014_938_finlex_oracle: ReplayResult,
) -> None:
    sec29 = replay_2014_938_finlex_oracle.materialized_state.find_section("29")
    sec41 = replay_2014_938_finlex_oracle.materialized_state.find_section("41")

    assert sec29 is not None
    assert sec41 is not None

    text29 = " ".join(irnode_to_text(sec29).split())
    text41 = " ".join(irnode_to_text(sec41).split())

    assert "8 tai 8 a §:n mukaan" in text29
    assert "tai hän on tullut oikeutetuksi" in text41
    assert "8 §:n 2 momentin tai 8 a §:n" in text41


def test_replay_xml_1972_484_composes_pending_amendment_after_renamed_base() -> None:
    replay = pinned_replay(
        "1972/484",
        oracle_version="20211061",
        mode="official_consolidation",
        quiet=True,
    )

    sec18 = replay.materialized_state.find_section("18")

    assert sec18 is not None
    text18 = " ".join(irnode_to_text(sec18).split())
    assert "1,2 miljardia euroa" in text18
    assert "600 miljoonaa erityisnosto-oikeutta" not in text18
    assert any(
        str(f.kind or "") == "APPLY.PENDING_AMENDMENT_COMPOSED_ON_PROCESSED_TARGET"
        and str(f.source_statute or "") == "2021/1061"
        and str(f.detail.get("target_amendment_id") or "") == "2005/493"
        for f in replay.findings or ()
    )


def test_replay_xml_2014_938_keeps_permanent_section_25_change_after_temporary_51_expires(
    replay_2014_938_finlex_oracle: ReplayResult,
) -> None:
    sec25 = replay_2014_938_finlex_oracle.materialized_state.find_section("25")
    sec51 = replay_2014_938_finlex_oracle.materialized_state.find_section("51")

    assert sec25 is not None
    assert sec51 is not None

    text25 = " ".join(irnode_to_text(sec25).split())
    text51 = " ".join(irnode_to_text(sec51).split())

    assert "kokonaan tai osittain" in text25
    assert "vuonna 2023 hyväksytään" not in text51


@pytest.mark.slow
def test_replay_xml_1940_378_keeps_voimaantulo_section_under_chapter_7_after_1994_318() -> None:
    replay = pinned_replay("1940/378", mode="official_consolidation", quiet=True)

    moved = replay.materialized_state.find_node("section", "61", "chapter", "7")
    assert moved is not None
    moved_text = " ".join(irnode_to_text(moved).split())
    assert moved_text.startswith("61 § Tämä laki tulee voimaan 1 päivänä elokuuta 1940")
    assert replay.materialized_state.find_section("73") is None


def test_replay_xml_1929_234_materializes_part_v_after_2001_1226(
    replay_1929_234_finlex_oracle: ReplayResult,
) -> None:
    replay = replay_1929_234_finlex_oracle
    sec109 = replay.materialized_state.find_section("109", chapter_num="1", part_num="5")
    sec110 = replay.materialized_state.find_section("110", chapter_num="1", part_num="5")
    sec111 = replay.materialized_state.find_section("111", chapter_num="1", part_num="5")
    sec112 = replay.materialized_state.find_section("112", chapter_num="1", part_num="5")
    sec113 = replay.materialized_state.find_section("113", chapter_num="1", part_num="5")
    sec142 = replay.materialized_state.find_section("142", chapter_num="5", part_num="5")

    assert sec109 is not None
    assert sec110 is not None
    assert sec111 is not None
    assert sec112 is not None
    assert sec113 is not None
    assert sec142 is not None
    assert "Suomen viranomainen voi myöntää 9 §:ssä tarkoitetun luvan" in " ".join(irnode_to_text(sec109).split())
    sec110_text = " ".join(irnode_to_text(sec110).split())
    assert sec110_text.startswith("110 §")
    assert "avioliitto aiotaan solmia Suomen viranomaisen edessä vieraassa valtiossa" in sec110_text
    assert "Tarkemmat säännökset tämän osan täytäntöönpanosta" in " ".join(irnode_to_text(sec142).split())


def test_replay_xml_1929_234_excludes_1965_41_target_instrument_commencement(
    replay_1929_234_finlex_oracle: ReplayResult,
) -> None:
    findings = replay_1929_234_finlex_oracle.findings
    exclusions = tuple(
        finding
        for finding in findings
        if finding.kind == "TIME.TARGET_STATE_COMMENCEMENT_EXCLUDED"
        and finding.source_statute == "1965/41"
    )
    assert len(exclusions) == 1
    assert exclusions[0].detail["scopes"] == ("target_instrument",)
    assert exclusions[0].detail["rule_ids"] == (
        "meta_parse:commencement_target_instrument",
    )
    assert not any(
        finding.kind == "TIME.AMENDMENT_COMMENCEMENT_SCOPE_UNRESOLVED"
        and finding.source_statute == "1965/41"
        for finding in findings
    )


def test_replay_xml_1929_235_excludes_cited_target_instrument_commencement() -> None:
    compiled_ops: list[dict[str, object]] = []
    replay = replay_xml_for_test(
        "1929/235",
        mode="official_consolidation",
        quiet=True,
        compiled_ops_out=compiled_ops,
    )

    exclusions = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "TIME.TARGET_STATE_COMMENCEMENT_EXCLUDED"
        and finding.source_statute == "1975/701"
    )
    assert len(exclusions) == 1
    assert exclusions[0].detail["scopes"] == ("target_instrument",)
    assert exclusions[0].detail["rule_ids"] == (
        "meta_parse:commencement_target_instrument",
    )
    assert not any(
        finding.kind == "TIME.AMENDMENT_COMMENCEMENT_SCOPE_UNRESOLVED"
        and finding.source_statute == "1975/701"
        for finding in replay.findings
    )
    target_repeals = tuple(
        row
        for row in compiled_ops
        if row.get("op_id") == "vts_repeal_P_6_m1"
        and row.get("source_statute") == "1975/701"
    )
    assert len(target_repeals) == 1
    target_repeal = target_repeals[0]
    assert target_repeal["activation_rule"] == {
        "kind": "immediate",
        "effective_date": "",
        "condition_ref": "",
    }


def test_replay_xml_1925_208_uses_flat_wrapper_commencement_date() -> None:
    replay = replay_xml_for_test(
        "1925/208",
        mode="official_consolidation",
        quiet=True,
    )

    events = tuple(
        event
        for event in replay.temporal_events
        if event.kind == "commence"
        and event.source is not None
        and event.source.statute_id == "1969/325"
    )
    assert len(events) == 1
    assert events[0].effective == "1969-12-01"
    assert events[0].activation_rule is not None
    assert events[0].activation_rule.effective_date == "1969-12-01"
    assert not any(
        finding.kind == "TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY"
        and finding.source_statute == "1969/325"
        for finding in replay.findings
    )


def test_replay_xml_1929_234_part_v_rebirth_does_not_repeal_unrelated_part_chapters(
    replay_1929_234_finlex_oracle: ReplayResult,
) -> None:
    """2001/1226 inserts part V; same-numbered chapters in parts II/IV must survive."""
    replay = replay_1929_234_finlex_oracle
    sec46 = replay.materialized_state.find_section("46", chapter_num="4", part_num="2")
    assert sec46 is not None
    sec46_text = " ".join(irnode_to_text(sec46).split())
    assert sec46_text.startswith("46 §")

    part4_ch1 = replay.materialized_state.find_node("chapter", "1", scope_kind="part", scope_label="4")
    part2_ch4 = replay.materialized_state.find_node("chapter", "4", scope_kind="part", scope_label="2")
    assert part4_ch1 is not None
    assert part2_ch4 is not None


@pytest.mark.slow
def test_replay_xml_1994_674_keeps_section_1_under_inserted_chapter_11a(
    replay_1994_674_finlex_oracle: ReplayResult,
) -> None:
    inserted = replay_1994_674_finlex_oracle.materialized_state.find_node("section", "1", "chapter", "11a")
    assert inserted is not None
    inserted_text = " ".join(irnode_to_text(inserted).split())
    assert inserted_text.startswith("1 § Nairobin yleissopimuksen soveltaminen Suomessa")


@pytest.mark.slow
def test_replay_xml_1994_674_replaces_section_6_without_stale_subsection_tail(
    replay_1994_674_finlex_oracle: ReplayResult,
) -> None:
    section = replay_1994_674_finlex_oracle.materialized_state.find_node("section", "6", "chapter", "16")
    assert section is not None

    subsections = [child for child in section.children if child.kind is IRNodeKind.SUBSECTION]
    assert [child.label for child in subsections] == ["1"]

    text = " ".join(irnode_to_text(section).split())
    assert text.startswith("6 § Pelastuspalkkion suuruuden määrääminen")
    assert "Sama koskee muulla tavalla tehtyä sopimusta" not in text


@pytest.mark.slow
def test_replay_xml_1994_674_replaces_section_1_without_stale_subsection_tail(
    replay_1994_674_finlex_oracle: ReplayResult,
) -> None:

    section = replay_1994_674_finlex_oracle.materialized_state.find_node("section", "1", "chapter", "16")
    assert section is not None

    subsections = [child for child in section.children if child.kind is IRNodeKind.SUBSECTION]
    assert [child.label for child in subsections] == ["1"]

    text = " ".join(irnode_to_text(section).split())
    assert text.startswith("1 § Määritelmät")
    assert "Sillä, joka vastoin aluksen päällikön nimenomaista ja oikeutettua kieltoa" not in text
    assert "Pelastuspalkkiota on vaadittaessa suoritettava myös silloin" not in text


@pytest.mark.slow
def test_replay_xml_1994_674_repeals_section_6_1_second_subsection_without_resurrection(
    replay_1994_674_finlex_oracle: ReplayResult,
) -> None:
    section = replay_1994_674_finlex_oracle.materialized_state.find_node("section", "1", "chapter", "6")
    assert section is not None

    subsections = [child for child in section.children if child.kind is IRNodeKind.SUBSECTION]
    assert [child.label for child in subsections] == ["1", "2"]
    assert subsections[1].attrs.get("lawvm_repeal_placeholder") == "1"

    text = " ".join(irnode_to_text(section).split())
    assert text.startswith("1 § Päällikön kansalaisuus")
    assert "Päällikön ja muiden päällystöön kuuluvien muista kelpoisuusvaatimuksista säädetään asetuksella." not in text


def test_replay_xml_1965_40_keeps_sections_12a_and_1a_in_their_explicit_insert_chapters(
    replay_1965_40_finlex_oracle: ReplayResult,
) -> None:
    sec12a = replay_1965_40_finlex_oracle.materialized_state.find_node("section", "12a", "chapter", "19")
    sec1a = replay_1965_40_finlex_oracle.materialized_state.find_node("section", "1a", "chapter", "25")

    assert sec12a is not None
    assert sec1a is not None
    assert "Jos on syytä epäillä, että pesän varat eivät riitä" in " ".join(irnode_to_text(sec12a).split())
    assert "Tässä luvussa tarkoitetaan:" in " ".join(irnode_to_text(sec1a).split())


def test_replay_xml_1965_40_materializes_sections_20_21_22_under_chapter_19(
    replay_1965_40_finlex_oracle: ReplayResult,
) -> None:
    sec20 = replay_1965_40_finlex_oracle.materialized_state.find_node("section", "20", "chapter", "19")
    sec21 = replay_1965_40_finlex_oracle.materialized_state.find_node("section", "21", "chapter", "19")
    sec22 = replay_1965_40_finlex_oracle.materialized_state.find_node("section", "22", "chapter", "19")

    assert sec20 is not None
    assert sec21 is not None
    assert sec22 is not None
    assert "Pesänselvittäjällä on oikeus saada pesän varoista" in " ".join(irnode_to_text(sec20).split())
    assert "Testamentin toimeenpanijalla on" in " ".join(irnode_to_text(sec21).split())
    assert "Oikeuden tai tuomarin päätökseen" in " ".join(irnode_to_text(sec22).split())


def test_replay_xml_nests_mixed_single_and_compound_letters_for_1997_1339_section_1(
    replay_1997_1339_finlex_oracle_full_products: ReplayResult,
) -> None:
    """Regression: the 2015/1752 amendment must not flatten repeated paragraph labels."""
    replay = replay_1997_1339_finlex_oracle_full_products

    for state in (replay.replay_fold_state, replay.materialized_state):
        subsection = state.find_node("subsection", "1", "section", "1")
        assert subsection is not None

        paragraphs = [child for child in subsection.children if child.kind == IRNodeKind.PARAGRAPH]
        assert [p.label for p in paragraphs] == [
            "1.",
            "2.",
            "3.",
            "4.",
            "5.",
            "6.",
            "7.",
            "8.",
            "9.",
            "10.",
            "11.",
            "12.",
            "13.",
            "14.",
            "15.",
        ]

        para5 = next(p for p in paragraphs if p.label == "5.")
        assert [sp.label for sp in para5.children if sp.kind == IRNodeKind.SUBPARAGRAPH] == ["a", "aa", "ab", "b"]

        para6 = next(p for p in paragraphs if p.label == "6.")
        assert [sp.label for sp in para6.children if sp.kind == IRNodeKind.SUBPARAGRAPH] == ["a", "b", "ba", "bb"]

        para10 = next(p for p in paragraphs if p.label == "10.")
        assert [sp.label for sp in para10.children if sp.kind == IRNodeKind.SUBPARAGRAPH] == [
            "a",
            "b",
            "c",
            "d",
            "e",
            "f",
            "g",
        ]

        para12 = next(p for p in paragraphs if p.label == "12.")
        assert [sp.label for sp in para12.children if sp.kind == IRNodeKind.SUBPARAGRAPH] == ["a", "b", "c"]


def test_replay_xml_keeps_inserted_moments_separate_for_2005_452_section_6() -> None:
    """Regression: 2012/317 inserts 6 § moments 2 and 3, not item 2 inside moment 1."""
    replay = pinned_replay("2005/452", mode="official_consolidation", quiet=True)

    section = replay.replay_fold_state.find_section("6", "2")
    assert section is not None

    subsections = [child for child in section.children if child.kind is IRNodeKind.SUBSECTION]
    assert [sub.label for sub in subsections] == ["1", "2", "3"]

    second = next(sub for sub in subsections if sub.label == "2")
    second_text = " ".join(irnode_to_text(second).split())
    assert "Tiivistelmässä annettavia keskeisiä tietoja ovat esimerkiksi:" in second_text
    assert (
        "lyhyt kuvaus arvopaperiin tehtävän sijoituksen" in second_text
        or "lyhyt kuvaus kyseiseen arvopaperiin tehtävän sijoituksen" in second_text
    )


@pytest.mark.slow
def test_replay_xml_1967_550_section_8_preserves_subsection_1_repeal_in_export(
    replay_1967_550_legal_pit_with_lo_ops: tuple[ReplayResult, list[LegalOperation]],
) -> None:
    oracle_lo_ops: list[LegalOperation] = []
    oracle = pinned_replay("1967/550", mode="official_consolidation", quiet=True, lo_ops_out=oracle_lo_ops)
    legal, legal_lo_ops = replay_1967_550_legal_pit_with_lo_ops

    assert any(
        op.action is StructuralAction.REPEAL
        and op.target.path == (("chapter", "2"), ("section", "8"), ("subsection", "1"))
        for op in legal_lo_ops
    )
    assert any(
        op.target.path == (("chapter", "2"), ("section", "8"), ("subsection", "1"))
        and (
            op.action is StructuralAction.REPEAL
            or (op.payload is not None and op.payload.attrs.get("lawvm_repeal_placeholder") == "1")
        )
        for op in oracle_lo_ops
    )

    oracle_section = oracle.materialized_state.find_section("8", "2")
    assert oracle_section is not None
    oracle_subsections = [child for child in oracle_section.children if child.kind is IRNodeKind.SUBSECTION]
    assert [sub.label for sub in oracle_subsections] == ["1", "2", "3", "4", "5", "6", "7"]
    assert oracle_subsections[0].attrs.get("lawvm_repeal_placeholder") == "1"

    legal_section = legal.materialized_state.find_section("8", "2")
    assert legal_section is not None
    legal_subsections = [child for child in legal_section.children if child.kind is IRNodeKind.SUBSECTION]
    assert [sub.label for sub in legal_subsections] == ["2", "3", "4", "5", "6", "7"]


@pytest.mark.slow
def test_replay_xml_1967_550_section_8_keeps_distinct_sparse_tail_moments(
    replay_1967_550_legal_pit_with_lo_ops: tuple[ReplayResult, list[LegalOperation]],
) -> None:
    replay, _lo_ops = replay_1967_550_legal_pit_with_lo_ops

    section = replay.materialized_state.find_section("8", "2")
    assert section is not None

    subsections = [child for child in section.children if child.kind is IRNodeKind.SUBSECTION]
    sixth = next(sub for sub in subsections if sub.label == "6")
    seventh = next(sub for sub in subsections if sub.label == "7")

    sixth_text = " ".join(irnode_to_text(sixth).split())
    seventh_text = " ".join(irnode_to_text(seventh).split())

    assert "Hakijan on suoritettava vahvistettu hakemusmaksu." in sixth_text
    assert "Hakemuksesta on myös suoritettava vahvistettu vuosimaksu" in sixth_text
    assert "Maksuvuosi lasketaan ensimmäisen kerran siitä päivästä" in seventh_text
    assert sixth_text != seventh_text


@pytest.mark.slow
def test_replay_xml_1967_550_section_70p_preserves_reborn_moment_slots(
    replay_1967_550_legal_pit_with_lo_ops: tuple[ReplayResult, list[LegalOperation]],
) -> None:
    replay, lo_ops = replay_1967_550_legal_pit_with_lo_ops
    first_path = (("chapter", "9b"), ("section", "70p"), ("subsection", "1"))
    second_path = (("chapter", "9b"), ("section", "70p"), ("subsection", "2"))
    third_path = (("chapter", "9b"), ("section", "70p"), ("subsection", "3"))
    fourth_path = (("chapter", "9b"), ("section", "70p"), ("subsection", "4"))

    migration_events = {
        (event.from_address.path, event.to_address.path): event
        for event in replay.migration_events
        if event.source_statute == "2011/743" and "70p" in str(event.from_address)
    }
    assert (first_path, third_path) in migration_events
    assert (second_path, fourth_path) in migration_events
    assert {event.effective for event in migration_events.values()} == {"2011-06-17"}

    snapshots_2013 = {
        op.target.path: op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2013/101"
        and op.op_id.startswith("snapshot_subsection_")
        and "70p" in str(op.target)
    }
    assert set(snapshots_2013) == {first_path, second_path, third_path, fourth_path}

    section = replay.materialized_state.find_section("70p", "9b")
    assert section is not None
    subsections = {
        child.label: " ".join(irnode_to_text(child).split())
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION and child.label
    }

    assert list(subsections) == ["1", "2", "3", "4"]
    assert subsections["1"].startswith("Tähän lakiin perustuvassa eurooppapatenttia koskevassa")
    assert subsections["2"].startswith("Edellä 66 §:ssä tarkoitetussa eurooppapatenttia koskevassa")
    assert subsections["3"].startswith("Jollei 70 h ja 70 n §:ssä tarkoitettu käännös")
    assert subsections["4"].startswith("Edellä 52 §:ssä tarkoitetussa mitättömyysoikeudenkäynnissä")


def test_replay_xml_1966_657_section_3_keeps_distinct_tail_moments() -> None:
    replay = pinned_replay("1966/657", mode="legal_pit", quiet=True)

    section = replay.materialized_state.find_section("3")
    assert section is not None

    subsections = [child for child in section.children if child.kind is IRNodeKind.SUBSECTION]
    assert [sub.label for sub in subsections] == ["1", "2", "3", "4", "5"]

    third = next(sub for sub in subsections if sub.label == "3")
    fourth = next(sub for sub in subsections if sub.label == "4")
    fifth = next(sub for sub in subsections if sub.label == "5")

    third_text = " ".join(irnode_to_text(third).split())
    fourth_text = " ".join(irnode_to_text(fourth).split())
    fifth_text = " ".join(irnode_to_text(fifth).split())

    assert "rahoituskaudella 2023–2027" in third_text
    assert "rahoituskaudella 2023–2027" not in fourth_text
    assert "maidon viitemäärien ostamiseen" in fourth_text
    assert "Valtioneuvosto voi vastikkeetta luovuttaa" in fifth_text
    assert third_text != fourth_text


def test_replay_xml_1973_692_splits_cross_paragraph_sparse_item_payload() -> None:
    replay = replay_xml_for_test(
        "1973/692",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )

    section = replay.materialized_state.find_section("3")
    assert section is not None

    subsections = {
        child.label: child for child in section.children if child.kind is IRNodeKind.SUBSECTION and child.label
    }
    second = subsections["2"]
    third = subsections["3"]

    second_item_labels = {
        child.label for child in second.children if child.kind is IRNodeKind.PARAGRAPH and child.label
    }
    third_item_labels = {child.label for child in third.children if child.kind is IRNodeKind.PARAGRAPH and child.label}

    assert "6" not in second_item_labels
    assert "10" not in second_item_labels
    assert {"6", "10"} <= third_item_labels


def test_replay_xml_1995_1522_preserves_cross_paragraph_plain_subsection_tail() -> None:
    replay = replay_xml_for_test(
        "1995/1522",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )

    section = replay.materialized_state.find_section("18")
    assert section is not None
    subsections = {
        child.label: child for child in section.children if child.kind is IRNodeKind.SUBSECTION and child.label
    }
    second = subsections["2"]
    second_text = " ".join(irnode_to_text(second).split())
    second_item_labels = [
        child.label for child in second.children if child.kind is IRNodeKind.PARAGRAPH and child.label
    ]

    assert second_item_labels == [str(i) for i in range(1, 11)]
    assert "turvallisuus- ja puolustusasiain komitea" in second_text
    assert "VPU Pukutehdas Oy" in second_text


def test_replay_xml_recovers_1935_419_full_section_replace_for_1922_312_section_8() -> None:
    """Authority-citation lead-ins must not collapse 1935/419 to a fake 6 § replace."""
    replay = pinned_replay("1922/312", mode="official_consolidation", quiet=True)

    section = replay.materialized_state.find_section("8")
    assert section is not None
    text = " ".join(irnode_to_text(section).split())
    subsections = [child for child in section.children if child.kind is IRNodeKind.SUBSECTION]

    assert "kutsuntatoimiston sihteeriltä" in text
    assert "kutsuntatoimiston piiripäälliköltä" not in text
    assert "sekä alipäällystöltä" in text
    assert "Pääsemistä varten alipäällystön toimeen" not in text
    assert [sub.label for sub in subsections] == ["1", "2", "3"]

    third = next(sub for sub in subsections if sub.label == "3")
    third_text = " ".join(irnode_to_text(third).split())
    assert "sekä alipäällystöltä" in third_text


def test_replay_xml_applies_1935_141_passive_replacements_for_1922_148() -> None:
    """Historical ``on muutettava`` formulas must pass the live replay gate."""
    from tests.corpus_pin_helpers import replay_xml_for_test

    replay = replay_xml_for_test("1922/148", mode="official_consolidation", quiet=True)

    section = replay.materialized_state.find_section("20")
    assert section is not None
    text = " ".join(irnode_to_text(section).split())

    assert "Valtionrautateiden virka-alueet" in text
    assert "Liikennepaikat ovat yksikielisiä" in text
    assert "Valtionrautateiden viranomaisten virkakielestä" not in text


def test_replay_xml_2019_610_uses_section_specific_oracle_version_horizon() -> None:
    """fin@20240538 reflects §11/§11a from 2024/538 effective 2025-01-01."""
    from tests.corpus_pin_helpers import replay_xml_for_test

    replay = replay_xml_for_test("2019/610", mode="official_consolidation", quiet=True)

    assert replay.materialization_spec is not None
    assert replay.materialization_spec.as_of == "2025-01-01"
    section_11 = replay.materialized_state.find_section("11")
    section_11a = replay.materialized_state.find_section("11a")
    assert section_11 is not None
    assert section_11a is not None

    section_11_text = " ".join(irnode_to_text(section_11).split())
    section_11a_text = " ".join(irnode_to_text(section_11a).split())

    assert "Kansainvälinen järjestö ja kansainvälisen järjestön Suomessa sijaitseva toimipaikka" in section_11_text
    assert "Kansainvälisen järjestön Suomessa sijaitsevan toimipaikan merkittävät julkiset tehtävät" in section_11a_text


def test_replay_xml_2006_386_cited_asetus_version_replaces_chapter_three_sections() -> None:
    """2016/1021 points 4a-4c at 2011/81; earlier seasonal inserts expire."""
    replay = replay_xml_for_test("2006/386", mode="legal_pit", quiet=True)
    sections = extract_ir_sections(replay.materialized_state.ir)

    assert "chapter:2/section:4a" not in sections
    assert "chapter:3/section:5a" not in sections
    assert "chapter:3/section:5b" not in sections
    assert "chapter:3/section:5c" not in sections
    section_4a = sections["chapter:3/section:4a"]
    section_4b = sections["chapter:3/section:4b"]
    section_4c = sections["chapter:3/section:4c"]

    assert "joulukuun alun ja toukokuun lopun" in " ".join(irnode_to_text(section_4a).split())
    assert "joulukuun alun ja toukokuun lopun" in " ".join(irnode_to_text(section_4b).split())
    assert "joulukuun alusta toukokuun loppuun" in " ".join(irnode_to_text(section_4c).split())


def test_replay_xml_2010_290_cited_version_item_does_not_shadow_same_date_section_replace() -> None:
    """2017/1087 targets 3 § 4 kohta as in 2017/898; it must not hide 2017/898's §3."""
    replay = replay_xml_for_test(
        "2010/290",
        mode="official_consolidation",
        quiet=True,
        oracle_selector=ConsolidatedArtifactSelector.bench_comparable(),
    )
    sections = extract_ir_sections(replay.materialized_state.ir)
    section_3 = sections["chapter:1/section:3"]

    text = " ".join(irnode_to_text(section_3).split())

    assert "jos edustaja toimii ainoastaan maksajan tai maksunsaajan puolesta" in text
    assert "samaan maksulaitoslain (297/2010) 5 §:n 8 kohdassa tarkoitettuun ryhmään" in text
    assert "kirjanpitolaissa (1336/1997) tarkoitettu emoyritys" not in text


def test_replay_xml_2003_1086_cited_version_item_keeps_current_snapshot_payload() -> None:
    """2025/1417 changes a cited-version item; its snapshot is current, not stale."""
    replay = replay_xml_for_test(
        "2003/1086",
        mode="official_consolidation",
        quiet=True,
        oracle_selector=ConsolidatedArtifactSelector.bench_comparable(),
    )
    sections = extract_ir_sections(replay.materialized_state.ir)
    section_2 = sections["chapter:1/section:2"]

    text = " ".join(irnode_to_text(section_2).split())

    assert "ne työvoimaviranomaiset ja elinvoimakeskukset" in text
    assert "joiden toimialueeseen 1 kohdassa mainitut kunnat kokonaan tai osittain kuuluvat" in text
    dependency_issues = tuple(
        issue
        for issue in replay.products.materialization_issues
        if issue.source_statute == "2025/1417"
        and "target_version_dependency" in issue.kind
    )
    assert any(
        issue.kind == "same_moment_target_version_dependency_applied"
        and issue.address
        == LegalAddress(
            path=(
                ("chapter", "1"),
                ("section", "2"),
            )
        )
        and not issue.blocking
        for issue in dependency_issues
    )
    assert not any(issue.blocking for issue in dependency_issues)


def test_replay_xml_2013_185_cited_version_group_keeps_new_inserted_items() -> None:
    """2025/1360 cites earlier item versions and also inserts new items in those sections."""
    replay = replay_xml_for_test(
        "2013/185",
        mode="official_consolidation",
        quiet=True,
        oracle_selector=ConsolidatedArtifactSelector.bench_comparable(),
    )
    sections = extract_ir_sections(replay.materialized_state.ir)

    section_2_text = " ".join(irnode_to_text(sections["section:2"]).split())
    section_3_text = " ".join(irnode_to_text(sections["section:3"]).split())

    assert (
        "15) ilmoitetaan asianomaiselle toisen Euroopan unionin jäsenvaltion toimivaltaiselle viranomaiselle täydennysveron tietoilmoitusta koskevat tiedot"
        in section_2_text
    )
    assert (
        "11) täydennysveron tietoilmoitusta koskevien tietojen ilmoittamisen automaattisella tietojenvaihdolla"
        in section_3_text
    )


def _synthetic_cited_version_drop_products(
    *,
    current_raw_text: str = (
        "muutetaan 5 §:n 2 kohta, sellaisena kuin se on laissa 123/2019"
    ),
    with_typed_dependency: bool = True,
    build_full_products: bool = True,
):
    """Build replay products containing a real cited-version snapshot op-drop.

    Two same-effective, same-target ops: the later amending act's item-scoped
    cited-version clause (kept op stream removes it) and the cited act's broader
    same-effective snapshot. ``build_replay_products`` runs the production drop
    filter, so ``dropped_cited_version_snapshots`` is populated by the real
    pipeline rather than constructed by hand.
    """
    base_body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="5",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="base text for section 5"),),
            ),
        ),
    )
    ctx = StatuteContext(
        id="synthetic/cited-version-drop",
        title="Synthetic cited-version drop",
        base_ir=base_body,
        base_xml_bytes=b"<body/>",
    )
    current_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="short current"),),
    )
    cited_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        children=(
            IRNode(
                kind=IRNodeKind.CONTENT,
                text=("much longer cited snapshot text that materially covers the current one with extra body content"),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="extra covered subsection"),),
            ),
        ),
    )
    current_src = OperationSource(
        statute_id="2020/9",
        title="amend",
        enacted="2020-01-01",
        effective="2020-06-01",
        raw_text=current_raw_text,
    )
    cited_src = OperationSource(
        statute_id="2019/123",
        title="cited",
        enacted="2019-01-01",
        effective="2020-06-01",
        raw_text="muutetaan 5 §",
    )
    ops = [
        LegalOperation(
            op_id="current_cited_version_op",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "5"),)),
            payload=current_payload,
            source=current_src,
            target_version_dependency=(
                TargetVersionDependency(
                    source_statute_id="2019/123",
                    target=LegalAddress(path=(("section", "5"),)),
                    rule_id=(
                        "fi.target_version_dependency.item_scoped.v1"
                    ),
                    source_span=(0, 1),
                )
                if with_typed_dependency
                else None
            ),
        ),
        LegalOperation(
            op_id="cited_snapshot_op",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "5"),)),
            payload=cited_payload,
            source=cited_src,
        ),
    ]
    products = build_replay_products(
        ctx=ctx,
        statute_id=ctx.id,
        replay_fold_state=ReplayState(ir=base_body),
        lo_ops_out=ops,
        as_of="2021-01-01",
        build_full_products=build_full_products,
    )
    return ctx, products


def test_reduced_products_preserve_cited_version_snapshot_drop() -> None:
    """Reduced products retain the production filter's typed drop account."""
    _ctx, products = _synthetic_cited_version_drop_products(build_full_products=False)
    assert products.timelines is None
    assert products.materialization_spec is None
    assert products.materialized_state is products.replay_fold_state
    assert len(products.dropped_cited_version_snapshots) == 1


def test_cited_version_snapshot_drop_is_witnessed_through_assembly_projection_and_certificate() -> None:
    """A dropped cited-version legal-state op reaches the certificate consumer.

    Closes leak-ledger rank 2 sub-fix (a): the typed ``CitedVersionSnapshotDrop``
    must survive ``_normalize_product_trees`` (sever-point 1), surface as a typed
    projection finding (sever-point 2), and be readable by the certificate's
    findings ledger (sever-point 3) so a clean certificate can never sit silently
    over a real materialized-state op drop.
    """
    from lawvm.finland.replay_product_assembly import _normalize_product_trees
    from lawvm.finland.replay_product_projection import (
        ReplayProductProjectionRequest,
        project_replay_products,
    )
    from lawvm.contracts import to_wire_jsonable
    from lawvm.tools.certificate_bundle import (
        BundleSpecError,
        _finding_row,
        build_diagnostic_registry_rows,
    )

    ctx, products = _synthetic_cited_version_drop_products()
    assert len(products.dropped_cited_version_snapshots) == 1
    assert to_wire_jsonable(products.dropped_cited_version_snapshots[0].finding_detail()) == {
        "rule_id": "fi.replay.cited_version_ancestor_snapshot_drop",
        "op_id": "current_cited_version_op",
        "source_statute": "2020/9",
        "effective": "2020-06-01",
        "target_path": ["section:5"],
    }

    # Sever-point 1: the assembly rebuild must NOT reset the witness to ().
    normalized = _normalize_product_trees(products)
    assert normalized.dropped_cited_version_snapshots == products.dropped_cited_version_snapshots

    # Sever-point 2: projection surfaces the drop as a typed observation finding.
    findings: list = []
    project_replay_products(
        ReplayProductProjectionRequest(
            ctx=ctx,
            products=normalized,
            parent_id=ctx.id,
            replay_findings=findings,
            replay_meta_out=None,
            replay_print=lambda _s: None,
            debug_enabled=False,
            debug_log=lambda *_a: None,
        )
    )
    cited_findings = [f for f in findings if f.kind == "REPLAY.CITED_VERSION_SNAPSHOT_DROP"]
    assert len(cited_findings) == 1
    finding = cited_findings[0]
    assert finding.role == "observation"
    assert finding.detail["op_id"] == "current_cited_version_op"
    assert tuple(finding.detail["target_path"]) == ("section:5",)
    assert finding.detail["witness_rule_id"] == "fi.replay.cited_version_ancestor_snapshot_drop"

    # Sever-point 3: the certificate's findings-ledger consumer reads it. The
    # production loop (build_certificate_bundle, §5.7) iterates result.findings,
    # rejects any kind not in the pinned registry, then ledgers it into a finding
    # row. Drive that exact consumer logic over the projected finding.
    registry_rows = build_diagnostic_registry_rows({"allows_estimated_dates": True})
    registered_codes = frozenset(r["code"] for r in registry_rows)
    assert finding.kind in registered_codes  # else the certificate would raise

    finding_rows: list = []
    for f in findings:
        if f.kind not in registered_codes:
            raise BundleSpecError(f"unexpected unregistered finding {f.kind!r}")
        finding_rows.append(
            _finding_row(
                diagnostic_code=f.kind,
                role=f.role,
                blocking=bool(f.blocking),
                address=None,
                date_range=[None, None],
                source_refs=[],
                phase=f.stage,
                detail=f.detail,
            )
        )
    ledgered = [r for r in finding_rows if r["diagnostic_code"] == "REPLAY.CITED_VERSION_SNAPSHOT_DROP"]
    assert len(ledgered) == 1
    assert ledgered[0]["detail"]["op_id"] == "current_cited_version_op"


def test_cited_version_snapshot_drop_does_not_rederive_authority_from_raw_text() -> None:
    """Typed dependency controls the drop; raw source text is evidence only."""

    _ctx, typed_with_changed_text = _synthetic_cited_version_drop_products(
        current_raw_text="verbatim witness changed after typed parsing"
    )
    assert len(typed_with_changed_text.dropped_cited_version_snapshots) == 1

    _ctx, raw_only = _synthetic_cited_version_drop_products(
        with_typed_dependency=False
    )
    assert raw_only.dropped_cited_version_snapshots == ()


def test_no_cited_version_drop_replay_stays_quiet() -> None:
    """A replay with no covered ancestor snapshot emits no drop finding."""
    from lawvm.finland.replay_product_assembly import _normalize_product_trees
    from lawvm.finland.replay_product_projection import (
        ReplayProductProjectionRequest,
        project_replay_products,
    )

    base_body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="5",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="base"),),
            ),
        ),
    )
    ctx = StatuteContext(
        id="synthetic/no-cited-version-drop",
        title="Synthetic no drop",
        base_ir=base_body,
        base_xml_bytes=b"<body/>",
    )
    ops = [
        LegalOperation(
            op_id="plain_replace",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "5"),)),
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="5",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="ordinary amendment"),),
            ),
            source=OperationSource(
                statute_id="2020/9",
                title="amend",
                enacted="2020-01-01",
                effective="2020-06-01",
                raw_text="muutetaan 5 §",
            ),
        )
    ]
    products = build_replay_products(
        ctx=ctx,
        statute_id=ctx.id,
        replay_fold_state=ReplayState(ir=base_body),
        lo_ops_out=ops,
        as_of="2021-01-01",
    )
    assert products.dropped_cited_version_snapshots == ()

    normalized = _normalize_product_trees(products)
    findings: list = []
    project_replay_products(
        ReplayProductProjectionRequest(
            ctx=ctx,
            products=normalized,
            parent_id=ctx.id,
            replay_findings=findings,
            replay_meta_out=None,
            replay_print=lambda _s: None,
            debug_enabled=False,
            debug_log=lambda *_a: None,
        )
    )
    assert [f for f in findings if f.kind == "REPLAY.CITED_VERSION_SNAPSHOT_DROP"] == []


def test_replay_xml_2009_862_complete_section_replace_retires_old_transition_subsections() -> None:
    pathologies: list[object] = []
    replay = replay_xml_for_test(
        "2009/862",
        mode="official_consolidation",
        quiet=True,
        oracle_selector=ConsolidatedArtifactSelector.bench_comparable(),
        source_pathologies_out=pathologies,
    )
    sections = extract_ir_sections(replay.materialized_state.ir)
    section_6_text = " ".join(irnode_to_text(sections["chapter:3/section:6"]).split())
    section_7_text = " ".join(irnode_to_text(sections["chapter:3/section:7"]).split())

    assert "Väylävirasto voi siirtää yksityiselle tai julkiselle palveluntarjoajalle" in section_6_text
    assert "Väylävirasto kantaa ja vastaa valtion puolesta" in section_7_text
    assert "Ratahallintokeskuksen, Tiehallinnon ja Merenkulkulaitoksen" not in section_6_text
    assert "Tämän lain voimaan tullessa vireillä olevat" not in section_6_text
    assert "Liikennevirastoon perustetaan liikenne- ja viestintäministeriön" not in section_7_text
    assert any(
        getattr(pathology, "code", "") == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        and getattr(pathology, "detail", {}).get("recovery_kind")
        == "section_snapshot_repeal_absent_complete_replacement_subsection"
        for pathology in pathologies
    )


def test_replay_xml_preserves_native_same_label_section_after_1958_496_renumber() -> None:
    """1999/1249 must preserve both the migrated 5 c § and the new native 5 b §."""
    replay = pinned_replay("1958/496", mode="legal_pit", quiet=True, stop_before="2004/697")

    section_5b = replay.materialized_state.find_section("5b")
    section_5c = replay.materialized_state.find_section("5c")

    assert section_5b is not None
    assert section_5c is not None

    text_5b = " ".join(irnode_to_text(section_5b).split())
    text_5c = " ".join(irnode_to_text(section_5c).split())

    assert "EU-luettelo" in text_5b
    assert "salassapitovelvollisuuden rikkomisesta" not in text_5b
    assert "salassapitovelvollisuuden rikkomisesta" in text_5c
    assert "EU-luettelo" not in text_5c


@pytest.mark.slow
def test_replay_xml_keeps_1994_1486_uncovered_sections_under_part_scoped_chapter() -> None:
    """Uncovered-body recovery must not emit bare root chapter:5 extras for 1994/1486."""
    replay = pinned_replay("1993/1501", mode="legal_pit", quiet=True, stop_before="1995/347")

    root_level_extras = {
        str(addr)
        for addr in replay.timelines
        if str(addr)
        in {
            "chapter:5/section:70",
            "chapter:5/section:74",
            "chapter:5/section:75",
            "chapter:5/section:76",
            "chapter:5/section:78",
            "chapter:5/section:79",
            "chapter:5/section:83",
            "chapter:5/section:88",
        }
    }
    part_scoped_recovered = {
        str(addr)
        for addr in replay.timelines
        if str(addr)
        in {
            "part:1/chapter:6/section:70",
            "part:1/chapter:7/section:74",
            "part:1/chapter:7/section:75",
            "part:1/chapter:7/section:76",
            "part:1/chapter:7/section:78",
            "part:1/chapter:7/section:79",
            "part:1/chapter:7/section:83",
            "part:1/chapter:9/section:88",
        }
    }

    assert root_level_extras == set()
    assert part_scoped_recovered == {
        "part:1/chapter:6/section:70",
        "part:1/chapter:7/section:74",
        "part:1/chapter:7/section:75",
        "part:1/chapter:7/section:76",
        "part:1/chapter:7/section:78",
        "part:1/chapter:7/section:79",
        "part:1/chapter:7/section:83",
        "part:1/chapter:9/section:88",
    }


@pytest.mark.slow
def test_replay_xml_2003_1301_keeps_undeclared_section_outside_new_chapter() -> None:
    """A complete FI chapter payload must not widen into a numeric span.

    2003/1301 declares only 149 a--149 e and 208 a in the new 14 a chapter;
    the neighbouring live 163 section is not part of that source payload and
    must remain at its native body address.
    """
    replay = replay_xml_for_test(
        "1993/1501",
        mode="legal_pit",
        as_of="2004-01-01",
        quiet=True,
    )

    assert replay.materialized_state.find_section("149a", "14a", "2") is not None
    assert replay.materialized_state.find_section("163", "14a", "2") is None
    assert replay.materialized_state.find_section("163") is not None


@pytest.mark.slow
def test_replay_xml_2021_387_does_not_emit_repealed_slot_migrations() -> None:
    """2021/387 inserts replacement 97-99 §; it must not migrate stale placeholders."""
    replay = pinned_replay("1993/1501", mode="official_consolidation", quiet=True)

    assert replay.materialized_state.find_section("97", chapter_num="5", part_num="1") is not None
    assert replay.materialized_state.find_section("98", chapter_num="5", part_num="1") is not None
    assert replay.materialized_state.find_section("99", chapter_num="5", part_num="1") is not None
    assert not any(
        event.source_statute == "2021/387"
        and any(label in str(event) for label in ("section:97", "section:98", "section:99"))
        for event in replay.migration_events
    )


@pytest.mark.slow
def test_replay_xml_1978_38_section_12_1_full_replace_does_not_preserve_stale_list_items() -> None:
    replay = pinned_replay("1978/38", mode="official_consolidation", quiet=True, stop_before="2022/697")

    section = replay.materialized_state.find_node("section", "1", "chapter", "12")
    assert section is not None
    text = " ".join(irnode_to_text(section).split())

    assert "Kulutushyödykkeen välittäjän vastuu" in text
    assert "vastaa hyödykkeen hankkivalle kuluttajalle sopimuksen täyttämisestä" in text
    assert "sen paikkakunnan yleisessä alioikeudessa" not in text
    assert "väestökirjalain" not in text
    assert "Välittäjän vastuu ei rajoita kuluttajan oikeuksia" in text
    assert "Kiinteistönvälittäjän vastuusta on voimassa" in text


@pytest.mark.slow
def test_replay_xml_1978_38_preserves_chapter_12_sections_1a_and_1b_alongside_new_chapter_7_1a() -> None:
    replay = pinned_replay("1978/38", mode="official_consolidation", quiet=True)

    chapter7_1a = replay.materialized_state.find_node("section", "1a", "chapter", "7")
    chapter12_1a = replay.materialized_state.find_node("section", "1a", "chapter", "12")
    chapter12_1b = replay.materialized_state.find_node("section", "1b", "chapter", "12")

    assert chapter7_1a is not None
    assert chapter12_1a is not None
    assert chapter12_1b is not None

    chapter7_1a_text = " ".join(irnode_to_text(chapter7_1a).split())
    chapter12_1a_text = " ".join(irnode_to_text(chapter12_1a).split())
    chapter12_1b_text = " ".join(irnode_to_text(chapter12_1b).split())

    assert "Säännösten soveltamisen rajoitukset maksunlykkäyksinä myönnettävissä luotoissa" in chapter7_1a_text
    assert "Vahingonkorvausta koskeva kanneaika eräissä tapauksissa" in chapter12_1a_text
    assert "Suhde Vahingonkorvauslakiin ja muihin lakeihin" in chapter12_1b_text


def test_replay_xml_1962_184_applies_formula_and_body_prose_repeals() -> None:
    replay = pinned_replay(
        "1962/184",
        mode="official_consolidation",
        quiet=True,
    )

    assert replay.materialized_state.find_section("9") is None
    assert replay.materialized_state.find_section("17") is None


def test_replay_xml_1967_551_strips_inline_corrigendum_note_from_section_2() -> None:
    replay = pinned_replay(
        "1967/551",
        mode="official_consolidation",
        quiet=True,
    )

    section = replay.materialized_state.find_section("2")
    assert section is not None

    text = " ".join(irnode_to_text(section).split())
    assert "Merkitty kohta oikaistu" not in text
    assert "Euroopan patenttisopimuksessa (SopS 8/96)" in text
    assert "tarkoitettua eurooppapatenttia koskeva hakemus" in text


def test_replay_xml_nests_simple_letter_subparagraphs_for_1997_1339_section_4(
    replay_1997_1339_finlex_oracle_full_products: ReplayResult,
) -> None:
    """Regression: section 4 must keep its simple letter families nested.

    This is the live 1997/1339 <- 2015/1752 mixed-scope tail family: the
    chapter-scoped 4 § group and the bare 4 § group must not both replay the
    same `7 kohta` tail.
    """
    replay = replay_1997_1339_finlex_oracle_full_products

    section = replay.replay_fold_state.find_section("4", "1")
    assert section is not None

    subsection = next(child for child in section.children if child.kind is IRNodeKind.SUBSECTION and child.label == "1")
    paragraphs = [child for child in subsection.children if child.kind == IRNodeKind.PARAGRAPH]
    assert [p.label for p in paragraphs] == ["1.", "2.", "3.", "4.", "5.", "6.", "7.", "8.", "9.", "10."]

    para1 = next(p for p in paragraphs if p.label == "1.")
    assert [sp.label for sp in para1.children if sp.kind == IRNodeKind.SUBPARAGRAPH] == ["a", "b", "c", "d"]

    para3 = next(p for p in paragraphs if p.label == "3.")
    assert [sp.label for sp in para3.children if sp.kind == IRNodeKind.SUBPARAGRAPH] == [
        "a",
        "b",
        "c",
        "d",
        "e",
        "f",
        "g",
        "h",
        "i",
        "j",
        "k",
        "l",
        "m",
        "n",
    ]


def test_normalize_and_compile_ops_1997_1339_rejects_ambiguous_unscoped_fallback_insert() -> None:
    base_replay = pinned_replay(
        "1997/1339",
        mode="legal_pit",
        stop_before="2015/1752",
        quiet=True,
        build_full_products=False,
    )
    xml_bytes = get_corpus().read_source("2015/1752")
    assert xml_bytes is not None
    muutos_tree = etree.fromstring(xml_bytes)
    johto = get_johtolause(xml_bytes)
    title_el = muutos_tree.find(".//{*}docTitle")
    source_title = (
        etree.tostring(title_el, method="text", encoding="unicode").strip() if title_el is not None else "Unknown"
    )

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=base_replay.replay_fold_state,
        amendment_id="2015/1752",
        source_title=source_title,
        used_preamble_body_fallback=False,
        parent_id="1997/1339",
        strict_profile=None,
    )

    descriptions = [op.description() for op in phase2.output]
    assert "INSERT 4 § 1 mom 7 kohta" not in descriptions
    assert "REPLACE 1 luku 4 § 1 mom" in descriptions
    assert any(
        finding.kind == "ELAB.REJECTED_OPERATION"
        and finding.detail.get("reason_code") == "ELAB.AMBIGUOUS_UNSCOPED_FALLBACK_INSERT_MULTI_SCOPE"
        for finding in phase2.finding_ledger
    )


def test_normalize_and_compile_ops_2007_626_rejects_single_payload_fallback_reuse() -> None:
    with redirect_stdout(StringIO()):
        base_replay = replay_xml_for_test(
            "1972/66",
            mode="legal_pit",
            stop_before="2007/626",
            quiet=True,
            build_full_products=False,
        )
    xml_bytes = get_corpus().read_source("2007/626")
    assert xml_bytes is not None
    muutos_tree = etree.fromstring(xml_bytes)
    johto = get_johtolause(xml_bytes)
    title_el = muutos_tree.find(".//{*}docTitle")
    source_title = (
        etree.tostring(title_el, method="text", encoding="unicode").strip() if title_el is not None else "Unknown"
    )

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=base_replay.replay_fold_state,
        amendment_id="2007/626",
        source_title=source_title,
        used_preamble_body_fallback=False,
        parent_id="1972/66",
        strict_profile=None,
    )

    descriptions = [op.description() for op in phase2.output]
    assert "INSERT 2 luku 4 § 3 mom" in descriptions
    assert "INSERT 3 luku 14 § 6 mom" in descriptions
    assert "INSERT 4 § 6 mom" not in descriptions
    assert "INSERT 2 luku 4 § 6 mom" not in descriptions
    assert any(
        finding.kind == "ELAB.REJECTED_OPERATION"
        and finding.detail.get("reason_code") == "ELAB.FALLBACK_INSERT_SINGLE_PAYLOAD_ALREADY_OWNED"
        and finding.detail.get("description") == "INSERT 2 luku 4 § 6 mom"
        for finding in phase2.finding_ledger
    )


@pytest.mark.parametrize("strict", (False, True), ids=("ordinary", "strict"))
def test_replay_xml_1972_66_repeals_live_suffix_section_in_numeric_range(
    strict: bool,
) -> None:
    from lawvm.core.compile_result import StrictProfile

    with redirect_stdout(StringIO()):
        replay = replay_xml_for_test(
            "1972/66",
            mode="official_consolidation",
            quiet=True,
            strict_profile=(
                StrictProfile(name="kumotaan-numeric-range")
                if strict
                else None
            ),
        )
    addr = LegalAddress(path=(("chapter", "4"), ("section", "27a")))
    timeline = replay.timelines[addr]
    selected = select_active_version(timeline, "2020-12-11", query_type="in_force")

    assert replay.materialized_state.find_section("27a", chapter_num="4") is None
    assert selected is not None
    assert selected.content is None
    assert selected.source is not None
    assert selected.source.statute_id == "1982/684"
    assert selected.source.title == "Laki kansanterveyslain muuttamisesta"
    assert selected.source.enacted == "1982-09-17"
    assert selected.effective == "1984-01-01"
    assert "kumotaan" in selected.source.raw_text
    assert "4 luvun otsikko 27-39 §" in selected.source.raw_text
    range_findings = [
        finding
        for finding in replay.findings
        if finding.kind == "PARSE.PURE_REPEAL_CLAUSE_RECONSTRUCTED"
        and finding.detail.get("target_norm") == "27a"
        and finding.detail.get("rule_id")
        == FI_KUMOTAAN_NUMERIC_RANGE_SUFFIX_MEMBERSHIP_RULE_ID
    ]
    assert len(range_findings) == 1
    assert range_findings[0].blocking is False
    assert range_findings[0].detail.get("operation_witness_rule_id") == (
        "fi.recovery.pure_kumotaan_repeal"
    )
    assert range_findings[0].detail.get("scope_confidence") == (
        "explicit_source_with_context"
    )
    assert range_findings[0].detail.get("numeric_range_witnesses") == (
        {
            "chapter": "4",
            "start_number": 27,
            "end_number": 39,
        },
    )


def test_replay_xml_1967_550_kumotaan_numeric_range_does_not_repeal_later_chapter_suffix_sections() -> None:
    replay = pinned_replay("1967/550", mode="official_consolidation", quiet=True)

    assert replay.materialized_state.find_section("70a", chapter_num="9a") is not None
    assert replay.materialized_state.find_section("70c", chapter_num="9a") is not None
    assert replay.materialized_state.find_section("70e", chapter_num="9a") is not None
    assert replay.materialized_state.find_section("70f", chapter_num="9b") is not None
    assert replay.materialized_state.find_section("70j", chapter_num="9b") is not None
    assert not any(
        finding.detail.get("rule_id")
        == FI_KUMOTAAN_NUMERIC_RANGE_SUFFIX_MEMBERSHIP_RULE_ID
        and finding.detail.get("target_norm")
        in {"70a", "70c", "70e", "70f", "70j"}
        for finding in replay.findings
    )


def test_replay_xml_nests_simple_digit_subparagraphs_for_1997_108() -> None:
    """Regression: repeated digit families in 1997/108 must not stay as duplicate labels."""
    replay = pinned_replay("1997/108", mode="official_consolidation", quiet=True, build_full_products=True)

    for state in (replay.replay_fold_state, replay.materialized_state):
        section2 = state.find_section("2")
        assert section2 is not None
        subsection2 = next(
            child for child in section2.children if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
        )
        paras2 = [child for child in subsection2.children if child.kind is IRNodeKind.PARAGRAPH]
        assert [p.label for p in paras2] == ["1", "2", "3", "4"]
        para4 = next(p for p in paras2 if p.label == "4")
        assert [sp.label for sp in para4.children if sp.kind is IRNodeKind.SUBPARAGRAPH] == [
            "1",
            "2",
            "3",
            "4",
            "5",
            "6",
            "7",
        ]

        section3 = state.find_section("3")
        assert section3 is not None
        subsection3 = next(
            child for child in section3.children if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
        )
        paras3 = [child for child in subsection3.children if child.kind is IRNodeKind.PARAGRAPH]
        assert [p.label for p in paras3] == ["1."]
        para1 = paras3[0]
        assert [sp.label for sp in para1.children if sp.kind is IRNodeKind.SUBPARAGRAPH] == ["2"]


def test_replay_xml_splits_digit_reset_subparagraph_run_for_2000_154() -> None:
    """Regression: 2000/154 must split the buried 5)-reset into its own paragraph."""
    replay = pinned_replay("2000/154", mode="official_consolidation", quiet=True, build_full_products=True)

    for state in (replay.replay_fold_state, replay.materialized_state):
        section = state.find_section("1", "1")
        assert section is not None
        subsection = next(
            child for child in section.children if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
        )
        paragraphs = [child for child in subsection.children if child.kind is IRNodeKind.PARAGRAPH]
        assert [p.label for p in paragraphs] == ["1", "2", "3", "4", "5", "6"]

        para4 = next(p for p in paragraphs if p.label == "4")
        para5 = next(p for p in paragraphs if p.label == "5")
        assert [sp.label for sp in para4.children if sp.kind is IRNodeKind.SUBPARAGRAPH] == ["a", "b", "c", "d", "e"]
        assert [sp.label for sp in para5.children if sp.kind is IRNodeKind.SUBPARAGRAPH] == ["a", "b"]


def test_replay_xml_nests_repeated_roman_subitems_for_2002_1244_section_21c(
    replay_2002_1244_finlex_oracle_full_products: ReplayResult,
) -> None:
    """Regression: malformed flat i/ii runs in 2018/1184 must nest under d/e in §21c."""
    replay = replay_2002_1244_finlex_oracle_full_products

    for state in (replay.replay_fold_state, replay.materialized_state):
        section = state.find_section("21c", "3")
        assert section is not None
        subsection = next(
            child for child in section.children if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
        )
        paragraphs = [child for child in subsection.children if child.kind is IRNodeKind.PARAGRAPH]
        assert [p.label for p in paragraphs] == ["a", "b", "c", "d", "e"]

        para_d = next(p for p in paragraphs if p.label == "d")
        assert [sp.label for sp in para_d.children if sp.kind is IRNodeKind.SUBPARAGRAPH] == ["i", "ii"]

        para_e = next(p for p in paragraphs if p.label == "e")
        assert [sp.label for sp in para_e.children if sp.kind is IRNodeKind.SUBPARAGRAPH] == ["i", "ii"]


def test_finlex_oracle_replay_uses_cutoff_materialization_spec() -> None:
    replay = pinned_replay("2009/953", mode="official_consolidation", quiet=True)

    assert replay.materialization_spec is not None
    assert replay.materialization_spec.as_of == "2020-01-01"


def test_replay_products_validate_cleanly_for_known_statute(
    replay_2009_953_legal_pit: ReplayResult,
) -> None:
    violations = validate_replay_products(
        replay_2009_953_legal_pit.ctx,
        replay_2009_953_legal_pit.products,
        statute_id="2009/953",
        deep_materialization_check=True,
    )

    assert violations == []


def test_replay_products_validate_cleanly_for_2004_1287_deep_materialization() -> None:
    replay = pinned_replay("2004/1287", mode="official_consolidation", quiet=True)

    violations = validate_replay_products(
        replay.ctx,
        replay.products,
        statute_id="2004/1287",
        deep_materialization_check=True,
    )

    assert violations == []


@pytest.mark.slow
def test_replay_xml_surfaces_migration_events_for_renumbered_statute() -> None:
    replay = pinned_replay(
        "2017/320",
        mode="legal_pit",
        quiet=True,
        build_full_products=False,
        stop_before="2019/484",
    )

    assert replay.migration_events
    assert any(event.kind == "renumber" for event in replay.migration_events)
    assert replay.identity_ledger.event_count == len(replay.migration_events)
    intrinsic_residuals = replay.identity_ledger.intrinsic_identity_residuals
    assert len(intrinsic_residuals) == len(replay.migration_events)
    assert all(
        residual.reason_code == "identity.intrinsic_provision_id_unbound"
        for residual in intrinsic_residuals
    )


def test_replay_xml_can_skip_full_products_for_fast_bench() -> None:
    replay = pinned_replay(
        "2009/953",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )

    assert replay.products.replay_fold_state is replay.replay_fold_state
    assert replay.products.materialized_state == replay.replay_fold_state
    assert replay.products.timelines is None
    assert replay.materialization_spec is None


def test_typed_replay_entrypoint_preserves_requested_mutation_evidence() -> None:
    """Evidence sinks must survive the typed replay boundary into the fold."""
    mutation_events: list[object] = []
    write_audits: list[object] = []

    replay_xml(
        request=ReplayXmlRequest(
            parent_id="2009/953",
            mode="legal_pit",
            quiet=True,
            build_full_products=True,
        ),
        sinks=ReplayXmlSinks(
            mutation_events_out=mutation_events,
            write_audits_out=write_audits,
        ),
    )

    assert mutation_events
    assert write_audits
    assert all(getattr(event, "source_statute", "") for event in mutation_events)


@pytest.mark.slow
def test_replay_1989_495_same_wave_insert_item_bundle_stays_on_target_items() -> None:
    """2007/923 must not redirect new subsection-5 items to old subsection-6."""
    mutation_events: list[MutationEvent] = []
    findings: list[object] = []
    replay_xml(
        request=ReplayXmlRequest(
            parent_id="1989/495",
            mode="legal_pit",
            quiet=True,
            build_full_products=False,
            oracle_selector=ConsolidatedArtifactSelector.exact_embedded_version(
                "20111492"
            ),
        ),
        sinks=ReplayXmlSinks(
            mutation_events_out=mutation_events,
            findings_out=findings,
        ),
    )

    expected_items = {"op_16": "1", "op_17": "2", "op_18": "3", "op_19": "5", "op_20": "6"}
    rows = [
        event
        for event in mutation_events
        if getattr(event, "source_statute", "") == "2007/923"
        and getattr(event, "op_id", "") in expected_items
    ]
    assert {getattr(event, "op_id", "") for event in rows} == set(expected_items)
    for event in rows:
        assert event.replaced_paths
        assert all(
            len(path) == 5
            and path[-1] == ("item", expected_items[event.op_id])
            for path in event.replaced_paths
        )

    assert not any(
        getattr(finding, "kind", "") == "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET"
        and getattr(finding, "source_statute", "") == "2007/923"
        for finding in findings
    )


def test_fold_timeline_audit_preserves_typed_renumber_and_rejects_fold_only_section() -> None:
    """Typed renumber authority survives while an unowned fold sibling is residual."""
    from lawvm.core.provenance import MigrationEvent
    from lawvm.finland.replay_fold_timeline_audit import (
        FI_REPLAY_FOLD_TIMELINE_AUTHORITY_AUDIT_RULE_ID,
    )

    def _section(label: str, heading: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SECTION,
            label=label,
            children=(
                IRNode(kind=IRNodeKind.NUM, text=f"{label} §"),
                IRNode(kind=IRNodeKind.HEADING, text=heading),
                IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.CONTENT, text=f"Body {label}"),),
                ),
            ),
        )

    base_body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="5",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="V OSA"),
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="4",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="4 luku"),
                            _section("1", "Old one"),
                            _section("2", "Old two"),
                        ),
                    ),
                ),
            ),
        ),
    )
    fold_body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="5",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="V OSA"),
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="25",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="25 luku"),
                            _section("209", "Renumbered one"),
                            _section("210", "Renumbered two"),
                        ),
                    ),
                ),
            ),
        ),
    )
    ctx = StatuteContext(
        id="synthetic/fold-backfill",
        title="Synthetic fold backfill",
        base_ir=base_body,
        base_xml_bytes=b"<body/>",
    )
    source = OperationSource(
        statute_id="2020/1256",
        title="Restructure amendment",
        enacted="2021-02-01",
        effective="2021-02-01",
    )
    lo_ops = [
        LegalOperation(
            op_id="restructure_renumber_chapter",
            sequence=0,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("part", "5"), ("chapter", "4"))),
            destination=LegalAddress(path=(("part", "5"), ("chapter", "25"))),
            source=source,
            group_id="finland-restructure:2020/1256",
        ),
        LegalOperation(
            op_id="restructure_renumber_section_1",
            sequence=0,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("part", "5"), ("chapter", "4"), ("section", "1"))),
            destination=LegalAddress(path=(("part", "5"), ("chapter", "4"), ("section", "209"))),
            source=source,
            group_id="finland-restructure:2020/1256",
        ),
    ]
    migration_events = (
        MigrationEvent(
            event_id="mig:ch4-ch25",
            kind="renumber",
            from_address=LegalAddress(path=(("part", "5"), ("chapter", "4"))),
            to_address=LegalAddress(path=(("part", "5"), ("chapter", "25"))),
            effective="2021-02-01",
            source_statute="2020/1256",
        ),
        MigrationEvent(
            event_id="mig:section1-section209",
            kind="renumber",
            from_address=LegalAddress(
                path=(
                    ("part", "5"),
                    ("chapter", "4"),
                    ("section", "1"),
                )
            ),
            to_address=LegalAddress(
                path=(
                    ("part", "5"),
                    ("chapter", "4"),
                    ("section", "209"),
                )
            ),
            effective="2021-02-01",
            source_statute="2020/1256",
        ),
    )
    products = build_replay_products(
        ctx=ctx,
        statute_id="synthetic/fold-backfill",
        replay_fold_state=ReplayState(ir=fold_body),
        lo_ops_out=lo_ops,
        migration_events=migration_events,
        temporal_events=(
            TemporalEvent(
                event_id="commence:2020/1256:restructure",
                kind="commence",
                scope=TemporalScope(
                    target_statute="synthetic/fold-backfill",
                ),
                effective="2021-02-01",
                group_id="finland-restructure:2020/1256",
            ),
        ),
    )
    addr_209 = LegalAddress(path=(("part", "5"), ("chapter", "25"), ("section", "209")))
    addr_210 = LegalAddress(path=(("part", "5"), ("chapter", "25"), ("section", "210")))

    assert products.timelines is not None
    assert addr_209 in products.timelines
    assert addr_210 not in products.timelines
    assert products.materialized_state.find_section("209", "25", "5") is not None
    assert products.materialized_state.find_section("210", "25", "5") is None
    residual_reasons = {
        record.address: record.reason_code
        for record in products.fold_timeline_authority_residuals
    }
    assert residual_reasons[str(addr_209)] == (
        "stale_migration_timeline_disagrees_with_fold"
    )
    assert residual_reasons[str(addr_210)] == (
        "fold_section_lacks_timeline_authority"
    )
    assert all(
        record.witness_rule_id
        == FI_REPLAY_FOLD_TIMELINE_AUTHORITY_AUDIT_RULE_ID
        for record in products.fold_timeline_authority_residuals
    )


def test_fold_timeline_audit_distinguishes_same_labels_by_full_address() -> None:
    """Same section label in different chapters produces two exact residuals."""

    def _section(label: str, heading: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SECTION,
            label=label,
            children=(
                IRNode(kind=IRNodeKind.NUM, text=f"{label} §"),
                IRNode(kind=IRNodeKind.HEADING, text=heading),
                IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.CONTENT, text=f"Body {heading}"),),
                ),
            ),
        )

    # Base IR is empty of these chapters: the fold carries both chapter-1
    # sections, and timeline compilation has no authority for either.
    base_body = IRNode(kind=IRNodeKind.BODY, children=())
    fold_body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                    _section("1", "Chapter 1 section 1"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                    _section("1", "Chapter 2 section 1"),
                ),
            ),
        ),
    )

    addr_ch1 = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    addr_ch2 = LegalAddress(path=(("chapter", "2"), ("section", "1")))

    ctx = StatuteContext(
        id="synthetic/fold-backfill-collision",
        title="Synthetic fold backfill collision",
        base_ir=base_body,
        base_xml_bytes=b"<body/>",
    )

    products = build_replay_products(
        ctx=ctx,
        statute_id="synthetic/fold-backfill-collision",
        replay_fold_state=ReplayState(ir=fold_body),
        lo_ops_out=[],
    )

    # Neither fold-only section acquires a timeline; both remain distinct
    # address-qualified authority residuals.
    assert products.timelines is not None
    assert addr_ch1 not in products.timelines
    assert addr_ch2 not in products.timelines
    assert products.materialized_state.find_section("1", "1") is None
    assert products.materialized_state.find_section("1", "2") is None
    residual_addresses = {
        record.address
        for record in products.fold_timeline_authority_residuals
    }
    assert residual_addresses == {str(addr_ch1), str(addr_ch2)}


def test_fold_timeline_audit_reuses_preview_when_no_residuals(monkeypatch) -> None:
    import lawvm.core.timeline as timeline_mod

    base_body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="base"),),
            ),
        ),
    )
    ctx = StatuteContext(
        id="synthetic/no-fold-backfill",
        title="Synthetic no fold backfill",
        base_ir=base_body,
        base_xml_bytes=b"<body/>",
    )
    compile_calls = 0
    compile_ex_calls = 0
    real_compile_timelines = timeline_mod.compile_timelines
    real_compile_timelines_ex = timeline_mod.compile_timelines_ex

    def counting_compile_timelines(*args, **kwargs):
        nonlocal compile_calls
        compile_calls += 1
        return real_compile_timelines(*args, **kwargs)

    def counting_compile_timelines_ex(*args, **kwargs):
        nonlocal compile_ex_calls
        compile_ex_calls += 1
        return real_compile_timelines_ex(*args, **kwargs)

    monkeypatch.setattr(timeline_mod, "compile_timelines", counting_compile_timelines)
    monkeypatch.setattr(timeline_mod, "compile_timelines_ex", counting_compile_timelines_ex)

    products = build_replay_products(
        ctx=ctx,
        statute_id=ctx.id,
        replay_fold_state=ReplayState(ir=base_body),
        lo_ops_out=[],
    )

    assert compile_ex_calls == 1
    # ``compile_timelines_ex`` reaches its inner compile through a
    # definition-time-captured callable, so the module binding observes only
    # a separate direct compile — of which there must be none.
    assert compile_calls == 0
    assert products.fold_timeline_authority_residuals == ()
    assert products.materialized_state.find_section("1") is not None


def test_timeline_preview_cache_keys_full_temporal_event_semantics() -> None:
    base_body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="base"),),
            ),
        ),
    )
    ctx = StatuteContext(
        id="synthetic/temporal-preview-cache",
        title="Synthetic temporal preview cache",
        base_ir=base_body,
        base_xml_bytes=b"<body/>",
    )
    target = LegalAddress(path=(("section", "1"),))
    source = OperationSource(statute_id="2020/1")
    op = LegalOperation(
        op_id="replace-section-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        group_id="amendment-group",
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="updated"),),
        ),
        source=source,
    )
    cache: dict[object, object] = {}

    def build(effective: str):
        return build_replay_products(
            ctx=ctx,
            statute_id=ctx.id,
            replay_fold_state=ReplayState(ir=base_body),
            lo_ops_out=[op],
            temporal_events=(
                TemporalEvent(
                    event_id="commence:2020/1",
                    kind="commence",
                    scope=TemporalScope(
                        target_statute=ctx.id,
                        exact_addresses=(target,),
                    ),
                    effective=effective,
                    source=source,
                    group_id="amendment-group",
                ),
            ),
            fold_backfill_preview_cache=cache,
        )

    first = build("2020-01-01")
    second = build("2021-01-01")

    assert first.timelines is not None
    assert second.timelines is not None
    assert target in first.timelines
    assert target in second.timelines
    assert [version.effective for version in first.timelines[target].versions] == [
        "0000-00-00",
        "2020-01-01",
    ]
    assert [version.effective for version in second.timelines[target].versions] == [
        "0000-00-00",
        "2021-01-01",
    ]
    assert second.temporal_events[0].effective == "2021-01-01"


def test_build_replay_products_reuses_static_lo_preparation_cache(monkeypatch) -> None:
    import lawvm.finland.replay_products as replay_products_mod

    base_body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="base"),),
            ),
        ),
    )
    ctx = StatuteContext(
        id="synthetic/static-lo-prep-cache",
        title="Synthetic static LO prep cache",
        base_ir=base_body,
        base_xml_bytes=b"<body/>",
    )
    source = OperationSource(
        statute_id="2020/1",
        title="Synthetic insert",
        enacted="2020-01-01",
        effective="2020-01-01",
        raw_text="lisätään 1 §:n 1 kohta, sellaisena kuin se on laissa 1/2020",
    )
    lo_ops = [
        LegalOperation(
            op_id="insert_section_2",
            sequence=0,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "2"),)),
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="inserted"),),
            ),
            source=source,
        )
    ]
    real_drop = replay_products_mod._drop_cited_version_item_ancestor_snapshots
    drop_calls = 0

    def counting_drop(ops):
        nonlocal drop_calls
        drop_calls += 1
        return real_drop(ops)

    monkeypatch.setattr(
        replay_products_mod,
        "_drop_cited_version_item_ancestor_snapshots",
        counting_drop,
    )
    cache: dict[object, object] = {}

    for as_of in ("2020-01-01", "2021-01-01"):
        products = build_replay_products(
            ctx=ctx,
            statute_id=ctx.id,
            replay_fold_state=ReplayState(ir=base_body),
            lo_ops_out=lo_ops,
            as_of=as_of,
            fold_backfill_preview_cache=cache,
        )
        assert products.materialized_state.find_section("1") is not None

    assert drop_calls == 1


def test_build_replay_products_reuses_static_temporal_and_base_date_cache(monkeypatch) -> None:
    import lawvm.finland.metadata as metadata_mod
    import lawvm.finland.replay_products as replay_products_mod

    base_body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="base"),),
            ),
        ),
    )
    ctx = StatuteContext(
        id="synthetic/static-temporal-cache",
        title="Synthetic static temporal cache",
        base_ir=base_body,
        base_xml_bytes=b"<body/>",
    )
    source = OperationSource(
        statute_id="2020/1",
        title="Synthetic temporary insert",
        enacted="2020-01-01",
        effective="2020-01-01",
        expires="2021-01-01",
    )
    lo_ops = [
        LegalOperation(
            op_id="insert_section_2",
            sequence=0,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "2"),)),
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="inserted"),),
            ),
            source=source,
            group_id="synthetic-temporary-insert",
        )
    ]
    temporal_calls = 0
    issue_date_calls = 0
    real_temporal_events_from_lo_ops = replay_products_mod._temporal_events_from_lo_ops

    def counting_temporal_events_from_lo_ops(*args, **kwargs):
        nonlocal temporal_calls
        temporal_calls += 1
        return real_temporal_events_from_lo_ops(*args, **kwargs)

    def counting_statute_issue_date(tree):
        nonlocal issue_date_calls
        issue_date_calls += 1
        return None

    monkeypatch.setattr(
        replay_products_mod,
        "_temporal_events_from_lo_ops",
        counting_temporal_events_from_lo_ops,
    )
    monkeypatch.setattr(metadata_mod, "_statute_issue_date", counting_statute_issue_date)
    cache: dict[object, object] = {}

    for as_of in ("2020-06-01", "2020-12-31"):
        products = build_replay_products(
            ctx=ctx,
            statute_id=ctx.id,
            replay_fold_state=ReplayState(ir=base_body),
            lo_ops_out=lo_ops,
            as_of=as_of,
            expires_as_of=as_of,
            fold_backfill_preview_cache=cache,
        )
        assert products.materialized_state.find_section("1") is not None

    assert temporal_calls == 1
    assert issue_date_calls == 1


@pytest.mark.slow
def test_replay_xml_2017_320_emits_relabel_section_snapshots_at_live_paths() -> None:
    """2019/371 section relabels must snapshot at live IR paths, not amendment frames."""
    from lawvm.finland.restructure_plan_replay import (
        FI_RESTRUCTURE_RELABEL_SECTION_SNAPSHOT_RULE_ID,
    )

    lo_ops: list[LegalOperation] = []
    pinned_replay(
        "2017/320",
        quiet=True,
        lo_ops_out=lo_ops,
        stop_before="2020/1256",
    )
    snapshot = next(op for op in lo_ops if op.op_id == "snapshot_section_209_restructure_2019/371")
    assert snapshot.witness_rule_id == FI_RESTRUCTURE_RELABEL_SECTION_SNAPSHOT_RULE_ID
    assert str(snapshot.target) == "part:5/chapter:4/section:209"
    assert snapshot.payload is not None


@pytest.mark.slow
def test_replay_xml_2017_320_materializes_part_5_chapter_25_sections() -> None:
    """Regression: restructure renumber waves must not drop fold-owned ch25 sections from PIT."""
    replay = pinned_replay("2017/320", mode="legal_pit", quiet=True)
    fold_sections = extract_ir_sections(replay.replay_fold_state.ir)
    materialized_sections = extract_ir_sections(replay.materialized_state.ir)
    ch25_keys = sorted(key for key in fold_sections if key.startswith("part:5/chapter:25/section:"))
    assert ch25_keys, "fold must carry part:5/chapter:25 sections"
    assert all(key in materialized_sections for key in ch25_keys)
    # Upstream relabel snapshots at part:5/chapter:4 own timeline authority for the
    # 209-215 family before 2020/1256 moves chapter 4 into chapter 25. Fold backfill
    # must not be the graft that materializes ch25/209.
    assert not any(
        finding.kind == "REPLAY.FOLD_TIMELINE_AUTHORITY_RESIDUAL"
        and "part:5/chapter:25/section:209" in str(finding.detail.get("address") or "")
        for finding in replay.findings
    )


@pytest.mark.slow
def test_replay_xml_2019_371_johto_guard_skips_omission_shell_uncovered_recovery() -> None:
    """2019/371 omission-only destination shells must not be inserted via uncovered recovery."""
    replay_meta: dict[str, object] = {}
    replay = pinned_replay(
        "2017/320",
        quiet=True,
        stop_before="2020/1256",
        replay_meta_out=replay_meta,
    )
    audits = cast(list[dict[str, object]], replay_meta.get("uncovered_body_candidate_audits") or [])
    guarded = {
        str(row.get("target_section"))
        for row in audits
        if isinstance(row, dict)
        and row.get("source_statute") == "2019/371"
        and row.get("reason") == "johto_guard"
        and row.get("disposition") == "SKIP"
    }
    assert {"209", "210", "211", "212"}.issubset(guarded)
    findings = [
        finding
        for finding in replay.findings
        if finding.kind == "APPLY.UNCOVERED_BODY_PREAMBLE_GUARD"
        and finding.source_statute == "2019/371"
        and str((finding.detail or {}).get("target_section")) in {"209", "210", "211", "212"}
    ]
    assert len(findings) == 4
    assert all(str((finding.detail or {}).get("reason")) == "johto_guard" for finding in findings)


@pytest.mark.slow
def test_replay_xml_emits_payloaded_part_snapshot_for_2020_1256() -> None:
    lo_ops: list[LegalOperation] = []

    pinned_replay(
        "2017/320",
        quiet=True,
        build_full_products=False,
        lo_ops_out=lo_ops,
        stop_before="2021/91",
    )

    snapshot = next(
        op
        for op in lo_ops
        if op.op_id == "snapshot_part_6" and op.source is not None and op.source.statute_id == "2020/1256"
    )

    assert snapshot.payload is not None


def test_replay_xml_expires_2021_984_temporary_21b_section(
    replay_1999_488_legal_pit: ReplayResult,
) -> None:
    addr = LegalAddress(path=(("chapter", "5"), ("section", "21b")))

    assert replay_1999_488_legal_pit.timelines is not None
    assert addr in replay_1999_488_legal_pit.timelines
    assert replay_1999_488_legal_pit.timelines[addr].versions[-1].expires == "2022-01-31"
    assert select_active_version(replay_1999_488_legal_pit.timelines[addr], "2025-01-01") is None
    assert replay_1999_488_legal_pit.replay_fold_state.find_section("21b") is not None
    assert replay_1999_488_legal_pit.materialized_state.find_section("21b") is None


def test_replay_xml_expires_2020_292_temporary_99a_section() -> None:
    replay = pinned_replay("2015/410", mode="legal_pit", quiet=True)
    addr = LegalAddress(path=(("part", "5"), ("chapter", "12"), ("section", "99a")))

    assert replay.timelines is not None
    assert addr in replay.timelines
    # Prose: "on voimassa 31 päivään toukokuuta 2021" (in force THROUGH May 31)
    # → kernel exclusive cutoff June 1.
    assert replay.timelines[addr].versions[-1].expires == "2021-06-01"
    assert select_active_version(replay.timelines[addr], "2025-01-01") is None
    assert replay.replay_fold_state.find_section("99a", "12", "5") is not None
    assert replay.materialized_state.find_section("99a", "12", "5") is None


def test_replay_xml_expires_2010_1386_base_chapter_9_sections() -> None:
    replay = replay_xml_for_test("2010/1386", mode="legal_pit", quiet=True, as_of="2014-01-01")
    addr = LegalAddress(path=(("chapter", "9"), ("section", "63")))
    amended_addr = LegalAddress(path=(("chapter", "9"), ("section", "64")))

    assert replay.timelines is not None
    assert addr in replay.timelines
    assert amended_addr in replay.timelines
    assert any(
        event.event_id == "fi-base-chapter-expiry:2010/1386:chapter:9" and event.expires == "2014-01-01"
        for event in replay.temporal_events
    )
    assert select_active_version(replay.timelines[addr], "2013-12-31") is not None
    assert select_active_version(replay.timelines[addr], "2014-01-01") is None
    assert select_active_version(replay.timelines[amended_addr], "2014-01-01") is None
    assert replay.replay_fold_state.find_section("63", "9") is not None
    assert replay.materialized_state.find_section("63", "9") is None
    assert replay.materialized_state.find_section("64", "9") is None


def test_temporal_events_from_lo_ops_keeps_expire_when_group_has_explicit_commence_only() -> None:
    addr = LegalAddress(path=(("chapter", "5"), ("section", "21b")))
    op = LegalOperation(
        op_id="t21b",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=addr,
        group_id="finland-johto:2021/984:section_commencement",
        source=OperationSource(
            statute_id="2021/984",
            title="Laki lääketieteellisestä tutkimuksesta annetun lain muuttamisesta",
            enacted="2021-11-19",
            effective="2021-11-24",
            expires="2022-01-31",
        ),
    )
    explicit_commence = TemporalEvent(
        event_id="fi-temporal:finland-johto:2021/984:section_commencement",
        kind="commence",
        scope=TemporalScope(target_statute="1999/488", exact_addresses=(addr,)),
        effective="2021-11-24",
        source=op.source,
        group_id="finland-johto:2021/984:section_commencement",
    )

    assert explicit_commence.group_id is not None
    got = _temporal_events_from_lo_ops(
        [op],
        target_statute="1999/488",
        covered_commence_group_ids=frozenset({explicit_commence.group_id}),
        covered_expiry_signatures=frozenset(),
    )

    assert [event.kind for event in got] == ["expire"]
    assert got[0].expires == "2022-01-31"
    assert tuple(got[0].scope.exact_addresses or ()) == (addr,)


def test_temporal_events_from_lo_ops_keeps_ordinal_expiry_targets_distinct() -> None:
    """Expiry event identity must retain duplicate-label occurrence selectors."""

    first = LegalAddress(path=(("section", "5"),), ordinals=((0, 1),))
    second = LegalAddress(path=(("section", "5"),), ordinals=((0, 2),))

    def temporary_op(op_id: str, target: LegalAddress) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=1,
            action=StructuralAction.REPLACE,
            target=target,
            group_id="fi-temporal:duplicate-expiry",
            source=OperationSource(
                statute_id="2021/984",
                title="temporary duplicate occurrence",
                enacted="2021-11-19",
                effective="2021-11-24",
                expires="2022-01-31",
            ),
        )

    events = _temporal_events_from_lo_ops(
        [temporary_op("first", first), temporary_op("second", second)],
        target_statute="1999/488",
        covered_expiry_signatures=frozenset(),
    )
    expiry_events = tuple(event for event in events if event.kind == "expire")

    assert len(expiry_events) == 2
    assert {
        event.scope.exact_addresses[0]
        for event in expiry_events
        if event.scope.exact_addresses
    } == {first, second}
    assert len({event.event_id for event in expiry_events}) == 2
    assert all("[ordinals:" in event.event_id for event in expiry_events)


def test_replay_xml_expires_2018_11_temporary_content_before_later_permanent_merges() -> None:
    """Later permanent sparse merges must not bake expired 2021/513 content in."""
    replay = pinned_replay("2018/11", mode="legal_pit", quiet=True)

    # Expired temporary overlays are a PIT/product obligation.  The replay fold
    # is the raw mutation fold and may still carry expired overlay residue until
    # timeline materialization selects the in-force version.
    for state in (replay.materialized_state,):
        sec25 = state.find_section("25", "4")
        assert sec25 is not None
        sec25_mom1 = next(
            child for child in sec25.children if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
        )
        sec25_paragraphs = [child for child in sec25_mom1.children if child.kind is IRNodeKind.PARAGRAPH]
        assert [child.label for child in sec25_paragraphs] == ["1", "2"]
        assert "41 §:n 1 momentin 2 kohdassa tarkoitetun maksujärjestelyn kohteena olevan veron suoritukseksi" not in (
            " ".join(irnode_to_text(sec25_mom1).split())
        )

        sec26 = state.find_section("26", "4")
        assert sec26 is not None
        assert (
            next(
                (child for child in sec26.children if child.kind is IRNodeKind.SUBSECTION and child.label == "5"),
                None,
            )
            is None
        )

        sec43 = state.find_section("43", "7")
        assert sec43 is not None
        assert (
            next(
                (child for child in sec43.children if child.kind is IRNodeKind.SUBSECTION and child.label == "6"),
                None,
            )
            is None
        )


def test_replay_xml_keeps_2021_984_permanent_inserts_active(
    replay_1999_488_legal_pit: ReplayResult,
) -> None:
    """Regression: 2021/984 permanent inserts stay live in the replay products.

    The replay fold already contains the inserted sections. Materialization at a
    later PIT must keep the permanent inserts visible while the temporary
    chapter-5 `21b §` expires.
    """
    replay = replay_1999_488_legal_pit

    assert replay.replay_fold_state.find_section("4a", "2") is not None
    assert replay.replay_fold_state.find_section("5a", "2") is not None
    assert replay.replay_fold_state.find_section("7a", "2") is not None
    assert replay.replay_fold_state.find_section("18a", "4") is not None
    assert replay.replay_fold_state.find_section("18b", "4") is not None
    assert replay.replay_fold_state.find_section("18c", "4") is not None
    assert replay.replay_fold_state.find_section("21a", "5") is not None
    assert replay.replay_fold_state.find_section("21b", "5") is not None
    assert replay.replay_fold_state.find_section("21c", "5") is not None
    assert replay.replay_fold_state.find_section("22b", "5") is not None
    assert replay.replay_fold_state.find_section("18a", "3") is None
    assert replay.replay_fold_state.find_section("18b", "3") is None
    assert replay.replay_fold_state.find_section("18c", "3") is None
    assert replay.replay_fold_state.find_section("21a", "3") is None
    assert replay.replay_fold_state.find_section("21b", "3") is None
    assert replay.replay_fold_state.find_section("21c", "3") is None
    assert replay.replay_fold_state.find_section("21a", "4") is None
    assert replay.replay_fold_state.find_section("21b", "4") is None
    assert replay.replay_fold_state.find_section("21c", "4") is None
    assert replay.replay_fold_state.find_section("22b", "3") is None

    assert replay.materialized_state.find_section("4a", "2") is not None
    assert replay.materialized_state.find_section("5a", "2") is not None
    assert replay.materialized_state.find_section("7a", "2") is not None
    assert replay.materialized_state.find_section("18a", "4") is not None
    assert replay.materialized_state.find_section("18b", "4") is not None
    assert replay.materialized_state.find_section("18c", "4") is not None
    assert replay.materialized_state.find_section("21a", "5") is not None
    assert replay.materialized_state.find_section("21b", "5") is None
    assert replay.materialized_state.find_section("21c", "5") is not None
    assert replay.materialized_state.find_section("22b", "5") is not None
    assert replay.materialized_state.find_section("18a", "3") is None
    assert replay.materialized_state.find_section("18b", "3") is None
    assert replay.materialized_state.find_section("18c", "3") is None
    assert replay.materialized_state.find_section("21a", "3") is None
    assert replay.materialized_state.find_section("21b", "3") is None
    assert replay.materialized_state.find_section("21c", "3") is None
    assert replay.materialized_state.find_section("21a", "4") is None
    assert replay.materialized_state.find_section("21b", "4") is None
    assert replay.materialized_state.find_section("21c", "4") is None
    assert replay.materialized_state.find_section("22b", "3") is None


def test_replay_xml_1999_488_places_replaced_section_18_under_chapter_4_after_2021_984(
    replay_1999_488_legal_pit: ReplayResult,
) -> None:
    sec18 = replay_1999_488_legal_pit.materialized_state.find_section("18", "4")
    assert sec18 is not None
    text18 = " ".join(irnode_to_text(sec18).split())

    assert "Alueellisen toimikunnan kokoonpano" in text18
    assert "Alueellisessa lääketieteellisessä tutkimuseettisessä toimikunnassa on oltava puheenjohtaja" in text18
    assert replay_1999_488_legal_pit.materialized_state.find_section("18", "3") is None


@pytest.mark.slow
def test_replay_xml_2004_1224_keeps_permanent_2016_1100_insert_sections_active() -> None:
    """2016/1100's alpha-suffix chapter-6 inserts must remain live after 2019.

    Regression: the real LISATA verb group was truncated by a false authority-
    lead-in skip at the first provenance CITATION_SPAN. Replay then treated the
    temporary `6 a §` as the only inserted section from that family, leaving the
    permanent `7 b §`, `18 a §`, and `22 b §` missing from the final PIT.
    """
    replay = pinned_replay(
        "2004/1224",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
        stop_before="2020/249",
    )

    assert replay.materialized_state.find_section("7b", "6") is not None
    assert replay.materialized_state.find_section("18a", "6") is not None
    assert replay.materialized_state.find_section("22b", "6") is not None


def test_replay_xml_applies_2025_1162_sparse_section_replace_to_22a(
    replay_1999_488_legal_pit: ReplayResult,
) -> None:
    sec22a = replay_1999_488_legal_pit.materialized_state.find_section("22a", "5")

    assert sec22a is not None
    text = irnode_to_text(sec22a)
    assert (
        "sekä 21 c §:n 1 momentissa tarkoitetun viranomaisen tekemään "
        "rekisteritietojen luovuttamista koskevaan päätökseen"
    ) in text
    assert replay_1999_488_legal_pit.materialized_state.find_section("21b", "5") is None


def test_replay_xml_applies_2025_1162_21c_then_22a_sequentially_without_staling_22a() -> None:
    """Regression: the later 22a replace must not inherit stale text after 21c.

    The replay compiler emits both 21c and 22a for 2025/1162.  Applying the
    compiled ops sequentially must yield the same 22a text as applying 22a from
    the same pre-amendment state directly.
    """
    base_replay = pinned_replay("1999/488", mode="legal_pit", quiet=True, build_full_products=False)
    xml_bytes = get_corpus().read_source("2025/1162")
    assert xml_bytes is not None
    muutos_tree = etree.fromstring(xml_bytes)
    johto = get_johtolause(xml_bytes)
    title_el = muutos_tree.find(".//{*}docTitle")
    source_title = (
        etree.tostring(title_el, method="text", encoding="unicode").strip() if title_el is not None else "Unknown"
    )

    phase2 = normalize_and_compile_ops(
        johto=johto,
        muutos_tree=muutos_tree,
        master=base_replay.replay_fold_state,
        amendment_id="2025/1162",
        source_title=source_title,
        used_preamble_body_fallback=False,
        parent_id="1999/488",
        strict_profile=None,
    )
    resolved = compile_amendment_ops(
        base_replay.replay_fold_state,
        phase2.output,
        AmendmentSourceModel.from_tree(muutos_tree, source_ref="2025/1162"),
        johto,
        "legal_pit",
        source_ref="2025/1162",
        source_title=source_title,
        target_statute="1999/488",
    ).output

    relevant = [rop for rop in resolved if rop.resolved_target_label in {"21c", "22a"}]
    # 2025/1162 emits two ops for 22a (heading + subsection body) plus one for 21c
    assert [rop.resolved_target_label for rop in relevant] == ["21c", "22a", "22a"]

    op_21c = relevant[0]
    # The subsection body op carries target_paragraph; use it for the anti-staling check
    op_22a_body = next(
        r
        for r in relevant
        if r.resolved_target_label == "22a" and r.resolved_target_scope_view.target_paragraph is not None
    )

    seq_state = apply_op(base_replay.replay_fold_state, None, base_replay.ctx, None, rop=op_21c)
    seq_state = apply_op(seq_state, None, base_replay.ctx, None, rop=op_22a_body)
    direct_state = apply_op(base_replay.replay_fold_state, None, base_replay.ctx, None, rop=op_22a_body)

    seq_22a = seq_state.find_section("22a", "5")
    direct_22a = direct_state.find_section("22a", "5")
    assert seq_22a is not None
    assert direct_22a is not None
    assert irnode_to_text(seq_22a) == irnode_to_text(direct_22a)


def test_replay_xml_preserves_2013_393_body_chapter_scope_for_37a() -> None:
    """Regression: §37a must stay in chapter 6, not rehome to the old family."""
    lo_ops: list[LegalOperation] = []
    replay = pinned_replay("2013/393", mode="legal_pit", quiet=True, lo_ops_out=lo_ops)

    snapshot = next(op for op in lo_ops if op.op_id == "snapshot_section_37a")
    assert tuple(snapshot.target.path) == (("chapter", "6"), ("section", "37a"))

    found_paths: list[tuple[tuple[str, str], ...]] = []

    def _walk(node: IRNode, path: tuple[tuple[str, str], ...] = ()) -> None:
        next_path = path + ((node.kind.value, node.label or ""),)
        if node.kind == IRNodeKind.SECTION and node.label == "37a":
            found_paths.append(next_path)
        for child in node.children:
            _walk(child, next_path)

    _walk(replay.materialized_state.ir)
    assert any(("chapter", "6") in path for path in found_paths)
    assert not any(("chapter", "5") in path for path in found_paths)


def test_replay_xml_repeals_2021_984_range_sections_10d_to_10i(
    replay_1999_488_legal_pit: ReplayResult,
) -> None:
    """Regression: 2021/984 repeals the 10d–10i tail from the live statute."""

    for label in ("10d", "10e", "10f", "10g", "10h", "10i"):
        assert replay_1999_488_legal_pit.materialized_state.find_section(label, "2a") is None


@pytest.mark.slow
def test_replay_xml_2009_1672_whole_chapter_replace_retires_7a_2abc_from_materialized_state(
    replay_2009_1672_finlex_oracle_with_lo_ops: tuple[ReplayResult, list[LegalOperation]],
) -> None:
    """Regression: later whole-chapter replace must retire historic non-base child sections."""
    replay, lo_ops = replay_2009_1672_finlex_oracle_with_lo_ops

    for label in ("2a", "2b", "2c"):
        assert replay.replay_fold_state.find_section(label, "7a") is None
        assert replay.materialized_state.find_section(label, "7a") is None

    repeal_targets = {
        tuple(op.target.path)
        for op in lo_ops
        if op.action is StructuralAction.REPEAL
        and op.source is not None
        and op.source.statute_id == "2024/1116"
        and op.target.path[:1] == (("chapter", "7a"),)
    }
    assert (("chapter", "7a"), ("section", "2a")) in repeal_targets
    assert (("chapter", "7a"), ("section", "2b")) in repeal_targets
    assert (("chapter", "7a"), ("section", "2c")) in repeal_targets


@pytest.mark.slow
def test_replay_xml_2009_1672_keeps_section_2_8_body_when_vts_repeals_only_subsection(
    replay_2009_1672_finlex_oracle_with_lo_ops: tuple[ReplayResult, list[LegalOperation]],
) -> None:
    """Ambiguous granular voimaantulo repeal must not hijack the parent section snapshot."""
    replay, _ = replay_2009_1672_finlex_oracle_with_lo_ops

    section = replay.replay_fold_state.find_section("8", "2")
    assert section is not None
    text = " ".join(irnode_to_text(section).split())

    assert "Öljyn kuljettaminen sisävesialueella" in text
    assert "Sisävesialueella liikennöivässä öljysäiliöaluksessa" in text
    assert "Muut haitallisten nestemäisten aineiden kuljetuksen todistuskirjat" not in text


@pytest.mark.slow
def test_replay_xml_2009_1672_sparse_chapter_replace_does_not_drop_section_5(
    replay_2009_1672_finlex_oracle_with_lo_ops: tuple[ReplayResult, list[LegalOperation]],
) -> None:
    replay, _ = replay_2009_1672_finlex_oracle_with_lo_ops
    section = replay.materialized_state.find_section("5", "1")
    assert section is not None


def test_replay_xml_2010_76_whole_chapter_replace_drops_omitted_section_3(
    replay_2010_76_finlex_oracle_with_lo_ops: tuple[ReplayResult, list[LegalOperation]],
) -> None:
    """Regression: a whole-chapter REPLACE must drop sections its payload omits.

    Chapter 7 of 2010/76 originally had sections 1-3. 2017/411 and later 2021/674
    each replace the whole chapter with a payload containing only sections 1 and 2.
    An earlier merge-style apply left the base section 3 orphaned, so it surfaced
    as an EXTRA chapter:7/section:3 against the Finlex oracle. The complete
    whole-chapter replacement payload is authoritative: section 3 must be retired,
    not snapshotted forward.
    """
    replay, lo_ops = replay_2010_76_finlex_oracle_with_lo_ops

    # The materialized product (what the oracle is compared against) must retire the
    # omitted section while keeping the sections the replacement payload contains.
    assert replay.materialized_state.find_section("3", "7") is None
    assert replay.materialized_state.find_section("1", "7") is not None
    assert replay.materialized_state.find_section("2", "7") is not None

    # The omitted section must be retired via a REPEAL on the timeline, not left as
    # a stale REPLACE snapshot carrying the old base text forward.
    section_3_path = (("chapter", "7"), ("section", "3"))
    section_3_ops = [op for op in lo_ops if tuple(op.target.path) == section_3_path]
    assert section_3_ops, "expected a timeline op for chapter:7/section:3"
    assert section_3_ops[-1].action is StructuralAction.REPEAL
    assert (
        section_3_ops[-1].witness_rule_id
        == FI_SOURCE_COMPLETE_CHAPTER_OMISSION_REPEAL_RULE_ID
    )
    chapter_7_replaces = [
        op
        for op in lo_ops
        if op.action is StructuralAction.REPLACE
        and tuple(op.target.path) == (("chapter", "7"),)
        and op.source is not None
        and op.source.statute_id == "2021/674"
    ]
    assert chapter_7_replaces
    assert chapter_7_replaces[-1].snapshot_ownership == "complete_subtree"


@pytest.mark.slow
def test_replay_xml_1940_378_chapter_range_replace_retires_omitted_sections() -> None:
    """Regression: a chapter-RANGE REPLACE must drop sections its payloads omit.

    1994/318 replaces ``4-7 luku`` (four whole-chapter REPLACE ops). The new
    chapter 6 contains only sections 58-60 and the new chapter 7 only the
    relocated voimaantulo section 61, but an earlier merge-style apply left the
    old chapter 6 (56,57,62,63,63a-c) and chapter 7 (64,66-72) sections orphaned.
    The complete whole-chapter replacement payloads are authoritative even though
    each one's section set is much smaller than the merge-polluted live tree, so
    the omitted old sections must be retired, not snapshotted forward.
    """
    replay = pinned_replay("1940/378", mode="official_consolidation", quiet=True)
    state = replay.materialized_state

    # New chapter 6 keeps exactly its authoritative section set.
    for keep in ("58", "59", "60"):
        assert state.find_node("section", keep, "chapter", "6") is not None, keep
    # Old chapter 6 sections the replacement payload omits are retired.
    for orphan in ("56", "57", "62", "63", "63a", "63b", "63c"):
        assert state.find_node("section", orphan, "chapter", "6") is None, orphan

    # The relocation 73 § -> 61 § must still place the voimaantulo section in
    # chapter 7, and the merge-polluted old chapter 7 sections are retired.
    assert state.find_node("section", "61", "chapter", "7") is not None
    for orphan in ("64", "66", "67", "68", "69", "70", "71", "72"):
        assert state.find_node("section", orphan, "chapter", "7") is None, orphan


@pytest.mark.slow
def test_replay_xml_1987_1250_chapter_9_replace_retires_orphans_keeps_chapter_2() -> None:
    """Regression: a complete chapter-9 REPLACE retires its omitted sections.

    2000/340 replaces the whole chapter 9 with a payload owning sections 1-7
    (2 a § is added later). An earlier merge-style apply left the old sections
    5a and 8-14 orphaned in chapter 9, where the authoritative payload set (7
    sections) is smaller than the merge-polluted live tree (15 sections). Those
    orphans must be retired. Chapter 2 — which legitimately carries its own
    sections 8 and 9 — must be left untouched: the orphan drop only retires
    sections present in the freshly-replaced chapter's live tree, never a sibling
    chapter's untouched sections.
    """
    replay = pinned_replay("1987/1250", mode="official_consolidation", quiet=True)
    state = replay.materialized_state

    for keep in ("1", "2", "2a", "3", "4", "6", "7"):
        assert state.find_node("section", keep, "chapter", "9") is not None, keep
    for orphan in ("5a", "8", "9", "10", "11", "12", "13", "14"):
        assert state.find_node("section", orphan, "chapter", "9") is None, orphan

    # The sibling chapter 2 keeps its own sections 8 and 9 (not collateral
    # damage from the chapter-9 orphan drop).
    assert state.find_node("section", "8", "chapter", "2") is not None
    assert state.find_node("section", "9", "chapter", "2") is not None


@pytest.mark.slow
def test_replay_xml_2009_1672_does_not_import_laivavarustelaki_section_13_11(
    replay_2009_1672_finlex_oracle_with_lo_ops: tuple[ReplayResult, list[LegalOperation]],
) -> None:
    replay, lo_ops = replay_2009_1672_finlex_oracle_with_lo_ops

    # The host statute cross-references laivavarustelaki; its §11 must never be
    # imported as a chapter 13 section of the host. The current Finlex
    # consolidation horizon has no chapter 13 / §11, so replay must surface none.
    assert replay.replay_fold_state.find_section("11", "13") is None
    assert replay.materialized_state.find_section("11", "13") is None

    # No amendment in the consolidation window may insert a chapter 13 / §11
    # lineage into the host statute (the cross-referenced foreign-act section).
    assert not any(
        op.action is StructuralAction.INSERT and op.target.path[:2] == (("chapter", "13"), ("section", "11"))
        for op in lo_ops
    )


def test_replay_xml_repealed_2009_375_sections_25_26_do_not_revive_live_text(
    replay_1999_488_legal_pit: ReplayResult,
) -> None:
    """Regression: repealed 25–26 must not revive stale permanent body text."""

    sec25 = replay_1999_488_legal_pit.materialized_state.find_section("25", "6")
    sec26 = replay_1999_488_legal_pit.materialized_state.find_section("26", "6")

    assert sec25 is None
    assert sec26 is None


@pytest.mark.slow
def test_replay_xml_1988_161_pseudo_chapter_marker_moves_section_55_to_7c() -> None:
    """Regression: 1996/473 restructures chapter 7 → 7a/7b/7c via pseudo-markers.

    §55 must be moved from chapter 7 to chapter 7c (not left in chapter 7 nor
    duplicated).  2008/732 later repeals chapter 7; if §55 stays in chapter 7
    it gets wiped and appears MISSING in the final replay.
    """
    replay = pinned_replay("1988/161", mode="legal_pit", quiet=True)

    # §55 must be in chapter 7c
    sec55_in_7c = replay.materialized_state.find_section("55", "7c")
    assert sec55_in_7c is not None, "§55 must be in chapter 7c after pseudo-chapter restructuring"

    # §55 must NOT remain in chapter 7 (it was moved away)
    sec55_in_7 = replay.materialized_state.find_section("55", "7")
    assert sec55_in_7 is None, "§55 must not remain in chapter 7 after move to 7c"


@pytest.mark.slow
def test_replay_xml_1988_161_keeps_letter_suffixes_with_pseudo_chapter_stems() -> None:
    """1996/473's exact pseudo-chapter body scope owns suffix sections too."""
    replay = replay_xml_for_test(
        "1988/161",
        mode="legal_pit",
        stop_before="2008/732",
        quiet=True,
        build_full_products=False,
    )
    state = replay.replay_fold_state

    for label in ("53a", "53b", "53d"):
        assert state.find_section(label, "7a") is not None
        assert state.find_section(label, "7") is None
    for label in ("54a", "54b", "54d", "54f"):
        assert state.find_section(label, "7b") is not None
        assert state.find_section(label, "7") is None


@pytest.mark.slow
def test_replay_xml_1988_161_applies_2020_same_destination_move_replace_to_10c() -> None:
    """2020/1039's typed 2a move rider must not block its full replacement."""
    replay = pinned_replay("1988/161", mode="legal_pit", quiet=True)
    section10c = replay.materialized_state.find_section("10c", "2a")
    assert section10c is not None
    text = " ".join(irnode_to_text(section10c).split())
    assert "0,01 millisievertiä vuodessa" in text
    assert all(
        finding.kind != "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
        for finding in replay.findings
    )


@pytest.mark.slow
def test_replay_xml_1988_161_unscoped_replaces_do_not_become_7c_inserts() -> None:
    """1996/473 bare REPLACE payloads after 7c must not be inserted into 7c."""

    replay = pinned_replay("1988/161", mode="legal_pit", quiet=True)

    for label in ("59", "62", "66", "72", "113", "125", "131", "133", "134", "135", "142", "145"):
        assert replay.materialized_state.find_section(label, "7c") is None


def test_replay_xml_2009_617_moves_sections_39_to_41_into_inserted_chapter_4a() -> None:
    """Regression: 2016/533 splits chapter 4 and moves §§39–41 under 4 a luku.

    Before the fix, replay inserted chapter 4a as an empty shell and left the
    existing section family under chapter 4 because the structural move bridge
    only trusted pseudo-chapter marker sections, not real inserted chapters.
    """
    replay = pinned_replay(
        "2009/617",
        stop_before="2017/816",
        mode="legal_pit",
        quiet=True,
    )

    materialized_bytes = _canonical_materialized_ir_bytes(
        replay.products.materialized_state.ir
    )
    assert len(materialized_bytes) == 128_930
    assert hashlib.sha256(materialized_bytes).hexdigest() == (
        "d49444b24206911c340c1e7b81f10f95cf1715ced5a736636379da75efcfcd58"
    )
    assert replay.timelines is not None
    timeline_bytes = _canonical_full_timeline_history_bytes(replay.timelines)
    assert len(timeline_bytes) == 698_675
    assert hashlib.sha256(timeline_bytes).hexdigest() == (
        "7c7cc09c5727a8f46a9fcd29141e4d32914e3174947f0474cdbc99e140b1b860"
    )

    expected_history_rows = {
        "chapter:4a/section:39": (
            LegalAddress(path=(("chapter", "4a"), ("section", "39"))),
            "uncov_chapter_migrated_section_snapshot_4a_39",
            "landed_recovery_timeline_op_41",
        ),
        "chapter:4a/section:40": (
            LegalAddress(path=(("chapter", "4a"), ("section", "40"))),
            "uncov_chapter_migrated_section_snapshot_4a_40",
            "landed_recovery_timeline_op_42",
        ),
        "chapter:4a/section:41": (
            LegalAddress(path=(("chapter", "4a"), ("section", "41"))),
            "uncov_chapter_migrated_section_snapshot_4a_41",
            "landed_recovery_timeline_op_43",
        ),
    }
    history_findings = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "TIME.FI_SNAPSHOT_OWNERSHIP_ASYMMETRY_MERGED"
    )
    assert len(history_findings) == 3
    findings_by_target = {
        cast(str, finding.detail["target"]): finding
        for finding in history_findings
    }
    assert set(findings_by_target) == set(expected_history_rows)
    for target, (
        address,
        retained_op_id,
        coalesced_op_id,
    ) in expected_history_rows.items():
        finding = findings_by_target[target]
        assert finding.source_statute == "2016/533"
        assert finding.detail["rule_id"] == (
            "fi.timeline_history.snapshot_ownership_asymmetry_merge.v1"
        )
        assert finding.detail["input_emission_count"] == 2
        assert finding.detail["retained_version_count"] == 1
        assert finding.detail["coalesced_duplicate_count"] == 1
        assert finding.detail["snapshot_ownership_asymmetry"] == (
            "unresolved",
            "complete_subtree",
        )
        assert finding.detail["retained_snapshot_ownership"] == (
            "complete_subtree"
        )
        assert finding.detail["contract_status"] == (
            "process_local_pending_owner_freeze_ratification"
        )
        assert finding.detail["replay_authorized"] is False
        emissions = {
            cast(str, emission["disposition"]): emission
            for emission in _finding_emissions(finding)
        }
        assert set(emissions) == {"retained", "coalesced"}
        retained = emissions["retained"]
        coalesced = emissions["coalesced"]
        assert retained["recognizer_rule_id"] == (
            "fi.recovery.uncovered_chapter_migrated_section_snapshot"
        )
        assert retained["snapshot_ownership"] == "complete_subtree"
        assert coalesced["recognizer_rule_id"] == (
            "section_insert_chapter_merge_absorb"
        )
        assert coalesced["snapshot_ownership"] == "unresolved"
        assert retained["effect_id"] == coalesced["effect_id"]
        retained_operation = _finding_operation(retained)
        coalesced_operation = _finding_operation(coalesced)
        assert retained_operation["op_id"] == retained_op_id
        assert retained_operation["sequence"] == 0
        assert coalesced_operation["op_id"] == coalesced_op_id
        assert retained_operation["source"] == coalesced_operation["source"]

        source_versions = tuple(
            version
            for version in replay.timelines[address].versions
            if version.source is not None
            and version.source.statute_id == "2016/533"
            and version.replay_origin is not None
            and version.replay_origin.action is StructuralAction.REPLACE
        )
        assert len(source_versions) == 1
        version = source_versions[0]
        assert version.replay_origin is not None
        assert version.replay_origin.op_id == retained_op_id
        assert version.operation_sequence == 0
        assert version.snapshot_ownership == "complete_subtree"
        assert select_active_version(
            replay.timelines[address],
            version.effective,
        ) is version

    for label in ("39", "40", "41"):
        sec_in_4a = replay.materialized_state.find_section(label, "4a")
        assert sec_in_4a is not None, f"§{label} must be moved into chapter 4a after 2016/533"

        sec_in_4 = replay.materialized_state.find_section(label, "4")
        assert sec_in_4 is None, f"§{label} must not remain in chapter 4 after move to 4a"


def test_replay_xml_1868_31_coalesces_section_and_complete_snapshot_history() -> None:
    replay = pinned_replay("1868/31-000", mode="official_consolidation", quiet=True)
    materialized_bytes = _canonical_materialized_ir_bytes(
        replay.products.materialized_state.ir
    )
    assert hashlib.sha256(materialized_bytes).hexdigest() == (
        "12a0875421694e48c704ce5e440ae29318f5d605b965b2abc3368cb5acb25740"
    )

    history_findings = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "TIME.FI_SNAPSHOT_OWNERSHIP_ASYMMETRY_MERGED"
        and finding.source_statute == "1991/759"
        and finding.detail.get("target") == "chapter:4/section:46"
    )
    assert len(history_findings) == 1
    finding = history_findings[0]
    assert finding.detail["retained_recognizer_rule_id"] == (
        "fi.recovery.uncovered_chapter_migrated_section_snapshot"
    )
    assert finding.detail["coalesced_recognizer_rule_id"] == "fi.section_ref"
    emissions = {
        cast(str, emission["disposition"]): emission
        for emission in _finding_emissions(finding)
    }
    assert _finding_operation(emissions["retained"])["op_id"] == (
        "uncov_chapter_migrated_section_snapshot_4_46"
    )
    assert _finding_operation(emissions["coalesced"])["op_id"] == (
        "landed_exact_timeline_op_9"
    )

    assert replay.timelines is not None
    address = LegalAddress(path=(("chapter", "4"), ("section", "46")))
    source_versions = tuple(
        version
        for version in replay.timelines[address].versions
        if version.source is not None
        and version.source.statute_id == "1991/759"
        and version.replay_origin is not None
        and version.replay_origin.action is StructuralAction.REPLACE
    )
    assert len(source_versions) == 1
    assert source_versions[0].replay_origin is not None
    assert source_versions[0].replay_origin.op_id == (
        "uncov_chapter_migrated_section_snapshot_4_46"
    )
    assert source_versions[0].snapshot_ownership == "complete_subtree"


def test_replay_xml_2013_588_coalesces_section_repeal_and_insert_scaffold_history() -> None:
    replay = pinned_replay("2013/588", mode="official_consolidation", quiet=True)
    materialized_bytes = _canonical_materialized_ir_bytes(
        replay.products.materialized_state.ir
    )
    assert hashlib.sha256(materialized_bytes).hexdigest() == (
        "05650e176bfaa1d7645648399b45672424483a1b3ea2baef85c2b7a873c6946f"
    )

    repeal_findings = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "TIME.FI_RECOGNIZER_EFFECT_HISTORY_COALESCED"
        and finding.source_statute == "2025/133"
        and finding.detail.get("target") == "part:2/chapter:4/section:29a"
    )
    scaffold_findings = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "TIME.FI_SOURCE_COMPLETE_SCAFFOLD_HISTORY_MERGED"
        and finding.source_statute == "2019/108"
        and finding.detail.get("target") == "part:4/chapter:11a"
    )
    assert len(repeal_findings) == 1
    assert len(scaffold_findings) == 1
    repeal_finding = repeal_findings[0]
    scaffold_finding = scaffold_findings[0]
    assert repeal_finding.detail["retained_recognizer_rule_id"] == "fi.section_ref"
    assert scaffold_finding.detail["snapshot_ownership_relation"] == (
        "unresolved",
        "complete_subtree",
    )
    assert scaffold_finding.detail["retained_snapshot_ownership"] == (
        "complete_subtree"
    )
    scaffold_emissions = {
        cast(str, emission["disposition"]): emission
        for emission in _finding_emissions(scaffold_finding)
    }
    assert _finding_operation(scaffold_emissions["retained"])["op_id"] == (
        "source_complete_chapter_insert_base_merge_timeline_op_12"
    )
    assert _finding_operation(scaffold_emissions["coalesced"])["op_id"] == (
        "uncov_chapter_create_root_11a"
    )

    assert replay.timelines is not None
    chapter_address = LegalAddress(
        path=(("part", "4"), ("chapter", "11a"))
    )
    source_versions = tuple(
        version
        for version in replay.timelines[chapter_address].versions
        if version.source is not None
        and version.source.statute_id == "2019/108"
        and version.replay_origin is not None
        and version.replay_origin.action is StructuralAction.INSERT
    )
    assert len(source_versions) == 1
    assert source_versions[0].replay_origin is not None
    assert source_versions[0].replay_origin.op_id == (
        "source_complete_chapter_insert_base_merge_timeline_op_12"
    )
    assert source_versions[0].snapshot_ownership == "complete_subtree"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _FiHistoryMigrationProductPin:
    """One canonical migrated product shared by exact manifest subjects."""

    parent_statute_id: str
    subject_count: int
    materialized_len: int
    materialized_sha256: str
    timeline_history_len: int
    timeline_history_sha256: str


_FI_HISTORY_COMPATIBILITY_MANIFEST_NAME = (
    "finland_timeline_history_migration"
)
_FI_HISTORY_EXACT_LANE_OWNER = (
    "lawvm.finland.replay_history_emission::emit_landed_exact_timeline_ops"
)
_FI_HISTORY_RECOVERY_LANE_OWNER = (
    "lawvm.finland.replay_history_emission::emit_landed_recovery_timeline_ops"
)
_FI_HISTORY_LANE_OWNER_BY_RULE = {
    "fi.repeal_vts_voimaantulo": _FI_HISTORY_EXACT_LANE_OWNER,
    "fi.section_ref": _FI_HISTORY_EXACT_LANE_OWNER,
    (
        "fi.timeline.source_complete_chapter_insert_occupied_replacement.v1"
    ): _FI_HISTORY_EXACT_LANE_OWNER,
    (
        "fi.timeline.source_complete_chapter_insert_base_merge.v1"
    ): _FI_HISTORY_EXACT_LANE_OWNER,
    "fi.recovery.uncovered_kumotaan": _FI_HISTORY_RECOVERY_LANE_OWNER,
    "section_insert_chapter_merge_absorb": _FI_HISTORY_RECOVERY_LANE_OWNER,
    (
        "fi.recovery.uncovered_chapter_migrated_section_snapshot"
    ): _FI_HISTORY_RECOVERY_LANE_OWNER,
    "fi.recovery.uncovered_chapter_scaffold": _FI_HISTORY_RECOVERY_LANE_OWNER,
}
_FI_HISTORY_COALESCENCE_FINDING_KINDS = frozenset(
    {
        FI_TIMELINE_HISTORY_RECOGNIZER_EFFECT_COALESCENCE_FINDING_KIND,
        FI_TIMELINE_HISTORY_SNAPSHOT_OWNERSHIP_ASYMMETRY_FINDING_KIND,
        FI_TIMELINE_HISTORY_SOURCE_COMPLETE_SCAFFOLD_MERGE_FINDING_KIND,
    }
)


def _fi_history_compatibility_subject(
    *,
    parent_statute_id: str,
    amendment_id: str,
    action: str,
    target: str,
) -> str:
    return (
        f"parent={parent_statute_id};amendment={amendment_id};"
        f"action={action};target={target}"
    )


def _fi_history_compatibility_lane(rule_id: str) -> CompatibilityLane:
    assert type(rule_id) is str
    return CompatibilityLane(
        owner_symbol=_FI_HISTORY_LANE_OWNER_BY_RULE[rule_id],
        lane_id=f"recognizer:{rule_id}",
    )


def _fi_history_compatibility_manifest_entry(
    subject: FinlandTimelineHistoryMigrationSubject,
) -> CompatibilityManifestEntry:
    return CompatibilityManifestEntry(
        manifest_name=_FI_HISTORY_COMPATIBILITY_MANIFEST_NAME,
        subject=_fi_history_compatibility_subject(
            parent_statute_id=subject.parent_statute_id,
            amendment_id=subject.amendment_id,
            action=subject.action.value,
            target=legal_address_identity_token(subject.target),
        ),
        retained_lane=_fi_history_compatibility_lane(
            subject.retained_recognizer_rule_id
        ),
        coalesced_lane=_fi_history_compatibility_lane(
            subject.coalesced_recognizer_rule_id
        ),
    )


def _fi_history_compatibility_reachability_witness(
    finding: Finding,
) -> CompatibilityManifestReachabilityWitness:
    assert finding.kind in _FI_HISTORY_COALESCENCE_FINDING_KINDS
    detail = finding.detail
    emissions = _finding_emissions(finding)
    assert len(emissions) == 2
    retained_emissions = tuple(
        emission
        for emission in emissions
        if emission["disposition"] == "retained"
    )
    coalesced_emissions = tuple(
        emission
        for emission in emissions
        if emission["disposition"] == "coalesced"
    )
    assert len(retained_emissions) == 1
    assert len(coalesced_emissions) == 1
    retained_emission = retained_emissions[0]
    coalesced_emission = coalesced_emissions[0]
    retained_rule = retained_emission["recognizer_rule_id"]
    coalesced_rule = coalesced_emission["recognizer_rule_id"]
    retained_operation = retained_emission["operation"]
    assert type(retained_rule) is str
    assert type(coalesced_rule) is str
    assert isinstance(retained_operation, Mapping)
    action = retained_operation["action"]
    parent_statute_id = detail["parent_statute_id"]
    target = detail["target"]
    assert type(action) is str
    assert type(parent_statute_id) is str
    assert type(target) is str
    assert type(finding.source_statute) is str
    assert detail["retained_recognizer_rule_id"] == retained_rule
    assert detail["coalesced_recognizer_rule_id"] == coalesced_rule
    return CompatibilityManifestReachabilityWitness(
        manifest_name=_FI_HISTORY_COMPATIBILITY_MANIFEST_NAME,
        subject=_fi_history_compatibility_subject(
            parent_statute_id=parent_statute_id,
            amendment_id=finding.source_statute,
            action=action,
            target=target,
        ),
        retained_lane=_fi_history_compatibility_lane(retained_rule),
        coalesced_lane=_fi_history_compatibility_lane(coalesced_rule),
        production_path="lawvm.finland.replay_entrypoint::replay_xml",
    )


_FI_HISTORY_MIGRATION_PRODUCT_PINS = (
    _FiHistoryMigrationProductPin(
        parent_statute_id="1868/31-000",
        subject_count=1,
        materialized_len=123_080,
        materialized_sha256=(
            "12a0875421694e48c704ce5e440ae29318f5d605b965b2abc3368cb5acb25740"
        ),
        timeline_history_len=588_051,
        timeline_history_sha256=(
            "5c08814492d72a81a5385b57b586612dee5f86708a69facd3aa1eb5b4b7f51c7"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="1959/266",
        subject_count=1,
        materialized_len=226_906,
        materialized_sha256=(
            "8a3259be57aca4105f6a4bb961a7aad6f0191866f8db0f7f799036814b4629c9"
        ),
        timeline_history_len=2_733_117,
        timeline_history_sha256=(
            "7203cfacd168b084de708e034fd63d2bf63f7e184962df0a8d1913c67a666f93"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="1963/473",
        subject_count=1,
        materialized_len=70_228,
        materialized_sha256=(
            "0df1c9c2624df9e36eb231bbe6b3d8d0bf17b0c0237d85cfba79240774f4957c"
        ),
        timeline_history_len=800_505,
        timeline_history_sha256=(
            "2813569ac8b32978890cd24717d415a603891079d9fe745c00e4c08163362026"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="1965/219",
        subject_count=1,
        materialized_len=18_335,
        materialized_sha256=(
            "94631e649eb582b8e841c2b2afb8fb2a8000640070607e2cad39ac3cb1d92dac"
        ),
        timeline_history_len=132_629,
        timeline_history_sha256=(
            "79208f47876bee45b94bc8563c7a3d839cf3cbbc811a5b84f3128b18f70998f7"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="1973/131",
        subject_count=2,
        materialized_len=60_330,
        materialized_sha256=(
            "b5d072dfd2ba567eb945e31bbc8cf25c2319b8e2292479f277195b1f1d8e2745"
        ),
        timeline_history_len=287_568,
        timeline_history_sha256=(
            "1cc2dcf236f4140b330edf6ecfce3e1ba5a6bf503cd8b542ba4f4176255c6b2a"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="1982/710",
        subject_count=4,
        materialized_len=80_174,
        materialized_sha256=(
            "779563ddeb2db0ae73df5112e4278dffae6ff735dfedaa411ea511c15074f040"
        ),
        timeline_history_len=759_126,
        timeline_history_sha256=(
            "c1299de5d0c7d054fa8144d32a010b33c98e3230f4731b1bdabac4fbc7426107"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="1990/1116",
        subject_count=3,
        materialized_len=109_004,
        materialized_sha256=(
            "161aaf50c1a952fd35e066a0744d34a00136e1e56a51f992e553b49c5207cbd3"
        ),
        timeline_history_len=679_033,
        timeline_history_sha256=(
            "36cc8f9be93e68f2dfe84d2a6a9f6df4330aa58821c518ef5e757449bc8eafa8"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="1992/1257",
        subject_count=1,
        materialized_len=202_506,
        materialized_sha256=(
            "ab019b95d5130c02ec7114815f3c8119ee76407b9ac42d9c19747ec422a70016"
        ),
        timeline_history_len=2_390_280,
        timeline_history_sha256=(
            "d861726cac60d29fc560dcddfadff744fad7c92af35dde37c0e308e3ddc03bb4"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="1992/1535",
        subject_count=2,
        materialized_len=373_433,
        materialized_sha256=(
            "97b826fec8f94c3b0577c21f34a3a7fa9d6bbc0ec7d8e943cc555bf6e731e397"
        ),
        timeline_history_len=2_594_033,
        timeline_history_sha256=(
            "6376e586d9dc24c46bb4db0d6dbfb303a692cfe69f7fb06ba410ec5eb71d1ad0"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="1993/1501",
        subject_count=7,
        materialized_len=669_051,
        materialized_sha256=(
            "84cad7e976a39176c984ea7418bc1b15836bbfa0fa0c34de398d1bf54e4f9646"
        ),
        timeline_history_len=10_225_605,
        timeline_history_sha256=(
            "5f6c54615e4e6cbb5517d72c24c66faf2cd21c8cc66db9c9de9754f8cedcddb0"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="1995/1558",
        subject_count=1,
        materialized_len=270_771,
        materialized_sha256=(
            "ab735cf9438884633b34f39edc1bd40cdffca3069c37d5816b9fa63d8ca42006"
        ),
        timeline_history_len=2_640_622,
        timeline_history_sha256=(
            "e54c03e361860522fc0307d98bb1fd27386f8637cb515ef4b0c853650d4bd7db"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="1995/398",
        subject_count=1,
        materialized_len=166_706,
        materialized_sha256=(
            "2d384f718c67aa697d7120c964081a0ba172dbc8abca675fa677338a7a2e052c"
        ),
        timeline_history_len=2_814_561,
        timeline_history_sha256=(
            "ec3356794c7f40580aa3eae04cc2c0f43f8a48a09e3b1d34a685dab788c52b94"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="1996/247",
        subject_count=3,
        materialized_len=131_240,
        materialized_sha256=(
            "b6213a2cd86ddbe06255b4ed67266d08260fdfa767f09c664cd9d08a977e0e06"
        ),
        timeline_history_len=723_293,
        timeline_history_sha256=(
            "bcda61931415c176b6df6471603351bdffd6a80c97adc7762e58b841e4fe4189"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="2000/812",
        subject_count=1,
        materialized_len=51_405,
        materialized_sha256=(
            "6f5916a309ae6a369b328d48b21caa8796e0649bcc0b70ad63ba283e9fbb8c6d"
        ),
        timeline_history_len=185_819,
        timeline_history_sha256=(
            "56b4fb6ad1b733b42c9e531baa91c3080befbcc6b8fef118a4d91d58aca4a018"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="2007/159",
        subject_count=1,
        materialized_len=103_354,
        materialized_sha256=(
            "85ed874554330b44f5de66caa86d2e246255069fdeda7f52226ecd2fde91892a"
        ),
        timeline_history_len=366_923,
        timeline_history_sha256=(
            "d20b493a61428c58de821a9bc993908c9dcc3cc916cd55dc25d085fb07fe66bf"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="2007/556",
        subject_count=1,
        materialized_len=95_596,
        materialized_sha256=(
            "9a8708142524e7fe0912dec5990f8f38ad408f839f5edca8973e4b33c756454b"
        ),
        timeline_history_len=331_107,
        timeline_history_sha256=(
            "b4ba4c507f6bacbcd06ea4efb2f84982c4190836f023cdae49e56c91c95cb2c3"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="2009/617",
        subject_count=3,
        materialized_len=137_616,
        materialized_sha256=(
            "72afbc0cf43cf3fd3c24d21d57a586a75dd91a12ddb21fc34d379a11df57e387"
        ),
        timeline_history_len=1_095_959,
        timeline_history_sha256=(
            "67d3c04bf95d5fbb155842fb9f69ca7cbb8c8c31f2575e84bf6433bd5a371d9b"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="2011/304",
        subject_count=2,
        materialized_len=324_134,
        materialized_sha256=(
            "da7742cbe8f90f26d6549a27f3639c8c1869154a1a238ad823a6376e08b6bad7"
        ),
        timeline_history_len=1_094_649,
        timeline_history_sha256=(
            "e1f5d1e87e8dfec909c6206c1244f358a90e12288ff4bde33b10990ae98554e4"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="2013/588",
        subject_count=2,
        materialized_len=405_962,
        materialized_sha256=(
            "05650e176bfaa1d7645648399b45672424483a1b3ea2baef85c2b7a873c6946f"
        ),
        timeline_history_len=1_363_447,
        timeline_history_sha256=(
            "450d4d4382d6071a86f8744d9df41159866e0f2f2be6f95ff42bfdfd906b618b"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="2014/1174",
        subject_count=1,
        materialized_len=117_621,
        materialized_sha256=(
            "09ad206318bf699c02fb80fa14defc7c9b22fa422ce5e142524ba181e63f6dd9"
        ),
        timeline_history_len=363_238,
        timeline_history_sha256=(
            "de321dddf453b1cb23430dbfda90fdd184d361dd295323de4abf42bdf811c168"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="2014/917",
        subject_count=1,
        materialized_len=1_054_001,
        materialized_sha256=(
            "12b9143e9c55b09cc0f547ffcc4e1d26eb5c4d71fc19ea9d69f0ca354c581503"
        ),
        timeline_history_len=9_990_667,
        timeline_history_sha256=(
            "4f65829d42eae1b973c409257edd07cf1e90f2834353dab930acfb668b99886e"
        ),
    ),
    _FiHistoryMigrationProductPin(
        parent_statute_id="2015/410",
        subject_count=1,
        materialized_len=314_828,
        materialized_sha256=(
            "710dd448b84792a9a83c9e26ade71844afdb1b27b4e9e3fe7998b34df67f0924"
        ),
        timeline_history_len=672_921,
        timeline_history_sha256=(
            "42954c1fae153736210b33cd09e67ee12c3b8161af4d8a2be50900d297c3e455"
        ),
    ),
)


def _fi_history_migration_subject_finding_matches(
    finding: Finding,
    subject: FinlandTimelineHistoryMigrationSubject,
) -> bool:
    return (
        finding.source_statute == subject.amendment_id
        and finding.detail.get("parent_statute_id") == subject.parent_statute_id
        and finding.detail.get("target")
        == legal_address_identity_token(subject.target)
        and finding.detail.get("retained_recognizer_rule_id")
        == subject.retained_recognizer_rule_id
        and finding.detail.get("coalesced_recognizer_rule_id")
        == subject.coalesced_recognizer_rule_id
    )


# The product pins below commit byte digests produced under one fixed
# commencement reference date. Live-clock oracle selection lets a
# future-dated consolidated artifact flip from rejected to accepted at a
# calendar rollover (2013/588 flipped at 2026-09-01), moving these digests
# with no code or data change. The pinned date is the reference date the
# pins were generated under; regenerate both together.
_FI_HISTORY_MIGRATION_PIN_AS_OF = dt.date(2026, 8, 31)


@pytest.fixture
def fi_history_migration_pinned_as_of() -> Any:
    previous = pin_selection_as_of(_FI_HISTORY_MIGRATION_PIN_AS_OF)
    try:
        yield
    finally:
        pin_selection_as_of(previous)


def test_fi_history_migration_all_41_subject_products_are_digest_pinned(
    fi_history_migration_pinned_as_of: None,
) -> None:
    """Pin all products and prove every manifest lane pair remains reachable."""

    manifest = finland_timeline_history_migration_manifest()
    subjects = (
        manifest.repeal_subjects
        | manifest.snapshot_subjects
        | manifest.source_complete_scaffold_subjects
    )
    pins_by_parent = {
        pin.parent_statute_id: pin
        for pin in _FI_HISTORY_MIGRATION_PRODUCT_PINS
    }
    assert len(subjects) == 41
    assert sum(pin.subject_count for pin in pins_by_parent.values()) == 41
    assert set(pins_by_parent) == {
        subject.parent_statute_id for subject in subjects
    }
    assert len(set(pins_by_parent) - {"1982/710", "2009/617"}) == 20

    observed_materialized_digest_by_subject: dict[
        FinlandTimelineHistoryMigrationSubject, str
    ] = {}
    reachability_witnesses: list[
        CompatibilityManifestReachabilityWitness
    ] = []
    for parent_statute_id, pin in pins_by_parent.items():
        legal_operations: list[LegalOperation] = []
        parent_subjects = tuple(
            subject
            for subject in subjects
            if subject.parent_statute_id == parent_statute_id
        )
        assert len(parent_subjects) == pin.subject_count
        replay = replay_xml_for_test(
            parent_statute_id,
            mode="official_consolidation",
            quiet=True,
            oracle_selector=ConsolidatedArtifactSelector.bench_comparable(),
            lo_ops_out=legal_operations,
        )
        identity_population = project_operation_identity_population(
            tuple(legal_operations)
        )
        assert all(row.identity.effect_id for row in identity_population.rows)
        materialized_bytes = _canonical_materialized_ir_bytes(
            replay.products.materialized_state.ir
        )
        materialized_digest = hashlib.sha256(materialized_bytes).hexdigest()
        assert len(materialized_bytes) == pin.materialized_len
        assert materialized_digest == pin.materialized_sha256
        assert replay.timelines is not None
        timeline_history_bytes = _canonical_full_timeline_history_bytes(
            replay.timelines
        )
        assert len(timeline_history_bytes) == pin.timeline_history_len
        assert hashlib.sha256(timeline_history_bytes).hexdigest() == (
            pin.timeline_history_sha256
        )
        reachability_witnesses.extend(
            _fi_history_compatibility_reachability_witness(finding)
            for finding in replay.findings
            if finding.kind in _FI_HISTORY_COALESCENCE_FINDING_KINDS
        )
        for subject in parent_subjects:
            matching_findings = tuple(
                finding
                for finding in replay.findings
                if _fi_history_migration_subject_finding_matches(
                    finding,
                    subject,
                )
            )
            assert len(matching_findings) == 1
            observed_materialized_digest_by_subject[subject] = (
                materialized_digest
            )

    manifest_entries = tuple(
        _fi_history_compatibility_manifest_entry(subject)
        for subject in subjects
    )
    reachability_report = require_compatibility_manifest_reachability(
        manifest_entries,
        tuple(reachability_witnesses),
    )
    assert reachability_report.is_complete
    assert len(manifest_entries) == 41
    assert len(reachability_witnesses) == 41
    assert set(observed_materialized_digest_by_subject) == subjects
    assert all(
        observed_materialized_digest_by_subject[subject]
        == pins_by_parent[subject.parent_statute_id].materialized_sha256
        for subject in subjects
    )


@pytest.mark.slow
def test_replay_xml_2002_1090_relocates_sections_into_sibling_chapters_5a_5b() -> None:
    """Regression: 2009/226 splits chapter 5 into 5a/5b and moves §§41–50 in.

    The amendment inserts new chapter headings before §41 and §47, relocating
    §§41–46 under 5 a luku and §§47–50 under 5 b luku. Replay emits the move as
    an explicit repeal-at-source + insert-at-destination pair, plus a ``move``
    migration event for lineage. Before the fix, the migration event rekeyed the
    old-address timeline (tombstone included) onto the destination, leaving the
    old chapter slot untombstoned so the base content survived as orphan copies
    of §§41–50 under chapter 5.

    §44a additionally exercises the absent-from-base path: it was inserted into
    chapter 5 by an earlier amendment (2006/362), so the move-source tombstone
    must be synthesised at the live source chapter address, not the base tree.
    """
    replay = replay_xml_for_test("2002/1090", mode="official_consolidation", quiet=True)

    relocations = {
        "41": "5a",
        "42": "5a",
        "43": "5a",
        "44": "5a",
        "44a": "5a",
        "45": "5a",
        "46": "5a",
        "47": "5b",
        "48": "5b",
        "49": "5b",
        "50": "5b",
    }
    for label, new_chapter in relocations.items():
        assert replay.materialized_state.find_section(label, new_chapter) is not None, (
            f"§{label} must be relocated into chapter {new_chapter}"
        )
        assert replay.materialized_state.find_section(label, "5") is None, (
            f"§{label} must not remain in chapter 5 after relocation (orphan)"
        )


def test_replay_xml_1977_603_top_level_pseudo_chapter_marker_inserts_sections(
    replay_1977_603_finlex_oracle: ReplayResult,
) -> None:
    """Regression: 1996/476 introduces §72a/§72b/§72c under a top-level pseudo-chapter-marker
    '8 a luku' (not inside a <chapter> element).

    The uncovered-body recovery primary coverage path was comparing CoverageUnit.kind (str)
    to IRNodeKind.SECTION (enum) with `is not`, which always evaluated True and skipped
    all sections in the supplemental_candidates loop.  The fix changes to `!= "section"`.
    """
    replay = replay_1977_603_finlex_oracle

    # All three sections must be present after the fix
    sec72a = replay.materialized_state.find_section("72a")
    assert sec72a is not None, "§72a must be inserted by 1996/476 (uncovered recovery fix)"
    sec72b = replay.materialized_state.find_section("72b")
    assert sec72b is not None, "§72b must be inserted by 1996/476"
    sec72c = replay.materialized_state.find_section("72c")
    assert sec72c is not None, "§72c must be inserted by 1996/476"


def test_replay_xml_1977_603_realizes_section_72c_only_under_chapter_8a(
    replay_1977_603_finlex_oracle: ReplayResult,
) -> None:
    """Later chapter 8a realization must not leave a standalone §72c timeline bucket."""
    replay = replay_1977_603_finlex_oracle

    assert replay.products is not None
    products = replay.products
    assert products.timelines is not None
    timeline_keys = {str(address) for address in products.timelines}
    assert "chapter:8a/section:72c" in timeline_keys
    assert "section:72c" not in timeline_keys

    chapter_8a = replay.materialized_state.find_chapter("8a")
    assert chapter_8a is not None
    chapter_section_labels = [child.label for child in chapter_8a.children if child.kind == IRNodeKind.SECTION]
    assert chapter_section_labels == ["72a", "72b", "72c", "72d"]

    root_section_labels = [
        child.label for child in replay.materialized_state.ir.children if child.kind == IRNodeKind.SECTION
    ]
    assert "72c" not in root_section_labels


@pytest.mark.slow
def test_replay_xml_1958_370_retargets_143b_away_from_stale_chapter_scope() -> None:
    """A stale carried scope must not promote its payload into root PIT timelines.

    1995/1062 says "2 a luvun otsikko, 17 § ja 143 b §:n 1 momentti";
    §143b actually lives under part 4 / chapter 17 in the replay fold. The
    frontend must retarget the stale carried 2a scope to the unique live
    section, not create a root ``section:143b`` timeline bucket.
    """
    failed: list[FailedOp] = []
    replay = replay_xml_for_test(
        "1958/370",
        mode="official_consolidation",
        quiet=True,
        failed_ops_out=failed,
    )

    assert not any(
        op.amendment_id == "1995/1062" and op.reason_code == "section_not_found" and op.target_section == "143b"
        for op in failed
    )

    assert replay.timelines is not None
    timeline_keys = {str(address) for address in replay.timelines}
    assert "part:4/chapter:17/section:143b" in timeline_keys
    assert "part:4/chapter:17/section:143b/subsection:1" in timeline_keys
    assert "section:143b" not in timeline_keys
    assert "section:143b/subsection:1" not in timeline_keys

    root_section_labels = [
        child.label for child in replay.materialized_state.ir.children if child.kind == IRNodeKind.SECTION
    ]
    assert "143b" not in root_section_labels


def test_replay_xml_1996_1260_orphaned_uusi_multi_target_lisataan() -> None:
    """Regression: 2022/958 lisätään clause with three targets where the first
    sub-target qualifier ('c alakohta') is removed by annotate_qualifiers,
    leaving an orphaned UUSI token immediately before the COMMA separator.

    Surface parse continuation loop was treating UUSI as a failed parse and
    breaking out of the loop instead of skipping the orphaned marker and
    continuing to the next COMMA-separated target (§8b INSERT via DOC:ILL
    Pattern C) and the §20b momentti 2 INSERT after it.
    """
    lo_ops: list[LegalOperation] = []
    replay = pinned_replay(
        "1996/1260",
        mode="official_consolidation",
        quiet=True,
        lo_ops_out=lo_ops,
    )

    sec8b = replay.materialized_state.find_section("8b")
    assert sec8b is not None, "§8b must be inserted by 2022/958 (orphaned UUSI fix)"

    sec20b = replay.materialized_state.find_section("20b")
    assert sec20b is not None, "§20b must exist"
    from lawvm.core.ir import IRNodeKind

    subs_20b = [c for c in sec20b.children if c.kind == IRNodeKind.SUBSECTION]
    assert any(s.label == "2" for s in subs_20b), "§20b must have momentti 2 inserted by 2022/958"
    reinsert = tuple(
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2022/958"
        and op.target == LegalAddress(path=(("section", "8b"),))
    )
    assert len(reinsert) == 1
    assert "fi.section_insert.permanent_reinsert_tombstone.v1" in reinsert[0].provenance_tags


def test_replay_xml_repealed_2007_435_sections_do_not_revive_live_text() -> None:
    """Whole-section kumotaan repeals must not revive base text in official_consolidation."""
    replay = pinned_replay("1995/355", mode="official_consolidation", quiet=True)

    assert replay.replay_fold_state.find_section("8a", "3") is not None
    assert replay.materialized_state.find_section("5", "2") is None
    assert replay.materialized_state.find_section("7", "2") is None
    assert replay.materialized_state.find_section("8a", "3") is None


def test_replay_xml_repealed_2006_764_sections_do_not_revive_live_text() -> None:
    """Zero-day repeal placeholders must not surface stale sections after PIT selection."""
    replay = pinned_replay("2003/343", mode="official_consolidation", quiet=True)

    assert replay.materialized_state.find_section("32", "5") is None
    assert replay.materialized_state.find_section("35", "5") is None
    assert replay.materialized_state.find_section("40", "5") is None


def test_replay_xml_repealed_2003_750_sections_are_same_day_tombstone_shells() -> None:
    """Same-day 2003/750 repeals must not keep the pre-repeal 1998 bodies.

    Official fin@20030750 still carries §§16–19 as kumottu shells on the
    2003-09-01 repeal day.  PIT must select those tombstones, not the live
    1998 text, and must not drop the shell addresses.
    """
    lo_ops: list[LegalOperation] = []
    replay = pinned_replay(
        "1998/461",
        mode="official_consolidation",
        quiet=True,
        lo_ops_out=lo_ops,
    )

    assert replay.materialization_spec is not None
    assert replay.materialization_spec.as_of == "2003-09-01"
    assert replay.materialized_state.find_section("15") is not None
    assert replay.materialized_state.find_section("20") is not None
    live_markers = {
        "16": "Tukisopimus",
        "17": "tutkimus- ja kehitystyön tulosten",
        "18": "sopimuksen purkamise",
        "19": "tuen avulla hankittujen",
    }
    for label, live_marker in live_markers.items():
        section = replay.materialized_state.find_section(label)
        assert section is not None, label
        assert section.attrs.get("lawvm_repeal_placeholder") == "1"
        text = " ".join(irnode_to_text(section).split())
        assert live_marker not in text
    repeals = [
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2003/750"
        and op.action is StructuralAction.REPEAL
        and op.target.path
        and op.target.path[-1][0] == "section"
        and op.target.path[-1][1] in live_markers
    ]
    assert {op.target.path[-1][1] for op in repeals} == set(live_markers)


def test_replay_xml_repealed_1974_258_section_15_stays_absent() -> None:
    """A whole-section repeal with a johto commencement date must reach timelines."""
    replay = pinned_replay("1974/258", mode="official_consolidation", quiet=True)

    assert replay.materialized_state.find_section("15") is None
    authority_findings = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "TIME.TYPED_EFFECTIVE_DATE_AUTHORITY"
        and finding.source_statute == "1976/668"
    )
    assert len(authority_findings) == 1
    assert authority_findings[0].detail["rule_id"] == (
        "fi_statute_text_wrapper_fixed_entry_into_force_v1"
    )
    assert "unique-law-wide-fixed-date" in str(
        authority_findings[0].detail["source_locator"]
    )
    assert not any(
        finding.kind == "TIME.AMENDMENT_EFFECTIVE_DATE_UNRESOLVED"
        and finding.source_statute == "1976/668"
        for finding in replay.findings
    )


def test_replay_xml_1994_1511_uses_embedded_1995_commencement_authority() -> None:
    replay = replay_xml_for_test("1994/1511", mode="official_consolidation", quiet=True)

    authority_findings = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "TIME.TYPED_EFFECTIVE_DATE_AUTHORITY"
        and finding.source_statute == "1995/1786"
    )
    assert len(authority_findings) == 1
    assert authority_findings[0].detail["rule_id"] == (
        "fi_enacting_clause_embedded_fixed_date_v1"
    )
    assert authority_findings[0].detail["effective_date"] == "1996-01-01"
    assert not any(
        finding.kind == "TIME.AMENDMENT_EFFECTIVE_DATE_UNRESOLVED"
        and finding.source_statute == "1995/1786"
        for finding in replay.findings
    )


def test_replay_xml_1901_15_applies_1987_411_source_vts_side_repeal() -> None:
    """A source-VTS side repeal must not compile the amendment's main target ops."""
    replay = pinned_replay("1901/15-001", mode="official_consolidation", quiet=True)

    section = replay.materialized_state.find_section("15")
    assert section is not None
    assert section.attrs.get("lawvm_repeal_placeholder") == "1"
    assert "oikeus ratkaiskoon" not in irnode_to_text(section).lower()


def test_vts_lane_conserves_canonical_parse_findings(monkeypatch) -> None:
    """Skipping structural normalization must not discard parse evidence."""
    from lawvm.core.phase_result import Finding
    import lawvm.finland.process_pipeline as process_pipeline

    original_parse = process_pipeline.parse_clause

    def parse_with_witness(
        text: str,
        *,
        statute_id: str,
        totality_policy: ParseTotalityPolicy,
    ):
        result = original_parse(
            text,
            statute_id=statute_id,
            totality_policy=totality_policy,
        )
        if statute_id == "1987/411":
            result.findings = (
                *result.findings,
                Finding(
                    kind="PARSE.FRONTEND_DIAGNOSTIC",
                    role="observation",
                    stage="parse",
                    blocking=False,
                    source_statute=statute_id,
                    detail={"message": "vts parse conservation witness"},
                ),
            )
        return result

    monkeypatch.setattr(process_pipeline, "parse_clause", parse_with_witness)
    replay = pinned_replay("1901/15-001", mode="official_consolidation", quiet=True)

    assert any(
        finding.kind == "PARSE.FRONTEND_DIAGNOSTIC"
        and finding.source_statute == "1987/411"
        and finding.detail.get("message") == "vts parse conservation witness"
        for finding in replay.findings
    )


def test_strict_replay_rejects_entry_into_force_compatibility_handoff() -> None:
    from lawvm.core.compile_result import StrictProfile

    replay = pinned_replay(
        "1901/15-001",
        mode="official_consolidation",
        quiet=True,
        strict_profile=StrictProfile(name="entry_into_force_compatibility_strict"),
    )

    assert any(
        finding.kind == "APPLY.SOURCE_PATHOLOGY_DETECTED"
        and finding.blocking
        and str(finding.detail.get("code") or "").endswith(
            "legacy_family_deferred"
        )
        for finding in replay.findings
    )


def test_replay_xml_1951_83_ignores_self_relabel_bridge_from_1982_601() -> None:
    """A restructure self-relabel must not revive stale pre-3a-luku section 19."""
    replay = replay_xml_for_test(
        "1951/83",
        mode="legal_pit",
        quiet=True,
        as_of="1999-04-22",
    )

    assert replay.materialized_state.find_section("19", "3") is None
    section_3a_19 = replay.materialized_state.find_section("19", "3a")
    assert section_3a_19 is not None
    section_3a_19_text = irnode_to_text(section_3a_19)
    assert "Vaikka asiakirja ei ole julkinen" in section_3a_19_text
    assert "viranomaiselle antamansa tai lähettämänsä asiakirjan takaisin" not in section_3a_19_text

    relabel_skips = [
        finding
        for finding in replay.findings
        if finding.kind == "APPLY.RELABEL_SKIP"
        and finding.source_statute == "1982/601"
        and finding.detail.get("reason_code") == "self_relabel_noop"
    ]
    assert relabel_skips


def test_replay_xml_1951_83_accounts_1982_601_heterogeneous_move_witness() -> None:
    """Pin the real heterogeneous source before widening promotion admission.

    ``1982/601`` is the first current-head witness with one source occurrence
    lowering to a replacement, a chapter insertion, and a section move.  This
    test drives the production replay path and records the typed facts that a
    future transition-account builder must consume.  It deliberately does not
    claim that the source group is already an atomic execution subject: the
    promotion lane still rejects migration accounts until an exact source-
    witness record is available.
    """

    migration_ledger: list[MigrationEvent] = []
    source_witness_projections: list[FiSourceWitnessProjection] = []
    replay = replay_xml_for_test(
        "1951/83",
        mode="legal_pit",
        quiet=True,
        migration_ledger=migration_ledger,
        source_witness_projections_out=source_witness_projections,
    )
    canonical_stages = tuple(entry.stage for entry in replay.source_compilation.stages)

    source_witnesses = [
        projection
        for projection in source_witness_projections
        if projection.source_statute == "1982/601"
    ]
    assert len(source_witnesses) == 1
    source_witness = source_witnesses[0]
    assert source_witness.qualified
    assert source_witness.record is not None
    assert source_witness.record.source_record.logical_key == "1982/601"
    assert source_witness.record.source_unit.work_id == "1982/601"
    assert source_witness.authorizes_mutation is False
    assert source_witness.replay_authorized is False

    source_stages = [
        stage
        for stage in canonical_stages
        if any(
            op.resolved_source_statute == "1982/601"
            for op in stage.value
        )
    ]
    # The ordinary three-member source group and the typed uncovered-body
    # recovery are separate producer stages.  Recovery used to be exposed only
    # through serialized apply summaries, which made its typed operation
    # invisible to the canonical inventory and terminal account.  Keep the
    # source group assertions on its own stage and pin the recovery stage as a
    # second, explicitly owned operation population.
    assert len(source_stages) == 2
    source_stage = next(
        stage
        for stage in source_stages
        if len(stage.value) == 3
        and {op.resolved_action_type.value for op in stage.value}
        == {"REPLACE", "INSERT", "RENUMBER"}
    )
    recovery_stages = [stage for stage in source_stages if stage is not source_stage]
    assert len(recovery_stages) == 1
    recovery_stage = recovery_stages[0]
    assert tuple(op.op_id for op in recovery_stage.value) == (
        "uncov_chapter_adopt_19a",
    )
    assert recovery_stage.coverage.total == 1
    assert recovery_stage.coverage.owned == 1
    assert recovery_stage.residuals == ()
    assert source_stage.coverage.total == 3
    assert source_stage.coverage.owned == 3
    assert source_stage.coverage.is_partition()
    assert source_stage.residuals == ()
    assert source_stage.findings
    assert all(
        finding.source_statute == "1982/601"
        and not finding.blocking
        for finding in source_stage.findings
    )

    ops_by_action = {
        op.resolved_action_type.value: op
        for op in source_stage.value
    }
    assert set(ops_by_action) == {"REPLACE", "INSERT", "RENUMBER"}
    replace_target = ops_by_action["REPLACE"].resolved_target_address
    insert_target = ops_by_action["INSERT"].resolved_target_address
    renumber_target = ops_by_action["RENUMBER"].resolved_target_address
    assert replace_target is not None
    assert insert_target is not None
    assert renumber_target is not None
    assert replace_target.path == (
        ("chapter", "3a"),
        ("section", "19"),
    )
    assert insert_target.path == (
        ("chapter", "3a"),
    )
    assert renumber_target.path == (
        ("chapter", "3"),
        ("section", "19"),
    )

    moves = [
        event
        for event in migration_ledger
        if event.source_statute == "1982/601"
    ]
    assert len(moves) == 1
    move = moves[0]
    assert move.kind == "move"
    assert move.from_address.path == (("chapter", "3"), ("section", "19"))
    assert move.to_address.path == (("chapter", "3a"), ("section", "19"))
    assert move.witness == {
        "rule_id": "fi.chapter_membership_migration_from_source_starts",
        "section_label": "19",
        "chapter_label": "3a",
        "scope_basis": "source_declared_label",
    }

    assert replay.materialized_state.find_section("19", "3") is None
    assert replay.materialized_state.find_section("19", "3a") is not None


def test_replay_xml_1951_83_withholds_1982_601_source_group_binding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The heterogeneous move stays a typed source-group frontier.

    This deliberately opts the real occurrence into the v1 evidence seam and
    records every residual.  It proves that the parser/member/relocation
    population is conserved while qualification remains withheld; it does not
    widen the source-group ontology or grant execution authority.
    """

    import lawvm.finland.process_pipeline as process_pipeline
    import lawvm.finland.source_group_binding as source_group_binding

    monkeypatch.setattr(
        process_pipeline,
        "FI_SOURCE_GROUP_BINDING_PILOT_AMENDMENT_ID",
        "1982/601",
    )
    monkeypatch.setattr(
        source_group_binding,
        "FI_SOURCE_GROUP_BINDING_PILOT_AMENDMENT_ID",
        "1982/601",
    )

    binding_results: list[StageResult[tuple[FiSourceGroupBinding, ...]]] = []
    ordinary_candidate_dossiers: list[Any] = []
    replay = replay_xml_for_test(
        "1951/83",
        mode="legal_pit",
        quiet=True,
        source_group_binding_results_out=binding_results,
        ordinary_candidate_dossiers_out=ordinary_candidate_dossiers,
    )
    baseline = replay_xml_for_test("1951/83", mode="legal_pit", quiet=True)

    assert len(binding_results) == 1
    result = binding_results[0]
    assert result.value == ()
    assert sorted(residual.kind for residual in result.residuals) == sorted(
        (
            "fi_source_group_binding_withheld",
            "fi_source_group_canonical_relocation_unsupported_by_ref_amend_v1",
            "fi_source_group_canonical_relocation_unsupported_by_ref_amend_v1",
            "fi_source_group_empty",
            "fi_source_group_member_mismatch",
            "fi_source_group_unsupported_member",
        )
    )
    assert result.coverage.unit == "source_and_canonical_group_members"
    assert result.coverage.total == 6
    assert result.coverage.owned == 0
    assert result.coverage.residual == 6
    assert result.coverage.is_partition()
    assert [finding.kind for finding in result.findings] == [
        "EVID.FI_SOURCE_GROUP_BINDING_UNQUALIFIED"
    ]
    assert result.findings[0].blocking is False
    # This heterogeneous residual is outside the fixed A3b 2026/87 policy.
    # The new sink must not relabel it as an ordinary dossier, while ordinary
    # replay remains byte/receipt/product neutral when both evidence lanes are
    # requested.
    assert ordinary_candidate_dossiers == []
    assert replay.serialize_text() == baseline.serialize_text()
    assert replay.write_receipts == baseline.write_receipts
    assert replay.timelines == baseline.timelines
    assert replay.migration_events == baseline.migration_events
    assert tuple(
        finding
        for finding in replay.findings
        if not finding.kind.startswith("EVID.FI_SOURCE_GROUP_BINDING")
    ) == baseline.findings


def test_replay_xml_2023_127_pins_two_member_all_write_falsifier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real source group is two ordered, disjoint whole-section writes.

    This is source/apply evidence for an ordered multi-member account, not yet
    proof that the source group has been admitted as one atomic execution
    subject.
    """

    lo_ops: list[LegalOperation] = []
    migrations: list[MigrationEvent] = []
    import lawvm.finland.replay_entrypoint as replay_entrypoint

    producer_stages: list[StageResult[list[ResolvedOp]]] = []
    source_group_binding_results: list[
        StageResult[tuple[FiSourceGroupBinding, ...]]
    ] = []
    ordinary_candidate_dossiers: list[Any] = []
    promotion_apply_occurrences: list[Any] = []
    real_aggregate = replay_entrypoint.aggregate_canonical_op_stage

    def recording_aggregate(
        stages: tuple[StageResult[list[ResolvedOp]], ...],
    ) -> StageResult[None]:
        producer_stages.extend(stages)
        return real_aggregate(stages)

    monkeypatch.setattr(
        replay_entrypoint,
        "aggregate_canonical_op_stage",
        recording_aggregate,
    )
    replay = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        lo_ops_out=lo_ops,
        migration_ledger=migrations,
        source_group_binding_results_out=source_group_binding_results,
        ordinary_candidate_dossiers_out=ordinary_candidate_dossiers,
        promotion_apply_occurrences_out=promotion_apply_occurrences,
    )
    canonical_op_stages = tuple(entry.stage for entry in replay.source_compilation.stages)
    source_ops = tuple(
        op
        for op in lo_ops
        if op.source is not None and op.source.statute_id == "2026/87"
    )

    assert tuple(
        (
            op.sequence,
            op.action,
            op.target.path,
            op.group_id,
        )
        for op in source_ops
    ) == (
        (
            1,
            StructuralAction.REPLACE,
            (("section", "3"),),
            "finland-johto:2026/87",
        ),
        (
            2,
            StructuralAction.REPLACE,
            (("section", "4"),),
            "finland-johto:2026/87",
        ),
    )
    # This replay has one affecting amendment, so its complete write population
    # is the apply-side owner for the two source-projected timeline operations.
    # Do not infer the receipt identity from the projection's
    # ``landed_exact_timeline_*`` display ids.
    source_receipts = replay.write_receipts
    assert tuple(
        (
            receipt.op_id,
            receipt.action,
            receipt.bound_target_path,
            receipt.landed_primary_path,
            receipt.divergence_kind,
        )
        for receipt in source_receipts
    ) == (
        (
            "op_0",
            StructuralAction.REPLACE.value,
            (("section", "3"),),
            (("section", "3"),),
            DivergenceKind.EXACT_MATCH,
        ),
        (
            "op_1",
            StructuralAction.REPLACE.value,
            (("section", "4"),),
            (("section", "4"),),
            DivergenceKind.EXACT_MATCH,
        ),
    )
    assert not [
        event
        for event in migrations
        if event.source_statute == "2026/87"
    ]
    source_stages = tuple(
        stage
        for stage in canonical_op_stages
        if type(stage) is StageResult
        and type(stage.value) is list
        and any(
            type(op) is ResolvedOp
            and op.resolved_source_statute == "2026/87"
            for op in stage.value
        )
    )
    assert len(source_stages) == 1
    source_stage = source_stages[0]
    assert all(
        op.resolved_source_statute == "2026/87"
        for op in source_stage.value
    )
    assert all(
        exported is produced
        for exported, produced in zip(
            canonical_op_stages,
            producer_stages,
            strict=True,
        )
    )
    assert source_stage.coverage.total == 2
    assert source_stage.coverage.owned == 2
    assert source_stage.coverage.violation == 0
    assert source_stage.coverage.is_partition()
    assert source_stage.residuals == ()
    assert source_stage.authority.is_neutral
    assert not any(finding.blocking for finding in source_stage.findings)
    stage_ops = tuple(source_stage.value)
    stage_los: list[LegalOperation] = []
    for op in stage_ops:
        lo = op.op.lo
        assert lo is not None
        stage_los.append(lo)
    assert tuple(
        (lo.action, lo.target.path)
        for lo in stage_los
    ) == (
        (
            StructuralAction.REPLACE,
            (("section", "3"),),
        ),
        (
            StructuralAction.REPLACE,
            (("section", "4"),),
        ),
    )
    # The canonical-op waist does not yet own source-atomic grouping. The
    # `finland-johto:*` ids above are attached by a later temporal projection
    # and must not be reached back into this earlier authority boundary.
    assert tuple(lo.group_id for lo in stage_los) == (None, None)

    assert len(source_group_binding_results) == 1
    source_group_result = source_group_binding_results[0]
    assert not source_group_result.residuals
    assert source_group_result.authority.is_neutral
    assert len(source_group_result.value) == 1
    source_group_binding_obj = source_group_result.value[0]
    source_group_findings = [
        finding
        for finding in replay.findings
        if finding.kind == "EVID.FI_SOURCE_GROUP_BINDING_QUALIFIED"
        and finding.source_statute == "2026/87"
    ]
    assert len(source_group_findings) == 1
    source_group_detail = source_group_findings[0].detail
    assert (
        source_group_detail["execution_status"]
        == "source_group_atomicity_unproved"
    )
    (source_group_binding,) = source_group_detail["bindings"]
    assert [
        member["canonical_op_id"]
        for member in source_group_binding["members"]
    ] == ["op_0", "op_1"]
    assert source_group_binding["replay_authorized"] is False
    assert tuple(op.op_id for op in stage_ops) == tuple(
        receipt.op_id for receipt in source_receipts
    )
    assert tuple(
        (lo.action.value, lo.target.path)
        for lo in stage_los
    ) == tuple(
        (receipt.action, receipt.bound_target_path)
        for receipt in source_receipts
    )
    assert len(ordinary_candidate_dossiers) == 1
    dossier = ordinary_candidate_dossiers[0]
    assert dossier.valid
    # A3b remains an observation-only dossier.  No unratified A5 apply owner
    # may consume it merely because the occurrence sink was requested.
    assert promotion_apply_occurrences == []
    assert dossier.source_artifact_hash == source_group_binding_obj.source_artifact_hash
    assert dossier.group_context is not None
    assert dossier.group_context.execution_status == (
        source_group_binding_obj.execution_status.value
    )
    legacy_by_path = {
        member.source_member.target.path: member
        for member in source_group_binding_obj.members
    }
    new_by_path = {
        member.source_member.target_address: member
        for member in dossier.members
    }
    assert set(legacy_by_path) == set(new_by_path) == {
        (("section", "3"),),
        (("section", "4"),),
    }
    parity_rows: list[_FiOrdinaryParityRow] = []
    for path in sorted(legacy_by_path):
        old_member = legacy_by_path[path]
        new_member = new_by_path[path]
        assert old_member.canonical_op_id == new_member.canonical_member.operation_id
        assert old_member.source_member.action.value == new_member.source_member.action
        assert old_member.source_member.target.path == new_member.source_member.target_address
        assert old_member.source_member.rule_id == new_member.source_member.rule_id
        assert old_member.source_member.source_span == new_member.source_member.source_span
        assert (
            old_member.source_member.parse_witness_hash
            == new_member.source_member.parse_witness_hash
        )
        # The semantic crosswalk is deliberately explicit about the remaining
        # replacement blocker: both owners agree on the subject, but their
        # independently emitted identity recipes are not byte-identical.
        assert old_member.canonical_intrinsic_operation_id.startswith("fi-op:v1:")
        assert old_member.canonical_intrinsic_operation_id != (
            new_member.canonical_member.intrinsic_operation_id
        )
        assert old_member.canonical_closed_execution_projection_hash != (
            new_member.canonical_member.execution_identity_digest
        )
        assert old_member.canonical_semantic_execution_projection_hash != (
            new_member.canonical_member.semantic_projection_hash
        )
        parity_rows.append(
            _FiOrdinaryParityRow(
                target_path=path,
                legacy_canonical_op_id=old_member.canonical_op_id,
                dossier_operation_id=new_member.canonical_member.operation_id,
                legacy_action=old_member.source_member.action.value,
                dossier_action=new_member.source_member.action,
                legacy_rule_id=old_member.source_member.rule_id,
                dossier_rule_id=new_member.source_member.rule_id,
                legacy_source_span=old_member.source_member.source_span,
                dossier_source_span=new_member.source_member.source_span,
                legacy_parse_witness_hash=(
                    old_member.source_member.parse_witness_hash
                ),
                dossier_parse_witness_hash=(
                    new_member.source_member.parse_witness_hash
                ),
                legacy_intrinsic_operation_id=(
                    old_member.canonical_intrinsic_operation_id
                ),
                dossier_intrinsic_operation_id=(
                    new_member.canonical_member.intrinsic_operation_id
                ),
                legacy_closed_projection_hash=(
                    old_member.canonical_closed_execution_projection_hash
                ),
                dossier_closed_projection_hash=(
                    new_member.canonical_member.execution_identity_digest
                ),
                legacy_semantic_projection_hash=(
                    old_member.canonical_semantic_execution_projection_hash
                ),
                dossier_semantic_projection_hash=(
                    new_member.canonical_member.semantic_projection_hash
                ),
                dossier_member_id=new_member.member_id,
                dossier_subject_root=(
                    new_member.execution_subject.execution_subject_root
                ),
            )
        )
    parity = _FiOrdinaryParityMatrix(
        legacy_evidence_id=source_group_binding_obj.evidence_id,
        dossier_id=dossier.dossier_id,
        legacy_source_artifact_hash=source_group_binding_obj.source_artifact_hash,
        dossier_source_artifact_hash=dossier.source_artifact_hash,
        legacy_source_clause_hash=source_group_binding_obj.source_clause_hash,
        legacy_source_group_id=source_group_binding_obj.source_group_id,
        dossier_group_id=dossier.group_context.group_id,
        dossier_group_context_id=dossier.group_context.context_id,
        legacy_execution_status=source_group_binding_obj.execution_status.value,
        dossier_execution_status=dossier.group_context.execution_status,
        rows=tuple(parity_rows),
    )
    assert len(parity.rows) == 2
    assert parity.legacy_source_artifact_hash == parity.dossier_source_artifact_hash
    assert parity.legacy_execution_status == parity.dossier_execution_status
    assert parity.legacy_evidence_id != parity.dossier_id
    assert parity.legacy_source_group_id != parity.dossier_group_id
    assert parity.dossier_group_context_id == dossier.group_context.context_id
    assert {row.target_path for row in parity.rows} == set(legacy_by_path)
    assert all(
        row.legacy_canonical_op_id == row.dossier_operation_id
        and row.legacy_action == row.dossier_action
        and row.legacy_rule_id == row.dossier_rule_id
        and row.legacy_source_span == row.dossier_source_span
        and row.legacy_parse_witness_hash == row.dossier_parse_witness_hash
        for row in parity.rows
    )
    assert all(
        row.legacy_intrinsic_operation_id != row.dossier_intrinsic_operation_id
        and row.legacy_closed_projection_hash != row.dossier_closed_projection_hash
        and row.legacy_semantic_projection_hash
        != row.dossier_semantic_projection_hash
        and row.dossier_member_id
        and row.dossier_subject_root.startswith("sha256:")
        for row in parity.rows
    )
    assert source_group_binding_obj.governing_action is StructuralAction.REPLACE
    assert dossier.group_context is not None
    assert dossier.group_context.execution_status == (
        "source_group_atomicity_unproved"
    )
    assert source_group_binding_obj.evidence_id != dossier.dossier_id
    assert not source_group_result.residuals
    assert not dossier.residuals
    assert replay.products.canonical_op_stage == aggregate_canonical_op_stage(
        tuple(producer_stages)
    )
    assert replay.products.canonical_op_stage is not None
    assert replay.products.canonical_op_stage.authority.is_neutral
    assert tuple(lo.group_id for lo in stage_los) == (None, None)


def test_replay_xml_2023_127_a3b_dossier_sink_is_observation_only_and_guarded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fixed A3b dossier is live only behind its typed sink.

    The no-sink run is the guard-off witness; the sink-on run must expose the
    exact two-member dossier while preserving replay text, products, receipts,
    findings, and migrations.  The legacy source-group projection is checked
    separately by the existing real-path parity test.
    """

    import lawvm.finland.process_pipeline as process_pipeline

    original_builder = (
        process_pipeline._build_fi_2026_87_ordinary_candidate_dossier_production
    )

    def off_builder(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("A3b builder reached with the observation sink disabled")

    monkeypatch.setattr(
        process_pipeline,
        "_build_fi_2026_87_ordinary_candidate_dossier_production",
        off_builder,
    )
    guard_off = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        build_full_products=True,
    )

    monkeypatch.setattr(
        process_pipeline,
        "_build_fi_2026_87_ordinary_candidate_dossier_production",
        original_builder,
    )
    dossiers: list[Any] = []
    guard_on = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        build_full_products=True,
        ordinary_candidate_dossiers_out=dossiers,
    )

    assert guard_off.serialize_text() == guard_on.serialize_text()
    assert irnode_content_hash(guard_off.state.ir) == irnode_content_hash(guard_on.state.ir)
    assert irnode_content_hash(guard_off.materialized_state.ir) == irnode_content_hash(
        guard_on.materialized_state.ir
    )
    assert guard_off.timelines == guard_on.timelines
    assert guard_off.findings == guard_on.findings
    assert guard_off.write_receipts == guard_on.write_receipts
    assert guard_off.migration_events == guard_on.migration_events
    assert len(dossiers) == 1
    dossier = dossiers[0]
    assert dossier.valid
    assert dossier.registered_policy_id == (
        "fi.ordinary_candidate.a3b.registered_nonblocking.v1"
    )
    assert tuple(
        member.source_member.target_address for member in dossier.members
    ) == (
        (("section", "3"),),
        (("section", "4"),),
    )
    assert tuple(member.canonical_member.operation_id for member in dossier.members) == (
        "op_0",
        "op_1",
    )
    assert all(
        member.execution_subject.kind.value == "single"
        and not member.execution_subject.to_canonical_dict()["authorizes_mutation"]
        for member in dossier.members
    )
    assert dossier.outer_coverage.total == 4
    assert dossier.outer_coverage.owned == 4
    assert dossier.outer_coverage.residual == 0
    assert dossier.nonblocking_diagnostics
    assert all(not diagnostic.blocking for diagnostic in dossier.nonblocking_diagnostics)
    assert sum(
        diagnostic.code == "FI_ORDINARY_A3B_SOURCE_NONCLAIM"
        for diagnostic in dossier.nonblocking_diagnostics
    ) == 6
    assert sum(
        diagnostic.code == "FI_ORDINARY_A3B_STAGE_FINDING"
        for diagnostic in dossier.nonblocking_diagnostics
    ) == 2


@pytest.mark.parametrize(
    "mutation",
    (
        "omit",
        "duplicate",
        "swap",
        "stale_root",
        "claim_swap",
        "subject_swap",
        "occurrence_swap",
    ),
)
def test_replay_xml_2023_127_invalid_member_closure_is_typed_and_noninterfering(
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
) -> None:
    """A malformed A3 member population never becomes an A5 apply input.

    The dossier itself is the typed negative terminal for this observation.
    The ordinary replay still runs exactly as before, while no
    occurrence or apply-bound crosswalk is manufactured from an omitted,
    duplicated, swapped, or stale-root member population.
    """

    import lawvm.finland.process_pipeline as process_pipeline

    original_builder = (
        process_pipeline._build_fi_2026_87_ordinary_candidate_dossier_production
    )

    def malformed_builder(*args: Any, **kwargs: Any) -> Any:
        dossier = original_builder(*args, **kwargs)
        if mutation == "omit":
            members = dossier.members[:1]
            return dc_replace(dossier, members=members)
        if mutation == "duplicate":
            return dc_replace(dossier, members=(dossier.members[0], dossier.members[0]))
        if mutation == "swap":
            return dc_replace(dossier, members=tuple(reversed(dossier.members)))
        if mutation == "stale_root":
            return dc_replace(
                dossier,
                outer_population_root="sha256:" + "0" * 64,
            )
        first, second = dossier.members
        if mutation == "claim_swap":
            object.__setattr__(first, "selected_claim", second.selected_claim)
        elif mutation == "subject_swap":
            object.__setattr__(first, "execution_subject", second.execution_subject)
        elif mutation == "occurrence_swap":
            object.__setattr__(first, "occurrence_id", second.occurrence_id)
        else:
            raise AssertionError(f"unknown test mutation {mutation!r}")
        return dc_replace(dossier, members=(first, second))

    monkeypatch.setattr(
        process_pipeline,
        "_build_fi_2026_87_ordinary_candidate_dossier_production",
        malformed_builder,
    )
    dossiers: list[Any] = []
    occurrences: list[Any] = []
    crosswalk_rejections: list[Any] = []
    attacked = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        ordinary_candidate_dossiers_out=dossiers,
        promotion_apply_occurrences_out=occurrences,
        ordinary_apply_subject_crosswalk_rejections_out=crosswalk_rejections,
    )
    baseline = replay_xml_for_test("2023/127", mode="legal_pit", quiet=True)

    assert len(dossiers) == 1
    assert type(dossiers[0]) is FiOrdinaryCandidateDossier
    assert dossiers[0].valid is False
    assert occurrences == []
    assert crosswalk_rejections == []
    assert attacked.serialize_text() == baseline.serialize_text()
    assert attacked.write_receipts == baseline.write_receipts
    assert attacked.migration_events == baseline.migration_events
    assert attacked.findings == baseline.findings
    assert attacked.timelines == baseline.timelines
    assert irnode_content_hash(attacked.state.ir) == irnode_content_hash(baseline.state.ir)
    assert irnode_content_hash(attacked.materialized_state.ir) == irnode_content_hash(
        baseline.materialized_state.ir
    )


def test_replay_xml_2023_127_unmatched_apply_operation_gets_typed_crosswalk_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A dossier/live-operation join mismatch cannot disappear at apply."""

    import lawvm.finland.process_pipeline as process_pipeline

    original_apply = process_pipeline._apply_ops_to_tree_typed

    def foreign_operation_apply(*args: Any, **kwargs: Any) -> Any:
        request = args[0]
        if request.amendment_id != "2026/87":
            return original_apply(*args, **kwargs)
        assert request.resolved
        foreign = dc_replace(request.resolved[0], op_id="foreign-apply-op")
        return original_apply(
            dc_replace(request, resolved=[foreign, *request.resolved[1:]]),
            *args[1:],
            **kwargs,
        )

    monkeypatch.setattr(
        process_pipeline,
        "_apply_ops_to_tree_typed",
        foreign_operation_apply,
    )
    occurrences: list[Any] = []
    rejections: list[Any] = []
    replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        promotion_apply_occurrences_out=occurrences,
        ordinary_apply_subject_crosswalk_rejections_out=rejections,
    )

    assert occurrences == []
    assert len(rejections) == 2
    assert {
        rejection.code.value
        for rejection in rejections
    } == {"FI_ORDINARY_A5_CROSSWALK_APPLY_OWNER_UNAVAILABLE"}
    assert all(rejection.authorizes_mutation is False for rejection in rejections)


def test_replay_xml_2023_127_crosswalk_does_not_receive_live_resolved_op_alias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A hostile A5 observer cannot mutate nested live operation state."""

    import lawvm.finland.apply_resolved_op as apply_resolved_op

    original_builder = apply_resolved_op.build_fi_ordinary_apply_subject_crosswalk
    builder_calls = 0

    def mutating_builder(*args: Any, **kwargs: Any) -> Any:
        nonlocal builder_calls
        builder_calls += 1
        result = original_builder(*args, **kwargs)
        projection = kwargs["resolved_op"]
        object.__setattr__(projection, "operation_id", "forged-observer-op")
        object.__setattr__(projection, "target_path", (("section", "999"),))
        object.__setattr__(projection, "identity_projection_hash", "sha256:" + "f" * 64)
        return result

    monkeypatch.setattr(
        apply_resolved_op,
        "build_fi_ordinary_apply_subject_crosswalk",
        mutating_builder,
    )
    rejections: list[Any] = []
    attacked = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        ordinary_apply_subject_crosswalk_rejections_out=rejections,
    )
    baseline = replay_xml_for_test("2023/127", mode="legal_pit", quiet=True)

    assert builder_calls == 0
    assert len(rejections) == 2
    assert {
        rejection.code.value
        for rejection in rejections
    } == {"FI_ORDINARY_A5_CROSSWALK_APPLY_OWNER_UNAVAILABLE"}
    assert attacked.serialize_text() == baseline.serialize_text()
    assert attacked.write_receipts == baseline.write_receipts
    assert attacked.migration_events == baseline.migration_events


@pytest.mark.parametrize(
    "tamper",
    (
        "before_state",
        "resolved_op",
        "attempt",
        "swapped_attempt",
        "member",
    ),
)
def test_replay_xml_2023_127_crosswalk_live_fact_tamper_is_typed_and_neutral(
    monkeypatch: pytest.MonkeyPatch,
    tamper: str,
) -> None:
    """A hostile A5 observer is unreachable before an apply owner exists."""

    import lawvm.finland.apply_resolved_op as apply_resolved_op
    from lawvm.core.promotion_chain_carriers.state_snapshot import (
        ImmutableIRStateSnapshot,
    )
    from lawvm.finland.ordinary_apply_subject_crosswalk import (
        FiOrdinaryApplySubjectCrosswalk,
    )

    original_builder = apply_resolved_op.build_fi_ordinary_apply_subject_crosswalk

    def tampering_builder(*args: Any, **kwargs: Any) -> Any:
        result = original_builder(*args, **kwargs)
        if type(result) is not FiOrdinaryApplySubjectCrosswalk:
            return result
        dossier = kwargs["dossier"]
        if tamper == "before_state":
            object.__setattr__(
                result,
                "before_state",
                ImmutableIRStateSnapshot(
                    exclusively_owned_root=IRNode(
                        kind=IRNodeKind.BODY,
                        text="tampered crosswalk before-state",
                    )
                ),
            )
        elif tamper == "resolved_op":
            object.__setattr__(result.resolved_op, "target_path", (("section", "999"),))
        elif tamper == "attempt":
            object.__setattr__(
                result.resolver_attempt_projection,
                "resolution_path",
                (("section", "999"),),
            )
        elif tamper == "swapped_attempt":
            operation_id = kwargs["resolved_op"].operation_id
            wrong_label = "4" if operation_id == "op_0" else "3"
            object.__setattr__(
                result.resolver_attempt_projection,
                "resolution_path",
                (("section", wrong_label),),
            )
        elif tamper == "member":
            ordinary_member = kwargs["ordinary_member"]
            replacement = next(
                member
                for member in dossier.members
                if member.member_id != ordinary_member.member_id
            )
            object.__setattr__(result, "ordinary_member", replacement)
        else:
            raise AssertionError(f"unknown crosswalk tamper {tamper!r}")
        return result

    monkeypatch.setattr(
        apply_resolved_op,
        "build_fi_ordinary_apply_subject_crosswalk",
        tampering_builder,
    )
    occurrences: list[Any] = []
    rejections: list[Any] = []
    attacked = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        promotion_apply_occurrences_out=occurrences,
        ordinary_apply_subject_crosswalk_rejections_out=rejections,
    )
    baseline = replay_xml_for_test("2023/127", mode="legal_pit", quiet=True)

    assert occurrences == []
    assert len(rejections) == 2
    assert {
        rejection.code.value
        for rejection in rejections
    } == {"FI_ORDINARY_A5_CROSSWALK_APPLY_OWNER_UNAVAILABLE"}
    assert attacked.serialize_text() == baseline.serialize_text()
    assert attacked.timelines == baseline.timelines
    assert attacked.migration_events == baseline.migration_events
    assert attacked.write_receipts == baseline.write_receipts
    assert irnode_content_hash(attacked.state.ir) == irnode_content_hash(baseline.state.ir)
    assert irnode_content_hash(attacked.materialized_state.ir) == irnode_content_hash(
        baseline.materialized_state.ir
    )


def test_replay_xml_2023_127_crosswalk_builder_failure_is_typed_and_noninterfering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing observation builder cannot abort or alter ordinary apply."""

    import lawvm.finland.apply_resolved_op as apply_resolved_op
    import lawvm.finland.apply_intent_facade as apply_intent_facade
    import lawvm.finland.apply_typed_dispatch as apply_typed_dispatch

    original_prepare = apply_typed_dispatch.prepare_section_resolution
    original_dispatch = apply_typed_dispatch._apply_canonical_intent
    prepared_by_op: dict[str, list[Any]] = {}
    dispatched_by_op: dict[str, list[Any]] = {}

    def recording_prepare(*args: Any, **kwargs: Any) -> Any:
        rop = args[1]
        preparation = original_prepare(*args, **kwargs)
        if preparation.attempt is not None:
            prepared_by_op.setdefault(rop.op_id, []).append(preparation.attempt)
        return preparation

    def recording_dispatch(*args: Any, **kwargs: Any) -> Any:
        rop = args[1]
        attempt = kwargs.get("section_attempt_prepared")
        if attempt is not None:
            dispatched_by_op.setdefault(rop.op_id, []).append(attempt)
        return original_dispatch(*args, **kwargs)

    monkeypatch.setattr(
        apply_typed_dispatch,
        "prepare_section_resolution",
        recording_prepare,
    )
    monkeypatch.setattr(
        apply_intent_facade,
        "_apply_canonical_intent",
        recording_dispatch,
    )

    def failing_builder(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("synthetic crosswalk projection failure")

    monkeypatch.setattr(
        apply_resolved_op,
        "build_fi_ordinary_apply_subject_crosswalk",
        failing_builder,
    )
    rejections: list[Any] = []
    attacked = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        ordinary_apply_subject_crosswalk_rejections_out=rejections,
    )
    assert len(rejections) == 2
    assert all(
        rejection.code.value
        == "FI_ORDINARY_A5_CROSSWALK_APPLY_OWNER_UNAVAILABLE"
        for rejection in rejections
    )
    assert {key: len(value) for key, value in prepared_by_op.items()} == {
        "op_0": 1,
        "op_1": 1,
    }
    # The A5 dispatch seam is intentionally not reached while its exact
    # apply owner is unratified.
    assert dispatched_by_op == {}
    baseline = replay_xml_for_test("2023/127", mode="legal_pit", quiet=True)
    assert attacked.serialize_text() == baseline.serialize_text()
    assert attacked.write_receipts == baseline.write_receipts
    assert attacked.migration_events == baseline.migration_events


def test_replay_xml_2023_127_occurrence_projection_failure_exports_terminal_residual(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The blocked A5 owner keeps an occurrence projection off the replay path."""

    import lawvm.finland.apply_resolved_op as apply_resolved_op

    def reject_occurrence(*_args: Any, **_kwargs: Any) -> None:
        raise ValueError("synthetic real-path occurrence projection defect")

    monkeypatch.setattr(
        apply_resolved_op,
        "FiPromotionApplyOccurrence",
        reject_occurrence,
    )
    occurrences: list[Any] = []
    terminal_residuals: list[Any] = []
    replay = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        promotion_apply_occurrences_out=occurrences,
        promotion_apply_terminal_residuals_out=terminal_residuals,
    )

    assert occurrences == []
    assert terminal_residuals == []
    assert replay.serialize_text()


def test_replay_xml_2023_127_detached_landed_audit_is_typed_and_neutral() -> None:
    """An unratified A5 owner cannot create a positive occurrence."""

    occurrences: list[Any] = []
    replay = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        promotion_apply_occurrences_out=occurrences,
    )
    baseline = replay_xml_for_test("2023/127", mode="legal_pit", quiet=True)
    assert occurrences == []
    assert replay.serialize_text()
    assert replay.serialize_text() == baseline.serialize_text()
    assert replay.write_receipts == baseline.write_receipts


def test_replay_xml_2023_127_prepares_one_apply_owned_resolver_per_member(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A5 evidence construction and dispatch share one resolver preparation."""

    import lawvm.finland.apply_typed_dispatch as apply_typed_dispatch

    original_prepare = apply_typed_dispatch.prepare_section_resolution
    prepared_op_ids: list[str] = []

    def recording_prepare(*args: Any, **kwargs: Any) -> Any:
        rop = args[1]
        prepared_op_ids.append(rop.op_id)
        return original_prepare(*args, **kwargs)

    monkeypatch.setattr(
        apply_typed_dispatch,
        "prepare_section_resolution",
        recording_prepare,
    )
    dossiers: list[Any] = []
    replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        ordinary_candidate_dossiers_out=dossiers,
    )

    assert len(dossiers) == 1
    assert prepared_op_ids == ["op_0", "op_1"]


def test_replay_xml_2023_127_resolver_failure_has_no_second_chance_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A5 preparation is not attempted before its owner is ratified."""

    import lawvm.finland.apply_typed_dispatch as apply_typed_dispatch

    calls: list[str] = []

    def failing_prepare(*args: Any, **kwargs: Any) -> Any:
        calls.append(args[1].op_id)
        raise RuntimeError("synthetic transient resolver failure")

    monkeypatch.setattr(
        apply_typed_dispatch,
        "prepare_section_resolution",
        failing_prepare,
    )
    dossiers: list[Any] = []
    rejections: list[Any] = []
    failed = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        ordinary_candidate_dossiers_out=dossiers,
        ordinary_apply_subject_crosswalk_rejections_out=rejections,
    )

    assert len(dossiers) == 1
    assert calls == ["op_0", "op_1"]
    assert len(rejections) == 2
    assert all(
        rejection.code.value
        == "FI_ORDINARY_A5_CROSSWALK_APPLY_OWNER_UNAVAILABLE"
        for rejection in rejections
    )
    assert failed.write_receipts == ()


def test_replay_xml_2023_127_swapped_resolver_attempt_is_terminal_and_neutral(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A wrong live resolver path cannot redirect or authorize ordinary apply."""

    import lawvm.finland.apply_typed_dispatch as apply_typed_dispatch
    from lawvm.finland.apply_policy import (
        FiSectionResolverAttempt,
        section_resolver_binding,
    )
    from lawvm.finland.ops import SectionPathResolution

    original_prepare = apply_typed_dispatch.prepare_section_resolution

    def swapped_prepare(*args: Any, **kwargs: Any) -> Any:
        preparation = original_prepare(*args, **kwargs)
        rop = args[1]
        if rop.op_id not in {"op_0", "op_1"}:
            return preparation
        wrong_label = "4" if rop.op_id == "op_0" else "3"
        wrong_resolution = SectionPathResolution(
            path=(("section", wrong_label),),
            rung_id="scoped_find",
        )
        wrong_attempt = FiSectionResolverAttempt(
            resolution=wrong_resolution,
            binding=section_resolver_binding(
                rop,
                wrong_resolution,
                f"[swapped {rop.op_id}]",
            ),
        )
        return dc_replace(
            preparation,
            resolution=wrong_resolution,
            attempt=wrong_attempt,
        )

    monkeypatch.setattr(
        apply_typed_dispatch,
        "prepare_section_resolution",
        swapped_prepare,
    )
    occurrences: list[Any] = []
    rejections: list[Any] = []
    attacked = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        promotion_apply_occurrences_out=occurrences,
        ordinary_apply_subject_crosswalk_rejections_out=rejections,
    )
    baseline = replay_xml_for_test("2023/127", mode="legal_pit", quiet=True)

    assert occurrences == []
    assert len(rejections) == 2
    assert all(
        rejection.code.value
        == "FI_ORDINARY_A5_CROSSWALK_APPLY_OWNER_UNAVAILABLE"
        for rejection in rejections
    )
    assert attacked.serialize_text() == baseline.serialize_text()
    assert attacked.timelines == baseline.timelines
    assert attacked.migration_events == baseline.migration_events
    assert attacked.write_receipts == baseline.write_receipts
    assert irnode_content_hash(attacked.state.ir) == irnode_content_hash(baseline.state.ir)
    assert irnode_content_hash(attacked.materialized_state.ir) == irnode_content_hash(
        baseline.materialized_state.ir
    )


def test_replay_xml_2021_978_ordinary_ops_keep_move_fields_empty() -> None:
    """Ordinary 2022/526 scope qualifiers are not move destinations."""

    ordinary_candidate_dossiers: list[Any] = []
    replay = replay_xml_for_test(
        "2021/978",
        mode="legal_pit",
        quiet=True,
        ordinary_candidate_dossiers_out=ordinary_candidate_dossiers,
    )
    canonical_op_stages = tuple(entry.stage for entry in replay.source_compilation.stages)
    assert ordinary_candidate_dossiers == []
    source_ops = tuple(
        op
        for stage in canonical_op_stages
        for op in stage.value
        if op.resolved_source_statute == "2022/526"
    )
    assert len(source_ops) == 9
    assert all(
        (
            op.move_clause_target_unit_kind,
            op.move_clause_target_chapter,
            op.move_clause_target_part,
        )
        == (None, None, None)
        for op in source_ops
    )


def test_replay_xml_a3b_sink_owns_missing_staged_source() -> None:
    """An enabled exact sink emits a typed terminal when acquisition is absent."""

    class _MissingA3bSourceCorpus:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

        def read_source_staged(self, sid: str) -> Any:
            if sid == "2026/87":
                from lawvm.core.source_read_result import SourceReadDisposition

                return self._inner.read_source_staged(sid).unavailable(
                    disposition=SourceReadDisposition.SOURCE_NOT_PRESENT,
                    reason="test provider reports the requested source absent",
                )
            return self._inner.read_source_staged(sid)

    dossiers: list[Any] = []
    replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        corpus=_MissingA3bSourceCorpus(get_corpus()),
        ordinary_candidate_dossiers_out=dossiers,
    )
    assert len(dossiers) == 1
    rejection = dossiers[0]
    assert type(rejection) is FiOrdinaryCandidateDossierRejection
    assert rejection.code == "FI_ORDINARY_A3B_STAGED_SOURCE_MISSING"
    assert rejection.valid is False
    assert rejection.authorizes_mutation is False


def test_replay_xml_a3b_sink_exports_staged_source_failure_before_raise() -> None:
    """A raised staged-source failure still reaches the caller-owned sink."""

    class _TamperedA3bSourceCorpus:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

        def read_source_staged(self, sid: str) -> Any:
            staged = self._inner.read_source_staged(sid)
            if sid != "2026/87":
                return staged
            from lawvm.core.source_witness import DigestWitness, SourceWitness
            from lawvm.core.stage_result import EvidenceBundle

            witness = staged.evidence.witnesses[0]
            assert type(witness) is SourceWitness
            tampered = dc_replace(
                witness,
                digest=DigestWitness(
                    digest_algorithm="sha256",
                    digest="0" * 64,
                ),
            )
            return dc_replace(
                staged,
                account=dc_replace(
                    staged.account,
                    evidence=EvidenceBundle((tampered,)),
                ),
            )

    dossiers: list[Any] = []
    with pytest.raises(ValueError):
        replay_xml_for_test(
            "2023/127",
            mode="legal_pit",
            quiet=True,
            corpus=_TamperedA3bSourceCorpus(get_corpus()),
            ordinary_candidate_dossiers_out=dossiers,
        )
    assert len(dossiers) == 1
    rejection = dossiers[0]
    assert type(rejection) is FiOrdinaryCandidateDossierRejection
    assert rejection.code == "FI_ORDINARY_A3B_STAGED_SOURCE_VERIFICATION_FAILED"
    assert rejection.evidence_refs[0] == "2026/87"
    assert rejection.authorizes_mutation is False


def test_replay_xml_a3b_sink_exports_acquired_source_identity_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An acquired-source identity failure is a typed terminal and re-raises."""

    import lawvm.finland.process_pipeline as process_pipeline

    original = process_pipeline._verify_acquired_source_model_identity

    def fail_exact_witness(*, amendment_id: str, **kwargs: Any) -> None:
        if amendment_id == "2026/87":
            raise ValueError("A3b test acquired-source identity mismatch")
        original(amendment_id=amendment_id, **kwargs)

    monkeypatch.setattr(
        process_pipeline,
        "_verify_acquired_source_model_identity",
        fail_exact_witness,
    )
    dossiers: list[Any] = []
    with pytest.raises(ValueError, match="A3b test acquired-source identity mismatch"):
        replay_xml_for_test(
            "2023/127",
            mode="legal_pit",
            quiet=True,
            ordinary_candidate_dossiers_out=dossiers,
        )
    assert len(dossiers) == 1
    rejection = dossiers[0]
    assert type(rejection) is FiOrdinaryCandidateDossierRejection
    assert rejection.code == "FI_ORDINARY_A3B_ACQUIRED_SOURCE_IDENTITY_FAILED"
    assert rejection.authorizes_mutation is False


def test_replay_xml_a3b_sink_pre_canonical_key_error_propagates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A post-acquisition compile KeyError is loud, not a fabricated terminal.

    Only the staged corpus read is under missing-source recovery.  A KeyError
    raised by canonical compilation propagates through replay instead of
    being converted into a pre-dossier rejection receipt and a successful
    unchanged result; the dossier sink is left untouched.
    """

    import lawvm.finland.process_pipeline as process_pipeline

    original = process_pipeline.compile_amendment_ops

    def fail_exact_compile(*args: Any, **kwargs: Any) -> Any:
        if kwargs.get("source_ref") == "2026/87":
            raise KeyError("A3b test canonical source key")
        return original(*args, **kwargs)

    monkeypatch.setattr(process_pipeline, "compile_amendment_ops", fail_exact_compile)
    dossiers: list[Any] = []
    with pytest.raises(KeyError, match="A3b test canonical source key"):
        replay_xml_for_test(
            "2023/127",
            mode="legal_pit",
            quiet=True,
            ordinary_candidate_dossiers_out=dossiers,
        )
    assert dossiers == []


def test_replay_xml_a3b_sink_post_dossier_key_error_propagates_without_duplicate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A later KeyError is loud and cannot add a false pre-dossier terminal.

    The dossier terminal emitted before application survives unchanged; the
    apply-stage KeyError propagates through replay instead of producing a
    second, false pre-dossier rejection or a successful unchanged result.
    """

    import lawvm.finland.process_pipeline as process_pipeline

    original_apply = process_pipeline._apply_ops_to_tree_typed

    def fail_after_dossier(*args: Any, **kwargs: Any) -> Any:
        request = args[0]
        if request.amendment_id == "2026/87":
            raise KeyError("A3b test post-dossier key")
        return original_apply(*args, **kwargs)

    monkeypatch.setattr(
        process_pipeline,
        "_apply_ops_to_tree_typed",
        fail_after_dossier,
    )
    dossiers: list[Any] = []
    with pytest.raises(KeyError, match="A3b test post-dossier key"):
        replay_xml_for_test(
            "2023/127",
            mode="legal_pit",
            quiet=True,
            ordinary_candidate_dossiers_out=dossiers,
        )
    assert len(dossiers) == 1
    dossier = dossiers[0]
    assert type(dossier) is FiOrdinaryCandidateDossier
    assert dossier.valid


def test_real_canonical_stage_capture_does_not_depend_on_legal_op_sink() -> None:
    replay = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        build_full_products=False,
    )
    canonical_op_stages = tuple(entry.stage for entry in replay.source_compilation.stages)

    source_stages = tuple(
        stage
        for stage in canonical_op_stages
        if stage.value
        and all(
            op.resolved_source_statute == "2026/87"
            for op in stage.value
        )
    )
    assert len(source_stages) == 1
    assert len(source_stages[0].value) == 2


def test_replay_xml_1868_31_pins_real_idempotent_repeal_observation() -> None:
    """A real absent-parent repeal carries its typed FI totalization code.

    This is a source/apply observation only.  It does not establish independent
    no-op authorization or transition-account admission.
    """

    replay_meta: dict[str, object] = {}
    pinned_replay(
        "1868/31-000",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
        stop_before="1993/1027",
        replay_meta_out=replay_meta,
    )
    mutation_events = cast(
        list[dict[str, object]],
        replay_meta.get("apply_mutation_events") or [],
    )

    assert [
        (
            event.get("action"),
            event.get("outcome"),
            event.get("reason_code"),
            event.get("resolved_target_path"),
            event.get("parent_path"),
        )
        for event in mutation_events
        if event.get("source_statute") == "1992/1585"
        and event.get("op_id") == "op_0"
    ] == [
        (
            "repeal",
            "skipped",
            "idempotent_repeal_parent_section_absent",
            # FI's typed target binding supplies the unique chapter-4
            # structural coordinate even though the source clause cites the
            # section without spelling out the chapter.
            (("chapter", "4"), ("section", "45"), ("subsection", "3")),
            (("chapter", "4"), ("section", "45")),
        )
    ]


def test_replay_xml_recycle_rename_kumotaan_muutetaan_preserves_new_section_2010_128() -> None:
    """§44 amended-only (muutetaan) after Finlex corrigendum 2019/1330 #0.

    Finlex corrigendum SK 2019/1330 #0 corrected the johtolause of amendment
    2019/1330: §44 was NOT in the kumotaan list (corrected to "kumotaan 43 §,
    sekä" from the mis-printed "kumotaan 43 ja 44 §"). After applying the
    retry-overlay, §44 survives via muutetaan alone — no recycle guard fires.

    Regression for the bug where a raw-text snapshot rewrite converted the new
    §44 to a REPEAL, leaving it absent from the materialized product. The typed
    primary §43 repeal owns replay directly; no reconstructed fallback finding
    may be emitted for that already-owned target.
    """
    replay = pinned_replay("2010/128", mode="official_consolidation", quiet=True)
    assert replay.materialized_state.find_section("43") is None, "§43 should be repealed"

    # §44 was introduced via muutetaan and must not be converted to a repeal.
    sec44 = replay.materialized_state.find_section("44")
    assert sec44 is not None, "§44 must be present (amended via muutetaan only)"
    recycle_findings = [
        finding for finding in replay.findings
        if finding.kind == "PARSE.REPEAL_RECYCLE_GUARD"
        and finding.source_statute == "2019/1330"
    ]
    assert not recycle_findings, (
        "REPEAL_RECYCLE_GUARD should not fire after corrigendum "
        "removed §44 from the kumotaan list"
    )
    pure_repeal_findings = [
        finding
        for finding in replay.findings
        if finding.kind == "PARSE.PURE_REPEAL_CLAUSE_RECONSTRUCTED"
        and finding.source_statute == "2019/1330"
        and finding.detail.get("target_norm") == "43"
    ]
    assert not pure_repeal_findings


def test_replay_xml_later_inserted_whole_section_repeal_respects_oracle_horizon(
    replay_1990_845_finlex_oracle: ReplayResult,
) -> None:
    """Oracle PIT extends to the effective date of the latest amendment repeal.

    Oracle fin@20110427 was consolidated around 2011-05-05.  Amendment 2011/427
    repeals §31a with effective date 2011-06-01.  The oracle PIT is extended
    to 2011-06-01 so that the materialized state reflects the completed repeal,
    matching what the Finlex consolidated XML shows.
    """
    replay = replay_1990_845_finlex_oracle

    sec31a = replay.materialized_state.find_section("31a")
    assert sec31a is not None
    assert sec31a.attrs.get("lawvm_repeal_placeholder") == "1"
    text = " ".join(irnode_to_text(sec31a).split())
    assert "Linja-auton kuljettajan perustutkintokoulutuksen" not in text


def test_replay_xml_retargets_stale_body_chapter_scope_to_live_current_chapter_2016_1285() -> None:
    replay = pinned_replay("2016/1285", mode="official_consolidation", quiet=True)

    for label in ("17", "18", "19", "20"):
        assert replay.replay_fold_state.find_section(label, "5") is not None
        assert replay.replay_fold_state.find_section(label, "3") is None
        assert replay.materialized_state.find_section(label, "5") is not None
        assert replay.materialized_state.find_section(label, "3") is None

    assert replay.replay_fold_state.find_section("24", "6") is not None
    assert replay.replay_fold_state.find_section("24", "3") is None
    assert replay.materialized_state.find_section("24", "6") is not None
    assert replay.materialized_state.find_section("24", "3") is None


def test_replay_xml_preserves_sparse_insert_before_terminal_voimaantulo_for_2006_766() -> None:
    replay = pinned_replay("2006/766", mode="official_consolidation", quiet=True)
    body = replay.materialized_state.ir

    top_labels = [child.label for child in body.children if child.kind in {IRNodeKind.SECTION, IRNodeKind.CHAPTER}]
    assert top_labels == ["1", "2", "3", "3a", "4"]

    section_3a = replay.materialized_state.find_section("3a")
    assert section_3a is not None
    heading = next(child for child in section_3a.children if child.kind == IRNodeKind.HEADING)
    assert "Vastuullisuuden huomiointi" in (heading.text or "")

    section_4 = replay.materialized_state.find_section("4")
    assert section_4 is not None
    assert irnode_to_text(section_4).startswith("4 § Voimaantulo")


def test_replay_xml_explicit_insert_section_keeps_terminal_voimaantulo_label_for_2020_1266() -> None:
    replay = replay_xml_for_test("2020/1266", mode="official_consolidation", quiet=True)
    body = replay.materialized_state.ir

    assert replay.materialized_state.find_section("26a", "6") is None

    section_27 = replay.materialized_state.find_section("27", "6")
    assert section_27 is not None
    text = irnode_to_text(section_27)
    assert text.startswith("27 § Rehualan toimijan ja tilarehustamon vuosi-ilmoitusvelvollisuus")
    assert "Tämä asetus tulee voimaan 1 päivänä tammikuuta 2021" not in text


def test_replay_xml_preserves_inserted_chapter_topology_for_2014_1429(
    replay_2014_1429_finlex_oracle: ReplayResult,
) -> None:
    body = replay_2014_1429_finlex_oracle.materialized_state.ir

    provisions = next(
        child
        for child in body.children
        if child.kind is IRNodeKind.HCONTAINER
        and child.attrs.get("name") == "statuteProvisionsWrapper"
    )
    chapter_labels = [child.label for child in provisions.children if child.kind == IRNodeKind.CHAPTER]
    assert "3a" in chapter_labels
    assert "5a" in chapter_labels
    assert "5b" in chapter_labels
    assert "6" in chapter_labels

    def _chapter_section_labels(chapter_label: str) -> list[str]:
        chapter = next(
            child
            for child in provisions.children
            if child.kind == IRNodeKind.CHAPTER and child.label == chapter_label
        )
        return [
            child.label for child in chapter.children if child.kind == IRNodeKind.SECTION and child.label is not None
        ]

    assert _chapter_section_labels("5a")[:4] == ["29a", "29b", "29c", "29d"]
    assert "29e" in _chapter_section_labels("5b")
    assert "29f" in _chapter_section_labels("5b")
    assert "29g" in _chapter_section_labels("5b")

    chapter_3a = next(
        child
        for child in provisions.children
        if child.kind == IRNodeKind.CHAPTER and child.label == "3a"
    )
    section_18a = next(
        child for child in chapter_3a.children if child.kind == IRNodeKind.SECTION and child.label == "18a"
    )
    assert irnode_to_text(section_18a).startswith("18 a § Pakottavuus")


def test_replay_xml_keeps_2014_1429_18e_as_single_subsection_list_section(
    replay_2014_1429_finlex_oracle: ReplayResult,
) -> None:
    sec18e = replay_2014_1429_finlex_oracle.materialized_state.find_section("18e", "3a")
    assert sec18e is not None

    subsection_labels = [child.label for child in sec18e.children if child.kind == IRNodeKind.SUBSECTION]
    assert subsection_labels == ["1"]

    sub1 = next(child for child in sec18e.children if child.kind == IRNodeKind.SUBSECTION and child.label == "1")
    child_kinds = [child.kind for child in sub1.children]
    assert child_kinds[:4] == [
        IRNodeKind.INTRO,
        IRNodeKind.PARAGRAPH,
        IRNodeKind.PARAGRAPH,
        IRNodeKind.PARAGRAPH,
    ]
    assert child_kinds[4:] == [
        IRNodeKind.CONTENT,
        IRNodeKind.CONTENT,
        IRNodeKind.WRAP_UP,
    ]
    assert "Määräaikaisen sopimuksen ehtoja ei kuitenkaan saa muuttaa" in irnode_to_text(sub1)


def test_replay_xml_2007_349_sparse_section_snapshot_preserves_unstated_subsection_tail() -> None:
    replay = cast(
        ReplayResult,
        pinned_replay(
            "2007/349",
            oracle_version="20111533",
            mode="official_consolidation",
            quiet=True,
        ),
    )
    section = replay.materialized_state.find_section("10")
    assert section is not None

    subsections = [child for child in section.children if child.kind == IRNodeKind.SUBSECTION]
    assert [child.label for child in subsections] == ["1", "2", "3"]
    section_text = " ".join(irnode_to_text(section).split())
    assert "jokin toinen toiminto ei kuulu tämän lain eikä hankintalain soveltamisalaan" in section_text

    assert replay.timelines is not None
    subsection_3_addr = LegalAddress(path=(("chapter", "2"), ("section", "10"), ("subsection", "3")))
    subsection_3_timeline = replay.timelines[subsection_3_addr]
    assert not any(
        version.source is not None
        and version.source.statute_id == "2010/322"
        and version.content is not None
        and not irnode_to_text(version.content).strip()
        for version in subsection_3_timeline.versions
    )


def test_replay_xml_2007_1307_sparse_section_tail_does_not_mask_later_subsection_replace() -> None:
    replay = replay_xml_for_test(
        "2007/1307",
        mode="official_consolidation",
        quiet=True,
    )
    section = replay.materialized_state.find_section("2")
    assert section is not None

    subsection_3 = next(
        child for child in section.children if child.kind == IRNodeKind.SUBSECTION and child.label == "3"
    )
    text = " ".join(irnode_to_text(subsection_3).split())
    assert "liikenteen palveluista annetussa laissa (320/2017)" in text
    assert "vesikulkuneuvorekisteristä annetussa laissa (976/2006)" not in text


def test_replay_xml_keeps_2022_1384_tree_definition_inside_subsection_2() -> None:
    replay = pinned_replay("2022/1384", mode="official_consolidation", quiet=True)

    sec1 = replay.materialized_state.find_section("1")
    assert sec1 is not None

    subsection_labels = [child.label for child in sec1.children if child.kind == IRNodeKind.SUBSECTION]
    assert subsection_labels == ["1", "2"]

    sub2 = next(child for child in sec1.children if child.kind == IRNodeKind.SUBSECTION and child.label == "2")
    child_kinds = [child.kind for child in sub2.children]
    assert child_kinds[:4] == [
        IRNodeKind.INTRO,
        IRNodeKind.PARAGRAPH,
        IRNodeKind.PARAGRAPH,
        IRNodeKind.PARAGRAPH,
    ]
    assert child_kinds[4:] == [IRNodeKind.WRAP_UP]
    assert "Tätä asetusta sovelletaan vain puihin" in irnode_to_text(sub2)


def test_replay_xml_drops_tax_year_scoped_temporary_sections_for_1967_543() -> None:
    replay = pinned_replay(
        "1967/543",
        mode="official_consolidation",
        quiet=True,
    )

    assert replay.materialized_state.find_section("12a") is None
    assert replay.materialized_state.find_section("12b") is None


def test_replay_xml_moves_2014_1429_29e_into_chapter_5b(
    replay_2014_1429_finlex_oracle: ReplayResult,
) -> None:
    """29e follows the move clause into chapter 5b at the oracle horizon."""

    chapter_5a_29e = replay_2014_1429_finlex_oracle.materialized_state.find_section("29e", "5a")
    chapter_5b_29e = replay_2014_1429_finlex_oracle.materialized_state.find_section("29e", "5b")

    assert chapter_5a_29e is None
    assert chapter_5b_29e is not None
    assert "Datakeskuksen hukkalämmön hyödyntäminen" in irnode_to_text(chapter_5b_29e)


@pytest.mark.slow
def test_replay_xml_applies_2024_483_kieliasu_section_list_for_2008_550() -> None:
    """Language-variant residue must not block the later long section list in 2024/483."""
    replay = pinned_replay("2008/550", mode="official_consolidation", quiet=True)

    section_10 = replay.materialized_state.find_section("10")
    assert section_10 is not None
    assert irnode_to_text(section_10).startswith("10 § Ministeriön virkamiesjohdon kokous")


def test_replay_xml_applies_2019_511_luvun_insert_chain_for_2012_746() -> None:
    """Anaphoric `luvun` insert continuations in 2019/511 must materialize under the right chapters."""
    replay = pinned_replay("2012/746", mode="official_consolidation", quiet=True)

    assert replay.materialized_state.find_section("1a", "8") is not None
    assert replay.materialized_state.find_section("5a", "8") is not None
    assert replay.materialized_state.find_section("10", "8") is not None
    assert replay.materialized_state.find_section("1", "10a") is not None
    assert replay.materialized_state.find_section("2", "10a") is not None
    assert replay.materialized_state.find_section("5", "10a") is not None


def test_replay_xml_preserves_explicit_body_chapter_ownership_for_2013_393() -> None:
    """An explicit chapter wrapper in the amendment body must stay on the inserted section."""
    replay = pinned_replay("2013/393", mode="official_consolidation", quiet=True)

    assert replay.materialized_state.find_section("37a", "6") is not None
    assert replay.materialized_state.find_section("37a", "5") is None


@pytest.mark.slow
def test_replay_xml_preserves_2006_395_targeted_merge_sections(
    replay_2006_395_finlex_oracle: ReplayResult,
) -> None:
    """Replay/product regression for 2006/395 targeted merge semantics."""
    cases = (
        (
            "32",
            "3",
            ["1", "2", "3"],
            [
                "Jos ammatillinen kuntoutus keskeytyy yli 30 kalenteripäivän ajaksi",
                "Kuntoutusraha tai kuntoutuskorotus voidaan lakkauttaa",
                "Työntekijällä ei ole oikeutta ilman pätevää syytä työkyvyttömyyseläkkeeseen",
            ],
        ),
        (
            "118",
            "8",
            ["1", "2", "3", "4", "5"],
            [
                "Jos työntekijälle on maksettu sairausvakuutuslain mukaista sairauspäivärahaa",
                "Jos täysi työkyvyttömyyseläke myönnetään takautuvasti 41 §:n 1 momentissa",
                "Jos kuntoutusraha tai -korotus myönnetään takautuvasti",
                "Jos kuntoutusraha, kuntoutuskorotus tai työkyvyttömyyseläke",
                "Jos työuraeläke myönnetään takautuvasti",
            ],
        ),
        (
            "122",
            "8",
            ["1", "2", "3", "4"],
            [
                "Eläkelaitos voi eläkkeensaajan suostumuksella päättää",
                "Esityksen eläkkeen maksamisesta hyvinvointialueelle voi tehdä",
                "Eläkettä ei saa käyttää vastoin eläkkeensaajan suostumusta",
                "Mitä tässä pykälässä säädetään hyvinvointialueesta",
            ],
        ),
        (
            "205",
            "14",
            ["1", "2", "3", "4"],
            [
                "Eläkelaitoksella ja Eläketurvakeskuksella on oikeus salassapitosäännösten",
                "Annettavia tietoja ovat:",
                "Eläkelaitoksella ja Eläketurvakeskuksella on oikeus antaa 2 momentissa tarkoitettuja tietoja",
                "Tässä pykälässä tarkoitetuissa tilanteissa ei kuitenkaan saa antaa työntekijän terveydentilaa koskevia tietoja",
            ],
        ),
        (
            "70",
            "4",
            ["1", "2", "3", "4", "5"],
            [
                "Eläkkeen perusteena olevaa työansiota määrättäessä otetaan huomioon palkka",
                "Eläkkeen perusteena olevaan työansioon luetaan myös työstä maksettava vastike, joka on osaksi tai kokonaan sovittu hyvitettäväksi",
                "Edellä 1 momentissa tarkoitettuna vastikkeena työstä ei pidetä muun muassa",
                "Edellä 3 momentin 11 kohdassa tarkoitetussa tilanteessa edellytyksenä on lisäksi",
                "Yleisöltä palvelurahaa saavan työntekijän on ilmoitettava työnantajalleen veron perusteena olevan palvelurahan määrä",
            ],
        ),
    )

    for section_num, chapter_num, expected_labels, expected_snippets in cases:
        for state in (
            replay_2006_395_finlex_oracle.replay_fold_state,
            replay_2006_395_finlex_oracle.materialized_state,
        ):
            section = state.find_section(section_num, chapter_num)
            assert section is not None
            subsections = [child for child in section.children if child.kind is IRNodeKind.SUBSECTION]
            assert [child.label for child in subsections] == expected_labels
            assert len(subsections) == len(expected_snippets)
            for subsection, snippet in zip(subsections, expected_snippets, strict=True):
                text = " ".join(irnode_to_text(subsection).split())
                assert snippet in text


def test_validate_replay_products_detects_materialized_tree_invariants() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="1"),
            IRNode(kind=IRNodeKind.SECTION, label="1"),
        ),
    )
    ctx = StatuteContext(
        id="test/1",
        title="Test",
        base_ir=IRNode(kind=IRNodeKind.BODY),
        base_xml_bytes=b"<body/>",
    )
    products = ReplayProducts(
        replay_fold_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        materialized_state=ReplayState(ir=body),
        timelines=None,
        materialization_spec=None,
        source_adjudication=None,
    )

    violations = validate_replay_products(
        ctx,
        products,
        statute_id="test/1",
        deep_materialization_check=False,
    )

    assert "materialized_tree:body: duplicate section:1 (2 times)" in violations


def test_validate_replay_products_detects_fi_label_identity_collisions() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="4a"),
            IRNode(kind=IRNodeKind.SECTION, label="iva"),
        ),
    )
    ctx = StatuteContext(
        id="test/1",
        title="Test",
        base_ir=IRNode(kind=IRNodeKind.BODY),
        base_xml_bytes=b"<body/>",
    )
    products = ReplayProducts(
        replay_fold_state=ReplayState(ir=body),
        materialized_state=ReplayState(ir=body),
        timelines=None,
        materialization_spec=None,
        source_adjudication=None,
    )

    violations = validate_replay_products(
        ctx,
        products,
        statute_id="test/1",
        deep_materialization_check=False,
    )

    assert ("replay_fold_tree:body: label-normalization collision section:4a from labels 4a, iva") in violations
    assert ("materialized_tree:body: label-normalization collision section:4a from labels 4a, iva") in violations


def test_replay_fold_projection_typed_invariants_include_profile_metadata() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CHAPTER, label="1"),),
            ),
        ),
    )
    meta: dict[str, object] = {}

    project_replay_fold(
        ReplayFoldProjectionRequest(
            state=ReplayState(ir=body),
            parent_id="test/1",
            replay_findings=[],
            replay_meta_out=meta,
            replay_print=lambda _message: None,
        )
    )

    rows = cast(list[dict[str, object]], meta["typed_invariant_violations"])
    assert rows[0]["surface"] == "replay_fold_tree"
    assert rows[0]["profile_id"] == "core_structural_tree_all"
    assert rows[0]["kind"] == "unexpected_child_kind"
    profiles = cast(list[dict[str, object]], meta["replay_invariant_profiles"])
    assert profiles == [
        {
            "profile_id": "core_replay_strict_v1",
            "tree_profiles": (
                {
                    "surface": "replay_fold_tree",
                    "profile_id": "core_replay_delta_minimal",
                    "families": ("duplicate_label", "sort_order"),
                },
            ),
            "mutation_accounting": "hard",
            "transition_detectors": (
                "descendant_sibling_loss",
                "same_source_descendant_snapshot_shadow",
            ),
            "timeline_invariants": (
                "temporal_overlap",
                "temporary_overlay",
                "expiry_chain",
                "replay_timeline_robust",
            ),
            "warnings": ("text_duplication", "flattened_sublist_family", "label_sequence_gap"),
            "local_allowance_policy": "frontend_required",
            "local_classifier_policy": "frontend_required",
            "safe_default": "profile_is_declarative_not_replay_authorization",
            "replay_authorization_claims": False,
        }
    ]


def test_validate_replay_products_detects_mixed_hierarchy_products() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="15",
                        children=(IRNode(kind=IRNodeKind.SECTION, label="148"),),
                    ),
                    IRNode(kind=IRNodeKind.SECTION, label="149"),
                ),
            ),
        ),
    )
    ctx = StatuteContext(
        id="test/1",
        title="Test",
        base_ir=IRNode(kind=IRNodeKind.BODY),
        base_xml_bytes=b"<body/>",
    )
    products = ReplayProducts(
        replay_fold_state=ReplayState(ir=body),
        materialized_state=ReplayState(ir=body),
        timelines=None,
        materialization_spec=None,
        source_adjudication=None,
    )

    violations = validate_replay_products(
        ctx,
        products,
        statute_id="test/1",
        deep_materialization_check=False,
    )

    assert "replay_fold_tree:body/hcontainer:?: direct section:149 alongside chapter:15" in violations
    assert "materialized_tree:body/hcontainer:?: direct section:149 alongside chapter:15" in violations
    rows = fi_product_tree_invariant_dicts(
        body,
        structural_product_hierarchical_profile("materialized_tree"),
    )
    assert rows[0]["surface"] == "materialized_tree"
    assert rows[0]["profile_id"] == "core_structural_product_hierarchical"
    assert rows[0]["kind"] == "mixed_hierarchy_child"


def test_validate_replay_products_allows_terminal_fi_commencement_section() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="4",
                        children=(IRNode(kind=IRNodeKind.SECTION, label="22"),),
                    ),
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="23",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="23 §"),
                            IRNode(kind=IRNodeKind.HEADING, text="Voimaantulo"),
                        ),
                    ),
                ),
            ),
        ),
    )
    ctx = StatuteContext(
        id="test/1",
        title="Test",
        base_ir=IRNode(kind=IRNodeKind.BODY),
        base_xml_bytes=b"<body/>",
    )
    products = ReplayProducts(
        replay_fold_state=ReplayState(ir=body),
        materialized_state=ReplayState(ir=body),
        timelines=None,
        materialization_spec=None,
        source_adjudication=None,
    )

    violations = validate_replay_products(
        ctx,
        products,
        statute_id="test/1",
        deep_materialization_check=False,
    )

    assert violations == []


def test_validate_replay_products_still_flags_non_commencement_mixed_section() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="4",
                        children=(IRNode(kind=IRNodeKind.SECTION, label="22"),),
                    ),
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="23",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="23 §"),
                            IRNode(kind=IRNodeKind.HEADING, text="Soveltamisala"),
                        ),
                    ),
                ),
            ),
        ),
    )
    ctx = StatuteContext(
        id="test/1",
        title="Test",
        base_ir=IRNode(kind=IRNodeKind.BODY),
        base_xml_bytes=b"<body/>",
    )
    products = ReplayProducts(
        replay_fold_state=ReplayState(ir=body),
        materialized_state=ReplayState(ir=body),
        timelines=None,
        materialization_spec=None,
        source_adjudication=None,
    )

    violations = validate_replay_products(
        ctx,
        products,
        statute_id="test/1",
        deep_materialization_check=False,
    )

    assert "replay_fold_tree:body/hcontainer:?: direct section:23 alongside chapter:4" in violations


@pytest.mark.slow
def test_2014_527_legal_pit_does_not_leave_reinstated_section_family_at_root() -> None:
    replay = pinned_replay("2014/527", mode="legal_pit", quiet=True)

    violations = validate_replay_products(
        replay.ctx,
        replay.products,
        statute_id="2014/527",
        deep_materialization_check=False,
    )

    assert not any("section:149" in violation for violation in violations)
    assert replay.materialized_state.find_section("149a", "15") is not None
    assert replay.materialized_state.find_section("211b", "20") is not None


def test_2004_1287_legal_pit_receives_outside_continuation_consumed_population(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2004/1287 legal_pit receives when CONTINUATION_CONSUMED neighbours forward.

    Outside+SECTION_SUBREFERENCE beside PARSER_RESIDUAL/CONTINUATION_CONSUMED
    (2022/1313) reaches OutsideFamilyAgreement; the whole-parent Outside
    receiver then agrees. Fail-closed unresolved-beside-ordinary remains pinned
    synthetically elsewhere.
    """


    from farchive import Farchive

    from lawvm.finland import checked_transition_history_ingress_check as ingress_check
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentOutsideCompositionAgreement,
        FinlandParentSourceTerminalKind,
    )
    from lawvm.finland.expression_lane import FinlandExpressionLane
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest
    from lawvm.finland.transparent_store import TransparentCorpusStore

    archive_path = resolve_farchive_path("finlex.farchive")[0]
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    captured: list[FinlandParentOutsideCompositionAgreement] = []
    real_outside = ingress_check.check_finland_parent_outside_composition_receiving

    def capture_outside(**kwargs):
        result = real_outside(**kwargs)
        if type(result) is FinlandParentOutsideCompositionAgreement:
            captured.append(result)
        return result

    monkeypatch.setattr(
        ingress_check,
        "check_finland_parent_outside_composition_receiving",
        capture_outside,
    )

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True), cache_only=True
    )
    try:
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2004/1287",
                mode="legal_pit",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=FinlandExpressionLane.fi_johtolause_sv_body(),
            )
        )
    finally:
        store.close()

    assert replay.products is not None
    assert captured
    receiving = captured[0]
    assert type(receiving) is FinlandParentOutsideCompositionAgreement
    terminals = receiving.candidate.source_terminals
    assert len(terminals) == 7
    assert {terminal.source_work_id for terminal in terminals} >= {"2022/1313"}
    assert all(
        terminal.terminal_kind is FinlandParentSourceTerminalKind.ORDINARY
        for terminal in terminals
    )
    by_id = {terminal.source_work_id: terminal for terminal in terminals}
    assert len(by_id["2022/1313"].operations) == 1
    assert len(by_id["2022/1313"].temporal_events) == 1


@pytest.mark.slow
def test_1958_370_allows_source_authored_final_commencement_section() -> None:
    replay = replay_xml_for_test("1958/370", mode="official_consolidation", quiet=True)

    violations = validate_replay_products(
        replay.ctx,
        replay.products,
        statute_id="1958/370",
        deep_materialization_check=False,
    )

    assert not any("direct section:152 alongside part" in violation for violation in violations)


@pytest.mark.slow
def test_1958_370_reinstated_114_keeps_prior_chapter_scope() -> None:
    replay = replay_xml_for_test("1958/370", mode="legal_pit", quiet=True)

    def has_root_section_114(node: IRNode, chapter_seen: bool = False) -> bool:
        next_chapter_seen = chapter_seen or node.kind is IRNodeKind.CHAPTER
        if node.kind is IRNodeKind.SECTION and node.label == "114":
            return not chapter_seen
        return any(has_root_section_114(child, next_chapter_seen) for child in node.children)

    for state in (replay.replay_fold_state, replay.materialized_state):
        assert state.find_section("114", chapter_num="11", part_num="3") is not None
        assert not has_root_section_114(state.ir)


@pytest.mark.slow
def test_1958_370_retargets_1968_493_stale_body_chapter_scope() -> None:
    failed_ops = []
    replay = replay_xml_for_test("1958/370", mode="legal_pit", quiet=True, failed_ops_out=failed_ops)

    assert failed_ops == []
    for state in (replay.replay_fold_state, replay.materialized_state):
        assert state.find_section("56", chapter_num="7", part_num="2") is not None
        assert state.find_section("58", chapter_num="7", part_num="2") is not None
        assert state.find_section("70", chapter_num="8", part_num="2") is not None
        assert state.find_section("110", chapter_num="11", part_num="3") is not None
        assert state.find_section("56", chapter_num="5", part_num="2") is None
        assert state.find_section("58", chapter_num="5", part_num="2") is None
        assert state.find_section("70", chapter_num="5", part_num="2") is None
        assert state.find_section("110", chapter_num="5", part_num="2") is None


def test_replay_fold_does_not_duplicate_temporary_section_chain_for_1995_1556() -> None:
    replay = pinned_replay("1995/1556", mode="legal_pit", stop_before="2022/439", quiet=True)

    violations = validate_replay_products(
        replay.ctx,
        replay.products,
        statute_id="1995/1556",
        deep_materialization_check=False,
    )

    assert "replay_fold_tree:body/hcontainer:?: duplicate section:5e (2 times)" not in violations


def test_replay_fold_splits_sparse_combined_subsection_replace_for_1991_827() -> None:
    replay = pinned_replay("1991/827", mode="legal_pit", stop_before="1995/1387", quiet=True)

    for state in (replay.replay_fold_state, replay.materialized_state):
        sec6 = state.find_section("6")
        assert sec6 is not None
        sec6_text = irnode_to_text(sec6)
        subsections = [child for child in sec6.children if child.kind is IRNodeKind.SUBSECTION]

        assert [child.label for child in subsections] == ["1", "2", "3"]
        assert sec6_text.count("Edellä 1 momentissa mainitun oikeuden, rajoituksen tai toimenpiteen kirjauksessa") == 1
        assert sec6_text.count("Arvo-osuustilille, jolle jo on kirjattu panttaus") == 1


def test_materialize_pit_preserves_base_schedules() -> None:
    body = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="body"),))
    schedule = IRNode(kind=IRNodeKind.SCHEDULE, label="1", text="schedule text")
    base = IRStatute(
        statute_id="test/schedules",
        title="Schedules",
        body=body,
        supplements=(schedule,),
    )
    timelines = compile_timelines(base, [], base_date="2020-01-01")
    pit = materialize_pit(timelines, "2025-01-01", base=base)

    assert len(pit.supplements) == 1


def test_materialize_pit_drops_zero_day_repeal_placeholder_under_detached_horizon() -> None:
    def _find_section(node: IRNode, label: str) -> IRNode | None:
        for child in node.children:
            if child.kind is IRNodeKind.SECTION and child.label == label:
                return child
            found = _find_section(child, label)
            if found is not None:
                return found
        return None

    base = IRStatute(
        statute_id="test/zero-day-repeal",
        title="Zero-day repeal",
        body=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base 1 §"),)),
    )
    addr = LegalAddress(path=(("section", "1"),))
    timelines = {
        addr: ProvisionTimeline(
            address=addr,
            versions=[
                ProvisionVersion(
                    effective="0000-00-00",
                    enacted="0000-00-00",
                    content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Base 1 §"),
                ),
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2019-12-19",
                    content=IRNode(
                        kind=IRNodeKind.SECTION,
                        label="1",
                        attrs={
                            "lawvm_repeal_placeholder": "1",
                            _MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR: "1",
                        },
                        children=(IRNode(kind=IRNodeKind.NUM, text="1 §"),),
                    ),
                    source=OperationSource(
                        statute_id="2019/1",
                        enacted="2019-12-19",
                        effective="2020-01-01",
                    ),
                ),
            ],
        )
    }

    pit = materialize_pit(
        timelines,
        "9999-12-31",
        base=base,
        expires_as_of="2023-10-01",
    )

    assert _find_section(pit.body, "1") is None


def test_materialize_pit_keeps_non_zero_day_repeal_placeholder_visible_under_detached_horizon() -> None:
    def _find_section(node: IRNode, label: str) -> IRNode | None:
        for child in node.children:
            if child.kind is IRNodeKind.SECTION and child.label == label:
                return child
            found = _find_section(child, label)
            if found is not None:
                return found
        return None

    base = IRStatute(
        statute_id="test/permanent-repeal-placeholder",
        title="Permanent placeholder",
        body=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base 1 §"),)),
    )
    addr = LegalAddress(path=(("section", "1"),))
    timelines = {
        addr: ProvisionTimeline(
            address=addr,
            versions=[
                ProvisionVersion(
                    effective="0000-00-00",
                    enacted="0000-00-00",
                    content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Base 1 §"),
                ),
                ProvisionVersion(
                    effective="2024-01-01",
                    enacted="2023-04-14",
                    content=IRNode(
                        kind=IRNodeKind.SECTION,
                        label="1",
                        attrs={"lawvm_repeal_placeholder": "1"},
                        children=(IRNode(kind=IRNodeKind.NUM, text="1 §"),),
                    ),
                    source=OperationSource(
                        statute_id="2023/741",
                        enacted="2023-04-14",
                        effective="2024-01-01",
                    ),
                ),
            ],
        )
    }

    pit = materialize_pit(
        timelines,
        "9999-12-31",
        base=base,
        expires_as_of="2024-01-01",
    )

    section = _find_section(pit.body, "1")
    assert section is not None
    assert section.attrs.get("lawvm_repeal_placeholder") == "1"


def test_materialize_pit_keeps_marked_repeal_shell_on_detached_as_of_day() -> None:
    """A marked repeal on its effective day stays a visible shell, not inactive."""

    def _find_section(node: IRNode, label: str) -> IRNode | None:
        for child in node.children:
            if child.kind is IRNodeKind.SECTION and child.label == label:
                return child
            found = _find_section(child, label)
            if found is not None:
                return found
        return None

    base = IRStatute(
        statute_id="test/future-repeal-detached",
        title="Future repeal under detached horizon",
        body=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="19", text="Base 19 §"),)),
    )
    addr = LegalAddress(path=(("section", "19"),))
    timelines = {
        addr: ProvisionTimeline(
            address=addr,
            versions=[
                ProvisionVersion(
                    effective="0000-00-00",
                    enacted="0000-00-00",
                    content=IRNode(kind=IRNodeKind.SECTION, label="19", text="Base 19 §"),
                ),
                ProvisionVersion(
                    effective="2006-01-01",
                    enacted="2005-11-11",
                    content=IRNode(
                        kind=IRNodeKind.SECTION,
                        label="19",
                        attrs={
                            "lawvm_repeal_placeholder": "1",
                            _MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR: "1",
                        },
                    ),
                    source=OperationSource(
                        statute_id="2005/886",
                        enacted="2005-11-11",
                        effective="2006-01-01",
                    ),
                ),
            ],
        )
    }

    pit = materialize_pit(
        timelines,
        "2006-01-01",
        base=base,
        expires_as_of="2005-11-11",
    )

    section = _find_section(pit.body, "19")
    assert section is not None
    assert section.attrs.get("lawvm_repeal_placeholder") == "1"
    assert "Base 19" not in (section.text or "")


def test_build_replay_products_accepts_temporal_events_for_materialization() -> None:
    ctx = StatuteContext(
        id="test/temporal-products",
        title="Temporal replay products",
        base_ir=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
        base_xml_bytes=b"<body/>",
    )
    replay_fold_state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    lo_ops = [
        LegalOperation(
            op_id="replace_1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
            group_id="g:fi-replay",
            source=OperationSource(
                statute_id="2010/100",
                enacted="2005-01-01",
                effective="2005-01-01",
            ),
        )
    ]

    products = build_replay_products(
        ctx=ctx,
        statute_id="test/temporal-products",
        replay_fold_state=replay_fold_state,
        lo_ops_out=lo_ops,
        as_of="2011-01-01",
        temporal_events=(
            TemporalEvent(
                event_id="fi:commence",
                group_id="g:fi-replay",
                kind="commence",
                scope=TemporalScope(target_statute="test/temporal-products"),
                effective="2010-01-01",
                source=OperationSource(
                    statute_id="test/temporal-products:source",
                    raw_text="commence",
                    effective="2010-01-01",
                ),
            ),
        ),
    )

    assert products.timelines is not None
    assert len(products.temporal_events) == 1
    assert products.temporal_events[0].source is not None
    assert products.temporal_events[0].source.statute_id == "test/temporal-products:source"
    assert products.temporal_events[0].source.effective == "2010-01-01"
    active = products.timelines[LegalAddress(path=(("section", "1"),))].versions[-1]
    assert active.effective == "2010-01-01"
    assert products.materialized_state.ir.children[0].text == "Updated"


def test_build_replay_products_accepts_lifecycle_events_for_materialization() -> None:
    ctx = StatuteContext(
        id="test/lifecycle-products",
        title="Lifecycle replay products",
        base_ir=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
        base_xml_bytes=b"<body/>",
    )
    replay_fold_state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    lo_ops = [
        LegalOperation(
            op_id="replace_1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
            group_id="g:fi-lifecycle-replay",
            source=OperationSource(
                statute_id="2010/100",
                enacted="2005-01-01",
                effective="2010-01-01",
            ),
        )
    ]
    instrument = SourceInstrumentRef(
        instrument_id="2011/200",
        effective="2010-01-01",
    )
    witness = SourceProvisionRef(
        instrument=instrument,
        path=("voimaantulo",),
        text_excerpt="Tulee voimaan 1.1.2010.",
    )
    effect = EffectRef(
        effect_id="effect:2010/100:replace_1",
        source_instrument=SourceInstrumentRef(instrument_id="2010/100"),
        target_statute="test/lifecycle-products",
        target_address=LegalAddress(path=(("section", "1"),)),
        projection_group_id="g:fi-lifecycle-replay",
    )
    relation = EffectRelation(
        relation_id="relation:2011/200:replace_1:expiry",
        kind="extends_effect_expiry",
        source_provision=witness,
        target_effect=effect,
    )
    lifecycle = EffectLifecycleEvent(
        lifecycle_event_id="life:2011/200:replace_1:expiry",
        kind="change_effect_expiry",
        source_provision=witness,
        effect=effect,
        relation=relation,
        expires="2012-01-01",
        executable=True,
    )

    products = build_replay_products(
        ctx=ctx,
        statute_id="test/lifecycle-products",
        replay_fold_state=replay_fold_state,
        lo_ops_out=lo_ops,
        as_of="2011-01-01",
        source_effects=(effect,),
        effect_relations=(relation,),
        effect_lifecycle_events=(lifecycle,),
    )

    assert products.timelines is not None
    lifecycle_temporal = next(
        event for event in products.temporal_events if event.event_id == "life:2011/200:replace_1:expiry:temporal"
    )
    assert lifecycle_temporal.group_id == "g:fi-lifecycle-replay"
    active = products.timelines[LegalAddress(path=(("section", "1"),))].versions[-1]
    assert active.effective == "2010-01-01"
    assert active.expires == "2012-01-01"
    assert products.materialized_state.ir.children[0].text == "Updated"


def test_replay_products_require_typed_effect_graph_records() -> None:
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))

    with pytest.raises(TypeError, match="temporal_events"):
        ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=None,
            temporal_events=cast(Any, ("temporal:1",)),
        )
    with pytest.raises(TypeError, match="migration_events"):
        ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=None,
            migration_events=cast(Any, ("migration:1",)),
        )
    with pytest.raises(TypeError, match="source_effects"):
        ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=None,
            source_effects=cast(Any, ("effect:1",)),
        )
    with pytest.raises(TypeError, match="effect_relations"):
        ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=None,
            effect_relations=cast(Any, ("relation:1",)),
        )
    with pytest.raises(TypeError, match="effect_lifecycle_events"):
        ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=None,
            effect_lifecycle_events=cast(Any, ("lifecycle:1",)),
        )


def test_replay_products_reject_duplicate_effect_graph_ids() -> None:
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    instrument = SourceInstrumentRef(instrument_id="2020/1")
    witness = SourceProvisionRef(instrument=instrument, path=("1",))
    effect_a = EffectRef(effect_id="effect:1", source_instrument=instrument)
    effect_b = EffectRef(effect_id="effect:1", source_instrument=instrument)
    target_effect = EffectRef(effect_id="effect:target", source_instrument=instrument)
    relation_a = EffectRelation(
        relation_id="relation:1",
        kind="modifies_effect",
        source_provision=witness,
        target_effect=target_effect,
    )
    relation_b = EffectRelation(
        relation_id="relation:1",
        kind="repeals_effect",
        source_provision=witness,
        target_effect=target_effect,
    )
    lifecycle_a = EffectLifecycleEvent(
        lifecycle_event_id="lifecycle:1",
        kind="unresolved_effect_target",
        source_provision=witness,
        executable=False,
    )
    lifecycle_b = EffectLifecycleEvent(
        lifecycle_event_id="lifecycle:1",
        kind="unresolved_effect_target",
        source_provision=witness,
        executable=False,
    )

    with pytest.raises(ValueError, match="duplicate effect_id"):
        ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=None,
            source_effects=(effect_a, effect_b),
        )
    with pytest.raises(ValueError, match="duplicate relation_id"):
        ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=None,
            effect_relations=(relation_a, relation_b),
        )
    with pytest.raises(ValueError, match="duplicate lifecycle_event_id"):
        ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=None,
            effect_lifecycle_events=(lifecycle_a, lifecycle_b),
        )


def test_replay_products_require_closed_effect_graph() -> None:
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    instrument = SourceInstrumentRef(instrument_id="2020/1")
    witness = SourceProvisionRef(instrument=instrument, path=("1",))
    effect = EffectRef(effect_id="effect:1", source_instrument=instrument)
    relation = EffectRelation(
        relation_id="relation:1",
        kind="extends_effect_expiry",
        source_provision=witness,
        target_effect=effect,
    )
    lifecycle = EffectLifecycleEvent(
        lifecycle_event_id="lifecycle:1",
        kind="change_effect_expiry",
        source_provision=witness,
        effect=effect,
        relation=relation,
        expires="2021-01-01",
    )

    with pytest.raises(ValueError, match="missing target_effect"):
        ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=None,
            effect_relations=(relation,),
        )
    with pytest.raises(ValueError, match="missing relation"):
        ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=None,
            source_effects=(effect,),
            effect_lifecycle_events=(lifecycle,),
        )


def test_replay_products_reject_stale_effect_graph_endpoint_records() -> None:
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    instrument = SourceInstrumentRef(instrument_id="2020/1")
    witness = SourceProvisionRef(instrument=instrument, path=("1",))
    graph_effect = EffectRef(
        effect_id="effect:1",
        source_instrument=instrument,
        target_statute="1999/1",
        target_address=LegalAddress(path=(("section", "1"),)),
    )
    stale_effect = EffectRef(
        effect_id="effect:1",
        source_instrument=instrument,
        target_statute="1999/1",
        target_address=LegalAddress(path=(("section", "2"),)),
    )
    relation = EffectRelation(
        relation_id="relation:1",
        kind="extends_effect_expiry",
        source_provision=witness,
        target_effect=stale_effect,
    )
    graph_relation = EffectRelation(
        relation_id="relation:1",
        kind="extends_effect_expiry",
        source_provision=witness,
        target_effect=graph_effect,
    )
    relation_with_detail = EffectRelation(
        relation_id="relation:1",
        kind="extends_effect_expiry",
        source_provision=witness,
        target_effect=graph_effect,
        detail={"note": "stale"},
    )
    lifecycle = EffectLifecycleEvent(
        lifecycle_event_id="lifecycle:1",
        kind="change_effect_expiry",
        source_provision=witness,
        effect=graph_effect,
        relation=relation_with_detail,
        expires="2021-01-01",
    )

    with pytest.raises(ValueError, match="target_effect differs from graph effect"):
        ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=None,
            source_effects=(graph_effect,),
            effect_relations=(relation,),
        )
    with pytest.raises(ValueError, match="relation differs from graph relation"):
        ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=None,
            source_effects=(graph_effect,),
            effect_relations=(graph_relation,),
            effect_lifecycle_events=(lifecycle,),
        )


def test_build_replay_products_requires_explicit_effective_date_for_derived_temporal_events() -> None:
    ctx = StatuteContext(
        id="test/temporal-products-no-fallback",
        title="Temporal replay products without fallback",
        base_ir=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
        base_xml_bytes=b"<body/>",
    )
    replay_fold_state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    lo_ops = [
        LegalOperation(
            op_id="replace_1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
            group_id="g:fi-replay",
            source=OperationSource(
                statute_id="2010/100",
                enacted="2005-01-01",
            ),
        )
    ]

    products = build_replay_products(
        ctx=ctx,
        statute_id="test/temporal-products-no-fallback",
        replay_fold_state=replay_fold_state,
        lo_ops_out=lo_ops,
        as_of="2011-01-01",
    )

    assert products.temporal_events == ()
    assert products.materialized_state.ir.children[0].text == "Base"


def test_build_replay_products_merges_existing_temporal_events_with_synthesized_ops() -> None:
    ctx = StatuteContext(
        id="test/temporal-products-merge",
        title="Temporal replay products merge",
        base_ir=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
        base_xml_bytes=b"<body/>",
    )
    replay_fold_state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    lo_ops = [
        LegalOperation(
            op_id="replace_1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
            group_id="g:replay",
            source=OperationSource(
                statute_id="2010/100",
                enacted="2009-01-01",
                effective="2010-01-01",
            ),
        )
    ]

    products = build_replay_products(
        ctx=ctx,
        statute_id="test/temporal-products-merge",
        replay_fold_state=replay_fold_state,
        lo_ops_out=lo_ops,
        as_of="2011-01-01",
        temporal_events=(
            TemporalEvent(
                event_id="other:set_applicability",
                group_id="g:other",
                kind="set_applicability",
                scope=TemporalScope(target_statute="test/temporal-products-merge"),
                source=OperationSource(statute_id="test/temporal-products-merge:other"),
            ),
        ),
    )

    assert len(products.temporal_events) == 2
    assert products.materialized_state.ir.children[0].text == "Updated"


def test_parent_compiler_temporal_crosswalk_joins_reordered_process_occurrences() -> None:
    """Process terminals may retain expire rows that preparation appends later."""

    from lawvm.core.timeline_results import TimelineParentInputOccurrenceDisposition

    commence = TemporalEvent(
        event_id="fi-temporal:finland-johto:2022/1145:commence",
        kind="commence",
        scope=TemporalScope(target_statute="2011/587"),
        effective="2023-01-01",
        group_id="finland-johto:2022/1145",
    )
    inline_expire = TemporalEvent(
        event_id="fi-temporary:2022/1145:op_0:expire",
        kind="expire",
        scope=TemporalScope(
            target_statute="2011/587",
            exact_addresses=(LegalAddress(path=(("chapter", "15"), ("section", "4a"))),),
        ),
        expires="2033-01-01",
        group_id="finland-temporary:2022/1145",
    )
    lifecycle = TemporalEvent(
        event_id="fi-effect-lifecycle:example:commencement",
        kind="commence",
        scope=TemporalScope(target_statute="2011/587"),
        effective="2020-01-01",
        group_id="fi-effect-lifecycle:example",
    )
    synthesized_expire = TemporalEvent(
        event_id="fi-temporal:finland-johto:2022/1145:expire:chapter:15/section:4a",
        kind="expire",
        scope=TemporalScope(
            target_statute="2011/587",
            exact_addresses=(LegalAddress(path=(("chapter", "15"), ("section", "4a"))),),
        ),
        expires="2033-01-01",
        group_id="finland-johto:2022/1145",
    )
    process_events = ((0, 0, commence), (0, 1, inline_expire))
    prepared_events = (commence, inline_expire, lifecycle, synthesized_expire)
    direct_events = (commence,)

    relation_before, rows = _build_parent_compiler_temporal_event_occurrence_rows(
        prepared_temporal_events=prepared_events,
        process_temporal_events=process_events,
        temporal_events_before_preparation=direct_events,
    )

    assert relation_before == prepared_events
    assert len(rows) == len(prepared_events)
    assert rows[0].source_terminal_index == 0 and rows[0].source_occurrence_index == 0
    assert rows[1].source_terminal_index == 0 and rows[1].source_occurrence_index == 1
    assert rows[1].source_event == inline_expire
    assert rows[2].source_terminal_index is None
    assert rows[3].source_terminal_index is None
    assert all(
        row.disposition is TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED
        and row.source_event == row.prepared_event
        for row in rows
    )


def test_merge_temporal_events_rejects_conflicting_duplicate_event_ids() -> None:
    existing = TemporalEvent(
        event_id="temporal:1",
        group_id="g:1",
        kind="commence",
        scope=TemporalScope(target_statute="1999/1"),
        effective="2020-01-01",
    )
    identical = TemporalEvent(
        event_id="temporal:1",
        group_id="g:1",
        kind="commence",
        scope=TemporalScope(target_statute="1999/1"),
        effective="2020-01-01",
    )
    same_signature = TemporalEvent(
        event_id="temporal:1:alias",
        group_id="g:1",
        kind="commence",
        scope=TemporalScope(target_statute="1999/1"),
        effective="2020-01-01",
    )
    conflicting = TemporalEvent(
        event_id="temporal:1",
        group_id="g:1",
        kind="expire",
        scope=TemporalScope(target_statute="1999/1"),
        expires="2021-01-01",
    )

    assert _merge_temporal_events((existing,), (identical,)) == (existing,)
    assert _merge_temporal_events((existing,), (same_signature,)) == (existing,)
    with pytest.raises(ValueError, match="conflicting duplicate event_id"):
        _merge_temporal_events((existing,), (conflicting,))


def test_retarget_root_node_preserves_existing_num_suffix_for_section() -> None:
    source_node = IRNode(
        kind=IRNodeKind.SECTION,
        label="10",
        text="10 § old ten",
        children=(IRNode(kind=IRNodeKind.NUM, text="10 §"),),
    )

    retargeted = _retarget_root_node(
        source_node,
        LegalAddress(path=(("section", "11"),)),
    )

    assert retargeted.label == "11"
    assert retargeted.children[0].text == "11 §"
    assert retargeted.text == "10 § old ten"


def test_retarget_root_node_preserves_interstitial_label_spacing() -> None:
    source_node = IRNode(
        kind=IRNodeKind.SECTION,
        label="27f",
        children=(IRNode(kind=IRNodeKind.NUM, text="27 f §"),),
    )

    retargeted = _retarget_root_node(
        source_node,
        LegalAddress(path=(("section", "27g"),)),
    )
    mismatched = _retarget_root_node(
        dc_replace(
            source_node,
            children=(IRNode(kind=IRNodeKind.NUM, text="28 f §"),),
        ),
        LegalAddress(path=(("section", "27g"),)),
    )

    assert retargeted.children[0].text == "27 g §"
    assert mismatched.children[0].text == "27g section"


def test_retarget_root_node_updates_subsection_leading_marker() -> None:
    source_node = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="7",
        children=(
            IRNode(
                kind=IRNodeKind.CONTENT,
                text="7. Skyddshjälm får användas till den 31 december 1996.",
            ),
        ),
    )

    retargeted = _retarget_root_node(
        source_node,
        LegalAddress(path=(("subsection", "8"),)),
    )

    assert retargeted.label == "8"
    assert retargeted.children[0].text.startswith("8. Skyddshjälm")


def test_build_replay_products_carries_migration_events() -> None:
    ctx = StatuteContext(
        id="test/migration-products",
        title="Migration replay products",
        base_ir=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
        base_xml_bytes=b"<body/>",
    )
    replay_fold_state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    migration_event = MigrationEvent(
        event_id="mig:test/1:section:1→section:2",
        kind="renumber",
        from_address=LegalAddress(path=(("section", "1"),)),
        to_address=LegalAddress(path=(("section", "2"),)),
        effective="2020-01-01",
        source_statute="2020/1",
    )

    products = build_replay_products(
        ctx=ctx,
        statute_id="test/migration-products",
        replay_fold_state=replay_fold_state,
        lo_ops_out=[],
        migration_events=(migration_event,),
    )

    assert products.migration_events == (migration_event,)
    assert products.identity_ledger.event_count == 1
    resolved = products.identity_ledger.current_address(
        LegalAddress(path=(("section", "1"),)),
        as_of_date="2021-01-01",
    )
    assert resolved == LegalAddress(path=(("section", "2"),))


def test_fi_migration_storage_projection_maps_only_proven_item_aliases() -> None:
    semantic_event = MigrationEvent(
        event_id="mig:test/item:4→item:9",
        kind="renumber",
        from_address=LegalAddress(
            path=(
                ("chapter", "2"),
                ("section", "9"),
                ("subsection", "1"),
                ("item", "4"),
                ("subitem", "a"),
            )
        ),
        to_address=LegalAddress(
            path=(
                ("chapter", "2"),
                ("section", "9"),
                ("subsection", "1"),
                ("item", "9"),
                ("subitem", "a"),
            )
        ),
        effective="2020-01-01",
        source_statute="2020/1",
    )
    ir_native_event = MigrationEvent(
        event_id="mig:test/paragraph:1→paragraph:2",
        kind="renumber",
        from_address=LegalAddress(path=(("section", "1"), ("paragraph", "1"))),
        to_address=LegalAddress(path=(("section", "1"), ("paragraph", "2"))),
        effective="2020-01-01",
        source_statute="2020/1",
    )

    projected = _project_fi_migration_events_to_ir_storage(
        (semantic_event, ir_native_event)
    )

    assert projected[0].from_address.path == (
        ("chapter", "2"),
        ("section", "9"),
        ("subsection", "1"),
        ("paragraph", "4"),
        ("subparagraph", "a"),
    )
    assert projected[0].to_address.path[-2:] == (
        ("paragraph", "9"),
        ("subparagraph", "a"),
    )
    assert projected[0].event_id == semantic_event.event_id
    assert projected[0].source_statute == semantic_event.source_statute
    # A pre-existing IR-native event is not reverse-inferred into semantic
    # ``item`` vocabulary merely because it is consumed by the FI frontend.
    assert projected[1] == ir_native_event


def test_rekey_timelines_prefers_destination_native_lineage_over_migrated_source_history() -> None:
    source_addr = LegalAddress(path=(("section", "5"),))
    destination_addr = LegalAddress(path=(("section", "159"),))
    timelines = {
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2020-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="5 § old lineage"),
                    source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
                )
            ],
        ),
        destination_addr: ProvisionTimeline(
            address=destination_addr,
            versions=[
                ProvisionVersion(
                    effective="2019-04-01",
                    enacted="2019-04-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="159", text="159 § native lineage"),
                    source=OperationSource(statute_id="2019/371", effective="2019-04-01"),
                )
            ],
        ),
    }
    migration_event = MigrationEvent(
        event_id="mig:test/section:5→section:159",
        kind="renumber",
        from_address=source_addr,
        to_address=destination_addr,
        effective="2020-01-01",
        source_statute="2020/1",
    )

    rekeyed = _rekey_timelines_with_migration_events(
        timelines,
        (migration_event,),
        as_of="2025-01-01",
    )

    assert set(rekeyed) == {destination_addr}
    destination_versions = rekeyed[destination_addr].versions
    assert len(destination_versions) == 1
    assert destination_versions[0].content is not None
    assert destination_versions[0].content.text == "159 § native lineage"


def test_renumber_source_prefix_predicate_reuses_cached_normalized_path(monkeypatch) -> None:
    import lawvm.finland.migration_ledger as migration_ledger

    calls = 0
    real_normalize_address_path = migration_ledger.normalize_address_path

    def counted_normalize_address_path(path):
        nonlocal calls
        calls += 1
        return real_normalize_address_path(path)

    path = (("part", "III"), ("chapter", "2"), ("section", "5"))
    renumber_sources = frozenset({(("part", "3"),)})
    _renumber_source_prefix_may_match_cached.cache_clear()
    real_normalize_address_path.cache_clear()
    monkeypatch.setattr(
        migration_ledger,
        "normalize_address_path",
        counted_normalize_address_path,
    )
    try:
        assert _renumber_source_prefix_may_match_cached(path, renumber_sources)
        assert _renumber_source_prefix_may_match_cached(tuple(path), renumber_sources)
        assert calls == 1
    finally:
        _renumber_source_prefix_may_match_cached.cache_clear()
        real_normalize_address_path.cache_clear()


def test_rekey_timelines_walks_migration_chains_across_distinct_waves_regardless_of_input_order() -> None:
    source_addr = LegalAddress(path=(("section", "5"),))
    destination_addr = LegalAddress(path=(("section", "159"),))
    final_addr = LegalAddress(path=(("section", "159a"),))
    timelines = {
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2020-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="old lineage"),
                    source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
                )
            ],
        ),
    }
    first = MigrationEvent(
        event_id="mig:test/section:5→section:159",
        kind="renumber",
        from_address=source_addr,
        to_address=destination_addr,
        effective="2020-01-01",
        source_statute="2020/1",
    )
    second = MigrationEvent(
        event_id="mig:test/section:159→section:159a",
        kind="renumber",
        from_address=destination_addr,
        to_address=final_addr,
        effective="2021-01-01",
        source_statute="2021/1",
    )

    forward = _rekey_timelines_with_migration_events(
        timelines,
        (first, second),
        as_of="2025-01-01",
    )
    reverse = _rekey_timelines_with_migration_events(
        timelines,
        (second, first),
        as_of="2025-01-01",
    )

    assert set(forward) == {final_addr}
    assert set(reverse) == {final_addr}


def test_rekey_timelines_composes_two_witnessed_suffix_waves_without_losing_inserts() -> None:
    """Two same-date ordered-list inserts retain both wave-owned members."""

    def address(label: int) -> LegalAddress:
        return LegalAddress(
            path=(
                ("section", "1"),
                ("subsection", "1"),
                ("paragraph", str(label)),
            )
        )

    def version(
        *,
        label: int,
        text: str,
        sequence: int,
        source_statute: str,
        tombstone: bool = False,
    ) -> ProvisionVersion:
        content = None
        if not tombstone:
            content = IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label=str(label),
                text=text,
            )
        effective = "0000-00-00" if sequence == 0 else "2020-01-01"
        return ProvisionVersion(
            effective=effective,
            enacted=effective,
            content=content,
            source=(
                None
                if sequence == 0
                else OperationSource(
                    statute_id=source_statute,
                    effective=effective,
                )
            ),
            operation_sequence=sequence,
            content_hash=irnode_content_hash(content),
        )

    # The raw compiler frame contains both waves at their pre-act labels.  A
    # same-rank migration tombstone accompanies each incoming snapshot.
    timelines = {
        address(2): ProvisionTimeline(
            address=address(2),
            versions=(
                version(label=2, text="A", sequence=0, source_statute="base"),
                version(label=2, text="X", sequence=1, source_statute="wave-1"),
            ),
        ),
        address(3): ProvisionTimeline(
            address=address(3),
            versions=(
                version(label=3, text="B", sequence=0, source_statute="base"),
                version(label=3, text="A", sequence=1, source_statute="wave-1"),
                version(label=3, text="", sequence=1, source_statute="wave-1", tombstone=True),
                version(label=3, text="", sequence=2, source_statute="wave-2", tombstone=True),
                version(label=3, text="Y", sequence=2, source_statute="wave-2"),
            ),
        ),
        address(4): ProvisionTimeline(
            address=address(4),
            versions=(
                version(label=4, text="C", sequence=0, source_statute="base"),
                version(label=4, text="B", sequence=1, source_statute="wave-1"),
                version(label=4, text="", sequence=1, source_statute="wave-1", tombstone=True),
            ),
        ),
        address(5): ProvisionTimeline(
            address=address(5),
            versions=(
                version(label=5, text="D", sequence=0, source_statute="base"),
                version(label=5, text="C", sequence=1, source_statute="wave-1"),
                version(label=5, text="", sequence=1, source_statute="wave-1", tombstone=True),
            ),
        ),
        address(6): ProvisionTimeline(
            address=address(6),
            versions=(version(label=6, text="E", sequence=0, source_statute="base"),),
        ),
    }

    def suffix_event(
        *,
        source: int,
        destination: int,
        owner: str,
        sequence: int,
    ) -> MigrationEvent:
        return MigrationEvent(
            event_id=f"{owner}:{source}->{destination}",
            kind="renumber",
            from_address=address(source),
            to_address=address(destination),
            effective="2020-01-01",
            source_statute=owner,
            witness=SourcePathology(
                code="FI_ITEM_INSERT_SUFFIX_RENUMBER",
                message="ordered-list suffix migration",
                detail={
                    "recovery_kind": RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER,
                    "owner_op_id": owner,
                    "owner_operation_sequence": sequence,
                },
            ),
        )

    events = tuple(
        suffix_event(source=n, destination=n + 1, owner="wave-1", sequence=1)
        for n in (2, 3, 4)
    ) + tuple(
        suffix_event(source=n, destination=n + 1, owner="wave-2", sequence=2)
        for n in (3, 4, 5)
    )

    rekeyed = _rekey_timelines_with_migration_events(
        timelines,
        events,
        as_of="2025-01-01",
    )

    def selected_text(label: int) -> str | None:
        selected = select_active_version(
            rekeyed[address(label)],
            "2025-01-01",
        )
        return irnode_to_text(selected.content) if selected and selected.content else None

    assert selected_text(2) == "X"
    assert selected_text(3) == "Y"
    assert selected_text(4) == "A"
    assert selected_text(5) == "B"
    assert selected_text(6) == "C"


def test_rekey_timelines_native_rebirth_same_wave_chain_does_not_double_migrate() -> None:
    source_addr = LegalAddress(path=(("section", "10"),))
    destination_addr = LegalAddress(path=(("section", "11"),))
    timelines = {
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="0000-00-00",
                    enacted="0000-00-00",
                    content=IRNode(kind=IRNodeKind.SECTION, label="10", text="10 § old lineage"),
                    source=None,
                ),
                ProvisionVersion(
                    effective="1992-10-01",
                    enacted="1992-10-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="10", text="10 § native rebirth"),
                    source=OperationSource(statute_id="1992/878", effective="1992-10-01"),
                ),
            ],
        ),
    }
    same_wave = (
        MigrationEvent(
            event_id="mig:test/9-10",
            kind="renumber",
            from_address=LegalAddress(path=(("section", "9"),)),
            to_address=LegalAddress(path=(("section", "10"),)),
            effective="1992-10-01",
            source_statute="1992/878",
        ),
        MigrationEvent(
            event_id="mig:test/10-11",
            kind="renumber",
            from_address=source_addr,
            to_address=destination_addr,
            effective="1992-10-01",
            source_statute="1992/878",
        ),
        MigrationEvent(
            event_id="mig:test/11-12",
            kind="renumber",
            from_address=destination_addr,
            to_address=LegalAddress(path=(("section", "12"),)),
            effective="1992-10-01",
            source_statute="1992/878",
        ),
    )

    rekeyed = _rekey_timelines_with_migration_events(
        timelines,
        same_wave,
        as_of="2025-01-01",
    )

    assert set(rekeyed) == {source_addr, destination_addr}
    destination_versions = rekeyed[destination_addr].versions
    assert len(destination_versions) == 1
    assert destination_versions[0].content is not None
    assert destination_versions[0].content.label == "11"
    assert destination_versions[0].source is None

    source_versions = rekeyed[source_addr].versions
    assert len(source_versions) == 1
    assert source_versions[0].content is not None
    assert source_versions[0].content.label == "10"
    assert source_versions[0].source is not None
    assert source_versions[0].source.statute_id == "1992/878"


def test_rekey_timelines_same_wave_incoming_prefix_does_not_double_migrate_sibling_source() -> None:
    address = LegalAddress(path=(("part", "7"), ("chapter", "32"), ("section", "268")))
    timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=[
                ProvisionVersion(
                    effective="2020-06-01",
                    enacted="2018-08-10",
                    content=IRNode(kind=IRNodeKind.SECTION, label="268", text="268 §"),
                    source=OperationSource(statute_id="2018/731", effective="2020-06-01"),
                ),
            ],
        ),
    }
    same_wave = (
        MigrationEvent(
            event_id="mig:2019/371:part6-part7",
            kind="renumber",
            from_address=LegalAddress(path=(("part", "6"),)),
            to_address=LegalAddress(path=(("part", "7"),)),
            effective="2019-04-01",
            source_statute="2019/371",
        ),
        MigrationEvent(
            event_id="mig:2019/371:part7-part8",
            kind="renumber",
            from_address=LegalAddress(path=(("part", "7"),)),
            to_address=LegalAddress(path=(("part", "8"),)),
            effective="2019-04-01",
            source_statute="2019/371",
        ),
    )

    rekeyed = _rekey_timelines_with_migration_events(
        timelines,
        same_wave,
        as_of="2025-01-01",
    )

    assert set(rekeyed) == {address}


def test_rekey_timelines_post_renumber_descendant_stays_with_native_source_lineage() -> None:
    source_addr = LegalAddress(path=(("section", "10"), ("subsection", "2")))
    destination_addr = LegalAddress(path=(("section", "11"), ("subsection", "2")))
    timelines = {
        LegalAddress(path=(("section", "10"),)): ProvisionTimeline(
            address=LegalAddress(path=(("section", "10"),)),
            versions=[
                ProvisionVersion(
                    effective="0000-00-00",
                    enacted="0000-00-00",
                    content=IRNode(kind=IRNodeKind.SECTION, label="10", text="historical section 10"),
                    source=None,
                ),
                ProvisionVersion(
                    effective="1992-10-01",
                    enacted="1992-10-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="10", text="native rebirth section 10"),
                    source=OperationSource(statute_id="1992/878", effective="1992-10-01"),
                ),
            ],
        ),
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="1992-12-09",
                    enacted="1992-12-09",
                    content=IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="native descendant"),
                    source=OperationSource(statute_id="1992/1195", effective="1992-12-09"),
                ),
            ],
        ),
    }
    same_wave = (
        MigrationEvent(
            event_id="mig:test/10-11",
            kind="renumber",
            from_address=LegalAddress(path=(("section", "10"),)),
            to_address=LegalAddress(path=(("section", "11"),)),
            effective="1992-10-01",
            source_statute="1992/878",
        ),
        MigrationEvent(
            event_id="mig:test/11-12",
            kind="renumber",
            from_address=LegalAddress(path=(("section", "11"),)),
            to_address=LegalAddress(path=(("section", "12"),)),
            effective="1992-10-01",
            source_statute="1992/878",
        ),
    )

    rekeyed = _rekey_timelines_with_migration_events(
        timelines,
        same_wave,
        as_of="2025-01-01",
    )

    assert set(rekeyed) == {
        LegalAddress(path=(("section", "10"),)),
        LegalAddress(path=(("section", "11"),)),
        source_addr,
    }
    versions = rekeyed[source_addr].versions
    assert len(versions) == 1
    assert versions[0].content is not None
    assert versions[0].content.label == "2"
    assert destination_addr not in rekeyed


def test_rekey_timelines_rewrites_root_num_child_for_migrated_section() -> None:
    source_addr = LegalAddress(path=(("section", "5"),))
    destination_addr = LegalAddress(path=(("section", "159"),))
    timelines = {
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2020-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SECTION,
                        label="5",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="5 §"),
                            IRNode(kind=IRNodeKind.HEADING, text="Heading"),
                        ),
                    ),
                    source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
                )
            ],
        ),
    }
    migration_event = MigrationEvent(
        event_id="mig:test/section:5→section:159",
        kind="renumber",
        from_address=source_addr,
        to_address=destination_addr,
        effective="2020-01-01",
        source_statute="2020/1",
    )

    rekeyed = _rekey_timelines_with_migration_events(
        timelines,
        (migration_event,),
        as_of="2025-01-01",
    )

    migrated = rekeyed[destination_addr].versions[0].content
    assert migrated is not None
    assert migrated.label == "159"
    assert migrated.children[0].text == "159 §"


def test_rekey_timelines_merges_ancestor_only_migration_into_native_destination_lineage() -> None:
    source_addr = LegalAddress(path=(("part", "III"), ("chapter", "2"), ("section", "159")))
    destination_addr = LegalAddress(path=(("part", "4"), ("chapter", "18"), ("section", "159")))
    timelines = {
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="2020-12-30",
                    enacted="2020-12-30",
                    content=IRNode(
                        kind=IRNodeKind.SECTION,
                        label="159",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="159 §"),
                            IRNode(kind=IRNodeKind.HEADING, text="Updated heading"),
                        ),
                    ),
                    source=OperationSource(statute_id="2020/1256", effective="2020-12-30"),
                )
            ],
        ),
        destination_addr: ProvisionTimeline(
            address=destination_addr,
            versions=[
                ProvisionVersion(
                    effective="2019-04-01",
                    enacted="2019-04-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="159", text="native lineage"),
                    source=OperationSource(statute_id="2019/371", effective="2019-04-01"),
                )
            ],
        ),
    }
    migration_event = MigrationEvent(
        event_id="mig:test/III/2/159→IV/18/159",
        kind="renumber",
        from_address=LegalAddress(path=(("part", "III"), ("chapter", "2"))),
        to_address=LegalAddress(path=(("part", "4"), ("chapter", "18"))),
        effective="2020-12-30",
        source_statute="2020/1256",
    )

    rekeyed = _rekey_timelines_with_migration_events(
        timelines,
        (migration_event,),
        as_of="2025-01-01",
    )

    destination_versions = rekeyed[destination_addr].versions
    assert len(destination_versions) == 2
    assert destination_versions[-1].source is not None
    assert destination_versions[-1].source.statute_id == "2020/1256"


def test_rekey_timelines_same_wave_incoming_section_still_follows_ancestor_migration() -> None:
    source_addr = LegalAddress(path=(("part", "3"), ("chapter", "2"), ("section", "159")))
    destination_addr = LegalAddress(path=(("part", "4"), ("chapter", "18"), ("section", "159")))
    part_addr = LegalAddress(path=(("part", "3"),))
    timelines = {
        part_addr: ProvisionTimeline(
            address=part_addr,
            versions=[
                ProvisionVersion(
                    effective="0000-00-00",
                    enacted="0000-00-00",
                    content=IRNode(kind=IRNodeKind.PART, label="3", text="part 3 before"),
                    source=None,
                ),
                ProvisionVersion(
                    effective="2019-04-01",
                    enacted="2019-04-01",
                    content=IRNode(kind=IRNodeKind.PART, label="3", text="part 3 same-wave version"),
                    source=OperationSource(statute_id="2019/371", effective="2019-04-01"),
                ),
            ],
        ),
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="2019-04-01",
                    enacted="2019-04-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="159", text="159 § migrated same-wave section"),
                    source=OperationSource(statute_id="2019/371", effective="2019-04-01"),
                ),
            ],
        ),
    }
    events = (
        MigrationEvent(
            event_id="mig:2019/371:part3/chapter2/section5-section159",
            kind="renumber",
            from_address=LegalAddress(path=(("part", "3"), ("chapter", "2"), ("section", "5"))),
            to_address=source_addr,
            effective="2019-04-01",
            source_statute="2019/371",
        ),
        MigrationEvent(
            event_id="mig:2019/371:part3-part4",
            kind="renumber",
            from_address=part_addr,
            to_address=LegalAddress(path=(("part", "4"),)),
            effective="2019-04-01",
            source_statute="2019/371",
        ),
        MigrationEvent(
            event_id="mig:2020/1256:part4/chapter2-chapter18",
            kind="renumber",
            from_address=LegalAddress(path=(("part", "4"), ("chapter", "2"))),
            to_address=LegalAddress(path=(("part", "4"), ("chapter", "18"))),
            effective="2021-02-01",
            source_statute="2020/1256",
        ),
    )

    rekeyed = _rekey_timelines_with_migration_events(
        timelines,
        events,
        as_of="2026-01-01",
    )

    assert destination_addr in rekeyed
    assert source_addr not in rekeyed
    versions = rekeyed[destination_addr].versions
    assert len(versions) == 1
    assert versions[0].source is not None
    assert versions[0].source.statute_id == "2019/371"


def test_select_pit_lineage_inputs_prefers_rekeyed_native_rebirth_over_scope_changing_migration() -> None:
    source_addr = LegalAddress(path=(("chapter", "1"), ("section", "5")))
    raw_destination_addr = LegalAddress(path=(("part", "I"), ("chapter", "2"), ("section", "5")))
    destination_addr = LegalAddress(path=(("part", "1"), ("chapter", "2"), ("section", "5")))
    raw_timelines = {
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="0000-00-00",
                    enacted="0000-00-00",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="5 § historical lineage"),
                    source=None,
                ),
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2020-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="5 § native rebirth"),
                    source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
                ),
            ],
        ),
        raw_destination_addr: ProvisionTimeline(
            address=raw_destination_addr,
            versions=[
                ProvisionVersion(
                    effective="2019-01-01",
                    enacted="2019-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="5 § native destination lineage"),
                    source=OperationSource(statute_id="2019/1", effective="2019-01-01"),
                ),
            ],
        ),
    }
    migration_event = MigrationEvent(
        event_id="mig:test/ch1-5→partI-ch2-5",
        kind="renumber",
        from_address=LegalAddress(path=(("chapter", "1"),)),
        to_address=LegalAddress(path=(("part", "I"), ("chapter", "2"))),
        effective="2020-01-01",
        source_statute="2020/1",
    )

    rekeyed_timelines = _rekey_timelines_with_migration_events(
        raw_timelines,
        (migration_event,),
        as_of="2025-01-01",
    )
    lineage_decision = _select_pit_lineage_inputs(
        raw_timelines,
        rekeyed_timelines,
        (migration_event,),
        as_of="2025-01-01",
    )

    assert len(migration_event.from_address.path) != len(migration_event.to_address.path)
    assert dict(lineage_decision.timelines) == rekeyed_timelines
    assert lineage_decision.timeline_source == "rekeyed"
    assert lineage_decision.lineage_plan.migration_events == (migration_event,)
    assert lineage_decision.lineage_plan.mode == "rekeyed_only"
    assert lineage_decision.reason == "native_rebirth_after_renumber"
    assert set(lineage_decision.timelines) == {source_addr, destination_addr}

    source_versions = lineage_decision.timelines[source_addr].versions
    assert len(source_versions) == 1
    assert source_versions[0].source is not None
    assert source_versions[0].source.statute_id == "2020/1"

    destination_versions = lineage_decision.timelines[destination_addr].versions
    assert len(destination_versions) == 2
    assert destination_versions[0].source is None
    assert destination_versions[1].source is not None
    assert destination_versions[1].source.statute_id == "2019/1"


def test_select_pit_lineage_inputs_keeps_rekeyed_with_migrations_for_leaf_stable_scope_renumber() -> None:
    source_addr = LegalAddress(path=(("chapter", "1"), ("section", "5")))
    raw_destination_addr = LegalAddress(path=(("part", "I"), ("chapter", "2"), ("section", "5")))
    destination_addr = LegalAddress(path=(("part", "1"), ("chapter", "2"), ("section", "5")))
    raw_timelines = {
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2020-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="5 § migrated lineage"),
                    source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
                ),
            ],
        ),
        raw_destination_addr: ProvisionTimeline(
            address=raw_destination_addr,
            versions=[
                ProvisionVersion(
                    effective="2019-01-01",
                    enacted="2019-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="5 § native destination lineage"),
                    source=OperationSource(statute_id="2019/1", effective="2019-01-01"),
                ),
            ],
        ),
    }
    migration_event = MigrationEvent(
        event_id="mig:test/ch1-5→partI-ch2-5",
        kind="renumber",
        from_address=LegalAddress(path=(("chapter", "1"),)),
        to_address=LegalAddress(path=(("part", "I"), ("chapter", "2"))),
        effective="2020-01-01",
        source_statute="2020/1",
    )

    rekeyed_timelines = _rekey_timelines_with_migration_events(
        raw_timelines,
        (migration_event,),
        as_of="2025-01-01",
    )
    lineage_decision = _select_pit_lineage_inputs(
        raw_timelines,
        rekeyed_timelines,
        (migration_event,),
        as_of="2025-01-01",
    )

    assert dict(lineage_decision.timelines) == rekeyed_timelines
    assert lineage_decision.timeline_source == "rekeyed"
    assert lineage_decision.lineage_plan.migration_events == (migration_event,)
    assert lineage_decision.lineage_plan.mode == "rekeyed_with_migrations"
    assert lineage_decision.reason == "leaf_stable_scope_renumber"
    assert set(lineage_decision.timelines) == {destination_addr}

    active = select_active_version(lineage_decision.timelines[destination_addr], as_of="2025-01-01")
    assert active is not None
    assert active.source is not None
    assert active.source.statute_id == "2020/1"
    assert active.content is not None
    assert "migrated lineage" in irnode_to_text(active.content)


def test_select_pit_lineage_inputs_keeps_rekeyed_with_migrations_for_noncolliding_scope_renumber() -> None:
    source_addr = LegalAddress(path=(("section", "5"),))
    destination_addr = LegalAddress(path=(("chapter", "2"), ("section", "7")))
    raw_timelines = {
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="2001-01-01",
                    enacted="2001-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="migrated lineage"),
                    source=OperationSource(statute_id="2001/1", effective="2001-01-01"),
                ),
            ],
        ),
    }
    migration_event = MigrationEvent(
        event_id="mig:test:5->2/7",
        kind="renumber",
        from_address=source_addr,
        to_address=destination_addr,
        effective="2001-01-01",
        source_statute="2001/1",
    )

    rekeyed_timelines = _rekey_timelines_with_migration_events(
        raw_timelines,
        (migration_event,),
        as_of="2002-01-01",
    )
    lineage_decision = _select_pit_lineage_inputs(
        raw_timelines,
        rekeyed_timelines,
        (migration_event,),
        as_of="2002-01-01",
    )

    assert dict(lineage_decision.timelines) == rekeyed_timelines
    assert lineage_decision.timeline_source == "rekeyed"
    assert lineage_decision.lineage_plan.migration_events == (migration_event,)
    assert lineage_decision.lineage_plan.mode == "rekeyed_with_migrations"
    assert lineage_decision.reason == "default_migration_projection"
    assert set(lineage_decision.timelines) == {destination_addr}

    active = select_active_version(lineage_decision.timelines[destination_addr], as_of="2002-01-01")
    assert active is not None
    assert active.source is not None
    assert active.source.statute_id == "2001/1"
    assert active.content is not None
    assert active.content.label == "7"
    assert "migrated lineage" in irnode_to_text(active.content)


def test_select_pit_lineage_inputs_keeps_rekeyed_with_migrations_for_noncolliding_scope_move() -> None:
    source_addr = LegalAddress(path=(("section", "5"),))
    destination_addr = LegalAddress(path=(("chapter", "2"), ("section", "7")))
    raw_timelines = {
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="2001-01-01",
                    enacted="2001-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="moved lineage"),
                    source=OperationSource(statute_id="2001/1", effective="2001-01-01"),
                ),
            ],
        ),
    }
    migration_event = MigrationEvent(
        event_id="mig:test:move:5->2/7",
        kind="move",
        from_address=source_addr,
        to_address=destination_addr,
        effective="2001-01-01",
        source_statute="2001/1",
    )

    rekeyed_timelines = _rekey_timelines_with_migration_events(
        raw_timelines,
        (migration_event,),
        as_of="2002-01-01",
    )
    lineage_decision = _select_pit_lineage_inputs(
        raw_timelines,
        rekeyed_timelines,
        (migration_event,),
        as_of="2002-01-01",
    )

    assert dict(lineage_decision.timelines) == rekeyed_timelines
    assert lineage_decision.timeline_source == "rekeyed"
    assert lineage_decision.lineage_plan.migration_events == (migration_event,)
    assert lineage_decision.lineage_plan.mode == "rekeyed_with_migrations"
    assert lineage_decision.reason == "default_migration_projection"
    assert set(lineage_decision.timelines) == {destination_addr}

    active = select_active_version(lineage_decision.timelines[destination_addr], as_of="2002-01-01")
    assert active is not None
    assert active.source is not None
    assert active.source.statute_id == "2001/1"
    assert active.content is not None
    assert active.content.label == "7"
    assert "moved lineage" in irnode_to_text(active.content)


def test_select_pit_lineage_inputs_ignores_future_scope_move_when_choosing_current_pit_lineage_inputs() -> None:
    source_addr = LegalAddress(path=(("section", "5"),))
    destination_addr = LegalAddress(path=(("chapter", "2"), ("section", "7")))
    raw_timelines = {
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="2001-01-01",
                    enacted="2001-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="moved lineage"),
                    source=OperationSource(statute_id="2001/1", effective="2001-01-01"),
                ),
            ],
        ),
    }
    migration_event = MigrationEvent(
        event_id="mig:test:move:5->2/7:future",
        kind="move",
        from_address=source_addr,
        to_address=destination_addr,
        effective="2005-01-01",
        source_statute="2005/1",
    )

    rekeyed_timelines = _rekey_timelines_with_migration_events(
        raw_timelines,
        (migration_event,),
        as_of="2004-01-01",
    )
    lineage_decision = _select_pit_lineage_inputs(
        raw_timelines,
        rekeyed_timelines,
        (migration_event,),
        as_of="2004-01-01",
    )

    assert dict(lineage_decision.timelines) == rekeyed_timelines
    assert lineage_decision.timeline_source == "rekeyed"
    assert lineage_decision.lineage_plan.migration_events == (migration_event,)
    assert lineage_decision.lineage_plan.mode == "rekeyed_with_migrations"
    assert lineage_decision.reason == "default_migration_projection"
    assert set(lineage_decision.timelines) == {source_addr}

    active = select_active_version(lineage_decision.timelines[source_addr], as_of="2004-01-01")
    assert active is not None
    assert active.source is not None
    assert active.source.statute_id == "2001/1"
    assert active.content is not None
    assert "moved lineage" in irnode_to_text(active.content)


def test_select_pit_lineage_inputs_reports_destination_occupancy_collision_for_scope_move() -> None:
    source_addr = LegalAddress(path=(("section", "5"),))
    destination_addr = LegalAddress(path=(("chapter", "2"), ("section", "7")))
    raw_timelines = {
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="2001-01-01",
                    enacted="2001-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="moved lineage"),
                    source=OperationSource(statute_id="2001/1", effective="2001-01-01"),
                ),
            ],
        ),
        destination_addr: ProvisionTimeline(
            address=destination_addr,
            versions=[
                ProvisionVersion(
                    effective="1999-01-01",
                    enacted="1999-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="7", text="native destination lineage"),
                    source=OperationSource(statute_id="1999/1", effective="1999-01-01"),
                ),
            ],
        ),
    }
    migration_event = MigrationEvent(
        event_id="mig:test:move:5->2/7:occupied",
        kind="move",
        from_address=source_addr,
        to_address=destination_addr,
        effective="2001-01-01",
        source_statute="2001/1",
    )

    rekeyed_timelines = _rekey_timelines_with_migration_events(
        raw_timelines,
        (migration_event,),
        as_of="2002-01-01",
    )
    lineage_decision = _select_pit_lineage_inputs(
        raw_timelines,
        rekeyed_timelines,
        (migration_event,),
        as_of="2002-01-01",
    )

    assert dict(lineage_decision.timelines) == raw_timelines
    assert lineage_decision.timeline_source == "raw"
    assert lineage_decision.lineage_plan.migration_events == (migration_event,)
    assert lineage_decision.lineage_plan.mode == "raw_with_migrations"
    assert lineage_decision.reason == "destination_occupancy_collision"


def test_classify_finland_lineage_bridge_reports_native_rebirth_after_renumber() -> None:
    source_addr = LegalAddress(path=(("chapter", "1"), ("section", "5")))
    destination_addr = LegalAddress(path=(("part", "1"), ("chapter", "2"), ("section", "5")))
    raw_timelines = {
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="2019-01-01",
                    enacted="2019-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="5 § old lineage"),
                    source=OperationSource(statute_id="2019/1", effective="2019-01-01"),
                ),
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2020-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="5 § native rebirth"),
                    source=OperationSource(statute_id="2020/1", effective="2020-01-01"),
                ),
            ],
        ),
        destination_addr: ProvisionTimeline(address=destination_addr, versions=[]),
    }
    migration_event = MigrationEvent(
        event_id="mig:test/ch1-5→part1-ch2-5",
        kind="renumber",
        from_address=LegalAddress(path=(("chapter", "1"),)),
        to_address=LegalAddress(path=(("part", "1"), ("chapter", "2"))),
        effective="2020-01-01",
        source_statute="2020/1",
    )

    classification = _classify_finland_lineage_bridge(
        raw_timelines,
        (migration_event,),
        as_of="2025-01-01",
    )

    assert classification == FinlandLineageBridgeClassification(
        native_rebirth_after_renumber=True,
        leaf_stable_scope_renumber=True,
        active_scope_changing=True,
        noncolliding_scope_migrations=False,
        destination_occupancy_collision=True,
    )


def test_replay_xml_exposes_finland_lineage_bridge_classification(
    replay_2009_953_legal_pit: ReplayResult,
) -> None:
    assert replay_2009_953_legal_pit.materialization_spec is not None
    bridge_classification = replay_2009_953_legal_pit.materialization_spec.bridge_classification
    assert bridge_classification == FinlandLineageBridgeClassification(
        native_rebirth_after_renumber=True,
        leaf_stable_scope_renumber=False,
        active_scope_changing=False,
        noncolliding_scope_migrations=False,
        destination_occupancy_collision=False,
    )


def test_materialize_pit_ex_rejects_both_lineage_plan_and_migration_events() -> None:
    addr = LegalAddress(path=(("section", "5"),))
    migration_event = MigrationEvent(
        event_id="mig:test:5->7",
        kind="move",
        from_address=addr,
        to_address=LegalAddress(path=(("section", "7"),)),
        effective="2001-01-01",
        source_statute="2001/1",
    )
    timelines = {
        addr: ProvisionTimeline(
            address=addr,
            versions=[
                ProvisionVersion(
                    effective="2001-01-01",
                    enacted="2001-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="text"),
                    source=OperationSource(statute_id="2001/1", effective="2001-01-01"),
                ),
            ],
        ),
    }

    with pytest.raises(ValueError, match="either lineage_plan or migration_events"):
        materialize_pit_ex(
            timelines,
            "2002-01-01",
            migration_events=(migration_event,),
            lineage_plan=MaterializationLineagePlan(
                mode="raw_with_migrations",
                migration_events=(migration_event,),
            ),
        )


def test_lineage_plan_round_trips_core_materialize_for_destination_occupancy_collision() -> None:
    source_addr = LegalAddress(path=(("section", "5"),))
    destination_addr = LegalAddress(path=(("chapter", "2"), ("section", "7")))
    raw_timelines = {
        source_addr: ProvisionTimeline(
            address=source_addr,
            versions=[
                ProvisionVersion(
                    effective="2001-01-01",
                    enacted="2001-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="5", text="moved lineage"),
                    source=OperationSource(statute_id="2001/1", effective="2001-01-01"),
                ),
            ],
        ),
        destination_addr: ProvisionTimeline(
            address=destination_addr,
            versions=[
                ProvisionVersion(
                    effective="1999-01-01",
                    enacted="1999-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="7", text="native destination lineage"),
                    source=OperationSource(statute_id="1999/1", effective="1999-01-01"),
                ),
            ],
        ),
    }
    migration_event = MigrationEvent(
        event_id="mig:test:move:5->2/7:occupied",
        kind="move",
        from_address=source_addr,
        to_address=destination_addr,
        effective="2001-01-01",
        source_statute="2001/1",
    )
    rekeyed_timelines = _rekey_timelines_with_migration_events(
        raw_timelines,
        (migration_event,),
        as_of="2002-01-01",
    )
    lineage_decision = _select_pit_lineage_inputs(
        raw_timelines,
        rekeyed_timelines,
        (migration_event,),
        as_of="2002-01-01",
    )

    result = materialize_pit_ex(
        lineage_decision.timelines,
        "2002-01-01",
        base=IRStatute(
            statute_id="test/occupancy-roundtrip",
            title="Occupancy roundtrip",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="5", text="base source"),
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2",
                        children=(IRNode(kind=IRNodeKind.SECTION, label="7", text="base destination"),),
                    ),
                ),
            ),
        ),
        lineage_plan=lineage_decision.lineage_plan,
    )

    assert result.materialization_status == "degraded_timeline_issues"
    assert result.certificate is not None
    assert result.certificate.ambiguous_address_count == 1
    assert [issue.kind for issue in result.issues] == [
        "ambiguous_projection_collision"
    ]


def test_build_replay_products_requires_caller_to_lower_temporal_events() -> None:
    """Callers must lower effect intents before calling build_replay_products.

    The temporal phase boundary is now explicit: the caller owns the lowering
    step; build_replay_products only accepts already-lowered temporal_events.
    """
    import datetime as dt

    from lawvm.core.effect_intent import Commencement
    from lawvm.core.effect_lowering import lower_effect_intents_to_temporal_events

    ctx = StatuteContext(
        id="test/effect-intents-caller-lowers",
        title="Caller lowers effect intents",
        base_ir=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
        base_xml_bytes=b"<body/>",
    )
    replay_fold_state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    intent = Commencement(
        effective_date=dt.date(2010, 1, 1),
        raw_text="Tämä laki tulee voimaan 1 päivänä tammikuuta 2010.",
    )

    # Caller explicitly lowers before calling build_replay_products
    lowered_events = tuple(
        lower_effect_intents_to_temporal_events(
            [intent],
            source_ref="test/effect-intents-caller-lowers",
            source_title="Caller lowers effect intents",
            source_issue_date=dt.date(2009, 1, 1),
            source_effective_date=dt.date(2010, 1, 1),
            group_id_prefix="explicit-lowering",
            target_statute="test/effect-intents-caller-lowers",
        )
    )

    products = build_replay_products(
        ctx=ctx,
        statute_id="test/effect-intents-caller-lowers",
        replay_fold_state=replay_fold_state,
        lo_ops_out=[],
        as_of="2011-01-01",
        temporal_events=lowered_events,
    )

    assert len(products.temporal_events) == 1
    assert products.temporal_events[0].kind == "commence"
    assert products.temporal_events[0].source is not None
    assert products.temporal_events[0].source.title == "Caller lowers effect intents"
    assert products.temporal_events[0].source.enacted == "2009-01-01"
    assert products.temporal_events[0].source.effective == "2010-01-01"


def test_build_replay_products_routes_timeline_compile_issues_into_stage() -> None:
    """The dossier stage must not certify clean when timeline compile blocked."""
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),),
    )
    ctx = StatuteContext(
        id="test/timeline-stage-compile-issue",
        title="Timeline stage compile issue",
        base_ir=body,
        base_xml_bytes=b"<body/>",
    )
    target = LegalAddress(path=(("section", "1"),))
    source = OperationSource(statute_id="2020/1")
    products = build_replay_products(
        ctx=ctx,
        statute_id=ctx.id,
        replay_fold_state=ReplayState(ir=copy.deepcopy(body)),
        lo_ops_out=[],
        temporal_events=(
            TemporalEvent(
                event_id="unmatched-exact-selector",
                kind="commence",
                effective="2020-01-01",
                scope=TemporalScope(
                    target_statute=ctx.id,
                    exact_addresses=(target,),
                ),
                source=source,
                target_operation=TemporalOperationSelector(
                    source_statute="2020/1",
                    operation_id="missing-op",
                ),
            ),
        ),
        as_of="2021-01-01",
    )

    compile_issues = tuple(
        issue
        for issue in products.materialization_issues
        if issue.kind == "temporal_operation_selector_unmatched"
    )
    assert len(compile_issues) == 1
    assert products.materialization_stage is not None
    stage = products.materialization_stage
    assert stage.coverage.violation >= 1
    assert any(
        residual.blocking
        and residual.reason == "timeline.temporal_operation_selector_unmatched"
        for residual in stage.residuals
    )
    assert any(
        finding.kind == "TIME.TIMELINE_EXECUTION_ISSUE"
        and finding.detail["rule_id"]
        == "timeline.temporal_operation_selector_unmatched"
        for finding in stage.findings
    )


def test_build_replay_products_can_enforce_strict_johto_temporal_for_mismatch() -> None:
    ctx = StatuteContext(
        id="test/temporal-default-strict",
        title="Temporal default strict",
        base_ir=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
        base_xml_bytes=b"<body/>",
    )
    replay_fold_state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    lo_ops = [
        LegalOperation(
            op_id="replace_1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
            group_id="finland-johto:1999/1",
            source=OperationSource(
                statute_id="2010/100",
                enacted="2010-01-01",
                effective="2010-06-01",
            ),
        )
    ]

    products = build_replay_products(
        ctx=ctx,
        statute_id="test/temporal-default-strict",
        replay_fold_state=replay_fold_state,
        lo_ops_out=lo_ops,
        temporal_events=(
            TemporalEvent(
                event_id="ev:different-group",
                group_id="finland-johto:2000/2",
                kind="commence",
                effective="2010-01-01",
                source=OperationSource(
                    statute_id="test/temporal-default-strict",
                    effective="2010-01-01",
                ),
                scope=TemporalScope(target_statute="test/temporal-default-strict"),
            ),
        ),
    )

    assert products.timelines is not None
    active = products.timelines[LegalAddress(path=(("section", "1"),))].versions[-1]
    assert active.content is not None
    assert active.content.text == "Updated"
    assert active.effective == "2010-06-01"


def test_build_replay_products_does_not_synthesize_fallback_for_covered_group() -> None:
    ctx = StatuteContext(
        id="test/temporal-covered-group",
        title="Temporal covered group",
        base_ir=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
        base_xml_bytes=b"<body/>",
    )
    replay_fold_state = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    lo_ops = [
        LegalOperation(
            op_id="replace_1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
            group_id="finland-johto:1999/1",
            source=OperationSource(
                statute_id="2010/100",
                enacted="2010-01-01",
                effective="2010-06-01",
            ),
        )
    ]

    products = build_replay_products(
        ctx=ctx,
        statute_id="test/temporal-covered-group",
        replay_fold_state=replay_fold_state,
        lo_ops_out=lo_ops,
        temporal_events=(
            TemporalEvent(
                event_id="ev:matching-group",
                group_id="finland-johto:1999/1",
                kind="commence",
                effective="2010-01-01",
                source=OperationSource(
                    statute_id="test/temporal-covered-group",
                    effective="2010-01-01",
                ),
                scope=TemporalScope(target_statute="test/temporal-covered-group"),
            ),
        ),
    )

    assert len(products.temporal_events) == 1
    assert products.temporal_events[0].group_id == "finland-johto:1999/1"
    assert products.timelines is not None
    active = products.timelines[LegalAddress(path=(("section", "1"),))].versions[-1]
    assert active.effective == "2010-01-01"


def test_materialize_pit_overlays_active_schedule_versions() -> None:
    body = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="body"),))
    schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="1",
        text="old schedule",
        children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="old paragraph"),),
    )
    base = IRStatute(
        statute_id="test/schedules",
        title="Schedules",
        body=body,
        supplements=(schedule,),
    )
    timelines = compile_timelines(base, [], base_date="2020-01-01")

    schedule_addr = LegalAddress(path=(("schedule", "1"),))
    timelines[schedule_addr] = ProvisionTimeline(
        address=schedule_addr,
        versions=[
            ProvisionVersion(
                effective="2024-01-01",
                enacted="2024-01-01",
                content=IRNode(
                    kind=IRNodeKind.SCHEDULE,
                    label="1",
                    text="new schedule",
                    children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="new paragraph"),),
                ),
                source=OperationSource(statute_id="test/act", effective="2024-01-01"),
            )
        ],
    )

    pit = materialize_pit(timelines, "2025-01-01", base=base)

    assert len(pit.supplements) == 1
    assert pit.supplements[0].text == "new schedule"
    assert pit.supplements[0].children[0].text == "new paragraph"


def test_build_replay_products_rejects_payloadless_replace_timeline_ops() -> None:
    body = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="base"),))
    ctx = StatuteContext(
        id="test/missing-payload",
        title="Missing payload",
        base_ir=body,
        base_xml_bytes=b"<body/>",
    )
    replay_fold = ReplayState(ir=copy.deepcopy(body))
    op = LegalOperation(
        op_id="test_replace_missing_payload",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=None,
        source=OperationSource(statute_id="2024/1", effective="2024-01-01"),
    )

    with pytest.raises(RuntimeError, match="FI_TIMELINE_PAYLOADLESS_REPLACE"):
        build_replay_products(
            ctx=ctx,
            statute_id="test/missing-payload",
            replay_fold_state=replay_fold,
            lo_ops_out=[op],
        )


@pytest.mark.slow
@pytest.mark.parametrize(
    "statute_id",
    [
        "1974/412",  # chapter:4 duplicate from INSERT 4 luku onto existing ch4
        "1961/264",  # chapter:12 duplicate
        "1989/495",  # chapter:2 duplicate
        "1997/689",  # chapter:8 duplicate
        "2001/604",  # chapter:4 duplicate
        "2009/1698",  # chapter:9 duplicate
    ],
)
def test_chapter_insert_onto_existing_chapter_produces_no_duplicate_label(statute_id: str) -> None:
    """INSERT chapter:X onto an already-existing base chapter must merge, not duplicate.

    Regression for the legal_pit mode path where `replace_same_numbered_container_insert=False`
    previously fell through to insert_sorted, creating a duplicate chapter label.
    This is replay-fold invariant coverage; PIT/materialization coverage lives
    in the statute-specific replay-product tests.
    """
    stop_before_by_statute = {
        "1961/264": "2000/689",
    }
    replay = pinned_replay(
        statute_id,
        mode="legal_pit",
        quiet=True,
        build_full_products=False,
        stop_before=stop_before_by_statute.get(statute_id),
    )
    viols = [
        dict(getattr(f, "detail", {}) or {}).get("violation", "")
        for f in replay.findings
        if dict(getattr(f, "detail", {}) or {}).get("barrier_code") == "APPLY.TREE_INVARIANT_VIOLATION"
    ]
    chapter_dups = [v for v in viols if "duplicate chapter" in v]
    assert chapter_dups == [], f"{statute_id}: unexpected duplicate chapter: {chapter_dups}"


def test_replay_xml_1974_412_preserves_1979_middle_subsection_through_1991_update() -> None:
    """1979/373 + 1991/1423 must leave chapter 4 / section 2 with moments 1-4.

    1979/373 inserts new 2 and 3 moments under 4 luvun 2 §. 1991/1423 later
    replaces moments 1 and 3 and inserts moment 4. If 1979/373 collapses to a
    chapter-level insert, replay reaches 1991 with only moment 1 and the old
    1979 middle moment disappears permanently.
    """
    replay = pinned_replay("1974/412", mode="official_consolidation", quiet=True)

    section = replay.materialized_state.find_node("section", "2", "chapter", "4")
    assert section is not None, "chapter 4 / section 2 must exist"

    subsections = {
        child.label: " ".join(irnode_to_text(child).split())
        for child in section.children
        if child.kind == IRNodeKind.SUBSECTION and child.label
    }

    assert list(subsections) == ["1", "2", "3", "4"]
    assert subsections["2"].startswith("Asevelvollisuuslain (452/50) nojalla annetun")
    assert subsections["3"].startswith("Sotilasrikossäännösten alainen")
    assert subsections["4"].startswith("Julkisyhteisön luottamushenkilön")


def test_replay_xml_2011_756_inserts_section_8a_into_chapter_5() -> None:
    """Regression for cross-chapter INSERT remap bug.

    Amendment 2022/33 inserts section 8a into chapter 5. The master already has
    section 8a in chapter 2 (from 2016/1115). The chapter-remap logic was wrongly
    remapping the INSERT to chapter 2 because the section label existed there,
    silently dropping the new chapter:5/section:8a.

    Fix: pure-INSERT groups are exempt from the chapter-remap correction because
    they create new sections that don't yet exist in the target chapter.
    """
    replay = pinned_replay("2011/756", mode="legal_pit", quiet=True)
    body = replay.materialized_state.ir

    def _chapter_section_labels(chapter_label: str) -> list[str]:
        chapter = next(
            (child for child in body.children if child.kind.name == "CHAPTER" and child.label == chapter_label),
            None,
        )
        if chapter is None:
            return []
        return [child.label for child in chapter.children if child.kind.name == "SECTION"]

    # Section 8a should be in chapter 2 (from 2016/1115) AND in chapter 5 (from 2022/33)
    assert "8a" in _chapter_section_labels("2"), "chapter 2 must still have section 8a from 2016/1115"
    assert "8a" in _chapter_section_labels("5"), "chapter 5 must have section 8a inserted by 2022/33"


@pytest.mark.slow
def test_replay_xml_2012_916_keeps_section_8_in_chapter_13(
    replay_2012_916_finlex_oracle: ReplayResult,
) -> None:
    """Whole-chapter REPLACE must not drop new sections shadowed in another chapter.

    Amendment 2022/337 replaces chapter 13 and also separately replaces
    chapter 3 / section 8. The chapter REPLACE payload legitimately includes
    chapter 13 / section 8, and apply must not strip it just because another
    chapter has a same-labeled standalone section op.
    """
    chapter = next(
        (
            child
            for child in replay_2012_916_finlex_oracle.materialized_state.ir.children
            if child.kind.name == "CHAPTER" and child.label == "13"
        ),
        None,
    )
    assert chapter is not None, "chapter 13 must exist"
    section_labels = [child.label for child in chapter.children if child.kind.name == "SECTION"]
    assert "8" in section_labels, "chapter 13 must keep section 8 from 2022/337"


@pytest.mark.slow
def test_replay_xml_2012_916_keeps_section_1_family_in_chapter_13(
    replay_2012_916_finlex_oracle: ReplayResult,
) -> None:
    """Later degraded subsection inserts must not erase chapter 13 / section 1.

    The current tree carries accepted degraded source lanes for 2022/244 and
    2023/371 that rewrite `13 luku 1 § 1 momentti` as subsection-level insert
    snapshots with flat content rather than preserving the earlier paragraph
    structure from 2022/337. The durable replay-products contract here is that
    chapter 13 / section 1 stays in place with its subsection family intact,
    not that the original paragraph numbering survives those later source-owned
    subsection replacements.
    """
    chapter = next(
        (
            child
            for child in replay_2012_916_finlex_oracle.materialized_state.ir.children
            if child.kind.name == "CHAPTER" and child.label == "13"
        ),
        None,
    )
    assert chapter is not None, "chapter 13 must exist"
    section = next(
        (child for child in chapter.children if child.kind.name == "SECTION" and child.label == "1"),
        None,
    )
    assert section is not None, "chapter 13 / section 1 must exist"
    heading = next((child.text for child in section.children if child.kind.name == "HEADING"), "")
    assert heading == "Käyttötarkoitukset"
    subsection = next(
        (child for child in section.children if child.kind.name == "SUBSECTION" and child.label == "1"), None
    )
    assert subsection is not None, "section 1 must keep subsection 1"
    subsection_labels = [child.label for child in section.children if child.kind.name == "SUBSECTION"]
    # The Finlex consolidation keeps §1 as a three-momentti family: the kohta
    # list lives inside the first momentti (1)–4) kohta), so the section has
    # subsections 1–3, not a fourth momentti. Replay must match that family.
    assert subsection_labels[:3] == ["1", "2", "3"]
    subsection_text = " ".join(
        (child.text or "").strip() for child in subsection.children if (child.text or "").strip()
    )
    assert "Työ- ja elinkeinotoimiston asiakastietojärjestelmää käytetään" in subsection_text


@pytest.mark.slow
def test_replay_xml_2012_916_surfaces_degraded_2023_371_subsection_lane(
    replay_2012_916_finlex_oracle: ReplayResult,
) -> None:
    """The degraded 2023/371 subsection lane must stay explicitly owned.

    This statute currently carries accepted uncovered-body degradation for the
    `13 luku 1 § 1 momentti 4 kohta` lane: replay keeps the section family
    alive, but the subsection-targeted follow-up is not a clean deterministic
    apply path. Future runs should not have to rediscover that from scratch.
    """
    pathology_rows = [
        row for row in replay_2012_916_finlex_oracle.source_pathology_rows() if row.get("source_statute") == "2023/371"
    ]
    assert any(
        row.get("code") == "ITEM_TARGET_STRUCTURE_ABSENT" and row.get("target_label") == "1 § 1 mom 4 kohta"
        for row in pathology_rows
    )

    degraded_findings = [
        finding
        for finding in replay_2012_916_finlex_oracle.findings
        if finding.kind == "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED" and finding.source_statute == "2023/371"
    ]
    assert degraded_findings, "2023/371 degraded uncovered-body lane must stay visible"

    failed_ops = [
        finding
        for finding in replay_2012_916_finlex_oracle.findings
        if finding.kind == "APPLY.FAILED_OPERATION" and (finding.detail or {}).get("amendment_id") == "2023/371"
    ]
    # The 2023/371 op targets `13 luku 1 § 1 mom 4 kohta`, an item inside a
    # momentti that carries flat text and no paragraph/item children, so the
    # refined failure taxonomy reports the specific `item_no_paragraphs` reason
    # rather than the generic `no_deterministic_path`.
    assert any(
        (finding.detail or {}).get("reason_code") == "item_no_paragraphs"
        and (finding.detail or {}).get("target_section") == "1"
        and (finding.detail or {}).get("target_chapter") == "13"
        for finding in failed_ops
    )


def test_replay_xml_1995_370_does_not_leave_stale_cross_chapter_23_snapshots() -> None:
    """Cross-chapter same-label chapter snapshots must not preserve stale 23 § families."""
    replay = pinned_replay("1995/370", mode="official_consolidation", quiet=True)

    section_paths = {str(addr) for addr in replay.timelines if "section:23" in str(addr)}

    assert "chapter:5/section:23" not in section_paths
    assert "chapter:3/section:23" not in section_paths
    assert "chapter:6/section:23" in section_paths


def test_replay_xml_1995_370_projects_heading_and_section_intro_facets() -> None:
    """The shared FI–SV body lane keeps the two explicit section facets exact.

    Amendment 2010/1138 names ``6 §:n otsikko, johdantokappale ja 5 kohta``.
    The source payload is a sparse full-section expression, but the typed
    parser owns three distinct operations.  Timeline export must therefore
    retain the heading, section-intro carrier, and item rows independently;
    no root-section authority gap is a valid fallback.
    """
    lo_ops: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    pinned_replay(
        "1995/370",
        mode="legal_pit",
        quiet=True,
        lo_ops_out=lo_ops,
        source_pathologies_out=pathologies,
    )

    rows = [
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2010/1138"
        and op.target.path[:2] == (("chapter", "2"), ("section", "6"))
    ]
    assert [op.target.path for op in rows] == [
        (("chapter", "2"), ("section", "6"), ("heading", "")),
        (("chapter", "2"), ("section", "6"), ("subsection", "1"), ("intro", "")),
        (("chapter", "2"), ("section", "6"), ("subsection", "1"), ("paragraph", "5")),
    ]
    assert [op.payload.kind if op.payload is not None else None for op in rows] == [
        IRNodeKind.HEADING,
        IRNodeKind.INTRO,
        IRNodeKind.PARAGRAPH,
    ]
    assert not any(
        row.source_statute == "2010/1138"
        and (row.detail or {}).get("target_path")
        == (("chapter", "2"), ("section", "6"))
        for row in pathologies
        if row.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
    )


def test_replay_xml_2009_1686_keeps_flat_compound_item_payloads_distinct() -> None:
    """The shared FI structural lane binds each flat item row to its own op.

    Amendment 2021/670 supplies content-only subsection payloads beginning
    ``2 a)``, ``13 b)``, ``20)`` and ``45)``.  Before the flat-prefix matcher
    accepted internal source whitespace, the first two item ops shared the
    ``20)`` slot and later failed exact-item payload export.
    """
    lo_ops: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    replay_xml_for_test(
        "2009/1686",
        mode="legal_pit",
        quiet=True,
        lo_ops_out=lo_ops,
        source_pathologies_out=pathologies,
    )

    source_paths = {
        (('chapter', '1'), ('section', '2'), ('subsection', '1'), ('paragraph', item))
        for item in ("2a", "13b", "20", "45")
    }
    rows = [
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2021/670"
        and op.target.path in source_paths
    ]
    assert {op.target.path for op in rows} == source_paths
    assert all(op.payload is not None and op.payload.kind is IRNodeKind.PARAGRAPH for op in rows)
    assert not any(
        row.source_statute == "2021/670"
        and (row.detail or {}).get("target_path") in source_paths
        for row in pathologies
        if row.code == "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED"
    )


def test_replay_xml_1997_1339_anaphoric_pykala_ill_with_provenance_qualifier(
    replay_1997_1339_finlex_oracle_full_products: ReplayResult,
) -> None:
    """Regression for anaphoric 'pykälään, sellaisena kuin se on ..., uusi N momentti/kohta'.

    Amendment 2015/1752 to 1997/1339 (kirjanpitoasetus) has a lisätään clause whose last
    target is '5 a lukuun uusi 2 §'. The clause also contains 'pykälään, sellaisena kuin
    se on osaksi asetuksissa 748/2001 ja 1313/2004, uusi 7 momentti' — an anaphoric section
    reference with an interleaved provenance qualifier (COMMA + CITATION_SPAN before 'uusi').

    The parser previously stopped at 'pykälään' because the handler only handled
    'pykälään uusi N' (no qualifier), not 'pykälään , [CITE] uusi N'. Once that pattern
    broke the parse chain, all subsequent targets including '5 a lukuun uusi 2 §' were
    silently dropped, leaving chapter 5a with only §1 and missing §2.
    """
    replay = replay_1997_1339_finlex_oracle_full_products
    ch5a = replay.materialized_state.find_chapter("5a")
    assert ch5a is not None, "chapter 5a must be present in replay"
    sec_labels = [c.label for c in ch5a.children if c.kind.name == "SECTION"]
    assert "2" in sec_labels, "§2 must be inserted into chapter 5a by 2015/1752"


def test_replay_xml_2020_87_inserts_subsection_into_existing_section() -> None:
    """Regression for Pattern B3: '4 §:n uusi 2 momentti' must insert a new subsection
    into section 4 rather than replacing the whole section (which would lose subsection 1).

    Amendment 2020/326 uses the pattern '§:GEN uusi N momentti:NOM' — genitive case on
    the section reference followed immediately by 'uusi'.  The parser previously missed
    this pattern and emitted a whole-section L op (momentti=0) instead of a subsection
    INSERT (momentti=2), causing subsection 1 to be overwritten.
    """
    replay = pinned_replay("2020/87", mode="official_consolidation", quiet=True)
    sec4 = replay.materialized_state.find_section("4")
    assert sec4 is not None, "section 4 must be present in replay"
    sub_labels = [child.label for child in sec4.children if child.kind.name == "SUBSECTION"]
    assert "1" in sub_labels, "subsection 1 must survive after 2020/326 inserts subsection 2"
    assert "2" in sub_labels, "subsection 2 must be inserted by 2020/326"


def test_replay_xml_2017_571_inserts_second_subsection_into_2002_1244_section_1(
    replay_2002_1244_finlex_oracle_full_products: ReplayResult,
) -> None:
    """DOC:ILL + provenance must still insert subsection 2 into existing section 1.

    2017/571 says ``lisätään asetukseen, sellaisena kuin se on asetuksessa
    543/2015 uusi 1 §:n 2 momentti``. The DOC:ILL parser path previously failed
    to skip the comma+provenance span and degraded this into a whole-section
    insert, wiping the older subsection chain in replay.
    """
    replay = replay_2002_1244_finlex_oracle_full_products
    sec1 = replay.materialized_state.find_section("1")
    assert sec1 is not None, "section 1 must be present in replay"
    sub_labels = [child.label for child in sec1.children if child.kind.name == "SUBSECTION"]
    assert "1" in sub_labels, "subsection 1 must survive after 2017/571 inserts subsection 2"
    assert "2" in sub_labels, "subsection 2 must be inserted by 2017/571"


def test_replay_xml_1993_1495_1994_931_keeps_infinitive_item_insert() -> None:
    """1994/931 says ``sekä lisätä 1 §:ään uuden 7 kohdan``.

    The infinitive ``lisätä`` must compile as an insertion verb; otherwise the
    old item 7 remains at slot 7 and the source-owned hunting-law item is absent.
    """
    replay = replay_xml_for_test("1993/1495", mode="official_consolidation", quiet=True)
    sec1 = replay.materialized_state.find_section("1")
    assert sec1 is not None, "section 1 must be present in replay"
    text = " ".join(irnode_to_text(sec1).split())

    assert "metsästyslain (615/93) 19 §:ssä" in text
    assert "sekä metsästysasetuksen (666/93)" in text
    assert "7) metsästyslain" in text
    assert "8) valtion varoista myönnettävää avustusta" in text
    assert "9) ministeriölle kuuluvat yleiset ohjaus-" in text


def test_replay_xml_1998_986_inserts_provenance_qualified_plural_subsections_into_section_22() -> None:
    """Plural `uusi N ja M momentti` must survive partial PEG success on mixed clauses.

    Amendment 2005/865 to 1998/986 says:
    `muutetaan 22 §:n 1 momentti sekä lisätään 22 §:ään, sellaisena kuin se on
    osaksi ... 693/2003, uusi 5 ja 6 momentti`.

    The PEG/legal-op path currently recovers the replace for `1 momentti` but can
    miss the coordinated inserts `5` and `6`. The fallback insert heuristic must
    be allowed to add those missing subsection INSERT ops without discarding the
    PEG-produced replace.
    """
    replay = pinned_replay("1998/986", mode="official_consolidation", quiet=True)
    sec22 = replay.materialized_state.find_section("22")
    assert sec22 is not None, "section 22 must be present in replay"
    sub_labels = [child.label for child in sec22.children if child.kind.name == "SUBSECTION"]
    assert "5" in sub_labels, "subsection 5 must be inserted by 2005/865"
    assert "6" in sub_labels, "subsection 6 must be inserted by 2005/865"


def test_replay_xml_2019_571_recovers_17g_with_sellaisenaan_body_text() -> None:
    """Ordinary body text containing ``sellaisenaan`` must not be ignored as provenance.

    Amendment 2025/863 inserts 3 luku / 17 a-17 h §. The parser currently
    misses that law-level suffix range in the full mixed clause, so uncovered
    body recovery owns the section insertions. 17 g § contains the operative
    word ``sellaisenaan``; body coverage previously tagged that whole section
    as provenance and made it non-actionable.
    """
    replay = replay_xml_for_test("2019/571", mode="official_consolidation", quiet=True)
    section = replay.materialized_state.find_section("17g", "3")

    assert section is not None, "2025/863 must insert chapter 3 section 17g"
    text = " ".join(irnode_to_text(section).split())
    assert "siirtää näiltä vastaanotetut tiedot sellaisenaan" in text


def test_replay_xml_2020_811_inserts_4a_and_11a_sections() -> None:
    """Authority-attributed finite-verb insertions must not be dropped pre-Phase-2.

    2021/278 and 2021/407 are phrased as ``Verohallinto lisää ... uuden N §:n``.
    The replay ingress used an operative-keyword guard before
    ``normalize_and_compile_ops()`` and previously omitted finite present
    ``lisää``, so both amendments were silently skipped and sections 11a and 4a
    never entered replay.
    """

    replay = pinned_replay("2020/811", mode="official_consolidation", quiet=True)

    assert replay.find_section("4a") is not None, "2021/407 must insert section 4a"
    assert replay.find_section("11a") is not None, "2021/278 must insert section 11a"


def test_replay_xml_2000_609_keeps_same_group_descendant_inserts_in_section_snapshot() -> None:
    """2006/1154 §57 complete-source snapshot must retain same-group inserts.

    The amendment replaces §57 while also inserting §57 1 mom 4 a kohta and a
    new 4 mom. The complete source section payload omits those same-group
    descendant inserts; the live fold owns the combined product.
    """
    replay = replay_xml_for_test("2000/609", mode="official_consolidation", quiet=True)
    section = replay.materialized_state.find_section("57", "9")
    assert section is not None
    text = " ".join(irnode_to_text(section).split())

    assert "4 a) Itä-Suomen tavoite 1 -ohjelman alueella toteutettavaan vesivarahankkeeseen" in text
    assert "Tukea 1 momentin 4 a kohdassa tarkoitettuun vesivarahankkeeseen voidaan myöntää" in text


@pytest.mark.slow
def test_replay_xml_2004_301_2016_454_snapshots_86b_under_chapter_five() -> None:
    """2016/454 must not mint a bare root timeline for uniquely hosted §86b."""
    lo_ops: list[LegalOperation] = []
    replay_xml_for_test("2004/301", quiet=True, lo_ops_out=lo_ops, stop_before="2016/505")
    snapshot = next(op for op in lo_ops if op.op_id == "snapshot_section_86b")
    assert str(snapshot.target) == "chapter:5/section:86b"


@pytest.mark.slow
def test_replay_xml_2004_301_has_no_orphan_bare_86b_timeline_after_repeal() -> None:
    """2023/216 repeal must not leave a viewer-visible bare §86b tombstone."""
    replay = replay_xml_for_test("2004/301", mode="legal_pit", quiet=True, as_of="2024-01-01")
    assert replay.products is not None
    assert replay.products.timelines is not None
    bare_addr = LegalAddress(path=(("section", "86b"),))
    assert bare_addr not in replay.products.timelines


@pytest.mark.slow
def test_replay_xml_2004_301_section_142_item_three_has_no_duplicate_kohta_marker() -> None:
    """§142 2 mom 3 kohta must not carry a redundant ``3)`` body prefix.

    2022/821 uncovered recovery flattened the item body onto ``paragraph.text``
    while the structured label already owns the kohta marker. The viewer renders
    ``label + text``, so a carried ``3)`` prefix becomes ``3)3)`` on screen.
    """
    replay = replay_xml_for_test("2004/301", mode="legal_pit", quiet=True, as_of="2024-01-01")
    section142 = replay.materialized_state.find_section("142", "9")
    assert section142 is not None
    subsection2 = next(
        child for child in section142.children if child.kind is IRNodeKind.SUBSECTION and child.label == "2"
    )
    item3 = next(child for child in subsection2.children if child.kind is IRNodeKind.PARAGRAPH and child.label == "3")
    assert item3.text is not None
    assert not item3.text.lstrip().startswith("3)")
    assert item3.text.startswith("kolmannen maan kansalaisen")


@pytest.mark.slow
def test_replay_xml_2004_301_section_78_moment_three_nests_abc_under_item_four() -> None:
    """2018/121 §78 3 mom must keep a–c under 4) jos:, not flat siblings before 1–7."""
    replay = replay_xml_for_test("2004/301", quiet=True, stop_before="2018/720")
    section78 = replay.materialized_state.find_section("78", "5")
    assert section78 is not None
    subsection3 = next(
        child for child in section78.children if child.kind is IRNodeKind.SUBSECTION and child.label == "3"
    )
    top_paragraph_labels = [child.label for child in subsection3.children if child.kind is IRNodeKind.PARAGRAPH]
    assert top_paragraph_labels == ["1", "2", "3", "4", "5", "6", "7"]
    item_four = next(
        child for child in subsection3.children if child.kind is IRNodeKind.PARAGRAPH and child.label == "4"
    )
    nested_labels = [child.label for child in item_four.children if child.kind is IRNodeKind.SUBPARAGRAPH]
    assert nested_labels == ["a", "b", "c"]


@pytest.mark.slow
def test_replay_xml_2017_320_section_19_definitions_do_not_emit_flattened_sublist_warning() -> None:
    """Part II ch.2 §19 subs:1 is a legitimate definitions list, not a nesting bug."""
    replay = replay_xml_for_test("2017/320", mode="legal_pit", quiet=True)
    flat_warnings = [
        finding
        for finding in replay.findings
        if finding.kind == "flattened_sublist_family_warning" and "section:19" in str(finding.detail.get("path") or "")
    ]
    assert flat_warnings == []
    section = replay.materialized_state.find_section("19", chapter_num="2", part_num="2")
    assert section is not None
    assert check_invariants(section) == []

    subsection = next(child for child in section.children if child.kind is IRNodeKind.SUBSECTION and child.label == "1")
    paragraph_labels = [child.label for child in subsection.children if child.kind is IRNodeKind.PARAGRAPH]
    assert paragraph_labels == ["1", "2"]
    item_one = next(child for child in subsection.children if child.kind is IRNodeKind.PARAGRAPH and child.label == "1")
    subparagraph_labels = [child.label for child in item_one.children if child.kind is IRNodeKind.SUBPARAGRAPH]
    assert subparagraph_labels == ["a", "b", "c"]


@pytest.mark.slow
def test_replay_xml_2017_320_2018_984_bare_section_replace_declares_observed_write() -> None:
    replay = replay_xml_for_test("2017/320", mode="official_consolidation", quiet=True)

    undeclared = [
        finding
        for finding in replay.findings
        if finding.kind == "APPLY.REPLAY_UNDECLARED_TREE_TOUCH"
        and finding.detail.get("source_statute") == "2018/984"
        and finding.detail.get("op_id") == "mixed_bare_section_replace_18_11"
    ]
    assert undeclared == []

    receipt = next(receipt for receipt in replay.write_receipts if receipt.op_id == "mixed_bare_section_replace_18_11")
    assert receipt.landed_primary_path == (
        ("hcontainer", ""),
        ("part", "2"),
        ("chapter", "3"),
    )


@pytest.mark.slow
def test_replay_xml_2004_301_2023_389_does_not_duplicate_applicability_subsections() -> None:
    """2023/389 moment-scoped uncovered merges must not leave stale 72 a clauses.

    Amendment 2023/389 changes only ``74 §:n 4 momentti`` and ``75 §:n 3
    momentti``. Uncovered-body omission merge previously bound the lone payload
    subsection to moment 2 while moment 4 kept the older ``72 a`` applicability
    wording, producing near-duplicate ``72 ja 72 b`` / ``72, 72 a ja 72 b`` pairs.
    """
    replay = replay_xml_for_test("2004/301", mode="legal_pit", quiet=True)
    ms = replay.materialized_state

    section74 = ms.find_section("74", "5")
    section75 = ms.find_section("75", "5")
    assert section74 is not None
    assert section75 is not None

    text74 = " ".join(irnode_to_text(section74).split())
    text75 = " ".join(irnode_to_text(section75).split())

    assert text74.count("Oleskeluluvan myöntämiseen ei sovelleta 72") == 1
    assert "72, 72 a ja 72 b" not in text74
    assert "Jos työnteko kestää kauemmin" in text74
    assert "Oleskeluluvan myöntämiseen ei sovelleta 72 ja 72 b §:ää." in text74

    assert text75.count("Oleskeluluvan myöntämiseen ei sovelleta 72") == 1
    assert "72, 72 a ja 72 b" not in text75
    assert "39 §:n mukaisesti" in text75
    assert "Oleskeluluvan myöntämiseen ei sovelleta 72 ja 72 b §:ää." in text75


def test_replay_xml_1999_1352_places_inserted_section_headings_after_num() -> None:
    """``N §:ään uusi otsikko`` inserts the section's own heading after the num.

    2025/12 to 1999/1352 says ``lisätään 3 §:ään uusi otsikko, 4 §:ään ... uusi
    otsikko ja 6 §:ään uusi otsikko``.  The new heading is the section's own
    ``otsikko`` and must render as ``N § Otsikko`` (num then heading), not as a
    preceding heading block ``Otsikko N §``.  Section 4 also receives a
    same-amendment subsection replace (``4 §:n 2 momentti``); the section-snapshot
    rebase onto the prior exact parent must carry the new heading forward rather
    than inherit the headingless prior snapshot.
    """
    replay = pinned_replay("1999/1352", mode="official_consolidation", quiet=True)

    expected_headings = {
        "3": "Osakekannan omistus",
        "4": "Hallinnolliset säännökset",
        "6": "Voimaantulo",
    }
    for label, heading_text in expected_headings.items():
        section = replay.materialized_state.find_section(label)
        assert section is not None, f"section {label} must be present in replay"
        kinds = [child.kind for child in section.children]
        assert IRNodeKind.NUM in kinds, f"section {label} must keep its num"
        assert IRNodeKind.HEADING in kinds, f"section {label} must carry the inserted heading {heading_text!r}"
        assert kinds.index(IRNodeKind.NUM) < kinds.index(IRNodeKind.HEADING), (
            f"section {label} heading must follow the num, not precede it"
        )
        heading = next(child for child in section.children if child.kind is IRNodeKind.HEADING)
        assert irnode_to_text(heading).strip() == heading_text


def _collect_named_hcontainers(node: IRNode, name: str) -> tuple[IRNode, ...]:
    found: list[IRNode] = []

    def walk(current: IRNode) -> None:
        if current.kind is IRNodeKind.HCONTAINER and current.attrs.get("name") == name:
            found.append(current)
        for child in current.children:
            walk(child)

    walk(node)
    return tuple(found)


def test_replay_xml_2023_127_ordinary_finalizer_preserves_input_identity_and_conclusions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ordinary archived 2023/127 finalization keeps the complete IR object.

    Nonmutating observers capture the real entrypoint finalizer input, return,
    and install.  No parent-capture / checked-history activation is requested.
    """

    import lawvm.finland.replay_entrypoint as replay_entrypoint
    from lawvm.finland.post_process import post_process_tree as real_post_process_tree
    from lawvm.finland.statute import ReplayState

    observations: dict[str, object] = {}
    original_with_ir = ReplayState.with_ir

    def observing_finalizer(ir: IRNode, normalize_replay_text: bool = True) -> IRNode:
        returned = real_post_process_tree(ir, normalize_replay_text)
        observations["input"] = ir
        observations["returned"] = returned
        observations["normalize_replay_text"] = normalize_replay_text
        return returned

    def observing_with_ir(
        self: ReplayState,
        new_ir: IRNode,
        *,
        preserve_provision_index: bool = False,
    ) -> ReplayState:
        installed = original_with_ir(
            self,
            new_ir,
            preserve_provision_index=preserve_provision_index,
        )
        if (
            observations.get("returned") is new_ir
            and "installed_state" not in observations
        ):
            observations["before_state"] = self
            observations["installed_state"] = installed
        return installed

    monkeypatch.setattr(replay_entrypoint, "post_process_tree", observing_finalizer)
    monkeypatch.setattr(ReplayState, "with_ir", observing_with_ir)

    replay = replay_xml_for_test("2023/127", mode="legal_pit", quiet=True)

    assert "input" in observations, "ordinary replay must invoke the real finalizer"
    assert observations["returned"] is observations["input"]
    assert observations["normalize_replay_text"] is True
    before = cast(ReplayState, observations["before_state"])
    installed = cast(ReplayState, observations["installed_state"])
    assert installed.ir is observations["returned"]
    assert installed.revision == before.revision + 1

    finalizer_input = cast(IRNode, observations["input"])
    conclusions_before = _collect_named_hcontainers(finalizer_input, "conclusions")
    assert conclusions_before, (
        "archived 2023/127 finalizer input must retain conclusions for this witness; "
        "if absent, an earlier owner dropped them before finalization"
    )
    conclusions_returned = _collect_named_hcontainers(
        observations["returned"],
        "conclusions",
    )
    assert conclusions_returned == conclusions_before
    assert all(
        retained is original
        for retained, original in zip(conclusions_returned, conclusions_before, strict=True)
    )

    fold_conclusions = _collect_named_hcontainers(replay.replay_fold_state.ir, "conclusions")
    assert fold_conclusions, (
        "returned replay-fold products must still carry conclusions after ordinary "
        "finalization; locate the earlier product owner if they disappear after install"
    )
    assert fold_conclusions == conclusions_before


def test_replay_xml_1994_1575_subsection_insert_preserves_shifted_live_siblings() -> None:
    """A new inserted momentti must shift later live momentit in timeline export.

    1998/492 inserts a new 4 § 2 mom and says the old 2 and 3 mom become 3 and 4.
    The live replay fold already performs that shift; the section-snapshot export
    must mirror it instead of merging the new payload over old label 2 and leaving
    old label 3 at 3.
    """
    replay = replay_xml_for_test("1994/1575", mode="legal_pit", quiet=True)

    section = replay.materialized_state.find_section("4")
    assert section is not None
    subsections = [child for child in section.children if child.kind is IRNodeKind.SUBSECTION]
    texts_by_label = {
        str(subsection.label): " ".join(irnode_to_text(subsection).split())
        for subsection in subsections
        if subsection.label
    }

    assert "3" in texts_by_label
    assert "4" in texts_by_label
    assert "kirjaimet FIN" in texts_by_label["3"]
    assert "kirjaimet KAL" in texts_by_label["4"]


@pytest.mark.slow
def test_replay_xml_1999_132_2024_899_cited_section_replace_rebirths_chapter_parent() -> None:
    """2024/899 replaces 131 § by citing 2014/41 after chapter 19 was repealed.

    The cited-version selector and replay history prove the exact historical
    path ``19 luku / 131 §``.  Replay may scaffold that parent and insert the
    replacement, but the recovery must be witnessed.
    """
    failed_ops = []
    pathologies = []

    replay = replay_xml_for_test(
        "1999/132",
        mode="official_consolidation",
        quiet=True,
        failed_ops_out=failed_ops,
        source_pathologies_out=pathologies,
    )

    section = replay.materialized_state.find_section("131", "19")
    assert section is not None
    text = " ".join(irnode_to_text(section).split())
    assert "Rakentamislupahakemus" in text
    assert "rakentamislupahakemuksen ratkaisemiseksi tarvittava olennainen selvitys" in text
    assert not any(
        failed.amendment_id == "2024/899" and failed.target_unit_kind == "section" and failed.target_section == "131"
        for failed in failed_ops
    )
    assert any(
        pathology.code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        and pathology.source_statute == "2024/899"
        and pathology.detail.get("recovery_kind") == "section_replace_bootstrap_cited_parent_scaffold"
        for pathology in pathologies
    )


# ---------------------------------------------------------------------------
# StageResult endgame WAIST #3 — the structural write-footprint carrier
# ---------------------------------------------------------------------------


def test_structural_stage_carrier_is_populated_and_clean_on_green_corpus(
    replay_1997_1339_finlex_oracle_full_products: ReplayResult,
) -> None:
    """The #3 carrier carries a clean structural footprint account on green corpus.

    ``ReplayProducts.structural_stage`` aggregates the per-op
    ``structural_stage_result`` accounts over every landed write. On the green
    corpus every container write explains its boundary
    (``divergence_explained=True``) → empty blocking residuals + clean coverage.
    This is a CONTRACT test: the cert-consumer + severance fire-drill land in the
    next (cert) lane.
    """
    replay = replay_1997_1339_finlex_oracle_full_products
    stage = replay.products.structural_stage
    assert stage is not None, "full-products replay must carry the #3 structural stage"
    # The carrier is anchored on the replay's materialized IR tree.
    assert stage.value is replay.products.materialized_state.ir
    # Coverage: footprint paths, all owned, a genuine partition, and clean.
    assert stage.coverage.unit == "paths"
    assert stage.coverage.owned > 0, "the replay landed writes with a declared footprint"
    assert stage.coverage.is_partition()
    assert stage.coverage.is_clean
    assert stage.coverage.violation == 0
    # No blocking residuals: every container write explains its boundary.
    assert stage.residuals == ()
    assert not stage.has_blocking_residual
    # Authority is the neutral firewall surface (authorization rides #7).
    assert stage.authority.is_neutral


def test_aggregate_structural_stage_surfaces_unexplained_divergence() -> None:
    """A landed write with unexplained divergence becomes one blocking residual.

    Aggregator unit test (no corpus): one receipt whose ``bound != landed`` with
    no named recovery rule (``divergence_explained is False``) folds into exactly
    one blocking ``unowned_violation`` residual and ``coverage.violation == 1``;
    an explained write contributes only owned footprint.
    """
    from lawvm.core.write_receipt import WriteReceipt
    from lawvm.finland.replay_products import aggregate_structural_stage

    section_1: tuple[tuple[str, str], ...] = (("section", "1"),)
    section_2: tuple[tuple[str, str], ...] = (("section", "2"),)
    explained = WriteReceipt(
        op_id="op-explained",
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=section_1,
        landed_primary_path=section_1,
        replaced_paths=(section_1,),
    )
    unexplained = WriteReceipt(
        op_id="op-unexplained",
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=section_1,
        landed_primary_path=section_2,
        replaced_paths=(section_2,),
    )
    materialized_ir = IRNode(kind=IRNodeKind.BODY, children=())

    stage = aggregate_structural_stage(
        materialized_ir=materialized_ir,
        write_receipts=(explained, unexplained),
    )
    assert stage.value is materialized_ir
    assert stage.coverage.unit == "paths"
    # Two landed writes each declare one footprint path → owned == 2.
    assert stage.coverage.owned == 2
    assert stage.coverage.violation == 1
    assert stage.coverage.is_partition()
    assert not stage.coverage.is_clean
    assert len(stage.residuals) == 1
    residual = stage.residuals[0]
    assert residual.kind == "unowned_violation"
    assert residual.blocking is True
    assert stage.has_blocking_residual

    # Empty receipts → trivially clean, empty account.
    empty = aggregate_structural_stage(materialized_ir=materialized_ir, write_receipts=())
    assert empty.coverage.owned == 0
    assert empty.coverage.violation == 0
    assert empty.residuals == ()
    assert empty.coverage.is_clean

    # A bound=None op-level receipt (no resolver binding) has no bound→landed
    # divergence to account: its footprint is owned, it emits NO residual (the
    # #3/#7 boundary contract — the green FI corpus is entirely such receipts).
    bound_none = WriteReceipt(
        op_id="op-bound-none",
        helper="fi.apply.resolved_op_write",
        action="replace",
        bound_target_path=None,
        landed_primary_path=section_1,
        replaced_paths=(section_1,),
    )
    none_stage = aggregate_structural_stage(materialized_ir=materialized_ir, write_receipts=(bound_none,))
    assert none_stage.coverage.owned == 1
    assert none_stage.coverage.violation == 0
    assert none_stage.residuals == ()
    assert none_stage.coverage.is_clean


def test_replay_xml_2008_1005_preserves_explicit_item_insertions_during_snapshot_prune() -> None:
    replay = replay_xml_for_test(
        "2008/1005",
        mode="legal_pit",
        quiet=True,
        as_of="2022-04-11",
    )
    sections = extract_ir_sections(replay.materialized_state.ir)
    section_37_text = " ".join(irnode_to_text(sections["chapter:7/section:37"]).split())

    assert "14) markkinavalvonta-asetuksen 4 artiklan 3 kohdan a alakohdassa" in section_37_text
    assert "15) markkinavalvonta-asetuksen 4 artiklan 3 kohdan b alakohdassa" in section_37_text
    assert "16) markkinavalvonta-asetuksen 4 artiklan 3 kohdan c alakohdassa" in section_37_text
    assert "17) markkinavalvonta-asetuksen 4 artiklan 3 kohdan d alakohdassa" in section_37_text


def test_replay_xml_1973_935_folds_single_insert_list_tail_before_later_insert() -> None:
    replay = replay_xml_for_test(
        "1973/935",
        mode="legal_pit",
        quiet=True,
        as_of="2004-12-21",
    )
    section_16 = extract_ir_sections(replay.materialized_state.ir)["section:16"]
    subsections = [child for child in section_16.children if child.kind is IRNodeKind.SUBSECTION]
    section_text = " ".join(irnode_to_text(section_16).split())

    assert len(subsections) == 3
    assert "työkyvyttömyysajalta maksamastaan palkasta, mikäli selvityksen esittäminen" in section_text
    assert section_text.index("mikäli selvityksen esittäminen") < section_text.index(
        "Valtiokonttorilla on salassapitosäännösten"
    )


def test_replay_xml_1994_1344_applies_same_wave_subsection_renumber_chain_before_insertions() -> None:
    replay = replay_xml_for_test(
        "1994/1344",
        mode="legal_pit",
        quiet=True,
        as_of="1995-04-01",
    )
    section_3 = extract_ir_sections(replay.materialized_state.ir)["chapter:1/section:3"]
    subsections = [child for child in section_3.children if child.kind is IRNodeKind.SUBSECTION]
    by_label = {child.label: " ".join(irnode_to_text(child).split()) for child in subsections}

    def numeric_label(label: str | None) -> int:
        return int(cast(str, label))

    assert sorted(by_label, key=numeric_label) == ["1", "2", "3", "4", "5", "6", "7"]
    assert "Hedelmäviinin happoisuuden säätelyssä saa käyttää ainoastaan" in by_label["7"]
    assert "bentsoehappopitoisuus" not in by_label["7"]
