"""Typed replay/materialization products for the Finnish frontend."""

from collections import Counter
from collections.abc import Mapping
import hashlib
from dataclasses import dataclass, field, replace as dc_replace
from functools import lru_cache
from typing import TYPE_CHECKING, Any, ClassVar, Literal, cast
from collections.abc import Callable, Sequence

from lawvm.contracts import WireValue
from lawvm.core.effect_lifecycle import (
    EffectLifecycleEvent,
    EffectRef,
    EffectRelation,
    lower_lifecycle_event_to_temporal_event,
    validate_effect_graph_closure,
    validate_effect_graph_unique_ids,
)
from lawvm.core.frozen_values import FrozenDiagnosticValue
from lawvm.finland.effect_terminal_account import (
    FiSvEffectTerminal,
    FiSvEffectTerminalCoverage,
)
from lawvm.finland.parent_compiler_preparation import (
    MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR,
    MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_TAG,
    apply_detached_horizon_absent_mark,
    classify_parent_operation_preparation,
    normalize_one_repeal_op_source,
)
from lawvm.core.regex_safety import compile_classifier_regex

_normalize_one_repeal_op_source = normalize_one_repeal_op_source
_MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR = (
    MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR
)
_MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_TAG = (
    MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_TAG
)
from lawvm.core.compile_result import SourcePathology
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.identity_ledger import IdentityLedger
from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.provenance import MigrationEvent
from lawvm.core.ir import (
    CommittedContributionWriteOrigin,
    IRNode,
    IRStatute,
    LegalAddress,
    build_legal_operation_without_scope_confidence,
)
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.ir import LegalOperation
from lawvm.core.ir import ProvisionTimeline
from lawvm.core.ir import ProvisionVersion
from lawvm.core.invariant_profiles import TreeInvariantProfile
from lawvm.core.invariant_profiles import collect_tree_invariant_violations
from lawvm.core.invariant_profiles import project_tree_invariant_dicts
from lawvm.core.invariant_detectors import run_label_normalization_collision_detector
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.source_locator import SourceLocator
from lawvm.core.temporal import (
    FIXED_DATE_KIND,
    ActivationRule,
    TemporalEvent,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.core.timeline_lineage import (
    MaterializationLineageBridgeClassification,
    assert_acyclic as _assert_lineage_acyclic,
    classify_materialization_lineage_bridge,
    choose_materialization_lineage_decision,
    prefix_migration_event_signatures,
    replace_address_prefix,
    MigrationRekeySkip,
    RekeyedTimelines,
    rekey_timelines_with_migration_events as _core_rekey_timelines_with_migration_events,
)
from lawvm.core.filter_result import FilterResult, RejectedItem
from lawvm.core.timeline_results import (
    GenesisInitialHistory,
    MaterializationCoverage,
    MaterializationLineageDecision,
    MaterializationLineagePlan,
    TimelineAbsenceAdmissionContext,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCheckedHistoryZeroWaveRetainedInfluenceAccount,
    TimelineCheckedHistoryComposition,
    TimelineCheckedHistoryCompositionExpectedPopulation,
    TimelineCheckedHistoryCompositionRunInput,
    TimelineCheckedHistorySiblingSourceNegative,
    TimelineParentCompositionProcessTerminal,
    TimelineHistoryCompositionOrdinaryInterval,
    TimelineOrdinaryHistoryComposition,
    TimelineOrdinaryHistoryCompositionExpectedPopulation,
    TimelineOrdinaryHistoryCompositionRetainedSourceAccount,
    TimelineParentCompositionReceivingInput,
    TimelineParentCompilerInputRelation,
    TimelineParentInputOccurrenceDisposition,
    TimelineParentOperationInputOccurrence,
    TimelineParentTemporalEventInputOccurrence,
    TimelineParentMigrationInputOccurrence,
    TimelineIssue,
    TimelineRequiredEffectInfluenceAccount,
    VerifiedParentReceivingSubject,
    Timelines,
    TombstoneRecord,
)
from lawvm.core.timeline_addresses import (
    STRUCTURAL_RENUMBER_SNAPSHOT_ATTR,
    _retarget_version_content,
    legal_address_identity_token,
    legal_address_sort_key,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.core.timeline_selection import (
    TimelineRawQueryObservation, TimelineRawQueryRejection, timeline_raw_query_operand_roots,
)
from lawvm.substrate.timeline_selection_account import (
    TimelineSelectionPopulation,
    TimelineSelectionTimelineInput,
)
from lawvm.core.tree_ops import (
    TreeInvariantViolation,
    _kind_str,
    check_invariants,
    default_label_sort_key,
    find_provisions_parent as _find_provisions_parent,
    insert_sorted as _insert_sorted,
    remove_at as _remove_at,
    resolve as _tops_resolve,
    resort_children as _resort_children,
)
from lawvm.replay_adjudication import SourceAdjudication
from lawvm.finland.apply_tree_closure import assert_tree_authority_closure
from lawvm.finland._receipt_path_norm import (
    _project_fi_semantic_address_to_ir_storage,
)
from lawvm.finland.apply_ir_ops import (
    _strip_redundant_paragraph_label_prefixes_ir,
    _strip_standalone_subsection_item_prefixes_ir,
)
from lawvm.finland.helpers import _norm_num_token, fi_label_norm
from lawvm.finland.op_provenance import RecognizerId
from lawvm.finland.source_model import strip_expression_payload_projection_markers
from lawvm.finland.source_language import (
    FI_ITEM_SCOPED_TARGET_VERSION_DEPENDENCY_RULE_ID,
)
from lawvm.finland.post_process import _canonicalize_section_shell_order
from lawvm.finland.tree_invariant_allowances import (
    base_final_provisions_section_labels,
    is_base_authored_final_provisions_section_violation,
    is_terminal_fi_commencement_section_violation,
)

if TYPE_CHECKING:
    from lawvm.core.address_closed_legal_state import AddressClosedLegalStateValue
    from lawvm.core.observed_write_audit import ObservedWriteAudit
    from lawvm.core.source_read_result import SourceReadResult
    from lawvm.core.timeline_occurrence import TimelineProducedVersionRow
    from lawvm.core.address_occupancy_legal_state import AddressOccupancyLegalStateValueV1
    from lawvm.core.address_occupancy_materialization import (
        AddressOccupancyMaterializationCompleted,
        AddressOccupancyMaterializationOutcome,
    )
    from lawvm.core.selected_legal_state_cut import MaterializationCompleted, SelectedLegalStateRequest
    from lawvm.core.timeline_results import (
        TimelineCompilationResult,
        TimelineCommittedVersionInput,
        VerifiedTimelineCompilation,
    )
    from lawvm.finland.source_revision_physical_occurrence import FinlandSourceRevisionPhysicalOccurrence
    from lawvm.finland.enactment_genesis.account import (
        InterpretationResidualWitnessRow,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        GenesisBaseSeedProjectionReceipt,
    )
    from lawvm.finland.fixed_term_expiry import FixedTermExtraction
    from lawvm.finland.transparent_direct_section_family_assembly import (
        DocumentaryOutsideValueResidual,
        _CheckedDatedCutCustody,
    )
    from lawvm.finland.ops import LawLevelTextPatchApplyObservation
    from lawvm.core.stage_result import StageResult
    from lawvm.finland.ops import ResolvedOp
    from lawvm.core.write_receipt import WriteReceipt
    from lawvm.finland.apply_replay_authorization import ApplyOutcomeConsistency
    from lawvm.finland.replay_fold_timeline_audit import (
        FoldTimelineAuthorityResidual,
    )
    from lawvm.finland.statute import ReplayState, StatuteContext
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentCompositionReceivingCandidate,
        FinlandParentCompositionReceivingDisagreement,
        FinlandParentSourcePopulation,
    )
    from lawvm.finland.checked_transition_history_ingress_check import (
        FinlandParentCompositionReceivingCheckResult,
    )
    from lawvm.finland.parser_operation_partition_check import ParserOperationPartitionAgreement

_FI_LABEL_NORMALIZER_NAME = "fi_label_norm_v1"
_FI_SLOT_IDENTITY_NORMALIZER_NAME = "fi_slot_identity_norm_v1"
_FI_LINEAGE_MODE_REKEYED_WITH_MIGRATIONS = "rekeyed_with_migrations"
_FI_LINEAGE_MODE_REKEYED_ONLY = "rekeyed_only"
_FI_LINEAGE_MODE_RAW_WITH_MIGRATIONS = "raw_with_migrations"
_FI_LINEAGE_REASON_DEFAULT = "default_migration_projection"
_FI_LINEAGE_REASON_NATIVE_REBIRTH = "native_rebirth_after_renumber"
_FI_LINEAGE_REASON_LEAF_STABLE_SCOPE_RENUMBER = "leaf_stable_scope_renumber"
_FI_LINEAGE_REASON_DESTINATION_OCCUPANCY = "destination_occupancy_collision"
_FI_LINEAGE_REASON_SCOPE_CHANGING_FALLBACK = "scope_changing_migration_fallback"
FI_VTS_REPEAL_PLACEHOLDER_PROJECTION_RULE_ID = (
    "fi.replay.vts_repeal_placeholder_projection.v1"
)
FI_ITEM_REPEAL_PLACEHOLDER_PROJECTION_RULE_ID = (
    "fi.replay.item_repeal_placeholder_projection.v1"
)
FI_MIGRATION_STORAGE_PROJECTION_RULE_ID = (
    "fi.replay.migration.semantic_to_ir_storage.v1"
)

@dataclass(frozen=True, slots=True)
class FiSourceCompilationStage:
    """One producer-owned canonical operation stage for one amendment.

    ``StageResult`` deliberately has no amendment identity of its own.  The
    former caller-owned stage list exposed an order-only
    projection.  This carrier binds the exact producer stage to the source
    amendment while preserving every field of that stage unchanged.  Multiple
    stages for one amendment are valid (for example, ordinary compilation plus
    supplemental recovery) and remain separate tuple entries.
    """

    amendment_id: str
    stage: "StageResult[list[ResolvedOp]]"

    def __post_init__(self) -> None:
        if type(self.amendment_id) is not str or not self.amendment_id.strip():
            raise TypeError("FiSourceCompilationStage.amendment_id must be non-empty str")
        from lawvm.core.stage_result import StageResult
        from lawvm.finland.ops import ResolvedOp

        if type(self.stage) is not StageResult:
            raise TypeError("FiSourceCompilationStage.stage must be exact StageResult")
        if type(self.stage.value) is not list or not all(
            type(item) is ResolvedOp for item in self.stage.value
        ):
            raise TypeError(
                "FiSourceCompilationStage.stage.value must be list[ResolvedOp]"
            )


@dataclass(frozen=True, slots=True)
class FiSourceCompilationProduct:
    """Immutable returned owner for the exact per-amendment stage population.

    This is intentionally beside ``ReplayProducts`` rather than another field
    in that compatibility aggregate.  Each nested stage carries its complete
    value/evidence/residual/finding/coverage/authority account; this product
    only binds those producer records to their source amendments and preserves
    their production order.  Binding those stages is not a serving permit
    and never authorizes replay, materialization, or mutation.
    """

    stages: tuple[FiSourceCompilationStage, ...] = ()
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.stages) is not tuple or not all(
            type(stage) is FiSourceCompilationStage for stage in self.stages
        ):
            raise TypeError(
                "FiSourceCompilationProduct.stages must contain exact "
                "FiSourceCompilationStage records"
            )

    @classmethod
    def empty(cls) -> FiSourceCompilationProduct:
        """Return the explicit empty source-program population."""

        return cls(stages=())


def _strip_expression_projection_from_replay_state(
    state: "ReplayState",
) -> "ReplayState":
    """Publish a fold state without the elaboration-only projection marker.

    The marker is useful while a paired payload crosses source elaboration,
    apply, and timeline-export proof seams.  It is not legal-state metadata.
    Keep the replay revision and clear every tree-derived cache when removing
    it so the returned state remains an honest immutable snapshot.
    """

    projected_ir = strip_expression_payload_projection_markers(state.ir)
    if projected_ir is state.ir:
        return state
    return dc_replace(
        state,
        ir=projected_ir,
        _index=None,
        _provision_index=None,
        _duplicate_section_labels=None,
        _section_path_cache=None,
        _resolve_cache=None,
        _indexed_snapshot=None,
    )


def _strip_expression_projection_from_timelines(
    timelines: Timelines,
) -> Timelines:
    """Remove the elaboration marker from every published timeline version."""

    projected: Timelines = {}
    for address, timeline in timelines.items():
        versions: list[ProvisionVersion] = []
        changed = False
        for version in timeline.versions:
            content = version.content
            projected_content = (
                strip_expression_payload_projection_markers(content)
                if content is not None
                else None
            )
            if projected_content is not content:
                changed = True
                versions.append(dc_replace(version, content=projected_content))
            else:
                versions.append(version)
        projected[address] = (
            ProvisionTimeline(address=address, versions=tuple(versions))
            if changed
            else timeline
        )
    return projected


def _timeline_preview_input_digest(
    base_ir: IRStatute,
    lo_ops: Sequence[LegalOperation],
    temporal_events: Sequence[TemporalEvent],
) -> str:
    """Return a complete process-local cache discriminator for timeline inputs.

    This digest is cache identity only, never legal identity or authority.
    Dataclass ``repr`` covers every current field, including exact IR attrs and
    frontend-owned typed riders; length framing prevents concatenation
    ambiguity. A representation change may cause a safe cache miss, while any
    semantic input change must invalidate the preview.
    """

    digest = hashlib.sha256()
    for value in (base_ir, *lo_ops, *temporal_events):
        encoded = repr(value).encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    return digest.hexdigest()


# Witness rule id for the residual substring path in
# ``_restore_replay_fold_repeal_placeholders``: an editorial repeal notice is
# recognised by a case-insensitive "kumottu" scan of materialized text because
# no typed marker yet exists for "the official consolidation text itself
# declares this provision repealed" (the typed ``lawvm_repeal_placeholder`` attr
# only covers replay-minted placeholders, which are checked first). Per
# leak-ledger rank 15 / AGENTS §1.11–§1.12, the substring path is no longer
# silent: each firing emits a witnessed observation reachable from ReplayProducts.
FI_EDITORIAL_REPEAL_NOTICE_SUBSTRING_RULE_ID = "fi.replay.editorial_repeal_notice_substring"
_FI_REPLAY_FOLD_MIXED_HIERARCHY_PROFILE = TreeInvariantProfile(
    surface="replay_fold_tree",
    families=("mixed_hierarchy_child",),
    profile_id="fi_product_mixed_hierarchy",
)
_FI_MATERIALIZED_MIXED_HIERARCHY_PROFILE = TreeInvariantProfile(
    surface="materialized_tree",
    families=("mixed_hierarchy_child",),
    profile_id="fi_product_mixed_hierarchy",
)


FinlandLineageBridgeClassification = MaterializationLineageBridgeClassification


@dataclass(frozen=True)
class MaterializationSpec:
    """Typed description of how PIT materialization was derived."""

    as_of: str
    query_type: Literal["governing", "in_force"] = "governing"
    label_normalizer: str = _FI_LABEL_NORMALIZER_NAME
    bridge_classification: FinlandLineageBridgeClassification = FinlandLineageBridgeClassification()
    lineage_plan: MaterializationLineagePlan = MaterializationLineagePlan(
        mode=_FI_LINEAGE_MODE_REKEYED_WITH_MIGRATIONS
    )
    lineage_reason: Literal[
        "default_migration_projection",
        "native_rebirth_after_renumber",
        "leaf_stable_scope_renumber",
        "destination_occupancy_collision",
        "scope_changing_migration_fallback",
    ] = _FI_LINEAGE_REASON_DEFAULT
    # Provenance of the exact mapping supplied to ``materialize_pit_ex``.
    # This is deliberately a materialization fact, not a selection or
    # authority flag; the FI evidence adapter uses it to reject a detached or
    # relabelled population projection.
    pit_input_adjustment: Literal[
        "none", "oracle_reflected_section_versions"
    ] = "none"

    def __post_init__(self) -> None:
        if self.pit_input_adjustment not in {
            "none",
            "oracle_reflected_section_versions",
        }:
            raise ValueError(
                "pit_input_adjustment must be none or "
                "oracle_reflected_section_versions"
            )

    @property
    def lineage_mode(self) -> Literal[
        "rekeyed_with_migrations",
        "rekeyed_only",
        "raw_with_migrations",
    ]:
        return self.lineage_plan.mode


FI_MATERIALIZED_TIMELINE_POPULATION_SCHEMA = (
    "lawvm.fi.materialized_timeline_population.v1"
)
FI_MATERIALIZED_TIMELINE_POPULATION_RULE_ID = (
    "fi.timeline_selection.materializer_population.exact_pit_input.v1"
)
_FI_MATERIALIZED_TIMELINE_BRANCH_ID = "actual"
_FI_MATERIALIZED_TIMELINE_LANGUAGE_ID = "fi"
_FI_UNAVAILABLE_SOURCE_POLICY_ID = (
    "fi.timeline_selection.materializer_population.unavailable.v1"
)
_FI_PIT_INPUT_SOURCES = frozenset({"raw", "rekeyed", "unavailable"})
_FI_PIT_INPUT_ADJUSTMENTS = frozenset(
    {"none", "oracle_reflected_section_versions"}
)


