"""Temporal layer for LawVM: compile_timelines + materialize_pit.

Phase 7 implementation. Three ingestion patterns:
  ops-first — compile_timelines(base, ops)
  states-first — ingest_uk_snapshots({date: IRStatute})
  dual — consolidated text as oracle, amendment chain as verification

All three produce the same output type: Dict[LegalAddress, ProvisionTimeline].
Query functions (Phase 8): select_active_version, diff_statute, provision_lineage.

API tier
--------
Stable kernel query/materialization surface, with explicitly marked policy seams
where policy remains caller-specific (for example default applicability
behavior when required scope is omitted).

Executable temporal authority is carried by explicit temporal events.
"""

from dataclasses import dataclass, replace as dc_replace
from datetime import date, timedelta
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, NamedTuple, Never, assert_never, final
from collections.abc import Callable, Iterable, Mapping, Sequence

if TYPE_CHECKING:
    from lawvm.core.timeline_selection import _RawQueryPopulation, TimelineRawQueryObservation, TimelineRawQueryRejection

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    ScopePredicate,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
    CommittedContributionWriteOrigin,
    build_legal_operation_without_scope_confidence,
    operation_write_origin_or_none,
    version_source_grouping_key,
)
from lawvm.core.branch_authority import (
    BranchContext,
    DEFAULT_ENACTED_CONTEXT,
    branch_context_from_operation,
    branch_context_from_source,
    operation_matches_overlay_context,
    source_matches_overlay_context,
)
from lawvm.core.ir_helpers import (
    irnode_content_hash,
    irnode_to_text,
    structural_subtree_hash,
)
from lawvm.core.population_admission import require_unique_element
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import StructuralAction, is_text_patch_replace
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.canonical_json import canonical_json_bytes
from lawvm.core.statute_facets import is_statute_title_address, statute_title_address
from lawvm.core.statute_tree_paths import STATUTE_SUPPLEMENTS_ROOT_LABEL
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.core.timeline_addresses import (
    STRUCTURAL_RENUMBER_SNAPSHOT_ATTR,
    _address_prefix_matches,
    _iter_nodes_with_address,
    _retarget_root_node,
    _sort_label_key,
    legal_address_identity_token,
    legal_address_sort_key,
)
from lawvm.core.timeline_consistency import (
    ConsistencyDivergence,
    ingest_consolidated,
    ingest_uk_snapshots,
    verify_consistency,
)
from lawvm.core.timeline_lineage import (
    LineageBranchAmbiguityError,
    LineageCycleError,
    affecting_acts as _affecting_acts,
    current_address_from_migration_events as _current_address_from_migration_events,
    diff_statute as _diff_statute,
    interacting_migration_events,
    lineage_address_chain as _lineage_address_chain_helper,
    lineage_segments as _lineage_segments_helper,
    modified_by_act as _modified_by_act,
    provision_lineage as _provision_lineage,
    same_wave_renumber_transit_selections as _same_wave_renumber_transit_selections,
    same_wave_renumber_vacated_destination_selections as _same_wave_renumber_vacated_destination_selections,
)
from lawvm.core.timeline_materialization import (
    MaterializationSelectionState as _MaterializationSelectionState,
    MigrationPrewaveOccupancy,
    SPARSE_PRESERVED_TAIL_ATTR as _SPARSE_PRESERVED_TAIL_ATTR,
    _descendant_is_at_or_before_ancestor,
    _stale_descendant_rank_is_dominated,
    apply_overlays as _apply_overlays_impl,
    admit_replay_bound_absences as _admit_replay_bound_absences,
    collect_tombstones as _collect_tombstones,
    materialize_body as _materialize_body,
    materialize_root_nodes as _materialize_root_nodes,
    project_materialization_selection_states as _project_materialization_selection_states,
    top_level_supplement_active as _top_level_supplement_active,
    withhold_detached_migration_scopes,
)
from lawvm.core.stage_result import StageResult
from lawvm.core.frozen_values import _jsonable_value
from lawvm.core.promotion_chain_carriers.execution_subject import (
    closed_ir_projection,
    closed_legal_operation_projection,
)
from lawvm.core.timeline_occurrence import (
    STANDALONE_EVENT_PLANNING_POLICY_ID,
    BaseVersionProducer,
    OperationVersionProducer,
    StandaloneEventAppendVersion,
    StandaloneEventOperationlessWriterSubject,
    StandaloneEventContradicted,
    StandaloneEventPlanApplicationContradicted,
    StandaloneEventPlanApplied,
    StandaloneEventAuthoritySelection,
    StandaloneEventNoWrite,
    StandaloneEventAuthoritySelectionPopulation,
    StandaloneEventPlanningInputPopulation,
    StandaloneEventPlanningOutcome,
    StandaloneEventPlanningRequest,
    StandaloneEventReplaceVersion,
    StandaloneEventSelectedOperationWriterSubject,
    StandaloneEventUnavailable,
    StandaloneEventWithheld,
    StandaloneEventWriteBatch,
    TemporalEventVersionProducer,
    TimelineHistoryEventOccurrencePopulation,
    TimelineNamedTargetBinding,
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    TimelineVersionDescendantPolicy,
    TimelineVersionExecution,
    TimelineVersionExecutionAccount,
    TimelineVersionExecutionDisposition,
    TimelineFrozenOutputProduct,
    TimelineMapWorkspaceFinishBundle,
    TimelineSnapshotOwnership,
    classify_timeline_snapshot_ownership,
    TimelineVersionIndexAccount,
    TimelineVersionDelta,
    selected_timeline_snapshot_ownership,
    TimelineDeclaredProducerPopulation,
    CommittedContributionVersionProducer,
    TimelineProducedVersionOutputRole,
    TimelineProducedVersionRow,
    TimelineSuccessorEnrichmentTransformation,
    TimelineVersionProductionJoin,
    TimelineMapWorkspace,
    _iter_timeline_base_seed_nodes,
    _provision_version_root,
    _ordered_temporal_event_population_root,
    _timeline_base_seed_identity_projection,
    _timeline_base_seed_rows,
    _timeline_input_address_projection,
    _timeline_input_rows_root,
    _timeline_input_source_projection as _timeline_input_source_projection,
    _timeline_intrinsic_temporal_event_projection,
    _timeline_input_temporal_event_projection,
    _decode_timeline_canonical_preimage,
    assemble_timeline_version_index,
    assign_timeline_input_occurrence_refs,
    bind_timeline_input_occurrence,
    bind_timeline_named_source_target,
    execute_timeline_version,
    skip_timeline_version_execution,
    timeline_temporal_event_occurrence_root,
    unique_timeline_input_occurrence_ref,
)
from lawvm.core.timeline_output_verification import (
    TimelineCheckedHistoryInputOutputExpectation,
    TimelineCheckedHistoryOutputBindingAgreement,
    TimelineGenesisHistoryOutputBindingAgreement,
    TimelineOrdinaryHistoryOutputBindingAgreement,
    TimelineOrdinaryHistoryOutputBindingDisagreement,
    bind_ordinary_history_composition_to_frozen_output,
    bind_genesis_initial_history_to_frozen_output,
    TimelineCheckedHistoryOutputBindingDisagreement,
    TimelineOutputVerificationAgreement,
    TimelineOutputVerificationDisagreement,
    bind_checked_history_input_to_frozen_output,
    verify_timeline_frozen_output,
)
from lawvm.core.timeline_results import (
    MaterializationCoverage,
    MaterializationLineagePlan,
    MaterializationResult,
    MaterializationStatus,
    TimelineBaseSeedAccount,
    TimelineAbsenceAdmissionContext,
    TimelineAbsenceWriteBinding,
    TimelineCompilationResult,
    TimelineCompilationInputAccount,
    TimelineCompilationInputResidual,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCheckedHistoryComposition,
    TimelineCheckedHistoryCompositionExpectedPopulation,
    TimelineCheckedHistoryCompositionAgreement,
    TimelineCheckedHistoryCompositionDisagreement,
    TimelineCheckedHistoryCompositionDisagreementCode,
    TimelineParentCompositionDisagreement,
    TimelineParentCompositionReceivingInput,
    TimelineParentCheckedCompositionRelation,
    TimelineParentCheckedOutputComposition,
    TimelineParentCompositionAgreement,
    TimelineParentCompositionOutputBindingAgreement,
    TimelineParentOrdinaryCompositionRelation,
    TimelineParentOrdinaryOutputComposition,
    TimelineParentCompositionOutputBindingDisagreement,
    TimelineParentCompositionRefusalCode,
    TimelineParentCompositionRefusalFinding,
    bind_timeline_parent_composition_to_frozen_output,
    check_timeline_parent_composition_receiving,
    TimelineCompleteHistoryInputAccount,
    TimelineCompleteHistoryInputAgreement,
    TimelineCommittedVersionInput,
    TimelineCommittedContributionCandidateDerivation,
    TimelineCommittedContributionPrimaryOutputDerivation,
    TimelineIssue,
    TimelineIssueKind,
    TimelinePreExecutionObservation,
    Timelines,
    TombstoneRecord,
    _absence_operation_population_root,
    _timeline_complete_history_input_account_from_legacy,
    check_timeline_complete_history_input_account,
    derive_committed_contribution_candidate,
    derive_committed_contribution_primary_output,
    derive_committed_contribution_version_producer,
    derive_committed_contribution_version_producers,
    timeline_checked_history_composition_output_projection,
    _project_received_timeline_checked_history_composition,
    timeline_ordinary_history_composition_output_projection,
    check_standalone_checked_history_ordinary_interval_occurrence_join,
    check_timeline_checked_history_composition,
    checked_history_composition_influence_rows,
    check_timeline_ordinary_history_composition,
    TimelineOrdinaryHistoryComposition,
    TimelineOrdinaryHistoryCompositionAgreement,
    TimelineOrdinaryHistoryCompositionExpectedPopulation,
    TimelineOrdinaryHistoryOriginalCustody,
    HistoryCompileInput,
    GenesisInitialHistory,
    NoContributionHistory,
    OrdinaryCompositionCompileInput,
    VerifiedTimelineCompilation,
    timeline_ordinary_history_original_custody_from_receiving,
    derive_committed_contribution_write_origin,
    TimelineInfluenceActivation,
    TimelineInfluenceQuery,
    TimelineInfluenceQueryType,
    TimelineRequiredEffectInfluenceAccount,
    VerifiedParentReceivingSubject,
    classify_timeline_required_effect_influence_account,
    absence_write_bindings_from_timelines,
    materialization_result_to_stage_account,
    require_materialized_statute,
)

from lawvm.core.timeline_plan import (
    IncumbentPrewritePlan, IncumbentOperationPlanningInput, compute_incumbent_prewrite_plan,
    TimelineCompilationPlan,
    TimelineHistoryOrderPolicy,
    TimelinePlanDependency,
    TimelinePlanEvent,
    TimelinePlanInputResidual,
    TimelinePlanIssue,
    TimelinePlanMigration,
    TimelinePlanApplicability,
    TimelinePlanOperationIdentity,
    TimelinePlanOperation,
    TimelinePlanOperationRef,
)
import lawvm.core.timeline_plan as _timeline_plan_module
from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.timeline_identity import (
    TimelineIdentityProjectionError,
    require_exact_timeline_identity_projection,
    timeline_identity_hash,
    timeline_identity_projection_error,
)
from lawvm.core.timeline_selection import (
    VersionSelectionAmbiguityError,
    VersionSelectionResult,
    applicability_matches,
    content_is_repeal_placeholder as _content_is_repeal_placeholder,
    eligible as _eligible,
    resolve_latest_candidates_ex as _resolve_latest_candidates_ex,
    select_active_version as _select_active_version,
    select_active_version_ex as _select_active_version_ex,
    select_active_version_ex_prevalidated as _select_active_version_ex_prevalidated,
    select_background_version as _select_background_version,
    select_temporary_version as _select_temporary_version,
    _validate_selection_query,
)
from lawvm.core.timeline_temporal_events import (
    TemporalOperationSelectionInput,
    TemporalOperationSelectionRow,
    build_temporal_event_selection_account,
    plan_standalone_temporal_event,
    temporal_overrides_for_op as _temporal_overrides_for_op,
)
from lawvm.core.temporary_expiry_presence import (
    TemporaryExpiryCandidate,
    TemporaryExpiryPresenceSubject,
    build_temporary_expiry_presence_account,
)
from lawvm.core.temporary_expiry_presence_checker import (
    check_temporary_expiry_presence_account,
)
from lawvm.core.text_split import apply_text_split
from lawvm.core.tree_ops import resolve_with_ordinals
from lawvm.core.range_migration import RangeMigrationSpec
from lawvm.core.commencement_totality_audit import (
    assert_selected_effect_totality,
)
from lawvm.core.execution_authorization import ExecutionAuthorization
from lawvm.core.operation_calculus import (
    project_operation_identity_population,
)
from lawvm.core.overlay_default_effect_execution_authorization_false_audit import (
    iter_overlay_default_effect_execution_authorization_false_violations,
)

# Compatibility re-exports while timeline address helpers migrate out.
_TIMELINE_ADDRESS_COMPAT_EXPORTS = (_iter_nodes_with_address,)
_TIMELINE_LINEAGE_COMPAT_EXPORTS = (_current_address_from_migration_events, _lineage_address_chain_helper)
_TIMELINE_TEMPORAL_COMPAT_EXPORTS = (_temporal_overrides_for_op,)
_TIMELINE_CONSISTENCY_COMPAT_EXPORTS = (
    ConsistencyDivergence,
    ingest_consolidated,
    ingest_uk_snapshots,
    verify_consistency,
)

_BODY_TOP_LEVEL_KINDS: frozenset[str] = frozenset(
    {"part", "chapter", "section", "division", "recital", "preamble", "p1group", "final"}
)
_IR_NODE_KIND_BY_VALUE: dict[str, IRNodeKind] = {kind.value: kind for kind in IRNodeKind}
_PARENT_STRUCTURAL_CHILD_KINDS: dict[str, frozenset[IRNodeKind]] = {
    "part": frozenset((IRNodeKind.CHAPTER,)),
    "chapter": frozenset((IRNodeKind.SECTION,)),
    "section": frozenset((IRNodeKind.SUBSECTION, IRNodeKind.ITEM)),
}
_MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR = "lawvm_materialize_as_absent_under_detached_horizon"

# Transparent payload carriers are not legal address components.  When two
# labelled descendants therefore flatten into one path, sparse ordinals are
# the typed identity witness that keeps both provisions alive in timeline
# maps.  This rule is deterministic and projection-free; the ordinal-bearing
# address is its emitted accounting record.
TIMELINE_FLATTENED_DUPLICATE_PAYLOAD_ORDINAL_RULE_ID = (
    "timeline.flattened_duplicate_payload_ordinal.v1"
)
TIMELINE_SCHEDULE_ROOT_PRESENTATION_ALIAS_RULE_ID = (
    "uk_replay_timeline_schedule_root_legacy_target_bound"
)
TIMELINE_ACTIVE_ANCESTOR_TARGET_BOUND_RULE_ID = (
    "timeline.target_bound_from_active_ancestor"
)

class TimelineOutputVerificationRefusal(RuntimeError):
    """The independent checker rejected a frozen serving product."""

    __slots__ = ("disagreement",)

    def __init__(
        self,
        *,
        disagreement: TimelineOutputVerificationDisagreement,
    ) -> None:
        if type(disagreement) is not TimelineOutputVerificationDisagreement:
            raise TypeError(
                "disagreement must be TimelineOutputVerificationDisagreement"
            )
        self.disagreement = disagreement
        super().__init__(
            "timeline frozen output verification disagreed: "
            f"{disagreement.code.value}:{disagreement.path}:"
            f"{disagreement.detail}"
        )


class TimelineCheckedHistoryOutputBindingRefusal(RuntimeError):
    """The compiler's checked history input does not join its finished output."""

    __slots__ = ("disagreement",)

    def __init__(self, *, disagreement: TimelineCheckedHistoryOutputBindingDisagreement) -> None:
        if type(disagreement) is not TimelineCheckedHistoryOutputBindingDisagreement:
            raise TypeError(
                "disagreement must be TimelineCheckedHistoryOutputBindingDisagreement"
            )
        self.disagreement = disagreement
        super().__init__(
            "timeline checked-history output binding disagreed: "
            f"{disagreement.code.value}:{disagreement.path}:{disagreement.detail}"
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ReplacementInput:
    """The selected snapshot and its exact operand, if that snapshot has one."""

    owner: LegalAddress
    version: ProvisionVersion
    content: IRNode | None
    through_transparent_carrier: bool = False


def _project_renumber_preimage(version: ProvisionVersion, content: IRNode) -> ProvisionVersion:
    return ProvisionVersion(
        effective=version.effective,
        enacted=version.enacted,
        expires=version.expires,
        variant_kind=version.variant_kind,
        content=content,
        source=version.source,
        operation_sequence=version.operation_sequence,
        applicability=version.applicability,
        content_hash=irnode_content_hash(content),
        replay_origin=version.replay_origin,
        snapshot_ownership=version.snapshot_ownership,
    )


class _TargetPrestateMissingScope(ValueError):
    def __init__(self, address: LegalAddress, dimensions: tuple[str, ...]) -> None:
        self.address = address
        self.dimensions = dimensions
        super().__init__(f"{address} requires {dimensions!r}")


def _day_after_iso(iso_date: str) -> str:
    """ISO date one day after ``iso_date``; passthrough for non-date strings.

    Used for boundary comparisons against the exclusive ``expires`` cutoff
    where the question is "still in force strictly after day D" (i.e.
    ``expires > D + 1``), not "still in force on day D" (``expires > D``).
    """
    import datetime as _dt

    try:
        return (_dt.date.fromisoformat(iso_date) + _dt.timedelta(days=1)).isoformat()
    except ValueError:
        return iso_date


def _apply_overlays(
    content: IRNode,
    parent_address: LegalAddress,
    active: dict[LegalAddress, IRNode | None],
    label_norm: Callable[[str], str] | None = None,
    active_prefixes: set[tuple[tuple[str, str], ...]] | None = None,
    issue_sink: list[TimelineIssue] | None = None,
    emit_warnings: bool = True,
) -> IRNode | None:
    return _apply_overlays_impl(
        content,
        parent_address,
        active,
        label_norm=label_norm,
        active_prefixes=active_prefixes,
        issue_sink=issue_sink,
        emit_warnings=emit_warnings,
        record_issue=_record_timeline_issue,
    )


_TIMELINE_MATERIALIZATION_COMPAT_EXPORTS = (_sort_label_key, _apply_overlays)


def _latest_eligible_version_without_scope(
    timeline: ProvisionTimeline,
    as_of: str,
) -> VersionSelectionResult:
    return _resolve_latest_candidates_ex(
        timeline.address,
        [v for v in timeline.versions if _eligible(v, as_of, "governing")],
    )


def _latest_substantive_version_at_or_before(
    timeline: ProvisionTimeline,
    as_of: str,
) -> VersionSelectionResult:
    return _resolve_latest_candidates_ex(
        timeline.address,
        [v for v in timeline.versions if v.effective <= as_of and v.content is not None],
    )


def _record_timeline_issue(
    issue_sink: list[TimelineIssue] | None,
    *,
    kind: TimelineIssueKind,
    message: str,
    address: LegalAddress | None = None,
    source_statute: str = "",
    witness_event_ids: tuple[str, ...] = (),
    witness_source_statutes: tuple[str, ...] = (),
    witness_execution_dates: tuple[str, ...] = (),
    emit_warnings: bool = True,
) -> None:
    issue = TimelineIssue(
        kind=kind,
        message=message,
        address=address,
        source_statute=source_statute,
        witness_event_ids=witness_event_ids,
        witness_source_statutes=witness_source_statutes,
        witness_execution_dates=witness_execution_dates,
    )
    if issue_sink is not None:
        issue_sink.append(issue)


def _require_version_execution_issue_kind(value: str) -> TimelineIssueKind:
    match value:
        case "unsupported_text_action":
            return "unsupported_text_action"
        case "missing_insert_payload":
            return "missing_insert_payload"
        case "missing_replace_payload":
            return "missing_replace_payload"
        case _:
            raise ValueError(
                "timeline version execution emitted unsupported issue kind "
                f"{value!r}"
            )


def _renumber_destination_payload_matches_root(
    payload: IRNode,
    destination: LegalAddress,
    *,
    label_norm: Callable[[str], str] | None,
) -> bool:
    """Prove that a RENUMBER payload names its exact destination root."""

    if destination.special is not None or not destination.path:
        return False
    destination_kind, destination_label = destination.path[-1]
    payload_label = payload.label
    if payload_label is None or payload.kind.value != destination_kind:
        return False
    if label_norm is not None:
        payload_label = label_norm(payload_label)
        destination_label = label_norm(destination_label)
    return payload_label == destination_label


# ---------------------------------------------------------------------------
# Core query: select active version at a date
# ---------------------------------------------------------------------------


def select_active_version(
    timeline: ProvisionTimeline,
    as_of: str,
    query_type: Literal["governing", "in_force"] = "governing",
    territory: str | None = None,
) -> ProvisionVersion | None:
    return _select_active_version(
        timeline,
        as_of,
        query_type=query_type,
        territory=territory,
    )


def select_background_version(
    timeline: ProvisionTimeline,
    as_of: str,
    query_type: Literal["governing", "in_force"] = "governing",
    territory: str | None = None,
    expires_as_of: str = "",
) -> ProvisionVersion | None:
    return _select_background_version(
        timeline,
        as_of,
        query_type=query_type,
        territory=territory,
        expires_as_of=expires_as_of,
    )


def select_temporary_version(
    timeline: ProvisionTimeline,
    as_of: str,
    query_type: Literal["governing", "in_force"] = "governing",
    territory: str | None = None,
    expires_as_of: str = "",
) -> ProvisionVersion | None:
    return _select_temporary_version(
        timeline,
        as_of,
        query_type=query_type,
        territory=territory,
        expires_as_of=expires_as_of,
    )


def select_active_version_ex(
    timeline: ProvisionTimeline,
    as_of: str,
    query_type: Literal["governing", "in_force"] = "governing",
    territory: str | None = None,
    expires_as_of: str = "",
) -> VersionSelectionResult:
    return _select_active_version_ex(
        timeline,
        as_of,
        query_type=query_type,
        territory=territory,
        expires_as_of=expires_as_of,
    )


# ---------------------------------------------------------------------------
# compile_timelines: ops-first path
# ---------------------------------------------------------------------------
# Every timeline key has a non-empty address path. ``LegalAddress.__post_init__``
# enforces that invariant when each key is constructed.


def _timeline_input_migration_projection(
    event: MigrationEvent,
    _event_type: type[MigrationEvent] = MigrationEvent,
    _projection_error: Callable[..., Never] = (
        timeline_identity_projection_error
    ),
    _project_address: Callable[[LegalAddress | None], JsonValue] = (
        _timeline_input_address_projection
    ),
    _validate_projection: Callable[..., JsonValue] = (
        require_exact_timeline_identity_projection
    ),
) -> JsonValue:
    """Project one migration event and retain opaque witnesses as residuals."""

    if type(event) is not _event_type:
        _projection_error(
            path="MigrationEvent",
            expected="exactly MigrationEvent",
        )
    projection: JsonValue = {
        "event_id": event.event_id,
        "kind": event.kind,
        "from_address": _project_address(event.from_address),
        "to_address": _project_address(event.to_address),
        "effective": event.effective,
        "source_statute": event.source_statute,
        "witness_type": type(event.witness).__name__ if event.witness is not None else None,
    }
    return _validate_projection(
        projection,
        path="timeline.migration_event",
    )


def _timeline_input_base_projection(
    base: IRStatute,
    _statute_type: type[IRStatute] = IRStatute,
    _project_node: Callable[[IRNode | None], JsonValue] = closed_ir_projection,
    _project_metadata: Callable[..., JsonValue] = _jsonable_value,
) -> JsonValue:
    """Project one exact base statute without live carrier-method dispatch."""

    if type(base) is not _statute_type:
        raise TypeError("timeline base projection requires an exact IRStatute")
    return {
        "statute_id": base.statute_id,
        "title": base.title,
        "body": _project_node(base.body),
        "supplements": [_project_node(node) for node in base.supplements],
        "metadata": _project_metadata(base.metadata, path="IRStatute.metadata"),
    }


def _build_timeline_compilation_input_account(
    base: IRStatute,
    ops: tuple[LegalOperation, ...],
    *,
    base_date: str,
    base_enacted_date: str,
    label_norm: Callable[[str], str] | None,
    label_normalization_policy_id: str | None,
    temporal_events: tuple[TemporalEvent, ...],
    authority_context: BranchContext,
    authorizations: tuple[ExecutionAuthorization, ...],
    migration_events: tuple[MigrationEvent, ...],
    _project_operation: Callable[[LegalOperation], JsonValue] = (
        closed_legal_operation_projection
    ),
    _project_base: Callable[[IRStatute], JsonValue] = (
        _timeline_input_base_projection
    ),
    _project_address: Callable[[LegalAddress | None], JsonValue] = (
        _timeline_input_address_projection
    ),
    _project_temporal_event: Callable[[TemporalEvent], JsonValue] = (
        _timeline_input_temporal_event_projection
    ),
    _project_migration_event: Callable[[MigrationEvent], JsonValue] = (
        _timeline_input_migration_projection
    ),
    _rows_root: Callable[[str, list[JsonValue]], str] = (
        _timeline_input_rows_root
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _structural_hash: Callable[[IRNode | None], str] = structural_subtree_hash,
    _operation_type: type[LegalOperation] = LegalOperation,
    _authorization_type: type[ExecutionAuthorization] = ExecutionAuthorization,
    _project_authorization: Callable[..., JsonValue] = (
        ExecutionAuthorization.to_dict
    ),
) -> TimelineCompilationInputAccount:
    """Build the complete-history input account before filtering/planning."""

    residuals: list[TimelineCompilationInputResidual] = []
    try:
        base_projection = _project_base(base)
    except (TypeError, ValueError) as exc:
        residuals.append(
            TimelineCompilationInputResidual(
                code="TIMELINE_INPUT_BASE_PROJECTION_UNAVAILABLE",
                subject=base.statute_id,
                detail=(
                    "IRStatute input could not cross the closed account boundary: "
                    f"{type(exc).__name__}: {str(exc)[:360]}"
                ),
            )
        )
        base_projection = {
            "statute_id": base.statute_id,
            "title": base.title,
            "body_structural_root": _structural_hash(base.body),
            "supplement_count": len(base.supplements),
        }

    operation_rows: list[JsonValue] = []
    for index, operation in enumerate(ops):
        try:
            projection = _project_operation(operation)
        except (TypeError, ValueError) as exc:
            residuals.append(
                TimelineCompilationInputResidual(
                    code="TIMELINE_INPUT_OPERATION_PROJECTION_UNAVAILABLE",
                    subject=(
                        operation.op_id
                        if type(operation) is _operation_type
                        else f"index:{index}"
                    ),
                    detail=(
                        "LegalOperation input could not cross the closed account boundary: "
                        f"{type(exc).__name__}: {str(exc)[:360]}"
                    ),
                )
            )
            if type(operation) is _operation_type:
                projection = {
                    "op_id": operation.op_id,
                    "sequence": operation.sequence,
                    "action": operation.action.value,
                    "target": _project_address(operation.target),
                    "payload_root": _structural_hash(operation.payload),
                    "projection_status": "unavailable",
                }
            else:
                projection = {
                    "input_index": index,
                    "projection_status": "unavailable",
                }
        operation_rows.append(projection)

    temporal_rows: list[JsonValue] = []
    for event in temporal_events:
        try:
            temporal_rows.append(_project_temporal_event(event))
        except TimelineIdentityProjectionError:
            raise
        except (TypeError, ValueError) as exc:
            residuals.append(
                TimelineCompilationInputResidual(
                    code="TIMELINE_INPUT_TEMPORAL_EVENT_PROJECTION_UNAVAILABLE",
                    subject=(event.event_id if type(event) is TemporalEvent else "unknown"),
                    detail=(
                        "TemporalEvent input could not cross the closed account boundary: "
                        f"{type(exc).__name__}: {str(exc)[:360]}"
                    ),
                )
            )
            if type(event) is TemporalEvent:
                temporal_rows.append(
                    {
                        "event_id": event.event_id,
                        "kind": event.kind,
                        "effective": event.effective,
                        "projection_status": "unavailable",
                    }
                )

    migration_rows = [_project_migration_event(event) for event in migration_events]
    for event in migration_events:
        if event.witness is not None:
            residuals.append(
                TimelineCompilationInputResidual(
                    code="TIMELINE_INPUT_MIGRATION_WITNESS_UNPROJECTED",
                    subject=event.event_id,
                    detail=(
                        "MigrationEvent.witness remains an opaque frontend/evidence "
                        f"carrier of type {type(event.witness).__name__}; it is retained "
                        "as a residual and is not reinterpreted by core."
                    ),
                )
            )

    authorization_rows: list[JsonValue] = []
    for index, authorization in enumerate(authorizations):
        if type(authorization) is not _authorization_type:
            residuals.append(
                TimelineCompilationInputResidual(
                    code="TIMELINE_INPUT_AUTHORIZATION_PROJECTION_UNAVAILABLE",
                    subject=f"index:{index}",
                    detail=(
                        "ExecutionAuthorization input crossed the closed account "
                        f"boundary as {type(authorization).__name__}, not the exact "
                        "typed carrier"
                    ),
                )
            )
            authorization_rows.append(
                {
                    "input_index": index,
                    "projection_status": "unavailable",
                }
            )
            continue
        try:
            authorization_rows.append(_project_authorization(authorization))
        except (TypeError, ValueError) as exc:
            residuals.append(
                TimelineCompilationInputResidual(
                    code="TIMELINE_INPUT_AUTHORIZATION_PROJECTION_UNAVAILABLE",
                    subject=f"index:{index}",
                    detail=(
                        "ExecutionAuthorization input could not cross the closed "
                        f"account boundary: {type(exc).__name__}: {str(exc)[:360]}"
                    ),
                )
            )
            authorization_rows.append(
                {
                    "input_index": index,
                    "projection_status": "unavailable",
                }
            )

    if label_normalization_policy_id is not None and (
        not isinstance(label_normalization_policy_id, str)
        or not label_normalization_policy_id.strip()
    ):
        raise ValueError(
            "label_normalization_policy_id must be a non-empty string or None"
        )
    if label_norm is None and label_normalization_policy_id is None:
        label_projection: JsonValue = {"present": False}
    elif label_norm is None:
        label_projection = {
            "present": True,
            "policy_id": label_normalization_policy_id,
            "callable": False,
        }
        residuals.append(
            TimelineCompilationInputResidual(
                code="TIMELINE_INPUT_LABEL_NORMALIZATION_POLICY_WITHOUT_CALLABLE",
                detail=(
                    "label normalization policy identity was supplied without the "
                    "callable that the incumbent timeline owner must execute"
                ),
            )
        )
    elif label_normalization_policy_id is None:
        label_projection = {"present": True, "identity": "callable-unrooted"}
        residuals.append(
            TimelineCompilationInputResidual(
                code="TIMELINE_INPUT_LABEL_NORMALIZATION_UNROOTED",
                detail=(
                    "label_norm is supplied as a callable without a typed rule/profile "
                    "identity; its presence is accounted but not treated as a closed semantic root"
                ),
            )
        )
    else:
        label_projection = {
            "present": True,
            "policy_id": label_normalization_policy_id,
            "callable": True,
        }

    authority_projection: JsonValue = {
        "authority_layer": authority_context.authority_layer,
        "legal_status": authority_context.legal_status,
        "branch_id": authority_context.branch_id,
        "scenario_id": authority_context.scenario_id,
    }
    return TimelineCompilationInputAccount(
        base_statute_id=base.statute_id,
        base_date=base_date,
        base_enacted_date=base_enacted_date,
        base_root=_identity_hash(base_projection),
        operation_root=_rows_root(
            "lawvm.timeline_input.operations.v1", operation_rows
        ),
        temporal_event_root=_rows_root(
            "lawvm.timeline_input.temporal_events.v1", temporal_rows
        ),
        migration_event_root=_rows_root(
            "lawvm.timeline_input.migration_events.v1", migration_rows
        ),
        authorization_root=_rows_root(
            "lawvm.timeline_input.authorizations.v1", authorization_rows
        ),
        authority_context_root=_identity_hash(authority_projection),
        label_normalization_root=_identity_hash(label_projection),
        operation_count=len(ops),
        temporal_event_count=len(temporal_events),
        migration_event_count=len(migration_events),
        authorization_count=len(authorizations),
        label_normalization_policy_id=label_normalization_policy_id,
        residuals=tuple(residuals),
    )


def _temporal_event_authority_binding(
    event: TemporalEvent,
    ops: Sequence[LegalOperation],
    *,
    event_occurrence_coordinate: int = 0,
) -> StandaloneEventAuthoritySelection:
    """Resolve exact authority provenance for a temporal event.

    Callers often pair an operation-group commencement with the lowering op
    but omit ``event.source``.  Inherit the first in-population op source for
    the same ``group_id`` and retain that exact operation occurrence.
    """

    if event.source is not None:
        return StandaloneEventAuthoritySelection(
            event_occurrence_coordinate=event_occurrence_coordinate,
            authority_source=event.source,
            selected_operation_occurrence_coordinate=None,
        )
    selector = event.target_operation
    if selector is not None:
        selected_operations = tuple(
            (coordinate, op)
            for coordinate, op in enumerate(ops)
            if op.op_id == selector.operation_id
            and op.source is not None
            and op.source.statute_id == selector.source_statute
        )
        if len(selected_operations) == 1:
            # An exact temporal selector is itself a typed provenance edge.
            # Use it to inherit the selected operation's authority, but only
            # after the selector identifies one operation; unmatched and
            # ambiguous selectors remain unbound and are withheld.
            coordinate, operation = selected_operations[0]
            return StandaloneEventAuthoritySelection(
                event_occurrence_coordinate=event_occurrence_coordinate,
                authority_source=operation.source,
                selected_operation_occurrence_coordinate=coordinate,
            )
    if not event.group_id:
        return StandaloneEventAuthoritySelection(
            event_occurrence_coordinate=event_occurrence_coordinate,
            authority_source=None,
            selected_operation_occurrence_coordinate=None,
        )
    for coordinate, op in enumerate(ops):
        if op.group_id == event.group_id and op.source is not None:
            return StandaloneEventAuthoritySelection(
                event_occurrence_coordinate=event_occurrence_coordinate,
                authority_source=op.source,
                selected_operation_occurrence_coordinate=coordinate,
            )
    return StandaloneEventAuthoritySelection(
        event_occurrence_coordinate=event_occurrence_coordinate,
        authority_source=None,
        selected_operation_occurrence_coordinate=None,
    )


def _temporal_event_authority_source(
    event: TemporalEvent,
    ops: list[LegalOperation],
    *,
    _authority_binding: Callable[
        ..., StandaloneEventAuthoritySelection
    ] = _temporal_event_authority_binding,
) -> OperationSource | None:
    """Compatibility accessor for the exact event authority binding."""

    return _authority_binding(event, ops).authority_source


def _build_timeline_base_seed_account(
    base: IRStatute,
    *,
    input_account: TimelineCompilationInputAccount,
    effective_seed_date: str,
    enacted_seed_date: str,
    label_norm: Callable[[str], str] | None,
    _seed_rows: Callable[..., list[JsonValue]] = _timeline_base_seed_rows,
    _rows_root: Callable[[str, list[JsonValue]], str] = (
        _timeline_input_rows_root
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _project_node: Callable[[IRNode | None], JsonValue] = closed_ir_projection,
    _input_account_root: Callable[[TimelineCompilationInputAccount], str] = (
        TimelineCompilationInputAccount.account_root.fget
    ),
) -> TimelineBaseSeedAccount:
    """Account for the exact base population seeded by the incumbent owner."""

    seeded_rows = _seed_rows(base, label_norm=label_norm)
    title_root = _identity_hash({"title": base.title})
    supplements_root = _identity_hash(
        {
            "supplements": [
                _project_node(supplement) for supplement in base.supplements
            ]
        }
    )
    seed_residuals = tuple(
        residual
        for residual in input_account.residuals
        if residual.code
        in {
            "TIMELINE_INPUT_BASE_PROJECTION_UNAVAILABLE",
            "TIMELINE_INPUT_LABEL_NORMALIZATION_UNROOTED",
            "TIMELINE_INPUT_LABEL_NORMALIZATION_POLICY_WITHOUT_CALLABLE",
        }
    )
    return TimelineBaseSeedAccount(
        input_account_root=_input_account_root(input_account),
        base_statute_id=base.statute_id,
        effective_seed_date=effective_seed_date,
        enacted_seed_date=enacted_seed_date,
        base_root=input_account.base_root,
        seeded_address_root=_rows_root(
            "lawvm.timeline_base_seed.addresses.v1", seeded_rows
        ),
        seeded_address_count=len(seeded_rows),
        seeded_occurrence_roots=tuple(_identity_hash(row) for row in seeded_rows),
        title_root=title_root,
        supplements_root=supplements_root,
        label_normalization_root=input_account.label_normalization_root,
        seed_status="degraded" if seed_residuals else "complete",
        residuals=seed_residuals,
    )


def build_timeline_absence_admission_context(
    base: IRStatute,
    operations: tuple[LegalOperation, ...],
    *,
    base_date: str = "",
    base_enacted_date: str = "",
    label_norm: Callable[[str], str] | None = None,
    label_normalization_policy_id: str | None = None,
    temporal_events: tuple[TemporalEvent, ...] = (),
    authority_context: BranchContext = DEFAULT_ENACTED_CONTEXT,
    authorizations: tuple[ExecutionAuthorization, ...] = (),
    migration_events: tuple[MigrationEvent, ...] = (),
) -> TimelineAbsenceAdmissionContext:
    """Compile a population and return its owned absence context.

    This compatibility helper no longer manufactures an authority context from
    caller-supplied rows.  It delegates to the real compile owner, so the
    returned root and write bindings are tied to that invocation; a context
    cannot be reused with a separately compiled or hand-edited timeline.
    """

    compiled = compile_timelines_ex(
        base,
        list(operations),
        base_date=base_date,
        base_enacted_date=base_enacted_date,
        label_norm=label_norm,
        label_normalization_policy_id=label_normalization_policy_id,
        temporal_events=temporal_events,
        authority_context=authority_context,
        authorizations=authorizations,
        migration_events=migration_events,
    )
    if compiled.absence_admission_context is None:
        raise RuntimeError(
            "compile_timelines_ex did not emit its absence admission context"
        )
    return compiled.absence_admission_context


def flattened_payload_descendants(
    payload: IRNode, root_address: LegalAddress
) -> tuple[tuple[LegalAddress, IRNode], ...]:
    """Return labelled payload descendants at addresses under ``root_address``.

    Transparent structural carriers are flattened and duplicate
    ``(kind, label)`` families receive sparse ordinals via the canonical
    owner in ``timeline_addresses``.
    """
    from lawvm.core.timeline_addresses import iter_flattened_addressed_descendants

    return iter_flattened_addressed_descendants(payload, root_address)


class _RequestedPayloadPaths(NamedTuple):
    requested: frozenset[LegalAddress]
    scoped_roots: frozenset[LegalAddress]
    blocked: frozenset[LegalAddress]


class _ExactScopePathNode:
    """One path step in the once-built exact-scope index."""

    __slots__ = ("by_group", "children")

    def __init__(self) -> None:
        self.by_group: dict[str | None, list[LegalAddress]] = {}
        self.children: dict[tuple[str, str], _ExactScopePathNode] = {}


class _ExactTemporalScopeIndex:
    """Normalized exact temporal scopes, keyed by compartment and path.

    Built with one walk of the operation list's temporal events. Later
    payload lookups follow ancestor or descendant steps; they do not walk
    the events again.
    """

    __slots__ = ("compartments",)

    def __init__(self) -> None:
        self.compartments: dict[str | None, _ExactScopePathNode] = {}


def _index_exact_temporal_scopes(
    temporal_events: Iterable[TemporalEvent],
    normalize: Callable[[LegalAddress], LegalAddress],
) -> _ExactTemporalScopeIndex:
    """Index each non-empty exact scope address once."""

    index = _ExactTemporalScopeIndex()
    for event in temporal_events:
        for address in event.scope.exact_addresses:
            if not address.path:
                continue
            normalized = normalize(address)
            node = index.compartments.get(normalized.root)
            if node is None:
                node = _ExactScopePathNode()
                index.compartments[normalized.root] = node
            for step in normalized.path:
                child = node.children.get(step)
                if child is None:
                    child = _ExactScopePathNode()
                    node.children[step] = child
                node = child
            node.by_group.setdefault(event.group_id, []).append(normalized)
    return index


def _payload_request_candidate_paths(
    operations: Sequence[LegalOperation],
    normalize: Callable[[LegalAddress], LegalAddress],
) -> tuple[LegalAddress, ...]:
    """Normalize operation targets, destinations, and text-split children once."""

    candidates: list[LegalAddress] = []
    for candidate in operations:
        for path in (candidate.target, candidate.destination):
            if path is not None and path.path:
                candidates.append(normalize(path))
        if candidate.text_split is not None and candidate.destination is not None:
            destination = candidate.destination
            for child in candidate.text_split.children:
                child_address = LegalAddress(
                    path=destination.path + ((child.kind.value, child.label),),
                    root=destination.root,
                )
                if child_address.path:
                    candidates.append(normalize(child_address))
    return tuple(candidates)


def _scoped_exact_roots(
    index: _ExactTemporalScopeIndex,
    group_id: str | None,
    root_address: LegalAddress,
) -> tuple[LegalAddress, ...]:
    """Exact scopes in ``group_id`` that are prefixes of ``root_address``."""

    node = index.compartments.get(root_address.root)
    if node is None:
        return ()
    found: list[LegalAddress] = []
    for step in root_address.path:
        child = node.children.get(step)
        if child is None:
            break
        node = child
        addresses = node.by_group.get(group_id)
        if addresses is None:
            continue
        for address in addresses:
            if root_address.has_prefix(address):
                found.append(address)
    return tuple(found)


def _blocked_exact_scopes(
    index: _ExactTemporalScopeIndex,
    group_id: str | None,
    root_address: LegalAddress,
) -> tuple[LegalAddress, ...]:
    """Exact scopes outside ``group_id`` that name ``root_address`` or a descendant."""

    node = index.compartments.get(root_address.root)
    if node is None:
        return ()
    for step in root_address.path:
        child = node.children.get(step)
        if child is None:
            return ()
        node = child
    found: list[LegalAddress] = []
    stack = [node]
    while stack:
        current = stack.pop()
        for event_group, addresses in current.by_group.items():
            if event_group == group_id:
                continue
            for address in addresses:
                if address.has_prefix(root_address):
                    found.append(address)
        stack.extend(current.children.values())
    return tuple(found)


def _select_requested_payload_paths(
    *,
    group_id: str | None,
    root_address: LegalAddress,
    candidates: Callable[[], Sequence[LegalAddress]],
    scope_index: _ExactTemporalScopeIndex,
) -> _RequestedPayloadPaths:
    """Resolve one payload root from the once-built scope index."""

    scoped_roots = frozenset(_scoped_exact_roots(scope_index, group_id, root_address))
    if not scoped_roots:
        return _RequestedPayloadPaths(frozenset(), frozenset(), frozenset())
    requested = frozenset(
        path
        for path in candidates()
        if path != root_address and path.has_prefix(root_address)
    )
    blocked = frozenset(_blocked_exact_scopes(scope_index, group_id, root_address))
    return _RequestedPayloadPaths(requested, scoped_roots, blocked)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _TimelineCompileOwnerReturn:
    """Facts one compile produces and returns. Callers do not supply sinks."""

    compile_context_root: str
    accepted_operations: tuple[LegalOperation, ...]
    execution_account: TimelineVersionExecutionAccount
    frozen_output_product: TimelineFrozenOutputProduct
    output_verification_agreement: TimelineOutputVerificationAgreement
    finish_bundle: TimelineMapWorkspaceFinishBundle
    plan_observation: TimelineCompilationPlan | None = None

    def prewrite_plan(self) -> IncumbentPrewritePlan:
        return self.execution_account.prewrite_plan

    def version_index_account(self) -> TimelineVersionIndexAccount:
        """Explicit compatibility view; modern history owns no supplied index."""
        return assemble_timeline_version_index(
            self.execution_account,
            versions_by_address=self.finish_bundle.timelines,
            enrichment_joins=self.finish_bundle.join_populations.enrichment_joins,
        )

    def __post_init__(self) -> None:
        if type(self.compile_context_root) is not str or not self.compile_context_root.startswith("sha256:"):
            raise ValueError("compile_context_root must be a sha256 root")
        if type(self.accepted_operations) is not tuple or any(
            type(operation) is not LegalOperation for operation in self.accepted_operations
        ):
            raise TypeError("accepted_operations must contain exact LegalOperation values")
        if type(self.execution_account) is not TimelineVersionExecutionAccount:
            raise TypeError("execution_account must be exact")
        if type(self.frozen_output_product) is not TimelineFrozenOutputProduct:
            raise TypeError("frozen_output_product must be exact")
        if type(self.output_verification_agreement) is not TimelineOutputVerificationAgreement:
            raise TypeError("output_verification_agreement must be exact")
        if type(self.finish_bundle) is not TimelineMapWorkspaceFinishBundle:
            raise TypeError("finish_bundle must be exact")
        if self.frozen_output_product is not self.finish_bundle.frozen_product:
            raise ValueError("frozen output must be the finish bundle's product")

def _refuse_missing_parent_composition_subject(
    *,
    parent_composition_receiving_input: TimelineParentCompositionReceivingInput | None,
    checked_history_composition: TimelineCheckedHistoryComposition | None,
    ordinary_history_composition: TimelineOrdinaryHistoryComposition | None,
    input_account: TimelineCompilationInputAccount,
    base: IRStatute,
    operations: tuple[LegalOperation, ...],
    temporal_events: tuple[TemporalEvent, ...],
    migration_events: tuple[MigrationEvent, ...],
    authority_context: BranchContext,
    authorizations: tuple[ExecutionAuthorization, ...],
    base_date: str,
    base_enacted_date: str,
    label_norm: Callable[[str], str] | None,
    label_normalization_policy_id: str | None,
) -> None:
    """Refuse a composition whose separate parent subject was omitted.

    Both compile entries call this with the invocation's one input account.
    The refused inputs, code, detail, and footing stay the same.
    """

    missing_subject_input: TimelineParentCompositionReceivingInput | None = None
    missing_subject_code = TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION
    missing_subject_family = "checked"
    if parent_composition_receiving_input is None:
        if (
            checked_history_composition is not None
            and checked_history_composition.parent_receiving_input is not None
        ):
            missing_subject_input = checked_history_composition.parent_receiving_input
        elif (
            ordinary_history_composition is not None
            and ordinary_history_composition.parent_receiving_input is not None
        ):
            missing_subject_input = ordinary_history_composition.parent_receiving_input
            missing_subject_code = TimelineParentCompositionRefusalCode.ORDINARY_PROOF_ABSENT
            missing_subject_family = "ordinary"
    if missing_subject_input is None:
        return
    bound_parent_input = missing_subject_input
    finding = TimelineParentCompositionRefusalFinding(
        code=missing_subject_code,
        path="parent_composition_receiving_input",
        detail=(
            f"lower Core entry is missing the separate exact original parent "
            f"receiving subject for its {missing_subject_family} composition"
        ),
    )
    disagreement = TimelineParentCompositionDisagreement(
        code=finding.code,
        path=finding.path,
        detail=finding.detail,
        findings=(finding,),
        parent_receiving_input=bound_parent_input,
    )
    raise TimelineCheckedHistoryCompositionRefusal(
        TimelineCheckedHistoryCompositionRefusalEvidence(
            disagreement=disagreement,
            composition=None,
            expected_population=None,
            compile_footing=TimelineCheckedHistoryCompositionCompileFooting(
                input_account=input_account,
                base=base,
                operations=operations,
                temporal_events=temporal_events,
                migration_events=migration_events,
                authority_context=authority_context,
                authorizations=authorizations,
                base_date=base_date,
                base_enacted_date=base_enacted_date,
                label_norm=label_norm,
                label_normalization_policy_id=label_normalization_policy_id,
            ),
            parent_receiving_input=bound_parent_input,
        )
    )


@final
class _UnownedHistoryPopulation(Exception):
    """The supplied expectation is not the population its composition owns.

    This is not a public refusal. The compile owner still runs the nominal
    checker so the existing population disagreement, path, and evidence stay.
    """


@final
class _OrdinaryCustodyAwaitingChecker(Exception):
    """Exact custody type is still the ordinary checker's refusal.

    ``compile_timelines_ex`` reports a population disagreement before this
    type error. Admission must not replace that disagreement.
    """


def _owned_population[T](supplied: T, owned: T) -> T:
    if supplied is owned or supplied == owned:
        return owned
    raise _UnownedHistoryPopulation()


def admit_history_compile_input(
    *,
    entry: Literal["compile_timelines", "compile_timelines_ex"],
    checked_transition_history_input: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None,
    genesis_initial_history: GenesisInitialHistory | None = None,
    checked_history_composition: TimelineCheckedHistoryComposition | None = None,
    checked_history_composition_expected_population: (
        TimelineCheckedHistoryCompositionExpectedPopulation | None
    ) = None,
    checked_history_composition_projection: dict[str, JsonValue] | None = None,
    checked_history_composition_expectation: bytes | None = None,
    ordinary_history_composition: TimelineOrdinaryHistoryComposition | None = None,
    ordinary_history_composition_expected_population: (
        TimelineOrdinaryHistoryCompositionExpectedPopulation | None
    ) = None,
    ordinary_history_composition_projection: dict[str, JsonValue] | None = None,
    ordinary_history_composition_expectation: bytes | None = None,
    ordinary_history_original_custody: TimelineOrdinaryHistoryOriginalCustody | None = None,
    parent_composition_receiving_input: (
        TimelineParentCompositionReceivingInput | None
    ) = None,
) -> (
    NoContributionHistory
    | GenesisInitialHistory
    | TimelineCheckedTransitionHistoryInputAccount
    | TimelineParentCheckedCompositionRelation
    | OrdinaryCompositionCompileInput
):
    """Admit exactly one history mode from the legacy keyword set.

    ``parent_composition_receiving_input`` stays an invocation anchor. It is
    not a history mode, and custody is not recovered from a pointer embedded
    in the candidate.
    """

    if genesis_initial_history is not None:
        if type(genesis_initial_history) is not GenesisInitialHistory:
            raise TypeError(
                "genesis_initial_history must be an exact GenesisInitialHistory"
            )
        if (
            checked_transition_history_input is not None
            or checked_history_composition is not None
            or ordinary_history_composition is not None
        ):
            raise ValueError(
                "genesis initial history cannot combine with amendment or "
                "ordinary history input"
            )
        if (
            checked_history_composition_projection is not None
            or checked_history_composition_expectation is not None
            or ordinary_history_composition_projection is not None
            or ordinary_history_composition_expectation is not None
            or ordinary_history_original_custody is not None
        ):
            raise ValueError(
                "genesis initial history cannot carry a composition projection"
            )

    if entry == "compile_timelines":
        if (
            checked_transition_history_input is not None
            and checked_history_composition is not None
        ):
            raise ValueError(
                "compile_timelines cannot combine a singular checked-history input "
                "with a checked-history composition"
            )
        if (checked_history_composition is None) != (
            checked_history_composition_expected_population is None
        ):
            raise ValueError(
                "checked-history composition requires its independently retained population"
            )
        if checked_history_composition is None and (
            checked_history_composition_projection is not None
            or checked_history_composition_expectation is not None
        ):
            raise ValueError(
                "checked-history composition projection requires its typed composition"
            )
        if (ordinary_history_composition is None) != (
            ordinary_history_composition_expected_population is None
        ):
            raise ValueError(
                "ordinary-history composition requires its independently retained population"
            )
        if ordinary_history_composition is None and (
            ordinary_history_composition_projection is not None
            or ordinary_history_composition_expectation is not None
            or ordinary_history_original_custody is not None
        ):
            raise ValueError(
                "ordinary-history composition projection requires its typed composition"
            )
        # The direct entry's existing branches prefer a checked composition,
        # then an ordinary composition, then a singular checked input. A
        # second family stays on that branch. ``compile_timelines_ex`` is
        # the entry that already refuses those mixes.
    elif entry == "compile_timelines_ex":
        if (
            checked_transition_history_input is not None
            and checked_history_composition is not None
        ):
            raise ValueError(
                "compile_timelines_ex cannot combine a singular checked-history input "
                "with a checked-history composition"
            )
        if (
            checked_history_composition is not None
            and ordinary_history_composition is not None
        ):
            raise ValueError(
                "compile_timelines_ex cannot combine checked-history and ordinary-history composition"
            )
        if (
            checked_transition_history_input is not None
            and ordinary_history_composition is not None
        ):
            raise ValueError(
                "compile_timelines_ex cannot combine a singular checked-history input "
                "with an ordinary-history composition"
            )
        if (ordinary_history_composition is None) != (
            ordinary_history_composition_expected_population is None
        ):
            raise ValueError(
                "ordinary-history composition requires its independently retained population"
            )
        if checked_history_composition is None and (
            checked_history_composition_expected_population is not None
        ):
            raise ValueError(
                "checked_history_composition_expected_population requires a composition"
            )
        if (
            ordinary_history_composition is None
            and ordinary_history_original_custody is not None
        ):
            raise ValueError(
                "ordinary-history original custody requires its typed composition"
            )
    else:
        raise ValueError("history admission entry is not a compile entry")

    def admit_singular() -> TimelineCheckedTransitionHistoryInputAccount:
        if entry == "compile_timelines_ex" and (
            type(checked_transition_history_input)
            is not TimelineCheckedTransitionHistoryInputAccount
        ):
            raise TypeError(
                "checked_transition_history_input must be an exact "
                "TimelineCheckedTransitionHistoryInputAccount"
            )
        if checked_transition_history_input is None:
            raise RuntimeError("singular checked history admission lost its input")
        return checked_transition_history_input

    def admit_checked() -> TimelineParentCheckedCompositionRelation:
        if checked_history_composition is None:
            raise RuntimeError("checked composition admission lost its composition")
        if entry == "compile_timelines":
            if type(checked_history_composition) is not TimelineCheckedHistoryComposition:
                raise TypeError("checked-history composition must be exact")
            if (
                type(checked_history_composition_expected_population)
                is not TimelineCheckedHistoryCompositionExpectedPopulation
            ):
                raise TypeError("checked-history retained population must be exact")
        else:
            if type(checked_history_composition) is not TimelineCheckedHistoryComposition:
                raise TypeError("checked_history_composition must be an exact composition")
            if (
                type(checked_history_composition_expected_population)
                is not TimelineCheckedHistoryCompositionExpectedPopulation
            ):
                raise TypeError(
                    "checked_history_composition requires its exact retained population"
                )
        if checked_history_composition_expected_population is None:
            raise TypeError("checked_history_composition requires its exact retained population")
        owned_expected = _owned_population(
            checked_history_composition_expected_population,
            checked_history_composition.expected_population,
        )
        if type(owned_expected) is not TimelineCheckedHistoryCompositionExpectedPopulation:
            raise TypeError("checked-history retained population must be exact")
        return TimelineParentCheckedCompositionRelation(
            composition=checked_history_composition,
            expected_population=owned_expected,
        )

    def admit_ordinary() -> OrdinaryCompositionCompileInput:
        if ordinary_history_composition is None:
            raise RuntimeError("ordinary composition admission lost its composition")
        if entry == "compile_timelines":
            if type(ordinary_history_composition) is not TimelineOrdinaryHistoryComposition:
                raise TypeError("ordinary-history composition must be exact")
            if (
                type(ordinary_history_composition_expected_population)
                is not TimelineOrdinaryHistoryCompositionExpectedPopulation
            ):
                raise TypeError("ordinary-history retained population must be exact")
        resolved_custody = _admit_ordinary_original_custody(
            entry=entry,
            ordinary_history_original_custody=ordinary_history_original_custody,
            parent_composition_receiving_input=parent_composition_receiving_input,
        )
        if entry == "compile_timelines_ex":
            if type(ordinary_history_composition) is not TimelineOrdinaryHistoryComposition:
                raise TypeError("ordinary_history_composition must be exact")
            if (
                type(ordinary_history_composition_expected_population)
                is not TimelineOrdinaryHistoryCompositionExpectedPopulation
            ):
                raise TypeError(
                    "ordinary_history_composition requires its exact retained population"
                )
            if type(resolved_custody) is not TimelineOrdinaryHistoryOriginalCustody:
                raise _OrdinaryCustodyAwaitingChecker()
        if ordinary_history_composition_expected_population is None:
            raise TypeError("ordinary_history_composition requires its exact retained population")
        owned_expected = _owned_population(
            ordinary_history_composition_expected_population,
            ordinary_history_composition.expected_population,
        )
        if type(owned_expected) is not TimelineOrdinaryHistoryCompositionExpectedPopulation:
            raise TypeError("ordinary-history retained population must be exact")
        return OrdinaryCompositionCompileInput(
            relation=TimelineParentOrdinaryCompositionRelation(
                composition=ordinary_history_composition,
                expected_population=owned_expected,
            ),
            original_custody=resolved_custody,
        )

    if genesis_initial_history is not None:
        return genesis_initial_history

    if entry == "compile_timelines":
        selected = (
            (checked_history_composition, admit_checked),
            (ordinary_history_composition, admit_ordinary),
            (checked_transition_history_input, admit_singular),
        )
    else:
        selected = (
            (checked_transition_history_input, admit_singular),
            (checked_history_composition, admit_checked),
            (ordinary_history_composition, admit_ordinary),
        )
    for supplied, admit_one in selected:
        if supplied is not None:
            return admit_one()
    return NoContributionHistory()


def _admit_ordinary_original_custody(
    *,
    entry: Literal["compile_timelines", "compile_timelines_ex"],
    ordinary_history_original_custody: TimelineOrdinaryHistoryOriginalCustody | None,
    parent_composition_receiving_input: TimelineParentCompositionReceivingInput | None,
) -> TimelineOrdinaryHistoryOriginalCustody:
    if entry == "compile_timelines":
        if parent_composition_receiving_input is None:
            raise ValueError(
                "ordinary-history composition requires the separate exact "
                "parent receiving input to derive its original custody"
            )
        derived = timeline_ordinary_history_original_custody_from_receiving(
            parent_composition_receiving_input
        )
        if ordinary_history_original_custody is not None and (
            type(ordinary_history_original_custody)
            is not TimelineOrdinaryHistoryOriginalCustody
            or ordinary_history_original_custody != derived
        ):
            raise ValueError(
                "ordinary-history original custody differs from the original "
                "parent receiving custody"
            )
        return derived
    if parent_composition_receiving_input is not None:
        derived = timeline_ordinary_history_original_custody_from_receiving(
            parent_composition_receiving_input
        )
        if (
            ordinary_history_original_custody is not None
            and ordinary_history_original_custody != derived
        ):
            raise ValueError(
                "ordinary-history original custody differs from the original "
                "parent receiving custody"
            )
        resolved: TimelineOrdinaryHistoryOriginalCustody | None = derived
    else:
        resolved = ordinary_history_original_custody
    if resolved is None:
        raise ValueError(
            "ordinary-history composition requires retained original selected-source "
            "and process custody separate from the returned candidate"
        )
    # Composition type errors still precede this custody type error. The
    # compile_timelines_ex caller checks the type after those errors.
    return resolved


def _compile_timelines_owner(
    base: IRStatute,
    ops: Sequence[LegalOperation],
    base_date: str = "",
    base_enacted_date: str = "",
    label_norm: Callable[[str], str] | None = None,
    temporal_events: tuple[TemporalEvent, ...] = (),
    issue_sink: list[TimelineIssue] | None = None,
    authority_context: BranchContext = DEFAULT_ENACTED_CONTEXT,
    # Overlay-tagged nodes default to
    # ``effect_execution_authorization=False`` and may affect legal state only
    # through a typed ``ExecutionAuthorization`` promotion event.
    # ``authorizations`` supplies the promotions accepted by this compilation
    # call. A node-side true claim without a matching promotion emits the
    # ``OVERLAY.UNAUTHORIZED_PROMOTION`` observation; the empty tuple accepts
    # no promotions.
    authorizations: tuple[ExecutionAuthorization, ...] = (),
    migration_events: tuple[MigrationEvent, ...] = (),
    capture_plan_observation: bool = False,
    plan_input_account_root: str = "",
    complete_history_input_root: str = "",
    complete_history_input_account: TimelineCompleteHistoryInputAccount | None = None,
    committed_contribution_producers: tuple[
        CommittedContributionVersionProducer, ...
    ] = (),
    checked_transition_history_input: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None,
    checked_history_composition: TimelineCheckedHistoryComposition | None = None,
    checked_history_composition_expected_population: (
        TimelineCheckedHistoryCompositionExpectedPopulation | None
    ) = None,
    checked_history_composition_projection: dict[str, JsonValue] | None = None,
    checked_history_composition_expectation: bytes | None = None,
    ordinary_history_composition: TimelineOrdinaryHistoryComposition | None = None,
    ordinary_history_composition_expected_population: (
        TimelineOrdinaryHistoryCompositionExpectedPopulation | None
    ) = None,
    ordinary_history_composition_projection: dict[str, JsonValue] | None = None,
    ordinary_history_composition_expectation: bytes | None = None,
    label_normalization_policy_id: str | None = None,
    *,
    ordinary_history_original_custody: TimelineOrdinaryHistoryOriginalCustody | None = None,
    _ordered_event_root: Callable[[tuple[TemporalEvent, ...]], str] = (
        _ordered_temporal_event_population_root
    ),
    _build_input_account: Callable[..., TimelineCompilationInputAccount] = (
        _build_timeline_compilation_input_account
    ),
    _complete_history_builder: Callable[
        ..., TimelineCompleteHistoryInputAccount
    ] = _timeline_complete_history_input_account_from_legacy,
    _complete_history_type: type[TimelineCompleteHistoryInputAccount] = (
        TimelineCompleteHistoryInputAccount
    ),
    _input_account_root: Callable[[TimelineCompilationInputAccount], str] = (
        TimelineCompilationInputAccount.account_root.fget
    ),
    parent_composition_receiving_input: (
        TimelineParentCompositionReceivingInput | None
    ) = None,
    compilation_input_account: TimelineCompilationInputAccount | None = None,
) -> _TimelineCompileOwnerReturn:
    """Build a ProvisionTimeline for each addressable provision.

    Seeds from base (one initial ProvisionVersion per provision at base_date),
    then appends a new ProvisionVersion for each LegalOperation. Operations
    are applied in explicit temporal-carrier order when available. Source
    provenance does not provide executable temporal authority. `OperationSource.enacted` remains
    provenance on the carrier and is not used as execution authority.

    Args:
        base:       The base statute (unamended original or earliest known state).
        ops:        LegalOperations in one or more authority lanes; this
                    function filters to `authority_context` plus the default
                    enacted baseline, then re-sorts them by explicit temporal
                    carrier.
        base_date:  Effective date of the base statute. Falls back to
                    base.metadata["enacted_date"] then "0000-00-00".
        base_enacted_date:
                    Enacted date for base provisions (used only as the
                    ``enacted`` field on seeded ProvisionVersions).  When
                    provided this is used instead of ``effective_base`` for
                    the ``enacted`` field, leaving ``effective`` unchanged.
                    This allows ``--query-type in_force`` to correctly exclude
                    pre-enactment queries (enacted > as_of → not eligible)
                    while keeping ``--query-type governing`` unaffected
                    (governing only checks ``effective``, not ``enacted``).
                    Falls back to ``effective_base`` when empty.
        authority_context:
                    Materialization authority lane. The default accepts only
                    enacted/commenced branchless operations. A non-default
                    context accepts the enacted baseline plus operations and
                    temporal events that exactly match that context.
        migration_events:
                    Explicit address-lineage events available to prove that an
                    otherwise absent exact REPLACE target is introduced as the
                    destination of the same amendment wave.
        complete_history_input_root:
                    Optional raw complete-history-input root. When supplied
                    without the typed account, compile rebuilds the typed
                    account and **rejects** a syntactically valid but
                    mismatched root. Prefer
                    ``complete_history_input_account``.
        complete_history_input_account:
                    Exact typed complete-history-input account the
                    workspace finish binds. When supplied, its input-account
                    root must join ``plan_input_account_root`` when that root
                    is also supplied. Finish binds this account, not a raw
                    root string.

    Returns:
        The compile-owned plan, accepted population, version index, frozen
        product, verifier agreement, and finish bundle. The serving map is
        ``finish_bundle.timelines``.

    """
    operation_population: tuple[LegalOperation, ...] = tuple(ops)
    temporal_event_population = (
        temporal_events if type(temporal_events) is tuple else tuple(temporal_events)
    )
    authorization_population = (
        authorizations if type(authorizations) is tuple else tuple(authorizations)
    )
    migration_event_population = (
        migration_events if type(migration_events) is tuple else tuple(migration_events)
    )
    ops = operation_population
    temporal_events = temporal_event_population
    authorizations = authorization_population
    migration_events = migration_event_population
    # One account per invocation. A caller that already built it from these
    # arguments passes that object; this owner does not build a second one.
    if compilation_input_account is None:
        input_account = _build_input_account(
            base,
            operation_population,
            base_date=base_date,
            base_enacted_date=base_enacted_date,
            label_norm=label_norm,
            label_normalization_policy_id=label_normalization_policy_id,
            temporal_events=temporal_event_population,
            authority_context=authority_context,
            authorizations=authorization_population,
            migration_events=migration_event_population,
        )
    else:
        input_account = compilation_input_account
    _refuse_missing_parent_composition_subject(
        parent_composition_receiving_input=parent_composition_receiving_input,
        checked_history_composition=checked_history_composition,
        ordinary_history_composition=ordinary_history_composition,
        input_account=input_account,
        base=base,
        operations=operation_population,
        temporal_events=temporal_event_population,
        migration_events=migration_event_population,
        authority_context=authority_context,
        authorizations=authorization_population,
        base_date=base_date,
        base_enacted_date=base_enacted_date,
        label_norm=label_norm,
        label_normalization_policy_id=label_normalization_policy_id,
    )
    if (
        parent_composition_receiving_input is not None
        and ordinary_history_composition is not None
        and ordinary_history_composition.parent_receiving_input
        is not parent_composition_receiving_input
    ):
        raise ValueError(
            "ordinary-history composition must bind the exact parent receiving subject"
        )
    if parent_composition_receiving_input is not None:
        parent_disagreement = check_timeline_parent_composition_receiving(
            parent_composition_receiving_input,
            actual_base=base,
            actual_input_account=input_account,
            actual_operations=operation_population,
            actual_temporal_events=temporal_event_population,
            actual_migration_events=migration_event_population,
            actual_authority_context=authority_context,
            actual_authorizations=authorization_population,
            actual_base_date=base_date,
            actual_base_enacted_date=base_enacted_date,
            actual_label_normalization_policy_id=label_normalization_policy_id,
            actual_checked_history_composition=checked_history_composition,
            actual_checked_history_expected_population=(
                checked_history_composition_expected_population
            ),
            actual_ordinary_history_composition=ordinary_history_composition,
            actual_ordinary_history_expected_population=(
                ordinary_history_composition_expected_population
            ),
        )
        if type(parent_disagreement) is TimelineParentCompositionDisagreement:
            raise TimelineCheckedHistoryCompositionRefusal(
                TimelineCheckedHistoryCompositionRefusalEvidence(
                    disagreement=parent_disagreement,
                    composition=None,
                    expected_population=None,
                    compile_footing=TimelineCheckedHistoryCompositionCompileFooting(
                        input_account=input_account,
                        base=base,
                        operations=operation_population,
                        temporal_events=temporal_event_population,
                        migration_events=migration_event_population,
                        authority_context=authority_context,
                        authorizations=authorization_population,
                        base_date=base_date,
                        base_enacted_date=base_enacted_date,
                        label_norm=label_norm,
                        label_normalization_policy_id=label_normalization_policy_id,
                    ),
                    parent_receiving_input=parent_composition_receiving_input,
                )
            )
        if type(parent_disagreement) is not TimelineParentCompositionAgreement:
            raise TypeError("Core parent receiver returned an unknown result")
    try:
        history_input = admit_history_compile_input(
            entry="compile_timelines",
            checked_transition_history_input=checked_transition_history_input,
            checked_history_composition=checked_history_composition,
            checked_history_composition_expected_population=(
                checked_history_composition_expected_population
            ),
            checked_history_composition_projection=checked_history_composition_projection,
            checked_history_composition_expectation=checked_history_composition_expectation,
            ordinary_history_composition=ordinary_history_composition,
            ordinary_history_composition_expected_population=(
                ordinary_history_composition_expected_population
            ),
            ordinary_history_composition_projection=ordinary_history_composition_projection,
            ordinary_history_composition_expectation=ordinary_history_composition_expectation,
            ordinary_history_original_custody=ordinary_history_original_custody,
            parent_composition_receiving_input=parent_composition_receiving_input,
        )
    except _UnownedHistoryPopulation:
        history_input = None
    if type(history_input) is TimelineCheckedTransitionHistoryInputAccount and (
        history_input is not checked_transition_history_input
    ):
        raise RuntimeError("admitted singular checked history is not the invocation input")
    if type(history_input) is TimelineParentCheckedCompositionRelation and (
        history_input.composition is not checked_history_composition
    ):
        raise RuntimeError("admitted checked composition is not the invocation composition")
    if type(history_input) is OrdinaryCompositionCompileInput and (
        history_input.relation.composition is not ordinary_history_composition
    ):
        raise RuntimeError("admitted ordinary composition is not the invocation composition")
    if type(history_input) is NoContributionHistory and (
        checked_transition_history_input is not None
        or checked_history_composition is not None
        or ordinary_history_composition is not None
    ):
        raise RuntimeError("admitted empty history dropped a supplied history input")
    composition_accounts: tuple[TimelineCheckedTransitionHistoryInputAccount, ...] = ()
    legacy_input_account_for_roots = input_account
    rebuilt_complete_history_input_account: TimelineCompleteHistoryInputAccount | None = None
    if checked_history_composition is not None:
        if type(checked_history_composition) is not TimelineCheckedHistoryComposition:
            raise TypeError("checked-history composition must be exact")
        if type(
            checked_history_composition_expected_population
        ) is not TimelineCheckedHistoryCompositionExpectedPopulation:
            raise TypeError("checked-history retained population must be exact")
        if complete_history_input_account is None:
            raise ValueError(
                "checked-history composition requires the exact compiler input account"
            )
        if type(complete_history_input_account) is not _complete_history_type:
            raise TypeError(
                "complete_history_input_account must be an exact "
                "TimelineCompleteHistoryInputAccount"
            )
        rebuilt_complete_history_input_account = _complete_history_builder(
            legacy_input_account_for_roots,
            ordered_temporal_event_root=_ordered_event_root(
                temporal_event_population
            ),
        )

        def refuse_composition(
            disagreement: TimelineCheckedHistoryCompositionDisagreement,
        ) -> Never:
            raise TimelineCheckedHistoryCompositionRefusal(
                TimelineCheckedHistoryCompositionRefusalEvidence(
                    disagreement=disagreement,
                    composition=checked_history_composition,
                    expected_population=checked_history_composition_expected_population,
                    compile_footing=TimelineCheckedHistoryCompositionCompileFooting(
                        input_account=legacy_input_account_for_roots,
                        base=base,
                        operations=operation_population,
                        temporal_events=temporal_event_population,
                        migration_events=migration_event_population,
                        authority_context=authority_context,
                        authorizations=authorization_population,
                        base_date=base_date,
                        base_enacted_date=base_enacted_date,
                        label_norm=label_norm,
                        label_normalization_policy_id=label_normalization_policy_id,
                    ),
                    supplied_complete_history_input_account=complete_history_input_account,
                    rebuilt_complete_history_input_account=rebuilt_complete_history_input_account,
                )
            )

        if complete_history_input_account != rebuilt_complete_history_input_account:
            refuse_composition(
                TimelineCheckedHistoryCompositionDisagreement(
                    code=TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT,
                    path="complete_history_input_account",
                    detail=(
                        "supplied complete history input differs from the account "
                        "rebuilt for this compile_timelines invocation"
                    ),
                    composition_root=checked_history_composition.composition_root,
                    composition=checked_history_composition,
                    supplied_expected_population=(
                        checked_history_composition_expected_population
                    ),
                ),
            )

        composition_check = check_timeline_checked_history_composition(
            checked_history_composition,
            expected_population=checked_history_composition_expected_population,
        )
        if type(composition_check) is not TimelineCheckedHistoryCompositionAgreement:
            refuse_composition(composition_check)
        # Standalone only. Parent receiving input keeps slot and date reconstruction.
        # These tuples are the pre-filter compiler inputs, including excluded authority.
        if (
            parent_composition_receiving_input is None
            and checked_history_composition.parent_receiving_input is None
        ):
            occurrence_join = (
                check_standalone_checked_history_ordinary_interval_occurrence_join(
                    checked_history_composition,
                    operations=operation_population,
                    temporal_events=temporal_event_population,
                    migration_events=migration_event_population,
                    expected_population=checked_history_composition_expected_population,
                )
            )
            if occurrence_join is not None:
                refuse_composition(occurrence_join)
        expected_population = checked_history_composition_expected_population
        if (
            expected_population.compiler_input_account_root != plan_input_account_root
            or expected_population.compiler_input_account_root
            != _input_account_root(legacy_input_account_for_roots)
            or expected_population.base_value_root
            != legacy_input_account_for_roots.base_root
        ):
            refuse_composition(
                TimelineCheckedHistoryCompositionDisagreement(
                    code=TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT,
                    path="compiler_input",
                    detail=(
                        "compiler input or timeline base value differs from retained expectation"
                    ),
                    composition_root=checked_history_composition.composition_root,
                    composition=checked_history_composition,
                    supplied_expected_population=(
                        checked_history_composition_expected_population
                    ),
                )
            )
        retained_influence_account = (
            checked_history_composition.retained_unresolved_influence_account
        )
        retained_influence_accounts = (
            checked_history_composition.retained_unresolved_influence_accounts
        )
        sibling_source_negative = checked_history_composition.sibling_source_negative
        composition_accounts = tuple(
            wave.account for wave in checked_history_composition.waves
        )
        if (
            not composition_accounts
            and retained_influence_account is None
            and not retained_influence_accounts
            and sibling_source_negative is None
        ):
            raise ValueError("checked-history composition has no intact wave accounts")
        if retained_influence_account is not None:
            if composition_accounts or sibling_source_negative is not None:
                raise ValueError(
                    "zero-wave retained influence composition refuses nonempty wave accounts"
                )
            if retained_influence_account.affected_work_id != base.statute_id:
                raise ValueError(
                    "checked-history composition and compile base name different affected works"
                )
        elif retained_influence_accounts:
            if composition_accounts or sibling_source_negative is not None:
                raise ValueError(
                    "zero-wave retained influence composition refuses nonempty wave accounts"
                )
            if any(
                row.account.affected_work_id != base.statute_id
                for row in retained_influence_accounts
            ):
                raise ValueError(
                    "checked-history composition and compile base name different affected works"
                )
        elif sibling_source_negative is not None:
            if len(composition_accounts) != 1:
                raise ValueError(
                    "single-wave sibling source-negative composition requires "
                    "exactly one checked wave"
                )
            if (
                sibling_source_negative.account.affected_work_id != base.statute_id
                or any(
                    account.affected_work_id != base.statute_id
                    for account in composition_accounts
                )
            ):
                raise ValueError(
                    "checked-history composition and compile base name different affected works"
                )
            if sibling_source_negative.account.committed_version_terminal_count != 0:
                raise ValueError(
                    "sibling source-negative composition refuses positive committed versions"
                )
        elif any(
            account.affected_work_id != base.statute_id
            for account in composition_accounts
        ):
            raise ValueError(
                "checked-history composition and compile base name different affected works"
            )
        retained_projection = timeline_checked_history_composition_output_projection(
            checked_history_composition,
            expected_population=expected_population,
        )
        retained_projection_bytes = canonical_json_bytes(retained_projection)
        if (
            type(checked_history_composition_projection) is not dict
            or type(checked_history_composition_expectation) is not bytes
            or checked_history_composition_projection != retained_projection
            or checked_history_composition_expectation != retained_projection_bytes
        ):
            refuse_composition(
                TimelineCheckedHistoryCompositionDisagreement(
                    code=TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT,
                    path="composition_output_projection",
                    detail=(
                        "composition output projection differs from its retained prewrite input"
                    ),
                    composition_root=checked_history_composition.composition_root,
                    composition=checked_history_composition,
                    supplied_expected_population=(
                        checked_history_composition_expected_population
                    ),
                )
            )
        # Caller bytes already equal this retained projection.
        checked_history_composition_projection = retained_projection
        checked_history_composition_expectation = retained_projection_bytes
    elif ordinary_history_composition is not None:
        if type(ordinary_history_composition) is not TimelineOrdinaryHistoryComposition:
            raise TypeError("ordinary-history composition must be exact")
        if type(
            ordinary_history_composition_expected_population
        ) is not TimelineOrdinaryHistoryCompositionExpectedPopulation:
            raise TypeError("ordinary-history retained population must be exact")
        # Original custody has exactly one anchor: the separately supplied
        # exact parent receiving subject.  A caller-supplied custody is only a
        # claim and must equal that derivation before any projection, freeze,
        # or output sink observes it.
        if parent_composition_receiving_input is None:
            raise ValueError(
                "ordinary-history composition requires the separate exact "
                "parent receiving input to derive its original custody"
            )
        derived_original_custody = (
            timeline_ordinary_history_original_custody_from_receiving(
                parent_composition_receiving_input
            )
        )
        if ordinary_history_original_custody is not None and (
            type(ordinary_history_original_custody)
            is not TimelineOrdinaryHistoryOriginalCustody
            or ordinary_history_original_custody != derived_original_custody
        ):
            raise ValueError(
                "ordinary-history original custody differs from the original "
                "parent receiving custody"
            )
        ordinary_history_original_custody = derived_original_custody
        composition_check = check_timeline_ordinary_history_composition(
            ordinary_history_composition,
            expected_population=ordinary_history_composition_expected_population,
            actual_operations=operation_population,
            actual_temporal_events=temporal_event_population,
            actual_migration_events=migration_event_population,
            original_custody=ordinary_history_original_custody,
        )
        if type(composition_check) is not TimelineOrdinaryHistoryCompositionAgreement:
            raise ValueError(
                "ordinary-history composition check failed: "
                f"{composition_check.code.value} at {composition_check.path}: "
                f"{composition_check.detail}"
            )
        retained_projection = timeline_ordinary_history_composition_output_projection(
            ordinary_history_composition,
            expected_population=ordinary_history_composition_expected_population,
            original_custody=ordinary_history_original_custody,
        )
        retained_projection_bytes = canonical_json_bytes(retained_projection)
        if (
            type(ordinary_history_composition_projection) is not dict
            or type(ordinary_history_composition_expectation) is not bytes
            or ordinary_history_composition_projection != retained_projection
            or ordinary_history_composition_expectation != retained_projection_bytes
        ):
            raise ValueError(
                "ordinary-history composition output projection differs from "
                "its retained prewrite input"
            )
        ordinary_history_composition_projection = retained_projection
        ordinary_history_composition_expectation = retained_projection_bytes
    # The direct compatibility entry historically attempted the singular
    # account even after admitting ordinary composition. Ordinary finish
    # refuses retained wave accounts, including an honest zero-output one.
    # Keep that refusal here so selecting one mode cannot erase another input.
    if (
        type(history_input) is OrdinaryCompositionCompileInput
        and checked_transition_history_input is not None
    ):
        if type(checked_transition_history_input) is not TimelineCheckedTransitionHistoryInputAccount:
            raise TypeError(
                "contribution history accounts must contain exact Core-neutral accounts"
            )
        singular_check = check_timeline_complete_history_input_account(
            checked_transition_history_input
        )
        if type(singular_check) is not TimelineCompleteHistoryInputAgreement:
            raise ValueError(
                "contribution zero-output terminals require CORE-1 agreement for wave 0"
            )
        if (
            not committed_contribution_producers
            and checked_transition_history_input.committed_version_terminal_count != 0
        ):
            raise ValueError("zero-only checked-history input refuses committed terminals")
        if committed_contribution_producers:
            raise ValueError(
                "ordinary-history composition refuses committed contribution producers"
            )
        raise ValueError("ordinary-history composition refuses retained wave accounts")
    if history_input is None:
        raise RuntimeError("history compatibility validation did not refuse unadmitted input")
    return _write_admitted_timelines(
        capture_plan_observation=capture_plan_observation,
        history_input=history_input,
        history_composition_projection=(
            checked_history_composition_projection
            if type(history_input) is TimelineParentCheckedCompositionRelation
            else ordinary_history_composition_projection
            if type(history_input) is OrdinaryCompositionCompileInput
            else None
        ),
        history_composition_expectation=(
            checked_history_composition_expectation
            if type(history_input) is TimelineParentCheckedCompositionRelation
            else ordinary_history_composition_expectation
            if type(history_input) is OrdinaryCompositionCompileInput
            else None
        ),
        base=base,
        ops=ops,
        base_date=base_date,
        base_enacted_date=base_enacted_date,
        label_norm=label_norm,
        temporal_events=temporal_events,
        issue_sink=issue_sink,
        authority_context=authority_context,
        authorizations=authorizations,
        migration_events=migration_events,
        plan_input_account_root=plan_input_account_root,
        complete_history_input_root=complete_history_input_root,
        complete_history_input_account=complete_history_input_account,
        committed_contribution_producers=committed_contribution_producers,
        _complete_history_builder=_complete_history_builder,
        input_account=input_account,
        rebuilt_complete_history_input_account=rebuilt_complete_history_input_account,
    )


def _write_admitted_timelines(
    *,
    history_input: HistoryCompileInput,
    history_composition_projection: dict[str, JsonValue] | None,
    history_composition_expectation: bytes | None,
    base: IRStatute,
    ops: Sequence[LegalOperation],
    base_date: str,
    base_enacted_date: str,
    label_norm: Callable[[str], str] | None,
    temporal_events: tuple[TemporalEvent, ...],
    issue_sink: list[TimelineIssue] | None,
    authority_context: BranchContext,
    authorizations: tuple[ExecutionAuthorization, ...],
    migration_events: tuple[MigrationEvent, ...],
    plan_input_account_root: str,
    complete_history_input_root: str,
    complete_history_input_account: TimelineCompleteHistoryInputAccount | None,
    committed_contribution_producers: tuple[CommittedContributionVersionProducer, ...],
    _complete_history_builder: Callable[..., TimelineCompleteHistoryInputAccount],
    input_account: TimelineCompilationInputAccount,
    rebuilt_complete_history_input_account: TimelineCompleteHistoryInputAccount | None,
    parent_composition_agreement: TimelineParentCompositionAgreement | None = None,
    capture_plan_observation: bool = False,
    _iter_seed_nodes: Callable[[IRStatute], tuple[tuple[LegalAddress, IRNode], ...]] = _iter_timeline_base_seed_nodes,
    _project_base_seed: Callable[..., JsonValue] = _timeline_base_seed_identity_projection,
    _project_operation: Callable[[LegalOperation], JsonValue] = closed_legal_operation_projection,
    _plan_identity_type: type[TimelinePlanOperationIdentity] = TimelinePlanOperationIdentity,
    _project_temporal_event: Callable[[TemporalEvent], JsonValue] = _timeline_input_temporal_event_projection,
    _project_migration_event: Callable[[MigrationEvent], JsonValue] = _timeline_input_migration_projection,
    _ordered_event_root: Callable[[tuple[TemporalEvent, ...]], str] = _ordered_temporal_event_population_root,
    _complete_history_type: type[TimelineCompleteHistoryInputAccount] = TimelineCompleteHistoryInputAccount,
    _input_account_root: Callable[
        [TimelineCompilationInputAccount], str
    ] = TimelineCompilationInputAccount.account_root.fget,
    _complete_history_account_root: Callable[
        [TimelineCompleteHistoryInputAccount], str
    ] = TimelineCompleteHistoryInputAccount.account_root.fget,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _temporal_event_occurrence_root: Callable[..., str] = timeline_temporal_event_occurrence_root,
    _project_intrinsic_temporal_event: Callable[
        [TemporalEvent], JsonValue
    ] = _timeline_intrinsic_temporal_event_projection,
    _renumber_payload_matches_root: Callable[..., bool] = _renumber_destination_payload_matches_root,
    _require_execution_issue_kind: Callable[[str], TimelineIssueKind] = _require_version_execution_issue_kind,
    _absence_operation_root: Callable[[tuple[LegalOperation, ...]], str] = _absence_operation_population_root,
    _select_temporal_event_authority: Callable[
        ..., StandaloneEventAuthoritySelection
    ] = _temporal_event_authority_binding,
    _standalone_event_planner: Callable[
        [StandaloneEventPlanningRequest], StandaloneEventPlanningOutcome
    ] = plan_standalone_temporal_event,
) -> _TimelineCompileOwnerReturn:
    """Write one admitted history against the captured original population.

    Legacy argument precedence and refusal handling end before this boundary.
    The writer cannot select another history mode from optional keywords.
    """
    if type(history_input) not in (
        NoContributionHistory,
        GenesisInitialHistory,
        TimelineCheckedTransitionHistoryInputAccount,
        TimelineParentCheckedCompositionRelation,
        OrdinaryCompositionCompileInput,
    ):
        raise TypeError("timeline writer requires one exact admitted history mode")
    emit_warnings = False
    if issue_sink is None:
        issue_sink = []
    temporal_event_population = temporal_events
    plan_issue_start = len(issue_sink) if issue_sink is not None else 0
    map_workspace = TimelineMapWorkspace(base_statute_id=base.statute_id)
    applied_event_outcomes: dict[int, StandaloneEventPlanApplied] = {}
    applied_scope_ends: dict[LegalAddress, str] = {}
    temporal_event_authority_bindings: tuple[
        StandaloneEventAuthoritySelection, ...
    ] = ()
    core_identity_operations = tuple(
        build_legal_operation_without_scope_confidence(operation)
        for operation in ops
    )
    operation_identity_population = project_operation_identity_population(
        core_identity_operations
    )

    def _has_timeline(address: LegalAddress) -> bool:
        return map_workspace.contains_address(address)

    def _get_timeline(address: LegalAddress) -> ProvisionTimeline | None:
        return map_workspace.get_timeline(address)

    def _ensure_empty_timeline(address: LegalAddress) -> None:
        map_workspace.install_empty_timeline(address)

    def _operation_producer(
        *,
        occurrence_coordinate: int,
    ) -> OperationVersionProducer:
        if occurrence_coordinate < 0 or occurrence_coordinate >= len(ops):
            raise ValueError("operation occurrence coordinate is outside input rows")
        core_operation = core_identity_operations[occurrence_coordinate]
        # Both production admission and the plan consume the same population
        # proof boundary.  A frontend derivation proposal appears here only
        # after Core joined it to one exact same-compile parent.
        identity_row = operation_identity_population.row_at(
            occurrence_coordinate
        )
        if identity_row.operation is not core_operation:
            raise RuntimeError(
                "operation identity population row lost its exact input member"
            )
        # The population boundary already froze and recompute-validated the
        # complete projection/root. Admission consumes that carrier fact
        # verbatim: no rebindable projector, proposal spelling, operation id,
        # sequence, or population coordinate can remint it here.
        operation_occurrence_root = (
            identity_row.producer_identity.producer_occurrence_root
        )
        return OperationVersionProducer(
            input_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=map_workspace._input_account_root,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=occurrence_coordinate,
            ),
            candidate_occurrence_root=_identity_hash(
                {
                    "schema": "timeline.operation_candidate_occurrence.internal.v2",
                    "operation_occurrence_root": operation_occurrence_root,
                }
            ),
            operation_occurrence_root=operation_occurrence_root,
            execution_terminal_receipt_root=_identity_hash(
                {
                    "schema": "timeline.operation_terminal.internal.v2",
                    "operation_occurrence_root": operation_occurrence_root,
                }
            ),
        )

    def _event_occurrence_root(event: TemporalEvent) -> str:
        return _temporal_event_occurrence_root(
            event,
            _project_event=_project_intrinsic_temporal_event,
            _identity_hash=_identity_hash,
        )

    def _land_produced_version(
        *,
        address: LegalAddress,
        version: ProvisionVersion,
        occurrence_coordinate: int,
        output_role: TimelineProducedVersionOutputRole,
    ) -> None:
        producer = _operation_producer(
            occurrence_coordinate=occurrence_coordinate,
        )
        if output_role is TimelineProducedVersionOutputRole.OPERATION_PRIMARY:
            map_workspace.land_operation_primary(
                address=address,
                version=version,
                occurrence_coordinate=occurrence_coordinate,
                candidate_occurrence_root=producer.candidate_occurrence_root,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
            )
        elif output_role is TimelineProducedVersionOutputRole.PAYLOAD_DESCENDANT:
            map_workspace.land_payload_descendant(
                address=address,
                version=version,
                occurrence_coordinate=occurrence_coordinate,
                candidate_occurrence_root=producer.candidate_occurrence_root,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
            )
        elif output_role is TimelineProducedVersionOutputRole.RENUMBER_SOURCE:
            map_workspace.land_renumber_source(
                address=address,
                version=version,
                occurrence_coordinate=occurrence_coordinate,
                candidate_occurrence_root=producer.candidate_occurrence_root,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
            )
        elif output_role is TimelineProducedVersionOutputRole.RENUMBER_DESTINATION:
            map_workspace.land_renumber_destination(
                address=address,
                version=version,
                occurrence_coordinate=occurrence_coordinate,
                candidate_occurrence_root=producer.candidate_occurrence_root,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
            )
        elif output_role is TimelineProducedVersionOutputRole.ANCESTOR_DERIVED_DESCENDANT:
            map_workspace.land_ancestor_derived_descendant(
                address=address,
                version=version,
                occurrence_coordinate=occurrence_coordinate,
                candidate_occurrence_root=producer.candidate_occurrence_root,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
            )
        else:
            raise ValueError(f"unsupported produced-version output role: {output_role}")

    def _apply_standalone_temporal_event_with_produced_rows(
        event: TemporalEvent,
        *,
        event_occurrence_ref: TimelineInputOccurrenceRef,
    ) -> None:
        event_root = _event_occurrence_root(event)
        event_producer = TemporalEventVersionProducer(
            event_occurrence_ref=event_occurrence_ref,
            event_occurrence_root=event_root,
        )
        event_coordinate = event_occurrence_ref.occurrence_coordinate
        authority_binding = temporal_event_authority_bindings[event_coordinate]
        operation_coordinate = (
            authority_binding.selected_operation_occurrence_coordinate
        )
        if operation_coordinate is None:
            subject = StandaloneEventOperationlessWriterSubject(
                event=event,
                event_producer=event_producer,
                target_statute=base.statute_id,
                authority_source=authority_binding.authority_source,
                branch_context=branch_context_from_source(
                    authority_binding.authority_source
                ),
                planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
            )
        else:
            authority_source = authority_binding.authority_source
            if authority_source is None:
                raise RuntimeError(
                    "selected event operation lost its authority source"
                )
            operation_producer = _operation_producer(
                occurrence_coordinate=operation_coordinate
            )
            selected_operation = ops[operation_coordinate]
            subject = StandaloneEventSelectedOperationWriterSubject(
                event=event,
                event_producer=event_producer,
                target_statute=base.statute_id,
                authority_source=authority_source,
                branch_context=branch_context_from_source(authority_source),
                planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
                selected_operation=selected_operation,
                selected_operation_producer=operation_producer,
            )
        request = map_workspace.build_standalone_event_planning_request(subject)
        outcome = _standalone_event_planner(request)
        application = map_workspace.apply_standalone_event_plan(outcome)
        if type(application) is StandaloneEventPlanApplicationContradicted:
            raise RuntimeError(
                "standalone-event plan was contradicted during workspace preflight: "
                f"{application.contradiction.kind.value}"
            )
        applied_event_outcomes[event_coordinate] = application
        canonical_outcome = application.planning_outcome
        if type(canonical_outcome) is StandaloneEventWriteBatch:
            for write in canonical_outcome.writes:
                # Track only boundaries established by an applied scope write.
                if event.kind in {"expire", "suspend"} and type(write) is StandaloneEventReplaceVersion:
                    applied_scope_ends[write.address] = write.successor_version.expires
                elif event.kind in {"commence", "revive"} and type(write) is StandaloneEventAppendVersion:
                    applied_scope_ends.pop(write.address, None)
        if issue_sink is not None:
            issue_sink.extend(canonical_outcome.diagnostics)

    # Step 1: seed from base statute
    effective_base = (
        base_date or base.metadata.get("enacted_date") or "0000-00-00"
    )
    # When base_enacted_date is explicitly provided (e.g. Finland FRBR signature_date),
    # use it as the enacted date for base provisions so that --query-type in_force
    # correctly excludes pre-enactment as_of dates.  governing queries are unaffected
    # because eligible() only checks v.effective for the governing path.
    enacted_base = base_enacted_date or effective_base

    def _norm_addr(addr: LegalAddress) -> LegalAddress:
        """Normalize labels in address using label_norm callback."""
        if label_norm is None:
            return addr
        normalized_path = tuple(
            (kind, label_norm(label)) for kind, label in addr.path
        )
        if normalized_path == addr.path:
            return addr
        return LegalAddress(
            path=normalized_path,
            special=addr.special,
            ordinals=addr.ordinals,
            root=addr.root,
        )

    # Pure base seed plan: versions and producers are constructed (and the
    # base partition of the producer denominator is thereby fixed) before any
    # timeline write. The actual seed writes run after the full five-partition
    # declaration below. Base producer refs keep their own base occurrence
    # root as input account root: the workspace-level legacy input account
    # root is not yet bound when the base partition is fixed.
    base_seed_plan: list[tuple[LegalAddress, ProvisionVersion, BaseVersionProducer]] = []
    for address, node in _iter_seed_nodes(base):
        address = _norm_addr(address)
        initial_version = ProvisionVersion(
            effective=effective_base,
            enacted=enacted_base,
            content=node,
            content_hash=irnode_content_hash(node),
        )
        base_root = _identity_hash(
            _project_base_seed(
                address,
                content_root=initial_version.content_hash,
            )
        )
        base_seed_plan.append(
            (
                address,
                initial_version,
                BaseVersionProducer(
                    input_occurrence_ref=TimelineInputOccurrenceRef(
                        input_account_root=base_root,
                        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                        occurrence_coordinate=len(base_seed_plan),
                    ),
                    base_occurrence_root=base_root,
                    terminal_receipt_root=base_root,
                    seed_kind="structural",
                ),
            )
        )

    # Base supplements are seeded in the supplements compartment. An explicit
    # supplements-root schedule target may still use the documented numeric
    # presentation label. Bind that target only to the unique enacted
    # supplement the base already owns. This is not a search fallback: the
    # candidate must come from ``base.supplements``, match the full suffix
    # (including ordinals), and use only that schedule-label alias. A rootless
    # spelling is used only when that spelling is the address actually owned.
    supplement_schedule_aliases: list[tuple[LegalAddress, LegalAddress]] = []
    for supplement in base.supplements:
        for supplement_address, _node in _iter_nodes_with_address(supplement):
            supplement_addr: LegalAddress = supplement_address
            rooted_address: LegalAddress = dc_replace(
                supplement_addr,
                root=STATUTE_SUPPLEMENTS_ROOT_LABEL,
            )
            legacy_address: LegalAddress = dc_replace(rooted_address, root=None)
            supplement_schedule_aliases.append((rooted_address, legacy_address))

    def _schedule_root_labels_equivalent(lhs: str, rhs: str) -> bool:
        lhs_folded = lhs.casefold().strip()
        rhs_folded = rhs.casefold().strip()
        if lhs_folded == rhs_folded:
            return True
        lhs_tail = lhs_folded.removeprefix("schedule ").strip()
        rhs_tail = rhs_folded.removeprefix("schedule ").strip()
        return lhs_tail == rhs_tail

    def _schedule_path_labels_equivalent(
        lhs_kind: str,
        lhs_label: str,
        rhs_kind: str,
        rhs_label: str,
    ) -> bool:
        """Match one typed schedule child without crossing its identity kind.

        UK source targets commonly write a numeric part label (``part:1``),
        while the enacted forest presents the same typed node as ``PART 1``.
        This is a presentation alias beneath an already-proven schedule root;
        no other child label is widened and kind mismatches remain unresolved.
        """

        if lhs_kind.casefold() != rhs_kind.casefold():
            return False
        lhs_folded = lhs_label.casefold().strip()
        rhs_folded = rhs_label.casefold().strip()
        if lhs_folded == rhs_folded:
            return True
        if lhs_kind.casefold() != "part":
            return False
        return lhs_folded.removeprefix("part ").strip() == rhs_folded.removeprefix(
            "part "
        ).strip()

    def _schedule_root_alias_target(
        address: LegalAddress,
    ) -> LegalAddress | None:
        if (
            address.root != STATUTE_SUPPLEMENTS_ROOT_LABEL
            or address.special is not None
            or not address.path
            or address.path[0][0].casefold() != "schedule"
        ):
            return None
        matches: list[LegalAddress] = []
        for rooted_address, legacy_address in supplement_schedule_aliases:
            if len(rooted_address.path) != len(address.path):
                continue
            if rooted_address.ordinals != address.ordinals:
                continue
            if rooted_address.path[0][0].casefold() != "schedule":
                continue
            if not _schedule_root_labels_equivalent(
                rooted_address.path[0][1],
                address.path[0][1],
            ):
                continue
            if len(rooted_address.path) != len(address.path):
                continue
            if not all(
                _schedule_path_labels_equivalent(
                    rooted_kind,
                    rooted_label,
                    requested_kind,
                    requested_label,
                )
                for (rooted_kind, rooted_label), (
                    requested_kind,
                    requested_label,
                ) in zip(rooted_address.path[1:], address.path[1:], strict=True)
            ):
                continue
            if rooted_address in _base_plan_universe or _has_timeline(rooted_address):
                matches.append(rooted_address)
            elif legacy_address in _base_plan_universe or _has_timeline(legacy_address):
                matches.append(legacy_address)
        if len(matches) != 1:
            return None
        owned_target = require_unique_element(
            matches,
            subject="timeline.legacy_address_match",
        )
        if owned_target not in _base_plan_universe and not _has_timeline(owned_target):
            return None
        return owned_target
    title_address = _norm_addr(statute_title_address())
    title_node = IRNode(
        kind=IRNodeKind.CONTENT,
        text=base.title,
        attrs={"facet": "statute_title"},
    )
    title_version = ProvisionVersion(
        effective=effective_base,
        enacted=enacted_base,
        content=title_node,
        content_hash=irnode_content_hash(title_node),
    )
    title_root = _identity_hash(
        _project_base_seed(
            title_address,
            content_root=title_version.content_hash,
            facet="statute_title",
        )
    )
    title_producer = BaseVersionProducer(
        input_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=title_root,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=len(base_seed_plan),
        ),
        base_occurrence_root=title_root,
        terminal_receipt_root=title_root,
        seed_kind="title_or_facet",
    )
    # The planned-but-not-yet-written base universe. Named-target binding
    # reads the union of this universe and the live map so that temporal
    # selection (which runs before the seed writes) observes exactly the
    # address population the seeds will establish, and later reads observe
    # the live map unchanged.
    _base_plan_universe: dict[LegalAddress, None] = {
        **{planned_address: None for planned_address, _v, _p in base_seed_plan},
        title_address: None,
    }

    # Exact-address lookup only: callers must provide the canonical source
    # address they intend to modify. Renumber destinations are the one exception
    # to the "must already exist" rule because the new canonical address is
    # often introduced by the move itself.
    active_selection_cache: dict[LegalAddress, dict[str, VersionSelectionResult]] = {}

    def _select_active_cached(
        timeline: ProvisionTimeline,
        effective: str,
    ) -> VersionSelectionResult:
        address_cache = active_selection_cache.get(timeline.address)
        cached = address_cache.get(effective) if address_cache is not None else None
        if cached is not None:
            return cached
        selected = select_active_version_ex(
            timeline,
            effective,
            query_type="governing",
            territory=None,
        )
        if address_cache is None:
            active_selection_cache[timeline.address] = {effective: selected}
        else:
            address_cache[effective] = selected
        return selected

    def _require_write_prestate(
        selected: VersionSelectionResult | ProvisionVersion | None,
        *,
        before_effective: str = "",
    ) -> ProvisionVersion | None:
        """Keep a selected history conflict distinct from a missing version."""
        if isinstance(selected, VersionSelectionResult):
            conflicts = tuple(
                conflict for conflict in selected.precedence_conflicts
                if not before_effective or conflict.effective < before_effective
            )
            if conflicts:
                raise VersionSelectionAmbiguityError(conflicts)
            return selected.version
        return selected

    def _select_write_prestate(
        timeline: ProvisionTimeline,
        effective: str,
    ) -> ProvisionVersion | None:
        # Live, non-wave-bound reads can observe unfinished same-day claims.
        return _require_write_prestate(
            _select_active_cached(timeline, effective), before_effective=effective,
        )

    def _owned_timeline_map() -> dict[LegalAddress, ProvisionTimeline]:
        return dict(map_workspace.iter_timeline_items())

    def _bind_named_target(named: LegalAddress):
        """Bind a named source target to an owned timeline key.

        Membership is tested against the planned base universe plus the live
        map: before the base seed writes run this is exactly the address
        population the seeds will establish; afterwards it equals the live
        map.
        """
        return bind_timeline_named_source_target(
            named,
            owned_addresses={**_base_plan_universe, **_owned_timeline_map()},
            normalize=_norm_addr,
            schedule_root_alias=_schedule_root_alias_target(_norm_addr(named)),
        )

    def _base_ordinal_target(target: LegalAddress) -> IRNode | None:
        """Prove an ordinal-bearing target names one node in the base forest.

        Base seeding intentionally keeps the legacy label-only address index;
        duplicate labels therefore cannot provide an exact key for a sparse
        ordinal address.  This proof walks the selected statute compartment
        with the typed ordinal resolver instead of treating a label match (or
        iteration order) as authority.  Unknown roots remain unresolved.
        """

        if not target.path or not target.ordinals:
            return None
        if target.root is None:
            root = base.body
        elif target.root == STATUTE_SUPPLEMENTS_ROOT_LABEL:
            root = IRNode(
                kind=IRNodeKind.BODY,
                label=STATUTE_SUPPLEMENTS_ROOT_LABEL,
                children=base.supplements,
            )
        else:
            return None
        normalized_target = _norm_addr(target)
        return resolve_with_ordinals(
            root,
            normalized_target.path,
            dict(normalized_target.ordinals),
        )

    def _seed_payload_descendants(
        root_address: LegalAddress,
        payload: IRNode | None,
        *,
        effective: str,
        enacted: str,
        expires: str,
        variant_kind: Literal["permanent", "temporary"],
        source: OperationSource | None,
        operation_sequence: int,
        applicability: list[ScopePredicate],
        replay_origin: ProvisionWriteOrigin | None = None,
        producer_occurrence_coordinate: int | None = None,
        requested_paths: frozenset[LegalAddress] | None = None,
        requested_roots: frozenset[LegalAddress] = frozenset(),
        blocked_paths: frozenset[LegalAddress] = frozenset(),
    ) -> None:
        """Index descendants of a complete parent ``REPLACE`` snapshot.

        A source-owned parent replacement is a complete subtree snapshot, so
        descendants need direct timeline rows for lineage queries and for a
        later migration that names one of those descendants.  ``INSERT`` is
        deliberately excluded: a newly introduced parent must remain
        ancestor-owned until an independently typed child operation lands, so
        an exact child temporal scope cannot be satisfied by parent text.
        When ``requested_paths`` is supplied, only descendants on an
        explicitly named operation/temporal path are indexed; this preserves
        the parent-owned boundary while still giving exact-scope consumers a
        source-owned row.
        """
        if payload is None:
            return

        # Transparent UK carriers (for example anonymous ``p1group`` nodes)
        # are deliberately omitted from ``LegalAddress.path``. Payload
        # seeding uses the same flattened-address owner as base traversal.
        for child_address, child in flattened_payload_descendants(
            payload, root_address
        ):
            blocked = any(
                blocked_path.has_prefix(child_address)
                for blocked_path in blocked_paths
            )
            child_requested = requested_paths is None or any(
                requested != root_address
                and requested.has_prefix(child_address)
                for requested in requested_paths
            ) or any(
                child_address.has_prefix(requested_root)
                for requested_root in requested_roots
            )
            child_requested = child_requested and not blocked
            if child_requested:
                child_replay_origin = (
                    replay_origin._retarget_for_compilation(child_address)
                    if replay_origin is not None
                    else None
                )
                child_version = ProvisionVersion(
                    effective=effective,
                    enacted=enacted,
                    expires=expires,
                    variant_kind=variant_kind,
                    content=child,
                    source=source,
                    operation_sequence=operation_sequence,
                    applicability=list(applicability),
                    content_hash=irnode_content_hash(child),
                    replay_origin=child_replay_origin,
                )
                child_timeline = _get_timeline(child_address)
                if child_timeline is None:
                    _install_timeline_version(
                        child_address,
                        child_version,
                        producer_occurrence_coordinate=producer_occurrence_coordinate,
                        output_role=TimelineProducedVersionOutputRole.PAYLOAD_DESCENDANT,
                    )
                elif not any(
                    version.effective == child_version.effective
                    and version.enacted == child_version.enacted
                    and version.expires == child_version.expires
                    and version.operation_sequence == child_version.operation_sequence
                    and version.content_hash == child_version.content_hash
                    for version in child_timeline.versions
                ):
                    _write_timeline_version(
                        child_timeline,
                        child_version,
                        producer_occurrence_coordinate=producer_occurrence_coordinate,
                        output_role=TimelineProducedVersionOutputRole.PAYLOAD_DESCENDANT,
                    )

    # Targets, destinations, and text-split children are normalized once, on
    # the first row whose group has an exact root scope. Exact temporal
    # scopes are indexed on the first payload-path lookup; later rows only
    # follow that index.
    payload_request_candidates: tuple[LegalAddress, ...] | None = None
    exact_scope_index: _ExactTemporalScopeIndex | None = None

    def _payload_request_candidates() -> tuple[LegalAddress, ...]:
        nonlocal payload_request_candidates
        if payload_request_candidates is None:
            payload_request_candidates = _payload_request_candidate_paths(
                ops,
                _norm_addr,
            )
        return payload_request_candidates

    def _exact_scope_index() -> _ExactTemporalScopeIndex:
        nonlocal exact_scope_index
        if exact_scope_index is None:
            exact_scope_index = _index_exact_temporal_scopes(
                temporal_events,
                _norm_addr,
            )
        return exact_scope_index

    def _requested_payload_paths(
        operation: LegalOperation,
        root_address: LegalAddress,
    ) -> _RequestedPayloadPaths:
        """Return exact-scope requests that justify indexing one payload.

        A parent payload is allowed to seed a descendant only when the
        parent's own temporal event declares an exact root scope.  Future
        child events from another group block that child until its own event;
        ordinary operation targets alone remain ancestor-owned and therefore
        still exercise the normal parent-snapshot resolver.
        """
        return _select_requested_payload_paths(
            group_id=operation.group_id,
            root_address=root_address,
            candidates=_payload_request_candidates,
            scope_index=_exact_scope_index(),
        )

    def _labels_match(lhs: str, rhs: str) -> bool:
        if label_norm is None:
            return lhs == rhs
        return label_norm(lhs) == label_norm(rhs)

    def _resolve_relative_path(
        content: IRNode,
        target: LegalAddress,
        *,
        parent_depth: int,
    ) -> tuple[IRNode, bool] | None:
        def _matching_children(
            node: IRNode,
            kind_name: str,
            label: str,
            *,
            through_transparent: bool = False,
        ) -> list[tuple[IRNode, bool]]:
            """Resolve a path step through anonymous presentation carriers.

            Anonymous ``crossheading``/``p1group`` nodes are not legal
            address components.  They may therefore be traversed only as
            transparent carriers; labelled wrong-kind children never
            become candidates.  The boolean witness is retained so the
            caller can emit the named recovery observation when this seam
            is what made the target resolvable.
            """

            matches: list[tuple[IRNode, bool]] = []
            for candidate in node.children:
                if candidate.label is None:
                    if candidate.kind.value == kind_name and not label:
                        matches.append((candidate, through_transparent))
                    else:
                        matches.extend(
                            _matching_children(
                                candidate,
                                kind_name,
                                label,
                                through_transparent=True,
                            )
                        )
                elif (
                    candidate.kind.value == kind_name
                    and _labels_match(candidate.label, label)
                ):
                    matches.append((candidate, through_transparent))
            return matches

        node = content
        traversed_transparent = False
        for relative_index, (kind_name, label) in enumerate(target.path[parent_depth:]):
            matches = tuple(_matching_children(node, kind_name, label))
            ordinal = target.ordinal_at(
                parent_depth + relative_index
            )
            if ordinal is not None:
                if ordinal > len(matches):
                    return None
                node, crossed_carrier = matches[ordinal - 1]
                traversed_transparent = (
                    traversed_transparent or crossed_carrier
                )
                continue
            if len(matches) != 1:
                return None
            node, crossed_carrier = require_unique_element(
                matches,
                subject="timeline.active_ancestor_child_match",
            )
            traversed_transparent = traversed_transparent or crossed_carrier
        return node, traversed_transparent

    def _same_wave_migration_destination_event(
        op: LegalOperation,
        effective: str,
        incoming: Callable[[LegalAddress], ProvisionTimeline | None],
    ) -> tuple[MigrationEvent, _ReplacementInput] | None:
        """Prove an absent REPLACE target through an exact one-to-one migration.

        This is deliberately narrower than general prefix migration projection:
        the op and event must share source statute and effective date, the event
        must name the exact target as its destination, and its exact source must
        still have live content.  Ambiguous, split/merge, prefix-only, or
        source-absent claims remain missing-target failures.
        """

        source_statute = op.source.statute_id if op.source is not None else ""
        if not source_statute or not effective:
            return None

        def read_prestate(address: LegalAddress) -> VersionSelectionResult | None:
            # The migration changes address continuity without a territory
            # selector. A regional replacement cannot establish that move.
            return _select_wave_history(incoming(address), effective)

        normalized_target = _norm_addr(op.target)
        candidates: list[tuple[MigrationEvent, _ReplacementInput]] = []
        for event in migration_events:
            if event.kind not in {"renumber", "move"}:
                continue
            if (
                not event.effective
                or event.effective != effective
                or event.source_statute != source_statute
                or _norm_addr(event.to_address) != normalized_target
            ):
                continue
            normalized_source = _norm_addr(event.from_address)
            if normalized_source == normalized_target:
                continue
            source_active = _select_replacement_input(normalized_source, effective, read_prestate)
            if source_active is None or source_active.content is None:
                continue
            candidates.append((event, source_active))
        if len(candidates) != 1:
            return None
        enclosing_address = normalized_target.parent()
        if enclosing_address is not None:
            enclosure = _select_replacement_input(enclosing_address, effective, read_prestate)
            if enclosure is None:
                # A declared move can introduce an unrepresented path. An
                # indexed but inactive enclosure cannot supply that path.
                address: LegalAddress | None = enclosing_address
                while address is not None:
                    selection = read_prestate(address)
                    if selection is not None and _require_write_prestate(selection) is None:
                        return None
                    address = address.parent()
            # The materializer accepts an unmatched child of a closed
            # snapshot only with checked arrival placement from its own cut.
            elif enclosure.content is None or (
                classify_timeline_snapshot_ownership(enclosure.version)
                is TimelineSnapshotOwnership.COMPLETE_SUBTREE
                and _resolve_relative_path(
                    enclosure.content, normalized_target, parent_depth=len(enclosing_address.path),
                ) is None
            ):
                return None
        return require_unique_element(
            candidates,
            subject="timeline.unique_migration_into_target",
        )

    def _migration_history_source_snapshot(
        target: LegalAddress,
        effective: str,
        source_statute: str,
        wave_snapshots: Mapping[LegalAddress, VersionSelectionResult | ProvisionVersion | None],
    ) -> tuple[ProvisionVersion | None, tuple[str, ...]]:
        """Resolve an absent RENUMBER source through typed prior migrations.

        A suffix insertion can introduce the next source slot and shift the
        existing occupant in the same effective wave.  The lowered RENUMBER
        therefore reaches timeline compilation before an exact address row
        exists.  The migration ledger is the only authority allowed to bridge
        that absence: walk a unique, acyclic predecessor chain and use the
        wave's pre-apply snapshot for the first concrete source.  Same-date
        predecessors are admitted only within the same source statute, which
        preserves the explicit order of one atomic suffix wave while refusing
        unrelated Python/list ordering as legal precedence.
        """
        cursor = _norm_addr(target)
        visited_addresses: set[LegalAddress] = set()
        witness_event_ids: list[str] = []
        max_steps = len(migration_events) + 1
        for _ in range(max_steps):
            if cursor in visited_addresses:
                return None, ()
            visited_addresses.add(cursor)
            snapshot = _require_write_prestate(
                wave_snapshots.get(cursor), before_effective=effective,
            )
            if snapshot is not None and snapshot.content is not None:
                return snapshot, tuple(witness_event_ids)
            candidates = tuple(
                event
                for event in migration_events
                if event.kind in {"renumber", "move"}
                and _norm_addr(event.to_address) == cursor
                and event.effective
                and (
                    event.effective < effective
                    or (
                        event.effective == effective
                        and event.source_statute == source_statute
                    )
                )
            )
            if len(candidates) == 1:
                predecessor = require_unique_element(
                    candidates,
                    subject="timeline.migration_history_predecessor",
                )
                witness_event_ids.append(predecessor.event_id)
                cursor = _norm_addr(predecessor.from_address)
                continue
            # A snapshot that was present at the start of this wave is the
            # only non-event fallback.  An address created mid-wave must be
            # justified by its predecessor migration, never by the mutable
            # timeline map after another op has landed.
            return None, ()
        return None, ()

    def _is_earlier_same_source_write(
        version: ProvisionVersion, writer: TimelinePlanOperationRef,
    ) -> bool:
        return bool(writer.source_statute) and (
            version_source_grouping_key(version) == writer.source_statute
            and version.operation_sequence < writer.sequence
        )

    def _ordered_wave_history(
        live: ProvisionTimeline,
        prior: ProvisionTimeline | None,
        writer: TimelinePlanOperationRef,
        cited: ProvisionVersion | None = None,
    ) -> ProvisionTimeline | None:
        if live is prior:
            return prior
        # Operation writes append to each physical history. Only the pre-wave
        # prefix and the locally ordered or explicitly cited suffix can supply
        # the legal preimage for this writer.
        original = prior.versions if prior is not None else ()
        landed = live.versions[len(original):]
        predecessors = tuple(
            version for version in landed
            if _is_earlier_same_source_write(version, writer)
            or (cited is not None and _is_cited_predecessor(live.address, version, cited))
        )
        if not predecessors:
            return prior
        if len(predecessors) == len(landed):
            return live
        return ProvisionTimeline(address=live.address, versions=(*original, *predecessors))

    def _is_cited_predecessor(
        address: LegalAddress, version: ProvisionVersion, cited: ProvisionVersion,
    ) -> bool:
        if version is cited:
            return True
        origin = operation_write_origin_or_none(cited.replay_origin)
        if (
            origin is None or not origin.op_id
            or version.replay_origin != origin._retarget_for_compilation(address)
            or version.operation_sequence != cited.operation_sequence
            or version.source != cited.source
            or not address.has_prefix(origin.landed_target)
            or cited.content is None or version.content is None
        ):
            return False
        # A seed is eligible only when it is this very node of the actual
        # cited payload. Its retargeted provenance does not authorize an
        # unrelated co-effective row in the same cited region.
        operand = _resolve_relative_path(cited.content, address, parent_depth=len(origin.landed_target.path))
        return operand is not None and operand[0] is version.content

    def _select_wave_history(
        history: ProvisionTimeline | None,
        effective: str,
        *,
        territory: str | None = None,
    ) -> VersionSelectionResult | None:
        if history is None:
            return None
        if territory is None and history is _get_timeline(history.address):
            return _select_active_cached(history, effective)
        return select_active_version_ex(history, effective, territory=territory)

    def _applied_scope_end_at(
        address: LegalAddress,
        read_prestate: Callable[[LegalAddress], VersionSelectionResult | ProvisionVersion | None],
    ) -> str:
        end = applied_scope_ends.get(address)
        if end is not None:
            return end
        normalized_end = applied_scope_ends.get(_norm_addr(address), "")
        return normalized_end if normalized_end and read_prestate(address) is None else ""

    def _follows_applied_scope_end(
        version: ProvisionVersion, end: str, *, landed_in_compilation: bool,
    ) -> bool:
        # A current operation that is eligible in the incoming view landed
        # after the standalone events also on this date.
        return version.effective > end or (version.effective == end and landed_in_compilation)

    def _select_replacement_input(
        target: LegalAddress,
        effective: str,
        read_prestate: Callable[[LegalAddress], VersionSelectionResult | ProvisionVersion | None],
    ) -> _ReplacementInput | None:
        """Select the target from its eligible history and enclosing snapshots."""
        selected: _ReplacementInput | None = None
        inactive_enclosure: LegalAddress | None = None
        inactive_enclosure_end = ""
        scope_end = ""
        if applied_scope_ends:
            scope: LegalAddress | None = target
            while scope is not None:
                scope_end = max(scope_end, _applied_scope_end_at(scope, read_prestate))
                scope = scope.parent()
        address: LegalAddress | None = target
        while address is not None:
            version_address = address
            selection = read_prestate(address)
            if selection is None:
                # The compiler seeds source labels through the same declared
                # normalizer used for exact binding. Keep root and ordinals.
                normalized = _norm_addr(address)
                if normalized != address:
                    selection = read_prestate(normalized)
                    version_address = normalized
            if isinstance(selection, VersionSelectionResult) and selection.required_dimensions:
                raise _TargetPrestateMissingScope(address, selection.required_dimensions)
            version = _require_write_prestate(selection)
            if selection is None and effective_base <= effective:
                # The base indexes ordinary labels and omits ordinal-bearing
                # keys. A proved occurrence of that actual base still has to
                # survive the same enclosing history as any indexed child.
                base_node = _base_ordinal_target(address)
                if base_node is not None:
                    version = ProvisionVersion(
                        effective=effective_base, enacted=enacted_base, content=base_node,
                    )
            if version is None:
                if address != target and selection is not None:
                    # A physical child timeline cannot keep its enclosing
                    # address alive. An actual higher snapshot may still
                    # supply the enclosure after a temporary version ended.
                    inactive_enclosure = inactive_enclosure or address
                    if scope_end:
                        inactive_enclosure_end = max(
                            inactive_enclosure_end, _applied_scope_end_at(address, read_prestate),
                        )
                address = address.parent()
                continue
            origin = operation_write_origin_or_none(version.replay_origin)
            producer = map_workspace.scope_payload_operation_producer(version_address, version) if scope_end else None
            operation = ops[producer.input_occurrence_ref.occurrence_coordinate] if producer is not None else None
            authored_subtree = operation is not None and (
                operation.action is StructuralAction.INSERT or (
                    operation.action is StructuralAction.REPLACE
                    and operation.snapshot_ownership == TimelineSnapshotOwnership.COMPLETE_SUBTREE
                )
            )
            landed_in_compilation = producer is not None or (
                origin is not None and origin.compile_context_root() == compile_context_root
            )
            if address == target:
                if scope_end and (
                    not _follows_applied_scope_end(version, scope_end, landed_in_compilation=landed_in_compilation)
                    or (origin is not None and not origin.compile_context_root() and not authored_subtree)
                ):
                    # A carried child requires its own landed authored source.
                    address = address.parent()
                    continue
                ended = origin is not None and origin.action is StructuralAction.REPEAL
                selected = _ReplacementInput(
                    owner=address, version=version, content=None if ended else version.content,
                )
                address = address.parent()
                continue
            ownership = classify_timeline_snapshot_ownership(version)
            is_tombstone = ownership is TimelineSnapshotOwnership.TOMBSTONE
            complete = ownership is TimelineSnapshotOwnership.COMPLETE_SUBTREE
            content = version.content
            depth = len(address.path)
            # A new heading or local wording can carry an unchanged child in
            # its snapshot. Only an authored subtree can open an ended child.
            authored_subtree = authored_subtree or (complete and type(version.replay_origin) is CommittedContributionWriteOrigin)
            if (
                inactive_enclosure is not None and content is not None and not is_tombstone
                and (not inactive_enclosure_end or (
                    authored_subtree and _follows_applied_scope_end(
                        version, inactive_enclosure_end, landed_in_compilation=landed_in_compilation,
                    )
                ))
            ):
                if _resolve_relative_path(content, inactive_enclosure, parent_depth=depth) is not None:
                    inactive_enclosure = None
                    inactive_enclosure_end = ""
            resolved = (
                _resolve_relative_path(content, target, parent_depth=depth)
                if content is not None and not is_tombstone and (
                    not scope_end or (authored_subtree and _follows_applied_scope_end(
                        version, scope_end, landed_in_compilation=landed_in_compilation,
                    ))
                ) else None
            )
            if resolved is not None and resolved[0].attrs.get(_SPARSE_PRESERVED_TAIL_ATTR) == "1":
                resolved = None
            closes_surface = complete or is_tombstone
            if (
                version.variant_kind == "temporary"
                and ownership is not TimelineSnapshotOwnership.SPARSE_OVERLAY
                and (selected is None or selected.version.variant_kind == "permanent")
            ):
                closes_surface = True
            newer = selected is not None and _stale_descendant_rank_is_dominated(
                version, selected.version,
            )
            # A selected complete snapshot also owns the attachment point.
            # The exact row must connect to an anchor in this selection.
            unanchored = complete and resolved is None and selected is not None and (
                content is None
                or _resolve_relative_path(content, selected.owner, parent_depth=depth) is None
            )
            if (
                (resolved is not None or closes_surface)
                and (selected is None or newer or is_tombstone or unanchored)
            ):
                selected = _ReplacementInput(
                    owner=address, version=version,
                    content=resolved[0] if resolved is not None else None,
                    through_transparent_carrier=resolved[1] if resolved is not None else False,
                )
            address = address.parent()
        return selected if inactive_enclosure is None else None

    def _replacement_input_expiry(
        selected: _ReplacementInput,
        target: LegalAddress,
        effective: str,
        incoming: Callable[[LegalAddress], ProvisionTimeline | None],
        *,
        territory: str | None,
    ) -> str:
        version = selected.version
        if not version.expires:
            return ""
        # A carrier-owned child remains within the enclosing interval on its
        # last day. An exact write may supersede its own exact slot at that
        # boundary. Neither inherits a sunset over a live durable background.
        if selected.owner == target and version.expires <= _day_after_iso(effective):
            return ""

        def read_durable(address: LegalAddress) -> VersionSelectionResult | ProvisionVersion | None:
            history = incoming(address)
            if history is None:
                return None
            return select_background_version(history, effective, territory=territory) or VersionSelectionResult(
                selection_status="absent",
            )

        background = _select_replacement_input(target, effective, read_durable)
        if background is not None and background.content is not None and not _content_is_repeal_placeholder(
            background.content,
        ):
            return ""
        return version.expires

    def _active_temporary_expiry_for_target_or_ancestor(
        target: LegalAddress,
        effective: str,
        *,
        writer: TimelinePlanOperationRef,
        prior: ProvisionTimeline | None,
        uses_proved_dependency: bool,
        declared_expires: str,
    ) -> str:
        """Find a temporary expiry to inherit for a replace/text_replace.

        Exact-target temporary versions preserve their own expiry only when the
        target has no older durable background beneath that temporary overlay.
        This keeps later durable child updates alive even if replay emitted a
        temporary child snapshot from a broader parent replace. Ancestor expiry
        is inherited only when the target itself has no active durable
        pre-existing version at ``effective``.

        Boundary: the sunset is inherited only when the temporary would still
        be in force STRICTLY AFTER the new version's effective day
        (``expires > effective + 1`` under the exclusive ``expires``
        convention). A replace landing exactly on the temporary's last
        in-force day supersedes the dying temporary rather than extending its
        regime — witness 2016/258, where 1199/2021 (effective 2021-12-31)
        replaces the 1458/2019 fee schedule that is valid through that same
        day; inheriting there would kill the new schedule one day later.
        """
        live = _get_timeline(target)
        if live is not None:
            # A checked citation already proves its within-day producer.
            # Otherwise, for established slots, only use the prior wave and
            # that writer's own earlier sequences to decide inherited expiry.
            tl = (
                _ordered_wave_history(live, prior, writer)
                if prior is not None and not uses_proved_dependency else live
            )
            if tl is None:
                raise RuntimeError("an established exact prestate lost its history")
            selection = (
                _select_active_cached(live, effective) if tl is live
                else select_active_version_ex(tl, effective)
            )
            prev_active = _require_write_prestate(
                selection, before_effective=effective if prior is None and not uses_proved_dependency else "",
            )
            if prev_active is not None:
                if not declared_expires and prev_active.expires and prev_active.expires > _day_after_iso(effective):
                    background = select_background_version(tl, effective)
                    if background is not None:
                        return ""
                    return prev_active.expires
                return ""

        current = target.parent()
        while current is not None:
            tl = _get_timeline(current)
            if tl is not None:
                prev_active = _select_write_prestate(tl, effective)
                # Ancestor branch: a child written under a temporary ANCESTOR
                # inherits the ancestor's sunset whenever the ancestor is in
                # force ON the child's effective day — including the last
                # in-force day. The subtree dies together; the exact-target
                # handoff boundary above does not apply here (a child insert
                # is regime-internal, not a superseding replace).
                if prev_active is not None and prev_active.expires and prev_active.expires > effective:
                    return prev_active.expires
            current = current.parent()
        return ""

    # Step 2: apply operations in explicit temporal-carrier order
    def _resolved_touched_addresses(op: LegalOperation) -> tuple[LegalAddress, ...]:
        addresses: list[LegalAddress] = []
        addresses.append(op.target)
        resolved_target = _bind_named_target(op.target).bound_target
        if resolved_target is not None and resolved_target not in addresses:
            addresses.append(resolved_target)
        if op.destination is not None:
            resolved_destination = _bind_named_target(op.destination).bound_target
            destination = resolved_destination if resolved_destination is not None else op.destination
            if destination not in addresses:
                addresses.append(destination)
        return tuple(addresses)

    def _record_empty_same_day_interval(
        *,
        address: LegalAddress,
        source_statute: str,
        effective: str,
    ) -> None:
        _record_timeline_issue(
            issue_sink,
            kind="empty_same_day_interval",
            message=(
                "compile_timelines: provision version has an empty same-day temporal "
                f"interval at {effective}; recording the zero-length interval without "
                "treating it as a strict blocker"
            ),
            address=address,
            source_statute=source_statute,
            emit_warnings=emit_warnings,
        )

    def _context_label(context: BranchContext) -> str:
        return (
            f"authority_layer={context.authority_layer!r}, "
            f"legal_status={context.legal_status!r}, "
            f"branch_id={context.branch_id!r}, "
            f"scenario_id={context.scenario_id!r}"
        )

    plan_ref_cache: dict[int, TimelinePlanOperationRef] = {}

    def _plan_ref(
        operation: LegalOperation,
        *,
        occurrence_index: int,
    ) -> TimelinePlanOperationRef:
        if (
            occurrence_index < 0
            or occurrence_index >= len(ops)
            or ops[occurrence_index] is not operation
        ):
            raise ValueError(
                "timeline planner occurrence coordinate does not identify the "
                "supplied operation occurrence"
            )
        cache_key = occurrence_index
        cached = plan_ref_cache.get(cache_key)
        if cached is not None:
            return cached
        source = operation.source
        projection = operation_identity_population.row_at(
            occurrence_index
        ).identity
        if projection.effect_id and projection.occurrence_id:
            identity_status = "resolved"
        elif projection.effect_id:
            identity_status = "partial"
        else:
            identity_status = "unresolved"
        identity = _plan_identity_type(
            effect_id=projection.effect_id,
            occurrence_id=projection.occurrence_id,
            identity_status=identity_status,
            residual_codes=tuple(
                sorted(str(residual.code) for residual in projection.residuals)
            ),
        )
        reference = TimelinePlanOperationRef(
            source_statute=source.statute_id if source is not None else "",
            operation_id=operation.op_id,
            sequence=operation.sequence,
            target=operation.target,
            occurrence_index=occurrence_index,
            identity=identity,
        )
        plan_ref_cache[cache_key] = reference
        return reference

    executable_ops: list[LegalOperation] = []
    executable_operation_occurrence_indexes: list[int] = []
    for occurrence_index, op in enumerate(ops):
        if operation_matches_overlay_context(op, authority_context):
            executable_ops.append(op)
            executable_operation_occurrence_indexes.append(occurrence_index)
            continue
        source_context = branch_context_from_operation(op)
        _src_id = op.source.statute_id if op.source else "?"
        _record_timeline_issue(
            issue_sink,
            kind="excluded_authority_context",
            message=(
                "compile_timelines: skipping op outside selected authority context "
                f"({_context_label(source_context)} not in {_context_label(authority_context)})"
            ),
            address=op.target,
            source_statute=_src_id,
            emit_warnings=emit_warnings,
        )

    if executable_ops and _history_input_committed_terminal_count(history_input):
        # The parent receiver already proved the complete source/occurrence
        # partition for this immutable computation. A standalone checked
        # account supplies no such custody over executable ordinary inputs.
        if not (
            type(history_input) is TimelineParentCheckedCompositionRelation
            and type(parent_composition_agreement) is TimelineParentCompositionAgreement
            and type(parent_composition_agreement.history) is TimelineParentCheckedCompositionRelation
            and parent_composition_agreement.history.composition is history_input.composition
            and parent_composition_agreement.history.expected_population is history_input.expected_population
            and parent_composition_agreement.parent_receiving_input is history_input.composition.parent_receiving_input
            and parent_composition_agreement.actual_input_account is input_account
        ):
            raise ValueError(
                "checked history with committed terminals refuses a nonempty "
                "executable operation population"
            )

    temporal_event_authority_bindings = tuple(
        _select_temporal_event_authority(
            event,
            ops,
            event_occurrence_coordinate=event_coordinate,
        )
        for event_coordinate, event in enumerate(temporal_events)
    )
    executable_temporal_events: list[TemporalEvent] = []
    for event, authority_binding in zip(
        temporal_events,
        temporal_event_authority_bindings,
        strict=True,
    ):
        authority_source = authority_binding.authority_source
        if source_matches_overlay_context(authority_source, authority_context):
            executable_temporal_events.append(event)
            continue
        if authority_source is None:
            # Missing event provenance is retained as an unbound input row and
            # excluded from replay.  The plan/event account is the receipt for
            # that exclusion; do not turn ordinary source-neutral observer
            # inputs into a degraded compile merely because they lack an
            # authority lane.
            continue
        source_context = branch_context_from_source(authority_source)
        _record_timeline_issue(
            issue_sink,
            kind="excluded_authority_context",
            message=(
                "compile_timelines: skipping TemporalEvent outside selected "
                f"authority context (event_id={event.event_id!r}, "
                f"{_context_label(source_context)} not in {_context_label(authority_context)})"
            ),
            source_statute=(
                authority_source.statute_id if authority_source is not None else ""
            ),
            emit_warnings=emit_warnings,
        )
    timeline_input_selection_account = build_temporal_event_selection_account(
        tuple(
            TemporalOperationSelectionInput(
                operation=op,
                touched_addresses=_resolved_touched_addresses(op),
            )
            for op in ops
        ),
        tuple(temporal_events),
        target_statute=base.statute_id,
    )
    temporal_selection_account = build_temporal_event_selection_account(
        tuple(
            TemporalOperationSelectionInput(
                operation=op,
                touched_addresses=_resolved_touched_addresses(op),
            )
            for op in executable_ops
        ),
        tuple(executable_temporal_events),
        target_statute=base.statute_id,
    )
    if len(temporal_selection_account.operation_rows) != len(
        executable_operation_occurrence_indexes
    ):
        raise ValueError(
            "timeline temporal planner returned an operation population that "
            "does not match the executable input population"
        )
    # This root is an integrity commitment for the actual compile invocation.
    # It is computed from the accepted temporal population before the first
    # write and stamped into every replay origin.  The final absence context
    # independently checks the emitted write rows against this same root.
    compile_operation_rows: list[JsonValue] = []
    for row in temporal_selection_account.operation_rows:
        operation = row.operation
        core_operation = build_legal_operation_without_scope_confidence(operation)
        compile_operation_rows.append(
            {
                "operation": _project_operation(core_operation),
                "effective": row.resolution.effective,
                "selected_event_ids": list(row.selected_event_ids()),
            }
        )
    accepted_operation_root = _absence_operation_root(tuple(executable_ops))
    compile_context_root = _identity_hash(
        {
            "schema": "lawvm.timeline.compile_context.v1",
            "accepted_operation_root": accepted_operation_root,
            "base_statute_id": base.statute_id,
            "base_root": structural_subtree_hash(base.body),
            "base_date": effective_base,
            "base_enacted_date": enacted_base,
            "authority_context": {
                "authority_layer": authority_context.authority_layer,
                "legal_status": authority_context.legal_status,
                "branch_id": authority_context.branch_id,
                "scenario_id": authority_context.scenario_id,
            },
            "operations": compile_operation_rows,
            "temporal_events": [
                _project_temporal_event(event)
                for event in executable_temporal_events
            ],
            "migration_events": [
                _project_migration_event(event)
                for event in migration_events
            ],
        }
    )
    accepted_operations = tuple(executable_ops)
    # The legacy account is the one input account for this invocation.
    # Rebuild the complete-history account from it. A caller-supplied typed
    # complete-history account must equal that rebuilt account even when no
    # raw root is supplied; foreign-invocation accounts are rejected.
    if rebuilt_complete_history_input_account is None:
        rebuilt_complete_history_input_account = _complete_history_builder(
            input_account,
            ordered_temporal_event_root=_ordered_event_root(
                temporal_event_population
            ),
        )
    if complete_history_input_account is not None:
        if type(complete_history_input_account) is not _complete_history_type:
            raise TypeError(
                "complete_history_input_account must be an exact "
                "TimelineCompleteHistoryInputAccount"
            )
        if complete_history_input_account != rebuilt_complete_history_input_account:
            raise ValueError(
                "complete_history_input_account does not match the rebuilt "
                "account for this compile_timelines invocation"
            )
    if plan_input_account_root.startswith("sha256:") and (
        plan_input_account_root
        != _input_account_root(input_account)
    ):
        raise RuntimeError(
            "plan_input_account_root must match the rebuilt legacy "
            "TimelineCompilationInputAccount root"
        )
    if complete_history_input_root.startswith("sha256:") and (
        complete_history_input_root
        != _complete_history_account_root(rebuilt_complete_history_input_account)
    ):
        raise ValueError(
            "complete-history-input root does not match the typed "
            "complete-history-input account"
        )
    bound_complete_history_input_account = rebuilt_complete_history_input_account
    map_workspace._input_account_root = (
        _input_account_root(
            bound_complete_history_input_account.legacy_input_account
        )
    )
    if plan_input_account_root.startswith("sha256:"):
        occurrence_account_root = plan_input_account_root
    else:
        occurrence_account_root = _input_account_root(
            input_account
        )
    standalone_event_population = TimelineHistoryEventOccurrencePopulation.build(
        events=tuple(temporal_events),
        complete_history_input_root=(
            _complete_history_account_root(
                bound_complete_history_input_account
            )
        ),
        input_account_root=occurrence_account_root,
    )
    authority_selection_population = (
        StandaloneEventAuthoritySelectionPopulation(
            selections=temporal_event_authority_bindings,
            temporal_event_population=standalone_event_population,
            complete_history_input_account=(
                bound_complete_history_input_account
            ),
        )
    )
    standalone_event_input_population = StandaloneEventPlanningInputPopulation(
        base_statute_id=base.statute_id,
        operations=tuple(ops),
        operation_identity_population=operation_identity_population,
        temporal_event_population=standalone_event_population,
        authority_selection_population=authority_selection_population,
    )
    map_workspace.bind_standalone_event_input_population(
        standalone_event_input_population,
        planner=_standalone_event_planner,
    )

    def _event_occurrence_ref(event: TemporalEvent) -> TimelineInputOccurrenceRef:
        return unique_timeline_input_occurrence_ref(
            input_account_root=occurrence_account_root,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            population=temporal_events,
            occurrence=event,
        )

    account_operation_rows = temporal_selection_account.operation_rows
    ops_occurrence_indexes = tuple(executable_operation_occurrence_indexes)

    def exact_row_coordinates(rows: tuple[TemporalOperationSelectionRow, ...]) -> dict[int, int]:
        # Local object identity binds an already-owned row to its declared
        # coordinate; it is not intrinsic operation identity or a retained index.
        coordinates: dict[int, int] = {}
        for index, row in enumerate(rows):
            if id(row) in coordinates:
                raise ValueError("occurrence is not a unique exact member of the input population")
            coordinates[id(row)] = index
        return coordinates

    admitted_row_coordinates = exact_row_coordinates(account_operation_rows)
    input_account_operation_rows = timeline_input_selection_account.operation_rows
    original_row_coordinates = exact_row_coordinates(input_account_operation_rows)

    def _ops_occurrence_index_for(row: TemporalOperationSelectionRow) -> int:
        coordinate = admitted_row_coordinates.get(id(row))
        if coordinate is None or account_operation_rows[coordinate] is not row:
            raise ValueError("occurrence is not a unique exact member of the input population")
        return ops_occurrence_indexes[coordinate]

    def _input_ops_occurrence_index_for(row: TemporalOperationSelectionRow) -> int:
        coordinate = original_row_coordinates.get(id(row))
        if coordinate is None or input_account_operation_rows[coordinate] is not row:
            raise ValueError("occurrence is not a unique exact member of the input population")
        return coordinate

    declared_operation_producers: list[OperationVersionProducer] = []
    for selection_row in temporal_selection_account.operation_rows:
        occurrence_coordinate = _ops_occurrence_index_for(selection_row)
        producer = _operation_producer(
            occurrence_coordinate=occurrence_coordinate,
        )
        declared_operation_producers.append(producer)
    declared_event_producers: list[TemporalEventVersionProducer] = []
    for _event in temporal_selection_account.unique_events:
        event_ref = _event_occurrence_ref(_event)
        event_root = _event_occurrence_root(_event)
        declared_event_producers.append(
            TemporalEventVersionProducer(
                event_occurrence_ref=event_ref,
                event_occurrence_root=event_root,
            )
        )
    # The complete five-partition producer denominator is fixed here, before
    # the first timeline write. Migration stays empty. Committed-contribution
    # is empty on the default compile route and nonempty only when
    # compile_timelines_ex received a CORE-1-agreed Core-neutral account.
    map_workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(
                *(planned_producer for _a, _v, planned_producer in base_seed_plan),
                title_producer,
            ),
            operation=tuple(declared_operation_producers),
            temporal_event=tuple(declared_event_producers),
            migration=(),
            committed_contribution=committed_contribution_producers,
        )
    )
    if type(history_input) is TimelineParentCheckedCompositionRelation:
        if (
            history_composition_projection is None
            or history_composition_expectation is None
        ):
            raise RuntimeError(
                "checked-history composition lost its prewrite output projection"
            )
        map_workspace.bind_history_composition_projection(
            projection=history_composition_projection,
            expectation=history_composition_expectation,
        )
    elif type(history_input) is OrdinaryCompositionCompileInput:
        if (
            history_composition_projection is None
            or history_composition_expectation is None
        ):
            raise RuntimeError(
                "ordinary-history composition lost its prewrite output projection"
            )
        map_workspace.bind_ordinary_history_composition_projection(
            projection=history_composition_projection,
            expectation=history_composition_expectation,
        )
    for planned_address, planned_version, planned_producer in base_seed_plan:
        map_workspace.seed_base_structural_version(
            address=planned_address,
            version=planned_version,
            producer=planned_producer,
        )
    map_workspace.seed_base_title_or_facet_version(
        address=title_address,
        version=title_version,
        producer=title_producer,
    )
    if type(history_input) is TimelineParentCheckedCompositionRelation:
        if history_input.composition.waves:
            _apply_checked_contribution_history_accounts(
                map_workspace,
                tuple(wave.account for wave in history_input.composition.waves),
                committed_contribution_producers,
            )
        # Zero-wave influence-only: bind projection already; no wave landings.
    elif type(history_input) is TimelineCheckedTransitionHistoryInputAccount:
        _apply_checked_contribution_history(
            map_workspace,
            history_input,
            committed_contribution_producers,
        )
    has_executable_temporal_events = bool(
        temporal_selection_account.unique_events
    )
    for diagnostic in timeline_input_selection_account.identity_diagnostics:
        _record_timeline_issue(
            issue_sink,
            kind=diagnostic.kind,
            message=diagnostic.message,
            address=diagnostic.address,
            source_statute=diagnostic.source_statute,
            witness_event_ids=diagnostic.witness_event_ids,
            witness_source_statutes=diagnostic.witness_source_statutes,
            witness_execution_dates=diagnostic.witness_execution_dates,
            emit_warnings=emit_warnings,
        )
    # LS-23 COMMENCEMENT.EFFECT_TOTALITY: every executable operation must be
    # temporally authorized by a matching commence/revive event or carry an
    # explicit pending, unresolved, or manual-frontier classification. The
    # check emits Observation carriers and mirrors each one as a TimelineIssue
    # so consumers that do not read PhaseResult.Observations still see the
    # gap. Observations are also forwarded to the result for strict profiles.
    _commencement_findings = tuple(
        finding
        for selection_row in temporal_selection_account.operation_rows
        for finding in assert_selected_effect_totality(
            selection_row,
            source_statute=base.statute_id,
        )
    )
    for _finding in _commencement_findings:
        _record_timeline_issue(
            issue_sink,
            kind="commencement_op_without_temporal_authorization",
            message=(
                "compile_timelines: op reached timeline compilation without "
                "a matching commencement TemporalEvent and without a "
                f"pending/unresolved/manual-frontier classification (op_id="
                f"{_finding.detail.get('op_id') or '?'}, group_id="
                f"{_finding.detail.get('group_id') or '?'}, "
                f"target={_finding.detail.get('target') or '?'}, "
                f"action={_finding.detail.get('action') or '?'})"
            ),
            source_statute=_finding.source_statute,
        )
    # OVERLAY.DEFAULT_EFFECT_EXECUTION_AUTHORIZATION_FALSE: an overlay-tagged
    # node carrying ``effect_execution_authorization=True`` without a
    # matching typed promotion emits an observation. Mirror each observation
    # as a TimelineIssue with kind ``overlay_unauthorized_promotion`` so
    # consumers that do not read PhaseResult.Observations still see the gap.
    _overlay_findings = tuple(
        iter_overlay_default_effect_execution_authorization_false_violations(
            base,
            authorizations=authorizations,
        )
    )
    for _overlay_finding in _overlay_findings:
        _record_timeline_issue(
            issue_sink,
            kind="overlay_unauthorized_promotion",
            message=(
                "compile_timelines: overlay-tagged IRNode carries "
                "effect_execution_authorization=True but has no matching "
                "ExecutionAuthorization promotion event (§2.10 deterministic "
                "firewall) (node_label="
                f"{_overlay_finding.detail.get('node_label') or '?'}, "
                f"node_kind={_overlay_finding.detail.get('node_kind') or '?'}, "
                f"overlay_kind={_overlay_finding.detail.get('overlay_kind') or '?'})"
            ),
            source_statute=_overlay_finding.source_statute,
        )
    for diagnostic in timeline_input_selection_account.selection_diagnostics:
        _record_timeline_issue(
            issue_sink,
            kind=diagnostic.kind,
            message=diagnostic.message,
            address=diagnostic.address,
            source_statute=diagnostic.source_statute,
            witness_event_ids=diagnostic.witness_event_ids,
            witness_source_statutes=diagnostic.witness_source_statutes,
            witness_execution_dates=diagnostic.witness_execution_dates,
            emit_warnings=emit_warnings,
        )

    def _replay_origin(
        operation: LegalOperation,
        landed_target: LegalAddress,
        *,
        original_target: LegalAddress | None = None,
        declared_destination: LegalAddress | None = None,
        resolved_effective: str = "",
    ) -> ProvisionWriteOrigin:
        """Bind a timeline write to its exact typed source occurrence."""

        return ProvisionWriteOrigin._from_compilation(
            operation,
            landed_target,
            original_target=original_target,
            declared_destination=declared_destination,
            resolved_effective=resolved_effective,
            compile_context_root=compile_context_root,
            accepted_operation_root=accepted_operation_root,
        )

    def _write_timeline_version(
        timeline: ProvisionTimeline,
        version: ProvisionVersion,
        *,
        producer_occurrence_coordinate: int | None,
        output_role: TimelineProducedVersionOutputRole,
    ) -> ProvisionTimeline:
        if producer_occurrence_coordinate is None:
            raise ValueError("timeline writes require a producer occurrence coordinate")
        active_selection_cache.pop(timeline.address, None)
        if version.expires and version.effective == version.expires:
            _record_empty_same_day_interval(
                address=timeline.address,
                source_statute=version_source_grouping_key(version),
                effective=version.effective,
            )
        _land_produced_version(
            address=timeline.address,
            version=version,
            occurrence_coordinate=producer_occurrence_coordinate,
            output_role=output_role,
        )
        updated = map_workspace.get_timeline(timeline.address)
        if updated is None:
            raise RuntimeError(
                "timeline write did not leave an addressable timeline in the workspace"
            )
        return updated

    def _install_timeline_version(
        address: LegalAddress,
        version: ProvisionVersion,
        *,
        producer_occurrence_coordinate: int | None,
        output_role: TimelineProducedVersionOutputRole,
    ) -> None:
        if producer_occurrence_coordinate is None:
            raise ValueError("timeline writes require a producer occurrence coordinate")
        _land_produced_version(
            address=address,
            version=version,
            occurrence_coordinate=producer_occurrence_coordinate,
            output_role=output_role,
        )

    def _input_operation_ref(occurrence_index: int) -> TimelineInputOccurrenceRef:
        return bind_timeline_input_occurrence(
            input_account_root=occurrence_account_root,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            population=ops,
            occurrence_coordinate=occurrence_index,
            occurrence=ops[occurrence_index],
        )

    all_event_refs = tuple(bind_timeline_input_occurrence(
        input_account_root=occurrence_account_root,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        population=temporal_events, occurrence_coordinate=index, occurrence=event,
    ) for index, event in enumerate(temporal_events))
    executable_event_ref_set = frozenset(assign_timeline_input_occurrence_refs(
        input_account_root=occurrence_account_root,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        population=temporal_events, occurrences=executable_temporal_events,
    ))
    admitted_rows_by_coordinate = {
        coordinate: row for coordinate, row in zip(executable_operation_occurrence_indexes,
            temporal_selection_account.operation_rows, strict=True)
    }
    original_rows_by_coordinate = {
        _input_ops_occurrence_index_for(row): row for row in timeline_input_selection_account.operation_rows
    }

    def operation_info(index: int, row: TemporalOperationSelectionRow,
                       disposition: Literal["planned", "withheld", "excluded_authority_context"]) -> TimelinePlanOperation:
        operation = ops[index]
        predicates = row.resolution.applicability or operation.applicability
        dimensions = set(row.resolution.unsupported_applicability_dimensions) | {
            predicate.dimension for predicate in operation.applicability if predicate.dimension != "territory"
        }
        return TimelinePlanOperation(
            reference=_plan_ref(operation, occurrence_index=index), action=operation.action.value,
            effective=row.resolution.effective, disposition=disposition,
            selected_event_ids=tuple(sorted(row.selected_event_ids())),
            claimed_event_ids=tuple(sorted(row.claimed_event_ids)),
            invalid_event_ids=tuple(sorted(row.invalid_event_ids)),
            applicability=tuple(sorted((TimelinePlanApplicability(dimension=predicate.dimension,
                includes=tuple(sorted(predicate.includes))) for predicate in predicates),
                key=lambda value: (value.dimension, value.includes))),
            unsupported_applicability_dimensions=tuple(sorted(dimensions)),
            authority_context=branch_context_from_operation(operation),
        )

    # These are finite post-seed observations, distinct from the preseed touched
    # rows already owned by the temporal accounts. No workspace/callback escapes.
    normalized_addresses: dict[LegalAddress, LegalAddress] = {}
    for row in temporal_selection_account.operation_rows:
        candidates = (row.operation.target, *row.touched_addresses())
        dependency = row.operation.target_version_dependency
        if dependency is not None:
            candidates = (*candidates, dependency.target)
        for address in candidates:
            if address not in normalized_addresses:
                normalized_addresses[address] = _norm_addr(address)
    planning_inputs: list[IncumbentOperationPlanningInput] = []
    for index, operation in enumerate(ops):
        row = admitted_rows_by_coordinate.get(index)
        info_row = row if row is not None else original_rows_by_coordinate[index]
        normalized_target = normalized_addresses[operation.target] if row is not None else operation.target
        planning_inputs.append(IncumbentOperationPlanningInput(
            info=operation_info(index, info_row, "planned" if row is not None else "excluded_authority_context"),
            original_operation=operation, selection_row=row,
            normalized_target=normalized_target,
            present_after_seed=_has_timeline(normalized_target),
        ))
    selected_event_ids = frozenset(temporal_selection_account.selected_event_ids)
    standalone_ids = frozenset(row.event_id for row in temporal_selection_account.standalone_events)
    actual_events = tuple(TimelinePlanEvent(
        event_id=event.event_id, kind=event.kind, effective=event.effective, expires=event.expires,
        source_statute=event.source.statute_id if event.source is not None else "",
        binding_mode=event.binding_mode.value if event.binding_mode is not None else "",
        selected=event.event_id in selected_event_ids, standalone=event.event_id in standalone_ids,
        excluded_authority_context=all_event_refs[index] not in executable_event_ref_set,
        occurrence_coordinate=index, authority_context=branch_context_from_source(event.source),
    ) for index, event in enumerate(temporal_events))
    original_planning_inputs = tuple(planning_inputs)
    prewrite_plan = compute_incumbent_prewrite_plan(
        input_account_root=occurrence_account_root, inputs=original_planning_inputs,
        events=actual_events, standalone_events=temporal_selection_account.standalone_events,
        normalized_addresses=MappingProxyType(normalized_addresses),
    )
    prewrite_plan.require_original_population(original_planning_inputs, actual_events, input_account_root=occurrence_account_root)
    issue_sink.extend(prewrite_plan.issues)

    def _unavailable_plan_observation(
        detail: str,
        *,
        input_root: str,
        residual_code: str,
        owned_operations: tuple[TimelinePlanOperation, ...] = (),
    ) -> TimelineCompilationPlan:
        # When the plan observer fails, retain already-owned producer identity
        # rows rather than silently emitting an empty operation population that
        # drops occurrence_id from later receipt roots.
        identity_statuses = tuple(
            operation.reference.identity.identity_status
            for operation in owned_operations
        )
        if not owned_operations:
            identity_capture_status = "unavailable"
        elif all(status == "resolved" for status in identity_statuses):
            identity_capture_status = "complete"
        elif "unavailable" in identity_statuses and all(
            status == "unavailable" for status in identity_statuses
        ):
            identity_capture_status = "unavailable"
        else:
            identity_capture_status = "partial"
        return _timeline_plan_module.TimelineCompilationPlan(
            input_account_root=input_root,
            observation_status="unavailable",
            declared_population_status=(
                "complete" if input_root.startswith("sha256:") else "unavailable"
            ),
            identity_capture_status=identity_capture_status,
            execution_observation_status="not_observed",
            operations=owned_operations,
            events=(),
            migrations=(),
            selected_operation_order=(),
            standalone_event_ids=(),
            dependencies=(),
            input_residuals=(
                TimelinePlanInputResidual(
                    code=residual_code,
                    detail=detail,
                    blocking=True,
                ),
            ),
        )

    def _project_prewrite_compilation_plan() -> TimelineCompilationPlan:
        planning_issues = (
            tuple(issue_sink[plan_issue_start:])
            if issue_sink is not None
            else ()
        )
        standalone_event_ids = tuple(
            sorted(
                event.event_id
                for event in timeline_input_selection_account.standalone_events
            )
        )
        selected_event_ids = frozenset(
            timeline_input_selection_account.selected_event_ids
        )
        operation_rows: list[TimelinePlanOperation] = []
        dependency_rows: list[TimelinePlanDependency] = []
        for occurrence_index, _operation in enumerate(ops):
            member = prewrite_plan.operation_members[occurrence_index]
            info = operation_info(occurrence_index, original_rows_by_coordinate[occurrence_index], member.info.disposition)
            operation_rows.append(info)
            dependency: TimelinePlanDependency = member.dependency
            dependency_rows.append(dc_replace(dependency, effective=info.effective))
        identity_occurrences: dict[tuple[str, str], list[int]] = {}
        for operation_row in operation_rows:
            identity = operation_row.reference.identity
            if identity.effect_id and identity.occurrence_id:
                identity_occurrences.setdefault(
                    (identity.effect_id, identity.occurrence_id),
                    [],
                ).append(operation_row.reference.occurrence_index)
        identity_collision_residuals = tuple(
            TimelinePlanInputResidual(
                code="TIMELINE_PLAN_OPERATION_IDENTITY_COLLISION",
                subject=(
                    "occurrences="
                    + ",".join(str(index) for index in occurrence_indexes)
                ),
                detail=(
                    "distinct declared operation occurrences share the same "
                    "intrinsic effect/occurrence identity; the accounting "
                    "coordinate retains both rows, but semantic identity "
                    "remains unresolved"
                ),
                blocking=True,
            )
            for occurrence_indexes in sorted(

                    tuple(sorted(indexes))
                    for indexes in identity_occurrences.values()
                    if len(indexes) > 1

            )
        )
        event_rows: list[TimelinePlanEvent] = []
        for event_coordinate, event in enumerate(temporal_events):
            source_id = event.source.statute_id if event.source is not None else ""
            event_ref = bind_timeline_input_occurrence(
                input_account_root=occurrence_account_root,
                population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
                population=temporal_events,
                occurrence_coordinate=event_coordinate,
                occurrence=event,
            )
            event_rows.append(
                TimelinePlanEvent(
                    event_id=event.event_id,
                    kind=event.kind,
                    effective=event.effective,
                    expires=event.expires,
                    source_statute=source_id,
                    binding_mode=(
                        event.binding_mode.value
                        if event.binding_mode is not None
                        else ""
                    ),
                    selected=event.event_id in selected_event_ids,
                    standalone=event.event_id in standalone_event_ids,
                    excluded_authority_context=event_ref not in executable_event_ref_set,
                    occurrence_coordinate=event_coordinate,
                    authority_context=branch_context_from_source(event.source),
                )
            )
        migration_rows = tuple(
            sorted(
                (
                    TimelinePlanMigration(
                        event_id=event.event_id,
                        kind=event.kind,
                        from_address=event.from_address,
                        to_address=event.to_address,
                        effective=event.effective,
                        source_statute=event.source_statute,
                    )
                    for event in migration_events
                ),
                key=lambda event: (
                    event.effective,
                    event.source_statute,
                    event.event_id,
                    str(event.from_address),
                    str(event.to_address),
                ),
            )
        )
        observed_status = (
            "degraded" if planning_issues or identity_collision_residuals else "complete"
        )
        issue_rows = tuple(
            sorted(
                (
                    TimelinePlanIssue(
                        kind=issue.kind,
                        rule_id=issue.rule_id,
                        message=issue.message,
                        address=issue.address,
                        source_statute=issue.source_statute,
                        witness_event_ids=tuple(sorted(issue.witness_event_ids)),
                        witness_source_statutes=tuple(sorted(issue.witness_source_statutes)),
                        witness_execution_dates=tuple(sorted(issue.witness_execution_dates)),
                        blocking=issue.blocking,
                    )
                    for issue in planning_issues
                ),
                key=lambda issue: (
                    issue.rule_id,
                    issue.kind,
                    issue.source_statute,
                    str(issue.address),
                    issue.message,
                    issue.blocking,
                ),
            )
        )
        identity_statuses = tuple(
            operation_row.reference.identity.identity_status
            for operation_row in operation_rows
        )
        if identity_collision_residuals:
            identity_capture_status = "partial"
        elif "unavailable" in identity_statuses:
            identity_capture_status = "unavailable"
        elif any(status in {"partial", "unresolved"} for status in identity_statuses):
            identity_capture_status = "partial"
        else:
            identity_capture_status = "complete"
        return TimelineCompilationPlan(
            input_account_root=occurrence_account_root,
            observation_status=observed_status,
            declared_population_status="complete",
            identity_capture_status=identity_capture_status,
            execution_observation_status="not_observed",
            operations=tuple(
                sorted(
                    operation_rows,
                    key=lambda operation_row: (
                        operation_row.reference.source_statute,
                        operation_row.reference.operation_id,
                        operation_row.reference.sequence,
                        operation_row.reference.occurrence_index,
                        str(operation_row.reference.target),
                        operation_row.action,
                        operation_row.effective,
                        operation_row.disposition,
                    ),
                )
            ),
            events=tuple(
                sorted(
                    event_rows,
                    key=lambda event_row: (
                        event_row.event_id,
                        event_row.kind,
                        event_row.source_statute,
                        event_row.effective,
                        event_row.expires,
                    ),
                )
            ),
            migrations=migration_rows,
            selected_operation_order=tuple(
                _plan_ref(
                    ops[ref.occurrence_index],
                    occurrence_index=ref.occurrence_index,
                )
                for ref in prewrite_plan.selected_operation_order
            ),
            standalone_event_ids=standalone_event_ids,
            dependencies=tuple(
                sorted(
                    dependency_rows,
                    key=lambda dependency_row: (
                        dependency_row.dependent.source_statute,
                        dependency_row.dependent.operation_id,
                        dependency_row.dependent.sequence,
                        dependency_row.dependent.occurrence_index,
                        str(dependency_row.dependent.target),
                    ),
                )
            ),
            issue_kinds=tuple(sorted(issue.kind for issue in planning_issues)),
            issue_count=len(issue_rows),
            input_residuals=identity_collision_residuals,
            issues=issue_rows,
        )

    plan_observation: TimelineCompilationPlan | None = None
    if capture_plan_observation:
        try:
            plan_observation = _project_prewrite_compilation_plan()
        except (TypeError, ValueError) as exc:
            owned_identity_operations = tuple(
                TimelinePlanOperation(
                    reference=_plan_ref(operation, occurrence_index=occurrence_index),
                    action=operation.action.value,
                    effective="",
                    disposition="excluded_authority_context",
                )
                for occurrence_index, operation in enumerate(ops)
            )
            plan_observation = _unavailable_plan_observation(
                (
                    "pre-write timeline plan construction failed "
                    f"({type(exc).__name__}): {str(exc)[:400]}"
                ),
                input_root=occurrence_account_root,
                residual_code="TIMELINE_PLAN_OBSERVER_UNAVAILABLE",
                owned_operations=owned_identity_operations,
            )
    from lawvm.core.timeline_occurrence import TimelinePrestatePrefix, original_append_only_timeline_order

    compact_prefixes = not committed_contribution_producers and original_append_only_timeline_order(
        base, tuple(ops), temporal_events, base_date=base_date, migrations=migration_events,
        authority_context=authority_context, label_norm=label_norm,
    ) is not None
    append_histories: dict[LegalAddress, list[ProvisionVersion]] = {}
    prestate_boundaries: dict[int, tuple[LegalAddress, int]] = {}

    def capture_prestate(coordinate: int, address: LegalAddress | None) -> ProvisionTimeline | None:
        actual = _get_timeline(address) if address is not None else None
        if not compact_prefixes or actual is None:
            return actual
        retained = append_histories.get(actual.address)
        if retained is None:
            retained = list(actual.versions)
            append_histories[actual.address] = retained
        if len(retained) != len(actual.versions) or (retained and retained[-1] is not actual.versions[-1]):
            raise RuntimeError("append-only prestate disagrees with the actual writer history")
        prestate_boundaries[coordinate] = (actual.address, len(retained))
        return None

    plan_operations = {row.reference.occurrence_index: row for row in prewrite_plan.operations()}
    plan_events = {row.occurrence_coordinate: row for row in prewrite_plan.events}

    def _operation_prewrite_record(
        coordinate: int,
        binding: TimelineNamedTargetBinding | None = None,
    ) -> TimelineVersionExecution:
        return TimelineVersionExecution(
            occurrence_ref=_input_operation_ref(coordinate),
            plan_occurrence=plan_operations[coordinate],
            named_binding=binding,
            prestate=capture_prestate(coordinate, binding.bound_target) if binding is not None else None,
            disposition=TimelineVersionExecutionDisposition.SKIPPED_PREWRITE,
        )

    version_executions: list[TimelineVersionExecution] = []
    selected_iteration = tuple(
        prewrite_plan.operation_members[reference.occurrence_index]
        for reference in prewrite_plan.selected_operation_order
    )
    renumber_wave_source_snapshots: dict[
        tuple[str, str, str],
        dict[LegalAddress, VersionSelectionResult | ProvisionVersion | None],
    ] = {}

    def _renumber_wave_snapshot(
        source_statute: str,
        effective: str,
        enacted: str,
        read_incoming: Callable[[LegalAddress], VersionSelectionResult | None],
    ) -> dict[LegalAddress, VersionSelectionResult | ProvisionVersion | None]:
        key = (source_statute, effective, enacted)
        snapshot = renumber_wave_source_snapshots.get(key)
        if snapshot is None:
            snapshot = {}
            for address, _timeline in map_workspace.iter_timeline_items():
                selected = read_incoming(address)
                if selected is not None:
                    snapshot[address] = selected
            renumber_wave_source_snapshots[key] = snapshot
        return snapshot

    standalone_index = 0
    wave_date: str | None = None
    prior_wave: Mapping[LegalAddress, ProvisionTimeline] = MappingProxyType({})
    for planned_member in selected_iteration:
        selection_row = planned_member.selection_row
        if selection_row is None:
            raise RuntimeError("planned operation lost its admitted temporal row")
        op = selection_row.operation
        op_date = selection_row.resolution.effective
        while (
            standalone_index < len(prewrite_plan.standalone_events)
            and prewrite_plan.standalone_events[standalone_index].execution_date
            <= op_date
        ):
            event = prewrite_plan.standalone_events[standalone_index].event
            _apply_standalone_temporal_event_with_produced_rows(
                event,
                event_occurrence_ref=_event_occurrence_ref(event),
            )
            active_selection_cache.clear()
            standalone_index += 1
        if op_date != wave_date:
            prior_wave = map_workspace.read_timelines()
            wave_date = op_date
        coordinate = _ops_occurrence_index_for(selection_row)
        execution_record: TimelineVersionExecution = _operation_prewrite_record(coordinate)
        execution_issue_start = len(issue_sink)
        try:
            if op.target.special is not None and not is_statute_title_address(op.target):
                _src_id = op.source.statute_id if op.source else "?"
                _record_timeline_issue(
                    issue_sink,
                    kind="unsupported_facet_target",
                    message=(
                        "compile_timelines: rejecting facet-targeted op from "
                        f"{_src_id} — core timeline execution is node-addressed only "
                        f"(target={op.target}, action={op.action})"
                    ),
                    address=op.target,
                    source_statute=_src_id,
                    emit_warnings=emit_warnings,
                )
                continue
            named_target = op.target
            normalized_target = _norm_addr(named_target)
            schedule_alias = _schedule_root_alias_target(normalized_target)
            named_binding = map_workspace.bind_named_source_target(
                named_target, normalize=_norm_addr,
                schedule_root_alias=schedule_alias,
            )
            target = named_binding.bound_target
            selects_replacement_input = (
                op.action in {StructuralAction.REPLACE, StructuralAction.HEADING_REPLACE}
                or is_text_patch_replace(op)
            )
            territories = {
                value for predicate in planned_member.info.applicability
                if predicate.dimension == "territory" for value in predicate.includes
            }
            territory = (
                require_unique_element(tuple(territories), subject="timeline.replacement_territory")
                if selects_replacement_input and len(territories) == 1 else None
            )
            execution_record = _operation_prewrite_record(coordinate, named_binding)
            if (
                target is not None
                and target != named_target
                and named_target.root == STATUTE_SUPPLEMENTS_ROOT_LABEL
                and op.target.path
                and op.target.path[0][0].casefold() == "schedule"
            ):
                _record_timeline_issue(
                    issue_sink,
                    kind="schedule_root_presentation_alias_bound",
                    message=(
                        "compile_timelines: bound an explicit supplements-root "
                        "schedule target to its unique enacted supplement "
                        f"address under rule {TIMELINE_SCHEDULE_ROOT_PRESENTATION_ALIAS_RULE_ID!r} "
                        f"(target={named_target}, bound={target})"
                    ),
                    address=named_target,
                    source_statute=op.source.statute_id if op.source else "",
                    emit_warnings=emit_warnings,
                )
            temporal_overrides = selection_row.resolution
            # Safety: contingent temporal events without a resolved effective date
            # must NOT be applied.  Falling back to enacted date would silently
            # apply unresolved deferred-commencement effects.
            if temporal_overrides.has_contingent and not temporal_overrides.effective:
                _src_id = op.source.statute_id if op.source else "?"
                _record_timeline_issue(
                    issue_sink,
                    kind="skipped_contingent_unresolved",
                    message=(
                        f"compile_timelines: skipping contingent op from {_src_id} — "
                        f"no resolved effective date for target {target} "
                        f"(group_id={op.group_id!r})"
                    ),
                    address=target,
                    source_statute=_src_id,
                    emit_warnings=emit_warnings,
                )
                continue
            # Visibility: when temporal_events were provided and op carries a group_id
            # but no event matched, record the gap so migration remains trackable.
            if (
                has_executable_temporal_events
                and op.group_id
                and not temporal_overrides.matched
            ):
                _src_id = op.source.statute_id if op.source else "?"
                _record_timeline_issue(
                    issue_sink,
                    kind="temporal_event_not_matched",
                    message=(
                        f"compile_timelines: no TemporalEvent matched group_id={op.group_id!r} "
                        f"for op from {_src_id} targeting {target}; "
                        f"explicit temporal carrier is required"
                    ),
                    address=target,
                    source_statute=_src_id,
                    emit_warnings=emit_warnings,
                )

            if temporal_overrides.matched:
                effective = temporal_overrides.effective
            elif has_executable_temporal_events and op.group_id:
                effective = ""
            else:
                effective = ""
            enacted = op.source.enacted if op.source else ""
            if temporal_overrides.unsupported_applicability_dimensions:
                _src_id = op.source.statute_id if op.source else "?"
                _record_timeline_issue(
                    issue_sink,
                    kind="unsupported_applicability_dimension",
                    message=(
                        "compile_timelines: ignoring unsupported applicability "
                        f"predicates {temporal_overrides.unsupported_applicability_dimensions!r} "
                        f"for group_id={op.group_id!r} target={target}; only territory "
                        "applicability is executable in core"
                    ),
                    address=target,
                    source_statute=_src_id,
                    emit_warnings=emit_warnings,
                )
            if not effective:
                _src_id = op.source.statute_id if op.source else "?"
                _record_timeline_issue(
                    issue_sink,
                    kind="missing_operation_date",
                    message=(
                        f"compile_timelines: skipping op from {_src_id} — "
                        f"no explicit temporal carrier date available for target {target}"
                    ),
                    address=target,
                    source_statute=_src_id,
                    emit_warnings=emit_warnings,
                )
                continue

            source_id = op.source.statute_id if op.source is not None else ""
            if target is None and op.action is StructuralAction.RENUMBER:
                normalized_target = _norm_addr(op.target)
                exact_migration_witness = any(
                    event.kind in {"renumber", "move"}
                    and _norm_addr(event.from_address) == normalized_target
                    and event.source_statute == source_id
                    and event.effective == effective
                    for event in migration_events
                )
                if exact_migration_witness:
                    # A typed migration event may prove an absent source slot.
                    # Keep the exact normalized address here; the source witness
                    # is checked in the RENUMBER branch below rather than
                    # broadening target resolution to a live unique label.
                    target = normalized_target
            dependency = op.target_version_dependency
            producer_commitment = planned_member.producer_commitment
            cited_predecessor: ProvisionVersion | None = None
            independent_new_insert_dependency = planned_member.dependency.disposition == "independent_new_insert"
            if dependency is not None and not independent_new_insert_dependency:
                dependency_target = _norm_addr(dependency.target)
                producer_address = (
                    producer_commitment.address
                    if producer_commitment is not None
                    else dependency_target
                )
                dependency_timeline = _get_timeline(producer_address)
                same_effective_versions = (
                    tuple(
                        version
                        for version in dependency_timeline.versions
                        if version.effective == effective
                    )
                    if dependency_timeline is not None
                    else ()
                )
                matching_versions = tuple(
                    version
                    for version in same_effective_versions
                    if producer_commitment is not None
                    and version.source is not None
                    and version.source.statute_id == dependency.source_statute_id
                    and version.operation_sequence
                    == producer_commitment.operation_sequence
                    and producer_commitment.payload_hash
                    and version.content is not None
                    and version.content_hash
                    == producer_commitment.payload_hash
                )
                exact_same_moment_producer_proved = (
                    len(matching_versions) == 1
                    and len(same_effective_versions) == 1
                )
                if exact_same_moment_producer_proved:
                    cited_predecessor = matching_versions[0]
                    subject = _norm_addr(target if target is not None else named_target)
                    if selects_replacement_input and (
                        cited_predecessor.content is None
                        or (cited_predecessor.expires and cited_predecessor.expires <= effective)
                        or (territory is not None and not applicability_matches(cited_predecessor, territory=territory))
                        or not subject.has_prefix(producer_address)
                        or _resolve_relative_path(
                            cited_predecessor.content, subject,
                            parent_depth=len(producer_address.path),
                        ) is None
                    ):
                        exact_same_moment_producer_proved = False
                if (
                    not exact_same_moment_producer_proved
                ):
                    _record_timeline_issue(
                        issue_sink,
                        kind=(
                            "same_moment_target_version_dependency_producer_unproved"
                        ),
                        message=(
                            "compile_timelines: withheld target-version-dependent op "
                            f"{op.op_id!r}; exact producer version at "
                        f"{producer_address} within {dependency_target} on "
                        f"{effective} must uniquely supply {op.target} from "
                        f"cited source {dependency.source_statute_id!r}; expected same-moment "
                            "sequence="
                            f"{producer_commitment.operation_sequence if producer_commitment is not None else None!r}, "
                            f"same-effective versions={len(same_effective_versions)}"
                        ),
                        address=dependency_target,
                        source_statute=source_id,
                        emit_warnings=emit_warnings,
                    )
                    continue
                _record_timeline_issue(
                    issue_sink,
                    kind="same_moment_target_version_dependency_applied",
                    message=(
                        "compile_timelines: proved active cited target-version "
                        f"{dependency.source_statute_id!r} at {producer_address} "
                        f"within {dependency_target} "
                        f"before executing op {op.op_id!r} under "
                        f"{dependency.rule_id!r} span={dependency.source_span!r}"
                    ),
                    address=dependency_target,
                    source_statute=source_id,
                    emit_warnings=emit_warnings,
                )

            def incoming(
                address: LegalAddress,
                *,
                prior: Mapping[LegalAddress, ProvisionTimeline] = prior_wave,
                writer: TimelinePlanOperationRef = planned_member.info.reference,
                cited: ProvisionVersion | None = cited_predecessor,
            ) -> ProvisionTimeline | None:
                live = _get_timeline(address)
                if live is None:
                    return None
                return _ordered_wave_history(live, prior.get(address), writer, cited)

            def read_incoming(
                address: LegalAddress, *, day: str = effective, region: str | None = territory,
            ) -> VersionSelectionResult | None:
                return _select_wave_history(incoming(address), day, territory=region)

            selected_input = None
            if selects_replacement_input:
                if target is not None and incoming(target) is None:
                    # Preserve the existing exact/normalized binding order
                    # when the live map contains an unordered presentation key.
                    established_binding = bind_timeline_named_source_target(
                        named_target, owned_addresses=prior_wave, normalize=_norm_addr,
                        schedule_root_alias=schedule_alias,
                    )
                    if established_binding.bound_target is not None:
                        named_binding = established_binding
                        target = named_binding.bound_target
                        execution_record = _operation_prewrite_record(coordinate, named_binding)
                selected_input = _select_replacement_input(
                    target if target is not None else named_target, effective, read_incoming,
                )
                if selected_input is not None and selected_input.content is not None:
                    if target is None:
                        target = _norm_addr(named_target) if named_target.ordinals else named_target
                else:
                    selected_input = None
                    target = None

            if selected_input is not None and selected_input.through_transparent_carrier:
                _record_timeline_issue(
                    issue_sink,
                    kind="target_bound_from_active_ancestor",
                    message=(
                        "compile_timelines: bound an exact target "
                        f"{op.target} through an active ancestor snapshot "
                        "across anonymous presentation carriers under rule "
                        f"{TIMELINE_ACTIVE_ANCESTOR_TARGET_BOUND_RULE_ID!r}"
                    ),
                    address=op.target,
                    source_statute=source_id,
                    emit_warnings=emit_warnings,
                )
            lifetime_target = target
            if (
                target is None and op.action is StructuralAction.REPLACE
                and (arriving := _same_wave_migration_destination_event(op, effective, incoming)) is not None
            ):
                migration_event, selected_input = arriving
                lifetime_target = _norm_addr(migration_event.from_address)
                target = named_binding.bound_target or normalized_target
                _record_timeline_issue(
                    issue_sink,
                    kind="same_wave_migration_destination_bound",
                    message=(
                        "compile_timelines: bound absent exact REPLACE target "
                        f"{target} to same-wave migration destination using "
                        f"event_id={migration_event.event_id!r} from {lifetime_target}"
                    ),
                    address=target,
                    source_statute=source_id,
                    emit_warnings=emit_warnings,
                )

            if (
                target is None
                and op.action is StructuralAction.RENUMBER
                and (move_input := _select_replacement_input(op.target, effective, read_incoming))
                is not None
                and move_input.content is not None
            ):
                target = _norm_addr(op.target)

            if target is None:
                if op.action in (StructuralAction.INSERT, StructuralAction.REPEAL):
                    target = op.target
                else:
                    _src_id = op.source.statute_id if op.source else "?"
                    _record_timeline_issue(
                        issue_sink,
                        kind="missing_replace_target",
                        message=(
                            "compile_timelines: skipping replace-family op from "
                            f"{_src_id} — target {op.target} is not present in the active timeline"
                        ),
                        address=op.target,
                        source_statute=_src_id,
                        emit_warnings=emit_warnings,
                    )
                    continue

            if op.action is StructuralAction.RENUMBER:
                execution_record = skip_timeline_version_execution(
                    execution_record,
                    disposition=TimelineVersionExecutionDisposition.SKIPPED_RENUMBER_FAMILY,
                    write_address=target,
                )
                if op.range_migration is not None:
                    range_migration = op.range_migration
                    if type(range_migration) is not RangeMigrationSpec:
                        # LegalOperation validates this at construction; retain a
                        # typed, phase-local guard for callers that bypass the
                        # normal carrier factory through deserialization.
                        _record_timeline_issue(
                            issue_sink,
                            kind="range_migration_source_missing",
                            message=(
                                "compile_timelines: blocked range migration because "
                                "its typed RangeMigrationSpec carrier is invalid"
                            ),
                            address=target,
                            source_statute=source_id,
                            emit_warnings=emit_warnings,
                        )
                        continue
                    if op.payload is not None or op.text_split is not None:
                        _record_timeline_issue(
                            issue_sink,
                            kind="range_migration_payload_forbidden",
                            message=(
                                "compile_timelines: blocked atomic range migration "
                                "with a payload or text split; source content must be "
                                "carried solely by the typed range steps"
                            ),
                            address=target,
                            source_statute=source_id,
                            emit_warnings=emit_warnings,
                        )
                        continue
                    source_snapshot = _renumber_wave_snapshot(
                        source_id, effective, enacted, read_incoming,
                    )
                    normalized_steps = tuple(
                        (
                            _norm_addr(step.source),
                            _norm_addr(step.destination),
                        )
                        for step in range_migration.steps
                    )
                    source_addresses = frozenset(
                        source_address for source_address, _ in normalized_steps
                    )
                    prepared: list[
                        tuple[LegalAddress, LegalAddress, ProvisionVersion, IRNode]
                    ] = []
                    blocked = False
                    for source_address, destination_address in normalized_steps:
                        source_active = _require_write_prestate(
                            source_snapshot.get(source_address), before_effective=effective,
                        )
                        if (
                            source_active is None
                            or source_active.content is None
                            or not _has_timeline(source_address)
                        ):
                            _record_timeline_issue(
                                issue_sink,
                                kind="range_migration_source_missing",
                                message=(
                                    "compile_timelines: blocked atomic range migration "
                                    f"because source {source_address} has no active "
                                    "content in the common wave snapshot"
                                ),
                                address=source_address,
                                source_statute=source_id,
                                emit_warnings=emit_warnings,
                            )
                            blocked = True
                            continue
                        source_content = source_active.content
                        if source_content is None:
                            raise ValueError(
                                "compile_timelines atomic range migration requires active source content"
                            )
                        if destination_address not in source_addresses:
                            destination_active = _require_write_prestate(
                                source_snapshot.get(destination_address), before_effective=effective,
                            )
                            current_destination = _get_timeline(destination_address)
                            current_destination_active = (
                                _select_write_prestate(current_destination, effective)
                                if current_destination is not None
                                else None
                            )
                            if any(
                                version is not None and version.content is not None
                                for version in (destination_active, current_destination_active)
                            ):
                                _record_timeline_issue(
                                    issue_sink,
                                    kind="range_migration_destination_occupied",
                                    message=(
                                        "compile_timelines: blocked atomic range migration "
                                        f"because destination {destination_address} is "
                                        "occupied outside the declared source set"
                                    ),
                                    address=destination_address,
                                    source_statute=source_id,
                                    emit_warnings=emit_warnings,
                                )
                                blocked = True
                                continue
                        prepared.append(
                            (
                                source_address,
                                destination_address,
                                source_active,
                                source_content,
                            )
                        )
                    if blocked or len(prepared) != len(normalized_steps):
                        # No timeline writes occur before every source and
                        # destination has been validated, preserving all-or-nothing
                        # semantics for a source-proven range.
                        continue

                    # Vacate every source first.  A shift such as 8→9, 9→10,
                    # 10→11 overlaps its own destination set; appending tombstones
                    # after incoming versions would make the incoming slot look
                    # absent at the same effective date.  The destination writes
                    # below therefore deliberately come last and carry the typed
                    # migration event as their lineage witness.
                    for (
                        source_address,
                        _destination_address,
                        source_active,
                        _source_content,
                    ) in prepared:
                        source_applicability = (
                            list(temporal_overrides.applicability)
                            if temporal_overrides.applicability
                            else list(op.applicability)
                            if op.applicability
                            else list(source_active.applicability)
                        )
                        source_vacate_version = ProvisionVersion(
                            effective=effective,
                            enacted=enacted,
                            content=None,
                            source=op.source,
                            operation_sequence=op.sequence,
                            applicability=source_applicability,
                            replay_origin=_replay_origin(
                                op,
                                source_address,
                                original_target=source_address,
                                declared_destination=_destination_address,
                                resolved_effective=effective,
                            ),
                        )
                        source_timeline = _get_timeline(source_address)
                        if source_timeline is None:
                            raise RuntimeError(
                                "range migration source timeline missing after validation"
                            )
                        _write_timeline_version(
                            source_timeline,
                            source_vacate_version,
                            producer_occurrence_coordinate=_ops_occurrence_index_for(
                                selection_row
                            ),
                            output_role=TimelineProducedVersionOutputRole.RENUMBER_SOURCE,
                        )

                    for (
                        _source_address,
                        destination_address,
                        source_active,
                        source_content,
                    ) in prepared:
                        migrated_expires = (
                            temporal_overrides.expires
                            if temporal_overrides.matched
                            else source_active.expires
                        )
                        migrated_applicability = (
                            list(temporal_overrides.applicability)
                            if temporal_overrides.applicability
                            else list(op.applicability)
                            if op.applicability
                            else list(source_active.applicability)
                        )
                        migrated_content = _retarget_root_node(
                            source_content,
                            destination_address,
                        )
                        migrated_content = IRNode(
                            kind=migrated_content.kind,
                            label=migrated_content.label,
                            text=migrated_content.text,
                            attrs={
                                **dict(migrated_content.attrs),
                                STRUCTURAL_RENUMBER_SNAPSHOT_ATTR: "1",
                            },
                            children=migrated_content.children,
                        )
                        destination_version = ProvisionVersion(
                            effective=effective,
                            enacted=enacted,
                            expires=migrated_expires,
                            variant_kind=(
                                "temporary" if migrated_expires else "permanent"
                            ),
                            content=migrated_content,
                            source=op.source,
                            operation_sequence=op.sequence,
                            applicability=migrated_applicability,
                            content_hash=irnode_content_hash(migrated_content),
                            replay_origin=_replay_origin(
                                op,
                                destination_address,
                                original_target=_source_address,
                                declared_destination=destination_address,
                                resolved_effective=effective,
                            ),
                        )
                        destination_timeline = _get_timeline(destination_address)
                        if destination_timeline is None:
                            _ensure_empty_timeline(destination_address)
                            destination_timeline = _get_timeline(destination_address)
                        if destination_timeline is None:
                            raise RuntimeError(
                                "renumber destination timeline could not be installed"
                            )
                        _write_timeline_version(
                            destination_timeline,
                            destination_version,
                            producer_occurrence_coordinate=_ops_occurrence_index_for(
                                selection_row
                            ),
                            output_role=TimelineProducedVersionOutputRole.RENUMBER_DESTINATION,
                        )
                        requested_paths, requested_roots, blocked_paths = (
                            _requested_payload_paths(op, destination_address)
                        )
                        _seed_payload_descendants(
                            destination_address,
                            migrated_content,
                            effective=effective,
                            enacted=enacted,
                            expires=migrated_expires,
                            variant_kind=(
                                "temporary" if migrated_expires else "permanent"
                            ),
                            source=op.source,
                            operation_sequence=op.sequence,
                            applicability=migrated_applicability,
                            replay_origin=_replay_origin(
                                op,
                                destination_address,
                                original_target=_source_address,
                                declared_destination=destination_address,
                                resolved_effective=effective,
                            ),
                            producer_occurrence_coordinate=_ops_occurrence_index_for(
                                selection_row
                            ),
                            requested_paths=requested_paths,
                            requested_roots=requested_roots,
                            blocked_paths=blocked_paths,
                        )
                    continue
                if op.destination is None:
                    _src_id = op.source.statute_id if op.source else "?"
                    _record_timeline_issue(
                        issue_sink,
                        kind="missing_renumber_destination",
                        message=(
                            f"compile_timelines: skipping renumber from {_src_id} — "
                            f"no destination available for target {target}"
                        ),
                        address=target,
                        source_statute=_src_id,
                        emit_warnings=emit_warnings,
                    )
                    continue
                resolved_destination = _bind_named_target(op.destination).bound_target
                destination = resolved_destination or op.destination
                if (
                    resolved_destination is not None
                    and resolved_destination != op.destination
                    and op.destination.root == STATUTE_SUPPLEMENTS_ROOT_LABEL
                    and op.destination.path
                    and op.destination.path[0][0].casefold() == "schedule"
                ):
                    _record_timeline_issue(
                        issue_sink,
                        kind="schedule_root_presentation_alias_bound",
                        message=(
                            "compile_timelines: bound an explicit supplements-root "
                            "schedule destination to its unique enacted supplement "
                            f"address under rule {TIMELINE_SCHEDULE_ROOT_PRESENTATION_ALIAS_RULE_ID!r} "
                            f"(destination={op.destination}, bound={destination})"
                        ),
                        address=op.destination,
                        source_statute=op.source.statute_id if op.source else "",
                        emit_warnings=emit_warnings,
                    )
                source_snapshot = _renumber_wave_snapshot(
                    source_id, effective, enacted, read_incoming,
                )
                _require_write_prestate(source_snapshot.get(destination), before_effective=effective)
                current_destination = _get_timeline(destination)
                if current_destination is not None:
                    _select_write_prestate(current_destination, effective)
                source_active = _require_write_prestate(
                    source_snapshot.get(target), before_effective=effective,
                )
                if source_active is None or source_active.content is None:
                    historical_source, witness_event_ids = (
                        _migration_history_source_snapshot(
                            target,
                            effective,
                            source_id,
                            source_snapshot,
                        )
                    )
                    if historical_source is not None:
                        source_active = historical_source
                        source_snapshot[target] = historical_source
                        _record_timeline_issue(
                            issue_sink,
                            kind="renumber_source_bound_from_migration_history",
                            message=(
                                "compile_timelines: bound absent RENUMBER source "
                                f"{target} through a unique typed migration-history "
                                "predecessor chain"
                            ),
                            address=target,
                            source_statute=source_id,
                            witness_event_ids=witness_event_ids,
                            witness_source_statutes=tuple(
                                event.source_statute
                                for event in migration_events
                                if event.event_id in witness_event_ids
                            ),
                            witness_execution_dates=tuple(
                                event.effective
                                for event in migration_events
                                if event.event_id in witness_event_ids
                            ),
                        )
                source_bound_from_absent = (
                    source_active is None or source_active.content is None
                )
                move_input = _select_replacement_input(target, effective, source_snapshot.get)
                if move_input is None or move_input.content is None:
                    source_active = None
                elif move_input.owner == target:
                    source_active = move_input.version
                else:
                    source_active = _project_renumber_preimage(move_input.version, move_input.content)
                    source_snapshot[target] = source_active
                    _record_timeline_issue(
                        issue_sink,
                        kind=(
                            "renumber_source_bound_from_active_ancestor" if source_bound_from_absent
                            else "renumber_source_shadowed_by_active_ancestor"
                        ),
                        message=(
                            f"compile_timelines: bound RENUMBER source {target} to "
                            f"one uniquely resolved descendant of {move_input.owner}"
                        ),
                        address=target,
                        source_statute=source_id,
                        emit_warnings=emit_warnings,
                    )
                if source_active is None or source_active.content is None:
                    _src_id = op.source.statute_id if op.source else "?"
                    _record_timeline_issue(
                        issue_sink,
                        kind="missing_renumber_source",
                        message=(
                            f"compile_timelines: skipping renumber from {_src_id} — "
                            f"no active source content available for target {target}"
                        ),
                        address=target,
                        source_statute=_src_id,
                        emit_warnings=emit_warnings,
                    )
                    continue
                destination_payload = op.payload
                if op.text_split is not None and destination_payload is not None:
                    _src_id = op.source.statute_id if op.source else "?"
                    _record_timeline_issue(
                        issue_sink,
                        kind="renumber_text_split_preimage_gap",
                        message=(
                            "compile_timelines: rejecting a RENUMBER text-split op "
                            "that also carries a destination payload; the typed split "
                            "must be the sole destination construction authority"
                        ),
                        address=destination,
                        source_statute=_src_id,
                        emit_warnings=emit_warnings,
                    )
                    continue
                if (
                    destination_payload is not None
                    and not _renumber_payload_matches_root(
                        destination_payload,
                        destination,
                        label_norm=label_norm,
                    )
                ):
                    _src_id = op.source.statute_id if op.source else "?"
                    payload_root = (
                        f"{destination_payload.kind.value}:"
                        f"{destination_payload.label or '<missing>'}"
                    )
                    expected_root = (
                        f"{destination.path[-1][0]}:{destination.path[-1][1]}"
                        if destination.path
                        else "<special-or-empty-destination>"
                    )
                    _record_timeline_issue(
                        issue_sink,
                        kind="renumber_destination_payload_root_mismatch",
                        message=(
                            "compile_timelines: skipping RENUMBER "
                            f"{op.op_id!r} from {_src_id}; its declared destination "
                            f"payload root {payload_root!r} does not exactly match "
                            f"destination root {expected_root!r}; bind the typed "
                            "destination payload to the canonical destination "
                            "address before timeline compilation"
                        ),
                        address=destination,
                        source_statute=_src_id,
                        emit_warnings=emit_warnings,
                    )
                    continue
                if not _has_timeline(destination):
                    _ensure_empty_timeline(destination)
                if not _has_timeline(target):
                    if source_active is not None and source_active.content is not None:
                        bound_content = _retarget_root_node(
                            source_active.content,
                            target,
                        )
                        bound_snapshot = _project_renumber_preimage(source_active, bound_content)
                        _install_timeline_version(
                            target,
                            bound_snapshot,
                            producer_occurrence_coordinate=_ops_occurrence_index_for(
                                selection_row
                            ),
                            output_role=TimelineProducedVersionOutputRole.ANCESTOR_DERIVED_DESCENDANT,
                        )
                    else:
                        _ensure_empty_timeline(target)
                migrated_expires = temporal_overrides.expires if temporal_overrides.matched else source_active.expires
                migrated_applicability = (
                    list(temporal_overrides.applicability)
                    if temporal_overrides.applicability
                    else list(op.applicability)
                    if op.applicability
                    else list(source_active.applicability)
                )
                if op.text_split is not None:
                    try:
                        destination_kind = IRNodeKind(destination.path[-1][0])
                    except (IndexError, ValueError):
                        _src_id = op.source.statute_id if op.source else "?"
                        _record_timeline_issue(
                            issue_sink,
                            kind="renumber_text_split_preimage_gap",
                            message=(
                                "compile_timelines: typed RENUMBER text-split "
                                "destination has no supported IR kind"
                            ),
                            address=destination,
                            source_statute=_src_id,
                            emit_warnings=emit_warnings,
                        )
                        continue
                    split_result = apply_text_split(
                        source_active.content,
                        op.text_split,
                        destination_kind=destination_kind,
                        destination_label=destination.path[-1][1],
                    )
                    if not split_result.applied or split_result.node is None:
                        _src_id = op.source.statute_id if op.source else "?"
                        _record_timeline_issue(
                            issue_sink,
                            kind="renumber_text_split_preimage_gap",
                            message=(
                                "compile_timelines: typed RENUMBER text-split "
                                "anchors did not resolve against the active source "
                                f"({split_result.reason_code}: {split_result.detail})"
                            ),
                            address=destination,
                            source_statute=_src_id,
                            emit_warnings=emit_warnings,
                        )
                        continue
                    # The replay tree keeps the source section as a wrapper, but a
                    # destination timeline is rooted at the newly-created
                    # subsection itself.  Store that exact destination root here;
                    # otherwise descendant seeding would manufacture a duplicate
                    # ``subsection:1/subsection:1`` address.
                    migrated_content = next(
                        (
                            child
                            for child in split_result.node.children
                            if child.kind is destination_kind
                            and child.label == destination.path[-1][1]
                        ),
                        None,
                    )
                    if migrated_content is None:
                        _src_id = op.source.statute_id if op.source else "?"
                        _record_timeline_issue(
                            issue_sink,
                            kind="renumber_text_split_preimage_gap",
                            message=(
                                "compile_timelines: typed RENUMBER text-split "
                                "did not produce its declared destination root"
                            ),
                            address=destination,
                            source_statute=_src_id,
                            emit_warnings=emit_warnings,
                        )
                        continue
                else:
                    migrated_content = (
                        destination_payload
                        if destination_payload is not None
                        else _retarget_root_node(source_active.content, destination)
                    )
                migrated_content = IRNode(
                    kind=migrated_content.kind,
                    label=migrated_content.label,
                    text=migrated_content.text,
                    attrs={
                        **dict(migrated_content.attrs),
                        STRUCTURAL_RENUMBER_SNAPSHOT_ATTR: "1",
                    },
                    children=migrated_content.children,
                )
                destination_version = ProvisionVersion(
                    effective=effective,
                    enacted=enacted,
                    expires=migrated_expires,
                    variant_kind="temporary" if migrated_expires else "permanent",
                    content=migrated_content,
                    source=op.source,
                    operation_sequence=op.sequence,
                    applicability=migrated_applicability,
                    content_hash=irnode_content_hash(migrated_content),
                    replay_origin=_replay_origin(
                        op,
                        destination,
                        resolved_effective=effective,
                    ),
                )
                destination_timeline = _get_timeline(destination)
                if destination_timeline is None:
                    _ensure_empty_timeline(destination)
                    destination_timeline = _get_timeline(destination)
                if destination_timeline is None:
                    raise RuntimeError("renumber destination timeline could not be installed")
                _write_timeline_version(
                    destination_timeline,
                    destination_version,
                    producer_occurrence_coordinate=_ops_occurrence_index_for(selection_row),
                    output_role=TimelineProducedVersionOutputRole.RENUMBER_DESTINATION,
                )
                requested_paths, requested_roots, blocked_paths = _requested_payload_paths(
                    op,
                    destination,
                )
                _seed_payload_descendants(
                    destination,
                    migrated_content,
                    effective=effective,
                    enacted=enacted,
                    expires=migrated_expires,
                    variant_kind=(
                        "temporary" if migrated_expires else "permanent"
                    ),
                    source=op.source,
                    operation_sequence=op.sequence,
                    applicability=migrated_applicability,
                    replay_origin=_replay_origin(
                        op,
                        destination,
                        resolved_effective=effective,
                    ),
                    producer_occurrence_coordinate=_ops_occurrence_index_for(selection_row),
                    requested_paths=requested_paths,
                    requested_roots=requested_roots,
                    blocked_paths=blocked_paths,
                )
                target_vacate_version = ProvisionVersion(
                    effective=effective,
                    enacted=enacted,
                    content=None,
                    source=op.source,
                    operation_sequence=op.sequence,
                    replay_origin=_replay_origin(
                        op,
                        target,
                        resolved_effective=effective,
                    ),
                )
                target_timeline = _get_timeline(target)
                if target_timeline is None:
                    _ensure_empty_timeline(target)
                    target_timeline = _get_timeline(target)
                if target_timeline is None:
                    raise RuntimeError("renumber source timeline could not be installed")
                _write_timeline_version(
                    target_timeline,
                    target_vacate_version,
                    producer_occurrence_coordinate=_ops_occurrence_index_for(selection_row),
                    output_role=TimelineProducedVersionOutputRole.RENUMBER_SOURCE,
                )
                continue

            execution_record = dc_replace(execution_record, prestate=capture_prestate(coordinate, target))
            declared_expires = (
                temporal_overrides.expires
                if temporal_overrides.matched and op.action is not StructuralAction.REPEAL else ""
            )
            if selects_replacement_input:
                inherited_expires = (
                    _replacement_input_expiry(selected_input, lifetime_target, effective, incoming, territory=territory)
                    if selected_input is not None and lifetime_target is not None and not declared_expires else ""
                )
            else:
                inherited_expires = _active_temporary_expiry_for_target_or_ancestor(
                    target,
                    effective,
                    writer=planned_member.info.reference,
                    prior=prior_wave.get(target),
                    uses_proved_dependency=planned_member.dependency.disposition == "admitted",
                    declared_expires=declared_expires,
                )
            execution = execute_timeline_version(
                execution_record,
                op,
                write_address=target,
                effective=effective,
                enacted=enacted,
                temporal_expires=declared_expires,
                temporal_applicability=temporal_overrides.applicability,
                operation_applicability=op.applicability,
                replay_origin=_replay_origin(
                    op,
                    target,
                    resolved_effective=effective,
                ),
                inherited_expires=inherited_expires,
            )
            execution_record = execution
            if execution.disposition is not TimelineVersionExecutionDisposition.EXECUTED:
                for issue in execution.issues:
                    _record_timeline_issue(
                        issue_sink,
                        kind=_require_execution_issue_kind(issue.kind),
                        message=issue.message,
                        address=issue.address,
                        source_statute=issue.source_statute,
                        emit_warnings=emit_warnings,
                    )
                continue
            executed_delta = execution.deltas[0]
            if not _has_timeline(target):
                _ensure_empty_timeline(target)
            target_timeline = _get_timeline(target)
            if target_timeline is None:
                raise RuntimeError("target timeline missing after install")
            _write_timeline_version(
                target_timeline,
                executed_delta.version,
                producer_occurrence_coordinate=_ops_occurrence_index_for(selection_row),
                output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
            )
            executed_version = executed_delta.version
            seed_origin = operation_write_origin_or_none(executed_version.replay_origin)
            if execution.descendant_policy is TimelineVersionDescendantPolicy.ALL:
                _seed_payload_descendants(
                    target,
                    executed_version.content,
                    effective=executed_version.effective,
                    enacted=executed_version.enacted,
                    expires=executed_version.expires,
                    variant_kind=executed_version.variant_kind,
                    source=executed_version.source,
                    operation_sequence=executed_version.operation_sequence,
                    applicability=list(executed_version.applicability),
                    replay_origin=seed_origin,
                    producer_occurrence_coordinate=_ops_occurrence_index_for(selection_row),
                )
            elif execution.descendant_policy is TimelineVersionDescendantPolicy.REQUESTED:
                requested_paths, requested_roots, blocked_paths = _requested_payload_paths(
                    op,
                    target,
                )
                _seed_payload_descendants(
                    target,
                    executed_version.content,
                    effective=executed_version.effective,
                    enacted=executed_version.enacted,
                    expires=executed_version.expires,
                    variant_kind=executed_version.variant_kind,
                    source=executed_version.source,
                    operation_sequence=executed_version.operation_sequence,
                    applicability=list(executed_version.applicability),
                    replay_origin=seed_origin,
                    producer_occurrence_coordinate=_ops_occurrence_index_for(selection_row),
                    requested_paths=requested_paths,
                    requested_roots=requested_roots,
                    blocked_paths=blocked_paths,
                )

        except _TargetPrestateMissingScope as exc:
            _record_timeline_issue(
                issue_sink,
                kind="ambiguous_missing_scope",
                message=(
                    f"compile_timelines: withheld {op.action.value} {op.op_id!r} "
                    f"for {op.target} on {op_date}; the selected prestate at "
                    f"{exc.address} differs by {exc.dimensions!r}"
                ),
                address=op.target,
                source_statute=op.source.statute_id if op.source is not None else "",
                emit_warnings=emit_warnings,
            )
        except VersionSelectionAmbiguityError as exc:
            execution_record = skip_timeline_version_execution(
                execution_record,
                disposition=TimelineVersionExecutionDisposition.SKIPPED_PREWRITE,
            )
            for conflict in exc.conflicts:
                _record_timeline_issue(
                    issue_sink,
                    kind="ambiguous_write_prestate",
                    message=(
                        f"compile_timelines: withheld {op.action.value} {op.op_id!r} "
                        f"for {op.target} on {op_date}; {conflict.address} has "
                        f"{conflict.candidate_count} competing versions effective "
                        f"{conflict.effective} from {conflict.source_statutes()!r} "
                        "with no precedence proof"
                    ),
                    address=op.target,
                    source_statute=op.source.statute_id if op.source is not None else "",
                    witness_event_ids=plan_operations[coordinate].selected_event_ids,
                    witness_source_statutes=conflict.source_statutes(),
                    witness_execution_dates=(op_date, conflict.effective),
                    emit_warnings=emit_warnings,
                )
        finally:
            if compact_prefixes and execution_record.disposition is TimelineVersionExecutionDisposition.EXECUTED:
                delta = execution_record.deltas[0]
                append_histories.setdefault(delta.address, []).append(delta.version)
            version_executions.append(dc_replace(
                execution_record, fold_issues=tuple(issue_sink[execution_issue_start:]),
            ))

    while standalone_index < len(prewrite_plan.standalone_events):
        event = prewrite_plan.standalone_events[standalone_index].event
        _apply_standalone_temporal_event_with_produced_rows(
            event,
            event_occurrence_ref=_event_occurrence_ref(event),
        )
        standalone_index += 1

    for refs, disposition in (
        (tuple(_input_operation_ref(member.info.reference.occurrence_index) for member in prewrite_plan.operation_members if member.info.disposition == "withheld"), TimelineVersionExecutionDisposition.SKIPPED_WITHHELD),
        (tuple(_input_operation_ref(member.info.reference.occurrence_index) for member in prewrite_plan.operation_members if member.info.disposition == "excluded_authority_context"), TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED),
    ):
        for ref in refs:
            version_executions.append(TimelineVersionExecution(
                occurrence_ref=ref,
                plan_occurrence=plan_operations[ref.occurrence_coordinate],
                named_binding=None, prestate=None, disposition=disposition,
            ))
    if compact_prefixes:
        shared_histories = {
            address: ProvisionTimeline(address=address, versions=tuple(versions))
            for address, versions in append_histories.items()
        }
        prefixed_executions: list[TimelineVersionExecution] = []
        for row in version_executions:
            execution: TimelineVersionExecution = row
            coordinate = row.occurrence_ref.occurrence_coordinate
            if coordinate in prestate_boundaries:
                boundary = prestate_boundaries[coordinate]
                execution = dc_replace(
                    execution,
                    prestate=TimelinePrestatePrefix(
                        history=shared_histories[boundary[0]],
                        version_count=boundary[1],
                    ),
                )
            prefixed_executions.append(execution)
        version_executions = prefixed_executions
    excluded_events = frozenset(ref for ref in all_event_refs if prewrite_plan.events[ref.occurrence_coordinate].excluded_authority_context)
    version_execution_account = TimelineVersionExecutionAccount(
        complete_history_input_account=bound_complete_history_input_account,
        original_operations=tuple(ops), original_temporal_events=temporal_events,
        prewrite_plan=prewrite_plan,
        operation_executions=tuple(version_executions),
        event_executions=tuple(TimelineVersionExecution(
            occurrence_ref=ref,
            plan_occurrence=plan_events[ref.occurrence_coordinate],
            named_binding=None, prestate=None,
            disposition=TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED if ref in excluded_events else TimelineVersionExecutionDisposition.SKIPPED_NOT_REQUIRED,
            event_application=applied_event_outcomes.get(ref.occurrence_coordinate),
        ) for ref in all_event_refs),
    )

    # Finalize chronological order through the successor owner rather than a
    # caller-visible raw ``dataclasses.replace``.
    map_workspace.reseal_all_chronological_orders()
    finish_bundle = map_workspace.finish()
    verification_result = verify_timeline_frozen_output(
        finish_bundle.frozen_product
    )
    if type(verification_result) is TimelineOutputVerificationDisagreement:
        raise TimelineOutputVerificationRefusal(disagreement=verification_result)
    if type(verification_result) is not TimelineOutputVerificationAgreement:
        raise TypeError(
            "timeline frozen output verifier returned an unknown result carrier"
        )
    return _TimelineCompileOwnerReturn(
        compile_context_root=compile_context_root,
        accepted_operations=accepted_operations,
        plan_observation=plan_observation,
        execution_account=version_execution_account,
        frozen_output_product=finish_bundle.frozen_product,
        output_verification_agreement=verification_result,
        finish_bundle=finish_bundle,
    )

def compile_timelines(
    base: IRStatute,
    ops: Sequence[LegalOperation],
    base_date: str = "",
    base_enacted_date: str = "",
    label_norm: Callable[[str], str] | None = None,
    temporal_events: tuple[TemporalEvent, ...] = (),
    issue_sink: list[TimelineIssue] | None = None,
    authority_context: BranchContext = DEFAULT_ENACTED_CONTEXT,
    # Overlay-tagged nodes default to
    # ``effect_execution_authorization=False`` and may affect legal state only
    # through a typed ``ExecutionAuthorization`` promotion event.
    # ``authorizations`` supplies the promotions accepted by this compilation
    # call. A node-side true claim without a matching promotion emits the
    # ``OVERLAY.UNAUTHORIZED_PROMOTION`` observation; the empty tuple accepts
    # no promotions.
    authorizations: tuple[ExecutionAuthorization, ...] = (),
    migration_events: tuple[MigrationEvent, ...] = (),
    plan_input_account_root: str = "",
    complete_history_input_root: str = "",
    complete_history_input_account: TimelineCompleteHistoryInputAccount | None = None,
    committed_contribution_producers: tuple[
        CommittedContributionVersionProducer, ...
    ] = (),
    checked_transition_history_input: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None,
    checked_history_composition: TimelineCheckedHistoryComposition | None = None,
    checked_history_composition_expected_population: (
        TimelineCheckedHistoryCompositionExpectedPopulation | None
    ) = None,
    checked_history_composition_projection: dict[str, JsonValue] | None = None,
    checked_history_composition_expectation: bytes | None = None,
    ordinary_history_composition: TimelineOrdinaryHistoryComposition | None = None,
    ordinary_history_composition_expected_population: (
        TimelineOrdinaryHistoryCompositionExpectedPopulation | None
    ) = None,
    ordinary_history_composition_projection: dict[str, JsonValue] | None = None,
    ordinary_history_composition_expectation: bytes | None = None,
    label_normalization_policy_id: str | None = None,
    *,
    ordinary_history_original_custody: TimelineOrdinaryHistoryOriginalCustody | None = None,
    _complete_history_builder: Callable[
        ..., TimelineCompleteHistoryInputAccount
    ] = _timeline_complete_history_input_account_from_legacy,
    parent_composition_receiving_input: (
        TimelineParentCompositionReceivingInput | None
    ) = None,
) -> Timelines:
    """Return the serving timeline map for one compile.

    The compile owner returns the plan, accepted population, version index,
    frozen product, verifier agreement, and finish bundle. This entry projects
    only the serving map and does not accept caller-owned output lists.
    """

    owned = _compile_timelines_owner(
        base=base,
        ops=ops,
        base_date=base_date,
        base_enacted_date=base_enacted_date,
        label_norm=label_norm,
        temporal_events=temporal_events,
        issue_sink=issue_sink,
        authority_context=authority_context,
        authorizations=authorizations,
        migration_events=migration_events,
        plan_input_account_root=plan_input_account_root,
        complete_history_input_root=complete_history_input_root,
        complete_history_input_account=complete_history_input_account,
        committed_contribution_producers=committed_contribution_producers,
        checked_transition_history_input=checked_transition_history_input,
        checked_history_composition=checked_history_composition,
        checked_history_composition_expected_population=checked_history_composition_expected_population,
        checked_history_composition_projection=checked_history_composition_projection,
        checked_history_composition_expectation=checked_history_composition_expectation,
        ordinary_history_composition=ordinary_history_composition,
        ordinary_history_composition_expected_population=ordinary_history_composition_expected_population,
        ordinary_history_composition_projection=ordinary_history_composition_projection,
        ordinary_history_composition_expectation=ordinary_history_composition_expectation,
        label_normalization_policy_id=label_normalization_policy_id,
        ordinary_history_original_custody=ordinary_history_original_custody,
        _complete_history_builder=_complete_history_builder,
        parent_composition_receiving_input=parent_composition_receiving_input,
    )
    if type(owned) is not _TimelineCompileOwnerReturn:
        raise TypeError("timeline compile owner returned an unknown carrier")
    return dict(owned.finish_bundle.timelines)





@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCompilePhaseOrderEvaluation:
    """Live same-moment dependency ambiguity decision.

    This policy is a distinct symbol from the established
    ``TimelineCompilationPlan`` observer, sharing
    :class:`TimelineHistoryOrderPolicy` with the PIT-phase evaluator
    (``evaluate_pit_phase_order`` in ``timeline_selection.py``).
    ``compile_timelines`` calls :func:`evaluate_compile_phase_order` at its
    one same-moment target-version-dependency ambiguity decision point and
    uses ``is_withheld`` to drive both withholding and the byte-identical
    legacy issue projection. It does not scan an issue population after that
    decision has already been made.
    """

    policy_id: str
    cited_count: int
    competing_writer_count: int

    def is_withheld(self) -> bool:
        return self.cited_count != 1 or self.competing_writer_count > 0


def evaluate_compile_phase_order(
    *,
    cited_count: int,
    competing_writer_count: int,
    policy: TimelineHistoryOrderPolicy | None = None,
) -> TimelineCompilePhaseOrderEvaluation:
    """Decide the established same-moment dependency ambiguity.

    ``compile_timelines`` calls this at its one target-version-dependency
    ambiguity check with the
    already-computed cited/competing-writer counts, and uses the returned
    ``is_withheld`` to drive both withholding and the established issue
    projection. It performs no separate recomputation of those counts and
    changes no withholding outcome.
    """

    active_policy = policy if policy is not None else TimelineHistoryOrderPolicy()
    return TimelineCompilePhaseOrderEvaluation(
        policy_id=active_policy.policy_id,
        cited_count=cited_count,
        competing_writer_count=competing_writer_count,
    )


def _apply_checked_contribution_history(
    map_workspace: TimelineMapWorkspace,
    account: TimelineCheckedTransitionHistoryInputAccount,
    producers: tuple[CommittedContributionVersionProducer, ...],
) -> None:
    """Land CORE-1-agreed committed terminals onto the compile map.

    Default compile never calls this. Declaration already fixed the producer
    denominator; this accounts zero-output rows and lands each committed
    terminal through the existing workspace writer. An explicit zero-only
    account is retained without adding a synthetic producer.
    """

    _apply_checked_contribution_history_accounts(
        map_workspace,
        (account,),
        producers,
    )


def _apply_checked_contribution_history_accounts(
    map_workspace: TimelineMapWorkspace,
    accounts: tuple[TimelineCheckedTransitionHistoryInputAccount, ...],
    producers: tuple[CommittedContributionVersionProducer, ...],
) -> None:
    """Land ordered, independently closed wave accounts through one writer."""

    map_workspace.declare_contribution_zero_output_terminal_accounts(accounts)
    producer_by_occurrence = {
        producer.contribution_occurrence_root: producer for producer in producers
    }
    for account in accounts:
        for terminal in (*account.member_terminals, *account.account_residual_terminals):
            if type(terminal) is not TimelineCommittedVersionInput:
                continue
            producer = producer_by_occurrence[terminal.contribution_occurrence_root]
            producer_derivation = derive_committed_contribution_version_producer(terminal)
            if producer_derivation.producer.producer_root != producer.producer_root:
                raise ValueError("committed contribution producer does not rederive")
            origin_derivation = derive_committed_contribution_write_origin(
                terminal, producer_derivation
            )
            candidate_derivation = derive_committed_contribution_candidate(
                terminal, producer_derivation, origin_derivation
            )
            address = LegalAddress(path=terminal.resolved_target_path)
            qualified = derive_committed_contribution_primary_output(
                producer=producer,
                candidate_derivation=candidate_derivation,
                address=address,
            )
            map_workspace.land_committed_contribution_primary(
                qualified_output=qualified,
                address=address,
                version=candidate_derivation.candidate,
                producer=producer,
            )


def _apply_pit1_influence_classification(
    *,
    issues: list[TimelineIssue],
    statute: IRStatute,
    materialization_status: MaterializationStatus,
    as_of: str,
    query_type: Literal["governing", "in_force"],
    base: IRStatute | None,
    account: TimelineRequiredEffectInfluenceAccount | None,
) -> tuple[IRStatute, MaterializationStatus]:
    """Query-local PIT-1. Never mutates selected history."""

    if account is None:
        return statute, materialization_status
    if type(account) is not TimelineRequiredEffectInfluenceAccount:
        raise TypeError(
            "required_effect_influence_account must be an exact "
            "TimelineRequiredEffectInfluenceAccount"
        )
    if base is None:
        if account.influence_count:
            _record_timeline_issue(
                issues,
                kind="required_effect_influence_missing_base",
                message=(
                    "materialize_pit_ex: nonempty required-effect influence "
                    "cannot be classified without a materialization base"
                ),
                emit_warnings=False,
            )
            materialization_status = "degraded_timeline_issues"
            metadata = dict(statute.metadata)
            metadata["materialization_status"] = materialization_status
            metadata["timeline_issue_rule_ids"] = tuple(
                issue.rule_id for issue in issues if issue.blocking
            )
            statute = IRStatute(
                statute_id=statute.statute_id,
                title=statute.title,
                body=statute.body,
                supplements=statute.supplements,
                metadata=metadata,
            )
        return statute, materialization_status
    if account.affected_work_id != base.statute_id:
        raise ValueError(
            "influence account and materialization base name different affected works"
        )
    query = TimelineInfluenceQuery(
        affected_work_id=base.statute_id,
        instant=as_of,
        query_type=(
            TimelineInfluenceQueryType.GOVERNING
            if query_type == "governing"
            else TimelineInfluenceQueryType.IN_FORCE
        ),
        requested_path=None,
    )
    classification = classify_timeline_required_effect_influence_account(
        account=account,
        query=query,
    )
    if classification.activation is TimelineInfluenceActivation.ACTIVE:
        _record_timeline_issue(
            issues,
            kind="required_effect_influence_active",
            message=(
                "materialize_pit_ex: PIT-1 classified compile-produced "
                "required-effect influence as active for this query; "
                "selected history is unchanged"
            ),
            source_statute=base.statute_id,
            emit_warnings=False,
        )
        materialization_status = "degraded_timeline_issues"
        metadata = dict(statute.metadata)
        metadata["materialization_status"] = materialization_status
        metadata["timeline_issue_rule_ids"] = tuple(
            issue.rule_id for issue in issues if issue.blocking
        )
        statute = IRStatute(
            statute_id=statute.statute_id,
            title=statute.title,
            body=statute.body,
            supplements=statute.supplements,
            metadata=metadata,
        )
    return statute, materialization_status



def _retained_singular_checked_influence_root(
    compiled: TimelineCompilationResult,
) -> str | None:
    """Root retained for one singular checked-history compile, if any.

    Absence of this expectation is the default compile, not a proved empty
    influence population. A missing PIT account is not that vacancy.
    """

    product = compiled.frozen_output_product
    if product is None:
        return None
    expectation = product.output_account.checked_history_input_expectation
    if expectation is None:
        return None
    decoded = _decode_timeline_canonical_preimage(expectation)
    if type(decoded) is not dict:
        raise ValueError(
            "checked-history expectation must retain an influence account root"
        )
    root = decoded.get("influence_account_root")
    if type(root) is not str or not root.startswith("sha256:") or len(root) != 71:
        raise ValueError(
            "checked-history expectation must retain an influence account root"
        )
    return root


def _applied_base_child_scope_end(
    compiled: TimelineCompilationResult, base: IRStatute, as_of: str,
) -> StandaloneEventReplaceVersion | None:
    """Receive the bounded case of one exact end in an otherwise carried base subtree."""
    finish = compiled.finish_bundle
    index = compiled.version_index_account
    history = compiled.complete_history_input_account
    inputs = compiled.input_account
    if (
        finish is None or index is None or history is None or inputs is None
        or len(finish.standalone_event_applications) != 1
        or index.execution_account.complete_history_input_account is not history
        or inputs.migration_event_count or not inputs.complete()
        or inputs.label_normalization_policy_id is not None
    ):
        return None
    application, = finish.standalone_event_applications
    batch = application.planning_outcome
    if type(batch) is not StandaloneEventWriteBatch or len(batch.writes) != 1:
        return None
    write, = batch.writes
    subject = batch.request.subject
    event = subject.event
    if type(write) is not StandaloneEventReplaceVersion or type(subject) is not StandaloneEventOperationlessWriterSubject:
        return None
    address = write.address
    if (
        event.kind != "expire" or event.source is None or not event.source.statute_id
        or event.activation_rule is not None
        or not event.expires or event.expires > as_of
        or event.scope != TemporalScope(target_statute=base.statute_id, exact_addresses=(address,))
        or address.parent() is None or address.root is not None or address.special or address.ordinals
        or write.successor_version.expires != event.expires or write.successor_version.applicability
    ):
        return None
    ref = subject.event_producer.event_occurrence_ref
    execution = index.execution_account
    coordinate = ref.occurrence_coordinate
    if (
        batch.request.input_population.authority_selection_population.complete_history_input_account is not history
        or not 0 <= coordinate < len(execution.event_executions)
        or execution.event_executions[coordinate].occurrence_ref != ref
        or execution.event_executions[coordinate].event_application is not application
        or execution.original_temporal_events[coordinate] is not event
        or write.event_subject is not subject
    ):
        return None
    receipt, = application.transformation_receipts
    transformation = receipt.transformation
    if (
        type(transformation) is not TimelineSuccessorEnrichmentTransformation
        or transformation.writer_subject is not subject or transformation.address != address
        or transformation.successor_version is not write.successor_version
        or transformation.predecessor_output_occurrence_id != write.expected_predecessor_output_id
        or transformation.predecessor_version_commitment != write.expected_predecessor_version_commitment
        or transformation.changed_fields != ("expires", "variant_kind")
        or not any(existing is receipt for existing in finish.transformation_receipts)
    ):
        return None

    # Join the writer's exact successor slot to the finished occurrence.
    ended_rows = tuple(row for row in finish.produced_version_population.rows if row.address == address)
    if len(ended_rows) != 1:
        return None
    row, = ended_rows
    if (
        type(row.producer) is not BaseVersionProducer
        or row.initial_version is not transformation.predecessor_version
        or row.final_version is not transformation.successor_version
        or row.output_key.key_root != transformation.successor_output_occurrence_id
        or compiled.timelines.keys() != finish.timelines.keys()
        or timeline_identity_hash(_timeline_input_base_projection(base)) != inputs.base_root
    ):
        return None

    def touches_scope(locus: LegalAddress) -> bool:
        return locus.has_prefix(address) or address.has_prefix(locus)

    # Compare the entire relevant serving population with the applied prestate.
    # Any additional or changed ancestor/descendant could carry authored wording.
    prestate = {
        snapshot.address: snapshot.outputs for snapshot in batch.request.timeline_snapshots
        if touches_scope(snapshot.address)
    }
    for locus, timeline in compiled.timelines.items():
        if timeline is not finish.timelines[locus]:
            return None
        if not touches_scope(locus):
            continue
        outputs = prestate.pop(locus, ())
        if len(outputs) != 1 or outputs[0].output_role is not TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED:
            return None
        expected = row.final_version if locus == address else outputs[0].version
        if timeline.versions != (expected,):
            return None
    return write if not prestate else None


def materialize_compiled_pit_ex(
    compiled: TimelineCompilationResult,
    as_of: str,
    *,
    base: IRStatute | None = None,
    territory: str | None = None,
    query_type: Literal["governing", "in_force"] = "governing",
    label_norm: Callable[[str], str] | None = None,
    expires_as_of: str = "",
    migration_events: tuple[MigrationEvent, ...] = (),
    lineage_plan: MaterializationLineagePlan | None = None,
    timelines: Timelines | None = None,
) -> MaterializationResult:
    """PIT from an exact compile result.

    Always passes the compile-produced influence account, version index,
    and absence admission context. Wrappers that own both compile and PIT
    use this join so they cannot silently drop PIT-1. Default compile still
    carries no influence account. ``timelines`` may substitute a
    lineage-adjusted mapping; omitted uses ``compiled.timelines``.
    Not serving and not maintained-route activation.
    """
    if type(compiled) is not TimelineCompilationResult:
        raise TypeError(
            "materialize_compiled_pit_ex requires an exact TimelineCompilationResult"
        )
    if compiled.input_account is None:
        raise ValueError("materialize_compiled_pit_ex requires a compile input account")
    compile_work = compiled.input_account.base_statute_id
    if base is not None and compile_work != base.statute_id:
        raise ValueError("compile result and materialization base name different works")
    influence = compiled.required_effect_influence_account
    checked_composition = compiled.checked_history_composition
    ordinary_composition = compiled.ordinary_history_composition
    if checked_composition is not None:
        retained_influence_account = (
            checked_composition.retained_unresolved_influence_account
        )
        sibling_source_negative = checked_composition.sibling_source_negative
        if retained_influence_account is not None:
            if sibling_source_negative is not None:
                raise ValueError(
                    "TIMELINE_CHECKED_HISTORY_INFLUENCE_REFUSED: "
                    "zero-wave retained influence composition refuses nonempty waves"
                )
            expected_influences = retained_influence_account.influence_account.influences
            influence_mismatch_detail = (
                "required_effect_influence_account differs from the complete "
                "retained wave influence population"
            )
        else:
            expected_influences = checked_history_composition_influence_rows(
                checked_composition
            )
            if sibling_source_negative is None:
                influence_mismatch_detail = (
                    "required_effect_influence_account differs from the complete "
                    "retained wave influence population"
                )
            else:
                influence_mismatch_detail = (
                    "required_effect_influence_account differs from the complete "
                    "retained wave and sibling source-negative influence population"
                )
        if influence is None:
            raise ValueError(
                "TIMELINE_CHECKED_HISTORY_INFLUENCE_REFUSED: "
                "required_effect_influence_account is absent for a retained composition"
            )
        if (
            influence.affected_work_id != compile_work
            or influence.influences != expected_influences
            or influence.influence_count != len(expected_influences)
        ):
            raise ValueError(
                "TIMELINE_CHECKED_HISTORY_INFLUENCE_REFUSED: "
                + influence_mismatch_detail
            )
    elif ordinary_composition is not None:
        expected_influences = tuple(
            sorted(
                (
                    influence_row
                    for retained in ordinary_composition.retained_source_accounts
                    for influence_row in retained.account.influence_account.influences
                ),
                key=lambda row: row.history_input_terminal_root,
            )
        )
        if influence is None:
            raise ValueError(
                "TIMELINE_ORDINARY_HISTORY_INFLUENCE_REFUSED: "
                "required_effect_influence_account is absent for a retained "
                "ordinary composition"
            )
        if (
            influence.affected_work_id != compile_work
            or influence.influences != expected_influences
            or influence.influence_count != len(expected_influences)
        ):
            raise ValueError(
                "TIMELINE_ORDINARY_HISTORY_INFLUENCE_REFUSED: "
                "required_effect_influence_account differs from the complete "
                "retained ordinary source influence population"
            )
    else:
        expected_root = _retained_singular_checked_influence_root(compiled)
        if expected_root is not None and (
            influence is None or influence.influence_account_root != expected_root
        ):
            raise ValueError(
                "TIMELINE_CHECKED_HISTORY_INFLUENCE_REFUSED: "
                + (
                    "required_effect_influence_account is absent "
                    "for a retained checked-history input"
                    if influence is None
                    else "required_effect_influence_account differs from the "
                    "retained checked-history influence account"
                )
            )
    if influence is not None and influence.affected_work_id != compile_work:
        raise ValueError(
            "influence account and compile result name different affected works"
        )
    scope_end = None
    if (
        base is not None and timelines is None and territory is None and query_type == "governing"
        and label_norm is None and not expires_as_of and not migration_events and lineage_plan is None
    ):
        scope_end = _applied_base_child_scope_end(compiled, base, as_of)
    return _materialize_pit_ex_captured(
        compiled.timelines if timelines is None else timelines,
        as_of,
        base=base,
        territory=territory,
        query_type=query_type,
        label_norm=label_norm,
        expires_as_of=expires_as_of,
        migration_events=migration_events,
        lineage_plan=lineage_plan,
        admission_context=compiled.absence_admission_context,
        version_index_account=compiled.version_index_account,
        required_effect_influence_account=compiled.required_effect_influence_account,
        _standalone_scope_end=scope_end,
        _scope_end_compilation_issues=compiled.issues if scope_end is not None else (),
    )


class VerifiedTimelineCompilationRefusal(ValueError):
    """A required parent history failed its receiving relation."""

    def __init__(self, finding: TimelineParentCompositionRefusalFinding) -> None:
        self.finding = finding
        super().__init__(
            f"VERIFIED_TIMELINE_COMPILATION_REFUSED: {finding.path}: {finding.detail}"
        )


def _check_original_timeline_final_metadata(
    compiled: VerifiedTimelineCompilation,
    original: TimelineParentCompositionReceivingInput,
    *,
    placements: JsonValue | None = None,
) -> tuple[str, ...]:
    """Bind selector-read metadata omitted by historical frozen codecs.

    Producer custody and frozen consistency are admitted by the enclosing
    receiver. Placement coordinates then bind each actual serving occurrence
    to its own producer, including enriched copies. Enrichment may change
    expiry/variant fields, never the creator's full source or local sequence.
    """
    prepared = original.prepared_input_relation
    if prepared is None:
        return ("original_unavailable",)
    errors: set[str] = set()
    expected: dict[str, tuple[bytes, int] | TimelineCommittedContributionCandidateDerivation] = {}
    input_account_root = compiled.input_account.account_root
    original_contributions: dict[str, tuple[
        TimelineCommittedContributionCandidateDerivation,
        TimelineCommittedContributionPrimaryOutputDerivation,
    ]] = {}
    history = compiled.history_input
    if type(history) is TimelineParentCheckedCompositionRelation:
        # The enclosing query just received this exact complete parent from
        # separately held source/process originals. No filtered output table
        # nominates the committed-terminal denominator.
        for wave in history.composition.waves:
            for terminal in (*wave.account.member_terminals, *wave.account.account_residual_terminals):
                if type(terminal) is not TimelineCommittedVersionInput:
                    continue
                producer = derive_committed_contribution_version_producer(terminal)
                origin = derive_committed_contribution_write_origin(terminal, producer)
                candidate = derive_committed_contribution_candidate(terminal, producer, origin)
                primary = derive_committed_contribution_primary_output(
                    producer=producer.producer, candidate_derivation=candidate,
                    address=LegalAddress(path=terminal.resolved_target_path),
                )
                if producer.producer.producer_root in original_contributions:
                    errors.add("duplicate_original_contribution")
                original_contributions[producer.producer.producer_root] = (candidate, primary)
    observed_contributions: set[str] = set()

    def source_value(source: OperationSource | None) -> bytes:
        # Python JSON-value equality merges 1, 1.0 and True. The existing
        # canonical source encoding preserves the original scalar species.
        return canonical_json_bytes(None if source is None else _timeline_input_source_projection(source))

    def check_version(
        version: ProvisionVersion,
        metadata: tuple[bytes, int] | TimelineCommittedContributionCandidateDerivation,
        *,
        population: str,
    ) -> None:
        if isinstance(metadata, TimelineCommittedContributionCandidateDerivation):
            candidate = metadata.candidate
            if version.source is not None:
                errors.add(f"{population}_contribution_source")
            if type(version.operation_sequence) is not int or version.operation_sequence != candidate.operation_sequence:
                errors.add(f"{population}_contribution_sequence")
            origin = version.replay_origin
            if type(origin) is not CommittedContributionWriteOrigin:
                errors.add(f"{population}_contribution_origin")
            else:
                origin_carrier: CommittedContributionWriteOrigin = origin
                try:
                    # Reconstruct the existing tiny origin carrier to validate
                    # exact primitive species and derived root without mutating
                    # the submitted origin or copying any IR/source population.
                    actual_origin = dc_replace(origin_carrier)
                except (AttributeError, TypeError, ValueError):
                    errors.add(f"{population}_contribution_origin_shape")
                else:
                    if actual_origin != candidate.replay_origin or origin.origin_root != metadata.origin_root:
                        errors.add(f"{population}_contribution_origin")
            # Value/expiry enrichment stays at its existing witnessed event
            # owner. These are creator metadata omitted by old value codecs;
            # unknown enactment must never be filled from a nearby operation.
            if (type(version.content_hash) is not str
                or type(version.enacted) is not str or version.enacted != candidate.enacted):
                errors.add(f"{population}_contribution_facts")
            return
        source, sequence = metadata
        if type(version.operation_sequence) is not int or version.operation_sequence != sequence:
            errors.add(f"{population}_sequence")
        if version.source is not None and type(version.source) is not OperationSource:
            errors.add(f"{population}_source")
        elif source_value(version.source) != source:
            errors.add(f"{population}_source")

    for row in compiled.finish_bundle.produced_version_population.rows:
        producer = row.producer
        metadata: tuple[bytes, int] | TimelineCommittedContributionCandidateDerivation
        if type(producer) is BaseVersionProducer:
            metadata = (source_value(None), 0)
        elif type(producer) is OperationVersionProducer:
            ref = producer.input_occurrence_ref
            if (
                ref.input_account_root != input_account_root
                or ref.population_kind is not TimelineInputPopulationKind.OPERATION_ROW
                or not 0 <= ref.occurrence_coordinate < len(prepared.prepared_operations)
            ):
                errors.add("operation_original")
                continue
            operation = prepared.prepared_operations[ref.occurrence_coordinate]
            metadata = (source_value(operation.source), operation.sequence)
        elif type(producer) is TemporalEventVersionProducer:
            ref = producer.event_occurrence_ref
            if (
                ref.input_account_root != input_account_root
                or ref.population_kind is not TimelineInputPopulationKind.TEMPORAL_EVENT
                or not 0 <= ref.occurrence_coordinate < len(prepared.prepared_temporal_events)
            ):
                errors.add("event_original")
                continue
            event = prepared.prepared_temporal_events[ref.occurrence_coordinate]
            metadata = (source_value(event.source), 0)
        elif type(producer) is CommittedContributionVersionProducer:
            if producer.producer_root not in original_contributions:
                errors.add("contribution_original")
                continue
            candidate, primary = original_contributions[producer.producer_root]
            if producer.producer_root in observed_contributions:
                errors.add("duplicate_contribution_primary")
            observed_contributions.add(producer.producer_root)
            if (row.output_role is not TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY
                or row.output_subject != primary.output_subject or row.address != primary.address):
                errors.add("contribution_primary")
            if _provision_version_root(row.initial_version) != primary.output_key.final_version_root:
                errors.add("contribution_initial_value")
            check_version(row.initial_version, candidate, population="initial")
            metadata = candidate
        else:
            errors.add("unsupported_producer")
            continue
        key = row.output_key.key_root
        if key in expected:
            errors.add("duplicate_output")
        expected[key] = metadata
        check_version(row.final_version, metadata, population="final")

    if observed_contributions != set(original_contributions):
        errors.add("contribution_original_population")

    if placements is None:
        placements = _decode_timeline_canonical_preimage(
            compiled.frozen_output_product.placement_relation_projection
        )
    if not isinstance(placements, dict) or "placements" not in placements or not isinstance(placements["placements"], list):
        return tuple(sorted((*errors, "placement_shape")))
    timelines = {
        canonical_json_bytes(_timeline_input_address_projection(address)): timeline
        for address, timeline in compiled.timelines.items()
    }
    observed: set[tuple[bytes, int]] = set()
    for placement in placements["placements"]:
        if not isinstance(placement, dict) or not {"output_occurrence_id", "coordinate", "address"}.issubset(placement):
            errors.add("placement_shape")
            continue
        key = placement["output_occurrence_id"]
        coordinate = placement["coordinate"]
        address = placement["address"]
        if type(key) is not str or type(coordinate) is not int or not isinstance(address, dict):
            errors.add("placement_shape")
            continue
        address_key = canonical_json_bytes(address)
        if address_key not in timelines or key not in expected or not 0 <= coordinate < len(timelines[address_key].versions):
            errors.add("placement_join")
            continue
        occurrence = (address_key, coordinate)
        if occurrence in observed:
            errors.add("duplicate_placement")
        observed.add(occurrence)
        check_version(timelines[address_key].versions[coordinate], expected[key], population="serving")
    if len(observed) != len(expected) or len(observed) != sum(len(timeline.versions) for timeline in compiled.timelines.values()):
        errors.add("serving_population")
    return tuple(sorted(errors))


def _require_original_timeline_execution(
    compiled: VerifiedTimelineCompilation,
    original: TimelineParentCompositionReceivingInput,
    *,
    base: IRStatute,
    label_norm: Callable[[str], str] | None,
) -> None:
    """Recompute original occurrence, own-output and supported prestate joins."""
    prepared = original.prepared_input_relation
    if prepared is None:
        raise ValueError("execution receiving requires separately held original inputs")

    def refuse(path: str, detail: str) -> Never:
        raise VerifiedTimelineCompilationRefusal(
            TimelineParentCompositionRefusalFinding(
                code=TimelineParentCompositionRefusalCode.OUTPUT_BINDING,
                path=path,
                detail=detail,
            )
        )

    history = compiled.execution_account

    def require_index_population(
        refs: tuple[TimelineInputOccurrenceRef, ...],
        *,
        expected_count: int,
        kind: TimelineInputPopulationKind,
    ) -> None:
        if (
            len(refs) != expected_count
            or {ref.occurrence_coordinate for ref in refs} != set(range(expected_count))
            or any(
                ref.input_account_root != compiled.input_account.account_root or ref.population_kind is not kind
                for ref in refs
            )
        ):
            refuse(f"version_index.{kind.value}", "index does not conserve the original input occurrence population")

    require_index_population(
        tuple(row.occurrence_ref for row in history.operation_executions),
        expected_count=len(prepared.prepared_operations),
        kind=TimelineInputPopulationKind.OPERATION_ROW,
    )
    require_index_population(
        tuple(row.occurrence_ref for row in history.event_executions),
        expected_count=len(prepared.prepared_temporal_events),
        kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
    )
    for outcome in history.event_executions:
        coordinate = outcome.occurrence_ref.occurrence_coordinate
        event = prepared.prepared_temporal_events[coordinate]
        plan = outcome.plan_occurrence
        if plan is not None and type(plan) is not TimelinePlanEvent:
            refuse("execution.event_plan", "event outcome lost its exact consumed event plan")
        authority = _temporal_event_authority_binding(
            event, prepared.prepared_operations, event_occurrence_coordinate=coordinate
        )
        excluded = not source_matches_overlay_context(authority.authority_source, prepared.authority_context)
        if plan is not None and (
            plan.event_id != event.event_id
            or plan.kind != event.kind
            or plan.effective != event.effective
            or plan.expires != event.expires
            or plan.source_statute != (event.source.statute_id if event.source else "")
            or plan.binding_mode != (event.binding_mode.value if event.binding_mode is not None else "")
            or plan.authority_context != branch_context_from_source(event.source)
            or plan.excluded_authority_context != excluded
        ):
            refuse("execution.event_original", "event plan/exclusion differs from its exact original authority source")
        expected = (
            TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED
            if excluded
            else TimelineVersionExecutionDisposition.SKIPPED_NOT_REQUIRED
        )
        if outcome.disposition is not expected:
            refuse("execution.event_outcome", "event outcome contradicts its original authority context")
    for outcome in history.operation_executions:
        operation = prepared.prepared_operations[outcome.occurrence_ref.occurrence_coordinate]
        excluded = not operation_matches_overlay_context(operation, prepared.authority_context)
        if (outcome.disposition is TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED) != excluded:
            refuse("execution.operation_outcome", "operation outcome contradicts its original authority context")
    event_applications = {}
    for application in compiled.finish_bundle.standalone_event_applications:
        ref = application.planning_outcome.request.subject.event_producer.event_occurrence_ref
        if ref in event_applications:
            refuse("execution.event_application", "one event occurrence has multiple actual returned applications")
        event_applications[ref] = application
    for outcome in compiled.execution_account.event_executions:
        if outcome.event_application is not event_applications.pop(outcome.occurrence_ref, None):
            refuse("execution.event_application", "event outcome changed the actual finish-owned application")
    if event_applications:
        refuse("execution.event_application", "execution history omitted a returned event application")
    # A raw issue tuple is a diagnostic population, not the modern serving
    # predicate.  The receiver therefore joins every event to its exact
    # original occurrence, consumed plan, returned application, and typed
    # output producer before a selected consumer can use the finished map.
    # Missing application or output joins remain a receiving refusal; an empty
    # diagnostic tuple is never treated as a proof of completeness.
    event_rows_by_coordinate: dict[int, list[TimelineProducedVersionRow]] = {}
    event_joins_by_coordinate: dict[int, TimelineVersionProductionJoin] = {}
    for join in compiled.finish_bundle.join_populations.production_joins:
        producer = join.producer
        if type(producer) is not TemporalEventVersionProducer:
            continue
        coordinate = producer.event_occurrence_ref.occurrence_coordinate
        if coordinate in event_joins_by_coordinate:
            refuse(
                "finish.event_producers",
                "one temporal-event occurrence has multiple finished producer joins",
            )
        if not 0 <= coordinate < len(prepared.prepared_temporal_events):
            refuse(
                "finish.event_producers",
                "finished temporal-event producer is outside the original population",
            )
        expected_ref = TimelineInputOccurrenceRef(
            input_account_root=compiled.input_account.account_root,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            occurrence_coordinate=coordinate,
        )
        event = prepared.prepared_temporal_events[coordinate]
        if (
            producer.event_occurrence_ref != expected_ref
            or producer.event_occurrence_root
            != timeline_temporal_event_occurrence_root(event)
            or join.input_occurrence_root != producer.event_occurrence_root
            or join.terminal_receipt_root != producer.event_occurrence_root
        ):
            refuse(
                "finish.event_producers",
                "finished temporal-event producer does not bind its original occurrence",
            )
        event_joins_by_coordinate[coordinate] = join
    if set(event_joins_by_coordinate) != set(range(len(prepared.prepared_temporal_events))):
        refuse(
            "finish.event_producers",
            "finished temporal-event producer population does not conserve every original event",
        )
    for row in compiled.finish_bundle.produced_version_population.rows:
        producer = row.producer
        if type(producer) is not TemporalEventVersionProducer:
            continue
        coordinate = producer.event_occurrence_ref.occurrence_coordinate
        if not 0 <= coordinate < len(prepared.prepared_temporal_events):
            refuse(
                "finish.event_outputs",
                "temporal-event output is outside the original population",
            )
        if (
            type(row.output_role) is not TimelineProducedVersionOutputRole
            or row.output_role is not TimelineProducedVersionOutputRole.TEMPORAL_EVENT_OUTPUT
        ):
            refuse(
                "finish.event_outputs",
                "temporal-event producer emitted a non-temporal output role",
            )
        event_rows_by_coordinate.setdefault(coordinate, []).append(row)
    for coordinate, rows in event_rows_by_coordinate.items():
        join = event_joins_by_coordinate.get(coordinate)
        if join is None:
            refuse(
                "finish.event_outputs",
                "temporal-event output has no finished producer join",
            )
        if join.output_count != len(rows) or any(
            row.producer != join.producer for row in rows
        ):
            refuse(
                "finish.event_outputs",
                "temporal-event output rows do not join their producer",
            )
        observed_rows = tuple(
            sorted((row.row_identity, row.row_root) for row in rows)
        )
        joined_rows = tuple(
            sorted(zip(join.produced_row_identities, join.produced_row_roots, strict=True))
        )
        if observed_rows != joined_rows:
            refuse(
                "finish.event_outputs",
                "temporal-event producer join lost its exact output rows",
            )

    population: StandaloneEventPlanningInputPopulation | None = None
    event_population: TimelineHistoryEventOccurrencePopulation | None = None
    authority_population: StandaloneEventAuthoritySelectionPopulation | None = None
    expected_authority_selections: tuple[StandaloneEventAuthoritySelection, ...] | None = None
    if compiled.finish_bundle.standalone_event_applications:
        first_application = compiled.finish_bundle.standalone_event_applications[0]
        population = first_application.planning_outcome.request.input_population
        event_population = population.temporal_event_population
        authority_population = population.authority_selection_population
        expected_authority_selections = tuple(
            _temporal_event_authority_binding(
                event,
                prepared.prepared_operations,
                event_occurrence_coordinate=coordinate,
            )
            for coordinate, event in enumerate(prepared.prepared_temporal_events)
        )
        if (
            population.base_statute_id != base.statute_id
            or len(population.operations) != len(prepared.prepared_operations)
            or any(
                actual is not expected
                for actual, expected in zip(
                    population.operations,
                    prepared.prepared_operations,
                    strict=True,
                )
            )
            or event_population.input_account_root != compiled.input_account.account_root
            or event_population.complete_history_input_root
            != compiled.complete_history_input_account.account_root
            or authority_population.complete_history_input_account
            is not compiled.complete_history_input_account
            or len(event_population.events) != len(prepared.prepared_temporal_events)
            or any(
                actual is not expected
                for actual, expected in zip(
                    event_population.events,
                    prepared.prepared_temporal_events,
                    strict=True,
                )
            )
            or authority_population.selections != expected_authority_selections
        ):
            refuse(
                "execution.event_application_input",
                "standalone-event application changed its exact original input population",
            )

    for outcome in history.event_executions:
        coordinate = outcome.occurrence_ref.occurrence_coordinate
        event = prepared.prepared_temporal_events[coordinate]
        plan = outcome.plan_occurrence
        if type(plan) is not TimelinePlanEvent:
            refuse(
                "execution.event_plan",
                "event outcome has no exact consumed event plan",
            )
        standalone = plan.standalone and not plan.excluded_authority_context
        application = outcome.event_application
        event_rows = event_rows_by_coordinate.get(coordinate)
        rows = () if event_rows is None else tuple(event_rows)
        join = event_joins_by_coordinate.get(coordinate)
        if not standalone:
            if application is not None or rows or (join is not None and join.output_count):
                refuse(
                    "execution.event_application",
                    "non-standalone or excluded event carries a serving application/output",
                )
            continue
        if application is None or type(application) is not StandaloneEventPlanApplied:
            refuse(
                "execution.event_application",
                "standalone event lacks its exact returned application",
            )
        if (
            population is None
            or event_population is None
            or authority_population is None
            or expected_authority_selections is None
        ):
            refuse(
                "execution.event_application_input",
                "standalone event application population is unavailable",
            )
        request = application.planning_outcome.request
        expected_ref = TimelineInputOccurrenceRef(
            input_account_root=compiled.input_account.account_root,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            occurrence_coordinate=coordinate,
        )
        subject = request.subject
        authority = expected_authority_selections[coordinate]
        if (
            request.input_population is not population
            or subject.event is not event
            or subject.event_producer.event_occurrence_ref != expected_ref
            or subject.event_producer.event_occurrence_root
            != timeline_temporal_event_occurrence_root(event)
            or subject.target_statute != base.statute_id
            or subject.authority_source != authority.authority_source
            or subject.branch_context != branch_context_from_source(authority.authority_source)
            or subject.planning_policy_id != STANDALONE_EVENT_PLANNING_POLICY_ID
        ):
            refuse(
                "execution.event_application_subject",
                "standalone application subject changed its original event or authority binding",
            )
        selected_coordinate = authority.selected_operation_occurrence_coordinate
        if selected_coordinate is None:
            if type(subject) is not StandaloneEventOperationlessWriterSubject:
                refuse(
                    "execution.event_application_subject",
                    "operationless event application changed its writer subject variant",
                )
        else:
            if type(subject) is not StandaloneEventSelectedOperationWriterSubject:
                refuse(
                    "execution.event_application_subject",
                    "selected-operation event application changed its writer subject variant",
                )
            if selected_coordinate >= len(prepared.prepared_operations):
                refuse(
                    "execution.event_application_subject",
                    "selected event operation is outside the original operation population",
                )
            selected_operation = prepared.prepared_operations[selected_coordinate]
            identity_row = population.operation_identity_population.row_at(selected_coordinate)
            operation_ref = TimelineInputOccurrenceRef(
                input_account_root=compiled.input_account.account_root,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=selected_coordinate,
            )
            operation_occurrence_root = identity_row.producer_identity.producer_occurrence_root
            if (
                subject.selected_operation is not selected_operation
                or subject.selected_operation_producer.input_occurrence_ref != operation_ref
                or subject.selected_operation_producer.operation_occurrence_root
                != operation_occurrence_root
                or subject.selected_operation_producer.candidate_occurrence_root
                != timeline_identity_hash(
                    {
                        "schema": "timeline.operation_candidate_occurrence.internal.v2",
                        "operation_occurrence_root": operation_occurrence_root,
                    }
                )
                or subject.selected_operation_producer.execution_terminal_receipt_root
                != timeline_identity_hash(
                    {
                        "schema": "timeline.operation_terminal.internal.v2",
                        "operation_occurrence_root": operation_occurrence_root,
                    }
                )
            ):
                refuse(
                    "execution.event_application_subject",
                    "selected event operation changed its exact producer binding",
                )
        outcome_value = application.planning_outcome
        if type(outcome_value) is StandaloneEventWriteBatch:
            if join is None or len(rows) != len(outcome_value.writes):
                refuse(
                    "execution.event_application_output",
                    "standalone write batch lacks one joined output row per write",
                )
            expected_rows = tuple(
                sorted(
                    (
                        canonical_json_bytes(_timeline_input_address_projection(write.address)),
                        _provision_version_root(write.successor_version),
                    )
                    for write in outcome_value.writes
                )
            )
            actual_rows = tuple(
                sorted(
                    (
                        canonical_json_bytes(_timeline_input_address_projection(row.address)),
                        _provision_version_root(row.initial_version),
                    )
                    for row in rows
                )
            )
            if join.output_count != len(outcome_value.writes) or actual_rows != expected_rows:
                refuse(
                    "execution.event_application_output",
                    "standalone write batch differs from its finished temporal-event rows",
                )
        elif type(outcome_value) in {
            StandaloneEventNoWrite,
            StandaloneEventWithheld,
            StandaloneEventUnavailable,
        }:
            if rows or (join is not None and join.output_count):
                refuse(
                    "execution.event_application_output",
                    "typed no-write event outcome has finished output rows",
                )
        elif type(outcome_value) is StandaloneEventContradicted:
            refuse(
                "execution.event_application_output",
                "contradicted event application cannot qualify a serving history",
            )
        else:
            refuse(
                "execution.event_application_output",
                "event application has an unsupported typed outcome",
            )
    operation_outputs = {
        join.producer.input_occurrence_ref.occurrence_coordinate: join
        for join in compiled.finish_bundle.join_populations.production_joins
        if type(join.producer) is OperationVersionProducer
    }
    if set(operation_outputs) != set(range(len(prepared.prepared_operations))):
        refuse("finish.operation_producers", "finished operation population differs from the original invocation")
    primary_outputs: dict[TimelineInputOccurrenceRef, TimelineProducedVersionRow] = {}
    for row in compiled.finish_bundle.produced_version_population.rows:
        producer = row.producer
        if (
            type(producer) is OperationVersionProducer
            and row.output_role is TimelineProducedVersionOutputRole.OPERATION_PRIMARY
        ):
            ref = producer.input_occurrence_ref
            if ref in primary_outputs:
                refuse("finish.operation_primary", "one operation occurrence has multiple primary outputs")
            primary_outputs[ref] = row
    for execution in history.operation_executions:
        ref = execution.occurrence_ref
        joined = operation_outputs[ref.occurrence_coordinate]
        producer = joined.producer
        if type(producer) is not OperationVersionProducer or producer.input_occurrence_ref != ref:
            refuse("version_index.operation_ref", "index occurrence differs from the finished producer occurrence")
        if execution.disposition is TimelineVersionExecutionDisposition.EXECUTED:
            if joined.output_count == 0:
                refuse("version_index.execution", "index claims execution for a zero-output producer")
            if ref not in primary_outputs:
                refuse("version_index.execution", "executed operation has no own finished primary output")
            primary = primary_outputs[ref]
            if (
                primary.producer.producer_root != producer.producer_root
                or primary.address != execution.write_address
                or len(execution.deltas) != 1
                or execution.deltas[0].address != primary.address
            ):
                refuse("version_index.execution", "execution does not join its own producer's primary output")
            landed = execution.deltas[0].version
            # Finished primary caches are losslessly projected into independently
            # verified content roots. Bind the consumer's raw lookup field to
            # that exact digest before any equality or hash can use it.
            if type(landed.content_hash) is not str or landed.content_hash != primary.initial_version.content_hash:
                refuse(
                    "execution.snapshot_key",
                    "landed recorded content digest differs from its verified primary",
                )
            original_operation = prepared.prepared_operations[ref.occurrence_coordinate]
            for owned_version in (landed, primary.initial_version):
                if (
                    type(owned_version.source) is not type(original_operation.source)
                    or owned_version.source != original_operation.source
                    or owned_version.operation_sequence != original_operation.sequence
                ):
                    refuse(
                        "execution.original_metadata",
                        "primary source/sequence differs from its exact original operation",
                    )
                origin = owned_version.replay_origin
                if type(origin) is not ProvisionWriteOrigin:
                    refuse("execution.original_origin", "primary lost its operation write origin")
                ProvisionWriteOrigin.__post_init__(origin)
                if (
                    origin.op_id != original_operation.op_id
                    or origin.compile_context_root() != compiled.absence_admission_context.compile_context_root
                    or origin.accepted_operation_root() != compiled.absence_admission_context.accepted_operation_root
                    or origin._seal is None
                    or closed_legal_operation_projection(
                        build_legal_operation_without_scope_confidence(origin._seal.operation)
                    )
                    != closed_legal_operation_projection(
                        build_legal_operation_without_scope_confidence(original_operation)
                    )
                ):
                    refuse(
                        "execution.original_origin",
                        "primary op_id or compile seal differs from its exact original operation",
                    )
            # The finish already checks this row's admitted enrichment chain.
            # Join the execution to its own initial value, preserving its typed
            # snapshot ownership rather than classifying the final copy again.
            if landed is not primary.initial_version and (
                _provision_version_root(landed) != _provision_version_root(primary.initial_version)
            ):
                refuse("version_index.execution", "execution delta differs from its own producer's primary value")
        elif joined.output_count and not (
            execution.disposition is TimelineVersionExecutionDisposition.SKIPPED_RENUMBER_FAMILY
            and prepared.prepared_operations[ref.occurrence_coordinate].action is StructuralAction.RENUMBER
        ):
            refuse("version_index.execution", "index dropped an executed operation with finished outputs")
    from lawvm.core.timeline_occurrence import check_original_append_only_timeline_prestates

    prestate_disagreements = check_original_append_only_timeline_prestates(
        compiled.execution_account,
        compiled.finish_bundle,
        prepared,
        base=base,
        label_norm=label_norm,
    )
    # None retains the established broader run-local/unqualified prestate
    # contract. Receiving checked contribution custody does not promote it
    # into an independently proved original append-only prestate relation.
    if prestate_disagreements:
        refuse("execution.immediate_prestate", ", ".join(prestate_disagreements))

def _original_timeline_raw_query_population(
    compiled: VerifiedTimelineCompilation,
    original: TimelineParentCompositionReceivingInput,
    *,
    placements: JsonValue,
    base: IRStatute,
    as_of: str,
    territory: str | None,
    query_type: Literal["governing", "in_force"],
    expires_as_of: str,
    label_norm: Callable[[str], str] | None,
    presentation_context_root: str | None,
) -> _RawQueryPopulation:
    """Borrow the admitted primitive/typed join once inside this exact boundary.

    Nothing in this context is a caller-provided permit or retained population.
    Original receiving, execution, frozen primitives and full metadata have
    already been independently checked by the enclosing entry.
    """
    from lawvm.core.timeline_results import TimelineInfluenceQuery, TimelineInfluenceQueryType
    from lawvm.core.timeline_selection import (
        TimelineRawProducerTerminal, TimelineRawQueryRequest, _RawQueryCandidate,
        _RawQueryLocus, _RawQueryPopulation, _raw_address, _raw_candidate_metadata_root,
        _raw_digest,
    )

    prepared = original.prepared_input_relation
    if prepared is None:
        raise ValueError("raw query requires its original prepared input")
    request = TimelineRawQueryRequest(
        query=TimelineInfluenceQuery(affected_work_id=base.statute_id, instant=as_of,
            query_type=TimelineInfluenceQueryType(query_type), requested_path=None),
        territory=territory, expires_as_of=expires_as_of,
        compiler_branch=prepared.authority_context,
        normalization_policy_id=prepared.label_normalization_policy_id,
        presentation_context_root=presentation_context_root,
    )
    # Inspect original labels BEFORE the compiler's normalization, including
    # future operations and destinations. Idempotence on a normalized map says
    # nothing about the original family.
    normalization_labels: list[str] = []
    nodes = [base.body, *(operation.payload for operation in prepared.prepared_operations if operation.payload is not None)]
    while nodes:
        node = nodes.pop()
        if node.label is not None:
            normalization_labels.append(node.label)
        nodes.extend(node.children)
    for operation in prepared.prepared_operations:
        for address in (operation.target, operation.destination, operation.anchor, operation.move_destination):
            if address is not None:
                normalization_labels.extend(label for _, label in address.path)

    if not isinstance(placements, dict) or not isinstance(placements.get("placements"), list):
        raise ValueError("admitted raw placement relation is unavailable")
    outputs = {row.output_key.key_root: row for row in compiled.finish_bundle.produced_version_population.rows}
    occurrence_at: dict[tuple[bytes, int], str] = {}
    for placement in placements["placements"]:
        if not isinstance(placement, dict):
            raise TypeError("admitted placement must be an object")
        address, coordinate, key = placement["address"], placement["coordinate"], placement["output_occurrence_id"]
        if type(coordinate) is not int or type(key) is not str:
            raise TypeError("admitted placement coordinate/key must be exact")
        occurrence_at[(canonical_json_bytes(address), coordinate)] = key
    loci: list[_RawQueryLocus] = []
    metadata_rows: list[JsonValue] = []
    for address, timeline in sorted(compiled.timelines.items(), key=lambda item: canonical_json_bytes(_raw_address(item[0]))):
        address_value = _raw_address(address)
        address_key = canonical_json_bytes(address_value)
        candidates: list[_RawQueryCandidate] = []
        metadata: list[JsonValue] = []
        for coordinate, version in enumerate(timeline.versions):
            key = occurrence_at[(address_key, coordinate)]
            output = outputs[key]
            full_metadata = _raw_candidate_metadata_root(version)
            metadata.append(full_metadata)
            candidates.append(_RawQueryCandidate(
                output_occurrence_id=key, version=version,
                state_key=canonical_json_bytes({"frozen_version": output.output_key.final_version_root,
                                                "metadata": full_metadata}),
                output_role=output.output_role.value,
                enrichment_chain_root=output.enrichment_chain_root,
            ))
        metadata_rows.append({"address": address_value, "versions": metadata})
        loci.append(_RawQueryLocus(address=address, candidates=tuple(candidates)))
    return _RawQueryPopulation(
        request=request, input_root=compiled.input_account.account_root,
        output_root=compiled.frozen_output_product.root_inventory.output_account.baseline_root,
        serving_root=compiled.frozen_output_product.root_inventory.value_map.baseline_root,
        metadata_root=_raw_digest(metadata_rows), loci=tuple(loci),
        producer_terminals=tuple(TimelineRawProducerTerminal(
            producer_root=join.producer.producer_root,
            terminal_root=join.terminal_receipt_root,
            output_count=join.output_count,
        ) for join in compiled.finish_bundle.join_populations.production_joins),
        influences=compiled.required_effect_influence_account,
        normalization_labels=tuple(normalization_labels), label_norm=label_norm,
        transformation_count=len(compiled.finish_bundle.transformation_receipts),
    )


def _admit_verified_parent_subject(
    compiled: VerifiedTimelineCompilation,
    original: TimelineParentCompositionReceivingInput,
    *,
    base: IRStatute,
    label_norm: Callable[[str], str] | None = None,
) -> VerifiedParentReceivingSubject:
    """Check custody from the original invocation through the complete frozen finish.

    This profile excludes migration/lineage. Admission neither observes a raw
    query nor selects a legal state, and does not qualify the source origin.
    """
    if type(compiled) is not VerifiedTimelineCompilation:
        raise TypeError("verified parent query requires its exact owned compilation")
    if type(original) is not TimelineParentCompositionReceivingInput:
        raise TypeError("verified parent query requires separately retained original custody")

    def refuse(path: str, detail: str) -> Never:
        raise VerifiedTimelineCompilationRefusal(
            TimelineParentCompositionRefusalFinding(
                code=TimelineParentCompositionRefusalCode.OUTPUT_BINDING,
                path=path,
                detail=detail,
            )
        )

    history = compiled.history_input
    ordinary = history.relation if type(history) is OrdinaryCompositionCompileInput else None
    checked = history if type(history) is TimelineParentCheckedCompositionRelation else None
    if ordinary is None and checked is None:
        refuse("history_input", "this receiving profile requires complete ordinary or checked parent history")
    if checked is not None:
        try:
            TimelineParentCheckedCompositionRelation.__post_init__(checked)
        except AttributeError as exc:
            raise TypeError("verified checked parent history has missing composition fields") from exc
    prepared = original.prepared_input_relation
    if prepared is None:
        refuse("original.prepared_input_relation", "original compiler population is unavailable")
    if original.base is not base:
        refuse(
            "original.base",
            "the receiving input names a different full IRStatute than the actual receiving call",
        )
    if prepared.prepared_migrations:
        refuse("original.prepared_migrations", "migration placement is outside this raw parent query profile")
    parent = compiled.parent_output_binding
    if parent is None or parent.parent_agreement.parent_receiving_input is not original:
        refuse("parent_output_binding", "compilation does not belong to this separately retained invocation")
    # Recompute internal joins at the receiving cut; a caller-created agreement
    # or an empty violation tuple is not the result of these checks.
    VerifiedTimelineCompilation.__post_init__(compiled)
    TimelineAbsenceAdmissionContext.__post_init__(compiled.absence_admission_context)
    compiled.finish_bundle.require_frozen_consistency()
    verification = verify_timeline_frozen_output(compiled.frozen_output_product)
    if type(verification) is not TimelineOutputVerificationAgreement:
        refuse("frozen_output_product", "independent frozen verification rejected this product")
    if verification != compiled.output_verification:
        refuse("output_verification", "retained verification differs from recomputation")
    compiled.finish_bundle.require_frozen_population_consistency()
    actual_input = _build_timeline_compilation_input_account(
        base,
        prepared.prepared_operations,
        base_date=prepared.base_date,
        base_enacted_date=prepared.base_enacted_date,
        label_norm=label_norm,
        label_normalization_policy_id=prepared.label_normalization_policy_id,
        temporal_events=prepared.prepared_temporal_events,
        authority_context=prepared.authority_context,
        authorizations=prepared.authorizations,
        migration_events=prepared.prepared_migrations,
    )
    if actual_input != compiled.input_account:
        refuse("input_account", "owned input differs from the original compiler invocation")
    from lawvm.core.timeline_results import _commit_operation

    execution_history = compiled.execution_account
    if (
        tuple(_commit_operation(operation) for operation in execution_history.original_operations)
        != tuple(_commit_operation(operation) for operation in prepared.prepared_operations)
        or tuple(_timeline_input_temporal_event_projection(event) for event in execution_history.original_temporal_events)
        != tuple(_timeline_input_temporal_event_projection(event) for event in prepared.prepared_temporal_events)
    ):
        refuse("execution.original_population", "execution history changed its independently received original occurrences")
    if type(history) is OrdinaryCompositionCompileInput:
        custody = timeline_ordinary_history_original_custody_from_receiving(original)
        if history.original_custody != custody:
            refuse("original_custody", "ordinary history changed separately retained process custody")
        complete = _timeline_complete_history_input_account_from_legacy(
            compiled.input_account,
            ordered_temporal_event_root=_ordered_temporal_event_population_root(prepared.prepared_temporal_events),
        )
        if complete != compiled.complete_history_input_account:
            refuse("complete_history_input_account", "complete history differs from the original population")
    received = check_timeline_parent_composition_receiving(
        original,
        actual_base=base,
        actual_input_account=compiled.input_account,
        actual_operations=prepared.prepared_operations,
        actual_temporal_events=prepared.prepared_temporal_events,
        actual_migration_events=prepared.prepared_migrations,
        actual_authority_context=prepared.authority_context,
        actual_authorizations=prepared.authorizations,
        actual_base_date=prepared.base_date,
        actual_base_enacted_date=prepared.base_enacted_date,
        actual_label_normalization_policy_id=prepared.label_normalization_policy_id,
        actual_ordinary_history_composition=None if ordinary is None else ordinary.composition,
        actual_ordinary_history_expected_population=None if ordinary is None else ordinary.expected_population,
        actual_checked_history_composition=None if checked is None else checked.composition,
        actual_checked_history_expected_population=None if checked is None else checked.expected_population,
    )
    if type(received) is not TimelineParentCompositionAgreement:
        refuse("parent_receiving", "owning parent checker rejected the original-to-history relation")
    if type(history) is OrdinaryCompositionCompileInput:
        ordinary = history.relation
        if type(received.history) is not TimelineParentOrdinaryCompositionRelation:
            refuse("parent_receiving.history", "owning checker changed the admitted ordinary history mode")
        projection = timeline_ordinary_history_composition_output_projection(
            ordinary.composition,
            expected_population=ordinary.expected_population,
            original_custody=history.original_custody,
        )
        binding = bind_ordinary_history_composition_to_frozen_output(
            composition_expectation=canonical_json_bytes(projection),
            expected_composition_root=ordinary.composition.composition_root,
            expected_original_custody_root=history.original_custody.custody_root,
            product=compiled.frozen_output_product,
            output_verification=verification,
        )
        if type(binding) is not TimelineOrdinaryHistoryOutputBindingAgreement:
            refuse("history_binding", "ordinary original-to-product binding rejected this finish")
        output_composition = TimelineParentOrdinaryOutputComposition(relation=received.history, output_binding=binding)
    else:
        if checked is None or type(received.history) is not TimelineParentCheckedCompositionRelation:
            refuse("parent_receiving.history", "owning checker changed the admitted checked history mode")
        if (received.history.composition is not checked.composition
            or received.history.expected_population is not checked.expected_population):
            refuse("parent_receiving.history", "owning checker changed the exact checked original subject")
        complete = TimelineCompleteHistoryInputAccount.from_legacy_with_checked_contribution_population(
            compiled.input_account,
            ordered_temporal_event_root=_ordered_temporal_event_population_root(prepared.prepared_temporal_events),
            contribution_occurrence_roots=tuple(root for wave in checked.composition.waves for root in wave.account.contribution_occurrence_roots),
        )
        if complete != compiled.complete_history_input_account:
            refuse("complete_history_input_account", "complete checked history differs from the original contribution population")
        projection = _project_received_timeline_checked_history_composition(
            checked.composition, expected_population=checked.expected_population,
        )
        checked_binding = bind_checked_history_input_to_frozen_output(
            expectation=None, composition_expectation=canonical_json_bytes(projection),
            expected_composition_root=checked.composition.composition_root,
            product=compiled.frozen_output_product, output_verification=verification,
        )
        if type(checked_binding) is not TimelineCheckedHistoryOutputBindingAgreement:
            refuse("history_binding", "checked original-to-product binding rejected this finish")
        output_composition = TimelineParentCheckedOutputComposition(relation=received.history, output_binding=checked_binding)
    rebound = bind_timeline_parent_composition_to_frozen_output(
        parent_agreement=received,
        input_account=compiled.input_account,
        finished_product=compiled.frozen_output_product,
        submitted_product=parent.bound_product,
        output_verification=verification,
        output_composition=output_composition,
        finish_bundle=compiled.finish_bundle,
        returned_timelines=compiled.timelines,
    )
    if type(rebound) is not TimelineParentCompositionOutputBindingAgreement:
        refuse("parent_output_binding", "owning original-to-finish binder rejected this result")
    _require_original_timeline_execution(compiled, original, base=base, label_norm=label_norm)
    placements = _decode_timeline_canonical_preimage(compiled.frozen_output_product.placement_relation_projection)
    metadata_disagreements = _check_original_timeline_final_metadata(compiled, original, placements=placements)
    if metadata_disagreements:
        refuse("selection.original_metadata", ", ".join(metadata_disagreements))
    return VerifiedParentReceivingSubject(
        compiled=compiled,
        original=original,
        base=base,
        serving_timelines=compiled.timelines,
    )


def materialize_verified_parent_pit_ex(
    compiled: VerifiedTimelineCompilation,
    original: TimelineParentCompositionReceivingInput,
    as_of: str,
    *,
    base: IRStatute,
    territory: str | None = None,
    query_type: Literal["governing", "in_force"] = "governing",
    label_norm: Callable[[str], str] | None = None,
    expires_as_of: str = "",
    presentation_context_root: str | None = None,
) -> MaterializationResult:
    """Query one original-bound parent finish through compatibility PIT."""
    receiving_subject = _admit_verified_parent_subject(
        compiled, original, base=base, label_norm=label_norm,
    )
    placements = _decode_timeline_canonical_preimage(compiled.frozen_output_product.placement_relation_projection)
    from lawvm.core.timeline_selection import (
        TimelineRawQueryRejection, _propose_timeline_raw_query, _check_timeline_raw_query,
    )

    population = _original_timeline_raw_query_population(
        compiled, original, placements=placements, base=base, as_of=as_of,
        territory=territory, query_type=query_type, expires_as_of=expires_as_of,
        label_norm=label_norm, presentation_context_root=presentation_context_root,
    )
    proposed = _propose_timeline_raw_query(population)
    disagreements = _check_timeline_raw_query(population, proposed)
    evidence = (TimelineRawQueryRejection(
        candidate=proposed, request=population.request,
        original_locus_count=len(population.loci),
        original_candidate_count=sum(len(row.candidates) for row in population.loci),
        disagreements=disagreements,
    ) if disagreements else proposed)
    materialized = _materialize_pit_ex_captured(
        dict(receiving_subject.serving_timelines),
        as_of,
        base=base,
        territory=territory,
        query_type=query_type,
        label_norm=label_norm,
        expires_as_of=expires_as_of,
        admission_context=compiled.absence_admission_context,
        version_deltas=tuple(
            delta
            for outcome in (*compiled.execution_account.operation_executions, *compiled.execution_account.event_executions)
            for delta in outcome.deltas
        ),
        required_effect_influence_account=compiled.required_effect_influence_account,
        _raw_query_observation=evidence,
        _receiving_subject=receiving_subject,
    )
    return materialized


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCheckedHistoryCompositionCompileFooting:
    """Exact compiler inputs retained when checked-history composition refuses."""

    input_account: TimelineCompilationInputAccount
    base: IRStatute
    operations: tuple[LegalOperation, ...]
    temporal_events: tuple[TemporalEvent, ...]
    migration_events: tuple[MigrationEvent, ...]
    authority_context: BranchContext
    authorizations: tuple[ExecutionAuthorization, ...]
    base_date: str
    base_enacted_date: str
    label_norm: Callable[[str], str] | None
    label_normalization_policy_id: str | None

    def __post_init__(self) -> None:
        if type(self.input_account) is not TimelineCompilationInputAccount:
            raise TypeError("composition compile footing requires its exact input account")
        if type(self.base) is not IRStatute:
            raise TypeError("composition compile footing requires an exact IRStatute")
        for name, population, member_type in (
            ("operations", self.operations, LegalOperation),
            ("temporal_events", self.temporal_events, TemporalEvent),
            ("migration_events", self.migration_events, MigrationEvent),
            ("authorizations", self.authorizations, ExecutionAuthorization),
        ):
            if type(population) is not tuple or any(
                type(member) is not member_type for member in population
            ):
                raise TypeError(
                    f"composition compile footing.{name} must retain exact typed inputs"
                )
        if type(self.authority_context) is not BranchContext:
            raise TypeError("composition compile footing requires an exact BranchContext")
        if type(self.base_date) is not str or type(self.base_enacted_date) is not str:
            raise TypeError("composition compile footing dates must be exact strings")
        if self.label_normalization_policy_id is not None and type(
            self.label_normalization_policy_id
        ) is not str:
            raise TypeError("composition compile footing policy id must be text or None")
        account = self.input_account
        if (
            account.base_statute_id != self.base.statute_id
            or account.base_date != self.base_date
            or account.base_enacted_date != self.base_enacted_date
            or account.operation_count != len(self.operations)
            or account.temporal_event_count != len(self.temporal_events)
            or account.migration_event_count != len(self.migration_events)
            or account.authorization_count != len(self.authorizations)
            or account.label_normalization_policy_id
            != self.label_normalization_policy_id
        ):
            raise ValueError("composition compile footing does not join its input account")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCheckedHistoryCompositionRefusalEvidence:
    """Composition and exact compiler footing retained at refusal."""

    disagreement: (
        TimelineCheckedHistoryCompositionDisagreement
        | TimelineParentCompositionDisagreement
    )
    composition: TimelineCheckedHistoryComposition | None
    expected_population: TimelineCheckedHistoryCompositionExpectedPopulation | None
    compile_footing: TimelineCheckedHistoryCompositionCompileFooting
    parent_receiving_input: TimelineParentCompositionReceivingInput | None = None
    supplied_complete_history_input_account: (
        TimelineCompleteHistoryInputAccount | None
    ) = None
    rebuilt_complete_history_input_account: (
        TimelineCompleteHistoryInputAccount | None
    ) = None

    def __post_init__(self) -> None:
        if type(
            self.compile_footing
        ) is not TimelineCheckedHistoryCompositionCompileFooting:
            raise TypeError("composition refusal evidence requires its exact compiler footing")
        if type(self.disagreement) is TimelineCheckedHistoryCompositionDisagreement:
            if type(self.composition) is not TimelineCheckedHistoryComposition:
                raise TypeError("composition refusal requires its exact complete composition")
            if type(
                self.expected_population
            ) is not TimelineCheckedHistoryCompositionExpectedPopulation:
                raise TypeError("composition refusal requires its exact complete population")
            if self.disagreement.composition is not self.composition:
                raise ValueError("composition refusal disagreement lost its submitted body")
            if self.disagreement.supplied_expected_population is not self.expected_population:
                raise ValueError("composition refusal disagreement lost its supplied expectation")
            if self.disagreement.composition_root != self.composition.composition_root:
                raise ValueError("composition refusal disagreement names a different composition")
            if self.parent_receiving_input is not None and type(
                self.parent_receiving_input
            ) is not TimelineParentCompositionReceivingInput:
                raise TypeError("composition refusal parent custody must be exact when present")
        elif type(self.disagreement) is TimelineParentCompositionDisagreement:
            if self.composition is not None or self.expected_population is not None:
                raise ValueError(
                    "unsupported parent refusal cannot invent a complete composition"
                )
            if type(self.parent_receiving_input) is not TimelineParentCompositionReceivingInput:
                raise TypeError(
                    "unsupported parent refusal requires its exact neutral custody"
                )
            if self.disagreement.parent_receiving_input is not self.parent_receiving_input:
                raise ValueError("parent refusal lost its submitted receiving subject")
        else:
            raise TypeError("composition refusal evidence has an unsupported disagreement")
        supplied = self.supplied_complete_history_input_account
        rebuilt = self.rebuilt_complete_history_input_account
        if (supplied is None) != (rebuilt is None):
            raise ValueError(
                "composition refusal must retain both supplied and rebuilt complete input accounts"
            )
        for account in (supplied, rebuilt):
            if account is not None and type(account) is not TimelineCompleteHistoryInputAccount:
                raise TypeError(
                    "composition refusal complete input accounts must be exact typed bodies"
                )


@final
class TimelineCheckedHistoryCompositionRefusal(ValueError):
    """Fail-closed compile result carrying rejected composition or parent inputs."""

    __slots__ = ("evidence",)

    def __init__(
        self,
        evidence: TimelineCheckedHistoryCompositionRefusalEvidence,
    ) -> None:
        if type(evidence) is not TimelineCheckedHistoryCompositionRefusalEvidence:
            raise TypeError("composition refusal requires exact retained evidence")
        self.evidence = evidence
        disagreement = evidence.disagreement
        super().__init__(
            "TIMELINE_CHECKED_HISTORY_COMPOSITION_REFUSED: "
            f"{disagreement.code.value}:{disagreement.path}:{disagreement.detail}"
        )


def _history_input_committed_terminal_count(
    history_input: HistoryCompileInput,
) -> int:
    """Count committed-version terminals on the admitted history input."""

    if type(history_input) is TimelineCheckedTransitionHistoryInputAccount:
        return history_input.committed_version_terminal_count
    if type(history_input) is TimelineParentCheckedCompositionRelation:
        return sum(
            wave.account.committed_version_terminal_count
            for wave in history_input.composition.waves
        )
    if type(history_input) is OrdinaryCompositionCompileInput:
        return sum(
            retained.account.committed_version_terminal_count
            for retained in (
                history_input.relation.composition.retained_source_accounts
            )
        )
    if type(history_input) is NoContributionHistory:
        return 0
    if type(history_input) is GenesisInitialHistory:
        return 0
    raise TypeError("history input must be an exact admitted history carrier")


def _compile_timelines_ex_captured(
    base: IRStatute,
    ops: list[LegalOperation],
    base_date: str = "",
    label_norm: Callable[[str], str] | None = None,
    temporal_events: tuple[TemporalEvent, ...] = (),
    authority_context: BranchContext = DEFAULT_ENACTED_CONTEXT,
    authorizations: tuple[ExecutionAuthorization, ...] = (),
    migration_events: tuple[MigrationEvent, ...] = (),
    include_plan: bool = False,
    base_enacted_date: str = "",
    label_normalization_policy_id: str | None = None,
    checked_transition_history_input: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None,
    genesis_initial_history: GenesisInitialHistory | None = None,
    checked_history_composition: TimelineCheckedHistoryComposition | None = None,
    checked_history_composition_expected_population: (
        TimelineCheckedHistoryCompositionExpectedPopulation | None
    ) = None,
    ordinary_history_composition: TimelineOrdinaryHistoryComposition | None = None,
    ordinary_history_composition_expected_population: (
        TimelineOrdinaryHistoryCompositionExpectedPopulation | None
    ) = None,
    *,
    ordinary_history_original_custody: TimelineOrdinaryHistoryOriginalCustody | None = None,
    _return_verified_parent: bool = False,
    _build_input_account: Callable[..., TimelineCompilationInputAccount] = (
        _build_timeline_compilation_input_account
    ),
    _complete_history_builder: Callable[
        ..., TimelineCompleteHistoryInputAccount
    ] = _timeline_complete_history_input_account_from_legacy,
    _complete_history_type: type[TimelineCompleteHistoryInputAccount] = (
        TimelineCompleteHistoryInputAccount
    ),
    _input_account_root: Callable[[TimelineCompilationInputAccount], str] = (
        TimelineCompilationInputAccount.account_root.fget
    ),
    _complete_history_account_root: Callable[
        [TimelineCompleteHistoryInputAccount], str
    ] = TimelineCompleteHistoryInputAccount.account_root.fget,
    _ordered_event_root: Callable[[tuple[TemporalEvent, ...]], str] = (
        _ordered_temporal_event_population_root
    ),
    _compile: Callable[..., _TimelineCompileOwnerReturn] = _compile_timelines_owner,
    _result_type: type[TimelineCompilationResult] = TimelineCompilationResult,
    _build_base_seed_account: Callable[..., TimelineBaseSeedAccount] = (
        _build_timeline_base_seed_account
    ),
    _absence_operation_root: Callable[[tuple[LegalOperation, ...]], str] = (
        _absence_operation_population_root
    ),
    _collect_absence_write_bindings: Callable[
        [Timelines], tuple[TimelineAbsenceWriteBinding, ...]
    ] = absence_write_bindings_from_timelines,
    parent_composition_receiving_input: (
        TimelineParentCompositionReceivingInput | None
    ) = None,
) -> TimelineCompilationResult | VerifiedTimelineCompilation:
    """Captured body of ``compile_timelines_ex``.

    The underscore defaults bind closed helpers when the function is defined.
    The public entry does not accept substitutes for them.
    """
    operation_population = tuple(ops)
    temporal_event_population = tuple(temporal_events)
    authorization_population = tuple(authorizations)
    migration_event_population = tuple(migration_events)
    input_account = _build_input_account(
        base,
        operation_population,
        base_date=base_date,
        base_enacted_date=base_enacted_date,
        label_norm=label_norm,
        label_normalization_policy_id=label_normalization_policy_id,
        temporal_events=temporal_event_population,
        authority_context=authority_context,
        authorizations=authorization_population,
        migration_events=migration_event_population,
    )
    parent_composition_agreement: TimelineParentCompositionAgreement | None = None
    _refuse_missing_parent_composition_subject(
        parent_composition_receiving_input=parent_composition_receiving_input,
        checked_history_composition=checked_history_composition,
        ordinary_history_composition=ordinary_history_composition,
        input_account=input_account,
        base=base,
        operations=operation_population,
        temporal_events=temporal_event_population,
        migration_events=migration_event_population,
        authority_context=authority_context,
        authorizations=authorization_population,
        base_date=base_date,
        base_enacted_date=base_enacted_date,
        label_norm=label_norm,
        label_normalization_policy_id=label_normalization_policy_id,
    )
    if (
        parent_composition_receiving_input is not None
        and ordinary_history_composition is not None
        and ordinary_history_composition.parent_receiving_input
        is not parent_composition_receiving_input
    ):
        raise ValueError(
            "ordinary-history composition must bind the exact parent receiving subject"
        )
    if parent_composition_receiving_input is not None:
        parent_disagreement = check_timeline_parent_composition_receiving(
            parent_composition_receiving_input,
            actual_base=base,
            actual_input_account=input_account,
            actual_operations=operation_population,
            actual_temporal_events=temporal_event_population,
            actual_migration_events=migration_event_population,
            actual_authority_context=authority_context,
            actual_authorizations=authorization_population,
            actual_base_date=base_date,
            actual_base_enacted_date=base_enacted_date,
            actual_label_normalization_policy_id=label_normalization_policy_id,
            actual_checked_history_composition=checked_history_composition,
            actual_checked_history_expected_population=(
                checked_history_composition_expected_population
            ),
            actual_ordinary_history_composition=ordinary_history_composition,
            actual_ordinary_history_expected_population=(
                ordinary_history_composition_expected_population
            ),
        )
        if type(parent_disagreement) is TimelineParentCompositionDisagreement:
            raise TimelineCheckedHistoryCompositionRefusal(
                TimelineCheckedHistoryCompositionRefusalEvidence(
                    disagreement=parent_disagreement,
                    composition=None,
                    expected_population=None,
                    compile_footing=TimelineCheckedHistoryCompositionCompileFooting(
                        input_account=input_account,
                        base=base,
                        operations=operation_population,
                        temporal_events=temporal_event_population,
                        migration_events=migration_event_population,
                        authority_context=authority_context,
                        authorizations=authorization_population,
                        base_date=base_date,
                        base_enacted_date=base_enacted_date,
                        label_norm=label_norm,
                        label_normalization_policy_id=label_normalization_policy_id,
                    ),
                    parent_receiving_input=parent_composition_receiving_input,
                ),
            )
        if type(parent_disagreement) is not TimelineParentCompositionAgreement:
            raise TypeError("Core parent receiver returned an unknown result")
        parent_composition_agreement = parent_disagreement
    contribution_producers: tuple[CommittedContributionVersionProducer, ...] = ()
    checked_history_output_expectation: (
        TimelineCheckedHistoryInputOutputExpectation | None
    ) = None
    composition_projection: dict[str, JsonValue] | None = None
    composition_expectation: bytes | None = None
    try:
        history_input = admit_history_compile_input(
            entry="compile_timelines_ex",
            checked_transition_history_input=checked_transition_history_input,
            genesis_initial_history=genesis_initial_history,
            checked_history_composition=checked_history_composition,
            checked_history_composition_expected_population=(
                checked_history_composition_expected_population
            ),
            ordinary_history_composition=ordinary_history_composition,
            ordinary_history_composition_expected_population=(
                ordinary_history_composition_expected_population
            ),
            ordinary_history_original_custody=ordinary_history_original_custody,
            parent_composition_receiving_input=parent_composition_receiving_input,
        )
    except (_UnownedHistoryPopulation, _OrdinaryCustodyAwaitingChecker):
        history_input = None
    resolved_original_custody: TimelineOrdinaryHistoryOriginalCustody | None = None
    if type(history_input) is OrdinaryCompositionCompileInput:
        resolved_original_custody = history_input.original_custody
    elif ordinary_history_composition is not None:
        resolved_original_custody = _admit_ordinary_original_custody(
            entry="compile_timelines_ex",
            ordinary_history_original_custody=ordinary_history_original_custody,
            parent_composition_receiving_input=parent_composition_receiving_input,
        )
    required_effect_influence_account: (
        TimelineRequiredEffectInfluenceAccount | None
    ) = None
    complete_history_builder = _complete_history_builder
    if type(history_input) is GenesisInitialHistory:
        if operation_population or temporal_event_population or migration_event_population:
            raise ValueError(
                "genesis initial history admits zero amendment operations, "
                "temporal events, and migrations"
            )
        if history_input.base_statute_id != base.statute_id:
            raise ValueError(
                "genesis initial history names a different base statute"
            )
        if history_input.wave_instant != base_date:
            raise ValueError(
                "genesis initial history wave instant differs from the compile base date"
            )
        required_effect_influence_account = TimelineRequiredEffectInfluenceAccount(
            affected_work_id=base.statute_id,
            influences=(),
        )
    if checked_transition_history_input is not None:
        if (
            type(checked_transition_history_input)
            is not TimelineCheckedTransitionHistoryInputAccount
        ):
            raise TypeError(
                "checked_transition_history_input must be an exact "
                "TimelineCheckedTransitionHistoryInputAccount"
            )
        core1 = check_timeline_complete_history_input_account(
            checked_transition_history_input
        )
        if type(core1) is not TimelineCompleteHistoryInputAgreement:
            raise ValueError(
                "compile_timelines_ex requires CORE-1 agreement before "
                f"contribution producers: {core1.code.value} at {core1.path}"
            )
        if checked_transition_history_input.affected_work_id != base.statute_id:
            raise ValueError(
                "checked_transition_history_input and compile base name "
                "different affected works"
            )
        required_effect_influence_account = (
            checked_transition_history_input.influence_account
        )
        source_roots = checked_transition_history_input.source_account_roots
        if source_roots is None:
            raise ValueError(
                "checked_transition_history_input requires source_account_roots "
                "for checked-history output expectation"
            )
        checked_history_output_expectation = TimelineCheckedHistoryInputOutputExpectation(
            history_input_account_root=checked_transition_history_input.history_input_account_root,
            profile_id=checked_transition_history_input.profile_id,
            affecting_work_id=checked_transition_history_input.affecting_work_id,
            affected_work_id=checked_transition_history_input.affected_work_id,
            member_terminal_roots=tuple(
                terminal.terminal_root
                for terminal in checked_transition_history_input.member_terminals
            ),
            account_residual_terminal_roots=tuple(
                terminal.terminal_root
                for terminal in checked_transition_history_input.account_residual_terminals
            ),
            contribution_occurrence_roots=(
                checked_transition_history_input.contribution_occurrence_roots
            ),
            influence_account_root=(
                checked_transition_history_input.influence_account.influence_account_root
            ),
            history_input_terminal_count=(
                checked_transition_history_input.history_input_terminal_count
            ),
            committed_version_terminal_count=(
                checked_transition_history_input.committed_version_terminal_count
            ),
            benign_no_write_terminal_count=(
                checked_transition_history_input.benign_no_write_terminal_count
            ),
            proved_exclusion_terminal_count=(
                checked_transition_history_input.proved_exclusion_terminal_count
            ),
            unresolved_required_effect_terminal_count=(
                checked_transition_history_input.unresolved_required_effect_terminal_count
            ),
            invalid_or_unreadable_terminal_count=(
                checked_transition_history_input.invalid_or_unreadable_terminal_count
            ),
            influence_count=checked_transition_history_input.influence_count,
            checked_input_account_root=source_roots.checked_input_account_root,
            checked_closure_root=source_roots.checked_closure_root,
            checked_plan_account_root=source_roots.checked_plan_account_root,
            plan_value_root=source_roots.plan_value_root,
            checked_transition_root=source_roots.checked_transition_root,
            checked_disposition_root=source_roots.checked_disposition_root,
        )
        contribution_producers = tuple(
            item.producer
            for item in derive_committed_contribution_version_producers(
                checked_transition_history_input
            )
        )
        contribution_roots = (
            checked_transition_history_input.contribution_occurrence_roots
        )

        def complete_history_builder(
            legacy: TimelineCompilationInputAccount,
            *,
            ordered_temporal_event_root: str,
        ) -> TimelineCompleteHistoryInputAccount:
            return TimelineCompleteHistoryInputAccount.from_legacy_with_checked_contribution_population(
                legacy,
                ordered_temporal_event_root=ordered_temporal_event_root,
                contribution_occurrence_roots=contribution_roots,
            )
    elif checked_history_composition is not None:
        if type(checked_history_composition) is not TimelineCheckedHistoryComposition:
            raise TypeError(
                "checked_history_composition must be an exact composition"
            )
        if type(
            checked_history_composition_expected_population
        ) is not TimelineCheckedHistoryCompositionExpectedPopulation:
            raise TypeError(
                "checked_history_composition requires its exact retained population"
            )
        composition_compile_footing = TimelineCheckedHistoryCompositionCompileFooting(
            input_account=input_account,
            base=base,
            operations=operation_population,
            temporal_events=temporal_event_population,
            migration_events=migration_event_population,
            authority_context=authority_context,
            authorizations=authorization_population,
            base_date=base_date,
            base_enacted_date=base_enacted_date,
            label_norm=label_norm,
            label_normalization_policy_id=label_normalization_policy_id,
        )

        def refuse_composition(
            disagreement: TimelineCheckedHistoryCompositionDisagreement,
        ) -> Never:
            raise TimelineCheckedHistoryCompositionRefusal(
                TimelineCheckedHistoryCompositionRefusalEvidence(
                    disagreement=disagreement,
                    composition=checked_history_composition,
                    expected_population=checked_history_composition_expected_population,
                    compile_footing=composition_compile_footing,
                )
            )

        if parent_composition_agreement is None:
            composition_check = check_timeline_checked_history_composition(
                checked_history_composition,
                expected_population=checked_history_composition_expected_population,
            )
            if type(composition_check) is not TimelineCheckedHistoryCompositionAgreement:
                refuse_composition(composition_check)
        elif (
            type(parent_composition_agreement.history) is not TimelineParentCheckedCompositionRelation
            or parent_composition_agreement.history.composition is not checked_history_composition
            or parent_composition_agreement.history.expected_population is not checked_history_composition_expected_population
        ):
            raise TypeError("fresh parent receiving changed its exact checked composition")
        # Standalone only. Parent receiving input keeps slot and date reconstruction.
        # These tuples are the pre-filter compiler inputs, including excluded authority.
        if (
            parent_composition_receiving_input is None
            and checked_history_composition.parent_receiving_input is None
        ):
            occurrence_join = (
                check_standalone_checked_history_ordinary_interval_occurrence_join(
                    checked_history_composition,
                    operations=operation_population,
                    temporal_events=temporal_event_population,
                    migration_events=migration_event_population,
                    expected_population=checked_history_composition_expected_population,
                )
            )
            if occurrence_join is not None:
                refuse_composition(occurrence_join)
        retained_influence_account = (
            checked_history_composition.retained_unresolved_influence_account
        )
        retained_influence_accounts = (
            checked_history_composition.retained_unresolved_influence_accounts
        )
        sibling_source_negative = checked_history_composition.sibling_source_negative
        history_accounts = tuple(
            wave.account for wave in checked_history_composition.waves
        )
        if (
            not history_accounts
            and retained_influence_account is None
            and not retained_influence_accounts
            and sibling_source_negative is None
        ):
            raise ValueError("checked history composition has no intact wave accounts")
        if retained_influence_account is not None:
            if history_accounts or sibling_source_negative is not None:
                raise ValueError(
                    "zero-wave retained influence composition refuses nonempty wave accounts"
                )
            if retained_influence_account.affected_work_id != base.statute_id:
                refuse_composition(
                    TimelineCheckedHistoryCompositionDisagreement(
                        code=TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT,
                        path="composition.affected_work_id",
                        detail=(
                            "retained influence account and the actual compiler base name "
                            "different affected works"
                        ),
                        composition_root=checked_history_composition.composition_root,
                        composition=checked_history_composition,
                        supplied_expected_population=(
                            checked_history_composition_expected_population
                        ),
                    )
                )
            required_effect_influence_account = (
                retained_influence_account.influence_account
            )
            contribution_roots = (
                retained_influence_account.contribution_occurrence_roots
            )
            contribution_producers = ()
        else:
            if sibling_source_negative is not None and (
                len(history_accounts) != 1
                or sibling_source_negative.account.committed_version_terminal_count != 0
                or sibling_source_negative.account.affected_work_id != base.statute_id
            ):
                refuse_composition(
                    TimelineCheckedHistoryCompositionDisagreement(
                        code=TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT,
                        path="composition.sibling_source_negative",
                        detail=(
                            "single-wave sibling source-negative requires exactly one "
                            "checked wave, zero positive versions, and the compiler base"
                        ),
                        composition_root=checked_history_composition.composition_root,
                        composition=checked_history_composition,
                        supplied_expected_population=(
                            checked_history_composition_expected_population
                        ),
                    )
                )
            if any(account.affected_work_id != base.statute_id for account in history_accounts):
                refuse_composition(
                    TimelineCheckedHistoryCompositionDisagreement(
                        code=TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT,
                        path="composition.affected_work_id",
                        detail=(
                            "retained wave accounts and the actual compiler base name "
                            "different affected works"
                        ),
                        composition_root=checked_history_composition.composition_root,
                        composition=checked_history_composition,
                        supplied_expected_population=(
                            checked_history_composition_expected_population
                        ),
                    )
                )
            composition_influences = checked_history_composition_influence_rows(
                checked_history_composition
            )
            required_effect_influence_account = TimelineRequiredEffectInfluenceAccount(
                affected_work_id=base.statute_id,
                influences=composition_influences,
            )
            contribution_roots = tuple(
                occurrence_root
                for account in history_accounts
                for occurrence_root in account.contribution_occurrence_roots
            )
            if len(contribution_roots) != len(set(contribution_roots)):
                raise ValueError(
                    "checked history composition contains duplicate contribution occurrences"
                )
            contribution_producers = tuple(
                derivation.producer
                for account in history_accounts
                for derivation in derive_committed_contribution_version_producers(account)
            )
        if (
            checked_history_composition_expected_population.compiler_input_account_root
            != _input_account_root(input_account)
            or checked_history_composition_expected_population.base_value_root
            != input_account.base_root
        ):
            refuse_composition(
                TimelineCheckedHistoryCompositionDisagreement(
                    code=TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT,
                    path="compiler_input",
                    detail=(
                        "compiler input or timeline base value differs from retained expectation"
                    ),
                    composition_root=checked_history_composition.composition_root,
                    composition=checked_history_composition,
                    supplied_expected_population=(
                        checked_history_composition_expected_population
                    ),
                )
            )
        composition_projection = (
            _project_received_timeline_checked_history_composition(
                checked_history_composition,
                expected_population=checked_history_composition_expected_population,
            ) if parent_composition_agreement is not None else
            timeline_checked_history_composition_output_projection(
                checked_history_composition,
                expected_population=checked_history_composition_expected_population,
            )
        )
        composition_expectation = canonical_json_bytes(composition_projection)

        def complete_history_builder(
            legacy: TimelineCompilationInputAccount,
            *,
            ordered_temporal_event_root: str,
        ) -> TimelineCompleteHistoryInputAccount:
            return TimelineCompleteHistoryInputAccount.from_legacy_with_checked_contribution_population(
                legacy,
                ordered_temporal_event_root=ordered_temporal_event_root,
                contribution_occurrence_roots=contribution_roots,
            )
    elif ordinary_history_composition is not None:
        if type(ordinary_history_composition) is not TimelineOrdinaryHistoryComposition:
            raise TypeError("ordinary_history_composition must be exact")
        if type(
            ordinary_history_composition_expected_population
        ) is not TimelineOrdinaryHistoryCompositionExpectedPopulation:
            raise TypeError(
                "ordinary_history_composition requires its exact retained population"
            )
        composition_check = check_timeline_ordinary_history_composition(
            ordinary_history_composition,
            expected_population=ordinary_history_composition_expected_population,
            actual_operations=operation_population,
            actual_temporal_events=temporal_event_population,
            actual_migration_events=migration_event_population,
            original_custody=resolved_original_custody,
        )
        if type(composition_check) is not TimelineOrdinaryHistoryCompositionAgreement:
            raise ValueError(
                "compile_timelines_ex ordinary composition check failed: "
                f"{composition_check.code.value} at {composition_check.path}: "
                f"{composition_check.detail}"
            )
        composition_influences = tuple(
            sorted(
                (
                    influence
                    for retained in ordinary_history_composition.retained_source_accounts
                    for influence in retained.account.influence_account.influences
                ),
                key=lambda influence: influence.history_input_terminal_root,
            )
        )
        required_effect_influence_account = TimelineRequiredEffectInfluenceAccount(
            affected_work_id=base.statute_id,
            influences=composition_influences,
        )
        if (
            ordinary_history_composition_expected_population.compiler_input_account_root
            != _input_account_root(input_account)
            or ordinary_history_composition_expected_population.base_value_root
            != input_account.base_root
        ):
            raise ValueError(
                "ordinary composition compiler input differs from retained expectation"
            )
        if resolved_original_custody is None:
            raise RuntimeError("ordinary composition lost its original custody")
        composition_projection = timeline_ordinary_history_composition_output_projection(
            ordinary_history_composition,
            expected_population=ordinary_history_composition_expected_population,
            original_custody=resolved_original_custody,
        )
        composition_expectation = canonical_json_bytes(composition_projection)
        contribution_producers = ()
    else:
        composition_projection = None
        composition_expectation = None

    complete_history_input_account = complete_history_builder(
        input_account,
        ordered_temporal_event_root=_ordered_event_root(temporal_event_population),
    )
    issues: list[TimelineIssue] = []
    if _return_verified_parent:
        # This entry already admitted the exact original parent and derived its
        # canonical prewrite projection. The compatibility adapter remains the
        # admission boundary for the other entries, not a second boundary here.
        if type(history_input) is OrdinaryCompositionCompileInput:
            required_history = history_input
        elif type(history_input) is TimelineParentCheckedCompositionRelation:
            required_history = history_input
        else:
            raise ValueError("verified parent compile requires one admitted complete parent history")
        if parent_composition_agreement is None:
            raise ValueError("verified parent compile requires its fresh original parent agreement")
        owned = _write_admitted_timelines(
            capture_plan_observation=include_plan,
            parent_composition_agreement=parent_composition_agreement,
            history_input=required_history,
            history_composition_projection=composition_projection,
            history_composition_expectation=composition_expectation,
            base=base,
            ops=operation_population,
            base_date=base_date,
            base_enacted_date=base_enacted_date,
            label_norm=label_norm,
            temporal_events=temporal_event_population,
            issue_sink=issues,
            authority_context=authority_context,
            authorizations=authorization_population,
            migration_events=migration_event_population,
            plan_input_account_root=_input_account_root(input_account),
            complete_history_input_root=_complete_history_account_root(complete_history_input_account),
            complete_history_input_account=complete_history_input_account,
            committed_contribution_producers=contribution_producers,
            _complete_history_builder=complete_history_builder,
            input_account=input_account,
            rebuilt_complete_history_input_account=complete_history_input_account,
        )
    else:
        owned = _compile(
            base,
            operation_population,
            capture_plan_observation=include_plan,
            base_date=base_date,
            base_enacted_date=base_enacted_date,
            label_norm=label_norm,
            temporal_events=temporal_event_population,
            issue_sink=issues,
            authority_context=authority_context,
            authorizations=authorization_population,
            migration_events=migration_event_population,
            plan_input_account_root=_input_account_root(input_account),
            complete_history_input_root=_complete_history_account_root(
                complete_history_input_account
            ),
            complete_history_input_account=complete_history_input_account,
            compilation_input_account=input_account,
            committed_contribution_producers=contribution_producers,
            checked_transition_history_input=checked_transition_history_input,
            parent_composition_receiving_input=parent_composition_receiving_input,
            checked_history_composition=checked_history_composition,
            checked_history_composition_expected_population=(
                checked_history_composition_expected_population
            ),
            label_normalization_policy_id=label_normalization_policy_id,
            _complete_history_builder=complete_history_builder,
            checked_history_composition_projection=(
                composition_projection if checked_history_composition is not None else None
            ),
            checked_history_composition_expectation=(
                composition_expectation if checked_history_composition is not None else None
            ),
            ordinary_history_composition=ordinary_history_composition,
            ordinary_history_composition_expected_population=(
                ordinary_history_composition_expected_population
            ),
            ordinary_history_composition_projection=(
                composition_projection if ordinary_history_composition is not None else None
            ),
            ordinary_history_composition_expectation=(
                composition_expectation if ordinary_history_composition is not None else None
            ),
            ordinary_history_original_custody=resolved_original_custody,
        )
    if type(owned) is not _TimelineCompileOwnerReturn:
        raise TypeError("timeline compile owner returned an unknown carrier")
    timelines = dict(owned.finish_bundle.timelines)
    timeline_plan: TimelineCompilationPlan | None = (
        owned.plan_observation if include_plan else None
    )
    write_bindings = _collect_absence_write_bindings(timelines)
    absence_admission_context = TimelineAbsenceAdmissionContext._from_compile(
        input_account=input_account,
        operations=owned.accepted_operations,
        compile_context_root=owned.compile_context_root,
        accepted_operation_root=_absence_operation_root(owned.accepted_operations),
        write_bindings=write_bindings,
    )
    base_seed_account = (
        _build_base_seed_account(
            base,
            input_account=input_account,
            effective_seed_date=(
                base_date or base.metadata.get("enacted_date") or "0000-00-00"
            ),
            enacted_seed_date=(
                base_enacted_date
                or base_date
                or base.metadata.get("enacted_date")
                or "0000-00-00"
            ),
            label_norm=label_norm,
        )
        if include_plan or type(history_input) is GenesisInitialHistory
        else None
    )
    if timeline_plan is not None:
        input_residuals = tuple(
            TimelinePlanInputResidual(
                code=residual.code,
                detail=residual.detail,
                subject=residual.subject,
                blocking=residual.blocking,
            )
            for residual in input_account.residuals
        )
        timeline_plan = dc_replace(
            timeline_plan,
            input_residuals=tuple(
                sorted(
                    (*timeline_plan.input_residuals, *input_residuals),
                    key=lambda residual: (
                        residual.code,
                        residual.subject,
                        residual.detail,
                        residual.blocking,
                    ),
                )
            ),
            declared_population_status=(
                "complete"
                if input_account.complete()
                else "degraded"
            ),
            observation_status=(
                "degraded"
                if not input_account.complete()
                else timeline_plan.observation_status
            ),
        )
    preexecution_observation = None
    if timeline_plan is not None and base_seed_account is not None:
        population_status = (
            "complete"
            if timeline_plan.declared_population_status == "complete"
            and base_seed_account.complete()
            else "degraded"
        )
        dependency_status = (
            "complete"
            if timeline_plan.observation_status != "unavailable"
            else "unavailable"
        )
        capture_status = (
            "available"
            if timeline_plan.observation_status == "complete"
            and base_seed_account.complete()
            else "degraded"
        )
        preexecution_observation = TimelinePreExecutionObservation(
            input_account=input_account,
            base_seed_account=base_seed_account,
            plan=timeline_plan,
            capture_status=capture_status,
            population_disposition_status=population_status,
            identity_status=(
                "complete"
                if timeline_plan.identity_capture_status == "complete"
                else timeline_plan.identity_capture_status
            ),
            dependency_account_status=dependency_status,
            footprint_status="not_computed",
            planning_issue_status=(
                "present"
                if timeline_plan.issue_count or timeline_plan.input_residuals
                else "none"
            ),
        )
    frozen_output_product = owned.frozen_output_product
    output_verification_agreement = owned.output_verification_agreement
    finish_bundle = owned.finish_bundle
    ordinary_output_binding: TimelineOrdinaryHistoryOutputBindingAgreement | None = None
    if ordinary_history_composition is not None:
        if composition_expectation is None or resolved_original_custody is None:
            raise RuntimeError('ordinary composition lost its prewrite expectation')
        ordinary_bind = bind_ordinary_history_composition_to_frozen_output(
            composition_expectation=composition_expectation,
            expected_composition_root=ordinary_history_composition.composition_root,
            expected_original_custody_root=resolved_original_custody.custody_root,
            product=frozen_output_product,
            output_verification=output_verification_agreement,
        )
        if type(ordinary_bind) is TimelineOrdinaryHistoryOutputBindingDisagreement:
            raise ValueError(
                f"ordinary composition output binding failed: "
                f"{ordinary_bind.code.value} at {ordinary_bind.path}: "
                f"{ordinary_bind.detail}"
            )
        if type(ordinary_bind) is not TimelineOrdinaryHistoryOutputBindingAgreement:
            raise TypeError('ordinary composition output binding returned unknown carrier')
        ordinary_output_binding = ordinary_bind
        output_binding = TimelineCheckedHistoryOutputBindingAgreement(
            expected_history_input_account_root=None,
            output_account_root=ordinary_bind.output_account_root,
            expected_history_composition_root=ordinary_bind.expected_history_composition_root,
        )
    elif type(history_input) is GenesisInitialHistory:
        if base_seed_account is None:
            raise RuntimeError("genesis initial history lost its base-seed account")
        genesis_bind = bind_genesis_initial_history_to_frozen_output(
            genesis_input=history_input,
            base_seed_account=base_seed_account,
            product=frozen_output_product,
            output_verification=output_verification_agreement,
        )
        if type(genesis_bind) is TimelineCheckedHistoryOutputBindingDisagreement:
            raise TimelineCheckedHistoryOutputBindingRefusal(
                disagreement=genesis_bind
            )
        if type(genesis_bind) is not TimelineGenesisHistoryOutputBindingAgreement:
            raise TypeError("genesis output binding returned an unknown carrier")
        output_binding = genesis_bind
    else:
        output_binding = bind_checked_history_input_to_frozen_output(
            expectation=checked_history_output_expectation,
            composition_expectation=composition_expectation,
            expected_composition_root=(
                None
                if checked_history_composition is None
                else checked_history_composition.composition_root
            ),
            product=frozen_output_product,
            output_verification=output_verification_agreement,
        )
    if type(output_binding) is TimelineCheckedHistoryOutputBindingDisagreement:
        raise TimelineCheckedHistoryOutputBindingRefusal(
            disagreement=output_binding
        )
    if type(output_binding) not in (
        TimelineCheckedHistoryOutputBindingAgreement,
        TimelineGenesisHistoryOutputBindingAgreement,
    ):
        raise TypeError("checked-history output binding returned an unknown carrier")
    parent_output_binding = None
    if parent_composition_receiving_input is not None:
        if parent_composition_agreement is None:
            raise RuntimeError("Core parent output binding lost its checked input agreement")
        agreed_history = parent_composition_agreement.history
        match agreed_history:
            case TimelineParentOrdinaryCompositionRelation():
                if type(agreed_history) is not TimelineParentOrdinaryCompositionRelation:
                    raise TypeError(
                        "agreed history must be the exact ordinary relation"
                    )
                if ordinary_output_binding is None:
                    raise TypeError(
                        "ordinary output binding does not match the agreed history"
                    )
                parent_output_composition = TimelineParentOrdinaryOutputComposition(
                    relation=agreed_history,
                    output_binding=ordinary_output_binding,
                )
            case TimelineParentCheckedCompositionRelation():
                if type(agreed_history) is not TimelineParentCheckedCompositionRelation:
                    raise TypeError(
                        "agreed history must be the exact checked relation"
                    )
                if ordinary_output_binding is not None:
                    raise TypeError(
                        "checked output binding does not match the agreed history"
                    )
                if type(output_binding) is not TimelineCheckedHistoryOutputBindingAgreement:
                    raise TypeError(
                        "parent checked composition requires its checked output binding"
                    )
                parent_output_composition = TimelineParentCheckedOutputComposition(
                    relation=agreed_history,
                    output_binding=output_binding,
                )
            case _ as unreachable:
                assert_never(unreachable)
        parent_binding_result = bind_timeline_parent_composition_to_frozen_output(
            parent_agreement=parent_composition_agreement,
            input_account=input_account,
            finished_product=frozen_output_product,
            submitted_product=frozen_output_product,
            output_verification=output_verification_agreement,
            output_composition=parent_output_composition,
            finish_bundle=finish_bundle,
            returned_timelines=(finish_bundle.timelines if _return_verified_parent else timelines),
        )
        if type(parent_binding_result) is TimelineParentCompositionOutputBindingDisagreement:
            parent_disagreement = TimelineParentCompositionDisagreement(
                code=TimelineParentCompositionRefusalCode.OUTPUT_BINDING,
                path=parent_binding_result.path,
                detail=parent_binding_result.detail,
                findings=(
                    TimelineParentCompositionRefusalFinding(
                        code=TimelineParentCompositionRefusalCode.OUTPUT_BINDING,
                        path=parent_binding_result.path,
                        detail=parent_binding_result.detail,
                    ),
                ),
                parent_receiving_input=parent_composition_receiving_input,
            )
            raise TimelineCheckedHistoryCompositionRefusal(
                TimelineCheckedHistoryCompositionRefusalEvidence(
                    disagreement=parent_disagreement,
                    composition=checked_history_composition,
                    expected_population=checked_history_composition_expected_population,
                    compile_footing=TimelineCheckedHistoryCompositionCompileFooting(
                        input_account=input_account,
                        base=base,
                        operations=operation_population,
                        temporal_events=temporal_event_population,
                        migration_events=migration_event_population,
                        authority_context=authority_context,
                        authorizations=authorization_population,
                        base_date=base_date,
                        base_enacted_date=base_enacted_date,
                        label_norm=label_norm,
                        label_normalization_policy_id=label_normalization_policy_id,
                    ),
                    parent_receiving_input=parent_composition_receiving_input,
                )
            )
        if type(parent_binding_result) is not TimelineParentCompositionOutputBindingAgreement:
            raise TypeError("Core parent output binder returned an unknown result")
        parent_output_binding = parent_binding_result
    verified_compilation = None
    if (
        required_effect_influence_account is not None
        and output_verification_agreement is not None
        and finish_bundle is not None
    ):
        if history_input is None:
            raise RuntimeError("verified compile lost its admitted history mode")
        nominal_history_binding = (
            ordinary_output_binding
            if ordinary_output_binding is not None
            else output_binding
        )
        verified_compilation = VerifiedTimelineCompilation(
            finish_bundle=finish_bundle,
            output_verification=output_verification_agreement,
            history_binding=nominal_history_binding,
            execution_account=owned.execution_account,
            required_effect_influence_account=required_effect_influence_account,
            history_input=history_input,
            absence_admission_context=absence_admission_context,
            issues=tuple(issues),
            parent_output_binding=parent_output_binding,
            timeline_plan=timeline_plan,
        )
    if _return_verified_parent:
        if verified_compilation is None or parent_output_binding is None:
            raise ValueError("verified parent compile requires complete original history binding")
        return verified_compilation
    version_index_account = owned.version_index_account()
    return _result_type(
        timelines=timelines,
        issues=tuple(issues),
        input_account=input_account,
        absence_admission_context=absence_admission_context,
        base_seed_account=base_seed_account,
        preexecution_observation=preexecution_observation,
        timeline_plan=timeline_plan,
        version_index_account=version_index_account,
        complete_history_input_account=owned.execution_account.complete_history_input_account,
        frozen_output_product=frozen_output_product,
        output_verification_agreement=output_verification_agreement,
        finish_bundle=finish_bundle,
        checked_history_output_binding_agreement=(
            output_binding
            if type(output_binding)
            in (
                TimelineCheckedHistoryOutputBindingAgreement,
                TimelineGenesisHistoryOutputBindingAgreement,
            )
            else None
        ),
        checked_history_composition=checked_history_composition,
        ordinary_history_composition=ordinary_history_composition,
        parent_composition_output_binding_agreement=parent_output_binding,
        required_effect_influence_account=required_effect_influence_account,
        verified_compilation=verified_compilation,
    )


def compile_verified_parent_timelines(
    base: IRStatute,
    ops: Sequence[LegalOperation],
    *,
    parent_receiving_input: TimelineParentCompositionReceivingInput,
    history_input: OrdinaryCompositionCompileInput | TimelineParentCheckedCompositionRelation,
    base_date: str = "",
    base_enacted_date: str = "",
    label_norm: Callable[[str], str] | None = None,
    label_normalization_policy_id: str | None = None,
    temporal_events: tuple[TemporalEvent, ...] = (),
    migration_events: tuple[MigrationEvent, ...] = (),
    authority_context: BranchContext = DEFAULT_ENACTED_CONTEXT,
    authorizations: tuple[ExecutionAuthorization, ...] = (),
    include_plan: bool = False,
) -> VerifiedTimelineCompilation:
    """Compile one complete parent history directly to its required owned finish.

    The parent receiving input is separate original custody. This entry never
    constructs the permissive legacy result or accepts a caller-owned map.
    Verification establishes history binding, not a checked legal origin.
    """
    if type(history_input) is TimelineParentCheckedCompositionRelation:
        try:
            TimelineParentCheckedCompositionRelation.__post_init__(history_input)
        except AttributeError as exc:
            raise TypeError("verified checked parent history has missing composition fields") from exc
        compiled = _compile_timelines_ex_captured(
            base, list(ops), base_date=base_date, base_enacted_date=base_enacted_date,
            label_norm=label_norm, label_normalization_policy_id=label_normalization_policy_id,
            temporal_events=temporal_events, migration_events=migration_events,
            authority_context=authority_context, authorizations=authorizations, include_plan=include_plan,
            checked_history_composition=history_input.composition,
            checked_history_composition_expected_population=history_input.expected_population,
            parent_composition_receiving_input=parent_receiving_input,
            _return_verified_parent=True,
        )
        if type(compiled) is not VerifiedTimelineCompilation:
            raise TypeError("verified checked parent compile did not return its required owned result")
        return compiled
    if type(history_input) is not OrdinaryCompositionCompileInput:
        raise TypeError("verified parent compile requires admitted ordinary parent history or complete checked parent history")
    ordinary = history_input.relation
    compiled = _compile_timelines_ex_captured(
        base,
        list(ops),
        base_date=base_date,
        base_enacted_date=base_enacted_date,
        label_norm=label_norm,
        label_normalization_policy_id=label_normalization_policy_id,
        temporal_events=temporal_events,
        migration_events=migration_events,
        authority_context=authority_context,
        authorizations=authorizations,
        include_plan=include_plan,
        ordinary_history_composition=ordinary.composition,
        ordinary_history_composition_expected_population=(
            ordinary.expected_population
        ),
        ordinary_history_original_custody=history_input.original_custody,
        parent_composition_receiving_input=parent_receiving_input,
        _return_verified_parent=True,
    )
    if type(compiled) is not VerifiedTimelineCompilation:
        raise TypeError("verified parent compile did not return its required owned result")
    return compiled


def compile_timelines_ex(
    base: IRStatute,
    ops: list[LegalOperation],
    base_date: str = "",
    label_norm: Callable[[str], str] | None = None,
    temporal_events: tuple[TemporalEvent, ...] = (),
    authority_context: BranchContext = DEFAULT_ENACTED_CONTEXT,
    authorizations: tuple[ExecutionAuthorization, ...] = (),
    migration_events: tuple[MigrationEvent, ...] = (),
    include_plan: bool = False,
    base_enacted_date: str = "",
    label_normalization_policy_id: str | None = None,
    checked_transition_history_input: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None,
    genesis_initial_history: GenesisInitialHistory | None = None,
    checked_history_composition: TimelineCheckedHistoryComposition | None = None,
    checked_history_composition_expected_population: (
        TimelineCheckedHistoryCompositionExpectedPopulation | None
    ) = None,
    ordinary_history_composition: TimelineOrdinaryHistoryComposition | None = None,
    ordinary_history_composition_expected_population: (
        TimelineOrdinaryHistoryCompositionExpectedPopulation | None
    ) = None,
    *,
    ordinary_history_original_custody: TimelineOrdinaryHistoryOriginalCustody | None = None,
    parent_composition_receiving_input: (
        TimelineParentCompositionReceivingInput | None
    ) = None,
) -> TimelineCompilationResult:
    """Explicit compile_timelines result with typed issues.

    ``include_plan`` attaches the already-built pre-write compilation plan to
    the result.  It does not reconstruct a second post-write plan.
    The binding, seed, execution, and version-index accounts are owned by the
    returned ``version_index_account`` chain. None of them authorize mutation.

    The canonical complete history-input account and positively verified
    frozen output are built unconditionally on every call, independent of
    ``include_plan``. They are attached to the returned
    ``TimelineCompilationResult``.
    The default compile still supplies the proved-empty contribution
    population. A CORE-1-agreed ``checked_transition_history_input`` retains
    the single-wave private route. A checked composition retains intact
    per-wave accounts and one ordered producer union through the same writer
    and finish. Omitting both keeps the maintained empty route.
    """

    compiled = _compile_timelines_ex_captured(
        base,
        ops,
        base_date=base_date,
        label_norm=label_norm,
        temporal_events=temporal_events,
        authority_context=authority_context,
        authorizations=authorizations,
        migration_events=migration_events,
        include_plan=include_plan,
        base_enacted_date=base_enacted_date,
        label_normalization_policy_id=label_normalization_policy_id,
        checked_transition_history_input=checked_transition_history_input,
        genesis_initial_history=genesis_initial_history,
        checked_history_composition=checked_history_composition,
        checked_history_composition_expected_population=(
            checked_history_composition_expected_population
        ),
        ordinary_history_composition=ordinary_history_composition,
        ordinary_history_composition_expected_population=(
            ordinary_history_composition_expected_population
        ),
        ordinary_history_original_custody=ordinary_history_original_custody,
        parent_composition_receiving_input=parent_composition_receiving_input,
    )
    if type(compiled) is not TimelineCompilationResult:
        raise TypeError("legacy timeline compile did not return its compatibility result")
    return compiled


def materialize_pit(
    timelines: Timelines,
    as_of: str,
    base: IRStatute | None = None,
    territory: str | None = None,
    query_type: Literal["governing", "in_force"] = "governing",
    label_norm: Callable[[str], str] | None = None,
    expires_as_of: str = "",
    migration_events: tuple[MigrationEvent, ...] = (),
    lineage_plan: MaterializationLineagePlan | None = None,
    admission_context: TimelineAbsenceAdmissionContext | None = None,
) -> IRStatute:
    """Materialize a clean PIT statute or raise the shared typed refusal.

    Consumers that need the retained diagnostic value and its complete account
    must call :func:`materialize_pit_ex` or :func:`materialize_pit_staged`.
    """
    result = materialize_pit_ex(
        timelines,
        as_of,
        base=base,
        territory=territory,
        query_type=query_type,
        label_norm=label_norm,
        expires_as_of=expires_as_of,
        migration_events=migration_events,
        lineage_plan=lineage_plan,
        admission_context=admission_context,
    )
    return require_materialized_statute(
        result,
        consumer="core.materialize_pit",
        as_of=as_of,
        query_type=query_type,
        territory=territory,
    )


def materialize_pit_staged(
    timelines: Timelines,
    as_of: str,
    base: IRStatute | None = None,
    territory: str | None = None,
    query_type: Literal["governing", "in_force"] = "governing",
    label_norm: Callable[[str], str] | None = None,
    expires_as_of: str = "",
    migration_events: tuple[MigrationEvent, ...] = (),
    lineage_plan: MaterializationLineagePlan | None = None,
    admission_context: TimelineAbsenceAdmissionContext | None = None,
) -> StageResult[IRStatute]:
    """Materialize a PIT statute, carrying the coverage account on a StageResult.

    This wraps :func:`materialize_pit_ex` (the coverage-computing path) and
    projects its rich :class:`MaterializationResult` onto the canonical
    ``StageResult[IRStatute]`` contract (value + coverage + residuals + findings)
    via :func:`materialization_result_to_stage_account`. Unlike
    :func:`materialize_pit`, this does NOT raise on a degraded materialization —
    the degradation is carried as a blocking ``unowned_violation`` residual and a
    ``coverage.violation`` so a downstream consumer (e.g. the certificate
    dossier) can branch on it instead of having the coverage silently discarded.
    """
    result = materialize_pit_ex(
        timelines,
        as_of,
        base=base,
        territory=territory,
        query_type=query_type,
        label_norm=label_norm,
        expires_as_of=expires_as_of,
        migration_events=migration_events,
        lineage_plan=lineage_plan,
        admission_context=admission_context,
    )
    return materialization_result_to_stage_account(result)


def materialize_pit_ex(
    timelines: Timelines,
    as_of: str,
    base: IRStatute | None = None,
    territory: str | None = None,
    query_type: Literal["governing", "in_force"] = "governing",
    label_norm: Callable[[str], str] | None = None,
    expires_as_of: str = "",
    migration_events: tuple[MigrationEvent, ...] = (),
    lineage_plan: MaterializationLineagePlan | None = None,
    admission_context: TimelineAbsenceAdmissionContext | None = None,
    version_index_account: TimelineVersionIndexAccount | None = None,
    required_effect_influence_account: (
        TimelineRequiredEffectInfluenceAccount | None
    ) = None,
    version_deltas: tuple[TimelineVersionDelta, ...] | None = None,
) -> MaterializationResult:
    """Reconstruct an IRStatute at one point in time.

    Seed iteration and absence admission stay on the captured implementation.
    This entry does not accept substitutes for them.
    """

    return _materialize_pit_ex_captured(
        timelines,
        as_of,
        base=base,
        territory=territory,
        query_type=query_type,
        label_norm=label_norm,
        expires_as_of=expires_as_of,
        migration_events=migration_events,
        lineage_plan=lineage_plan,
        admission_context=admission_context,
        version_index_account=version_index_account,
        version_deltas=version_deltas,
        required_effect_influence_account=required_effect_influence_account,
    )


def _materialize_pit_ex_captured(
    timelines: Timelines,
    as_of: str,
    base: IRStatute | None = None,
    territory: str | None = None,
    query_type: Literal["governing", "in_force"] = "governing",
    label_norm: Callable[[str], str] | None = None,
    expires_as_of: str = "",
    migration_events: tuple[MigrationEvent, ...] = (),
    lineage_plan: MaterializationLineagePlan | None = None,
    admission_context: TimelineAbsenceAdmissionContext | None = None,
    version_index_account: TimelineVersionIndexAccount | None = None,
    required_effect_influence_account: (
        TimelineRequiredEffectInfluenceAccount | None
    ) = None,
    version_deltas: tuple[TimelineVersionDelta, ...] | None = None,
    *,
    _standalone_scope_end: StandaloneEventReplaceVersion | None = None,
    _scope_end_compilation_issues: tuple[TimelineIssue, ...] = (),
    _raw_query_observation: TimelineRawQueryObservation | TimelineRawQueryRejection | None = None,
    _receiving_subject: VerifiedParentReceivingSubject | None = None,
    _iter_seed_nodes: Callable[
        [IRStatute], tuple[tuple[LegalAddress, IRNode], ...]
    ] = _iter_timeline_base_seed_nodes,
    _admit_absences: Callable[..., None] = _admit_replay_bound_absences,
    _synthesized_addresses: set[LegalAddress] | None = None,
) -> MaterializationResult:
    """Reconstruct an IRStatute at a specific point in time.

    Uses overlay semantics: a deeper-path version overrides a shallower one.
    E.g. if §12 was replaced in 2020 and §12(2) amended in 2023, the result
    at 2023 is the 2020 §12 with the 2023 §12(2) content grafted in.

    Args:
        timelines:    Output of compile_timelines() or ingest_uk_snapshots().
        as_of:        Date string "YYYY-MM-DD".
        base:         Optional base IRStatute for statute-level metadata.
        territory:    Optional territory filter. When provided, version selection
                      only uses versions whose territory applicability admits the
                      requested scope.
        query_type:   "governing" (default) or "in_force".
                      See select_active_version() for semantics.
        expires_as_of: Separate expiry horizon for the ``v.expires`` check.
                      When empty, uses ``as_of``.
                      Use to split effective-date and expiry-date filtering —
                      e.g. ``official_consolidation`` mode uses effective=``9999-12-31``
                      but expiry=oracle-PIT so temporary sections active at the
                      oracle snapshot date are correctly included.
        migration_events: Explicit lineage migrations to apply when projecting
                      selected versions onto the address visible at ``as_of``.
        lineage_plan: Typed lineage plan for PIT materialization. When passed,
                      callers must not also pass bare ``migration_events``.
        admission_context: Complete compile-input operation context required to
                      authorize a selected ``content=None`` write. Without it,
                      absence is withheld and a blocking issue is emitted.
        version_index_account: Indexed write-family snapshot ownership. When
                      present, complete-subtree and sparse-overlay decisions
                      consume those typed facts instead of ``lawvm_*`` attrs.
        version_deltas: Actual returned versions for retained snapshot ownership.
                      Mutually exclusive with the explicit legacy index.
        required_effect_influence_account: Optional compile-produced
                      influence account. When present, PIT-1 classifies it
                      for this query. Active influence degrades the result
                      and does not change selected history. Omitted on the
                      default empty-contribution compile.

    Returns:
        A materialization result carrying the PIT statute and any explicit
        degradations caused by missing required scope.
    """
    if lineage_plan is not None and migration_events:
        raise ValueError("materialize_pit_ex accepts either lineage_plan or migration_events, not both")
    selection_migration_events: tuple[MigrationEvent, ...] = ()
    if lineage_plan is not None:
        if lineage_plan.mode == "rekeyed_only":
            # Addresses are already projected, but the typed events remain the
            # proof needed to distinguish incoming and outgoing occupants at a
            # same-wave renumber transit address.
            selection_migration_events = lineage_plan.migration_events
            migration_events = ()
        else:
            migration_events = lineage_plan.migration_events
    # Validate the query boundary even when the timeline universe is empty.
    # Empty input is still a typed PIT decision and must obey the same temporal
    # contract as a populated universe.
    _validate_selection_query(
        as_of=as_of,
        query_type=query_type,
        expires_as_of=expires_as_of,
    )
    expiry_horizon = expires_as_of or as_of

    def _projects_as_absent_under_detached_horizon(version: ProvisionVersion) -> bool:
        content = version.content
        if content is None:
            return False
        return content.attrs.get(_MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR) == "1"

    base_addresses: set[LegalAddress] = set()
    if base is not None:
        base_addresses = {
            address for address, _node in _iter_seed_nodes(base)
        }

    def _base_contains_path(path: tuple[tuple[str, str], ...]) -> bool:
        """Find a base-owned path, including unlabeled facets such as headings.

        The canonical timeline seed intentionally owns structural provisions,
        not presentation facets.  Materialization must nevertheless preserve a
        base facet when a temporary facet overlay expires; otherwise the
        temporary child would delete source-owned base presentation by absence.
        """
        if base is None:
            return False

        def contains(node: IRNode, remaining: tuple[tuple[str, str], ...]) -> bool:
            if not remaining:
                return True
            kind, label = remaining[0]
            for child in node.children:
                if child.label is None:
                    if child.kind.value == kind and not label and contains(child, remaining[1:]):
                        return True
                    if contains(child, remaining):
                        return True
                    continue
                if child.kind.value == kind and child.label == label and contains(child, remaining[1:]):
                    return True
            return False

        return contains(base.body, path) or any(
            contains(supplement, path) for supplement in base.supplements
        )
    # Step 1: active-version selection with explicit scope ambiguity tracking.
    degraded_dimensions: set[str] = set()
    selection_states: list[_MaterializationSelectionState] = []
    selection_issues: list[TimelineIssue] = []
    inactive_expiry_by_address: dict[LegalAddress, str] = {}
    inactive_temporary_expiry_by_address: dict[LegalAddress, str] = {}
    same_wave_transit_selections = (
        _same_wave_renumber_transit_selections(
            timelines,
            selection_migration_events,
            as_of_date=as_of,
        )
        if selection_migration_events
        else {}
    )
    same_wave_vacated_destination_selections = (
        _same_wave_renumber_vacated_destination_selections(
            timelines,
            selection_migration_events,
            as_of_date=as_of,
        )
        if selection_migration_events
        else {}
    )
    # Typed candidates are retained until the projected PIT address is known;
    # the typed account owns the absence decision and downstream
    # tombstone projection.
    temporary_expiry_candidates: list[TemporaryExpiryCandidate] = []
    for address, tl in timelines.items():
        selection = _select_active_version_ex_prevalidated(
            tl,
            as_of,
            query_type=query_type,
            territory=territory,
            expires_as_of=expires_as_of,
        )
        transit_selection = same_wave_transit_selections.get(address)
        if (
            transit_selection is not None
            and (
                selection.version is transit_selection.outgoing_tombstone
                or selection.selection_status == "ambiguous_equal_rank"
            )
        ):
            # The typed migration events prove that these two same-wave rows
            # belong to different lineages: the tombstone closes the pre-wave
            # occupant while the snapshot arrives from another address.  Apply
            # that exact proof before reporting generic equal-rank ambiguity so
            # the precedence guard remains live even when both structural rows
            # carry the same source-local operation sequence.
            pit_timeline: ProvisionTimeline = tl
            selection_timeline = dc_replace(
                pit_timeline,
                versions=tuple(
                    version
                    for version in pit_timeline.versions
                    if version is not transit_selection.outgoing_tombstone
                ),
            )
            incoming_selection = _select_active_version_ex_prevalidated(
                selection_timeline,
                as_of,
                query_type=query_type,
                territory=territory,
                expires_as_of=expires_as_of,
            )
            if incoming_selection.version is transit_selection.incoming_snapshot:
                selection = incoming_selection
                _record_timeline_issue(
                    selection_issues,
                    kind="same_wave_renumber_transit_lineage_selected",
                    message=(
                        "materialize_pit_ex: selected the exact incoming "
                        f"renumber snapshot at {address}; outgoing event "
                        f"{transit_selection.outgoing_event.event_id!r} closes "
                        "the pre-wave occupant rather than the incoming "
                        f"lineage proved by event "
                        f"{transit_selection.incoming_event.event_id!r}"
                    ),
                    address=address,
                    source_statute=transit_selection.incoming_event.source_statute,
                    witness_event_ids=(
                        transit_selection.incoming_event.event_id,
                        transit_selection.outgoing_event.event_id,
                    ),
                    witness_source_statutes=(
                        transit_selection.incoming_event.source_statute,
                    ),
                    witness_execution_dates=(
                        transit_selection.incoming_event.effective,
                    ),
                    emit_warnings=False,
                )
        vacated_destination_selection = (
            same_wave_vacated_destination_selections.get(address)
            if transit_selection is None
            else None
        )
        if (
            vacated_destination_selection is not None
            and (
                selection.version
                is vacated_destination_selection.vacating_tombstone
                or selection.selection_status == "ambiguous_equal_rank"
            )
        ):
            vacated_timeline: ProvisionTimeline = tl
            selection_timeline = dc_replace(
                vacated_timeline,
                versions=tuple(
                    version
                    for version in vacated_timeline.versions
                    if version
                    is not vacated_destination_selection.vacating_tombstone
                ),
            )
            incoming_selection = _select_active_version_ex_prevalidated(
                selection_timeline,
                as_of,
                query_type=query_type,
                territory=territory,
                expires_as_of=expires_as_of,
            )
            if (
                incoming_selection.version
                is vacated_destination_selection.incoming_snapshot
            ):
                selection = incoming_selection
                _record_timeline_issue(
                    selection_issues,
                    kind="same_wave_renumber_vacated_destination_selected",
                    message=(
                        "materialize_pit_ex: selected the exact incoming "
                        f"renumber snapshot at {address}; the other same-wave "
                        "row is the vacancy tombstone from the same source-local "
                        "operation group proved by event "
                        f"{vacated_destination_selection.incoming_event.event_id!r}"
                    ),
                    address=address,
                    source_statute=(
                        vacated_destination_selection.incoming_event.source_statute
                    ),
                    witness_event_ids=(
                        vacated_destination_selection.incoming_event.event_id,
                    ),
                    witness_source_statutes=(
                        vacated_destination_selection.incoming_event.source_statute,
                    ),
                    witness_execution_dates=(
                        vacated_destination_selection.incoming_event.effective,
                    ),
                    emit_warnings=False,
                )
        for conflict in selection.precedence_conflicts:
            if conflict.conflict_kind == "same_source_equal_rank":
                issue_kind: TimelineIssueKind = (
                    "equal_rank_same_source_selection_conflict"
                )
                conflict_summary = "same-source equal-rank"
                source_statute = conflict.source_statutes()[0]
            else:
                issue_kind = "cross_source_same_moment_selection_conflict"
                conflict_summary = "cross-source same-moment"
                source_statute = ""
            _record_timeline_issue(
                selection_issues,
                kind=issue_kind,
                message=(
                    "materialize_pit_ex: active version selection has "
                    f"{conflict.candidate_count} {conflict_summary} "
                    f"{conflict.variant_kind} candidates at effective "
                    f"{conflict.effective} enacted {conflict.enacted} "
                    f"from sources {conflict.source_statutes()!r} at source-local "
                    f"operation sequences {conflict.operation_sequences()!r}; "
                    "withholding the address because no precedence proof owns "
                    "a winner"
                ),
                address=address,
                source_statute=source_statute,
                witness_source_statutes=conflict.source_statutes(),
                witness_execution_dates=(conflict.effective, conflict.enacted),
                emit_warnings=False,
            )
        if selection.selection_status == "ambiguous_missing_scope":
            degraded_dimensions.update(selection.required_dimensions)
            _record_timeline_issue(
                selection_issues,
                kind="ambiguous_missing_scope",
                message=(
                    "materialize_pit_ex: omitted required scope prevents "
                    f"selection for {address}"
                ),
                address=address,
                emit_warnings=False,
            )
            selection_states.append(
                _MaterializationSelectionState(
                    address=address,
                    materialization_status="ambiguous_missing_scope",
                )
            )
            continue
        if selection.selection_status == "ambiguous_equal_rank":
            selection_states.append(
                _MaterializationSelectionState(
                    address=address,
                    materialization_status="ambiguous_equal_rank",
                )
            )
            continue
        if selection.version is not None:
            if (
                _projects_as_absent_under_detached_horizon(selection.version)
                and as_of > selection.version.effective
            ):
                selection_states.append(
                    _MaterializationSelectionState(
                        address=address,
                        materialization_status="inactive",
                    )
                )
                continue
            selection_states.append(
                _MaterializationSelectionState(
                    address=address,
                    materialization_status="selected",
                    version=selection.version,
                )
            )
            continue
        # Known but inactive — address has a timeline but no eligible version.
        # Emit tombstone so _overlay_on_container omits base content.
        expired_versions = [v for v in tl.versions if v.expires and v.expires <= expiry_horizon]
        if expired_versions:
            expired_temporary_versions = [
                v for v in expired_versions if v.variant_kind == "temporary"
            ]
            # Facets are intentionally absent from the canonical base timeline
            # index.  If an overlay-only facet expires and the base still owns
            # that path, omit the inactive override entirely so materialization
            # can retain the base facet instead of interpreting ``None`` as a
            # deletion.  This is scoped to all-temporary versions; a permanent
            # inactive version is still an explicit legal-state decision.
            if (
                expired_temporary_versions
                and len(expired_temporary_versions) == len(expired_versions)
                and address.path
                and address.path[-1][0] in {"heading", "num", "intro", "content"}
                and _base_contains_path(address.path)
            ):
                continue
            selection_states.append(
                _MaterializationSelectionState(
                    address=address,
                    materialization_status="inactive",
                )
            )
            inactive_expiry_by_address[address] = max(v.expires or "" for v in expired_versions)
            if expired_temporary_versions and len(expired_temporary_versions) == len(expired_versions):
                inactive_temporary_expiry_by_address[address] = max(v.expires or "" for v in expired_temporary_versions)
                # Every typed expired-temporary version remains in the candidate
                # population.  The account builder selects by intrinsic version
                # discriminators and records unsourced/conflicting rows instead
                # of letting iteration order mint an absence.
                temporary_expiry_candidates.extend(
                    TemporaryExpiryCandidate(
                        source_address=address,
                        projected_address=None,
                        version=version,
                    )
                    for version in expired_temporary_versions
                )

    detached_wave: tuple[MigrationEvent, ...] = ()
    if lineage_plan is not None and lineage_plan.mode != "raw_with_migrations":
        detached_wave = interacting_migration_events(lineage_plan.migration_events, as_of=as_of)
        if detached_wave:
            migration_events = tuple(event for event in migration_events if event not in detached_wave)
            selection_migration_events = tuple(event for event in selection_migration_events if event not in detached_wave)
    interacting = interacting_migration_events(migration_events, as_of=as_of)
    prewaves: list[MigrationPrewaveOccupancy] = []
    query_ownership: Mapping[LegalAddress, TimelineSnapshotOwnership] = {}
    events_by_date: dict[str, list[MigrationEvent]] = {}
    for event in interacting:
        events_by_date.setdefault(event.effective, []).append(event)
    for effective, wave in sorted(events_by_date.items()):
        prior = None
        synthesized: set[LegalAddress] = set()
        # A previous move in the same region needs verified assignment
        # history. An independently addressed region has the same pre-wave
        # occupants with or without those earlier moves.
        try:
            wave_date = date.fromisoformat(effective)
        except ValueError:
            wave_date = None
        if (
            base is not None
            and wave_date is not None
            and wave_date > date.min
            and wave_date.isoformat() == effective
        ):
            before_wave = (wave_date - timedelta(days=1)).isoformat()
            prior = _materialize_pit_ex_captured(
                timelines, before_wave, base=base, territory=territory,
                query_type=query_type, label_norm=label_norm,
                expires_as_of=expires_as_of and min(expires_as_of, before_wave),
                admission_context=admission_context,
                version_index_account=version_index_account,
                required_effect_influence_account=required_effect_influence_account,
                version_deltas=version_deltas, _iter_seed_nodes=_iter_seed_nodes,
                _admit_absences=_admit_absences,
                _synthesized_addresses=synthesized,
            )
        prewaves.append(MigrationPrewaveOccupancy.observe(
            tuple(wave), prior, synthesized - base_addresses, base_addresses,
            earlier_events=tuple(
                event for event in migration_events
                if event.from_address != event.to_address and (not event.effective or event.effective < effective)
            ),
        ))
    first_observed = min((cut.enclosing_wave[0].effective for cut in prewaves if cut.visible is not None), default=None)
    if first_observed is not None:
        newer_selected = {
            state.address: state.version for state in selection_states
            if state.version is not None and state.version.effective > first_observed
        }
        if newer_selected:
            query_ownership = selected_timeline_snapshot_ownership(
                newer_selected,
                version_index_account=version_index_account,
                version_deltas=version_deltas,
                timelines=timelines,
            )
    materialization_projection = _project_materialization_selection_states(
        selection_states,
        migration_events,
        as_of=as_of,
        source_suppression_events=selection_migration_events,
        timeline_issue_sink=selection_issues,
        prewaves=prewaves,
        query_ownership=query_ownership,
    )
    # Projection owns frozen maps; enrichment owns mutable working copies.
    active = dict(materialization_projection.active)
    active_versions = dict(materialization_projection.active_versions)
    _admit_absences(
        active,
        active_versions,
        as_of=as_of,
        migration_events=(*migration_events, *selection_migration_events),
        admission_context=admission_context,
        timeline_issue_sink=selection_issues,
    )
    ambiguous_address_tuple = tuple(dict.fromkeys((
        *materialization_projection.ambiguous_addresses,
        *withhold_detached_migration_scopes(active, active_versions, detached_wave, selection_issues),
    )))
    lineage_branch_addresses = {
        issue.address
        for issue in selection_issues
        if issue.kind == "ambiguous_migration_branch" and issue.address is not None
    }
    projected_auxiliary_addresses: dict[LegalAddress, LegalAddress | None] = {}

    def _project_auxiliary_address(address: LegalAddress) -> LegalAddress | None:
        """Project expiry metadata without turning a lineage branch into a crash."""

        if address in projected_auxiliary_addresses:
            return projected_auxiliary_addresses[address]
        try:
            projected = _current_address_from_migration_events(
                address,
                migration_events,
                as_of_date=as_of,
                address_prefix_matches=_address_prefix_matches,
            )
        except (LineageBranchAmbiguityError, LineageCycleError) as exc:
            if address not in lineage_branch_addresses:
                lineage_branch_addresses.add(address)
                _record_timeline_issue(
                    selection_issues,
                    kind="ambiguous_migration_branch",
                    message=str(exc),
                    address=address,
                )
            projected = None
        projected_auxiliary_addresses[address] = projected
        return projected

    inactive_expiry_by_projected_address: dict[LegalAddress, str] = {}
    inactive_temporary_expiry_by_projected_address: dict[LegalAddress, str] = {}
    for address, expiry in inactive_expiry_by_address.items():
        projected_address = (
            _project_auxiliary_address(address)
            if migration_events
            else address
        )
        if projected_address is None:
            continue
        current_expiry = (
            inactive_expiry_by_projected_address.get(projected_address) or ""
        )
        if expiry > current_expiry:
            inactive_expiry_by_projected_address[projected_address] = expiry
    for address, expiry in inactive_temporary_expiry_by_address.items():
        projected_address = (
            _project_auxiliary_address(address)
            if migration_events
            else address
        )
        if projected_address is None:
            continue
        current_expiry = (
            inactive_temporary_expiry_by_projected_address.get(projected_address) or ""
        )
        if expiry > current_expiry:
            inactive_temporary_expiry_by_projected_address[projected_address] = expiry
    projected_temporary_expiry_candidates = tuple(
        TemporaryExpiryCandidate(
            source_address=candidate.source_address,
            projected_address=(
                _project_auxiliary_address(candidate.source_address)
                if migration_events
                else candidate.source_address
            ),
            version=candidate.version,
        )
        for candidate in temporary_expiry_candidates
    )
    title_address = statute_title_address()
    title = base.title if base else ""
    title_content = active.pop(title_address, None)
    active_versions.pop(title_address, None)
    if title_content is not None:
        title = title_content.text
    ambiguous_addresses = list(ambiguous_address_tuple)
    issues: list[TimelineIssue] = selection_issues
    if base is None:
        # A base-less materialization is a supported reconstruction mode, but
        # it cannot prove the identity of the resulting statute container. The
        # historical ``unknown/unknown`` placeholder remains for compatibility;
        # account for it as an observation with the source statutes that were
        # actually available on the timeline versions, so projections never
        # mistake the placeholder for authoritative identity.
        witness_source_statutes = tuple(
            sorted(
                {
                    version.source.statute_id
                    for timeline in timelines.values()
                    for version in timeline.versions
                    if version.source is not None and version.source.statute_id
                }
            )
        )
        issues.append(
            TimelineIssue(
                kind="missing_materialization_base_identity",
                message=(
                    "materialize_pit_ex reconstructed a PIT tree without a base "
                    "statute identity; statute_id='unknown/unknown' is a compatibility "
                    "placeholder and is not source authority"
                ),
                witness_source_statutes=witness_source_statutes,
            )
        )
    owned_selection_ambiguities = {
        issue.address
        for issue in selection_issues
        if issue.kind
        in {
            "ambiguous_missing_scope",
            "equal_rank_same_source_selection_conflict",
            "cross_source_same_moment_selection_conflict",
        }
    }
    owned_selection_ambiguities.update(lineage_branch_addresses)
    for address in ambiguous_addresses:
        if address in owned_selection_ambiguities:
            continue
        issues.append(
            TimelineIssue(
                kind="ambiguous_projection_collision",
                message=(
                    "materialize_pit_ex: multiple selected lineages project to "
                    f"{address} without a migration precedence proof; the "
                    "projected address is withheld"
                ),
                address=address,
            )
        )

    # Step 1b: Remove child-level entries superseded by a parent replacement.
    # When a section is replaced wholesale (e.g. at 2020), base-seeded child
    # entries (e.g. paragraph:1 from 0000) should NOT be grafted into the new
    # section content.  Only child entries newer than the parent replacement
    # should survive (e.g. a 2023 subsection amendment on the 2020 section).
    # Newness is determined by (effective, enacted); this preserves equal-effective
    # overrides where a later-enacted parent replaces stale child content.
    snapshot_ownership = selected_timeline_snapshot_ownership(
        active_versions,
        version_index_account=version_index_account,
        version_deltas=version_deltas,
        timelines=timelines,
    )

    def _parent_snapshot_ownership(
        parent_addr: LegalAddress,
    ) -> TimelineSnapshotOwnership:
        fact = snapshot_ownership.get(parent_addr)
        if fact is None:
            return TimelineSnapshotOwnership.NODE_ONLY
        return fact

    superseded: dict[LegalAddress, str] = {}

    def _mark_superseded(addr: LegalAddress, reason: str) -> None:
        superseded.setdefault(addr, reason)

    def _parent_content_masks_child(
        content: IRNode,
        parent_addr: LegalAddress,
        child_addr: LegalAddress,
        *,
        active_descendant: bool = False,
    ) -> bool:
        if content.attrs.get(STRUCTURAL_RENUMBER_SNAPSHOT_ATTR) == "1":
            return False
        parent_leaf = parent_addr.leaf_kind()
        if parent_leaf not in {"chapter", "part", "section"}:
            return True

        relative_path = child_addr.path[len(parent_addr.path) :]
        if not relative_path:
            return True

        child_kinds = _PARENT_STRUCTURAL_CHILD_KINDS[parent_leaf]
        has_structural_children = False
        for child in content.children:
            if child.label and child.kind in child_kinds:
                has_structural_children = True
                break
        if parent_leaf == "section":
            if (
                _parent_snapshot_ownership(parent_addr)
                is TimelineSnapshotOwnership.COMPLETE_SUBTREE
            ):
                return True
            # A newer section root masks only the child addresses it actually
            # carries. Older subsection/item timelines that are absent from the
            # replacement payload must survive and be reattached during
            # materialization.
            if not has_structural_children:
                return parent_addr in base_addresses
        if parent_leaf in {"chapter", "part"} and not has_structural_children:
            return parent_addr in base_addresses
        if active_descendant and parent_leaf in {"chapter", "part"}:
            return (
                _parent_snapshot_ownership(parent_addr)
                is TimelineSnapshotOwnership.COMPLETE_SUBTREE
            )

        node = content
        traversed_sparse_preserved_tail = False
        for kind_name, label in relative_path:
            found_child = None
            expected_kind = _IR_NODE_KIND_BY_VALUE.get(kind_name)
            if expected_kind is None:
                for candidate in node.children:
                    if candidate.kind.value == kind_name and candidate.label == label:
                        found_child = candidate
                        break
            else:
                for candidate in node.children:
                    if candidate.kind is expected_kind and candidate.label == label:
                        found_child = candidate
                        break
            if found_child is None:
                return False
            if found_child.attrs.get(_SPARSE_PRESERVED_TAIL_ATTR) == "1":
                traversed_sparse_preserved_tail = True
            node = found_child
        if (
            parent_leaf == "section"
            and _parent_snapshot_ownership(parent_addr)
            is TimelineSnapshotOwnership.SPARSE_OVERLAY
            and node.attrs.get("lawvm_repeal_placeholder") != "1"
            and (traversed_sparse_preserved_tail or not irnode_to_text(node).strip())
        ):
            return False
        return True

    def _same_source_section_snapshot_masks_child(
        parent_v: ProvisionVersion,
        parent_addr: LegalAddress,
        child_v: ProvisionVersion,
    ) -> bool:
        if parent_addr.leaf_kind() != "section" or parent_v.content is None:
            return False
        if (
            parent_v.effective != child_v.effective
            or parent_v.enacted != child_v.enacted
        ):
            return False
        parent_source = (
            parent_v.source.statute_id if parent_v.source is not None else ""
        )
        child_source = (
            child_v.source.statute_id if child_v.source is not None else ""
        )
        if not parent_source or parent_source != child_source:
            return False
        return (
            parent_v.operation_sequence >= child_v.operation_sequence
            and any(
                child.kind.value in {"subsection", "item"} and child.label
                for child in parent_v.content.children
            )
        )

    def _same_source_definition_parent_snapshot_masks_child(
        parent_v: ProvisionVersion,
        parent_addr: LegalAddress,
        child_addr: LegalAddress,
        child_v: ProvisionVersion,
    ) -> bool:
        """Mask an absent same-date definition child from a typed parent snapshot.

        The UK definition-child deletion lane stamps a subsection snapshot only
        after its typed selector and Definition payload prove the named child is
        absent.  Equal-date lower parents are therefore allowed to own that
        negative space, but only for the same source and an ordered operation;
        carried children remain independently represented in the payload.
        """

        if (
            parent_addr.leaf_kind() != "subsection"
            or parent_v.content is None
            or _parent_snapshot_ownership(parent_addr)
            is not TimelineSnapshotOwnership.COMPLETE_SUBTREE
            or parent_v.effective != child_v.effective
            or parent_v.enacted != child_v.enacted
        ):
            return False
        parent_source = parent_v.source.statute_id if parent_v.source is not None else ""
        child_source = child_v.source.statute_id if child_v.source is not None else ""
        if not parent_source or parent_source != child_source:
            return False
        if parent_v.operation_sequence < child_v.operation_sequence:
            return False
        relative_path = child_addr.path[len(parent_addr.path) :]
        if not relative_path:
            return False
        node = parent_v.content
        for kind, label in relative_path:
            expected_kind = _IR_NODE_KIND_BY_VALUE.get(kind)
            found = next(
                (
                    child
                    for child in node.children
                    if (child.kind is expected_kind if expected_kind is not None else child.kind.value == kind)
                    and child.label == label
                ),
                None,
            )
            if found is None:
                return True
            node = found
        return False

    for addr in list(active):
        if addr in materialization_projection.migration_arrivals:
            # These are arrivals into the earlier selected forest. Its older
            # snapshot cannot close the space opened by the dated move.
            continue
        parent = addr.parent()
        ancestors: list[LegalAddress] = []
        while parent is not None:
            ancestors.append(parent)
            parent = parent.parent()
        for parent_addr in ancestors:
            parent_v = active_versions.get(parent_addr)
            child_v = active_versions.get(addr)
            if active.get(addr) is None and child_v is None:
                # Known-but-inactive descendant timelines are negative space from
                # older state. When a selected section/chapter/part snapshot
                # carries that exact descendant path, the inactive descendant
                # must not erase newer embedded payload during overlay. A later
                # child expiry still wins: it is an explicit deletion of stale
                # carried content.
                inactive_expiry = (
                    inactive_expiry_by_projected_address.get(addr) or ""
                )
                if (
                    inactive_expiry
                    and parent_addr.leaf_kind() in {"section", "chapter", "part"}
                    and parent_v
                    and parent_v.content is not None
                    and parent_v.effective > inactive_expiry
                    and _parent_content_masks_child(
                        parent_v.content,
                        parent_addr,
                        addr,
                    )
                ):
                    _mark_superseded(addr, "parent_snapshot_masks_descendant")
                    break
                temporary_expiry = (
                    inactive_temporary_expiry_by_projected_address.get(addr) or ""
                )
                if (
                    temporary_expiry
                    and (_standalone_scope_end is None or addr != _standalone_scope_end.address)
                    and parent_addr.leaf_kind() in {"section", "chapter", "part"}
                    and parent_v
                    and parent_v.variant_kind == "permanent"
                    and parent_v.content is not None
                    # A permanent parent selected from before the temporary
                    # overlay is the background restored at expiry. At the exact
                    # boundary, only a source-authored complete parent snapshot
                    # proves a positive handoff; a sparse/carried parent must
                    # not turn temporary expiry into implicit re-enactment.
                    and (
                        parent_v.effective < temporary_expiry
                        or (
                            parent_v.effective == temporary_expiry
                            and parent_v.source is not None
                            and _parent_snapshot_ownership(parent_addr)
                            is TimelineSnapshotOwnership.COMPLETE_SUBTREE
                        )
                    )
                    and _parent_content_masks_child(
                        parent_v.content,
                        parent_addr,
                        addr,
                    )
                ):
                    _mark_superseded(addr, "parent_snapshot_masks_descendant")
                    break
                continue
            if not parent_v or not child_v:
                continue
            if parent_v.content is None:
                if _descendant_is_at_or_before_ancestor(parent_v, child_v):
                    _mark_superseded(addr, "parent_snapshot_masks_descendant")
                    break
                continue
            if child_v.content is None:
                # A selected tombstone is an explicit deletion overlay, but it
                # is not timeless negative space.  A later exact parent
                # replacement that explicitly carries this descendant
                # re-enacts it and therefore supersedes the older tombstone.
                # Conversely, an equal/newer child tombstone still cuts stale
                # content out of the parent snapshot.
                if (
                    _parent_content_masks_child(
                        parent_v.content,
                        parent_addr,
                        addr,
                        active_descendant=True,
                    )
                    and (parent_v.effective, parent_v.enacted)
                    > (child_v.effective, child_v.enacted)
                ):
                    _mark_superseded(addr, "parent_snapshot_masks_descendant")
                    break
                continue
            if _content_is_repeal_placeholder(child_v.content):
                # A complete parent owns its omitted-child negative space.
                # Rehydrating a same-or-older repeal placeholder (2010/76
                # chapter 7 §3 after 2021/674) puts a shell back into PIT.
                # Sparse parents still keep the child placeholder visible.
                if (
                    _parent_snapshot_ownership(parent_addr)
                    is TimelineSnapshotOwnership.COMPLETE_SUBTREE
                    and (parent_v.effective, parent_v.enacted)
                    >= (child_v.effective, child_v.enacted)
                ):
                    _mark_superseded(addr, "parent_snapshot_masks_descendant")
                    break
                continue
            if (
                (
                    _parent_content_masks_child(
                        parent_v.content,
                        parent_addr,
                        addr,
                        active_descendant=True,
                    )
                    and parent_v.effective > child_v.effective
                )
                or (
                    _parent_content_masks_child(
                        parent_v.content,
                        parent_addr,
                        addr,
                        active_descendant=True,
                    )
                    and parent_v.effective == child_v.effective
                    and parent_v.enacted > child_v.enacted
                )
                or (
                    parent_v.effective == child_v.effective
                    and _same_source_section_snapshot_masks_child(
                        parent_v,
                        parent_addr,
                        child_v,
                    )
                )
                or (
                    parent_v.effective == child_v.effective
                    and _same_source_definition_parent_snapshot_masks_child(
                        parent_v,
                        parent_addr,
                        addr,
                        child_v,
                    )
                )
            ):
                _mark_superseded(addr, "parent_snapshot_masks_descendant")
                break
    # Shared section labels are not a snapshot relation. A body address and a
    # qualified or deeper address stay where they were selected unless an
    # explicit migration projects one onto the other. A body tombstone stays
    # in the active set so the base node cannot leak back.
    pre_filter_selected_addresses = set(active_versions)

    def _filter_selected_address(addr: LegalAddress, reason: str) -> None:
        if addr not in active and addr not in active_versions:
            return
        if addr in pre_filter_selected_addresses:
            _record_timeline_issue(
                issues,
                kind="selected_address_filtered_from_active_set",
                message=(
                    "materialize_pit_ex: filtered selected address "
                    f"{addr} from the PIT active set ({reason}); "
                    "the removal is a filter receipt, not a tombstone"
                ),
                address=addr,
                emit_warnings=False,
            )
        active.pop(addr, None)
        active_versions.pop(addr, None)

    for addr in sorted(superseded, key=legal_address_sort_key):
        _filter_selected_address(addr, superseded[addr])

    # Step 1d: Temporary-ancestor subtree masking.
    # If a temporary ancestor is active, background descendants must be hidden —
    # the temporary content is self-contained and should not have older
    # permanent child state grafted into it. Later permanent child amendments
    # are foreground state transitions and must still overlay the active
    # temporary ancestor.
    temp_ancestors: set[LegalAddress] = set()
    for addr, ver in active_versions.items():
        if ver.variant_kind == "temporary":
            temp_ancestors.add(addr)
    if temp_ancestors:
        masked: set[LegalAddress] = set()
        for addr, ver in active_versions.items():
            if ver.variant_kind != "permanent":
                continue
            # Check if any prefix of this address is a temporary ancestor
            ancestor_addr = addr.parent()
            while ancestor_addr is not None:
                if ancestor_addr not in temp_ancestors:
                    ancestor_addr = ancestor_addr.parent()
                    continue
                ancestor_version = active_versions.get(ancestor_addr)
                if ancestor_version is None:
                    ancestor_addr = ancestor_addr.parent()
                    continue
                if _descendant_is_at_or_before_ancestor(ancestor_version, ver):
                    masked.add(addr)
                    break
                ancestor_addr = ancestor_addr.parent()
        for addr in sorted(masked, key=legal_address_sort_key):
            _filter_selected_address(
                addr,
                "temporary_ancestor_masks_permanent_descendant",
            )

    if _standalone_scope_end is not None:
        end_address = _standalone_scope_end.address
        # These rows were checked as unchanged base descendants of the ended
        # occurrence. They cannot bring the ended ancestor back into the tree.
        ended_descendants = [
            addr for addr in active_versions if addr != end_address and addr.has_prefix(end_address)
        ]
        for addr in sorted(ended_descendants, key=legal_address_sort_key):
            _filter_selected_address(addr, "applied_standalone_scope_end")
        issues.extend(issue for issue in _scope_end_compilation_issues if issue.blocking)

    # Step 2-3: Build body by overlaying onto base (preserves unlabeled nodes)
    # or reconstructing from timeline entries when no base is available.
    # Body and supplement assembly receive disjoint address maps. The seed
    # root is the compartment the base owns; a one-segment supplement is not
    # a body candidate, and a body node is not dropped because its kind also
    # occurs in the supplements.
    body_active = {
        address: node for address, node in active.items() if address.root is None
    }
    body_versions = {
        address: version
        for address, version in active_versions.items()
        if address.root is None
    }
    supplement_active = {
        address: node
        for address, node in active.items()
        if address.root == STATUTE_SUPPLEMENTS_ROOT_LABEL
    }
    body = _materialize_body(
        body_active,
        body_versions,
        base,
        label_norm=label_norm,
        issue_sink=issues,
        emit_warnings=False,
        record_issue=_record_timeline_issue,
        snapshot_ownership=snapshot_ownership,
        migration_arrivals=materialization_projection.migration_arrivals,
        synthesized_addresses=_synthesized_addresses,
    )
    supplements = _materialize_root_nodes(
        list(base.supplements) if base else [],
        _top_level_supplement_active(
            supplement_active,
            base=base,
            body_top_level_kinds=_BODY_TOP_LEVEL_KINDS,
        ),
        root=STATUTE_SUPPLEMENTS_ROOT_LABEL,
        label_norm=label_norm,
        issue_sink=issues,
        emit_warnings=False,
        record_issue=_record_timeline_issue,
        snapshot_ownership=snapshot_ownership,
        migration_arrivals=materialization_projection.migration_arrivals,
    )

    statute_id = base.statute_id if base else "unknown/unknown"
    metadata: dict[str, JsonValue] = dict(base.metadata) if base else {}
    metadata["materialized_as_of"] = as_of
    materialization_status: MaterializationStatus = "materialized"
    if degraded_dimensions:
        materialization_status = "degraded_missing_scope"
        metadata["materialization_status"] = materialization_status
        metadata["required_scope_dimensions"] = list(sorted(degraded_dimensions))
        metadata["ambiguous_scope_addresses"] = [
            legal_address_identity_token(address)
            for address in sorted(ambiguous_addresses, key=legal_address_sort_key)
        ]
    elif any(issue.blocking for issue in issues):
        materialization_status = "degraded_timeline_issues"
        metadata["materialization_status"] = materialization_status
        metadata["timeline_issue_rule_ids"] = tuple(issue.rule_id for issue in issues if issue.blocking)

    statute = IRStatute(
        statute_id=statute_id,
        title=title,
        body=body,
        supplements=supplements,
        metadata=metadata,
    )
    repeal_tombstones = _collect_tombstones(active, active_versions)

    # Expiry accounting keeps the address compartment already on the key.
    # A body node and a supplement node of the same kind stay distinct;
    # node kind is not a compartment.
    presence_repeal_addresses = tuple(tomb.address for tomb in repeal_tombstones)
    temporary_expiry_account = build_temporary_expiry_presence_account(
        work_id=statute_id,
        as_of=as_of,
        expiry_horizon=expiry_horizon,
        query_type=query_type,
        territory=territory,
        candidates=projected_temporary_expiry_candidates,
        active=active,
        active_versions=active_versions,
        already_tombstoned=presence_repeal_addresses,
        scope_end=_standalone_scope_end,
    )
    temporary_expiry_check = check_temporary_expiry_presence_account(
        temporary_expiry_account,
        subject=TemporaryExpiryPresenceSubject(
            work_id=statute_id,
            as_of=as_of,
            expiry_horizon=expiry_horizon,
            query_type=query_type,
            territory=territory,
        ),
        timelines=timelines,
        materialized=statute,
        repeal_tombstone_addresses=presence_repeal_addresses,
        migration_events=migration_events,
        scope_end=_standalone_scope_end,
    )
    temporary_expiry_tombstones: tuple[TombstoneRecord, ...] = ()
    if temporary_expiry_account.complete() and temporary_expiry_check.valid:
        temporary_expiry_tombstones = temporary_expiry_account.to_tombstone_records()
    else:
        if temporary_expiry_check.projectable_row_ids:
            temporary_expiry_tombstones = temporary_expiry_account.to_tombstone_records(
                row_ids=temporary_expiry_check.projectable_row_ids,
            )
        _record_timeline_issue(
            issues,
            kind="temporary_expiry_presence_account_invalid",
            message=(
                "materialize_pit_ex: temporary-expiry presence account is not "
                f"execution-complete ({temporary_expiry_check.issue_codes!r})"
            ),
            source_statute=statute_id,
            emit_warnings=False,
        )
        materialization_status = "degraded_timeline_issues"
        metadata = dict(statute.metadata)
        metadata["materialization_status"] = materialization_status
        metadata["timeline_issue_rule_ids"] = tuple(
            issue.rule_id for issue in issues if issue.blocking
        )
        statute = IRStatute(
            statute_id=statute.statute_id,
            title=statute.title,
            body=statute.body,
            supplements=statute.supplements,
            metadata=metadata,
        )
    statute, materialization_status = _apply_pit1_influence_classification(
        issues=issues,
        statute=statute,
        materialization_status=materialization_status,
        as_of=as_of,
        query_type=query_type,
        base=base,
        account=required_effect_influence_account,
    )
    return MaterializationResult(
        materialization_status=materialization_status,
        statute=statute,
        raw_query_observation=_raw_query_observation,
        receiving_subject=_receiving_subject,
        required_dimensions=tuple(sorted(degraded_dimensions)),
        ambiguous_addresses=tuple(sorted(ambiguous_addresses, key=legal_address_sort_key)),
        issues=tuple(issues),
        certificate=MaterializationCoverage(
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            selected_address_count=len(active_versions),
            ambiguous_address_count=len(ambiguous_addresses),
            required_dimensions=tuple(sorted(degraded_dimensions)),
        ),
        tombstones=tuple(
            sorted(
                (*repeal_tombstones, *temporary_expiry_tombstones),
                key=lambda tomb: legal_address_sort_key(tomb.address),
            )
        ),
        temporary_expiry_presence_account=(
            temporary_expiry_account
            if projected_temporary_expiry_candidates
            else None
        ),
    )


# ---------------------------------------------------------------------------
# Phase 8: query functions
# ---------------------------------------------------------------------------


def diff_statute(
    timelines: Timelines,
    date1: str,
    date2: str,
) -> dict[LegalAddress, tuple[ProvisionVersion | None, ProvisionVersion | None]]:
    """Find all provisions that changed between two dates."""
    return _diff_statute(
        timelines,
        date1,
        date2,
        select_active_version_ex_fn=select_active_version_ex,
    )


def current_address_from_migration_events(
    original_address: LegalAddress,
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str = "",
) -> LegalAddress:
    return _current_address_from_migration_events(
        original_address,
        migration_events,
        as_of_date=as_of_date,
        address_prefix_matches=_address_prefix_matches,
    )


def _lineage_address_chain(
    original_address: LegalAddress,
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str = "",
) -> tuple[LegalAddress, ...]:
    return _lineage_address_chain_helper(
        original_address,
        migration_events,
        as_of_date=as_of_date,
        address_prefix_matches=_address_prefix_matches,
    )


def _lineage_segments(
    original_address: LegalAddress,
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str = "",
):
    return _lineage_segments_helper(
        original_address,
        migration_events,
        as_of_date=as_of_date,
        address_prefix_matches=_address_prefix_matches,
    )


def provision_lineage(
    timelines: Timelines,
    address: LegalAddress,
    *,
    migration_events: tuple[MigrationEvent, ...] = (),
    as_of_date: str = "",
) -> list[ProvisionVersion]:
    """Return the complete version history of a provision, oldest first."""
    return _provision_lineage(
        timelines,
        address,
        migration_events=migration_events,
        as_of_date=as_of_date,
        lineage_segments_fn=_lineage_segments,
    )


def affecting_acts(
    timelines: Timelines,
    address: LegalAddress,
) -> list[str]:
    """Return statute_ids of all acts that affected a given provision."""
    return _affecting_acts(timelines, address)


def modified_by_act(
    timelines: Timelines,
    source_statute_id: str,
) -> list[LegalAddress]:
    """Return all addresses with at least one version sourced from source_statute_id.

    Inverse of affecting_acts(). Answers: "What provisions did amendment act Y modify?"
    Useful for: cross-statute impact analysis, change certificates, diff rendering.

    Args:
        timelines:          Output of compile_timelines() or ingest_uk_snapshots().
        source_statute_id:  The amending statute ID to query (e.g. "2017/794").

    Returns:
        List of LegalAddresses modified by that act, in address path order.
    """
    return _modified_by_act(timelines, source_statute_id)