@dataclass(frozen=True, slots=True)
class FiMaterializedTimelinePopulationProjection:
    """Complete replay-owned population for the exact PIT input mapping.

    This carrier is produced by the materialization owner and consumed by the
    FI selection adapter.  It deliberately carries no selected cell, winner,
    or replay authorization.  Its rows are the exact mapping handed to
    ``materialize_pit_ex`` after lineage choice and any explicitly named
    official-consolidation rewrite.  ``available=False`` is an explicit
    terminal for reduced/error product paths; an absent carrier is reserved
    for legacy manually assembled ``ReplayProducts`` and is treated as
    unavailable by the adapter.
    """

    work_id: str
    query_type: Literal["governing", "in_force"]
    as_of: str
    branch_id: str
    language_id: str
    timelines: tuple[TimelineSelectionTimelineInput, ...]
    timeline_context_root: str
    migration_context_root: str
    source_policy_id: str
    lineage_mode: str
    lineage_reason: str
    pit_input_source: Literal["raw", "rekeyed", "unavailable"]
    pit_input_adjustment: Literal["none", "oracle_reflected_section_versions"]
    available: bool = True
    unavailable_reason: str = ""

    def __post_init__(self) -> None:
        for name in (
            "work_id",
            "as_of",
            "branch_id",
            "language_id",
            "timeline_context_root",
            "migration_context_root",
            "source_policy_id",
            "lineage_mode",
            "lineage_reason",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise TypeError(f"{name} must be non-empty text")
        if self.pit_input_source not in _FI_PIT_INPUT_SOURCES:
            raise ValueError("pit_input_source must be raw, rekeyed, or unavailable")
        if self.pit_input_adjustment not in _FI_PIT_INPUT_ADJUSTMENTS:
            raise ValueError(
                "pit_input_adjustment must be none or oracle_reflected_section_versions"
            )
        if self.available and self.pit_input_source == "unavailable":
            raise ValueError("available population must identify its exact PIT input source")
        if self.query_type not in {"governing", "in_force"}:
            raise ValueError("query_type must be governing or in_force")
        if type(self.available) is not bool:
            raise TypeError("available must be bool")
        if type(self.unavailable_reason) is not str:
            raise TypeError("unavailable_reason must be text")
        if self.available and self.unavailable_reason:
            raise ValueError("available population cannot carry unavailable_reason")
        if not self.available and not self.unavailable_reason.strip():
            raise ValueError("unavailable population requires unavailable_reason")
        if type(self.timelines) is not tuple or any(
            type(item) is not TimelineSelectionTimelineInput for item in self.timelines
        ):
            raise TypeError("timelines must contain exact TimelineSelectionTimelineInput records")
        ordered = tuple(sorted(self.timelines, key=lambda item: legal_address_sort_key(item.address)))
        if len({item.address for item in ordered}) != len(ordered):
            raise ValueError("materialized timeline population has duplicate addresses")
        if any(
            item.branch_id != self.branch_id
            or item.language_id != self.language_id
            or item.timeline_context_root != self.timeline_context_root
            for item in ordered
        ):
            raise ValueError("timeline rows do not bind to the population context")
        if not self.available and ordered:
            raise ValueError("unavailable population cannot carry timeline rows")
        object.__setattr__(self, "timelines", ordered)

    @property
    def population_root(self) -> str:
        return leaf_hash(
            # Keep the substrate population root recipe as the single
            # canonical identity; the FI carrier's schema/rule are evidence
            # labels, not a second selection root.
            "timeline_selection_population",
            {
                "work_id": self.work_id,
                "timelines": [item.timeline_root() for item in self.timelines],
                "timeline_context_root": self.timeline_context_root,
                "migration_context_root": self.migration_context_root,
                "source_policy_id": self.source_policy_id,
            },
        )

    @property
    def replay_authorized(self) -> bool:
        """Evidence-plane projection; never a mutation permit."""

        return False

    @property
    def authorizes_mutation(self) -> bool:
        return False

    def to_selection_population(self, *, work_id: str | None = None) -> TimelineSelectionPopulation:
        """Return the substrate population without inventing selected state."""

        selected_work_id = self.work_id if work_id is None else work_id
        if type(selected_work_id) is not str or not selected_work_id.strip():
            raise TypeError("selection population work_id must be non-empty text")
        return TimelineSelectionPopulation(
            work_id=selected_work_id,
            timelines=self.timelines,
            population_root=self.population_root,
            timeline_context_root=self.timeline_context_root,
            migration_context_root=self.migration_context_root,
            source_policy_id=self.source_policy_id,
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": FI_MATERIALIZED_TIMELINE_POPULATION_SCHEMA,
            "rule_id": FI_MATERIALIZED_TIMELINE_POPULATION_RULE_ID,
            "work_id": self.work_id,
            "query_type": self.query_type,
            "as_of": self.as_of,
            "branch_id": self.branch_id,
            "language_id": self.language_id,
            "timelines": [item.timeline_root() for item in self.timelines],
            "population_root": self.population_root,
            "timeline_context_root": self.timeline_context_root,
            "migration_context_root": self.migration_context_root,
            "source_policy_id": self.source_policy_id,
            "lineage_mode": self.lineage_mode,
            "lineage_reason": self.lineage_reason,
            "pit_input_source": self.pit_input_source,
            "pit_input_adjustment": self.pit_input_adjustment,
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
            "replay_authorized": False,
        }


def _fi_timeline_presentation_context(
    *, statute_id: str, timelines: Mapping[LegalAddress, ProvisionTimeline],
    migration_events: tuple[MigrationEvent, ...], materialization_spec: MaterializationSpec,
    query_type: Literal["governing", "in_force"], as_of: str,
    pit_input_source: Literal["raw", "rekeyed", "unavailable"],
    pit_input_adjustment: Literal["none", "oracle_reflected_section_versions"],
) -> tuple[str, str]:
    """Existing e1 context codec, without building/hashing a version population.

    Captured before the Core query. Core binds this opaque input, while FI owns
    its presentation meaning; it supplies no legal-state authority.
    """
    migration_projection: list[dict[str, JsonValue]] = [{
        "event_id": event.event_id, "kind": event.kind,
        "from": legal_address_identity_token(event.from_address),
        "to": legal_address_identity_token(event.to_address),
        "effective": event.effective, "source_statute": event.source_statute,
    } for event in sorted(migration_events, key=lambda item: item.event_id)]
    context = leaf_hash("fi_materialized_timeline_context", {
        "work_id": statute_id, "query_type": query_type, "as_of": as_of,
        "branch_id": _FI_MATERIALIZED_TIMELINE_BRANCH_ID,
        "language_id": _FI_MATERIALIZED_TIMELINE_LANGUAGE_ID,
        "addresses": [legal_address_identity_token(address) for address in sorted(timelines, key=legal_address_sort_key)],
        "migration_events": migration_projection, "lineage_mode": materialization_spec.lineage_mode,
        "lineage_reason": materialization_spec.lineage_reason,
        "pit_input_source": pit_input_source, "pit_input_adjustment": pit_input_adjustment,
    })
    return context, leaf_hash("fi_materialized_timeline_migration_context", {"migration_events": migration_projection})


def historical_fi_timeline_population(
    products: ReplayProducts, *, work_id: str,
) -> FiMaterializedTimelinePopulationProjection | None:
    """Explicit e1 view, only after binding current operands to captured input.

    ReplayProducts is assignable. Its retained map/spec cannot independently
    nominate a new original subject for historical selection evidence.
    """
    evidence = products.materialized_timeline_population
    if type(evidence) is FiMaterializedTimelinePopulationProjection:
        return evidence
    if type(evidence) is not TimelineRawQueryObservation:
        return None
    request = evidence.request
    spec = products.materialization_spec
    timelines = products.timelines
    if (timelines is None or type(spec) is not MaterializationSpec or request.query.affected_work_id != work_id
        or request.query.instant != spec.as_of or request.query.query_type.value != spec.query_type
        or spec.label_normalizer != _FI_LABEL_NORMALIZER_NAME or request.presentation_context_root is None
        or any(event.witness is not None for event in products.migration_events)):
        return None
    historical_source: Literal["raw", "rekeyed"] = "raw" if spec.lineage_mode == "raw_with_migrations" else "rekeyed"
    try:
        roots = timeline_raw_query_operand_roots(timelines)
        context, _migration = _fi_timeline_presentation_context(
            statute_id=work_id, timelines=timelines, migration_events=products.migration_events,
            materialization_spec=spec, query_type=spec.query_type, as_of=spec.as_of,
            pit_input_source=historical_source, pit_input_adjustment=spec.pit_input_adjustment,
        )
    except (TypeError, ValueError):
        # A malformed/foreign retained operand is explicitly unavailable; it
        # does not fall back to a fresh candidate-selected denominator.
        return None
    if roots != (evidence.serving_root, evidence.metadata_root) or context != request.presentation_context_root:
        return None
    return _build_fi_materialized_timeline_population_projection(
        statute_id=work_id, timelines=products.timelines, migration_events=products.migration_events,
        materialization_spec=spec, query_type=spec.query_type, as_of=spec.as_of,
        pit_input_source=historical_source, pit_input_adjustment=spec.pit_input_adjustment,
    )


class PrivateHistoryVerifiedCompilationUnavailableRefusal(ValueError):
    """A private history sink requested verified history the compile did not emit."""

    __slots__ = ("reason",)

    def __init__(self, *, reason: str) -> None:
        if type(reason) is not str or not reason.strip():
            raise TypeError("private-history refusal requires a non-empty reason")
        self.reason = reason
        super().__init__(
            "PRIVATE_HISTORY_VERIFIED_COMPILATION_UNAVAILABLE: " + reason
        )


def _verified_history_for_private_sink(
    compiled: "TimelineCompilationResult | VerifiedTimelineCompilation",
) -> "VerifiedTimelineCompilation":
    """Return exactly the verified compilation a private history sink may hold.

    ``compile_timelines_ex`` returns a ``TimelineCompilationResult`` on the
    generic (non-parent) route and carries the verified compilation privately.
    A reduced compile that never assembled verified history is a typed refusal,
    not an empty-success sink.
    """
    from lawvm.core.timeline_results import (
        TimelineCompilationResult,
        VerifiedTimelineCompilation,
    )

    if type(compiled) is VerifiedTimelineCompilation:
        return compiled
    if type(compiled) is not TimelineCompilationResult:
        raise TypeError(
            "private history sink requires a typed timeline compilation result"
        )
    verified = compiled.verified_compilation
    if type(verified) is not VerifiedTimelineCompilation:
        raise PrivateHistoryVerifiedCompilationUnavailableRefusal(
            reason=(
                "generic compile_timelines_ex returned no verified history "
                "for the private selected-state route"
            )
        )
    return verified


def _build_fi_materialized_timeline_population_projection(
    *,
    statute_id: str,
    timelines: Mapping[LegalAddress, ProvisionTimeline] | None,
    migration_events: tuple[MigrationEvent, ...],
    materialization_spec: MaterializationSpec | None,
    query_type: Literal["governing", "in_force"],
    as_of: str,
    pit_input_source: Literal["raw", "rekeyed", "unavailable"],
    pit_input_adjustment: Literal["none", "oracle_reflected_section_versions"],
) -> FiMaterializedTimelinePopulationProjection:
    """Build the producer-owned population after timeline materialization."""

    if type(statute_id) is not str or not statute_id.strip():
        raise TypeError("statute_id must be non-empty text")
    if type(migration_events) is not tuple or any(
        type(event) is not MigrationEvent for event in migration_events
    ):
        raise TypeError("migration_events must contain exact MigrationEvent records")
    if (
        materialization_spec is not None
        and materialization_spec.pit_input_adjustment != pit_input_adjustment
    ):
        raise ValueError(
            "materialization specification and exact PIT input adjustment differ"
        )
    has_opaque_migration_witness = any(
        event.witness is not None for event in migration_events
    )
    if timelines is None or materialization_spec is None or has_opaque_migration_witness:
        reason = (
            "full replay products were not materialized"
            if timelines is None
            else "materialization specification is unavailable"
            if materialization_spec is None
            else "migration witness is opaque; population cannot be projected"
        )
        unavailable_context = leaf_hash(
            "fi_materialized_timeline_population_unavailable_context",
            {
                "work_id": statute_id,
                "query_type": query_type,
                "as_of": as_of,
                "reason": reason,
            },
        )
        return FiMaterializedTimelinePopulationProjection(
            work_id=statute_id,
            query_type=query_type,
            as_of=as_of,
            branch_id=_FI_MATERIALIZED_TIMELINE_BRANCH_ID,
            language_id=_FI_MATERIALIZED_TIMELINE_LANGUAGE_ID,
            timelines=(),
            timeline_context_root=unavailable_context,
            migration_context_root=leaf_hash(
                "fi_materialized_timeline_population_unavailable_migrations", {}
            ),
            source_policy_id=_FI_UNAVAILABLE_SOURCE_POLICY_ID,
            lineage_mode="unavailable",
            lineage_reason="materialization_unavailable",
            pit_input_source=pit_input_source,
            pit_input_adjustment=pit_input_adjustment,
            available=False,
            unavailable_reason=reason,
        )
    if not isinstance(timelines, Mapping):
        raise TypeError("timelines must be a typed mapping")
    rows = tuple(
        sorted(
            timelines.items(),
            key=lambda item: legal_address_sort_key(item[0]),
        )
    )
    if any(type(address) is not LegalAddress or type(timeline) is not ProvisionTimeline for address, timeline in rows):
        raise TypeError("materialized timelines contain an untyped entry")
    lineage_plan = materialization_spec.lineage_plan
    from lawvm.finland.source_history_qualification import (
        FI_2026_87_AFFECTED_WORK_ID,
        FI_2026_87_SOURCE_POLICY_ID,
    )

    source_policy_id = (
        FI_2026_87_SOURCE_POLICY_ID
        if statute_id == FI_2026_87_AFFECTED_WORK_ID
        else "fi.materialized_timeline_population.unregistered.v1"
    )
    timeline_context_root, migration_context_root = _fi_timeline_presentation_context(
        statute_id=statute_id, timelines=timelines, migration_events=migration_events,
        materialization_spec=materialization_spec, query_type=query_type, as_of=as_of,
        pit_input_source=pit_input_source, pit_input_adjustment=pit_input_adjustment,
    )
    timeline_inputs = tuple(
        TimelineSelectionTimelineInput(
            address=address,
            timeline=timeline,
            branch_id=_FI_MATERIALIZED_TIMELINE_BRANCH_ID,
            language_id=_FI_MATERIALIZED_TIMELINE_LANGUAGE_ID,
            timeline_context_root=timeline_context_root,
        )
        for address, timeline in rows
    )
    return FiMaterializedTimelinePopulationProjection(
        work_id=statute_id,
        query_type=query_type,
        as_of=as_of,
        branch_id=_FI_MATERIALIZED_TIMELINE_BRANCH_ID,
        language_id=_FI_MATERIALIZED_TIMELINE_LANGUAGE_ID,
        timelines=timeline_inputs,
        timeline_context_root=timeline_context_root,
        migration_context_root=migration_context_root,
        source_policy_id=source_policy_id,
        lineage_mode=lineage_plan.mode,
        lineage_reason=materialization_spec.lineage_reason,
        pit_input_source=pit_input_source,
        pit_input_adjustment=pit_input_adjustment,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class _InstalledCheckedReplaceWrite:
    """Original write evidence joined to the checked section and installed version."""

    source_read: "SourceReadResult"
    source_occurrence: "FinlandSourceRevisionPhysicalOccurrence"
    receipt: "WriteReceipt"
    audit: "ObservedWriteAudit"
    terminal: "TimelineCommittedVersionInput"
    output: "TimelineProducedVersionRow"
    parser_partition: "ParserOperationPartitionAgreement | None"


@dataclass(frozen=True, slots=True, kw_only=True)
class _InstalledCheckedReplaceDisagreement:
    detail: str
    member_ref: str | None = None


@dataclass
class ReplayProducts:
    """Replay artifacts after folding and PIT materialization."""

    replay_fold_state: "ReplayState"
    materialized_state: "ReplayState"
    timelines: Timelines | None
    # Internal complete operation context used when a diagnostic or public
    # read seam re-materializes these timelines.  It is not a durable/public
    # product field and never grants replay authority.
    absence_admission_context: TimelineAbsenceAdmissionContext | None = None
    # Internal compile-produced required-effect influence used when a
    # diagnostic or public read seam re-materializes these timelines.
    # Not a durable/public product field and never grants replay authority.
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None = None
    # Internal receiving custody for the modern parent route.  Selected-state
    # consumers must use this exact subject; it is not a wire field or permit.
    verified_parent_receiving_subject: VerifiedParentReceivingSubject | None = None
    # Evidence-only denominator emitted by the materialization owner before
    # any finite-selection adapter runs.  ``None`` is retained for legacy
    # manually assembled products; production builders emit an available or
    # explicitly unavailable projection.
    # Closed evidence alternatives: modern §13 raw observation/rejection, or
    # explicit historical/unmigrated e1 population. No parallel modern copy.
    materialized_timeline_population: FiMaterializedTimelinePopulationProjection | TimelineRawQueryObservation | TimelineRawQueryRejection | None = None
    temporal_events: tuple[TemporalEvent, ...] = ()
    migration_events: tuple[MigrationEvent, ...] = ()
    source_effects: tuple[EffectRef, ...] = ()
    effect_relations: tuple[EffectRelation, ...] = ()
    effect_lifecycle_events: tuple[EffectLifecycleEvent, ...] = ()
    # Evidence only: one terminal row per source-backed operation on the
    # FI→SV expression rail.  These rows never authorize or alter replay.
    fi_sv_effect_terminal_account: tuple[FiSvEffectTerminal, ...] = ()
    # Evidence only: the typed partition proof that closes source occurrences,
    # canonical rejections, and orphan apply audits exactly once.
    fi_sv_effect_terminal_coverage: FiSvEffectTerminalCoverage | None = None
    materialization_spec: MaterializationSpec | None = None
    source_adjudication: SourceAdjudication | None = None
    # The cut owner's completed outcome when the served value came from the
    # selected-state cut: the whole checked value (title, body, operative
    # attachments, value root) with its cut and relations. ``materialized_state``
    # carries the body of the full-work projection; title and attachments stay
    # on ``materialization_stage`` and ``selected_legal_state``.
    selected_legal_state: (
        "MaterializationCompleted | AddressOccupancyMaterializationCompleted | None"
    ) = None
    # Exact internal request for that outcome, used to check downstream evidence.
    _selected_legal_state_request: "SelectedLegalStateRequest | None" = field(default=None, kw_only=True)
    _checked_dated_cut_custody: "_CheckedDatedCutCustody | None" = field(
        default=None, kw_only=True, repr=False, compare=False,
    )
    # The canonical occupancy computation. With no vacancies, selected_legal_state
    # is its independently checked V1 projection; otherwise it is this exact
    # completed outcome. Neither carrier grants mutation authority.
    selected_legal_state_occupancy: (
        "AddressOccupancyMaterializationOutcome | None"
    ) = None
    selected_legal_state_occupancy_check_violations: tuple[str, ...] = ()
    # Evidence only: the transparent-family gate's outside-fragment population
    # for the served selected-state value. ``documentary`` rows are outside the
    # value; any row outside that subset is an unresolved obligation and blocks
    # the private history. Neither tuple authorizes mutation or serving.
    selected_legal_state_residuals: tuple[
        "InterpretationResidualWitnessRow", ...
    ] = ()
    selected_legal_state_documentary_residuals: tuple[
        "DocumentaryOutsideValueResidual", ...
    ] = ()
    fold_timeline_authority_residuals: tuple[
        "FoldTimelineAuthorityResidual", ...
    ] = ()
    editorial_repeal_notice_substring_witnesses: tuple[
        EditorialRepealNoticeSubstringWitness, ...
    ] = ()
    vts_repeal_placeholder_projection_proofs: tuple[
        VtsRepealPlaceholderProjectionProof, ...
    ] = ()
    dropped_cited_version_snapshots: tuple[CitedVersionSnapshotDrop, ...] = ()
    materialization_issues: tuple[TimelineIssue, ...] = ()
    materialization_coverage: MaterializationCoverage | None = None
    # Sourced-repeal tombstones dropped from the materialized IR tree
    # (AGENTS.md §0 — over-repeal visibility). Each entry is an address whose
    # selected version at PIT ``as_of`` was silent (``content=None``) with a
    # sourced repeal; materialization drops it from the IR tree and this
    # carrier surfaces it so projection paths (``lawvm show`` / ``lawvm dump``)
    # can render the tombstone inline at its target position. The carrier is
    # evidence only: the Finland projection may re-show a replay-owned leaf
    # placeholder under the named item-repeal rule, but the tombstone itself
    # never creates legal content or authorizes a mutation.
    tombstones: tuple[TombstoneRecord, ...] = ()
    # Evidence-only observations from the owning law-level text patcher.
    # These are not WriteReceipt rows: global patches currently have no
    # LegalAddress-bound receipt, so their exact selector cardinality and
    # touched-node hashes travel on this separate typed carrier.
    law_level_text_patch_observations: tuple[
        "LawLevelTextPatchApplyObservation", ...
    ] = ()
    # StageResult-endgame: the full typed materialization account (coverage +
    # residuals + findings), carried so the certificate dossier routes it into a
    # per-stage account subroot instead of discarding it. ``None`` only on the
    # full-products-skipped path.
    materialization_stage: "StageResult[IRStatute] | None" = None
    # StageResult-endgame WAIST #7: the per-replay apply/replay execution
    # apply-outcome CONSISTENCY EVIDENCE assessed over every landed write
    # (authority containment S0: EVIDENCE, never authority — a landed result can
    # prove consistency but never mint replay authority). ``CONSISTENT`` iff a
    # write was observed AND every landed write stayed within its declared boundary
    # AND no blocking apply finding fired; a zero-write replay is
    # ``NO_WRITE_OBSERVED`` (not trivially clean). The dry-run certificate's
    # clean-claim branches on it; it can never authorize a strict consolidated-law
    # write. ``None`` until the apply path's receipts/findings are known (set at
    # ReplayResult assembly); the certificate re-derives it from ``bundle.result``
    # so the writer never trusts an un-set carrier.
    apply_outcome_consistency: "ApplyOutcomeConsistency | None" = None
    # StageResult-endgame WAIST #3: the per-replay STRUCTURAL (IRNode /
    # LegalAddress) write-footprint account aggregated over every landed
    # WriteReceipt of the replay. Each landed write already carries the canonical
    # ``structural_stage_result(post_ir, receipt)`` per-op account (coverage =
    # declared footprint owned, unit="paths"; one blocking ``unowned_violation``
    # residual iff ``receipt.divergence_explained is False``). This field carries
    # the UNION fold over those per-op accounts so the certificate dossier routes
    # the structural stage into a per-stage account subroot instead of re-deriving
    # it. ``None`` until the landed receipts are known (set at ReplayResult
    # assembly beside ``apply_outcome_consistency``). On the green corpus every container
    # write has ``divergence_explained=True`` → empty blocking residuals → clean
    # coverage. The apply-decline VERDICT stays on the existing #3 apply ``Finding``
    # channel (``apply_structure_ops``); this carrier is the additive checkable
    # account.
    structural_stage: "StageResult[IRNode] | None" = None
    # StageResult-endgame WAIST #6: the per-replay CANONICAL-OPERATION compile
    # account aggregated over every amendment's ``compile_amendment_ops`` decline
    # partition. Each amendment already builds one canonical-op ``StageResult``
    # (``build_canonical_op_stage``: coverage ``unit="candidate_ops"``, owned =
    # emitted ops, violation = declined ops; one blocking ``unowned_violation``
    # residual per decline — the same account that backs the typed-residual decline
    # single-channel). This field carries the UNION fold over those per-amendment
    # accounts (captured FAITHFULLY off the producer via the
    # ``ReplayResult.source_compilation`` owner, NOT re-derived from the stage-tagless union
    # findings) so the certificate dossier routes the canonical-op stage into a
    # per-stage account subroot. ``None`` until the per-amendment accounts are
    # known (set at ReplayResult assembly beside ``apply_outcome_consistency`` /
    # ``structural_stage``). The decline VERDICT stays on the existing #6
    # residual/finding single-channel; this carrier is the additive checkable
    # account.
    canonical_op_stage: "StageResult[None] | None" = None
    # Evidence-only join from the planned genesis origin's member population
    # to the exact base-seed inputs of the private checked-history compile.
    genesis_base_seed_projection_receipt: (
        "GenesisBaseSeedProjectionReceipt | None"
    ) = None
    # Source-owned whole-work expiry, admitted only after the checked original,
    # FPCP origin, crosswalk, and same-attempt seed receipt join in assembly.
    # Internal read-model input; never a public wire field or replay permit.
    _checked_original_fixed_term_expiry: "FixedTermExtraction | None" = field(
        default=None, init=False, repr=False, compare=False,
    )
    # Internal replay evidence. An empty tuple records a verified population
    # of zero writes, and None is the absence of a checked parent history.
    _installed_checked_replace_writes: (
        tuple[_InstalledCheckedReplaceWrite, ...] | _InstalledCheckedReplaceDisagreement | None
    ) = field(default=None, init=False, repr=False, compare=False)

    def __setattr__(self, name: str, value: Any) -> None:
        # AUTHORITY CONTAINMENT (S0-03): the apply-outcome consistency carrier is
        # assigned AFTER construction (at ReplayResult assembly), so validate its
        # EXACT type on every assignment — a subclass overriding ``.consistent`` /
        # ``.to_row`` (the overridable-waist forge) must never be admitted onto the
        # carrier. ``None`` (the un-set default) is allowed.
        if name == "apply_outcome_consistency" and value is not None:
            from lawvm.finland.apply_replay_authorization import (
                ApplyOutcomeConsistency,
            )

            if type(value) is not ApplyOutcomeConsistency:
                raise TypeError(
                    "ReplayProducts.apply_outcome_consistency must be an exact "
                    f"ApplyOutcomeConsistency (got {type(value).__name__}); a "
                    "subclass may override .consistent/.to_row and forge a clean claim"
                )
        object.__setattr__(self, name, value)

    def __post_init__(self) -> None:
        if self.materialized_timeline_population is not None and type(
            self.materialized_timeline_population
        ) not in {FiMaterializedTimelinePopulationProjection, TimelineRawQueryObservation, TimelineRawQueryRejection}:
            raise TypeError(
                "ReplayProducts.materialized_timeline_population must contain "
                "an exact FiMaterializedTimelinePopulationProjection or None"
            )
        if (
            self.required_effect_influence_account is not None
            and type(self.required_effect_influence_account)
            is not TimelineRequiredEffectInfluenceAccount
        ):
            raise TypeError(
                "ReplayProducts.required_effect_influence_account must contain "
                "an exact TimelineRequiredEffectInfluenceAccount or None"
            )
        if (
            self.verified_parent_receiving_subject is not None
            and type(self.verified_parent_receiving_subject)
            is not VerifiedParentReceivingSubject
        ):
            raise TypeError(
                "ReplayProducts.verified_parent_receiving_subject must contain "
                "an exact VerifiedParentReceivingSubject or None"
            )
        if self.fi_sv_effect_terminal_coverage is not None and type(
            self.fi_sv_effect_terminal_coverage
        ) is not FiSvEffectTerminalCoverage:
            raise TypeError(
                "ReplayProducts.fi_sv_effect_terminal_coverage must contain "
                "FiSvEffectTerminalCoverage or None"
            )
        if any(
            type(row) is not FiSvEffectTerminal for row in self.fi_sv_effect_terminal_account
        ):
            raise TypeError(
                "ReplayProducts.fi_sv_effect_terminal_account must contain "
                "FiSvEffectTerminal records"
            )
        temporal_events = tuple(self.temporal_events)
        migration_events = tuple(self.migration_events)
        source_effects = tuple(self.source_effects)
        effect_relations = tuple(self.effect_relations)
        effect_lifecycle_events = tuple(self.effect_lifecycle_events)
        if not all(isinstance(event, TemporalEvent) for event in temporal_events):
            raise TypeError("ReplayProducts.temporal_events must contain TemporalEvent records")
        if not all(isinstance(event, MigrationEvent) for event in migration_events):
            raise TypeError("ReplayProducts.migration_events must contain MigrationEvent records")
        # LS-11: the sealed migration ledger must form a DAG. A cycle (an eId
        # migrating into its own ancestry) is a non-terminating-materialization /
        # repeated-PIT-hash-drift hazard, so fail loud at ledger build rather than
        # let the address resolvers silently truncate the walk at the visited guard.
        _assert_lineage_acyclic(migration_events)
        if not all(isinstance(effect, EffectRef) for effect in source_effects):
            raise TypeError("ReplayProducts.source_effects must contain EffectRef records")
        if not all(isinstance(relation, EffectRelation) for relation in effect_relations):
            raise TypeError("ReplayProducts.effect_relations must contain EffectRelation records")
        if not all(isinstance(event, EffectLifecycleEvent) for event in effect_lifecycle_events):
            raise TypeError(
                "ReplayProducts.effect_lifecycle_events must contain EffectLifecycleEvent records"
            )
        if not all(
            isinstance(proof, VtsRepealPlaceholderProjectionProof)
            for proof in self.vts_repeal_placeholder_projection_proofs
        ):
            raise TypeError(
                "ReplayProducts.vts_repeal_placeholder_projection_proofs must "
                "contain VtsRepealPlaceholderProjectionProof records"
            )
        self.vts_repeal_placeholder_projection_proofs = tuple(
            self.vts_repeal_placeholder_projection_proofs
        )
        validate_effect_graph_unique_ids(
            subject="ReplayProducts",
            source_effects=source_effects,
            effect_relations=effect_relations,
            effect_lifecycle_events=effect_lifecycle_events,
        )
        validate_effect_graph_closure(
            subject="ReplayProducts",
            source_effects=source_effects,
            effect_relations=effect_relations,
            effect_lifecycle_events=effect_lifecycle_events,
        )
        self.temporal_events = temporal_events
        self.migration_events = migration_events
        self.source_effects = source_effects
        self.effect_relations = effect_relations
        self.effect_lifecycle_events = effect_lifecycle_events
        # FW-01 / OV-01 / OV-02 (wave-2 apply-authority whole-tree closure): over
        # the finished materialized replay tree, assert no surface-origin node
        # mints replay authority and no overlay-origin node is replay-authorized
        # without a complete typed promotion witness. No-op on the FI corpus (the
        # replay tree carries no surface/overlay provenance markers); fails loud
        # the day a provider/overlay node reaches the replay tree.
        materialized_ir = getattr(self.materialized_state, "ir", None)
        if isinstance(materialized_ir, IRNode):
            assert_tree_authority_closure(materialized_ir)

    @property
    def identity_ledger(self) -> IdentityLedger:
        """Frozen read-only lineage snapshot over replay migration events."""
        return IdentityLedger.from_events(self.migration_events)


def _receive_installed_checked_replace_writes(
    receiving: VerifiedParentReceivingSubject | None,
    parent_check: "FinlandParentCompositionReceivingCheckResult | None",
    source_reads: tuple["SourceReadResult", ...],
) -> tuple[_InstalledCheckedReplaceWrite, ...] | _InstalledCheckedReplaceDisagreement | None:
    """Join the checked Finnish bodies to the same replay's Core finish."""
    from lawvm.core.source_read_result import SourceReadProduced
    from lawvm.core.timeline_occurrence import (
        CommittedContributionVersionProducer,
        TimelineProducedVersionOutputRole,
    )
    from lawvm.core.timeline_results import (
        TimelineCommittedVersionInput,
        TimelineCompositionConsumerDisposition,
        TimelineParentCheckedCompositionRelation,
    )
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentSourceTerminalKind,
    )
    from lawvm.finland.checked_transition_history_ingress_check import (
        FinlandParentCompositionReceivingAgreement,
    )
    from lawvm.finland.compiler_source_selection.selected_compilation_account import (
        SelectedSourceCompilationOutcome,
    )
    from lawvm.finland.compiler_source_selection.universe import reviewed_farchive_revision_id
    from lawvm.finland.parser_operation_partition_check import ParserOperationPartitionAgreement
    from lawvm.finland.source_compilation_plan.handoff_bundle import (
        staged_admission_from_selected_family_handoff,
    )
    from lawvm.finland.structural_replace_transition import (
        FinlandStructuralReplaceTransitionComputation,
        TransitionApplied,
        structural_replace_audit_root,
        structural_replace_receipt_root,
    )
    from lawvm.finland.transparent_store import fi_source_bundle_admission

    if receiving is None:
        return None
    history = receiving.compiled.history_input
    if type(history) is not TimelineParentCheckedCompositionRelation:
        return None
    if (
        type(parent_check) is not FinlandParentCompositionReceivingAgreement
        or parent_check.prepared_input_relation is not receiving.original.prepared_input_relation
    ):
        return _InstalledCheckedReplaceDisagreement(detail="Finland and Core did not receive the same parent input")

    checked_sources = tuple(
        source for source in parent_check.candidate.source_terminals
        if source.checked_wave_evidence is not None
    )
    waves = history.composition.waves
    if len(checked_sources) != len(waves):
        return _InstalledCheckedReplaceDisagreement(detail="Finland and Core checked wave populations differ")

    outputs: dict[str, TimelineProducedVersionRow] = {}
    for row in receiving.compiled.finish_bundle.produced_version_population.rows:
        producer = row.producer
        if type(producer) is not CommittedContributionVersionProducer:
            continue
        occurrence_root = producer.contribution_occurrence_root
        if (
            occurrence_root in outputs
            or row.output_role is not TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY
        ):
            return _InstalledCheckedReplaceDisagreement(detail="Core finish does not have one primary row per checked contribution")
        outputs[occurrence_root] = row

    source_read_ids = {id(read) for read in source_reads}
    installed: list[_InstalledCheckedReplaceWrite] = []
    for source, wave in zip(checked_sources, waves, strict=True):
        process = source.checked_wave_evidence
        if process is None or process.wave_evidence is not wave:
            return _InstalledCheckedReplaceDisagreement(detail="Core history replaced the original Finnish checked wave")
        if (
            wave.consumer_disposition is not TimelineCompositionConsumerDisposition.INSTALLED_CHANGED
            or source.terminal_kind is not FinlandParentSourceTerminalKind.CHECKED
            or (source.process_evidence is not None and source.process_evidence.rollback is not None)
        ):
            continue

        bodies = process.ingress.transition_bodies
        original = source.original_process_result
        invocation = source.invocation_subject
        if (
            bodies is None
            or original is None
            or invocation is None
            or not any(evidence is process for evidence in original.checked_transition_history_evidence)
        ):
            return _InstalledCheckedReplaceDisagreement(detail="Installed wave lacks its original process or transition bodies")
        accounts = original.selected_compiler_source_compilation_accounts
        handoff = invocation.compiler_source_handoff
        ordinary_revision = None
        parser_partition = None
        if handoff is not None:
            if len(accounts) != 1:
                return _InstalledCheckedReplaceDisagreement(detail="Installed wave lacks a unique selected archive read")
            (account,) = accounts
            staged = staged_admission_from_selected_family_handoff(handoff)
            read = staged.staged_result
            read_account = staged.input_computation.read_account
            digest = read_account.semantic_digest
            if (
                account.outcome is not SelectedSourceCompilationOutcome.CONSUMED
                or account.staged_result is not read
                or account.read_account is not read_account
                or digest is None
                or read_account.request.selected_use.selected_revision_id != reviewed_farchive_revision_id(digest)
            ):
                return _InstalledCheckedReplaceDisagreement(detail="Installed wave does not join its consumed selected revision")
            revision_id = f"sha256:{digest}"
        else:
            partitions = original.parser_operation_partition_results
            if accounts or len(partitions) != 1 or type(partitions[0]) is not ParserOperationPartitionAgreement:
                return _InstalledCheckedReplaceDisagreement(detail="Installed wave lacks its checked parser partition")
            parser_partition = partitions[0]
            inputs = parser_partition.evidence.inputs
            read = inputs.consumed_staged_read
            ordinary_revision = inputs.source_revision
            if (
                read is None
                or type(read.value) is not SourceReadProduced
                or read.value.data is not inputs.raw_source_bytes
                or ordinary_revision is None
                or ordinary_revision.residuals
                or inputs.affecting_work_id != source.source_work_id
                or inputs.affected_work_id != receiving.base.statute_id
                or ordinary_revision.source_record.logical_key != source.source_work_id
                or ordinary_revision.lane_selection.selected_locator != read.claim.locator
                or ordinary_revision.lane_selection.selected_lane != read.claim.source_lane
            ):
                return _InstalledCheckedReplaceDisagreement(detail="Installed wave does not join its consumed parser revision")
            revision_id = ordinary_revision.manifestation.raw_witness_hash
        if (
            id(read) not in source_read_ids
            or type(read.value) is not SourceReadProduced
            or read.claim.request_id != source.source_work_id
            or read.account.authority.source_admission != fi_source_bundle_admission(source.source_work_id)
        ):
            return _InstalledCheckedReplaceDisagreement(detail="Installed wave does not join its consumed archived revision")

        applied: dict[str, FinlandStructuralReplaceTransitionComputation] = {}
        for computation in bodies.checked_population.population.computations:
            if type(computation.result) is not TransitionApplied:
                continue
            member_ref = computation.subject.plan_member.member_ref
            if member_ref in applied:
                return _InstalledCheckedReplaceDisagreement(
                    detail="Installed member has multiple checked writes", member_ref=member_ref,
                )
            applied[member_ref] = computation
        for terminal in wave.account.member_terminals:
            if type(terminal) is not TimelineCommittedVersionInput:
                continue
            member_ref = terminal.plan_member_ref
            computation = applied.pop(member_ref, None)
            if computation is None or computation.live_witness is None:
                return _InstalledCheckedReplaceDisagreement(
                    detail="Installed member lacks its checked write computation", member_ref=member_ref,
                )
            subject = computation.subject
            witness = computation.live_witness
            outcome = computation.result.outcome
            compiled_source = subject.compiled_occurrence.source
            occurrence = compiled_source.formula_account.occurrence
            if (
                occurrence is None
                or occurrence.source_revision_id != revision_id
                or (
                    ordinary_revision is not None
                    and compiled_source.formula_account.source_witness_record_leaf_hash != ordinary_revision.record_leaf_hash
                )
                or subject.compiled_occurrence.occurrence_id != terminal.compiled_occurrence_root
                or subject.transition_instant != terminal.transition_instant
                or outcome.outcome_root != terminal.checked_transition_outcome_root
                or witness.attempt is not computation.attempt
                or witness.subject is not subject
                or structural_replace_receipt_root(witness.receipt) != outcome.receipt_root
                or structural_replace_audit_root(witness.audit) != outcome.audit_root
            ):
                return _InstalledCheckedReplaceDisagreement(
                    detail="Checked write does not join the installed member, source revision, or outcome",
                    member_ref=member_ref,
                )
            output = outputs.pop(terminal.contribution_occurrence_root, None)
            if (
                output is None
                or output.address != subject.target.address
                or output.final_version.effective != terminal.transition_instant
            ):
                return _InstalledCheckedReplaceDisagreement(
                    detail="Installed member lacks its exact Core output", member_ref=member_ref,
                )
            installed.append(
                _InstalledCheckedReplaceWrite(
                    source_read=read,
                    source_occurrence=occurrence,
                    receipt=witness.receipt,
                    audit=witness.audit,
                    terminal=terminal,
                    output=output,
                    parser_partition=parser_partition,
                )
            )
        if applied:
            return _InstalledCheckedReplaceDisagreement(detail="Checked write has no installed member")
    if outputs:
        return _InstalledCheckedReplaceDisagreement(detail="Core finish has unmatched checked contributions")
    return tuple(installed)


def checked_replace_source_locator_provider(
    products: ReplayProducts,
    source_reads: tuple["SourceReadResult", ...],
) -> Callable[[LegalAddress, ProvisionVersion], SourceLocator | None] | None:
    """Project document attribution for an installed permanent Replace of this replay."""
    from lawvm.core.source_read_result import SourceReadProduced
    from lawvm.core.timeline_occurrence import _provision_version_root

    writes = products._installed_checked_replace_writes
    receiving = products.verified_parent_receiving_subject
    if not isinstance(writes, tuple) or not writes or receiving is None:
        return None
    output_ids = {
        id(row) for row in receiving.compiled.finish_bundle.produced_version_population.rows
    }
    read_ids = {id(read) for read in source_reads}

    def locate(address: LegalAddress, version: ProvisionVersion) -> SourceLocator | None:
        origin = version.replay_origin
        if type(origin) is not CommittedContributionWriteOrigin:
            return None
        version_root = _provision_version_root(version)
        matches = [
            write for write in writes
            if write.output.address == address
            and write.output.output_key.final_version_root == version_root
            and write.output.final_version.replay_origin == origin
            and write.terminal.transition_instant == version.effective
        ]
        if len(matches) != 1:
            return None
        (write,) = matches
        # The checked terminal owns the expiry that places this version on the
        # temporary rail. That installed write is evidence, not a document locator.
        if write.terminal.source_expiry:
            return None
        read = write.source_read
        uri = read.claim.locator
        if (
            id(write.output) not in output_ids
            or id(read) not in read_ids
            or type(read.value) is not SourceReadProduced
            or uri is None
            or read.claim.request_id != origin.affecting_work_id
        ):
            return None
        digest = hashlib.sha256(read.value.data).hexdigest()
        if write.source_occurrence.source_revision_id != f"sha256:{digest}":
            return None
        source_sid = read.claim.request_id
        return SourceLocator(
            jurisdiction="fi",
            artifact_kind="amendment_source_statute_xml",
            source_id=f"finlex:amendment_source_statute_xml:{source_sid}",
            document_uri=uri,
            statute_id=source_sid,
            artifact_digest=digest,
            artifact_digest_algorithm="sha256",
            normalization_policy="finlex_statute_document_locator.v1",
            detail={
                "locator_status": "amendment_document_locator",
                "document_locator_status": "canonical_finlex_document_uri",
                "precision": "document",
                "artifact_digest": digest,
                "artifact_digest_algorithm": "sha256",
                "artifact_digest_status": "source_xml_bytes_sha256",
                "hash_role": "excluded_from_derived_state_hash",
            },
        )

    return locate


def aggregate_structural_stage(
    *,
    materialized_ir: IRNode,
    write_receipts: tuple["WriteReceipt", ...],
) -> "StageResult[IRNode]":
    """Fold the per-op structural write-footprint accounts (WAIST #3).

    Each landed ``WriteReceipt`` carries the canonical per-op structural account
    via :func:`lawvm.core.tree_ops.structural_stage_result` (coverage = declared
    footprint owned, ``unit="paths"``; one blocking ``unowned_violation`` residual
    iff ``receipt.divergence_explained is False``). This aggregates those per-op
    accounts over every landed write of the replay into the single
    ``StageResult[IRNode]`` the certificate dossier routes:

      * ``value``     — ``materialized_ir`` (the replay's materialized structural
        product tree).
      * ``coverage``  — the SUM of the per-op footprint partitions: ``owned`` =
        sum of every landed write's declared-footprint path count;
        ``violation`` = number of landed writes whose BOUND→LANDED divergence is
        unexplained (each contributes exactly one blocking residual, matching the
        per-op account); ``unit="paths"``, ``total = owned + violation`` so
        ``is_partition()`` holds.
      * ``residuals`` — the union of the per-op blocking ``unowned_violation``
        residuals (one per landed write that BOUND a target and landed elsewhere
        with no named recovery rule — the exact #3 structural mutation-boundary
        condition). EMPTY on the green corpus (every bound container write
        explains its boundary).

    BOUNDARY SEMANTICS (the #3/#7 contract, NOT a heuristic): a receipt with
    ``bound_target_path is None`` carried no resolver binding at this granularity
    (the op-level apply write — ``apply_resolved_op._collect_op_write_receipt``).
    It has NO bound→landed divergence to explain and the apply path does NOT block
    it today; the #3 structural residual fires ONLY for a bound target that
    diverged with no named rule (see ``apply_replay_authorization`` /
    ``_receipt_boundary_authorized``). Such a receipt therefore contributes its
    landed footprint as ``owned`` and emits NO residual — treating it as an
    unexplained divergence would manufacture a violation a write that legitimately
    stands today never had (a mapping error, not a finding). ``divergence_explained``
    alone is NOT the test, because for a ``bound=None`` receipt it is vacuously
    False (``None != landed_primary_path``).
      * ``evidence``  — ``EMPTY_EVIDENCE``: the per-op source anchors live on the
        receipts; the aggregate carries the partition account, not a merged
        witness bundle (the witnesses ride ``apply_outcome_consistency`` / receipts).
      * ``findings``  — ``()`` (the apply layer owns the structural-divergence
        ``Finding`` verdict; this carrier is the additive checkable account).
      * ``authority`` — ``NEUTRAL_AUTHORITY`` (Pro §8 firewall; execution
        consistency rides ``apply_outcome_consistency`` (#7), not this account).
    """
    from lawvm.core.stage_result import (
        EMPTY_EVIDENCE,
        NEUTRAL_AUTHORITY,
        CoverageCertificate,
        Residual,
        StageResult,
    )
    from lawvm.core.tree_ops import structural_stage_result

    owned = 0
    residuals: list[Residual] = []
    for receipt in write_receipts:
        if receipt.bound_target_path is None:
            # No resolver binding at this granularity: no bound→landed divergence
            # to account. The landed footprint is owned; emit no residual (the #3
            # apply consumer / replay-authority gate stand such a write today).
            owned += len(receipt.declared_footprint())
            continue
        per_op = structural_stage_result(materialized_ir, receipt)
        owned += per_op.coverage.owned
        residuals.extend(per_op.residuals)

    violation = len(residuals)
    coverage = CoverageCertificate(
        unit="paths",
        total=owned + violation,
        owned=owned,
        violation=violation,
        totality_claimed=True,
    )
    return StageResult(
        value=materialized_ir,
        evidence=EMPTY_EVIDENCE,
        residuals=tuple(residuals),
        findings=(),
        coverage=coverage,
        authority=NEUTRAL_AUTHORITY,
    )


def aggregate_canonical_op_stage(
    canonical_op_stages: tuple["StageResult[list[ResolvedOp]]", ...],
) -> "StageResult[None]":
    """Aggregate the per-amendment canonical-op StageResult accounts (WAIST #6).

    Each amendment's ``compile_amendment_ops`` builds one canonical-op
    ``StageResult`` (``build_canonical_op_stage``: coverage ``unit="candidate_ops"``,
    ``owned`` = #emitted resolved ops, ``violation`` = #rejected/declined candidate
    ops, one blocking ``unowned_violation`` residual per decline — the exact #6
    typed-residual partition that backs the decline single-channel). This folds
    those per-amendment accounts — captured FAITHFULLY off the producer via the
    ``ReplayResult.source_compilation`` owner, NOT re-derived from the stage-tagless union
    findings — into the single ``StageResult`` the certificate dossier routes:

      * ``coverage``  — the SUM of the per-amendment partitions: ``owned`` = sum of
        every amendment's emitted-op count; ``violation`` = sum of every
        amendment's declined-op count; ``unit="candidate_ops"``,
        ``total = owned + violation`` so ``is_partition()`` holds.
      * ``residuals`` — the union of every per-amendment blocking/typed canonical-op
        residual (the compile declines). EMPTY only when no amendment declined a
        candidate op; the strict-rejection declines that exist on some statutes are
        the genuine canonical-op residue and ride through here unchanged.
      * ``findings``  — every per-amendment ``stage.findings`` entry, concatenated
        in producer order. Omitting a finding from this tuple would hash a
        partial ledger. Blocking decline verdicts still ride the #6 residual
        channel.
      * ``value``     — ``None`` (the per-amendment resolved-op lists are not a
        single replay-level value; the account carries the partition, not a merged
        op list).
      * ``evidence``  — stable de-duplicated source-expression-language
        witnesses paired with those receipts; ``authority`` —
        ``NEUTRAL_AUTHORITY`` (compile evidence is not execution authority —
        that rides #7).
    """
    from lawvm.core.stage_result import (
        NEUTRAL_AUTHORITY,
        CoverageCertificate,
        EvidenceBundle,
        Residual,
        StageResult,
    )
    from lawvm.core.source_witness import SourceWitness

    owned = 0
    violation = 0
    residuals: list[Residual] = []
    findings = []
    evidence_witnesses = []
    for stage in canonical_op_stages:
        owned += stage.coverage.owned
        violation += stage.coverage.violation
        residuals.extend(stage.residuals)
        findings.extend(stage.findings)
        for witness in stage.evidence.witnesses:
            if (
                type(witness) is SourceWitness
                and witness.source_role == "fi_source_expression_language"
                and witness not in evidence_witnesses
            ):
                evidence_witnesses.append(witness)
    coverage = CoverageCertificate(
        unit="candidate_ops",
        total=owned + violation,
        owned=owned,
        violation=violation,
        totality_claimed=True,
    )
    return StageResult(
        value=None,
        evidence=EvidenceBundle(witnesses=tuple(evidence_witnesses)),
        residuals=tuple(residuals),
        findings=tuple(findings),
        coverage=coverage,
        authority=NEUTRAL_AUTHORITY,
    )


def _assert_finland_timeline_safe_ops(lo_ops_out: list[LegalOperation]) -> None:
    """Reject Finland replay ops that still depend on core tombstone quirks.

    Finland should not rely on payload-less ``replace`` semantics in
    ``compile_timelines()``. If a replay path still emits that shape, the fix
    belongs upstream in Finland replay emission, not as a replay-products shim.
    """
    for op in lo_ops_out:
        if op.action is not StructuralAction.REPLACE:
            continue
        if op.payload is not None:
            continue
        if op.op_id.startswith("snapshot_"):
            continue
        raise RuntimeError(
            "FI_TIMELINE_PAYLOADLESS_REPLACE: Finland replay emitted "
            f"payload-less replace for {op.target} (op_id={op.op_id or '<missing-op-id>'}). "
            "Emit explicit repeal semantics or a real replacement payload before "
            "timeline compilation."
        )


def fi_slot_identity_norm(label: str) -> str:
    """Normalize Finnish labels for sibling slot-collision diagnostics."""
    return _norm_num_token(label)


def _fi_label_collision_invariant_messages(tree: IRNode, *, surface: str) -> tuple[str, ...]:
    return tuple(
        f"{surface}:{result.message}"
        for result in run_label_normalization_collision_detector(
            tree,
            fi_slot_identity_norm,
            detector=_FI_SLOT_IDENTITY_NORMALIZER_NAME,
        )
    )


def _fi_root_num_text(kind: IRNodeKind, label: str) -> str | None:
    """Return Finnish-facing NUM child text for migrated roots."""
    kind_value = str(kind)
    if kind_value == IRNodeKind.SECTION.value:
        return f"{label} §"
    if kind_value == IRNodeKind.CHAPTER.value:
        return f"{label} luku"
    return None


@dataclass(frozen=True, slots=True)
class EditorialRepealNoticeSubstringWitness:
    """Evidence for one editorial-repeal-notice recognised by raw-text substring.

    No typed marker yet owns "the materialized/oracle consolidation text itself
    declares this provision repealed". When the typed
    ``lawvm_repeal_placeholder`` attr is absent but the ``kumottu`` substring
    fires, the placeholder-restoration guard keeps the substring decision and
    records this witness so the residual surface predicate is accounted for
    (leak-ledger rank 15; AGENTS §1.11–§1.12).
    """

    kind: str
    label: str
    clause_text: str
    witness_rule_id: str = FI_EDITORIAL_REPEAL_NOTICE_SUBSTRING_RULE_ID


@dataclass(frozen=True, slots=True)
class VtsRepealPlaceholderProjectionProof:
    """Exact typed proof for one Finland-visible whole-provision tombstone.

    Core PIT state keeps a sourced repeal absent.  Finland may project the
    replay-owned dotted shell only for the distinct VTS construction family,
    after binding the selected tombstone to exactly one canonical repeal op by
    address, source statute, and temporal coordinates.  This evidence carrier
    records that binding; it never grants replay authority or reconstructs text.
    """

    address: LegalAddress
    source_statute: str
    effective: str
    enacted: str
    operation_id: str
    operation_sequence: int
    parse_rule_id: str
    rule_id: str = FI_VTS_REPEAL_PLACEHOLDER_PROJECTION_RULE_ID

    def __post_init__(self) -> None:
        if not self.address.path:
            raise ValueError(
                "VtsRepealPlaceholderProjectionProof.address must be non-empty"
            )
        if not self.source_statute or not self.operation_id:
            raise ValueError(
                "VtsRepealPlaceholderProjectionProof requires source_statute "
                "and operation_id"
            )
        if self.operation_sequence < 0:
            raise ValueError(
                "VtsRepealPlaceholderProjectionProof.operation_sequence must "
                "be non-negative"
            )
        if self.parse_rule_id != RecognizerId.REPEAL_VTS_VOIMAANTULO.value:
            raise ValueError(
                "VtsRepealPlaceholderProjectionProof requires the typed VTS "
                "repeal parse rule"
            )


def _content_is_repeal_placeholder(node: IRNode) -> bool:
    return node.attrs.get("lawvm_repeal_placeholder") == "1"


def _content_is_editorial_repeal_notice(
    node: IRNode,
    *,
    witness_sink: list[EditorialRepealNoticeSubstringWitness] | None = None,
) -> bool:
    """Whether ``node`` already shows an editorial repeal notice.

    Typed-first: a replay-minted repeal placeholder (the typed
    ``lawvm_repeal_placeholder`` attr) is the authoritative marker and is
    consulted first. Only when no typed marker is present do we fall back to the
    residual ``kumottu`` substring scan of the rendered text — and that residual
    path is witnessed, never silent: when ``witness_sink`` is provided, each
    firing appends an ``EditorialRepealNoticeSubstringWitness`` so the
    surface-predicate decision is reachable from a public surface.
    """
    if _content_is_repeal_placeholder(node):
        return True
    # Aggregate container text may include a descendant's editorial
    # ``kumottu`` notice.  Treating that text as the container's own notice
    # stops this recursive projection at BODY/HCONTAINER/CHAPTER roots and
    # silently drops sibling subsection tombstones.  Containers remain
    # traversable; the surface fallback is evaluated on their owned children.
    if node.kind in {
        IRNodeKind.BODY,
        IRNodeKind.HCONTAINER,
        IRNodeKind.PART,
        IRNodeKind.CHAPTER,
    }:
        return False
    text = irnode_to_text(node).casefold()
    if "kumottu" not in text:
        return False
    if witness_sink is not None:
        witness_sink.append(
            EditorialRepealNoticeSubstringWitness(
                kind=str(node.kind.value),
                label=str(node.label or ""),
                clause_text=irnode_to_text(node)[:400],
            )
        )
    return True


def fi_product_tree_invariant_violations(
    tree: IRNode,
    profile: TreeInvariantProfile,
    *,
    base_final_provisions_labels: frozenset[str] = frozenset(),
) -> tuple[TreeInvariantViolation, ...]:
    """Collect FI product tree invariants after FI source-shape allowances.

    ``base_final_provisions_labels`` (from ``base_final_provisions_section_labels``
    over the base IR) additionally suppresses mixed_hierarchy rows for sections
    that are base-authored in a bare final-provisions block — benign editorial
    artifacts, not replay INSERT-hoists.  Purely diagnostic filtering: these
    functions feed only ``product_invariant_violations`` /
    ``typed_product_tree_invariant_violations`` metadata, never tree production.
    """
    return tuple(
        violation
        for violation in collect_tree_invariant_violations(tree, profile)
        if not is_terminal_fi_commencement_section_violation(tree, violation)
        and not is_base_authored_final_provisions_section_violation(
            violation, base_final_provisions_labels
        )
    )


def fi_product_tree_invariant_messages(
    tree: IRNode,
    profile: TreeInvariantProfile,
    *,
    base_final_provisions_labels: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    return tuple(
        f"{profile.surface}:{violation.message}"
        for violation in fi_product_tree_invariant_violations(
            tree,
            profile,
            base_final_provisions_labels=base_final_provisions_labels,
        )
    )


def fi_product_tree_invariant_dicts(
    tree: IRNode,
    profile: TreeInvariantProfile,
    *,
    base_final_provisions_labels: frozenset[str] = frozenset(),
) -> tuple[dict[str, WireValue], ...]:
    return project_tree_invariant_dicts(
        fi_product_tree_invariant_violations(
            tree,
            profile,
            base_final_provisions_labels=base_final_provisions_labels,
        ),
        profile,
    )


def _fold_hcontainer_direct_sections(fold: IRNode) -> tuple[IRNode, ...]:
    """Return section nodes that live directly under the fold provisions wrapper."""
    provisions_node = _fold_provisions_node(fold)
    if provisions_node is None:
        return ()
    return tuple(
        child
        for child in provisions_node.children
        if child.kind is IRNodeKind.SECTION and child.label
    )


def _fold_provisions_node(fold: IRNode) -> IRNode | None:
    if (
        fold.kind is IRNodeKind.BODY
        and len(fold.children) == 1
        and fold.children[0].kind is IRNodeKind.HCONTAINER
        and fold.children[0].attrs.get("name") == "statuteProvisionsWrapper"
    ):
        return fold.children[0]

    provisions_parent = _find_provisions_parent(fold)
    if not provisions_parent:
        return None
    return _tops_resolve(fold, provisions_parent)


def _fold_provisions_has_hierarchical_roots(fold: IRNode) -> bool:
    provisions_node = _fold_provisions_node(fold)
    if provisions_node is None:
        return False
    return any(child.kind in {IRNodeKind.PART, IRNodeKind.CHAPTER} for child in provisions_node.children)


_FI_PROVISIONS_WRAPPER_NAME = "statuteProvisionsWrapper"
_FI_CHAPTER_SECTION_EID_RE = compile_classifier_regex(
    r"^chp_(?P<chapter>[^_]+)__sec_",
    classifier_id="finland.replay_products.FI_CHAPTER_SECTION_EID_RE",
    enable_prefilter=True,
)


def _ensure_body_hcontainer(ir: IRNode) -> tuple[IRNode, tuple[tuple[str, str], ...]]:
    """Return body IR with an hcontainer child and that container's path."""
    for child in ir.children:
        if child.kind is IRNodeKind.HCONTAINER:
            return ir, (("hcontainer", child.label or ""),)
    new_hcontainer = IRNode(kind=IRNodeKind.HCONTAINER, children=())
    return (
        IRNode(
            kind=ir.kind,
            label=ir.label,
            text=ir.text,
            attrs=dict(ir.attrs),
            children=ir.children + (new_hcontainer,),
        ),
        (("hcontainer", ""),),
    )


def _ensure_body_provisions_hcontainer(
    ir: IRNode,
) -> tuple[IRNode, tuple[tuple[str, str], ...]]:
    """Return body IR with a ``statuteProvisionsWrapper`` hcontainer child + path.

    Like :func:`_ensure_body_hcontainer` but NEVER picks an unrelated body
    hcontainer (``attachments`` / ``conclusions``) — operative sections
    misplaced at body root must be re-homed into a provisions wrapper, not
    railed into attachment lists. If a wrapper already exists, use it.
    Otherwise insert a new ``statuteProvisionsWrapper`` hcontainer BEFORE
    the first attachments/conclusions hcontainer (so the wrapper sits in
    the editorial canonical position — chapters first, then provisions
    wrapper if no chapters are co-located, then attachments/conclusions).

    AGENTS.md §1.0 mutation boundary + §1.6 unstated migration: a
    section being re-homed at the body root because it was misplaced by
    a snapshot-relative apply path must carry an explicit ``name``
    witness — the provisions wrapper is the FI editorial canonical
    container for §N-level top-level provisions, never an attachment
    wrapper.
    """
    for child in ir.children:
        if (
            child.kind is IRNodeKind.HCONTAINER
            and child.attrs.get("name") == _FI_PROVISIONS_WRAPPER_NAME
        ):
            return ir, (("hcontainer", child.label or ""),)
    new_wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"name": _FI_PROVISIONS_WRAPPER_NAME},
        children=(),
    )
    insert_index = len(ir.children)
    for index, child in enumerate(ir.children):
        if (
            child.kind is IRNodeKind.HCONTAINER
            and child.attrs.get("name") in ("attachments", "conclusions")
        ):
            insert_index = index
            break
    return (
        IRNode(
            kind=ir.kind,
            label=ir.label,
            text=ir.text,
            attrs=dict(ir.attrs),
            children=ir.children[:insert_index] + (new_wrapper,) + ir.children[insert_index:],
        ),
        (("hcontainer", ""),),
    )


def _iter_sections(node: IRNode) -> tuple[IRNode, ...]:
    sections: list[IRNode] = []

    def _walk(current: IRNode) -> None:
        if current.kind is IRNodeKind.SECTION:
            sections.append(current)
        for child in current.children:
            _walk(child)

    _walk(node)
    return tuple(sections)


def _chapter_label_from_section_eid(node: IRNode) -> str:
    e_id = str(node.attrs.get("eId") or "")
    match = _FI_CHAPTER_SECTION_EID_RE.match(e_id)  # lawvm-regex: prefilter fixed-shape eId chapter/section locator parse (structural id, mints no legal state)
    if match is None:
        return ""
    return match.group("chapter").replace("_", " ")


def _is_materialized_provisions_wrapper_candidate(node: IRNode, replay_fold: IRNode) -> bool:
    if node.kind is not IRNodeKind.HCONTAINER:
        return False
    if node.attrs.get("name") == "attachments":
        return False
    if node.attrs.get("name") not in (None, "", _FI_PROVISIONS_WRAPPER_NAME):
        return False
    fold_labels = {
        section.label for section in _fold_hcontainer_direct_sections(replay_fold) if section.label
    }
    if not fold_labels:
        return False
    candidate_labels = {
        child.label for child in node.children if child.kind is IRNodeKind.SECTION and child.label
    }
    return bool(candidate_labels & fold_labels)


def project_materialized_provisions_wrapper(materialized: IRNode, replay_fold: IRNode) -> IRNode:
    """Project fold-owned provisions-wrapper children into materialized legal topology.

    Core PIT materialization preserves unlabeled hcontainer path shape but loses
    the Finland-local ``statuteProvisionsWrapper`` attribute.  For materialized
    products, that wrapper is only a source/editorial carrier: direct sections
    either belong directly under the body, or, when the materialized product has
    chapter shells and the section eId says ``chp_N__sec_X``, under that chapter.
    """
    if materialized.kind is not IRNodeKind.BODY:
        return materialized

    wrapper_index = next(
        (
            index
            for index, child in enumerate(materialized.children)
            if _is_materialized_provisions_wrapper_candidate(child, replay_fold)
        ),
        None,
    )
    if wrapper_index is None:
        return materialized
    wrapper = materialized.children[wrapper_index]

    has_hierarchical_roots = any(
        child.kind in {IRNodeKind.PART, IRNodeKind.CHAPTER}
        for index, child in enumerate(materialized.children)
        if index != wrapper_index
    )
    # A materialized body may consist solely of the provisions wrapper while
    # that wrapper itself owns the statute's part/chapter roots.  In that
    # shape, flattening the wrapper would silently hoist its direct orphan
    # sections beside those roots (for example 2017/320 §270).  The fold
    # wrapper is the only typed owner of that editorial placement, so retain
    # it until a later projection has an explicit chapter destination.
    if not has_hierarchical_roots and any(
        child.kind in {IRNodeKind.PART, IRNodeKind.CHAPTER}
        for child in wrapper.children
    ):
        return materialized
    if not has_hierarchical_roots:
        rebuilt = tuple(
            grandchild
            for index, child in enumerate(materialized.children)
            for grandchild in ((child.children) if index == wrapper_index else (child,))
        )
        return dc_replace(materialized, children=rebuilt)

    chapter_indices = {
        child.label: index
        for index, child in enumerate(materialized.children)
        if child.kind is IRNodeKind.CHAPTER and child.label
    }
    if not chapter_indices:
        return materialized

    children = list(materialized.children)
    wrapper_children: list[IRNode] = []
    moved_by_chapter: dict[str, list[IRNode]] = {}
    for child in wrapper.children:
        if child.kind is not IRNodeKind.SECTION or not child.label:
            wrapper_children.append(child)
            continue
        chapter_label = _chapter_label_from_section_eid(child)
        if not chapter_label or chapter_label not in chapter_indices:
            wrapper_children.append(child)
            continue
        moved_by_chapter.setdefault(chapter_label, []).append(child)

    if not moved_by_chapter:
        return materialized

    for chapter_label, moved in moved_by_chapter.items():
        chapter_index = chapter_indices[chapter_label]
        chapter = children[chapter_index]
        existing_labels = {
            child.label
            for child in chapter.children
            if child.kind is IRNodeKind.SECTION and child.label
        }
        chapter_children = list(chapter.children)
        for moved_section in moved:
            if moved_section.label in existing_labels:
                continue
            target_key = default_label_sort_key(moved_section.label)
            insert_at = len(chapter_children)
            for index, existing in enumerate(chapter_children):
                if existing.kind is not IRNodeKind.SECTION or existing.label is None:
                    continue
                if default_label_sort_key(existing.label) > target_key:
                    insert_at = index
                    break
            chapter_children.insert(insert_at, moved_section)
            if moved_section.label is not None:
                existing_labels.add(moved_section.label)
        children[chapter_index] = dc_replace(chapter, children=tuple(chapter_children))

    if wrapper_children:
        children[wrapper_index] = dc_replace(wrapper, children=tuple(wrapper_children))
    else:
        del children[wrapper_index]
    return dc_replace(materialized, children=tuple(children))


def _split_operatives_from_attachments_wrapper(materialized: IRNode, replay_fold: IRNode) -> IRNode:
    """Move misplaced operative sections out of a direct attachments wrapper.

    Finland AKN often represents all top-level legal provisions inside an
    unlabeled ``hcontainer``.  In a malformed PIT product, core timeline
    materialization can restore fold-owned direct sections into the direct
    ``name="attachments"`` hcontainer because unlabeled hcontainer paths do not
    carry attrs.  Split only direct section children whose labels are witnessed
    by the replay fold's provisions wrapper; actual appendix children remain in
    ``attachments``.
    """
    if materialized.kind is not IRNodeKind.BODY:
        return materialized

    attachments_index = next(
        (
            index
            for index, child in enumerate(materialized.children)
            if child.kind is IRNodeKind.HCONTAINER and child.attrs.get("name") == "attachments"
        ),
        None,
    )
    if attachments_index is None:
        return materialized
    attachments = materialized.children[attachments_index]

    fold_labels = {section.label for section in _fold_hcontainer_direct_sections(replay_fold) if section.label}
    if not fold_labels:
        return materialized
    if _fold_provisions_has_hierarchical_roots(replay_fold):
        return materialized

    labels_outside_attachments = {
        node.label
        for index, sibling in enumerate(materialized.children)
        if index != attachments_index
        for node in _iter_sections(sibling)
        if node.label
    }

    moved: list[IRNode] = []
    kept: list[IRNode] = []
    for child in attachments.children:
        if (
            child.kind is IRNodeKind.SECTION
            and child.label in fold_labels
            and child.label not in labels_outside_attachments
        ):
            moved.append(child)
        else:
            kept.append(child)
    if not moved:
        return materialized

    provisions_index = next(
        (
            index
            for index, child in enumerate(materialized.children)
            if child.kind is IRNodeKind.HCONTAINER and child.attrs.get("name") == _FI_PROVISIONS_WRAPPER_NAME
        ),
        None,
    )
    if provisions_index is None:
        provisions = IRNode(
            kind=IRNodeKind.HCONTAINER,
            attrs={"name": _FI_PROVISIONS_WRAPPER_NAME},
            children=tuple(moved),
        )
    else:
        existing = materialized.children[provisions_index]
        existing_labels = {
            child.label for child in existing.children if child.kind is IRNodeKind.SECTION and child.label
        }
        provisions = dc_replace(
            existing,
            children=existing.children
            + tuple(child for child in moved if child.label not in existing_labels),
        )

    repaired_attachments = dc_replace(attachments, children=tuple(kept))
    rebuilt: list[IRNode] = []
    if provisions_index is None:
        for index, child in enumerate(materialized.children):
            if index == attachments_index:
                rebuilt.append(provisions)
                rebuilt.append(repaired_attachments)
            else:
                rebuilt.append(child)
    else:
        for index, child in enumerate(materialized.children):
            if index == provisions_index:
                rebuilt.append(provisions)
            elif index == attachments_index:
                rebuilt.append(repaired_attachments)
            else:
                rebuilt.append(child)
    return dc_replace(materialized, children=tuple(rebuilt))


def _all_section_paths(tree: IRNode, label: str) -> list[tuple[tuple[str, str], ...]]:
    """Return all section paths using the same root-relative format as ``find()``."""
    paths: list[tuple[tuple[str, str], ...]] = []

    def _walk(node: IRNode, prefix: tuple[tuple[str, str], ...]) -> None:
        for child in node.children:
            child_path = prefix + ((_kind_str(child.kind), child.label or ""),)
            if child.kind is IRNodeKind.SECTION and child.label == label:
                paths.append(child_path)
            _walk(child, child_path)

    _walk(tree, ())
    return paths


def _section_label_number(label: str) -> int | None:
    digits: list[str] = []
    for char in label.strip():
        if not char.isdigit():
            break
        digits.append(char)
    if not digits:
        return None
    return int("".join(digits))


def _scoped_section_has_local_numeric_siblings(
    tree: IRNode,
    parent_path: tuple[tuple[str, str], ...],
    label: str,
) -> bool:
    target_number = _section_label_number(label)
    if target_number is None:
        return False
    parent_node = _tops_resolve(tree, parent_path)
    if parent_node is None:
        return False
    sibling_numbers = [
        number
        for child in parent_node.children
        if child.kind is IRNodeKind.SECTION
        and child.label != label
        for number in (_section_label_number(child.label or ""),)
        if number is not None
    ]
    if not sibling_numbers:
        return False
    return min(sibling_numbers) <= target_number <= max(sibling_numbers)


def _section_eid_confirms_chapter_path(
    section: IRNode,
    section_path: tuple[tuple[str, str], ...],
) -> bool:
    if len(section_path) < 2:
        return False
    parent_kind, parent_label = section_path[-2]
    if parent_kind != "chapter" or not parent_label:
        return False
    return _chapter_label_from_section_eid(section) == parent_label


def _has_repeated_scoped_section_label(
    tree: IRNode,
    section_paths: Sequence[tuple[tuple[str, str], ...]],
) -> bool:
    scoped_parent_paths = {
        section_path[:-1]
        for section_path in section_paths
        if section_path[:-1]
        and (parent := _tops_resolve(tree, section_path[:-1])) is not None
        and parent.kind is not IRNodeKind.HCONTAINER
    }
    return len(scoped_parent_paths) > 1


def _fold_has_section_at_materialized_path(
    replay_fold: IRNode,
    materialized: IRNode,
    section_path: tuple[tuple[str, str], ...],
    section_paths: Sequence[tuple[tuple[str, str], ...]],
) -> bool:
    """Return whether replay fold owns ``section_path`` through its provisions wrapper.

    Finland source statutes commonly wrap legal roots in
    ``statuteProvisionsWrapper``.  PIT materialization projects that wrapper
    away, so a scoped materialized path such as ``chapter:2/section:1`` may be
    present in the fold as ``hcontainer:/chapter:2/section:1``.  Reconciliation
    must treat that as a fold-owned scoped section, not as a misplaced direct
    wrapper section sharing the same bare label.  The fold can also contain a
    real direct section with the same label; in that collision family, keep a
    scoped materialized section only when its eId confirms the chapter path or
    the materialized product shows repeated scoped occurrences of that label.
    """
    if _tops_resolve(replay_fold, section_path) is not None:
        return True
    provisions_parent = _find_provisions_parent(replay_fold)
    if not provisions_parent:
        return False
    fold_section = _tops_resolve(replay_fold, provisions_parent + section_path)
    if fold_section is None:
        return False
    materialized_section = _tops_resolve(materialized, section_path)
    return (
        materialized_section is not None
        and _section_eid_confirms_chapter_path(materialized_section, section_path)
    ) or _has_repeated_scoped_section_label(materialized, section_paths)


def _reconcile_materialized_fold_hcontainer_sections(
    materialized: IRNode,
    replay_fold: IRNode,
) -> IRNode:
    """Restore fold-owned hcontainer-direct sections lost during PIT export.

    Timeline materialization can flatten the provisions wrapper and/or misplace
    orphan sections under inferred chapters.  When replay fold keeps a section
    as a direct child of the provisions hcontainer, export must preserve that
    editorial placement instead of hoisting it beside parts or rebinding it to
    a chapter container.
    """
    if materialized.kind is not replay_fold.kind:
        return materialized

    direct_fold_sections = _fold_hcontainer_direct_sections(replay_fold)
    if not direct_fold_sections:
        return materialized

    result = _split_operatives_from_attachments_wrapper(materialized, replay_fold)
    fold_has_hierarchical_roots = _fold_provisions_has_hierarchical_roots(replay_fold)
    synthesized_parent_paths: set[tuple[tuple[str, str], ...]] = set()
    if fold_has_hierarchical_roots:
        for fold_section in direct_fold_sections:
            label = fold_section.label or ""
            if not label:
                continue
            for section_path in _all_section_paths(result, label):
                parent_path = section_path[:-1]
                parent_node = _tops_resolve(result, parent_path) if parent_path else result
                if (
                    parent_node is not None
                    and parent_node.attrs.get("lawvm_synthesized_container") == "active_descendant"
                ):
                    synthesized_parent_paths.add(parent_path)
    allowed_synthesized_parent_paths = (
        synthesized_parent_paths if len(synthesized_parent_paths) == 1 else set()
    )
    for fold_section in direct_fold_sections:
        label = fold_section.label or ""
        section_paths = _all_section_paths(result, label)
        if not section_paths:
            continue

        hcontainer_paths: list[tuple[tuple[str, str], ...]] = []
        misplaced_paths: list[tuple[tuple[str, str], ...]] = []
        for section_path in section_paths:
            parent_path = section_path[:-1]
            parent_node = _tops_resolve(result, parent_path) if parent_path else result
            if parent_node is not None and parent_node.kind is IRNodeKind.HCONTAINER:
                hcontainer_paths.append(section_path)
            elif (
                parent_path in allowed_synthesized_parent_paths
                and parent_node is not None
                and parent_node.attrs.get("lawvm_synthesized_container") == "active_descendant"
            ):
                # Core PIT synthesis creates this ancestor because the active
                # timeline address requires it.  Treating the child as a
                # misplaced fold-wrapper section would destroy the materialized
                # legal address and move the text to the end of the body.
                continue
            elif (
                parent_path
                and parent_node is not None
                and parent_node.attrs.get("lawvm_synthesized_container") != "active_descendant"
                and (
                    _fold_has_section_at_materialized_path(
                        replay_fold, result, section_path, section_paths
                    )
                    or _scoped_section_has_local_numeric_siblings(result, parent_path, label)
                )
            ):
                # A fold-owned scoped section with the same numeric label is
                # not a misplaced fold-wrapper child.  Moving it would erase
                # its legal address (for example chapter:3a/section:4) and
                # corrupt PIT export whenever the statute also has a body-level
                # section:4.  A scoped path that is not present in replay fold
                # is still allowed when its numeric label belongs to the local
                # sibling run; this preserves real chapter sections after PIT
                # projection without keeping stray collisions such as 4a/59a.
                continue
            else:
                misplaced_paths.append(section_path)

        if not misplaced_paths:
            continue

        canonical_node = _tops_resolve(result, misplaced_paths[0])
        if canonical_node is None:
            continue

        for misplaced_path in reversed(misplaced_paths):
            result = _remove_at(result, misplaced_path)

        if hcontainer_paths:
            continue

        # Section was misplaced at body root. Re-home:
        # * When the fold provisions wrapper carries hierarchical roots
        #   (a Part/Chapter child alongside the operative section) — the
        #   body-root misplacement is editorial-Loss territory. Use the
        #   provisions-wrapper helper so the section is preserved as a
        #   direct child of ``statuteProvisionsWrapper`` (e.g. 2002/1248
        #   §39 "Voimaantulo- ..." alongside chapters 1–5). AGENTS.md §1.0
        #   mutation boundary + §1.6 unstated migration.
        # * When the fold wrapper has NO hierarchical roots (the operative
        #   section is the wrapper's only direct child) — leave the body
        #   root hcontainer unchanged so the assembly-time split step
        #   fires its ``MATERIALIZED_ATTACHMENTS_WRAPPER_SPLIT`` finding.
        #   2009/1182 §1-§4 (no chapters) ride this path: assembly-split
        #   moves them out of ``attachments`` into a fresh wrapper + mints
        #   the split-finding witness the test pins. Not gating here
        #   would suppress the assembly split entirely.
        if fold_has_hierarchical_roots:
            result, hcontainer_path = _ensure_body_provisions_hcontainer(result)
        else:
            result, hcontainer_path = _ensure_body_hcontainer(result)
        result = _insert_sorted(result, hcontainer_path, canonical_node)

    return result


def _prove_vts_repeal_placeholder_projections(
    *,
    tombstones: Sequence[TombstoneRecord],
    legal_operations: Sequence[LegalOperation],
) -> tuple[VtsRepealPlaceholderProjectionProof, ...]:
    """Bind selected tombstones to unique typed VTS repeal operations.

    A generic sourced-repeal tombstone proves legal absence, not Finland's
    editorial choice to retain a dotted whole-provision shell.  That projection
    is admitted only when the same address/source/date coordinates identify
    exactly one canonical repeal operation and both of its typed witness fields
    identify the VTS repeal grammar family.  Ambiguity and ordinary johtolause
    repeals fail closed to absence.
    """

    repeal_ops_by_address: dict[LegalAddress, list[LegalOperation]] = {}
    for operation in legal_operations:
        if operation.action is not StructuralAction.REPEAL:
            continue
        repeal_ops_by_address.setdefault(operation.target, []).append(operation)

    proofs: list[VtsRepealPlaceholderProjectionProof] = []
    vts_rule_id = RecognizerId.REPEAL_VTS_VOIMAANTULO.value
    for tombstone in tombstones:
        if tombstone.disposition != "repeal":
            continue
        matching = tuple(
            operation
            for operation in (repeal_ops_by_address[tombstone.address] if tombstone.address in repeal_ops_by_address else ())
            if operation.source is not None
            and operation.source.statute_id == tombstone.source_statute
            and operation.source.effective == tombstone.effective
            and operation.source.enacted == tombstone.enacted
        )
        if len(matching) != 1:
            continue
        operation = matching[0]
        parse_witness = operation.parse_witness
        if (
            operation.witness_rule_id != vts_rule_id
            or parse_witness is None
            or parse_witness.rule_id != vts_rule_id
        ):
            continue
        proofs.append(
            VtsRepealPlaceholderProjectionProof(
                address=tombstone.address,
                source_statute=tombstone.source_statute,
                effective=tombstone.effective,
                enacted=tombstone.enacted,
                operation_id=operation.op_id,
                operation_sequence=operation.sequence,
                parse_rule_id=parse_witness.rule_id,
            )
        )
    return tuple(proofs)


def _should_restore_repeal_placeholder(
    node: IRNode,
    *,
    address: LegalAddress,
    proved_projection_addresses: frozenset[LegalAddress],
    item_repeal_tombstone_addresses: frozenset[LegalAddress],
) -> bool:
    """Return whether a replay-only placeholder is visible in FI export.

    Repealed whole provisions ordinarily stay absent in the materialized state.
    Subsection slots keep the existing dotted-text convention. Item/paragraph
    slots are restored when the typed PIT materialization account carries an
    exact sourced-repeal tombstone and replay already owns a typed placeholder
    at that address. This is a projection-only policy: it does not reconstruct
    text or authorize a mutation. A paragraph without that exact tombstone still
    requires the named stale-slot recovery marker. A whole provision is retained
    only when an exact-address sourced tombstone is uniquely bound to the typed
    VTS repeal family.
    """
    if not _content_is_repeal_placeholder(node):
        return False
    if address in proved_projection_addresses:
        return True
    if (
        node.kind in {IRNodeKind.PARAGRAPH, IRNodeKind.ITEM}
        and address in item_repeal_tombstone_addresses
    ):
        return True
    if node.kind is IRNodeKind.SUBSECTION:
        return True
    return node.kind is IRNodeKind.PARAGRAPH and node.attrs.get("lawvm_restore_materialized_stale_item_slot") == "1"


def _restore_replay_fold_repeal_placeholders(
    materialized: IRNode,
    replay_fold: IRNode,
    *,
    projection_proofs: Sequence[VtsRepealPlaceholderProjectionProof] = (),
    tombstones: Sequence[TombstoneRecord] = (),
    witness_sink: list[EditorialRepealNoticeSubstringWitness] | None = None,
    _parent_address: LegalAddress | None = None,
    _proved_projection_addresses: frozenset[LegalAddress] | None = None,
    _item_repeal_tombstone_addresses: frozenset[LegalAddress] | None = None,
) -> IRNode:
    """Carry replay-owned dotted-text placeholders through PIT export.

    Core materialization treats tombstones as absence. Finland's official
    consolidation export profile intentionally keeps repeal placeholders as
    visible dotted-text slots. This pass is Finland-local and copies only nodes
    that replay already marked as repeal placeholders. Whole provisions require
    a typed VTS projection proof at the exact legal address; a generic sourced
    tombstone does not independently authorize or reconstruct a whole
    provision. Item/paragraph slots have a narrower policy: an exact sourced
    repeal tombstone may preserve a replay-owned placeholder because the
    placeholder was already minted by the typed item-repeal apply path.

    ``witness_sink`` collects ``EditorialRepealNoticeSubstringWitness`` rows for
    every node where the residual ``kumottu`` substring path (not the typed
    ``lawvm_repeal_placeholder`` attr) decided the node was already an editorial
    repeal notice, so that surface-predicate decision is no longer silent.
    """
    proved_projection_addresses = (
        frozenset(proof.address for proof in projection_proofs)
        if _proved_projection_addresses is None
        else _proved_projection_addresses
    )
    item_repeal_tombstone_addresses = (
        frozenset(
            tombstone.address
            for tombstone in tombstones
            if tombstone.disposition == "repeal"
            and tombstone.kind
            in {IRNodeKind.PARAGRAPH.value, IRNodeKind.ITEM.value}
        )
        if _item_repeal_tombstone_addresses is None
        else _item_repeal_tombstone_addresses
    )
    parent_address = (
        LegalAddress(path=()) if _parent_address is None else _parent_address
    )
    address = LegalAddress(
        path=(
            parent_address.path
            if replay_fold.label is None
            else parent_address.path + ((replay_fold.kind.value, replay_fold.label),)
        )
    )
    if materialized.kind is not replay_fold.kind or materialized.label != replay_fold.label:
        return materialized
    if _content_is_editorial_repeal_notice(materialized, witness_sink=witness_sink):
        return materialized
    if _should_restore_repeal_placeholder(
        replay_fold,
        address=address,
        proved_projection_addresses=proved_projection_addresses,
        item_repeal_tombstone_addresses=item_repeal_tombstone_addresses,
    ):
        return replay_fold
    if not replay_fold.children:
        return materialized

    replay_children = replay_fold.children
    provisions_wrapper = next(
        (
            child
            for child in replay_fold.children
            if child.kind is IRNodeKind.HCONTAINER
            and child.attrs.get("name") == "statuteProvisionsWrapper"
        ),
        None,
    )
    if (
        materialized.kind is IRNodeKind.BODY
        and provisions_wrapper is not None
        and any(child.label is not None for child in materialized.children)
    ):
        # Core PIT may flatten the provisions wrapper into direct BODY
        # children while retaining other hcontainers.  Reattach only the
        # wrapper's own labeled children as the source candidate set; this is
        # the same typed source ownership used by the single-wrapper path.
        replay_children = provisions_wrapper.children
    if (
        materialized.kind is IRNodeKind.BODY
        and len(replay_children) == 1
        and replay_children[0].kind is IRNodeKind.HCONTAINER
        and replay_children[0].attrs.get("name") == "statuteProvisionsWrapper"
    ):
        replay_children = replay_children[0].children

    # PIT materialization may project the provisions wrapper into a different
    # unlabeled hcontainer (or keep several hcontainers for attachments and
    # entry-into-force material).  The label-key recursion below deliberately
    # does not cross an unlabeled container, so without this small structural
    # match replay-owned subsection tombstones disappear from otherwise valid
    # official-consolidation output.  Match only by wrapper name or overlapping
    # labeled child coordinates; no content is reconstructed and no hcontainer
    # is moved.  The recursive call still admits only typed placeholders already
    # present in the replay fold.
    replay_unlabeled_containers = tuple(
        child
        for child in replay_fold.children
        if child.kind is IRNodeKind.HCONTAINER and child.label is None
    )

    def _container_match(
        materialized_child: IRNode,
    ) -> IRNode | None:
        if materialized_child.kind is not IRNodeKind.HCONTAINER:
            return None
        materialized_name = str(materialized_child.attrs.get("name") or "")
        materialized_keys = {
            (child.kind, child.label)
            for child in materialized_child.children
            if child.label is not None
        }
        scored: list[tuple[int, int, int, IRNode]] = []
        for candidate in replay_unlabeled_containers:
            candidate_name = str(candidate.attrs.get("name") or "")
            candidate_keys = {
                (child.kind, child.label)
                for child in candidate.children
                if child.label is not None
            }
            same_name = int(bool(materialized_name) and materialized_name == candidate_name)
            overlap_score = len(materialized_keys & candidate_keys)
            if same_name or overlap_score:
                # A same-name empty attachment wrapper must not outrank the
                # provisions wrapper merely because its name survived PIT.  A
                # positive coordinate overlap is the stronger proof of source
                # ownership; names break ties and identify empty wrappers.
                scored.append((int(overlap_score > 0), overlap_score, same_name, candidate))
        if not scored:
            return None
        best_score = max((has_overlap, overlap, same_name) for has_overlap, overlap, same_name, _ in scored)
        best = tuple(
            candidate
            for has_overlap, overlap, same_name, candidate in scored
            if (has_overlap, overlap, same_name) == best_score
        )
        return best[0] if len(best) == 1 else None

    def _insert_missing_placeholder(children: list[IRNode], placeholder: IRNode) -> None:
        target_key = default_label_sort_key(placeholder.label)
        insert_at: int | None = None
        last_same_kind: int | None = None
        for index, child in enumerate(children):
            if child.kind is not placeholder.kind or child.label is None:
                continue
            last_same_kind = index
            if default_label_sort_key(child.label) > target_key:
                insert_at = index
                break
        if insert_at is None and last_same_kind is not None:
            insert_at = last_same_kind + 1
        if insert_at is None:
            children.append(placeholder)
            return
        children.insert(insert_at, placeholder)

    source_by_key: dict[tuple[IRNodeKind, str], IRNode] = {}
    for child in replay_children:
        if child.label is None:
            continue
        source_by_key.setdefault((child.kind, child.label), child)

    changed = False
    new_children: list[IRNode] = []
    existing_keys: set[tuple[IRNodeKind, str]] = set()
    for child in materialized.children:
        new_child = child
        if child.label is not None:
            key = (child.kind, child.label)
            existing_keys.add(key)
            source_child = source_by_key.get(key)
            if source_child is not None:
                new_child = _restore_replay_fold_repeal_placeholders(
                    child,
                    source_child,
                    projection_proofs=projection_proofs,
                    tombstones=tombstones,
                    witness_sink=witness_sink,
                    _parent_address=address,
                    _proved_projection_addresses=proved_projection_addresses,
                    _item_repeal_tombstone_addresses=item_repeal_tombstone_addresses,
                )
                changed = changed or new_child is not child
        elif child.kind is IRNodeKind.HCONTAINER:
            source_child = _container_match(child)
            if source_child is not None:
                new_child = _restore_replay_fold_repeal_placeholders(
                    child,
                    source_child,
                    projection_proofs=projection_proofs,
                    tombstones=tombstones,
                    witness_sink=witness_sink,
                    _parent_address=address,
                    _proved_projection_addresses=proved_projection_addresses,
                    _item_repeal_tombstone_addresses=item_repeal_tombstone_addresses,
                )
                changed = changed or new_child is not child
        new_children.append(new_child)

    for child in replay_children:
        if child.label is None:
            continue
        child_address = LegalAddress(
            path=address.path + ((child.kind.value, child.label),)
        )
        if not _should_restore_repeal_placeholder(
            child,
            address=child_address,
            proved_projection_addresses=proved_projection_addresses,
            item_repeal_tombstone_addresses=item_repeal_tombstone_addresses,
        ):
            continue
        if (
            child.kind is not IRNodeKind.SUBSECTION
            and child_address not in proved_projection_addresses
            and child_address not in item_repeal_tombstone_addresses
        ):
            continue
        key = (child.kind, child.label)
        if key in existing_keys:
            continue
        _insert_missing_placeholder(new_children, child)
        existing_keys.add(key)
        changed = True

    if not changed:
        return materialized
    return IRNode(
        kind=materialized.kind,
        label=materialized.label,
        text=materialized.text,
        attrs=dict(materialized.attrs),
        children=tuple(new_children),
    )


def _temporal_events_from_lo_ops(
    lo_ops: list[LegalOperation],
    *,
    target_statute: str,
    covered_commence_group_ids: frozenset[str] = frozenset(),
    covered_expiry_signatures: frozenset[tuple[str, str, str]] = frozenset(),
) -> tuple[TemporalEvent, ...]:
    """Project replay ops into explicit temporal authority for timeline mode.

    Finland replay still carries bounded fallback synthesis for replay-owned
    structural groups whose executable temporal authority has not yet been
    emitted earlier in the pipeline. Frontend-supplied temporal events remain
    authoritative; this shim only preserves existing replay behavior while the
    producer path finishes migrating fully onto explicit carriers.
    """
    events: list[TemporalEvent] = []
    seen_group_ids: set[str] = set()
    seen_expiry_keys: set[tuple[str, str, str]] = set()
    for op in lo_ops:
        group_id = str(op.group_id or "")
        source = op.source
        if source is None:
            continue
        effective_from = str(source.effective or "")
        if not group_id:
            # Some late Finland lowerers bind the operation group only when
            # the landed snapshot is emitted.  Preserve executable timing at
            # this earlier seam with an exact typed selector rather than
            # dropping the operation's commencement authority.
            if effective_from and op.op_id.strip() and source.statute_id.strip():
                events.append(
                    TemporalEvent(
                        event_id=(
                            f"fi-temporal:exact:{source.statute_id}:"
                            f"{op.op_id}:commence"
                        ),
                        kind="commence",
                        scope=TemporalScope(target_statute=target_statute),
                        effective=effective_from,
                        source=source,
                        target_operation=TemporalOperationSelector(
                            source_statute=source.statute_id,
                            operation_id=op.op_id,
                        ),
                    )
                )
            continue
        if (
            effective_from
            and group_id not in seen_group_ids
            and group_id not in covered_commence_group_ids
        ):
            seen_group_ids.add(group_id)
            scope = TemporalScope(target_statute=target_statute)
            events.append(
                TemporalEvent(
                    event_id=f"fi-temporal:{group_id}:commence",
                    kind="commence",
                    scope=scope,
                    effective=effective_from,
                    source=source,
                    activation_rule=ActivationRule(
                        kind=FIXED_DATE_KIND,
                        effective_date=effective_from,
                        raw_text=str(source.raw_text or ""),
                    ),
                    group_id=group_id,
                )
            )
        expires = str(source.expires or "")
        if not expires:
            continue
        target_address = op.target
        target_key = (
            legal_address_identity_token(target_address)
            if target_address is not None
            else ""
        )
        expiry_key = (group_id, target_key, expires)
        if expiry_key in seen_expiry_keys:
            continue
        if expiry_key in covered_expiry_signatures:
            continue
        seen_expiry_keys.add(expiry_key)
        expire_scope = TemporalScope(
            target_statute=target_statute,
            exact_addresses=(target_address,) if target_address is not None else (),
        )
        events.append(
            TemporalEvent(
                event_id=f"fi-temporal:{group_id}:expire:{target_key or 'target'}",
                kind="expire",
                scope=expire_scope,
                expires=expires,
                source=source,
                group_id=group_id,
            )
        )
    return tuple(events)


def _merge_temporal_events(
    existing: tuple[TemporalEvent, ...],
    synthesized: tuple[TemporalEvent, ...],
) -> tuple[TemporalEvent, ...]:
    """Merge temporal events without dropping pre-existing executable carriers."""
    merged = list(existing)
    events_by_id = {event.event_id: event for event in existing}

    def _signature(event: TemporalEvent) -> tuple[object, ...]:
        if event.target_operation is not None:
            return (
                event.kind,
                "exact",
                event.target_operation.source_statute,
                event.target_operation.operation_id,
                event.effective,
                event.expires,
            )
        if event.kind == "expire":
            exact_addresses = tuple(
                legal_address_identity_token(address)
                for address in event.scope.exact_addresses
            )
            return (
                event.kind,
                event.group_id,
                event.expires,
                exact_addresses,
            )
        return (
            event.kind,
            event.group_id,
        )

    seen = {_signature(event) for event in merged}
    for event in synthesized:
        previous = events_by_id.get(event.event_id)
        if previous is not None:
            if previous != event:
                raise ValueError(
                    "Finland replay temporal merge conflicting duplicate "
                    f"event_id: {event.event_id!r}"
                )
            continue
        signature = _signature(event)
        if signature in seen:
            continue
        merged.append(event)
        events_by_id[event.event_id] = event
        seen.add(signature)
    return tuple(merged)


def _lower_lifecycle_events_without_direct_temporal_duplicates(
    lifecycle_events: tuple[EffectLifecycleEvent, ...],
    direct_temporal_events: tuple[TemporalEvent, ...],
) -> tuple[TemporalEvent, ...]:
    """Lower lifecycle rows without replaying already-present direct carriers."""
    direct_event_ids = {event.event_id for event in direct_temporal_events}
    lowered: list[TemporalEvent] = []
    for lifecycle_event in lifecycle_events:
        embedded = lifecycle_event.temporal_event
        if embedded is not None and embedded.event_id in direct_event_ids:
            continue
        event = lower_lifecycle_event_to_temporal_event(lifecycle_event)
        if event is not None:
            lowered.append(event)
    return tuple(lowered)


def _cached_temporal_events_from_lo_ops(
    lo_ops: list[LegalOperation],
    *,
    target_statute: str,
    covered_commence_group_ids: frozenset[str],
    covered_expiry_signatures: frozenset[tuple[str, str, str]],
    cache: dict[object, object] | None,
    cache_key_seed: tuple[object, ...],
) -> tuple[TemporalEvent, ...]:
    """Return fallback temporal events, reusing per-export product cache."""
    cache_key = (
        "synthesized_temporal_events_from_lo_ops",
        *cache_key_seed,
        target_statute,
        covered_commence_group_ids,
        covered_expiry_signatures,
    )
    if cache is not None:
        cached = cache.get(cache_key)
        if isinstance(cached, tuple):
            return cast(tuple[TemporalEvent, ...], cached)
    events = _temporal_events_from_lo_ops(
        lo_ops,
        target_statute=target_statute,
        covered_commence_group_ids=covered_commence_group_ids,
        covered_expiry_signatures=covered_expiry_signatures,
    )
    if cache is not None:
        cache[cache_key] = events
    return events


def _base_enacted_date_for_products(
    *,
    ctx: "StatuteContext",
    statute_id: str,
    cache: dict[object, object] | None,
) -> str:
    """Return base enacted date for replay products without reparsing per PIT date."""
    cache_key = (
        "base_enacted_date_for_replay_products",
        statute_id,
        id(ctx.base_xml_bytes),
        len(ctx.base_xml_bytes),
    )
    if cache is not None:
        cached = cache.get(cache_key)
        if isinstance(cached, str):
            return cached
    from lawvm.core.xml_parse import parse_corpus_xml
    from lawvm.finland.metadata import _statute_issue_date as _fi_statute_issue_date

    base_tree = parse_corpus_xml(ctx.base_xml_bytes)
    base_issue_date = _fi_statute_issue_date(base_tree)
    base_enacted_date = base_issue_date.isoformat() if base_issue_date is not None else ""
    if cache is not None:
        cache[cache_key] = base_enacted_date
    return base_enacted_date


def _normalize_repeal_op_sources(lo_ops: list[LegalOperation]) -> list[LegalOperation]:
    """Keep repeal placeholders/tombstones from inheriting a temporary expiry.

    Whole-section repeal semantics should remain visible after the repeal date.
    If we keep the source expiry on a tombstone-like op, PIT materialization can
    fall back to the pre-repeal permanent version once the temporary horizon
    passes. That revives text that should stay suppressed.

    This normalization is intentionally narrow: only explicit repeal ops and
    ops that already carry a repeal placeholder payload lose their source
    expiry. Other temporary amendments still keep their sunset behavior.
    """
    return [_normalize_one_repeal_op_source(op) for op in lo_ops]


def _mark_detached_horizon_future_repeals(
    lo_ops: list[LegalOperation],
    *,
    as_of: str,
    expires_as_of: str,
) -> list[LegalOperation]:
    """Mark repeal ops that must project absence across a detached expiry horizon.

    Official-consolidation replay sometimes materializes at a future effective
    date to match an oracle-version repeal while keeping expiry checks at the
    oracle cutoff. Only those future repeal ops may cross that split; unrelated
    future repeals remain suppressed by core selection.
    """
    if not as_of or not expires_as_of or as_of <= expires_as_of:
        return lo_ops
    marked: list[LegalOperation] = []
    for op in lo_ops:
        source = op.source
        payload = op.payload
        is_repeal_placeholder = bool(
            payload is not None and payload.attrs.get("lawvm_repeal_placeholder") == "1"
        )
        target_kind = op.target.path[-1][0] if op.target.path else ""
        target_label = op.target.path[-1][1] if op.target.path else ""
        if (
            (op.action is StructuralAction.REPEAL or is_repeal_placeholder)
            and target_kind == "section"
            and target_label != "1"
            and source is not None
            and source.effective
            and expires_as_of < source.effective <= as_of
            and _MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_TAG not in op.provenance_tags
        ):
            marked.append(apply_detached_horizon_absent_mark(op))
            continue
        marked.append(op)
    return marked


def _retain_oracle_reflected_section_temporary_versions(
    timelines: dict[LegalAddress, ProvisionTimeline],
    *,
    oracle_reflected_section_versions: dict[tuple[str, str], frozenset[str]],
) -> dict[LegalAddress, ProvisionTimeline]:
    """Keep oracle-reflected temporary section versions alive past their sunset.

    Official-consolidation expiry uses a single ``expires_as_of`` horizon for the
    whole statute. That single scalar cannot separate two temporary versions that
    share an identical sunset date but are treated differently by the oracle body:
    one whose section the selected Finlex artifact reflects to that exact source
    version (``sec_<n>v<YYYYMMDD>`` eId / ``finlex:originalVersion``) and one it
    does not reflect at all.

    The oracle body IS the authority on which version each section materializes to
    at the consolidation surface. When it reflects a section to a specific source
    version, that version must survive the consolidation expiry horizon even if its
    temporary sunset has formally passed — otherwise the materializer reverts the
    section to its base text and diverges from the published consolidation.

    We clear the temporary ``expires`` only on versions that (a) live under an
    oracle-reflected section address, AND (b) carry that section's reflected source
    id, AND (c) are genuine temporary content (not repeal placeholders — a repealed
    provision stays repealed regardless of any sunset).  Sections the oracle does
    not section-reflect are untouched and continue to expire normally.

    This is the per-section reconciliation companion to the statute-wide
    ``oracle_reflected_section_original_versions`` horizon signal; it confines the
    additional oracle dependence to the already oracle-anchored official
    consolidation path.  Witness: 2002/1126 — §2 (reflected to 2004/466) is kept
    while §14/§17a-c temporaries sharing the same 2006-01-01 sunset are dropped.
    """
    if not oracle_reflected_section_versions:
        return timelines
    rewritten: dict[LegalAddress, ProvisionTimeline] = {}
    for address, timeline in timelines.items():
        chapter_label = next(
            (label for kind, label in address.path if kind == "chapter"), ""
        )
        section_label = next(
            (label for kind, label in address.path if kind == "section"), ""
        )
        if not section_label:
            rewritten[address] = timeline
            continue
        reflected_sources = oracle_reflected_section_versions.get(
            (chapter_label, section_label)
        )
        if reflected_sources is None and chapter_label:
            # The replay address may carry a chapter prefix the flat oracle eId
            # surface does not; fall back to the chapterless key.
            reflected_sources = oracle_reflected_section_versions.get(("", section_label))
        if not reflected_sources:
            rewritten[address] = timeline
            continue
        new_versions: list[ProvisionVersion] = []
        changed = False
        for version in timeline.versions:
            source_id = version.source.statute_id if version.source else ""
            is_repeal_placeholder = bool(
                version.content is not None
                and version.content.attrs.get("lawvm_repeal_placeholder") == "1"
            )
            if (
                version.expires
                and source_id in reflected_sources
                and not is_repeal_placeholder
            ):
                new_versions.append(
                    dc_replace(version, expires="", variant_kind="permanent")
                )
                changed = True
            else:
                new_versions.append(version)
        if changed:
            rewritten[address] = dc_replace(timeline, versions=tuple(new_versions))
        else:
            rewritten[address] = timeline
    return rewritten


# The canonical johtolause parser owns item-scoped cited-version syntax and
# lowers it to ``TargetVersionDependency``. Replay consumes only that carrier;
# source text remains evidence and cannot authorize this filter.


def _payload_shape_counts(payload: IRNode) -> Counter[tuple[IRNodeKind, str]]:
    counts: Counter[tuple[IRNodeKind, str]] = Counter()
    stack = [payload]
    while stack:
        node = stack.pop()
        counts[(node.kind, node.label or "")] += 1
        stack.extend(reversed(node.children))
    return counts


def _cited_snapshot_materially_covers_current(
    *,
    current_payload: IRNode | None,
    cited_payload: IRNode | None,
) -> bool:
    """Return true when the cited snapshot is a broader same-target witness.

    Cited-version item clauses sometimes emit a stale ancestor snapshot from the
    later amending act.  Dropping that snapshot is only sound when the cited act's
    same-effective snapshot structurally covers the later one and contains
    materially more payload.  If the later snapshot adds content or has equivalent
    coverage, it must stay: it is the actual current amendment payload.

    Material coverage is decided by the typed IRNode payload shape counts only
    (§1.12 — the typed payload IS the owner). The prior criterion additionally
    rendered both payloads to text and required ``len(cited_text) >=
    len(current_text) + 80``; that re-derived semantic authority from a lossier
    representation, so whitespace, editorial comments, or comment-rich prose could
    bump the score without bumping typed shape (false positive) and conversely a
    broader snapshot with terse extra nodes could be missed (false negative). The
    typed criterion is:
    (a) ``cited_counts`` covers ``current_counts`` — every ``(kind, label)`` tuple
        in the current payload appears at least as many times in the cited one;
    (b) the cited payload carries strictly more shape instances than the current
        one, so the drop fires only when the cited snapshot is genuinely broader
        — not when prose merely happens to be longer.
    """
    if current_payload is None or cited_payload is None:
        return False
    current_counts = _payload_shape_counts(current_payload)
    cited_counts = _payload_shape_counts(cited_payload)
    if not all(cited_counts[key] >= count for key, count in current_counts.items()):
        return False
    return sum(cited_counts.values()) > sum(current_counts.values())


FI_CITED_VERSION_SNAPSHOT_DROP_RULE_ID = "fi.replay.cited_version_ancestor_snapshot_drop"


@dataclass(frozen=True, slots=True)
class CitedVersionSnapshotDrop:
    """Witness for a timeline op dropped as a covered cited-version ancestor snapshot.

    The later amending act emitted a stale ancestor snapshot for an item-scoped
    cited-version clause; a same-effective snapshot from the cited act structurally
    covers it. Dropping the stale op is sound, but the drop is recorded here so it
    is never a silent omission from the replay op stream.
    """

    rule_id: str
    op_id: str
    source_statute: str
    effective: str
    target_path: tuple[tuple[str, str], ...]

    def finding_detail(self) -> dict[str, FrozenDiagnosticValue]:
        return {
            "rule_id": self.rule_id,
            "op_id": self.op_id,
            "source_statute": self.source_statute,
            "effective": self.effective,
            "target_path": tuple(f"{kind}:{label}" for kind, label in self.target_path),
        }


@dataclass(frozen=True, slots=True)
class _CitedVersionDropResult:
    """Lossless typed filter result for cited-version ancestor snapshots."""

    filtered: FilterResult[LegalOperation]


def _drop_cited_version_item_ancestor_snapshots(
    lo_ops: list[LegalOperation],
) -> _CitedVersionDropResult:
    """Filter ancestor snapshots from item-scoped cited-version clauses.

    Returns a lossless filter (accepted ops plus a rejected record per dropped
    op) so a covered ancestor snapshot is removed from the replay stream with a
    typed receipt rather than vanishing silently. The canonical frontend parser
    owns the construction; this phase consumes only ``TargetVersionDependency``.
    """
    cited_parent_snapshots: dict[
        tuple[str, str, tuple[tuple[str, str], ...]], LegalOperation
    ] = {}
    for op in lo_ops:
        source = op.source
        if source is None or op.action not in {StructuralAction.REPLACE, StructuralAction.INSERT}:
            continue
        if not op.target.path or op.target.path[-1][0] not in {"section", "subsection"}:
            continue
        cited_parent_snapshots[(source.statute_id, source.effective, tuple(op.target.path))] = op

    accepted: list[LegalOperation] = []
    rejected: list[RejectedItem[LegalOperation]] = []
    for op in lo_ops:
        source = op.source
        dependency = op.target_version_dependency
        if (
            source is None
            or op.action not in {StructuralAction.REPLACE, StructuralAction.INSERT}
            or dependency is None
            or dependency.rule_id
            != FI_ITEM_SCOPED_TARGET_VERSION_DEPENDENCY_RULE_ID
            or not op.target.path
            or op.target.path[-1][0] not in {"section", "subsection"}
        ):
            accepted.append(op)
            continue
        if (
            dependency.target.special is not None
            or dependency.target.ordinals
            or dependency.target.root is not None
            or not op.target.has_path_prefix(dependency.target)
        ):
            accepted.append(op)
            continue
        cited_snapshot = cited_parent_snapshots.get(
            (
                dependency.source_statute_id,
                source.effective,
                tuple(op.target.path),
            )
        )
        if (
            cited_snapshot is None
            or not _cited_snapshot_materially_covers_current(
                current_payload=op.payload,
                cited_payload=cited_snapshot.payload,
            )
        ):
            accepted.append(op)
            continue
        # Covered ancestor snapshot — dropped with a typed receipt, never silently.
        rejected.append(
            RejectedItem(
                item=op,
                reason=(
                    "cited-version item clause emitted a stale ancestor snapshot "
                    "structurally covered by the cited act's same-effective snapshot"
                ),
                reason_code=FI_CITED_VERSION_SNAPSHOT_DROP_RULE_ID,
                blocking=False,
            )
        )
    return _CitedVersionDropResult(
        filtered=FilterResult(
            accepted_items=tuple(accepted), rejected_items=tuple(rejected)
        )
    )


def _cited_version_snapshot_drops(
    result: FilterResult[LegalOperation],
) -> tuple[CitedVersionSnapshotDrop, ...]:
    """Project dropped cited-version snapshots into typed replay-products evidence."""
    drops: list[CitedVersionSnapshotDrop] = []
    for rejected in result.rejected_items:
        op = rejected.item
        source = op.source
        drops.append(
            CitedVersionSnapshotDrop(
                rule_id=rejected.reason_code or FI_CITED_VERSION_SNAPSHOT_DROP_RULE_ID,
                op_id=op.op_id,
                source_statute=source.statute_id if source is not None else "",
                effective=source.effective if source is not None else "",
                target_path=tuple(op.target.path),
            )
        )
    return tuple(drops)


def _drop_explicitly_repealed_source_move_events(
    timelines: dict[LegalAddress, ProvisionTimeline],
    migration_events: tuple[MigrationEvent, ...],
) -> tuple[MigrationEvent, ...]:
    """Drop ``move`` events whose source slot is already repealed.

    A section relocated into a newly created sibling chapter (for example
    ``5 luku §41`` moved under a freshly inserted ``5 a luku`` by the same
    amendment) is expressed by replay as two explicit lowered ops: a repeal of
    the section at its old chapter address and an insert of the section at the
    new chapter address. That repeal terminates the old-address timeline in a
    tombstone, so materialization correctly drops the base content there.

    The same amendment also records a ``move`` migration event for lineage. If
    that move event is allowed to rekey timelines, it relocates the entire
    old-address bucket — tombstone included — onto the destination address,
    where it collides with the destination's own insert lineage and, fatally,
    leaves the old chapter slot with no tombstone. The base content then
    survives as an orphan copy in the old chapter.

    When the old-address timeline already carries a tombstone at or before the
    move's effective date, the source slot is not live legal state available to
    move. If the tombstone is authored by the same source statute as the move,
    the relocation is fully expressed by the explicit repeal/insert ops. If an
    earlier act authored the tombstone, the later source is reusing labels for a
    new chapter, not migrating the repealed old text. In both cases, keeping the
    move event for rekey is redundant and destructive. Drop it (lineage
    consumers still see the event elsewhere). Genuine cross-parent moves with a
    live source keep their event.
    """
    if not migration_events:
        return migration_events

    def _source_repealed_by(event: MigrationEvent) -> bool:
        if event.kind != "move":
            return False
        source_timeline = timelines.get(event.from_address)
        if source_timeline is None:
            return False
        move_source_statute = (
            event.source_statute if isinstance(event.source_statute, str) else ""
        )
        if not move_source_statute:
            return False
        for version in source_timeline.versions:
            if version.content is not None or version.source is None:
                continue
            if version.source.statute_id == move_source_statute:
                return True
            if event.effective and version.effective and version.effective <= event.effective:
                return True
        return False

    filtered = tuple(
        event for event in migration_events if not _source_repealed_by(event)
    )
    return filtered if len(filtered) != len(migration_events) else migration_events


@lru_cache(maxsize=65536)
def _renumber_source_prefix_may_match_cached(
    path: TreePath,
    renumber_source_paths: frozenset[TreePath],
) -> bool:
    from lawvm.finland.migration_ledger import normalize_address_path

    normalized_path = normalize_address_path(path)
    return any(
        normalized_path[:depth] in renumber_source_paths
        for depth in range(1, len(normalized_path) + 1)
    )


def _project_fi_migration_events_to_ir_storage(
    migration_events: tuple[MigrationEvent, ...],
) -> tuple[MigrationEvent, ...]:
    """Project FI migration endpoints into the timeline IR address vocabulary.

    This representation crossing is owned by
    ``FI_MIGRATION_STORAGE_PROJECTION_RULE_ID``.
    The public FI migration ledger remains semantic (``item``/``subitem``),
    while timeline keys, replay write origins, and PIT selection are IR-native
    (``paragraph``/``subparagraph``).  The exact one-way alias is owned by the
    FI path-normalization module; this helper applies the named projection only
    to the internal event copy consumed by those storage-coordinate owners.
    Event identity, dates, source witness, and the public semantic event tuple
    are preserved.  A ``paragraph`` endpoint is never reverse-inferred as an
    ``item``.
    """
    if type(migration_events) is not tuple or any(
        type(event) is not MigrationEvent for event in migration_events
    ):
        raise TypeError(
            "_project_fi_migration_events_to_ir_storage requires a tuple of "
            "exact MigrationEvent records"
        )
    projected: list[MigrationEvent] = []
    for event in migration_events:
        from_address = _project_fi_semantic_address_to_ir_storage(
            event.from_address
        )
        to_address = _project_fi_semantic_address_to_ir_storage(event.to_address)
        if from_address == event.from_address and to_address == event.to_address:
            projected.append(event)
            continue
        projected.append(
            dc_replace(
                event,
                from_address=from_address,
                to_address=to_address,
            )
        )
    return tuple(projected)


def _reorder_prepared_temporal_events_for_parent_process_membership(
    *,
    process_temporal_events: tuple[tuple[int, int, TemporalEvent], ...],
    prepared_temporal_events: tuple[TemporalEvent, ...],
) -> tuple[TemporalEvent, ...]:
    """Place process terminal events first so membership rows preserve process order."""

    remaining = list(prepared_temporal_events)
    ordered: list[TemporalEvent] = []
    for _terminal_index, _occurrence_index, process_event in process_temporal_events:
        match_index = next(
            (index for index, candidate in enumerate(remaining) if candidate == process_event),
            None,
        )
        if match_index is None:
            return prepared_temporal_events
        ordered.append(remaining.pop(match_index))
    ordered.extend(remaining)
    return tuple(ordered)


def _build_parent_compiler_temporal_event_occurrence_rows(
    *,
    prepared_temporal_events: tuple[TemporalEvent, ...],
    process_temporal_events: tuple[tuple[int, int, TemporalEvent], ...],
    temporal_events_before_preparation: tuple[TemporalEvent, ...],
) -> tuple[
    tuple[TemporalEvent, ...],
    tuple[TimelineParentTemporalEventInputOccurrence, ...],
]:
    """Join process temporal outputs to the prepared compiler tuple in order.

    Product preparation may merge lifecycle or lo-op synthesized expire carriers
    after direct replay events and may reorder them relative to process
    terminals.  Rows stay in prepared order with FORWARDED_UNCHANGED values;
    each process occurrence is matched at most once by exact ``TemporalEvent``
    equality.  Preparation-only prepared rows keep absent source coordinates.
    """
    process_flat = tuple(
        event for _terminal_index, _occurrence_index, event in process_temporal_events
    )
    if (
        len(prepared_temporal_events) >= len(process_flat)
        and prepared_temporal_events[: len(process_flat)] == process_flat
    ):
        rows = tuple(
            TimelineParentTemporalEventInputOccurrence(
                source_terminal_index=terminal_index,
                source_occurrence_index=occurrence_index,
                prepared_occurrence_index=index,
                source_event=prepared_temporal_events[index],
                prepared_event=prepared_temporal_events[index],
                disposition=TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED,
            )
            for index, (terminal_index, occurrence_index, _process_event) in enumerate(
                process_temporal_events
            )
        ) + tuple(
            TimelineParentTemporalEventInputOccurrence(
                source_terminal_index=None,
                source_occurrence_index=None,
                prepared_occurrence_index=index,
                source_event=prepared_temporal_events[index],
                prepared_event=prepared_temporal_events[index],
                disposition=TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED,
            )
            for index in range(len(process_flat), len(prepared_temporal_events))
        )
        return prepared_temporal_events, rows
    if (
        process_flat == temporal_events_before_preparation
        and temporal_events_before_preparation == prepared_temporal_events
    ):
        rows = tuple(
            TimelineParentTemporalEventInputOccurrence(
                source_terminal_index=terminal_index,
                source_occurrence_index=occurrence_index,
                prepared_occurrence_index=index,
                source_event=event,
                prepared_event=event,
                disposition=TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED,
            )
            for index, (event, (terminal_index, occurrence_index, _source_event))
            in enumerate(zip(process_flat, process_temporal_events, strict=True))
        )
        return temporal_events_before_preparation, rows

    unused_process = list(process_temporal_events)
    built_rows: list[TimelineParentTemporalEventInputOccurrence] = []
    for prepared_index, prepared_event in enumerate(prepared_temporal_events):
        match_index = next(
            (
                index
                for index, (_terminal_index, _occurrence_index, process_event)
                in enumerate(unused_process)
                if process_event == prepared_event
            ),
            None,
        )
        if match_index is not None:
            terminal_index, occurrence_index, _process_event = unused_process.pop(
                match_index
            )
            built_rows.append(
                TimelineParentTemporalEventInputOccurrence(
                    source_terminal_index=terminal_index,
                    source_occurrence_index=occurrence_index,
                    prepared_occurrence_index=prepared_index,
                    source_event=prepared_event,
                    prepared_event=prepared_event,
                    disposition=(
                        TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED
                    ),
                )
            )
            continue
        built_rows.append(
            TimelineParentTemporalEventInputOccurrence(
                source_terminal_index=None,
                source_occurrence_index=None,
                prepared_occurrence_index=prepared_index,
                source_event=prepared_event,
                prepared_event=prepared_event,
                disposition=TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED,
            )
        )
    if unused_process:
        return (), ()
    relation_before = tuple(row.source_event for row in built_rows)
    if relation_before != prepared_temporal_events:
        return (), ()
    return relation_before, tuple(built_rows)


def _build_parent_compiler_input_relation(
    *,
    candidate: "FinlandParentCompositionReceivingCandidate",
    source_operations: tuple[LegalOperation, ...],
    operations_before_preparation: tuple[LegalOperation, ...],
    prepared_operations: tuple[LegalOperation, ...],
    temporal_events_before_preparation: tuple[TemporalEvent, ...],
    prepared_temporal_events: tuple[TemporalEvent, ...],
    migrations_before_preparation: tuple[MigrationEvent, ...],
    prepared_migrations: tuple[MigrationEvent, ...],
    base_state: ImmutableIRStateSnapshot,
    base_date: str,
    base_enacted_date: str,
) -> TimelineParentCompilerInputRelation:
    """Retain exact compiler populations and only proved identity rows.

    The current positive relation is deliberately finite: it admits an
    operation, event, or migration row only when the complete ordered tuple is
    unchanged across preparation.  If a preparation owner filters,
    coalesces, or changes an occurrence, the relation still retains both full
    tuples but leaves that crosswalk unqualified for the independent FI/Core
    checkers to refuse.
    """
    process_operation_rows = tuple(
        (terminal_index, occurrence_index, operation)
        for terminal_index, terminal in enumerate(candidate.source_terminals)
        for occurrence_index, operation in enumerate(terminal.operations)
    )
    operation_rows: tuple[TimelineParentOperationInputOccurrence, ...] = ()
    if (
        source_operations == tuple(row[2] for row in process_operation_rows)
        and operations_before_preparation == source_operations
        and len(prepared_operations) == len(source_operations)
    ):
        built_rows: list[TimelineParentOperationInputOccurrence] = []
        for prepared_index, (
            (terminal_index, occurrence_index, source_operation),
            prepared_operation,
        ) in enumerate(zip(process_operation_rows, prepared_operations, strict=True)):
            if prepared_operation == source_operation:
                built_rows.append(
                    TimelineParentOperationInputOccurrence(
                        source_terminal_index=terminal_index,
                        source_occurrence_index=occurrence_index,
                        prepared_occurrence_index=prepared_index,
                        source_operation=source_operation,
                        prepared_operation=prepared_operation,
                        disposition=(
                            TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED
                        ),
                        rule_id="",
                    )
                )
            elif (
                named_preparation := classify_parent_operation_preparation(
                    source_operation=source_operation,
                    prepared_operation=prepared_operation,
                )
            ) is not None:
                rule_id, _prepared = named_preparation
                built_rows.append(
                    TimelineParentOperationInputOccurrence(
                        source_terminal_index=terminal_index,
                        source_occurrence_index=occurrence_index,
                        prepared_occurrence_index=prepared_index,
                        source_operation=source_operation,
                        prepared_operation=prepared_operation,
                        disposition=(
                            TimelineParentInputOccurrenceDisposition.PREPARED_BY_NAMED_RULE
                        ),
                        rule_id=rule_id,
                    )
                )
            else:
                built_rows = []
                break
        operation_rows = tuple(built_rows)

    def identity_migration_rows(
        *,
        before: tuple[MigrationEvent, ...],
        prepared: tuple[MigrationEvent, ...],
        process_events: tuple[tuple[int, int, MigrationEvent], ...],
    ) -> tuple[TimelineParentMigrationInputOccurrence, ...]:
        source_events = tuple(
            event
            for _terminal_index, _occurrence_index, event in process_events
        )
        if source_events != before or before != prepared:
            return ()
        return tuple(
            TimelineParentMigrationInputOccurrence(
                source_terminal_index=terminal_index,
                source_occurrence_index=occurrence_index,
                prepared_occurrence_index=index,
                source_event=event,
                prepared_event=prepared[index],
                disposition=TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED,
            )
            for index, (event, (terminal_index, occurrence_index, _source_event))
            in enumerate(zip(before, process_events, strict=True))
        )

    process_temporal_events = tuple(
        (terminal_index, occurrence_index, event)
        for terminal_index, terminal in enumerate(candidate.source_terminals)
        for occurrence_index, event in enumerate(terminal.temporal_events)
    )
    process_migration_events = tuple(
        (terminal_index, occurrence_index, event)
        for terminal_index, terminal in enumerate(candidate.source_terminals)
        for occurrence_index, event in enumerate(terminal.migration_events)
    )
    relation_temporal_before, temporal_event_rows = (
        _build_parent_compiler_temporal_event_occurrence_rows(
            prepared_temporal_events=prepared_temporal_events,
            process_temporal_events=process_temporal_events,
            temporal_events_before_preparation=temporal_events_before_preparation,
        )
    )
    if not temporal_event_rows:
        relation_temporal_before = temporal_events_before_preparation
    return TimelineParentCompilerInputRelation(
        source_operations=source_operations,
        operations_before_preparation=operations_before_preparation,
        prepared_operations=prepared_operations,
        operation_occurrences=operation_rows,
        temporal_events_before_preparation=relation_temporal_before,
        prepared_temporal_events=prepared_temporal_events,
        temporal_event_occurrences=temporal_event_rows,
        migrations_before_preparation=migrations_before_preparation,
        prepared_migrations=prepared_migrations,
        migration_occurrences=identity_migration_rows(
            before=migrations_before_preparation,
            prepared=prepared_migrations,
            process_events=process_migration_events,
        ),
        base_state=base_state,
        base_date=base_date,
        base_enacted_date=base_enacted_date,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        label_normalization_policy_id=None,
    )


class _ParentOrdinaryOccurrenceRefusal(ValueError):
    """Typed internal refusal before an invalid interval is constructed."""

    __slots__ = ("path",)

    def __init__(self, *, interval_index: int, field_name: str) -> None:
        self.path = (
            "prepared_input_relation.ordinary_intervals"
            f"[{interval_index}].{field_name}"
        )
        super().__init__(
            "ordinary interval occurrence roots must preserve unique occurrences "
            "before interval construction"
        )


class _ParentSiblingSourceNegativeBesideWavesRefusal(ValueError):
    """Typed refusal when checked waves would silently drop sibling influence."""

    __slots__ = ("path",)

    def __init__(self) -> None:
        self.path = "source_terminals.source_compilation_history_account"
        super().__init__(
            "parent checked composition refuses sibling source-compilation "
            "influence beside checked waves; conserve through a supported "
            "freeze profile or keep the negative on the zero-wave arm"
        )


class _ParentZeroWaveInfluenceRefusal(ValueError):
    """Typed refusal when zero-wave retained influence cannot be composed."""

    __slots__ = ("path",)

    def __init__(self, *, path: str, detail: str) -> None:
        self.path = path
        super().__init__(detail)


class _ParentOutsideOrdinaryCompositionRefusal(ValueError):
    """Typed refusal when Outside-ordinary composition cannot be built."""

    __slots__ = ("path",)

    def __init__(self, *, path: str, detail: str) -> None:
        self.path = path
        super().__init__(detail)


def _parent_ordinary_migration_event_occurrence_root(
    event: MigrationEvent,
) -> str:
    from lawvm.core.timeline import _timeline_input_migration_projection
    from lawvm.core.timeline_identity import timeline_identity_hash

    return timeline_identity_hash(
        {
            "schema": "timeline.migration_event_occurrence.internal.v1",
            "event": _timeline_input_migration_projection(event),
        }
    )


def _build_parent_outside_ordinary_composition(
    *,
    parent_input: TimelineParentCompositionReceivingInput,
    base: IRStatute,
    operations: tuple[LegalOperation, ...],
    temporal_events: tuple[TemporalEvent, ...],
    migrations: tuple[MigrationEvent, ...],
    base_enacted_date: str,
) -> tuple[
    TimelineOrdinaryHistoryComposition,
    TimelineOrdinaryHistoryCompositionExpectedPopulation,
]:
    """Build multi-source ordinary history from retained parent receiving custody."""

    from lawvm.core.operation_calculus import project_operation_identity_population
    from lawvm.core.timeline import _build_timeline_compilation_input_account
    from lawvm.core.timeline_identity import timeline_identity_hash
    from lawvm.core.timeline_occurrence import timeline_temporal_event_occurrence_root
    from lawvm.core.timeline_results import (
        _parent_influence_only_source_negative_is_proven,
        _reconstruct_ordinary_history_expected_retained_accounts_from_receiving,
        _reconstruct_ordinary_history_selected_subjects_from_receiving,
    )

    relation = parent_input.prepared_input_relation
    if relation is None:
        raise ValueError("Outside-ordinary composition requires prepared-input custody")
    slots = parent_input.expected_population.source_slots
    terminals = parent_input.source_terminals
    if len(slots) != len(terminals) or len(slots) < 2:
        raise _ParentOutsideOrdinaryCompositionRefusal(
            path="source_terminals",
            detail="Outside-ordinary composition requires at least two aligned sources",
        )
    slot_indexes = {slot.source_work_id: slot.order_index for slot in slots}
    if len(slot_indexes) != len(slots):
        raise ValueError("Outside-ordinary composition source slots are not unique")
    if any(
        terminal.checked_wave_evidence is not None
        or terminal.expected_source_wave is not None
        for terminal in terminals
    ):
        raise _ParentOutsideOrdinaryCompositionRefusal(
            path="source_terminals.checked_wave_evidence",
            detail="Outside-ordinary composition refuses checked-wave terminals",
        )

    try:
        subject_roots = list(
            _reconstruct_ordinary_history_selected_subjects_from_receiving(parent_input)
        )
    except (TypeError, ValueError) as error:
        raise _ParentOutsideOrdinaryCompositionRefusal(
            path="source_terminals",
            detail=str(error),
        ) from error
    retained_rows: list[TimelineOrdinaryHistoryCompositionRetainedSourceAccount] = []
    influence_only_subject: str | None = None
    for slot_index, (_slot, terminal) in enumerate(zip(slots, terminals, strict=True)):
        subject = subject_roots[slot_index]
        account = terminal.source_compilation_history_account
        if account is not None and account.influence_count >= 1:
            retained_rows.append(
                TimelineOrdinaryHistoryCompositionRetainedSourceAccount(
                    source_work_id=terminal.source_work_id,
                    source_subject_root=subject,
                    account=account,
                )
            )
        if _parent_influence_only_source_negative_is_proven(
            terminal,
            parent_id=parent_input.expected_population.parent_id,
        ):
            if influence_only_subject is not None:
                raise _ParentOutsideOrdinaryCompositionRefusal(
                    path="source_terminals.influence_only_unresolved_source",
                    detail="Outside-ordinary composition admits at most one influence-only unresolved source",
                )
            influence_only_subject = subject
    if len(retained_rows) < 2:
        raise _ParentOutsideOrdinaryCompositionRefusal(
            path="source_terminals.source_compilation_history_account",
            detail="Outside-ordinary composition requires at least two retained history accounts",
        )

    compiler_account = _build_timeline_compilation_input_account(
        base,
        operations,
        base_date=relation.base_date,
        base_enacted_date=base_enacted_date,
        label_norm=fi_label_norm,
        label_normalization_policy_id=relation.label_normalization_policy_id,
        temporal_events=temporal_events,
        authority_context=relation.authority_context,
        authorizations=relation.authorizations,
        migration_events=migrations,
    )

    interval_operation_roots: list[list[str]] = [[] for _ in range(len(slots) + 1)]
    core_operations = tuple(
        build_legal_operation_without_scope_confidence(operation) for operation in operations
    )
    operation_identity_rows = project_operation_identity_population(core_operations).rows
    if len(operation_identity_rows) != len(operations):
        raise ValueError("Outside-ordinary composition operation identity rows are incomplete")
    for coordinate, operation in enumerate(operations):
        if operation.source is None:
            raise ValueError("Outside-ordinary composition operation lost its source subject")
        source_id = operation.source.statute_id
        slot_index = slot_indexes.get(source_id)
        if slot_index is None:
            raise ValueError(
                f"Outside-ordinary composition operation has foreign source subject {source_id!r}"
            )
        interval_operation_roots[slot_index].append(
            operation_identity_rows[coordinate].producer_identity.producer_occurrence_root
        )

    interval_event_roots: list[list[str]] = [[] for _ in range(len(slots) + 1)]
    for row in relation.temporal_event_occurrences:
        event = row.prepared_event
        if row.source_terminal_index is not None:
            interval_index = row.source_terminal_index
        elif event.source is not None:
            slot_index = slot_indexes.get(event.source.statute_id)
            if slot_index is None:
                raise _ParentOutsideOrdinaryCompositionRefusal(
                    path="prepared_input_relation.temporal_event_occurrences",
                    detail="temporal event has no terminal join and names a foreign source subject",
                )
            interval_index = slot_index
        else:
            raise _ParentOutsideOrdinaryCompositionRefusal(
                path="prepared_input_relation.temporal_event_occurrences",
                detail="temporal event lacks a source terminal join",
            )
        interval_event_roots[interval_index].append(
            timeline_temporal_event_occurrence_root(event)
        )

    interval_migration_roots: list[list[str]] = [[] for _ in range(len(slots) + 1)]
    for row in relation.migration_occurrences:
        event = row.prepared_event
        if row.source_terminal_index is not None:
            interval_index = row.source_terminal_index
        elif event.source_statute:
            slot_index = slot_indexes.get(event.source_statute)
            if slot_index is None:
                raise _ParentOutsideOrdinaryCompositionRefusal(
                    path="prepared_input_relation.migration_occurrences",
                    detail="migration event has no terminal join and names a foreign source statute",
                )
            interval_index = slot_index
        else:
            raise _ParentOutsideOrdinaryCompositionRefusal(
                path="prepared_input_relation.migration_occurrences",
                detail="migration event lacks a source terminal join",
            )
        interval_migration_roots[interval_index].append(
            _parent_ordinary_migration_event_occurrence_root(event)
        )

    initial = parent_input.expected_population.initial_state
    finalization = parent_input.finalization
    state_roots = [initial.snapshot_root]
    revisions = [parent_input.expected_population.initial_revision]
    for terminal in terminals:
        if terminal.returned_state is None or terminal.returned_revision is None:
            raise _ParentOutsideOrdinaryCompositionRefusal(
                path="source_terminals.returned_state",
                detail="every source must retain an actual returned parent state",
            )
        state_roots.append(terminal.returned_state.snapshot_root)
        revisions.append(terminal.returned_revision)
    state_roots.append(finalization.before_state.snapshot_root)
    revisions.append(finalization.before_revision)

    intervals: list[TimelineHistoryCompositionOrdinaryInterval] = []
    for index in range(len(slots) + 1):
        operation_occurrence_roots = tuple(interval_operation_roots[index])
        temporal_event_occurrence_roots = tuple(interval_event_roots[index])
        migration_event_occurrence_roots = tuple(interval_migration_roots[index])
        for field_name, roots in (
            ("operation_occurrence_roots", operation_occurrence_roots),
            ("temporal_event_occurrence_roots", temporal_event_occurrence_roots),
            ("migration_event_occurrence_roots", migration_event_occurrence_roots),
        ):
            if len(roots) != len(set(roots)):
                raise _ParentOrdinaryOccurrenceRefusal(
                    interval_index=index,
                    field_name=field_name,
                )
        intervals.append(
            TimelineHistoryCompositionOrdinaryInterval(
                before_source_subject_root=(
                    None if index == 0 else subject_roots[index - 1]
                ),
                after_source_subject_root=(
                    None if index == len(slots) else subject_roots[index]
                ),
                before_state_root=state_roots[index],
                after_state_root=state_roots[index + 1],
                before_revision=revisions[index],
                after_revision=revisions[index + 1],
                operation_occurrence_roots=operation_occurrence_roots,
                temporal_event_occurrence_roots=temporal_event_occurrence_roots,
                migration_event_occurrence_roots=migration_event_occurrence_roots,
            )
        )

    selected_source_work_ids = tuple(slot.source_work_id for slot in slots)
    source_run_root = timeline_identity_hash(
        {
            "schema": "timeline.ordinary_history_composition_source_run.v1",
            "selected_source_work_ids": list(selected_source_work_ids),
            "source_subject_roots": subject_roots,
        }
    )
    expected_accounts = _reconstruct_ordinary_history_expected_retained_accounts_from_receiving(
        parent_input,
        selected_source_subject_roots=tuple(subject_roots),
    )
    expected_population = TimelineOrdinaryHistoryCompositionExpectedPopulation(
        affected_work_id=parent_input.expected_population.parent_id,
        selected_source_work_ids=selected_source_work_ids,
        selected_source_subject_roots=tuple(subject_roots),
        source_run_root=source_run_root,
        compiler_input_account_root=compiler_account.account_root,
        base_value_root=compiler_account.base_root,
        base_snapshot_root=initial.snapshot_root,
        base_revision=parent_input.expected_population.initial_revision,
        final_snapshot_root=finalization.before_state.snapshot_root,
        final_revision=finalization.before_revision,
        ordinary_intervals=tuple(intervals),
        retained_accounts=expected_accounts,
        influence_only_unresolved_source_subject_root=influence_only_subject,
    )
    composition = TimelineOrdinaryHistoryComposition(
        expected_population=expected_population,
        ordinary_intervals=tuple(intervals),
        retained_source_accounts=tuple(retained_rows),
        parent_receiving_input=parent_input,
    )
    return composition, expected_population


def _build_parent_zero_wave_influence_composition(
    *,
    parent_input: TimelineParentCompositionReceivingInput,
    base: IRStatute,
    operations: tuple[LegalOperation, ...],
    temporal_events: tuple[TemporalEvent, ...],
    migrations: tuple[MigrationEvent, ...],
    base_enacted_date: str,
    relation: TimelineParentCompilerInputRelation,
    slot_indexes: dict[str, int],
) -> tuple[
    TimelineCheckedHistoryComposition,
    TimelineCheckedHistoryCompositionExpectedPopulation,
]:
    """Compose v11 zero-wave retained influence without inventing successful waves."""

    from lawvm.core.operation_calculus import project_operation_identity_population
    from lawvm.core.timeline import _build_timeline_compilation_input_account
    from lawvm.core.timeline_identity import timeline_identity_hash
    from lawvm.core.timeline_occurrence import (
        timeline_temporal_event_occurrence_root,
    )

    history_terminals = tuple(
        terminal
        for terminal in parent_input.source_terminals
        if terminal.source_compilation_history_account is not None
    )
    if not history_terminals:
        raise _ParentZeroWaveInfluenceRefusal(
            path=(
                "source_terminals.source_compilation_history_account"
                ".zero_wave_retained_account_count"
            ),
            detail=(
                "parent checked composition has zero original checked waves; "
                "zero-wave influence-only composition requires at least one "
                "retained source-compilation history account"
            ),
        )
    retained_account = None
    retained_accounts: tuple[
        TimelineCheckedHistoryZeroWaveRetainedInfluenceAccount, ...
    ] = ()
    if len(history_terminals) == 1:
        retained_account = history_terminals[0].source_compilation_history_account
        if retained_account is None:
            raise AssertionError("invariant violated: retained_account is not None")
    else:
        rows: list[TimelineCheckedHistoryZeroWaveRetainedInfluenceAccount] = []
        for terminal in sorted(history_terminals, key=lambda item: item.order_index):
            account = terminal.source_compilation_history_account
            if account is None:
                raise AssertionError("invariant violated: account is not None")
            rows.append(
                TimelineCheckedHistoryZeroWaveRetainedInfluenceAccount(
                    source_work_id=terminal.source_work_id,
                    source_slot_order=terminal.order_index,
                    account=account,
                )
            )
        retained_accounts = tuple(rows)
    for account in (
        (retained_account,)
        if retained_account is not None
        else tuple(row.account for row in retained_accounts)
    ):
        if account.influence_count < 1:
            raise _ParentZeroWaveInfluenceRefusal(
                path="source_terminals.source_compilation_history_account.influence_count",
                detail=(
                    "zero-wave influence-only composition requires positive "
                    "retained unresolved influence"
                ),
            )
        if account.affected_work_id != parent_input.expected_population.parent_id:
            raise _ParentZeroWaveInfluenceRefusal(
                path="source_terminals.source_compilation_history_account.affected_work_id",
                detail="zero-wave retained influence must join the parent affected work",
            )

    compiler_account = _build_timeline_compilation_input_account(
        base,
        operations,
        base_date=relation.base_date,
        base_enacted_date=base_enacted_date,
        label_norm=fi_label_norm,
        label_normalization_policy_id=relation.label_normalization_policy_id,
        temporal_events=temporal_events,
        authority_context=relation.authority_context,
        authorizations=relation.authorizations,
        migration_events=migrations,
    )

    core_operations = tuple(
        build_legal_operation_without_scope_confidence(operation)
        for operation in operations
    )
    operation_identity_rows = project_operation_identity_population(
        core_operations
    ).rows
    if len(operation_identity_rows) != len(operations):
        raise ValueError("parent checked composition operation identity rows are incomplete")
    operation_occurrence_roots: list[str] = []
    for coordinate, operation in enumerate(operations):
        if operation.source is None:
            raise ValueError("parent checked composition operation lost its source subject")
        source_id = operation.source.statute_id
        if source_id not in slot_indexes:
            raise ValueError(
                f"parent checked composition operation has foreign source subject {source_id!r}"
            )
        operation_occurrence_roots.append(
            operation_identity_rows[coordinate].producer_identity.producer_occurrence_root
        )
    if len(operation_occurrence_roots) != len(set(operation_occurrence_roots)):
        raise _ParentOrdinaryOccurrenceRefusal(
            interval_index=0,
            field_name="operation_occurrence_roots",
        )

    temporal_event_occurrence_roots = tuple(
        timeline_temporal_event_occurrence_root(row.prepared_event)
        for row in relation.temporal_event_occurrences
    )
    if len(temporal_event_occurrence_roots) != len(set(temporal_event_occurrence_roots)):
        raise _ParentOrdinaryOccurrenceRefusal(
            interval_index=0,
            field_name="temporal_event_occurrence_roots",
        )

    initial = parent_input.expected_population.initial_state
    finalization = parent_input.finalization
    sole_interval = TimelineHistoryCompositionOrdinaryInterval(
        before_source_subject_root=None,
        after_source_subject_root=None,
        before_state_root=initial.snapshot_root,
        after_state_root=finalization.before_state.snapshot_root,
        before_revision=parent_input.expected_population.initial_revision,
        after_revision=finalization.before_revision,
        operation_occurrence_roots=tuple(operation_occurrence_roots),
        temporal_event_occurrence_roots=temporal_event_occurrence_roots,
        migration_event_occurrence_roots=(),
    )
    source_run_root = timeline_identity_hash(
        {
            "schema": "timeline.checked_history_composition_source_run.v1",
            "selected_source_work_ids": [],
            "source_subject_roots": [],
        }
    )
    expected_population = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id=parent_input.expected_population.parent_id,
        source_run_root=source_run_root,
        compiler_input_account_root=compiler_account.account_root,
        base_value_root=compiler_account.base_root,
        base_snapshot_root=initial.snapshot_root,
        base_revision=parent_input.expected_population.initial_revision,
        final_snapshot_root=finalization.before_state.snapshot_root,
        final_revision=finalization.before_revision,
        waves=(),
        ordinary_intervals=(sole_interval,),
        retained_unresolved_influence_account=retained_account,
        retained_unresolved_influence_accounts=retained_accounts,
    )
    composition = TimelineCheckedHistoryComposition(
        expected_population=expected_population,
        waves=(),
        ordinary_intervals=(sole_interval,),
        parent_receiving_input=parent_input,
        retained_unresolved_influence_account=retained_account,
        retained_unresolved_influence_accounts=retained_accounts,
    )
    return composition, expected_population


def _sibling_source_negative_candidates(
    parent_input: TimelineParentCompositionReceivingInput,
) -> tuple[TimelineParentCompositionProcessTerminal, ...]:
    """Source terminals whose influence must be retained beside checked waves.

    A missing source-compilation account on an unresolved terminal is not a
    proved vacancy. Influence-bearing accounts stay candidates even when they
    later fail the one-wave admission.
    """

    from lawvm.core.timeline_results import TimelineParentUnresolvedProcessTerminal

    candidates: list[TimelineParentCompositionProcessTerminal] = []
    for terminal in parent_input.source_terminals:
        if terminal.checked_wave_evidence is not None:
            continue
        account = terminal.source_compilation_history_account
        if account is not None and account.influence_count >= 1:
            candidates.append(terminal)
            continue
        if account is None and type(terminal) is TimelineParentUnresolvedProcessTerminal:
            candidates.append(terminal)
    return tuple(candidates)


def _qualified_single_wave_sibling_source_negative(
    *,
    parent_input: TimelineParentCompositionReceivingInput,
    sibling_terminals: tuple[TimelineParentCompositionProcessTerminal, ...],
    wave_count: int,
) -> TimelineCheckedHistorySiblingSourceNegative | None:
    """Admit one proved source-compilation negative beside exactly one wave."""

    from lawvm.core.timeline_results import (
        TimelineCheckedHistorySiblingSourceNegative,
        TimelineHistoryInputSourceTerminalKind,
        TimelineRequiredEffectUnresolvedInput,
        _parent_influence_only_source_negative_is_proven,
    )

    if wave_count != 1 or len(sibling_terminals) != 1:
        return None
    terminal = sibling_terminals[0]
    if not _parent_influence_only_source_negative_is_proven(
        terminal,
        parent_id=parent_input.expected_population.parent_id,
    ):
        return None
    account = terminal.source_compilation_history_account
    if (
        account is None
        or account.committed_version_terminal_count != 0
        or account.source_account_roots is not None
        or account.source_compilation_provenance is None
        or account.influence_count < 1
        or account.affecting_work_id != terminal.source_work_id
    ):
        return None
    history_terminals = (
        *account.member_terminals,
        *account.account_residual_terminals,
    )
    if not history_terminals or any(
        type(item) is not TimelineRequiredEffectUnresolvedInput
        or item.source_terminal_kind
        is not TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
        for item in history_terminals
    ):
        return None
    slot_matches = tuple(
        slot
        for slot in parent_input.expected_population.source_slots
        if (
            slot.source_work_id == terminal.source_work_id
            and slot.order_index == terminal.order_index
        )
    )
    if len(slot_matches) != 1:
        return None
    return TimelineCheckedHistorySiblingSourceNegative(
        source_work_id=terminal.source_work_id,
        source_slot_order=terminal.order_index,
        account=account,
    )


def _build_parent_checked_history_composition(
    *,
    parent_input: TimelineParentCompositionReceivingInput,
    base: IRStatute,
    operations: tuple[LegalOperation, ...],
    temporal_events: tuple[TemporalEvent, ...],
    migrations: tuple[MigrationEvent, ...],
    base_enacted_date: str,
) -> tuple[
    TimelineCheckedHistoryComposition,
    TimelineCheckedHistoryCompositionExpectedPopulation,
]:
    """Join the actual checked waves to prepared ordinary compiler occurrences."""

    from bisect import bisect_right

    from lawvm.core.operation_calculus import project_operation_identity_population
    from lawvm.core.timeline import _build_timeline_compilation_input_account
    from lawvm.core.timeline_occurrence import (
        timeline_temporal_event_occurrence_root,
    )

    slots = parent_input.expected_population.source_slots
    slot_indexes = {
        slot.source_work_id: slot.order_index
        for slot in slots
    }
    if len(slot_indexes) != len(slots):
        raise ValueError("parent checked composition source slots are not unique")
    checked_terminals = tuple(
        terminal
        for terminal in parent_input.source_terminals
        if terminal.checked_wave_evidence is not None
    )
    if not checked_terminals:
        relation = parent_input.prepared_input_relation
        if relation is None:
            raise ValueError("parent checked composition requires prepared-input custody")
        return _build_parent_zero_wave_influence_composition(
            parent_input=parent_input,
            base=base,
            operations=operations,
            temporal_events=temporal_events,
            migrations=migrations,
            base_enacted_date=base_enacted_date,
            relation=relation,
            slot_indexes=slot_indexes,
        )
    sibling_candidates = _sibling_source_negative_candidates(parent_input)
    sibling_source_negative = None
    if sibling_candidates:
        sibling_source_negative = _qualified_single_wave_sibling_source_negative(
            parent_input=parent_input,
            sibling_terminals=sibling_candidates,
            wave_count=len(checked_terminals),
        )
        if sibling_source_negative is None:
            raise _ParentSiblingSourceNegativeBesideWavesRefusal()
    relation = parent_input.prepared_input_relation
    if relation is None:
        raise ValueError("parent checked composition requires prepared-input custody")
    expected_waves = tuple(
        terminal.expected_source_wave for terminal in checked_terminals
    )
    waves = tuple(terminal.checked_wave_evidence for terminal in checked_terminals)
    if any(wave is None for wave in expected_waves) or any(
        wave is None for wave in waves
    ):
        raise ValueError("parent checked composition has an incomplete original checked wave")
    exact_expected_waves = tuple(
        wave for wave in expected_waves if wave is not None
    )
    exact_waves = tuple(wave for wave in waves if wave is not None)
    checked_slot_indexes = tuple(
        slot_indexes[terminal.source_work_id] for terminal in checked_terminals
    )
    if checked_slot_indexes != tuple(sorted(checked_slot_indexes)):
        raise ValueError("parent checked waves do not preserve frozen source order")
    if any(wave.effective_date is None for wave in exact_expected_waves):
        raise ValueError("parent checked composition requires retained fixed wave dates")
    wave_dates = tuple(
        wave.effective_date for wave in exact_expected_waves if wave.effective_date is not None
    )

    compiler_account = _build_timeline_compilation_input_account(
        base,
        operations,
        base_date=relation.base_date,
        base_enacted_date=base_enacted_date,
        label_norm=fi_label_norm,
        label_normalization_policy_id=relation.label_normalization_policy_id,
        temporal_events=temporal_events,
        authority_context=relation.authority_context,
        authorizations=relation.authorizations,
        migration_events=migrations,
    )

    interval_operation_roots: list[list[str]] = [
        [] for _ in range(len(exact_waves) + 1)
    ]
    core_operations = tuple(
        build_legal_operation_without_scope_confidence(operation)
        for operation in operations
    )
    operation_identity_rows = project_operation_identity_population(
        core_operations
    ).rows
    if len(operation_identity_rows) != len(operations):
        raise ValueError("parent checked composition operation identity rows are incomplete")
    selected_source_ids = frozenset(
        terminal.source_work_id for terminal in checked_terminals
    )
    for coordinate, operation in enumerate(operations):
        if operation.source is None:
            raise ValueError("parent checked composition operation lost its source subject")
        source_id = operation.source.statute_id
        slot_index = slot_indexes.get(source_id)
        if slot_index is None:
            raise ValueError(
                f"parent checked composition operation has foreign source subject {source_id!r}"
            )
        if source_id in selected_source_ids:
            raise ValueError(
                "checked selected source operation was re-emitted as an ordinary compiler operation"
            )
        interval_index = sum(index < slot_index for index in checked_slot_indexes)
        interval_operation_roots[interval_index].append(
            operation_identity_rows[coordinate].producer_identity.producer_occurrence_root
        )

    def interval_for_event(source_id: str | None, effective: str) -> int:
        if effective:
            return bisect_right(wave_dates, effective)
        if source_id is None or source_id not in slot_indexes:
            raise ValueError("parent checked composition event lacks a source/date join")
        slot_index = slot_indexes[source_id]
        return sum(index < slot_index for index in checked_slot_indexes)

    interval_event_roots: list[list[str]] = [
        [] for _ in range(len(exact_waves) + 1)
    ]
    for row in relation.temporal_event_occurrences:
        event = row.prepared_event
        source_id = (
            slots[row.source_terminal_index].source_work_id
            if row.source_terminal_index is not None
            else event.source.statute_id
            if event.source is not None
            else None
        )
        interval_event_roots[interval_for_event(source_id, event.effective)].append(
            timeline_temporal_event_occurrence_root(event)
        )

    interval_migration_roots: list[list[str]] = [
        [] for _ in range(len(exact_waves) + 1)
    ]

    initial = parent_input.expected_population.initial_state
    finalization = parent_input.finalization
    intervals: list[TimelineHistoryCompositionOrdinaryInterval] = []
    for index in range(len(exact_waves) + 1):
        before_wave = exact_waves[index - 1] if index > 0 else None
        after_wave = exact_waves[index] if index < len(exact_waves) else None
        operation_occurrence_roots = tuple(interval_operation_roots[index])
        temporal_event_occurrence_roots = tuple(interval_event_roots[index])
        migration_event_occurrence_roots = tuple(interval_migration_roots[index])
        for field_name, roots in (
            ("operation_occurrence_roots", operation_occurrence_roots),
            ("temporal_event_occurrence_roots", temporal_event_occurrence_roots),
            ("migration_event_occurrence_roots", migration_event_occurrence_roots),
        ):
            if len(roots) != len(set(roots)):
                raise _ParentOrdinaryOccurrenceRefusal(
                    interval_index=index,
                    field_name=field_name,
                )
        intervals.append(
            TimelineHistoryCompositionOrdinaryInterval(
                before_source_subject_root=(
                    None if before_wave is None else before_wave.source_subject_root
                ),
                after_source_subject_root=(
                    None if after_wave is None else after_wave.source_subject_root
                ),
                before_state_root=(
                    initial.snapshot_root
                    if before_wave is None
                    else before_wave.process_post_state_root
                ),
                after_state_root=(
                    finalization.before_state.snapshot_root
                    if after_wave is None
                    else after_wave.process_pre_state_root
                ),
                before_revision=(
                    parent_input.expected_population.initial_revision
                    if before_wave is None
                    else before_wave.process_post_revision
                ),
                after_revision=(
                    finalization.before_revision
                    if after_wave is None
                    else after_wave.process_pre_revision
                ),
                operation_occurrence_roots=operation_occurrence_roots,
                temporal_event_occurrence_roots=temporal_event_occurrence_roots,
                migration_event_occurrence_roots=migration_event_occurrence_roots,
            )
        )

    run_input = TimelineCheckedHistoryCompositionRunInput(
        selected_source_work_ids=tuple(
            terminal.source_work_id for terminal in checked_terminals
        ),
        expected_waves=exact_expected_waves,
        waves=exact_waves,
        initial_state_root=initial.snapshot_root,
        initial_revision=parent_input.expected_population.initial_revision,
        final_state_root=finalization.before_state.snapshot_root,
        final_revision=finalization.before_revision,
    )
    expected_population = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id=parent_input.expected_population.parent_id,
        source_run_root=run_input.source_run_root,
        compiler_input_account_root=compiler_account.account_root,
        base_value_root=compiler_account.base_root,
        base_snapshot_root=initial.snapshot_root,
        base_revision=parent_input.expected_population.initial_revision,
        final_snapshot_root=finalization.before_state.snapshot_root,
        final_revision=finalization.before_revision,
        waves=exact_expected_waves,
        ordinary_intervals=tuple(intervals),
        sibling_source_negative=sibling_source_negative,
    )
    composition = TimelineCheckedHistoryComposition(
        expected_population=expected_population,
        waves=exact_waves,
        ordinary_intervals=tuple(intervals),
        parent_receiving_input=parent_input,
        sibling_source_negative=sibling_source_negative,
    )
    return composition, expected_population


FINLAND_SUFFIX_WAVE_REKEY_CONTENTLESS_SHADOWED = "finland_suffix_wave_rekey_contentless_shadowed"
FINLAND_SUFFIX_WAVE_REKEY_DUPLICATE_CONTENT_HASH = "finland_suffix_wave_rekey_duplicate_content_hash"


def _rekey_with_retained_rejections(
    mapping: dict[LegalAddress, ProvisionTimeline],
    retained: tuple[RejectedItem, ...],
) -> dict[LegalAddress, ProvisionTimeline]:
    """Keep core rekey rejections when a Finland wave copies the accepted map."""
    existing = tuple(getattr(mapping, "rejected_items", ()))
    extra = tuple(item for item in retained if item not in existing)
    combined = existing + extra
    if not extra and isinstance(mapping, RekeyedTimelines):
        return mapping
    if not combined and not isinstance(mapping, RekeyedTimelines):
        return mapping
    return RekeyedTimelines(mapping, combined)


def _rekey_timelines_with_migration_events(
    timelines: dict[LegalAddress, ProvisionTimeline],
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of: str,
) -> dict[LegalAddress, ProvisionTimeline]:
    """Project Finland timelines onto migrated addresses for the requested PIT.

    Finland replay emits historical snapshots at the address valid when the
    amendment was applied. For PIT materialization, later container renumber
    waves can move those snapshots onto a different current address. Shared
    core timelines do not yet consume migration events directly, so Finland
    rekeys its replay-owned timelines here before materialization.
    """
    from lawvm.core.timeline import _address_prefix_matches
    from lawvm.finland.migration_ledger import (
        current_address_with_prefix_migrations_from_event_signatures,
        current_address_with_prefix_migrations_from_events,
    )

    migration_events = _drop_explicitly_repealed_source_move_events(
        timelines, migration_events
    )
    renumber_source_paths = frozenset(
        event.from_address.path
        for event in migration_events
        if event.kind == "renumber"
        and event.from_address.path
        and event.from_address.special is None
    )
    has_special_renumber_source = any(
        event.kind == "renumber" and event.from_address.special is not None
        for event in migration_events
    )

    def _renumber_source_prefix_may_match(address: LegalAddress) -> bool:
        if has_special_renumber_source:
            return True
        return _renumber_source_prefix_may_match_cached(
            address.path,
            renumber_source_paths,
        )

    def _suffix_owner(event: MigrationEvent) -> str:
        witness = event.witness
        if not isinstance(witness, SourcePathology):
            return ""
        if witness.detail.get("recovery_kind") != RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER:
            return ""
        owner = witness.detail.get("owner_op_id")
        return owner if isinstance(owner, str) and owner else ""

    def _suffix_owner_sequence(event: MigrationEvent) -> int | None:
        witness = event.witness
        if not isinstance(witness, SourcePathology):
            return None
        # ``owner_operation_sequence`` is the grammar-local source sequence.
        # Once the event has crossed the landed apply seam, the producer binds
        # the emitted timeline sequence explicitly.  Prefer that typed
        # crosswalk; falling back to the legacy local sequence keeps synthetic
        # and pre-crosswalk fixtures conservative.
        sequence = witness.detail.get("timeline_operation_sequence")
        if sequence is None:
            sequence = witness.detail.get("owner_operation_sequence")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence <= 0:
            return None
        return sequence

    def _suffix_wave_projection(
        current: dict[LegalAddress, ProvisionTimeline],
        raw: dict[LegalAddress, ProvisionTimeline],
        events: tuple[MigrationEvent, ...],
        *,
        operation_sequence: int,
        omitted: list[RejectedItem[MigrationRekeySkip]],
    ) -> dict[LegalAddress, ProvisionTimeline]:
        """Compose one witnessed ordered-list suffix wave.

        ``compile_timelines`` records same-date renumbers in the amendment's
        pre-act frame.  For this one typed recovery family, versions authored
        before the insertion wave move one slot, while the wave-owned insert
        remains at its exact target.  This is deliberately version-level: a
        whole-address rekey would move the new insert together with the prior
        occupant and make a later same-label insertion disappear.
        """
        projected = dict(current)

        def _version_precedes_wave(
            version: ProvisionVersion,
            event: MigrationEvent,
        ) -> bool:
            """Classify one typed version as the pre-wave occupant.

            Apply order is not a temporal order: FI's emitted timeline
            sequence is assigned by the landed fold, while effective dates are
            the legal ordering axis.  Use the explicit effective date first,
            and use the bound emitted sequence only to break a same-date tie.
            A future version therefore remains at its authored address until
            its own effective horizon, instead of being moved by an earlier
            suffix wave merely because its apply sequence is smaller.
            """
            version_effective = version.effective
            event_effective = event.effective
            if version_effective and event_effective:
                if version_effective < event_effective:
                    return True
                if version_effective > event_effective:
                    return False
                return version.operation_sequence < operation_sequence
            return version.operation_sequence < operation_sequence

        def _reject_omitted_suffix_version(
            version: ProvisionVersion,
            *,
            source_address: LegalAddress,
            migrated_address: LegalAddress,
            timeline: ProvisionTimeline,
            reason_code: str,
            reason: str,
        ) -> None:
            omitted.append(
                RejectedItem(
                    item=MigrationRekeySkip(
                        source_address=source_address,
                        migrated_address=migrated_address,
                        timeline=timeline,
                        version=version,
                    ),
                    reason=reason,
                    reason_code=reason_code,
                )
            )

        def _prefer_suffix_wave_content(
            timeline: ProvisionTimeline,
        ) -> ProvisionTimeline:
            """Apply the typed suffix-wave tombstone precedence rule.

            The timeline compiler records a migration tombstone at the old
            slot and the incoming snapshot at the next slot in the same
            operation sequence.  At that destination the incoming snapshot
            is the wave's witnessed post-apply occupant; letting the later
            tombstone win would erase it merely because of list order.  Keep
            a tombstone when no same-rank substantive snapshot exists (the
            destination is genuinely empty), and otherwise drop only the
            migration tombstone at that exact rank.  Each omitted tombstone
            is receipted before it stays out of the projected timeline.
            """
            substantive_ranks = {
                (
                    version.effective,
                    version.enacted,
                    version.expires,
                    version.operation_sequence,
                    version.source.statute_id if version.source is not None else "",
                )
                for version in timeline.versions
                if version.content is not None
            }
            if not substantive_ranks:
                return timeline
            filtered = tuple(
                version
                for version in timeline.versions
                if version.content is not None
                or (
                    version.effective,
                    version.enacted,
                    version.expires,
                    version.operation_sequence,
                    version.source.statute_id if version.source is not None else "",
                )
                not in substantive_ranks
            )
            if len(filtered) == len(timeline.versions):
                return timeline
            kept_ids = {id(version) for version in filtered}
            for version in timeline.versions:
                if id(version) in kept_ids:
                    continue
                _reject_omitted_suffix_version(
                    version,
                    source_address=timeline.address,
                    migrated_address=timeline.address,
                    timeline=timeline,
                    reason_code=FINLAND_SUFFIX_WAVE_REKEY_CONTENTLESS_SHADOWED,
                    reason=(
                        "suffix-wave rekey omitted a content-less version shadowed "
                        "by a substantive version at the same effective, enacted, "
                        "expiry, operation sequence, and source"
                    ),
                )
            return ProvisionTimeline(address=timeline.address, versions=filtered)

        for event in sorted(
            events,
            key=lambda item: (
                item.from_address.path[-1][1]
                if item.from_address.path
                else "",
                legal_address_sort_key(item.from_address),
            ),
            reverse=True,
        ):
            source_addresses = tuple(
                address
                for address in projected
                if _address_prefix_matches(address, event.from_address)
            )
            for source in sorted(
                source_addresses,
                key=lambda address: (len(address.path), legal_address_sort_key(address)),
                reverse=True,
            ):
                timeline = projected.get(source)
                if timeline is None:
                    continue
                moved = tuple(
                    version
                    for version in timeline.versions
                    if _version_precedes_wave(version, event)
                )
                stayed = tuple(
                    version
                    for version in timeline.versions
                    if not _version_precedes_wave(version, event)
                )
                if moved:
                    destination = replace_address_prefix(
                        source,
                        event.from_address,
                        event.to_address,
                    )
                    retargeted = tuple(
                        _retarget_version_content(
                            version,
                            destination,
                            root_num_text_fn=_fi_root_num_text,
                        )
                        for version in moved
                    )
                    destination_timeline = projected.get(destination)
                    merged = (
                        list(destination_timeline.versions)
                        if destination_timeline is not None
                        else []
                    )
                    existing_keys = {
                        (
                            version.effective,
                            version.enacted,
                            version.expires,
                            version.content_hash,
                        )
                        for version in merged
                    }
                    for version in retargeted:
                        key = (
                            version.effective,
                            version.enacted,
                            version.expires,
                            version.content_hash,
                        )
                        if key not in existing_keys:
                            merged.append(version)
                            existing_keys.add(key)
                        else:
                            _reject_omitted_suffix_version(
                                version,
                                source_address=source,
                                migrated_address=destination,
                                timeline=timeline,
                                reason_code=FINLAND_SUFFIX_WAVE_REKEY_DUPLICATE_CONTENT_HASH,
                                reason=(
                                    "suffix-wave rekey omitted a moved version whose "
                                    "effective date, enacted date, expiry, and content "
                                    "hash were already present at the destination"
                                ),
                            )
                    projected[destination] = _prefer_suffix_wave_content(
                        ProvisionTimeline(address=destination, versions=tuple(merged))
                    )
                if stayed:
                    projected[source] = _prefer_suffix_wave_content(
                        ProvisionTimeline(address=source, versions=stayed)
                    )
                else:
                    projected.pop(source, None)

        owner_event = min(
            events,
            key=lambda item: (
                item.from_address.path[-1][1]
                if item.from_address.path
                else "",
                legal_address_sort_key(item.from_address),
            ),
        )
        owner_address = owner_event.from_address
        raw_owner = raw.get(owner_address)
        if raw_owner is not None:
            owner_versions = tuple(
                version
                for version in raw_owner.versions
                if version.operation_sequence == operation_sequence
            )
            if owner_versions:
                owner_timeline = projected.get(owner_address)
                merged = (
                    list(owner_timeline.versions)
                    if owner_timeline is not None
                    else []
                )
                existing_keys = {
                    (
                        version.effective,
                        version.enacted,
                        version.expires,
                        version.content_hash,
                    )
                    for version in merged
                }
                for version in owner_versions:
                    key = (
                        version.effective,
                        version.enacted,
                        version.expires,
                        version.content_hash,
                    )
                    if key not in existing_keys:
                        merged.append(version)
                        existing_keys.add(key)
                    else:
                        _reject_omitted_suffix_version(
                            version,
                            source_address=owner_address,
                            migrated_address=owner_address,
                            timeline=raw_owner,
                            reason_code=FINLAND_SUFFIX_WAVE_REKEY_DUPLICATE_CONTENT_HASH,
                            reason=(
                                "suffix-wave rekey omitted an owner version whose "
                                "effective date, enacted date, expiry, and content "
                                "hash were already present at the owner address"
                            ),
                        )
                projected[owner_address] = _prefer_suffix_wave_content(
                    ProvisionTimeline(address=owner_address, versions=tuple(merged))
                )
        return projected

    # An ordered-list insertion is an atomic, typed suffix wave.  Two such
    # waves in one amendment are sequential in the post-apply tree even when
    # they share an effective date.  The generic migration resolver correctly
    # interprets unrelated same-date renumbers in one pre-act frame, but that
    # frame would discard the first wave's incoming snapshot at the second
    # wave's source label.  Apply only this witnessed family in operation-
    # sequence order; mixed/unwitnessed migration sets stay on the conservative
    # generic path.
    # ``compile_timelines`` retains the full replay history even when the
    # requested PIT horizon is earlier than the last amendment.  A future
    # suffix wave is not part of the current legal frame and must not make an
    # otherwise-valid historical family fall back to the generic rekey path.
    # Filter only for this projection; the generic path below still receives
    # the complete event ledger and applies its own conservative horizon
    # semantics.
    suffix_events = tuple(
        event
        for event in migration_events
        if not event.effective or event.effective <= as_of
    )
    suffix_groups: dict[tuple[str, str, str], list[MigrationEvent]] = {}
    for event in suffix_events:
        owner = _suffix_owner(event)
        if owner:
            suffix_groups.setdefault(
                (owner, event.source_statute, event.effective),
                [],
            ).append(event)
    if suffix_groups and len(sum(suffix_groups.values(), [])) == len(suffix_events):
        grouped_with_sequences: list[
            tuple[tuple[str, str, str], tuple[MigrationEvent, ...], int]
        ] = []
        valid_family = True
        for group_key, group in suffix_groups.items():
            sequence_values = {
                _suffix_owner_sequence(event)
                for event in group
            }
            if sequence_values == {None}:
                owner_event = min(
                    group,
                    key=lambda item: (
                        item.from_address.path[-1][1]
                        if item.from_address.path
                        else "",
                        legal_address_sort_key(item.from_address),
                    ),
                )
                owner_timeline = timelines.get(owner_event.from_address)
                inferred_sequences = (
                    {
                        version.operation_sequence
                        for version in owner_timeline.versions
                        if version.operation_sequence > 0
                    }
                    if owner_timeline is not None
                    else set()
                )
                if inferred_sequences:
                    sequence_values = {max(inferred_sequences)}
            labels_valid = all(
                event.from_address.path
                and event.to_address.path
                and event.from_address.path[-1][0] == event.to_address.path[-1][0]
                and event.from_address.path[-1][1].isdigit()
                and event.to_address.path[-1][1].isdigit()
                and int(event.to_address.path[-1][1])
                == int(event.from_address.path[-1][1]) + 1
                for event in group
            )
            if len(sequence_values) != 1 or None in sequence_values or not labels_valid:
                valid_family = False
                break
            sequence_value = next(iter(sequence_values))
            if not isinstance(sequence_value, int):
                valid_family = False
                break
            grouped_with_sequences.append(
                (group_key, tuple(group), sequence_value)
            )
        ordered_groups = sorted(
            grouped_with_sequences,
            key=lambda item: (
                item[0][2],
                item[2],
                item[0],
            ),
        )
        # Effective date is the legal wave order.  Emitted operation sequence
        # only orders two independent suffix waves at the same effective date;
        # it is not required to increase across different dates.
        same_effective_sequence_ordered = all(
            earlier[0][2] != later[0][2] or earlier[2] < later[2]
            for earlier, later in zip(
                ordered_groups[:-1],
                ordered_groups[1:],
                strict=True,
            )
        )
        if valid_family and same_effective_sequence_ordered:
            retained_rejections: list[RejectedItem[MigrationRekeySkip]] = []
            # Start with the pre-first-wave frame for addresses touched by the
            # witnessed suffix family.  Later same-date waves must not see
            # post-wave snapshots as if they were pre-act occupants; doing so
            # would let an unproved overlapping multi-member wave overwrite a
            # prior insert.  Untouched addresses retain their complete history.
            first_sequence = ordered_groups[0][2]
            affected_prefixes = tuple(
                event.from_address
                for _owner, group, _sequence in ordered_groups
                for event in group
            )
            current = {
                address: ProvisionTimeline(
                    address=address,
                    versions=tuple(
                        version
                        for version in timeline.versions
                        if version.operation_sequence <= first_sequence
                        or not any(
                            _address_prefix_matches(address, prefix)
                            for prefix in affected_prefixes
                        )
                    ),
                )
                for address, timeline in timelines.items()
                if timeline.versions
                and (
                    any(
                        version.operation_sequence <= first_sequence
                        for version in timeline.versions
                    )
                    or not any(
                        _address_prefix_matches(address, prefix)
                        for prefix in affected_prefixes
                    )
                )
            }
            for _group_key, group, sequence in ordered_groups:
                owner_event = min(
                    group,
                    key=lambda item: (
                        item.from_address.path[-1][1]
                        if item.from_address.path
                        else "",
                        legal_address_sort_key(item.from_address),
                    ),
                )
                owner_timeline = timelines.get(owner_event.from_address)
                has_pre_wave_owner = owner_timeline is not None and any(
                    version.content is not None
                    and (
                        version.effective < owner_event.effective
                        or (
                            version.effective == owner_event.effective
                            and version.content.attrs.get(
                                STRUCTURAL_RENUMBER_SNAPSHOT_ATTR
                            )
                            == "1"
                        )
                    )
                    for version in owner_timeline.versions
                )
                if has_pre_wave_owner:
                    current = _suffix_wave_projection(
                        current,
                        timelines,
                        group,
                        operation_sequence=sequence,
                        omitted=retained_rejections,
                    )
                    continue
                # A source slot with no pre-wave snapshot is an incomplete raw
                # frame (typically a withheld target-version operation).  Use
                # the shared typed migration projector for that one wave; do
                # not let the Finland suffix shim invent an occupant from a
                # same-date insert.  Later complete waves still compose on the
                # resulting map and retain their witnessed insertions.
                current = _core_rekey_timelines_with_migration_events(
                    current,
                    group,
                    as_of_date=as_of,
                    current_address_with_prefix_migrations_fn=(
                        current_address_with_prefix_migrations_from_events
                    ),
                    current_address_with_prefix_migration_signatures_fn=(
                        current_address_with_prefix_migrations_from_event_signatures
                    ),
                    address_prefix_matches=_address_prefix_matches,
                    renumber_source_prefix_may_match_fn=(
                        _renumber_source_prefix_may_match
                    ),
                    retarget_version_content_fn=lambda version, address: _retarget_version_content(
                        version,
                        address,
                        root_num_text_fn=_fi_root_num_text,
                    ),
                )
                retained_rejections.extend(getattr(current, "rejected_items", ()))
            return _rekey_with_retained_rejections(current, tuple(retained_rejections))

    return _core_rekey_timelines_with_migration_events(
        timelines,
        migration_events,
        as_of_date=as_of,
        current_address_with_prefix_migrations_fn=current_address_with_prefix_migrations_from_events,
        current_address_with_prefix_migration_signatures_fn=(
            current_address_with_prefix_migrations_from_event_signatures
        ),
        address_prefix_matches=_address_prefix_matches,
        renumber_source_prefix_may_match_fn=_renumber_source_prefix_may_match,
        retarget_version_content_fn=lambda version, address: _retarget_version_content(
            version,
            address,
            root_num_text_fn=_fi_root_num_text,
        ),
    )


def _classify_finland_lineage_bridge(
    raw_timelines: dict[LegalAddress, ProvisionTimeline],
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of: str,
) -> FinlandLineageBridgeClassification:
    from lawvm.core.timeline import _address_prefix_matches

    return classify_materialization_lineage_bridge(
        raw_timelines,
        migration_events,
        as_of_date=as_of,
        address_prefix_matches=_address_prefix_matches,
    )


def _select_pit_lineage_inputs(
    raw_timelines: dict[LegalAddress, ProvisionTimeline],
    rekeyed_timelines: dict[LegalAddress, ProvisionTimeline],
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of: str,
    bridge_classification: FinlandLineageBridgeClassification | None = None,
) -> MaterializationLineageDecision:
    """Choose the canonical PIT lineage inputs for Finland replay products.

    Native rebirth must outrank the scope-changing migration fallback. Once a
    same-label native provision is born on the renumber date, replay products
    need the rekeyed split lineage and must stop forwarding the migration
    events into PIT materialization for that case. Otherwise the old lineage
    and the reborn native lineage compete across two authority surfaces:
    Finland's rekey shim and core migration materialization.
    """
    classification = bridge_classification or _classify_finland_lineage_bridge(
        raw_timelines,
        migration_events,
        as_of=as_of,
    )
    return choose_materialization_lineage_decision(
        raw_timelines=raw_timelines,
        rekeyed_timelines=rekeyed_timelines,
        migration_events=migration_events,
        native_rebirth_after_renumber=classification.native_rebirth_after_renumber,
        leaf_stable_scope_renumber=classification.leaf_stable_scope_renumber,
        noncolliding_scope_migrations=classification.noncolliding_scope_migrations,
        destination_occupancy_collision=classification.destination_occupancy_collision,
        scope_changing_migration_fallback=classification.active_scope_changing,
        default_reason=_FI_LINEAGE_REASON_DEFAULT,
        native_rebirth_reason=_FI_LINEAGE_REASON_NATIVE_REBIRTH,
        leaf_stable_reason=_FI_LINEAGE_REASON_LEAF_STABLE_SCOPE_RENUMBER,
        destination_occupancy_reason=_FI_LINEAGE_REASON_DESTINATION_OCCUPANCY,
        scope_changing_fallback_reason=_FI_LINEAGE_REASON_SCOPE_CHANGING_FALLBACK,
    )


def _parent_receiving_disagreement_blocks_ordinary_pit(
    disagreement: FinlandParentCompositionReceivingDisagreement,
) -> bool:
    """Whether parent disagreement must refuse ordinary replay continuation.

    Any non-empty finding set refuses. Named diagnostic shapes must not clear
    Core parent composition inputs and continue as silent ordinary replay; that
    path discarded checked history and unresolved influence without an accounted
    continuation relation. Accounted continuation (retain, project, or expressly
    waive composition inputs through an existing owner) is a separate repair.
    Empty findings do not refuse. Explicit checked-transition-history input
    refuses in the caller before this helper.
    """

    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentCompositionReceivingDisagreement,
    )

    if type(disagreement) is not FinlandParentCompositionReceivingDisagreement:
        raise TypeError("parent replay gate requires the exact FI disagreement")
    return bool(disagreement.findings)


def _parent_receiving_disagreement_refuses_replay(
    *,
    materialization_mode: str,
    checked_transition_history_input: TimelineCheckedTransitionHistoryInputAccount | None,
    disagreement: FinlandParentCompositionReceivingDisagreement,
) -> bool:
    """Whether parent receiving disagreement must refuse the replay outcome.

    Explicit checked-transition-history input always refuses. Ordinary legal_pit
    and official_consolidation share the finding-based gate: disagreement with
    findings refuses rather than clearing Core composition inputs.
    """

    _ = materialization_mode
    if checked_transition_history_input is not None:
        return True
    return _parent_receiving_disagreement_blocks_ordinary_pit(disagreement)


FI_SELECTED_LEGAL_STATE_PRODUCT_PROFILE_ID = (
    "fi.selected_legal_state.product.v1"
)
FI_SELECTED_LEGAL_STATE_PIT_INPUT_SOURCE_POLICY_ID = (
    "fi.timeline_selection.selected_legal_state.v1"
)


def selected_legal_state_timeline_population_projection(
    *,
    work_id: str,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    as_of: str,
    query_type: Literal["governing", "in_force"] = "governing",
) -> FiMaterializedTimelinePopulationProjection:
    """Project the verified history consumed by the selected cut.

    This is the named selected-state product profile, not the full replay PIT
    population. It binds the exact timelines the cut owner queried, so run
    accounting can report its PIT input without inventing a materialization
    specification or a second history compiler.
    """
    if type(work_id) is not str or not work_id.strip():
        raise TypeError("selected-state population requires a work id")
    if not isinstance(timelines, Mapping):
        raise TypeError("selected-state population requires a typed timeline map")
    rows = tuple(
        sorted(
            timelines.items(),
            key=lambda item: legal_address_sort_key(item[0]),
        )
    )
    if any(
        type(address) is not LegalAddress
        or type(timeline) is not ProvisionTimeline
        for address, timeline in rows
    ):
        raise TypeError("selected-state timelines contain an untyped entry")
    timeline_context_root = leaf_hash(
        "fi_selected_legal_state_timeline_context",
        {
            "profile_id": FI_SELECTED_LEGAL_STATE_PRODUCT_PROFILE_ID,
            "work_id": work_id,
            "query_type": query_type,
            "as_of": as_of,
            "addresses": [
                legal_address_identity_token(address) for address, _ in rows
            ],
        },
    )
    return FiMaterializedTimelinePopulationProjection(
        work_id=work_id,
        query_type=query_type,
        as_of=as_of,
        branch_id=_FI_MATERIALIZED_TIMELINE_BRANCH_ID,
        language_id=_FI_MATERIALIZED_TIMELINE_LANGUAGE_ID,
        timelines=tuple(
            TimelineSelectionTimelineInput(
                address=address,
                timeline=timeline,
                branch_id=_FI_MATERIALIZED_TIMELINE_BRANCH_ID,
                language_id=_FI_MATERIALIZED_TIMELINE_LANGUAGE_ID,
                timeline_context_root=timeline_context_root,
            )
            for address, timeline in rows
        ),
        timeline_context_root=timeline_context_root,
        migration_context_root=leaf_hash(
            "fi_selected_legal_state_migration_context", {}
        ),
        source_policy_id=FI_SELECTED_LEGAL_STATE_PIT_INPUT_SOURCE_POLICY_ID,
        lineage_mode="selected_state_history",
        lineage_reason="verified_compilation",
        pit_input_source="raw",
        pit_input_adjustment="none",
    )


def selected_legal_state_materialization_stage(
    *,
    work_id: str,
    value: "AddressClosedLegalStateValue | AddressOccupancyLegalStateValueV1",
    outcome: "MaterializationCompleted | AddressOccupancyMaterializationCompleted",
) -> "StageResult[IRStatute]":
    """Project the completed selected cut as its own materialization stage.

    The value and cut are the existing owner's outcome. This carrier only
    accounts the completed locus population; it does not materialize PIT or
    mint a second legal state.
    """
    from lawvm.core.selected_legal_state_cut import MaterializationCompleted
    from lawvm.core.address_occupancy_materialization import AddressOccupancyMaterializationCompleted
    from lawvm.finland.selected_legal_state_projection import selected_legal_state_positive_value
    from lawvm.core.stage_result import (
        EMPTY_EVIDENCE,
        NEUTRAL_AUTHORITY,
        CoverageCertificate,
        StageResult,
    )

    from lawvm.core.address_closed_legal_state import (
        project_address_closed_value_to_ir_statute,
    )

    if type(outcome) not in (MaterializationCompleted, AddressOccupancyMaterializationCompleted):
        raise TypeError(
            "selected-state materialization stage requires a completed outcome"
        )
    if outcome.value is not value:
        raise ValueError(
            "selected-state materialization stage value is not the outcome value"
        )
    projected = project_address_closed_value_to_ir_statute(selected_legal_state_positive_value(value))
    if projected.statute_id != work_id:
        raise ValueError(
            "selected-state full-work projection names a different work"
        )
    loci = outcome.cut.loci
    total = len(loci)
    coverage = CoverageCertificate(
        unit="selected_state_locus",
        total=total,
        owned=total,
        totality_claimed=True,
    )
    return StageResult(
        value=projected,
        evidence=EMPTY_EVIDENCE,
        residuals=(),
        findings=(),
        coverage=coverage,
        authority=NEUTRAL_AUTHORITY,
    )


def build_replay_products(
    *,
    ctx: "StatuteContext",
    statute_id: str,
    base: IRStatute | None = None,
    replay_fold_state: "ReplayState",
    lo_ops_out: list[LegalOperation] | None,
    source_adjudication: SourceAdjudication | None = None,
    as_of: str = "9999-12-31",
    materialization_mode: Literal["legal_pit", "official_consolidation"] = "legal_pit",
    query_type: Literal["governing", "in_force"] = "governing",
    synthesize_repeal_placeholders: bool = False,
    repeal_placeholder_normalizer: Callable[[object], object] | None = None,
    build_full_products: bool = True,
    temporal_events: tuple[TemporalEvent, ...] = (),
    strict_johto_temporal: bool = True,
    migration_events: tuple[MigrationEvent, ...] = (),
    source_effects: tuple[EffectRef, ...] = (),
    effect_relations: tuple[EffectRelation, ...] = (),
    effect_lifecycle_events: tuple[EffectLifecycleEvent, ...] = (),
    expires_as_of: str = "",
    oracle_reflected_section_versions: dict[tuple[str, str], frozenset[str]] | None = None,
    fold_backfill_preview_raw_timelines: dict[LegalAddress, ProvisionTimeline] | None = None,
    fold_backfill_preview_cache: dict[object, object] | None = None,
    checked_transition_history_input: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None,
    genesis_initial_history: GenesisInitialHistory | None = None,
    parent_composition_receiving_input: (
        TimelineParentCompositionReceivingInput | None
    ) = None,
    finland_parent_expected_population: "FinlandParentSourcePopulation | None" = None,
    finland_parent_candidate: "FinlandParentCompositionReceivingCandidate | None" = None,
    parent_receiving_check_result_out: list[
        "FinlandParentCompositionReceivingCheckResult"
    ] | None = None,
    parent_receiving_input_out: list[
        TimelineParentCompositionReceivingInput
    ] | None = None,
    timeline_compilation_out: list["VerifiedTimelineCompilation"] | None = None,
    base_date: str = "",
    require_timeline_safety_audits: bool = False,
) -> ReplayProducts:
    """Build typed PIT materialization artifacts from a replay fold state.

    Callers must perform explicit temporal lowering before calling this
    function. Use ``lawvm.core.effect_lowering.lower_effect_intents_to_temporal_events``
    to convert parse-layer ``EffectIntent`` objects into executable
    ``TemporalEvent`` instances and pass the result as ``temporal_events``.

    Finland replay/materialization prefers explicit ``TemporalEvent`` carriers,
    but replay products still preserve a bounded fallback synthesis from
    replay-owned structural ops until the producer path is fully migrated.
    """
    direct_temporal_events = tuple(temporal_events)
    parent_custody_requested = any(
        value is not None
        for value in (
            parent_composition_receiving_input,
            finland_parent_expected_population,
            finland_parent_candidate,
        )
    )
    if parent_composition_receiving_input is not None and type(
        parent_composition_receiving_input
    ) is not TimelineParentCompositionReceivingInput:
        raise TypeError(
            "parent_composition_receiving_input must be exact neutral custody"
        )
    if parent_custody_requested and (
        fold_backfill_preview_raw_timelines is not None
        or fold_backfill_preview_cache is not None
    ):
        raise ValueError(
            "parent receiving custody cannot be bypassed by a fold-backfill preview"
        )
    parent_checked_history_composition: TimelineCheckedHistoryComposition | None = None
    parent_checked_history_expected_population: (
        TimelineCheckedHistoryCompositionExpectedPopulation | None
    ) = None
    parent_ordinary_history_composition: TimelineOrdinaryHistoryComposition | None = None
    parent_ordinary_history_expected_population: (
        TimelineOrdinaryHistoryCompositionExpectedPopulation | None
    ) = None
    resolved_temporal_events = _merge_temporal_events(
        direct_temporal_events,
        _lower_lifecycle_events_without_direct_temporal_duplicates(
            effect_lifecycle_events,
            direct_temporal_events,
        ),
    )
    # The paired-expression structure marker is proof evidence only.  Enforce
    # the publication boundary here as well as in the process fold: callers
    # that assemble products directly must not be able to publish it through a
    # ReplayState or a reduced (``build_full_products=False``) product.
    replay_fold_state = _strip_expression_projection_from_replay_state(
        replay_fold_state
    )
    from lawvm.core.timeline import (
        admit_history_compile_input,
        compile_timelines_ex,
        compile_verified_parent_timelines,
        materialize_compiled_pit_ex,
        materialize_verified_parent_pit_ex,
    )
    from lawvm.core.timeline_results import (
        OrdinaryCompositionCompileInput,
        TimelineParentCheckedCompositionRelation,
        VerifiedTimelineCompilation,
        materialization_result_to_stage_account,
    )

    # The migration ledger is a semantic FI product (``item``/``subitem``),
    # but the timeline/PIT owners consume concrete FI IR coordinates
    # (``paragraph``/``subparagraph``).  Keep the semantic tuple untouched for
    # ReplayProducts and project a typed storage copy for this internal path.
    storage_migration_events = _project_fi_migration_events_to_ir_storage(
        migration_events
    )

    constructed_base = IRStatute(
        statute_id=statute_id,
        title=ctx.title,
        body=ctx.base_ir,
    )
    retained_bases = tuple(
        value
        for value in (
            base,
            parent_composition_receiving_input.base
            if parent_composition_receiving_input is not None
            else None,
            finland_parent_candidate.base if finland_parent_candidate is not None else None,
        )
        if value is not None
    )
    for retained_base in retained_bases:
        if type(retained_base) is not IRStatute:
            raise TypeError("replay products base custody requires the exact IRStatute")
        if retained_base != constructed_base:
            raise ValueError(
                "replay products base custody differs from the prepared plan base"
            )
    if retained_bases:
        base_ir = retained_bases[0]
        if any(retained_base is not base_ir for retained_base in retained_bases[1:]):
            raise ValueError(
                "replay products lost the exact full base custody across its inputs"
            )
    else:
        base_ir = constructed_base
    original_lo_ops = lo_ops_out or []
    static_prepared: tuple[
        tuple[LegalOperation, ...],
        tuple[CitedVersionSnapshotDrop, ...],
    ] | None = None
    if fold_backfill_preview_cache is not None:
        prepared_cache_key = (
            "static_prepared_replay_product_lo_ops",
            statute_id,
            id(original_lo_ops),
            len(original_lo_ops),
        )
        cached_prepared = fold_backfill_preview_cache.get(prepared_cache_key)
        if isinstance(cached_prepared, tuple) and len(cached_prepared) == 2:
            static_prepared = cast(
                tuple[
                    tuple[LegalOperation, ...],
                    tuple[CitedVersionSnapshotDrop, ...],
                ],
                cached_prepared,
            )
        else:
            prepared = _normalize_repeal_op_sources(list(original_lo_ops))
            drop_result = _drop_cited_version_item_ancestor_snapshots(prepared)
            static_prepared = (
                drop_result.filtered.accepted_items,
                _cited_version_snapshot_drops(drop_result.filtered),
            )
            fold_backfill_preview_cache[prepared_cache_key] = static_prepared
    if static_prepared is not None:
        lo_ops = list(static_prepared[0])
        cited_version_snapshot_drops = static_prepared[1]
        lo_ops = _mark_detached_horizon_future_repeals(
            lo_ops,
            as_of=as_of,
            expires_as_of=expires_as_of,
        )
    else:
        lo_ops = list(original_lo_ops)
        lo_ops = _normalize_repeal_op_sources(lo_ops)
        drop_result = _drop_cited_version_item_ancestor_snapshots(lo_ops)
        cited_version_snapshot_drops = _cited_version_snapshot_drops(drop_result.filtered)
        lo_ops = list(drop_result.filtered.accepted_items)
        lo_ops = _mark_detached_horizon_future_repeals(
            lo_ops,
            as_of=as_of,
            expires_as_of=expires_as_of,
        )
    covered_commence_group_ids = frozenset(
        event.group_id
        for event in resolved_temporal_events
        if event.kind == "commence"
        and event.group_id
    )
    covered_expiry_signatures = frozenset(
        (
            str(event.group_id or ""),
            (
                legal_address_identity_token(next(iter(event.scope.exact_addresses)))
                if event.scope.exact_addresses
                else ""
            ),
            str(event.expires or ""),
        )
        for event in resolved_temporal_events
        if event.kind == "expire"
        and event.group_id
        and event.expires
    )
    static_temporal_event_cache_key = (
        statute_id,
        id(original_lo_ops),
        len(original_lo_ops),
    )
    synthesized_temporal_events = _cached_temporal_events_from_lo_ops(
        lo_ops,
        target_statute=base_ir.statute_id,
        covered_commence_group_ids=covered_commence_group_ids,
        covered_expiry_signatures=covered_expiry_signatures,
        cache=fold_backfill_preview_cache,
        cache_key_seed=static_temporal_event_cache_key,
    )
    if synthesized_temporal_events:
        resolved_temporal_events = _merge_temporal_events(
            resolved_temporal_events,
            synthesized_temporal_events,
        )
    # Extract the base statute's issue date (FRBR dateIssued / signature date) so
    # that compile_timelines can set the correct `enacted` date on base provisions.
    # This fixes --query-type in_force for pre-enactment as_of dates: the
    # `eligible()` check (enacted <= as_of) correctly excludes base provisions
    # when as_of < statute issue date.  The `effective` date of base provisions
    # remains "0000-00-00" so --query-type governing is completely unaffected
    # (governing only checks v.effective, not v.enacted).
    _base_enacted_date = _base_enacted_date_for_products(
        ctx=ctx,
        statute_id=statute_id,
        cache=fold_backfill_preview_cache,
    )
    if parent_custody_requested:
        from lawvm.finland.checked_transition_history_ingress_check import (
            FinlandParentCompositionReceivingAgreement,
            FinlandParentOutsideCompositionOutcomeRefusal,
            FinlandParentOutsideOrdinaryCompositionOutcomeRefusal,
            adapt_finland_parent_receiving_to_core_input,
            check_finland_parent_composition_receiving,
            check_finland_parent_neutral_original_copy,
            check_finland_parent_outside_composition_receiving,
            check_finland_parent_outside_ordinary_composition_receiving,
            parent_candidate_complete_nonempty_all_outside,
            parent_candidate_outside_ordinary_composition_eligible,
        )
        from lawvm.finland.checked_transition_history_ingress import (
            FinlandParentCompositionReceivingCandidate,
            FinlandParentCompositionReceivingDisagreement,
            FinlandParentOutsideCompositionAgreement,
            FinlandParentOutsideCompositionDisagreement,
            FinlandParentOutsideOrdinaryCompositionAgreement,
            FinlandParentOutsideOrdinaryCompositionDisagreement,
            FinlandParentReceivingFinding,
            FinlandParentReceivingFindingCode,
            FinlandParentSourcePopulation,
        )

        if type(finland_parent_expected_population) is not FinlandParentSourcePopulation:
            raise TypeError("parent compiler refinement requires the original FI selected population")
        if type(finland_parent_candidate) is not FinlandParentCompositionReceivingCandidate:
            raise TypeError("parent compiler refinement requires the actual FI process candidate")
        if parent_composition_receiving_input is not None:
            raise ValueError("parent compiler refinement must construct neutral custody from the original FI candidate")
        if (
            type(parent_receiving_check_result_out) is not list
            or parent_receiving_check_result_out
            or type(parent_receiving_input_out) is not list
            or parent_receiving_input_out
        ):
            raise ValueError("parent compiler refinement requires empty run-local result sinks")
        process_operations = tuple(
            operation for terminal in finland_parent_candidate.source_terminals for operation in terminal.operations
        )
        process_temporal_events_for_membership = tuple(
            (terminal_index, occurrence_index, event)
            for terminal_index, terminal in enumerate(finland_parent_candidate.source_terminals)
            for occurrence_index, event in enumerate(terminal.temporal_events)
        )
        resolved_temporal_events = _reorder_prepared_temporal_events_for_parent_process_membership(
            process_temporal_events=process_temporal_events_for_membership,
            prepared_temporal_events=resolved_temporal_events,
        )
        prepared_input_relation = _build_parent_compiler_input_relation(
            candidate=finland_parent_candidate,
            source_operations=process_operations,
            operations_before_preparation=tuple(original_lo_ops),
            prepared_operations=tuple(lo_ops),
            temporal_events_before_preparation=direct_temporal_events,
            prepared_temporal_events=resolved_temporal_events,
            migrations_before_preparation=tuple(migration_events),
            prepared_migrations=storage_migration_events,
            base_state=ImmutableIRStateSnapshot(exclusively_owned_root=base_ir.body),
            base_date=base_date,
            base_enacted_date=_base_enacted_date,
        )
        if parent_candidate_complete_nonempty_all_outside(
            expected_population=finland_parent_expected_population,
            candidate=finland_parent_candidate,
        ):
            outside_result = check_finland_parent_outside_composition_receiving(
                expected_population=finland_parent_expected_population,
                candidate=finland_parent_candidate,
                prepared_input_relation=prepared_input_relation,
            )
            if type(outside_result) is FinlandParentOutsideCompositionDisagreement:
                parent_receiving_check_result_out.append(outside_result)
                raise FinlandParentOutsideCompositionOutcomeRefusal(
                    finland_disagreement=outside_result,
                )
            if type(outside_result) is not FinlandParentOutsideCompositionAgreement:
                raise TypeError(
                    "Outside parent receiver returned an unsupported exact result type"
                )
            parent_receiving_check_result_out.append(outside_result)
            # Outside retains its FI result and zero Core parent inputs.
            parent_composition_receiving_input = None
            parent_checked_history_composition = None
            parent_checked_history_expected_population = None
            parent_ordinary_history_composition = None
            parent_ordinary_history_expected_population = None
        elif parent_candidate_outside_ordinary_composition_eligible(
            expected_population=finland_parent_expected_population,
            candidate=finland_parent_candidate,
        ):
            outside_ordinary_result = (
                check_finland_parent_outside_ordinary_composition_receiving(
                    expected_population=finland_parent_expected_population,
                    candidate=finland_parent_candidate,
                    prepared_input_relation=prepared_input_relation,
                )
            )
            if type(outside_ordinary_result) is FinlandParentOutsideOrdinaryCompositionDisagreement:
                parent_receiving_check_result_out.append(outside_ordinary_result)
                raise FinlandParentOutsideOrdinaryCompositionOutcomeRefusal(
                    finland_disagreement=outside_ordinary_result,
                )
            if type(outside_ordinary_result) is not FinlandParentOutsideOrdinaryCompositionAgreement:
                raise TypeError(
                    "Outside-ordinary parent receiver returned an unsupported exact result type"
                )
            parent_receiving_check_result_out.append(outside_ordinary_result)
            parent_neutral_projection = adapt_finland_parent_receiving_to_core_input(
                outside_ordinary_result
            )
            parent_composition_receiving_input = parent_neutral_projection.receiving_input
            neutral_copy_findings = check_finland_parent_neutral_original_copy(
                expected_population=finland_parent_expected_population,
                candidate=finland_parent_candidate,
                receiver_result=outside_ordinary_result,
                prepared_input_relation=prepared_input_relation,
                proposed_input=parent_composition_receiving_input,
                emission_bindings=parent_neutral_projection.emission_bindings,
                source_bindings=parent_neutral_projection.source_bindings,
            )
            if neutral_copy_findings:
                finland_disagreement = FinlandParentOutsideOrdinaryCompositionDisagreement(
                    expected_population=finland_parent_expected_population,
                    candidate=finland_parent_candidate,
                    findings=neutral_copy_findings,
                    prepared_input_relation=prepared_input_relation,
                )
                parent_receiving_check_result_out[-1] = finland_disagreement
                raise FinlandParentOutsideOrdinaryCompositionOutcomeRefusal(
                    finland_disagreement=finland_disagreement,
                )
            parent_receiving_input_out.append(parent_composition_receiving_input)
            try:
                (
                    parent_ordinary_history_composition,
                    parent_ordinary_history_expected_population,
                ) = _build_parent_outside_ordinary_composition(
                    parent_input=parent_composition_receiving_input,
                    base=base_ir,
                    operations=tuple(lo_ops),
                    temporal_events=resolved_temporal_events,
                    migrations=storage_migration_events,
                    base_enacted_date=_base_enacted_date,
                )
            except (
                _ParentOrdinaryOccurrenceRefusal,
                _ParentOutsideOrdinaryCompositionRefusal,
            ) as refused:
                finland_disagreement = FinlandParentOutsideOrdinaryCompositionDisagreement(
                    expected_population=finland_parent_expected_population,
                    candidate=finland_parent_candidate,
                    findings=(
                        FinlandParentReceivingFinding(
                            code=FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE,
                            path=refused.path,
                            detail=str(refused),
                        ),
                    ),
                    prepared_input_relation=prepared_input_relation,
                )
                parent_receiving_check_result_out[-1] = finland_disagreement
                raise FinlandParentOutsideOrdinaryCompositionOutcomeRefusal(
                    finland_disagreement=finland_disagreement,
                ) from refused
            parent_checked_history_composition = None
            parent_checked_history_expected_population = None
        else:
            parent_receiving_check_result = check_finland_parent_composition_receiving(
                expected_population=finland_parent_expected_population,
                candidate=finland_parent_candidate,
                prepared_input_relation=prepared_input_relation,
            )
            parent_neutral_projection = adapt_finland_parent_receiving_to_core_input(
                parent_receiving_check_result
            )
            parent_composition_receiving_input = parent_neutral_projection.receiving_input
            neutral_copy_findings = check_finland_parent_neutral_original_copy(
                expected_population=finland_parent_expected_population,
                candidate=finland_parent_candidate,
                receiver_result=parent_receiving_check_result,
                prepared_input_relation=prepared_input_relation,
                proposed_input=parent_composition_receiving_input,
                emission_bindings=parent_neutral_projection.emission_bindings,
                source_bindings=parent_neutral_projection.source_bindings,
            )
            if neutral_copy_findings:
                if type(parent_receiving_check_result) is FinlandParentCompositionReceivingAgreement:
                    parent_receiving_check_result = FinlandParentCompositionReceivingDisagreement(
                        expected_population=finland_parent_expected_population,
                        candidate=finland_parent_candidate,
                        findings=neutral_copy_findings,
                        prepared_input_relation=prepared_input_relation,
                    )
                else:
                    if type(parent_receiving_check_result) is not FinlandParentCompositionReceivingDisagreement:
                        raise TypeError("parent copy refusal requires an exact FI disagreement")
                    parent_receiving_check_result = dc_replace(
                        parent_receiving_check_result,
                        findings=(
                            *parent_receiving_check_result.findings,
                            *neutral_copy_findings,
                        ),
                    )
            parent_receiving_check_result_out.append(parent_receiving_check_result)
            if type(parent_receiving_check_result) is FinlandParentCompositionReceivingDisagreement:
                if _parent_receiving_disagreement_refuses_replay(
                    materialization_mode=materialization_mode,
                    checked_transition_history_input=checked_transition_history_input,
                    disagreement=parent_receiving_check_result,
                ):
                    from lawvm.finland.replay_entrypoint import (
                        FinlandParentCompositionReceivingOutcomeRefusal,
                    )

                    raise FinlandParentCompositionReceivingOutcomeRefusal(
                        finland_disagreement=parent_receiving_check_result,
                        parent_receiving_input=parent_composition_receiving_input,
                    )
                parent_composition_receiving_input = None
                parent_checked_history_composition = None
                parent_checked_history_expected_population = None
            elif type(parent_receiving_check_result) is FinlandParentCompositionReceivingAgreement:
                parent_receiving_input_out.append(parent_composition_receiving_input)
                try:
                    (
                        parent_checked_history_composition,
                        parent_checked_history_expected_population,
                    ) = _build_parent_checked_history_composition(
                        parent_input=parent_composition_receiving_input,
                        base=base_ir,
                        operations=tuple(lo_ops),
                        temporal_events=resolved_temporal_events,
                        migrations=storage_migration_events,
                        base_enacted_date=_base_enacted_date,
                    )
                except (
                    _ParentOrdinaryOccurrenceRefusal,
                    _ParentSiblingSourceNegativeBesideWavesRefusal,
                    _ParentZeroWaveInfluenceRefusal,
                ) as refused:
                    if type(parent_receiving_check_result) is not FinlandParentCompositionReceivingAgreement:
                        raise TypeError(
                            "composition construction refusal requires the exact original FI agreement"
                        ) from refused
                    if (
                        not parent_receiving_check_result_out
                        or parent_receiving_check_result_out[-1]
                        is not parent_receiving_check_result
                    ):
                        raise RuntimeError(
                            "composition construction refusal lost the original FI result sink"
                        ) from refused
                    finland_disagreement = FinlandParentCompositionReceivingDisagreement(
                        expected_population=finland_parent_expected_population,
                        candidate=finland_parent_candidate,
                        findings=(
                            FinlandParentReceivingFinding(
                                code=FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE,
                                path=refused.path,
                                detail=str(refused),
                            ),
                        ),
                        prepared_input_relation=prepared_input_relation,
                    )
                    parent_receiving_check_result_out[-1] = finland_disagreement
                    if _parent_receiving_disagreement_refuses_replay(
                        materialization_mode=materialization_mode,
                        checked_transition_history_input=checked_transition_history_input,
                        disagreement=finland_disagreement,
                    ):
                        from lawvm.finland.replay_entrypoint import (
                            FinlandParentCompositionReceivingOutcomeRefusal,
                        )

                        raise FinlandParentCompositionReceivingOutcomeRefusal(
                            finland_disagreement=finland_disagreement,
                            parent_receiving_input=parent_composition_receiving_input,
                        ) from refused
                    parent_composition_receiving_input = None
                    parent_checked_history_composition = None
                    parent_checked_history_expected_population = None
            else:
                raise TypeError(
                    "checked parent receiver returned an unsupported exact result type"
                )
    from lawvm.finland.replay_fold_timeline_audit import (
        audit_fold_timeline_authority,
    )

    if checked_transition_history_input is not None and fold_backfill_preview_raw_timelines is not None:
        raise ValueError(
            "cannot reuse fold-backfill preview timelines with an explicit checked transition history input"
        )
    preview_raw_timelines = fold_backfill_preview_raw_timelines
    preview_timeline_issues: tuple[TimelineIssue, ...] = ()
    compiled_absence: (
        "TimelineCompilationResult | VerifiedTimelineCompilation | None"
    ) = None
    # Once checked parent history is admitted, this is the only compiler.
    # Oracle reflection and FI migration rekey stay projections after it.
    # The verified entry refuses a nonempty migration tuple, so that
    # emptiness conjunct stays; the oracle-reflected conjunct does not.
    if (
        parent_composition_receiving_input is not None
        and checked_transition_history_input is None
        and not storage_migration_events
        # The official-consolidation parent is still adjusted through the
        # compatibility map/migration path. The raw legal-PIT parent history
        # is the arm that uses the verified required-finish compiler.
        and materialization_mode == "legal_pit"
        and (
            parent_checked_history_composition is not None
            or parent_ordinary_history_composition is not None
        )
    ):
        admitted_parent_history = admit_history_compile_input(
            entry="compile_timelines_ex",
            checked_history_composition=parent_checked_history_composition,
            checked_history_composition_expected_population=parent_checked_history_expected_population,
            ordinary_history_composition=parent_ordinary_history_composition,
            ordinary_history_composition_expected_population=parent_ordinary_history_expected_population,
            parent_composition_receiving_input=parent_composition_receiving_input,
        )
        if type(admitted_parent_history) is OrdinaryCompositionCompileInput:
            required_parent_history = admitted_parent_history
        elif type(admitted_parent_history) is TimelineParentCheckedCompositionRelation:
            required_parent_history = admitted_parent_history
        else:
            raise TypeError("FI raw parent history did not admit its complete parent mode")
        compiled_absence = compile_verified_parent_timelines(
            base_ir,
            lo_ops,
            parent_receiving_input=parent_composition_receiving_input,
            history_input=required_parent_history,
            base_date=base_date,
            base_enacted_date=_base_enacted_date,
            label_norm=fi_label_norm,
            label_normalization_policy_id=(
                _FI_LABEL_NORMALIZER_NAME
                if genesis_initial_history is not None
                else None
            ),
            temporal_events=resolved_temporal_events,
            migration_events=storage_migration_events,
        )
        preview_raw_timelines = dict(compiled_absence.timelines)
        preview_timeline_issues = compiled_absence.issues
    preview_cache_key: tuple[object, ...] | None = None
    preview_cache = (
        fold_backfill_preview_cache
        if (
            fold_backfill_preview_cache is not None
            and checked_transition_history_input is None
            and compiled_absence is None
        )
        else None
    )
    if preview_raw_timelines is None and preview_cache is not None:
        preview_cache_key = (
            "fold_backfill_preview_raw_timelines",
            statute_id,
            _base_enacted_date,
            _timeline_preview_input_digest(
                base_ir,
                lo_ops,
                resolved_temporal_events,
            ),
            prefix_migration_event_signatures(migration_events),
        )
        cached = preview_cache.get(preview_cache_key)
        cached_issues = preview_cache.get((*preview_cache_key, "issues"))
        if isinstance(cached, dict):
            preview_raw_timelines = cast(
                dict[LegalAddress, ProvisionTimeline],
                cached,
            )
            if isinstance(cached_issues, tuple) and all(
                isinstance(issue, TimelineIssue)
                for issue in cached_issues
            ):
                preview_timeline_issues = cast(
                    tuple[TimelineIssue, ...],
                    cached_issues,
                )
    if preview_raw_timelines is None:
        compiled_absence = compile_timelines_ex(
            base_ir,
            lo_ops,
            base_date=base_date,
            base_enacted_date=_base_enacted_date,
            label_norm=fi_label_norm,
            label_normalization_policy_id=(
                _FI_LABEL_NORMALIZER_NAME
                if genesis_initial_history is not None
                else None
            ),
            temporal_events=resolved_temporal_events,
            migration_events=storage_migration_events,
            checked_transition_history_input=checked_transition_history_input,
            genesis_initial_history=genesis_initial_history,
            parent_composition_receiving_input=parent_composition_receiving_input,
            checked_history_composition=parent_checked_history_composition,
            checked_history_composition_expected_population=(
                parent_checked_history_expected_population
            ),
            ordinary_history_composition=parent_ordinary_history_composition,
            ordinary_history_composition_expected_population=(
                parent_ordinary_history_expected_population
            ),
        )
        preview_raw_timelines = compiled_absence.timelines
        preview_timeline_issues = compiled_absence.issues
        if preview_cache is not None and preview_cache_key is not None:
            preview_cache[preview_cache_key] = preview_raw_timelines
            preview_cache[(*preview_cache_key, "issues")] = preview_timeline_issues

    if not build_full_products:
        # A cached fold preview cannot supply canonical compile evidence.
        if compiled_absence is None:
            compiled_absence = compile_timelines_ex(
                base_ir,
                lo_ops,
                base_date=base_date,
                base_enacted_date=_base_enacted_date,
                label_norm=fi_label_norm,
                label_normalization_policy_id=(
                    _FI_LABEL_NORMALIZER_NAME
                    if genesis_initial_history is not None
                    else None
                ),
                temporal_events=resolved_temporal_events,
                migration_events=storage_migration_events,
                checked_transition_history_input=checked_transition_history_input,
                genesis_initial_history=genesis_initial_history,
                parent_composition_receiving_input=parent_composition_receiving_input,
                checked_history_composition=parent_checked_history_composition,
                checked_history_composition_expected_population=(
                    parent_checked_history_expected_population
                ),
                ordinary_history_composition=parent_ordinary_history_composition,
                ordinary_history_composition_expected_population=(
                    parent_ordinary_history_expected_population
                ),
            )
        if compiled_absence.absence_admission_context is None:
            raise RuntimeError("FI timeline compile did not emit absence admission context")
        receiving_subject = None
        if type(compiled_absence) is VerifiedTimelineCompilation:
            if parent_composition_receiving_input is None:
                raise RuntimeError(
                    "FI verified parent compile lost separately retained original custody"
                )
            # Reduced products still serve the selected-state route.  Run the
            # same owning receiver once so that route receives the checked
            # full-base/map subject rather than falling back to a fold preview.
            reduced_materialization = materialize_verified_parent_pit_ex(
                compiled_absence,
                parent_composition_receiving_input,
                as_of,
                base=base_ir,
                query_type=query_type,
                label_norm=fi_label_norm,
                expires_as_of=expires_as_of,
            )
            receiving_subject = reduced_materialization.receiving_subject
        products = ReplayProducts(
            replay_fold_state=replay_fold_state,
            materialized_state=replay_fold_state,
            timelines=None,
            absence_admission_context=compiled_absence.absence_admission_context,
            required_effect_influence_account=compiled_absence.required_effect_influence_account,
            verified_parent_receiving_subject=receiving_subject,
            materialized_timeline_population=(
                _build_fi_materialized_timeline_population_projection(
                    statute_id=statute_id,
                    timelines=None,
                    migration_events=migration_events,
                    materialization_spec=None,
                    query_type=query_type,
                    as_of=as_of,
                    pit_input_source="unavailable",
                    pit_input_adjustment="none",
                )
            ),
            temporal_events=resolved_temporal_events,
            migration_events=migration_events,
            source_effects=source_effects,
            effect_relations=effect_relations,
            effect_lifecycle_events=effect_lifecycle_events,
            dropped_cited_version_snapshots=cited_version_snapshot_drops,
            materialization_issues=compiled_absence.issues,
            materialization_spec=None,
            source_adjudication=source_adjudication,
        )
        if timeline_compilation_out is not None:
            timeline_compilation_out.append(
                _verified_history_for_private_sink(compiled_absence)
            )
        if require_timeline_safety_audits:
            # A privately built selected-state product is still a served
            # product. Run the fold-authority audit and the FI safe-op guard
            # even though the full PIT product is not built; otherwise a
            # payload-less replacement or a fold-authority residual could be
            # selected without the guard ever observing it.
            fold_audit = audit_fold_timeline_authority(
                lo_ops=lo_ops,
                replay_fold_ir=replay_fold_state.ir,
                base_ir=ctx.base_ir,
                base_statute_id=statute_id,
                base_title=ctx.title,
                migration_events=storage_migration_events,
                as_of=as_of,
                temporal_events=resolved_temporal_events,
                base_enacted_date=_base_enacted_date,
                preview_raw_timelines=preview_raw_timelines,
                preview_timeline_issues=preview_timeline_issues,
                preview_rekeyed_timelines_cache=fold_backfill_preview_cache,
            )
            _assert_finland_timeline_safe_ops(lo_ops)
            if fold_audit.residuals:
                products = dc_replace(
                    products,
                    fold_timeline_authority_residuals=fold_audit.residuals,
                )
        return products

    fold_timeline_authority = audit_fold_timeline_authority(
        lo_ops=lo_ops,
        replay_fold_ir=replay_fold_state.ir,
        base_ir=ctx.base_ir,
        base_statute_id=statute_id,
        base_title=ctx.title,
        migration_events=storage_migration_events,
        as_of=as_of,
        temporal_events=resolved_temporal_events,
        base_enacted_date=_base_enacted_date,
        preview_raw_timelines=preview_raw_timelines,
        preview_timeline_issues=preview_timeline_issues,
        preview_rekeyed_timelines_cache=fold_backfill_preview_cache,
    )
    _assert_finland_timeline_safe_ops(lo_ops)
    if type(compiled_absence) is VerifiedTimelineCompilation:
        raw_timelines = dict(compiled_absence.timelines)
        timelines = raw_timelines
    else:
        raw_timelines = fold_timeline_authority.raw_timelines
        timelines = fold_timeline_authority.rekeyed_timelines
        raw_timelines = _strip_expression_projection_from_timelines(raw_timelines)
        timelines = _strip_expression_projection_from_timelines(timelines)
    bridge_classification = _classify_finland_lineage_bridge(
        raw_timelines,
        storage_migration_events,
        as_of=as_of,
    )
    lineage_decision = _select_pit_lineage_inputs(
        raw_timelines,
        timelines,
        storage_migration_events,
        as_of=as_of,
        bridge_classification=bridge_classification,
    )
    materialize_timelines = lineage_decision.timelines
    if type(compiled_absence) is VerifiedTimelineCompilation:
        materialize_timelines = raw_timelines
    # The absence context is the out-product of the same compile-owned
    # operation population.  Lineage-projected rows deliberately do not mint
    # replacement write authority; only native compile addresses remain
    # admissible in this bounded sourced-repeal seam.  When the fold preview
    # had to compile, reuse that compile_timelines_ex result instead of
    # compiling the same population a second time.
    if compiled_absence is None:
        compiled_absence = compile_timelines_ex(
            base_ir,
            lo_ops,
            base_date=base_date,
            base_enacted_date=_base_enacted_date,
            label_norm=fi_label_norm,
            label_normalization_policy_id=(
                _FI_LABEL_NORMALIZER_NAME
                if genesis_initial_history is not None
                else None
            ),
            temporal_events=resolved_temporal_events,
            migration_events=storage_migration_events,
            checked_transition_history_input=checked_transition_history_input,
            genesis_initial_history=genesis_initial_history,
            parent_composition_receiving_input=parent_composition_receiving_input,
            checked_history_composition=parent_checked_history_composition,
            checked_history_composition_expected_population=(
                parent_checked_history_expected_population
            ),
            ordinary_history_composition=parent_ordinary_history_composition,
            ordinary_history_composition_expected_population=(
                parent_ordinary_history_expected_population
            ),
        )
    if compiled_absence.absence_admission_context is None:
        raise RuntimeError("FI timeline compile did not emit absence admission context")
    absence_admission_context = compiled_absence.absence_admission_context
    pit_input_adjustment: Literal[
        "none", "oracle_reflected_section_versions"
    ] = "none"
    if oracle_reflected_section_versions:
        adjusted_timelines = _retain_oracle_reflected_section_temporary_versions(
            materialize_timelines,
            oracle_reflected_section_versions=oracle_reflected_section_versions,
        )
        if adjusted_timelines != materialize_timelines:
            pit_input_adjustment = "oracle_reflected_section_versions"
        materialize_timelines = adjusted_timelines
    materialization_spec = MaterializationSpec(
        as_of=as_of, query_type=query_type, label_normalizer=_FI_LABEL_NORMALIZER_NAME,
        bridge_classification=bridge_classification, lineage_plan=lineage_decision.lineage_plan,
        lineage_reason=cast(Literal["default_migration_projection", "native_rebirth_after_renumber",
            "leaf_stable_scope_renumber", "destination_occupancy_collision", "scope_changing_migration_fallback"],
            lineage_decision.reason), pit_input_adjustment=pit_input_adjustment,
    )
    if type(compiled_absence) is VerifiedTimelineCompilation:
        if parent_composition_receiving_input is None:
            raise RuntimeError("FI verified parent query lost separately retained original custody")
        # Oracle reflection and migration rekey are projections of this compile.
        # Nonempty migrations never reach it: the verified entry refuses them,
        # and the fold rekey remains the projection on that other route.
        if pit_input_adjustment == "oracle_reflected_section_versions":
            timelines = materialize_timelines
        elif storage_migration_events:
            timelines = _rekey_timelines_with_migration_events(
                raw_timelines,
                storage_migration_events,
                as_of=as_of,
            )
        materialization_result = materialize_verified_parent_pit_ex(
            compiled_absence,
            parent_composition_receiving_input,
            as_of,
            base=base_ir,
            query_type=query_type,
            label_norm=fi_label_norm,
            expires_as_of=expires_as_of,
            presentation_context_root=_fi_timeline_presentation_context(
                statute_id=statute_id, timelines=compiled_absence.timelines,
                migration_events=migration_events, materialization_spec=materialization_spec,
                query_type=query_type, as_of=as_of, pit_input_source=lineage_decision.timeline_source,
                pit_input_adjustment=pit_input_adjustment,
            )[0],
        )
    else:
        materialization_result = materialize_compiled_pit_ex(
            compiled_absence,
            as_of,
            base=base_ir,
            query_type=query_type,
            label_norm=fi_label_norm,
            expires_as_of=expires_as_of,
            lineage_plan=lineage_decision.lineage_plan,
            timelines=materialize_timelines,
        )
    receiving_subject = (
        materialization_result.receiving_subject
        if type(compiled_absence) is VerifiedTimelineCompilation
        else None
    )
    if type(compiled_absence) is VerifiedTimelineCompilation:
        if receiving_subject is None:
            # A compatibility/guard probe may deliberately return an
            # unchecked materialization without this custody.  Keep its PIT
            # stage as diagnostic evidence, but do not expose the compiler or
            # lineage map as a serving product; the selected-state receiver
            # gate also refuses this modern parent.
            timelines = None
            materialization_spec = None
        else:
            # The modern parent product is served from the receiver-owned
            # immutable snapshot.  Do not replace it with a fold/lineage map
            # at this downstream boundary.
            timelines = dict(receiving_subject.serving_timelines)
    # StageResult-endgame: surface the materialization coverage account as the
    # canonical typed carrier so the certificate dossier can ROUTE it (instead of
    # the plain path discarding everything but the statute). Built from the SAME
    # MaterializationResult — no re-materialization, byte-identical value path.
    materialization_stage = materialization_result_to_stage_account(
        materialization_result,
        compilation_issues=fold_timeline_authority.timeline_issues,
    )
    if materialization_result.materialization_status == "degraded_missing_scope":
        # Preserve the historical materialize_pit() contract: missing PIT scope is
        # a hard error, not a silently degraded materialization. The explicit
        # degradation result is now carried into ReplayProducts instead of thrown
        # away on the normal path.
        raise ValueError(
            "materialize_pit requires explicit scope when PIT selection is degraded "
            f"by missing {materialization_result.required_dimensions!r}; use "
            "materialize_pit_ex() for an explicit degradation result."
        )
    pit = materialization_result.statute
    materialized_state = replay_fold_state.with_ir(pit.body)
    materialized_state = materialized_state.with_ir(
        _strip_redundant_paragraph_label_prefixes_ir(
            _strip_standalone_subsection_item_prefixes_ir(materialized_state.ir)
        )
    )
    editorial_repeal_notice_substring_witnesses: list[
        EditorialRepealNoticeSubstringWitness
    ] = []
    vts_repeal_placeholder_projection_proofs = (
        _prove_vts_repeal_placeholder_projections(
            tombstones=materialization_result.tombstones,
            legal_operations=lo_ops,
        )
    )
    if synthesize_repeal_placeholders:
        materialized_state = materialized_state.with_ir(
            _restore_replay_fold_repeal_placeholders(
                materialized_state.ir,
                replay_fold_state.ir,
                projection_proofs=vts_repeal_placeholder_projection_proofs,
                tombstones=materialization_result.tombstones,
                witness_sink=editorial_repeal_notice_substring_witnesses,
            )
        )
    materialized_state = materialized_state.with_ir(
        _reconcile_materialized_fold_hcontainer_sections(
            materialized_state.ir,
            replay_fold_state.ir,
        )
    )
    # Sort labeled children back into canonical order.  PIT materialization can
    # produce out-of-order siblings (e.g. paragraphs within a subsection) for
    # the same reason the replay fold can — amendment ops insert at arbitrary
    # positions and materialize_pit preserves that order.
    materialized_state = materialized_state.with_ir(
        _canonicalize_section_shell_order(_resort_children(materialized_state.ir))
    )
    if synthesize_repeal_placeholders and repeal_placeholder_normalizer is not None:
        materialized_state = materialized_state.with_ir(
            cast(IRNode, repeal_placeholder_normalizer(materialized_state.ir))
        )
    materialized_state = _strip_expression_projection_from_replay_state(
        materialized_state
    )

    materialized_timeline_population = (
        materialization_result.raw_query_observation
        if type(compiled_absence) is VerifiedTimelineCompilation else
        _build_fi_materialized_timeline_population_projection(
            statute_id=statute_id,
            timelines=materialize_timelines,
            migration_events=migration_events,
            materialization_spec=materialization_spec,
            query_type=query_type,
            as_of=as_of,
            pit_input_source=lineage_decision.timeline_source,
            pit_input_adjustment=pit_input_adjustment,
        )
    )

    products = ReplayProducts(
        replay_fold_state=replay_fold_state,
        materialized_state=materialized_state,
        timelines=timelines,
        absence_admission_context=absence_admission_context,
        required_effect_influence_account=(
            compiled_absence.required_effect_influence_account
        ),
        verified_parent_receiving_subject=receiving_subject,
        materialized_timeline_population=materialized_timeline_population,
        temporal_events=resolved_temporal_events,
        migration_events=migration_events,
        source_effects=source_effects,
        effect_relations=effect_relations,
        effect_lifecycle_events=effect_lifecycle_events,
        fold_timeline_authority_residuals=fold_timeline_authority.residuals,
        editorial_repeal_notice_substring_witnesses=tuple(
            editorial_repeal_notice_substring_witnesses
        ),
        vts_repeal_placeholder_projection_proofs=(
            vts_repeal_placeholder_projection_proofs
        ),
        dropped_cited_version_snapshots=cited_version_snapshot_drops,
        materialization_issues=(
            *fold_timeline_authority.timeline_issues,
            *materialization_result.issues,
        ),
        materialization_coverage=materialization_result.certificate,
        tombstones=materialization_result.tombstones,
        materialization_stage=materialization_stage,
        materialization_spec=materialization_spec,
        source_adjudication=source_adjudication,
    )
    if timeline_compilation_out is not None:
        timeline_compilation_out.append(
            _verified_history_for_private_sink(compiled_absence)
        )
    return products


def validate_replay_products(
    ctx: "StatuteContext",
    products: ReplayProducts,
    *,
    statute_id: str,
    deep_materialization_check: bool = False,
) -> list[str]:
    """Return replay/materialization product invariant violations."""
    if type(statute_id) is not str or not statute_id:
        raise TypeError("statute_id must be exact non-empty canonical work identity")
    violations: list[str] = []

    if products.timelines is None and products.materialization_spec is not None:
        violations.append("materialization_spec_without_timelines")
    if products.timelines is not None and products.materialization_spec is None:
        violations.append("timelines_without_materialization_spec")
    if products.selected_legal_state_occupancy is not None:
        from lawvm.core.address_occupancy_materialization import (
            AddressOccupancyMaterializationCompleted,
        )
        from lawvm.core.selected_legal_state_cut import MaterializationCompleted

        occupancy = products.selected_legal_state_occupancy
        if type(occupancy) is AddressOccupancyMaterializationCompleted:
            if products.selected_legal_state_occupancy_check_violations:
                violations.append(
                    "selected_legal_state_occupancy_check_failed"
                )
            served = products.selected_legal_state
            if type(served) is AddressOccupancyMaterializationCompleted and served != occupancy:
                violations.append("selected_legal_state_occupancy_diverges")
            if (
                type(served) is MaterializationCompleted
                and occupancy.value.positive.value_root
                != served.value.value_root
            ):
                violations.append(
                    "selected_legal_state_occupancy_positive_diverges"
                )

    if products.replay_fold_state.ir.kind is not IRNodeKind.BODY:
        violations.append(f"replay_fold_not_body:{products.replay_fold_state.ir.kind}")
    if products.materialized_state.ir.kind is not IRNodeKind.BODY:
        violations.append(f"materialized_not_body:{products.materialized_state.ir.kind}")

    for violation in check_invariants(products.replay_fold_state.ir):
        violations.append(f"replay_fold_tree:{violation}")
    for violation in check_invariants(products.materialized_state.ir):
        violations.append(f"materialized_tree:{violation}")
    base_final_provisions_labels = base_final_provisions_section_labels(ctx.base_ir)
    violations.extend(
        fi_product_tree_invariant_messages(
            products.replay_fold_state.ir,
            _FI_REPLAY_FOLD_MIXED_HIERARCHY_PROFILE,
            base_final_provisions_labels=base_final_provisions_labels,
        )
    )
    violations.extend(
        fi_product_tree_invariant_messages(
            products.materialized_state.ir,
            _FI_MATERIALIZED_MIXED_HIERARCHY_PROFILE,
            base_final_provisions_labels=base_final_provisions_labels,
        )
    )
    violations.extend(
        _fi_label_collision_invariant_messages(
            products.replay_fold_state.ir,
            surface="replay_fold_tree",
        )
    )
    violations.extend(
        _fi_label_collision_invariant_messages(
            products.materialized_state.ir,
            surface="materialized_tree",
        )
    )

    # Check for temporary_unresolved versions — these represent VÄLIAIKAINEN
    # amendments with no parseable expiry date and are a product-level degradation
    # signal worth surfacing to callers.
    if products.timelines is not None:
        for tl in products.timelines.values():
            for ver in tl.versions:
                if ver.variant_kind == "temporary_unresolved":
                    violations.append("temporal_unresolved_temporary_expiry")
                    break
            else:
                continue
            break

    if deep_materialization_check and products.timelines is not None:
        from lawvm.core.timeline import materialize_pit

        base_ir = IRStatute(
            statute_id=statute_id,
            title=ctx.title,
            body=ctx.base_ir,
        )
        spec = products.materialization_spec
        if spec is None:
            violations.append("deep_materialization_check_without_spec")
        elif spec.lineage_plan.mode == _FI_LINEAGE_MODE_RAW_WITH_MIGRATIONS:
            # Finland exposes current-address timelines after replay-owned
            # migrations are projected. Re-materializing from those already-
            # rekeyed timelines would double-apply scope-changing move
            # semantics and drift from the canonical PIT path, which instead
            # materializes from raw lineage plus explicit migration events.
            pass
        elif products.required_effect_influence_account is not None:
            violations.append(
                "deep_materialization_check_drops_required_effect_influence"
            )
        else:
            remat = materialize_pit(
                products.timelines,
                as_of=spec.as_of,
                base=base_ir,
                query_type=spec.query_type,
                label_norm=fi_label_norm,
                lineage_plan=spec.lineage_plan,
                admission_context=products.absence_admission_context,
            )
            remat = dc_replace(remat, body=_resort_children(remat.body))
            if products.vts_repeal_placeholder_projection_proofs or products.tombstones:
                remat = dc_replace(
                    remat,
                    body=_restore_replay_fold_repeal_placeholders(
                        remat.body,
                        products.replay_fold_state.ir,
                        projection_proofs=(
                            products.vts_repeal_placeholder_projection_proofs
                        ),
                        tombstones=products.tombstones,
                    ),
                )
            lhs = irnode_to_text(remat.body)
            rhs = irnode_to_text(products.materialized_state.ir)
            if lhs != rhs:
                violations.append("materialized_state_drift_from_timelines")

    return violations


__all__ = [
    "FI_ITEM_REPEAL_PLACEHOLDER_PROJECTION_RULE_ID",
    "FI_MIGRATION_STORAGE_PROJECTION_RULE_ID",
    "FI_SELECTED_LEGAL_STATE_PIT_INPUT_SOURCE_POLICY_ID",
    "FI_SELECTED_LEGAL_STATE_PRODUCT_PROFILE_ID",
    "FI_VTS_REPEAL_PLACEHOLDER_PROJECTION_RULE_ID",
    "FI_MATERIALIZED_TIMELINE_POPULATION_RULE_ID",
    "FI_MATERIALIZED_TIMELINE_POPULATION_SCHEMA",
    "FiMaterializedTimelinePopulationProjection",
    "FiSourceCompilationStage",
    "FiSourceCompilationProduct",
    "MaterializationSpec",
    "PrivateHistoryVerifiedCompilationUnavailableRefusal",
    "ReplayProducts",
    "VtsRepealPlaceholderProjectionProof",
    "build_replay_products",
    "validate_replay_products",
    "fi_label_norm",
    "fi_slot_identity_norm",
    "selected_legal_state_materialization_stage",
    "selected_legal_state_timeline_population_projection",
    "_MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR",
]
