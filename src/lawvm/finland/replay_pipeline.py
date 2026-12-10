"""Explicit replay-plan stages for the Finnish frontend."""
import datetime as dt
import hashlib
from collections.abc import Iterable, Mapping, MutableMapping
from dataclasses import dataclass, replace as dataclasses_replace
from typing import TYPE_CHECKING, Any, Literal
from collections.abc import Callable

from lxml import etree

if TYPE_CHECKING:
    from lawvm.finland.process_frontend_normalization import FrontendNormalizationCapture
    from lawvm.finland.source_compilation_plan.handoff_bundle import (
        FinlandSelectedFamilyProcessHandoffBundle,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandSourceFormulaOccurrenceAccount,
    )
    from lawvm.finland.amendment_source_unit.selected_unit_partition import (
        FinlandSourcePartitionResult,
    )
    from lawvm.core.source_read_result import SourceReadResult
    from lawvm.core.stage_result import StageResult
    from lawvm.finland.replay_products import FiSourceCompilationStage
    from lawvm.finland.ops import ResolvedOp
    from lawvm.finland.process_acquisition import FiSourceWitnessProjection
    from lawvm.finland.source_group_binding import FiSourceGroupBinding
    from lawvm.finland.ordinary_candidate_population import (
        FiOrdinaryCandidateDossierResult,
    )
    from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
        OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0,
        SourceGroupBindingUnavailable,
    )
    from lawvm.finland.fi_local_execution_admission import (
        FiLocalCommitResult,
        FiMainFoldPublicationResult,
    )
    from lawvm.finland.promotion_apply_occurrence import (
        FiPromotionApplyOccurrence,
        FiPromotionApplyTerminalResidual,
    )
    from lawvm.finland.ordinary_apply_subject_crosswalk import (
        FiOrdinaryApplySubjectCrosswalkRejection,
    )
    from lawvm.finland.fi_creation_population import (
        FiCreationApplyObservation,
        FiCreationCanonicalMember,
    )
    from lawvm.finland.replay_request import FiReplayEvidenceInputs
    from lawvm.finland.process_result_builder import (
        FinlandCheckedTransitionHistoryProcessEvidence,
        FinlandCompositionProcessEvidence,
        FinlandProcessPhaseResult,
    )
    from lawvm.finland.source_formula_carriage import (
        FinlandSourceFormulaOccurrenceResult,
    )
    from lawvm.core.timeline_results import TimelineCheckedTransitionHistoryInputAccount
    from lawvm.core.timeline_results import TimelineHistoryCompositionExpectedWave
    from lawvm.core.timeline_results import TimelineParentCompositionReceivingInput
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentCompositionReceivingCandidate,
        FinlandParentCompositionReceivingDisagreement,
        FinlandParentFinalizationObservation,
        FinlandParentSourceInvocationSubject,
        FinlandParentSourcePlanSlot,
        FinlandParentSourcePopulation,
        FinlandParentSourceProcessTerminal,
        FinlandParentSourceTerminalKind,
    )
    from lawvm.finland.checked_transition_history_ingress_check import (
        FinlandParentCompositionReceivingCheckResult,
    )
    from lawvm.finland.process_request import _ReplayParentSourceFormulaRoute

from lawvm.corpus_store import CorpusStore
from lawvm.core.ir import IRNode
from lawvm.core.effect_lifecycle import (
    EffectLifecycleEvent,
    EffectRef,
    EffectRelation,
    append_unique_effect_lifecycle_events,
    append_unique_effect_refs,
    append_unique_effect_relations,
)
from lawvm.core.compile_result import SourcePathology
from lawvm.core.frozen_values import FrozenDiagnosticValue, require_frozen_diagnostic_mapping
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.provenance import MigrationEvent
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    OwnedStateSnapshots,
)
from lawvm.core.regex_recognition_coverage import RegexRecognitionCoverage
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.phase_result import Finding, OBLIGATION_ROLE, OBSERVATION_ROLE, PhaseResult
from lawvm.core.replay_contracts import (
    ReplayCheckpoint,
    ReplayCheckpointCallback,
    ReplayCheckpointSignalOffsets,
    ReplaySignalRange,
)
from lawvm.core.tree_ops import TreeInvariantViolation, iter_tree_invariant_violations
from lawvm.core.tree_ops import resort_children as _resort_children
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.finland.amendment_selection import (
    AmendmentSelectionResolutionLike,
    AmendmentSelectionResolution,
    AmendmentSourcePathology,
)
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.chapter_seed import ChapterSeedDiagnostic
from lawvm.finland.empty_trailing_chapter_adoption import (
    adopt_empty_trailing_chapter_flat_sections,
)
from lawvm.finland.op_provenance import (
    ConfidenceTier,
    Recovered,
    RecognizerId,
    RecoverySurface,
    serialize_provenance,
)
from lawvm.finland.effect_lifecycle_signals import EffectLifecycleOverride
from lawvm.finland.future_repeal_prescan import (
    PreScanRepealDiagnostic,
    PreScanRepealTargetsRequest,
    PreScanRepealTargetsSinks,
)
from lawvm.finland.helpers import _fi_label_postprocessor, _parse_iso_date
from lawvm.finland.language import FinlandExpressionLanguage
from lawvm.finland.compiler_source_selection.construct_process_handoff import (
    construct_selected_compiler_source_process_handoff,
)
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import (
    FinlandProcessPhaseResult,
    ProcessAmendmentSinks,
)
from lawvm.finland.fi_substitutions_occurrence import FI_DRAFT_AMENDING_WORK_ID
from lawvm.finland.replay_capture import (
    ReplayCaptureRequest,
    ReplayProjectionFailure,
    project_replay_list,
    resolve_replay_capture_sinks,
)
from lawvm.finland.restructure_plan import StructuralTransformPlan
from lawvm.finland.source_model import SourceMetadataSeed
from lawvm.finland.effective_date_authority import (
    EffectiveDateAuthorityProjectionError,
    restore_fixed_entry_into_force_qualification,
)
from lawvm.finland.corrigendum import (
    BaseSourceCorrectionApplication,
    BaseSourceCorrectionDisposition,
    apply_base_source_corrections,
    restore_amendment_source_correction_evidence,
)
from lawvm.finland.vts import VtsSkippedTarget, VtsSourceDiagnostic

from lawvm.finland.replay_findings import build_tree_invariant_finding
from lawvm.finland.statute import ReplayState, StatuteContext, _serialize_text_node as _serialize_text
from lawvm.finland.expression_lane import (
    ExpressionLaneSourceMissing,
    ExpressionStructureProjection,
    FinlandExpressionLane,
    FinlandExpressionSourceGap,
    FinlandExpressionSourcePair,
    require_expression_source_reader,
)
from lawvm.finland.source_normalize import SourceNormalizationProfile

def _source_pathology_detail(values: Mapping[str, Any]) -> Mapping[str, FrozenDiagnosticValue]:
    """Validate replay-owned pathology detail before crossing the core waist."""

    return require_frozen_diagnostic_mapping(values, path="SourcePathology.detail")
from lawvm.finland.statute_id import (
    bind_fi_base_work_identity,
    engine_statute_id,
    looks_like_statute_id,
)


@dataclass(frozen=True)
class ReplayPlan:
    """Typed plan for replaying one Finnish parent statute."""

    parent_id: str
    replay_mode: Literal["official_consolidation", "legal_pit"]
    replay_profile: Any
    ctx: StatuteContext
    initial_state: ReplayState
    amendment_records: list[dict[str, Any]]
    amendment_ids: list[str]
    cutoff_date: Any
    oracle_version_amendment_id: str
    oracle_suspect: str
    base_source_correction: BaseSourceCorrectionApplication | None = None
    amendment_selection_residuals: tuple[AmendmentSourcePathology, ...] = ()
    # Observations about OPTIONAL data inputs the plan was built without.
    data_input_findings: tuple[Finding, ...] = ()
    expression_lane: FinlandExpressionLane | None = None
    base_expression_source_pair: FinlandExpressionSourcePair | None = None
    # Evidence-only raw payload IR captured before FI structure is projected
    # onto the selected expression.  The legal-state ``ctx.base_ir`` remains
    # the projected FI-structure/SV-text tree; this carrier lets later
    # comparison accounting cite the authentic payload shape without
    # reparsing source bytes behind the typed source waist.
    base_expression_payload_source_ir: IRNode | None = None
    base_expression_structure_projection: ExpressionStructureProjection | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class _ParentSourceProcessOffsets:
    """Run-local append positions for one source's actual process return."""

    operation_start: int
    failed_op_start: int
    mutation_event_start: int
    write_audit_start: int
    write_receipt_start: int
    temporal_event_start: int
    migration_event_start: int
    expected_wave_start: int
    checked_wave_start: int
    process_evidence_start: int
    source_formula_result_start: int


def _capture_parent_source_invocation_subject(
    request: ProcessAmendmentRequest,
    *,
    input_state: ImmutableIRStateSnapshot,
    input_revision: int,
) -> "FinlandParentSourceInvocationSubject":
    """Read the actual call operands from the request before the process runs."""

    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentSourceInvocationSubject,
    )

    slot = request.parent_source_slot
    if slot is None:
        raise RuntimeError(
            "FI_PARENT_SOURCE_INVOCATION_CUSTODY: a parent source slot was "
            "planned but the actual request carries none"
        )
    if request.state.revision != input_revision:
        raise RuntimeError(
            "FI_PARENT_SOURCE_INVOCATION_CUSTODY: the actual request state "
            "revision differs from the pre-call snapshot"
        )
    return FinlandParentSourceInvocationSubject(
        source_slot=slot,
        amendment_id=request.amendment_id,
        parent_id=request.parent_id,
        replay_mode=request.replay_mode,
        compiler_source_handoff=request.compiler_source_handoff,
        input_state=input_state,
        input_revision=input_revision,
    )


def _sv_label_postprocessor_for_expression_lane(
    lane: FinlandExpressionLane,
    default: Callable[[str, str], str],
) -> Callable[[str, str], str]:
    if lane.payload_language.value == "sv":
        # ``FinlandExpressionLane`` canonicalizes the Swedish structural
        # spellings in its compiler projection, so the ordinary FI label
        # postprocessor remains the single structural normalizer.
        return _fi_label_postprocessor
    return default


class BlockingAmendmentSelectionResiduals(ValueError):
    """The replay plan cannot omit amendments with unresolved ordering authority."""

    def __init__(self, residuals: tuple[AmendmentSourcePathology, ...]) -> None:
        self.residuals = residuals
        super().__init__(
            "blocking amendment-selection residuals prevent replay: "
            + " | ".join(
                f"{residual.amendment_id}:{residual.rule_id}"
                for residual in residuals
            )
        )


@dataclass(frozen=True, slots=True)
class StopBeforeReplayNotice:
    """User-facing diagnostic for a replay ``--before`` cutoff request."""

    raw_stop_before: str
    normalized_stop_before: str
    found_in_lineage: bool

    @property
    def message(self) -> str:
        if not self.found_in_lineage:
            return (
                f"WARNING: --before {self.raw_stop_before}: "
                "amendment not found in chain, ignoring"
            )
        return f"--before {self.raw_stop_before}: replay truncated before {self.normalized_stop_before}"


@dataclass(frozen=True, slots=True)
class ReplayLegacySignalDestinations:
    """Caller-owned projections kept outside replay-owned signal buffers.

    The legacy ``execute_replay_plan`` surface predates the typed request
    boundary and still accepts a collection of ``*_out`` lists.  Those lists
    are destinations only: replay must never read or append to them while it
    is compiling or applying amendments.  Keeping the references in this
    explicit carrier makes the terminal projection auditable without allowing
    them to become the working signal populations.
    """

    findings_out: list[Finding] | None = None
    source_pathologies_out: list[Any] | None = None
    elaboration_observations_out: list[Any] | None = None
    sparse_slot_bindings_out: list[Any] | None = None
    sparse_leftovers_out: list[Any] | None = None
    regex_recognition_coverage_out: list[Any] | None = None
    commencement_expiry_overrides_out: list[EffectLifecycleOverride] | None = None
    mutation_events_out: list[Any] | None = None
    write_audits_out: list[Any] | None = None
    write_receipts_out: list[Any] | None = None
    migration_events_out: list[MigrationEvent] | None = None
    temporal_events_out: list[Any] | None = None
    restructure_plans_out: list[Any] | None = None
    source_witness_projections_out: list["FiSourceWitnessProjection"] | None = None
    promotion_apply_occurrences_out: list["FiPromotionApplyOccurrence"] | None = None
    ordinary_apply_subject_crosswalk_rejections_out: list["FiOrdinaryApplySubjectCrosswalkRejection"] | None = None
    promotion_apply_terminal_residuals_out: list["FiPromotionApplyTerminalResidual"] | None = None
    fi_creation_observations_out: list["FiCreationApplyObservation"] | None = None
    fi_creation_canonical_members_out: list["FiCreationCanonicalMember"] | None = None

    def export(
        self,
        signals: ReplaySignalBuffers,
    ) -> tuple[ReplayProjectionFailure, ...]:
        """Append private signal populations to terminal destinations."""

        projections: tuple[tuple[list[Any] | None, list[Any], str], ...] = (
            (self.findings_out, signals.findings, "findings_out"),
            (self.source_pathologies_out, signals.source_pathologies, "source_pathologies_out"),
            (self.elaboration_observations_out, signals.elaboration_observations, "elaboration_observations_out"),
            (self.sparse_slot_bindings_out, signals.sparse_slot_bindings, "sparse_slot_bindings_out"),
            (self.sparse_leftovers_out, signals.sparse_leftovers, "sparse_leftovers_out"),
            (self.regex_recognition_coverage_out, signals.regex_recognition_coverages, "regex_recognition_coverage_out"),
            (self.commencement_expiry_overrides_out, signals.commencement_expiry_overrides, "commencement_expiry_overrides_out"),
            (self.mutation_events_out, signals.mutation_events, "mutation_events_out"),
            (self.write_audits_out, signals.write_audits, "write_audits_out"),
            (self.write_receipts_out, signals.write_receipts, "write_receipts_out"),
            (self.migration_events_out, signals.migration_events, "migration_events_out"),
            (self.temporal_events_out, signals.temporal_events, "temporal_events_out"),
            (self.restructure_plans_out, signals.restructure_plans, "restructure_plans_out"),
            (self.source_witness_projections_out, signals.source_witness_projections, "source_witness_projections_out"),
            (self.promotion_apply_occurrences_out, signals.promotion_apply_occurrences, "promotion_apply_occurrences_out"),
            (
                self.ordinary_apply_subject_crosswalk_rejections_out,
                signals.ordinary_apply_subject_crosswalk_rejections,
                "ordinary_apply_subject_crosswalk_rejections_out",
            ),
            (
                self.promotion_apply_terminal_residuals_out,
                signals.promotion_apply_terminal_residuals,
                "promotion_apply_terminal_residuals_out",
            ),
            (self.fi_creation_observations_out, signals.fi_creation_observations, "fi_creation_observations_out"),
            (
                self.fi_creation_canonical_members_out,
                signals.fi_creation_canonical_members,
                "fi_creation_canonical_members_out",
            ),
        )
        failures: list[ReplayProjectionFailure] = []
        for destination, values, destination_name in projections:
            if destination is not None:
                failure = project_replay_list(
                    destination,
                    values,
                    destination_name=destination_name,
                )
                if failure is not None:
                    failures.append(failure)
        return tuple(failures)


@dataclass(slots=True)
class ReplaySignalBuffers:
    """Mutable replay-run signals accumulated before final evidence projection.

    Checked-transition expectations and process evidence are distinct typed
    return streams. The expectations are captured from the accepted source and
    plan before the transition consumer; successful process results carry their
    exact bodies and independent receiving agreement. The run-local buffers
    transport those owned returns to product assembly and are not injectable
    observation sinks.
    """

    findings: list[Finding]
    source_pathologies: list[SourcePathology]
    elaboration_observations: list[dict[str, object]]
    sparse_slot_bindings: list[dict[str, object]]
    sparse_leftovers: list[dict[str, object]]
    regex_recognition_coverages: list[RegexRecognitionCoverage]
    commencement_expiry_overrides: list[EffectLifecycleOverride]
    mutation_events: list[ApplyMutationEvent]
    mutation_invariant_reports: list[Any]
    write_audits: list[ObservedWriteAudit]
    write_receipts: list[WriteReceipt]
    migration_events: list[MigrationEvent]
    temporal_events: list[Any]
    source_effects: list[EffectRef]
    effect_relations: list[EffectRelation]
    effect_lifecycle_events: list[EffectLifecycleEvent]
    restructure_plans: list[StructuralTransformPlan]
    # WAIST #6 carrier buffer: per-amendment canonical-op StageResult accounts
    # appended by ``compile_amendment_ops`` (via the process sinks). Aggregated at
    # replay assembly into ``ReplayProducts.canonical_op_stage``.
    canonical_op_stages: list["StageResult[list[ResolvedOp]]"]
    # Exact returned source-program owner: each producer stage is bound to
    # the amendment that emitted it before the aggregate account is built.
    source_compilation_stages: list["FiSourceCompilationStage"]
    source_group_binding_results: list[
        "StageResult[tuple[FiSourceGroupBinding, ...]] | SourceGroupBindingUnavailable"
    ]
    ordinary_candidate_dossiers: list[
        "FiOrdinaryCandidateDossierResult | OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0"
    ]
    source_witness_projections: list["FiSourceWitnessProjection"]
    # Exact per-amendment source-read accounts returned by the acquisition
    # waist.  This is immutable-result plumbing only; replay never consumes it.
    source_read_results: list["SourceReadResult"]
    checked_transition_history_expectations: list[
        "TimelineHistoryCompositionExpectedWave"
    ]
    checked_transition_history_evidence: list[
        "FinlandCheckedTransitionHistoryProcessEvidence"
    ]
    composition_process_evidence: list["FinlandCompositionProcessEvidence"]
    parent_source_formula_occurrence_results: list[
        "FinlandSourceFormulaOccurrenceResult"
    ]
    draft_local_transition_commits: list["FiLocalCommitResult"]
    draft_main_fold_publications: list["FiMainFoldPublicationResult"]
    promotion_apply_occurrences: list["FiPromotionApplyOccurrence"]
    ordinary_apply_subject_crosswalk_rejections: list[
        "FiOrdinaryApplySubjectCrosswalkRejection"
    ]
    promotion_apply_terminal_residuals: list[
        "FiPromotionApplyTerminalResidual"
    ]
    fi_creation_observations: list["FiCreationApplyObservation"]
    fi_creation_canonical_members: list["FiCreationCanonicalMember"]
    fi_creation_capture_enabled: bool
    parent_source_population: "FinlandParentSourcePopulation | None"
    parent_normalization_captures: list[FrontendNormalizationCapture | None]
    parent_source_terminals: list["FinlandParentSourceProcessTerminal"]
    parent_pre_process_state: ImmutableIRStateSnapshot | None
    parent_pre_process_revision: int | None
    parent_finalization_observation: "FinlandParentFinalizationObservation | None"
    parent_receiving_disagreement: (
        "FinlandParentCompositionReceivingDisagreement | None"
    )
    parent_receiving_check_result: (
        "FinlandParentCompositionReceivingCheckResult | None"
    )
    parent_receiving_candidate: (
        "FinlandParentCompositionReceivingCandidate | None"
    )
    parent_receiving_input: "TimelineParentCompositionReceivingInput | None"
    legacy_destinations: ReplayLegacySignalDestinations | None = None

    @classmethod
    def empty(cls) -> ReplaySignalBuffers:
        return cls(
            findings=[],
            source_pathologies=[],
            elaboration_observations=[],
            sparse_slot_bindings=[],
            sparse_leftovers=[],
            regex_recognition_coverages=[],
            commencement_expiry_overrides=[],
            mutation_events=[],
            mutation_invariant_reports=[],
            write_audits=[],
            write_receipts=[],
            migration_events=[],
            temporal_events=[],
            source_effects=[],
            effect_relations=[],
            effect_lifecycle_events=[],
            restructure_plans=[],
            canonical_op_stages=[],
            source_compilation_stages=[],
            source_group_binding_results=[],
            ordinary_candidate_dossiers=[],
            source_witness_projections=[],
            source_read_results=[],
            checked_transition_history_expectations=[],
            checked_transition_history_evidence=[],
            composition_process_evidence=[],
            parent_source_formula_occurrence_results=[],
            draft_local_transition_commits=[],
            draft_main_fold_publications=[],
            promotion_apply_occurrences=[],
            ordinary_apply_subject_crosswalk_rejections=[],
            promotion_apply_terminal_residuals=[],
            fi_creation_observations=[],
            fi_creation_canonical_members=[],
            fi_creation_capture_enabled=False,
            parent_source_population=None,
            parent_normalization_captures=[],
            parent_source_terminals=[],
            parent_pre_process_state=None,
            parent_pre_process_revision=None,
            parent_finalization_observation=None,
            parent_receiving_disagreement=None,
            parent_receiving_check_result=None,
            parent_receiving_candidate=None,
            parent_receiving_input=None,
            legacy_destinations=None,
        )

    @classmethod
    def from_legacy_sinks(
        cls,
        *,
        findings_out: list[Finding] | None = None,
        source_pathologies_out: list[Any] | None = None,
        elaboration_observations_out: list[Any] | None = None,
        sparse_slot_bindings_out: list[Any] | None = None,
        sparse_leftovers_out: list[Any] | None = None,
        regex_recognition_coverage_out: list[Any] | None = None,
        commencement_expiry_overrides_out: list[EffectLifecycleOverride] | None = None,
        mutation_events_out: list[Any] | None = None,
        write_audits_out: list[Any] | None = None,
        write_receipts_out: list[Any] | None = None,
        migration_events_out: list[MigrationEvent] | None = None,
        temporal_events_out: list[Any] | None = None,
        restructure_plans_out: list[Any] | None = None,
        source_witness_projections_out: list["FiSourceWitnessProjection"] | None = None,
        promotion_apply_occurrences_out: list["FiPromotionApplyOccurrence"] | None = None,
        ordinary_apply_subject_crosswalk_rejections_out: list["FiOrdinaryApplySubjectCrosswalkRejection"] | None = None,
        promotion_apply_terminal_residuals_out: list["FiPromotionApplyTerminalResidual"] | None = None,
        fi_creation_observations_out: list["FiCreationApplyObservation"] | None = None,
        fi_creation_canonical_members_out: list["FiCreationCanonicalMember"] | None = None,
    ) -> ReplaySignalBuffers:
        """Build private buffers and remember legacy destinations for export.

        The old adapter used to return lists backed directly by every
        ``*_out`` argument.  That made caller-owned evidence projections
        semantic inputs: pre-existing findings, receipts, or operations could
        contaminate replay and later amendments could mutate the caller's
        objects.  The adapter now owns every working list and performs one
        terminal append after the fold has returned (or failed).
        """

        return cls(
            findings=[],
            source_pathologies=[],
            elaboration_observations=[],
            sparse_slot_bindings=[],
            sparse_leftovers=[],
            regex_recognition_coverages=[],
            commencement_expiry_overrides=[],
            mutation_events=[],
            mutation_invariant_reports=[],
            write_audits=[],
            write_receipts=[],
            migration_events=[],
            temporal_events=[],
            source_effects=[],
            effect_relations=[],
            effect_lifecycle_events=[],
            restructure_plans=[],
            # Canonical stages are consumed by replay authorization and product
            # assembly, so this buffer must never alias a caller-owned sink.
            canonical_op_stages=[],
            source_compilation_stages=[],
            source_group_binding_results=[],
            ordinary_candidate_dossiers=[],
            source_witness_projections=[],
            source_read_results=[],
            checked_transition_history_expectations=[],
            checked_transition_history_evidence=[],
            composition_process_evidence=[],
            parent_source_formula_occurrence_results=[],
            draft_local_transition_commits=[],
            draft_main_fold_publications=[],
            promotion_apply_occurrences=[],
            ordinary_apply_subject_crosswalk_rejections=[],
            promotion_apply_terminal_residuals=[],
            fi_creation_observations=[],
            fi_creation_canonical_members=[],
            parent_source_population=None,
            parent_normalization_captures=[],
            parent_source_terminals=[],
            parent_pre_process_state=None,
            parent_pre_process_revision=None,
            parent_finalization_observation=None,
            parent_receiving_disagreement=None,
            parent_receiving_check_result=None,
            parent_receiving_candidate=None,
            parent_receiving_input=None,
            # Optional producers are selected by an explicit request policy,
            # never by the presence of a legacy destination.
            fi_creation_capture_enabled=False,
            legacy_destinations=ReplayLegacySignalDestinations(
                findings_out=findings_out,
                source_pathologies_out=source_pathologies_out,
                elaboration_observations_out=elaboration_observations_out,
                sparse_slot_bindings_out=sparse_slot_bindings_out,
                sparse_leftovers_out=sparse_leftovers_out,
                regex_recognition_coverage_out=regex_recognition_coverage_out,
                commencement_expiry_overrides_out=commencement_expiry_overrides_out,
                mutation_events_out=mutation_events_out,
                write_audits_out=write_audits_out,
                write_receipts_out=write_receipts_out,
                migration_events_out=migration_events_out,
                temporal_events_out=temporal_events_out,
                restructure_plans_out=restructure_plans_out,
                source_witness_projections_out=source_witness_projections_out,
                promotion_apply_occurrences_out=promotion_apply_occurrences_out,
                ordinary_apply_subject_crosswalk_rejections_out=(
                    ordinary_apply_subject_crosswalk_rejections_out
                ),
                promotion_apply_terminal_residuals_out=(
                    promotion_apply_terminal_residuals_out
                ),
                fi_creation_observations_out=fi_creation_observations_out,
                fi_creation_canonical_members_out=fi_creation_canonical_members_out,
            ),
        )

    def export_legacy_destinations(self) -> tuple[ReplayProjectionFailure, ...]:
        """Project private signal populations after execution has finished."""

        if self.legacy_destinations is not None:
            return self.legacy_destinations.export(self)
        return ()

    def process_sinks(
        self,
        *,
        compiled_ops_out: list[dict[str, object]] | None,
        lo_ops_out: list[Any] | None,
        failed_ops_out: list[Any] | None,
        migration_events_out: list[MigrationEvent] | None,
        temporal_events_out: list[Any] | None = None,
        draft_local_transition_commits_out: list["FiLocalCommitResult"] | None = None,
        draft_main_fold_publications_out: list["FiMainFoldPublicationResult"] | None = None,
        source_group_binding_results_out: list[
            "StageResult[tuple[FiSourceGroupBinding, ...]] | SourceGroupBindingUnavailable"
        ] | None = None,
        ordinary_candidate_dossiers_out: list[
            "FiOrdinaryCandidateDossierResult | OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0"
        ] | None = None,
        promotion_apply_occurrences_out: list["FiPromotionApplyOccurrence"] | None = None,
        ordinary_apply_subject_crosswalk_rejections_out: list["FiOrdinaryApplySubjectCrosswalkRejection"] | None = None,
        promotion_apply_terminal_residuals_out: list["FiPromotionApplyTerminalResidual"] | None = None,
        source_formula_occurrence_results_out: list[
            "FinlandSourceFormulaOccurrenceResult"
        ] | None = None,
        parser_operation_partition_results_out: list["FinlandSourcePartitionResult"] | None = None,
        normalization_capture_out: list[FrontendNormalizationCapture] | None = None,
        fi_creation_observations_out: list["FiCreationApplyObservation"] | None = None,
        fi_creation_canonical_members_out: list["FiCreationCanonicalMember"] | None = None,
    ) -> ProcessAmendmentSinks:
        if self.parent_source_population is not None:
            if type(source_formula_occurrence_results_out) is not list:
                raise TypeError(
                    "parent process requires its own source formula result list"
                )
            if source_formula_occurrence_results_out is self.parent_source_formula_occurrence_results:
                raise ValueError(
                    "parent process source formula results cannot alias the parent aggregate"
                )
            if source_formula_occurrence_results_out:
                raise ValueError(
                    "parent process source formula result list must start empty"
                )
        elif source_formula_occurrence_results_out is not None:
            raise ValueError(
                "source formula result list is owned only by a parent source process"
            )
        if self.parent_source_population is not None:
            if type(parser_operation_partition_results_out) is not list:
                raise TypeError("parent process requires its own parser partition result list")
            if parser_operation_partition_results_out:
                raise ValueError("parent parser partition result list must start empty")
        elif parser_operation_partition_results_out is not None:
            raise ValueError("parser partition result list is owned only by a parent source process")
        fi_creation_observation_sink = (
            (
                fi_creation_observations_out
                if fi_creation_observations_out is not None
                else self.fi_creation_observations
            )
            if self.fi_creation_capture_enabled
            else None
        )
        fi_creation_canonical_member_sink = (
            (
                fi_creation_canonical_members_out
                if fi_creation_canonical_members_out is not None
                else self.fi_creation_canonical_members
            )
            if self.fi_creation_capture_enabled
            else None
        )
        return ProcessAmendmentSinks(
            compiled_ops_out=compiled_ops_out,
            lo_ops_out=lo_ops_out,
            failed_ops_out=failed_ops_out,
            source_pathologies_out=self.source_pathologies,
            elaboration_observations_out=self.elaboration_observations,
            sparse_slot_bindings_out=self.sparse_slot_bindings,
            sparse_leftovers_out=self.sparse_leftovers,
            regex_recognition_coverage_out=self.regex_recognition_coverages,
            commencement_expiry_overrides_out=self.commencement_expiry_overrides,
            mutation_events_out=self.mutation_events,
            mutation_invariant_reports_out=self.mutation_invariant_reports,
            write_audits_out=self.write_audits,
            write_receipts_out=self.write_receipts,
            migration_events_out=migration_events_out,
            temporal_events_out=temporal_events_out,
            restructure_plans_out=self.restructure_plans,
            canonical_op_stages=self.canonical_op_stages,
            source_group_binding_results_out=source_group_binding_results_out,
            ordinary_candidate_dossiers_out=(
                ordinary_candidate_dossiers_out
                if ordinary_candidate_dossiers_out is not None
                else None
            ),
            source_witness_projections_out=self.source_witness_projections,
            source_read_results_out=self.source_read_results,
            draft_local_transition_commits_out=(
                draft_local_transition_commits_out
            ),
            draft_main_fold_publications_out=(
                draft_main_fold_publications_out
            ),
            promotion_apply_occurrences_out=(
                promotion_apply_occurrences_out
                if promotion_apply_occurrences_out is not None
                else self.promotion_apply_occurrences
            ),
            ordinary_apply_subject_crosswalk_rejections_out=(
                ordinary_apply_subject_crosswalk_rejections_out
                if ordinary_apply_subject_crosswalk_rejections_out is not None
                else self.ordinary_apply_subject_crosswalk_rejections
            ),
            promotion_apply_terminal_residuals_out=(
                promotion_apply_terminal_residuals_out
                if promotion_apply_terminal_residuals_out is not None
                else self.promotion_apply_terminal_residuals
            ),
            fi_creation_observations_out=fi_creation_observation_sink,
            fi_creation_canonical_members_out=fi_creation_canonical_member_sink,
            source_formula_occurrence_results_out=(
                source_formula_occurrence_results_out
                if self.parent_source_population is not None
                else None
            ),
            parser_operation_partition_results_out=parser_operation_partition_results_out,
            normalization_capture_out=normalization_capture_out,
        )


def _checkpoint_signal_counts(
    signals: ReplaySignalBuffers,
    *,
    compiled_ops_out: list[dict[str, object]] | None,
    lo_ops_out: list[Any] | None,
    failed_ops_out: list[Any] | None,
) -> ReplayCheckpointSignalOffsets:
    """Snapshot current stream lengths for a typed checkpoint boundary."""

    return ReplayCheckpointSignalOffsets(
        compiled_ops=ReplaySignalRange(
            end=len(compiled_ops_out) if compiled_ops_out is not None else 0
        ),
        legal_operations=ReplaySignalRange(
            end=len(lo_ops_out) if lo_ops_out is not None else 0
        ),
        failed_ops=ReplaySignalRange(
            end=len(failed_ops_out) if failed_ops_out is not None else 0
        ),
        canonical_op_stages=ReplaySignalRange(end=len(signals.canonical_op_stages)),
        findings=ReplaySignalRange(end=len(signals.findings)),
        source_pathologies=ReplaySignalRange(end=len(signals.source_pathologies)),
        write_audits=ReplaySignalRange(end=len(signals.write_audits)),
        write_receipts=ReplaySignalRange(end=len(signals.write_receipts)),
        migration_events=ReplaySignalRange(end=len(signals.migration_events)),
        temporal_events=ReplaySignalRange(end=len(signals.temporal_events)),
        source_effects=ReplaySignalRange(end=len(signals.source_effects)),
        effect_relations=ReplaySignalRange(end=len(signals.effect_relations)),
        effect_lifecycle_events=ReplaySignalRange(
            end=len(signals.effect_lifecycle_events)
        ),
    )


def _checkpoint_signal_ranges(
    before: ReplayCheckpointSignalOffsets,
    after: ReplayCheckpointSignalOffsets,
) -> ReplayCheckpointSignalOffsets:
    """Convert two cumulative count snapshots into exact half-open ranges."""

    return ReplayCheckpointSignalOffsets(
        compiled_ops=ReplaySignalRange(
            start=before.compiled_ops.end,
            end=after.compiled_ops.end,
        ),
        legal_operations=ReplaySignalRange(
            start=before.legal_operations.end,
            end=after.legal_operations.end,
        ),
        failed_ops=ReplaySignalRange(
            start=before.failed_ops.end,
            end=after.failed_ops.end,
        ),
        canonical_op_stages=ReplaySignalRange(
            start=before.canonical_op_stages.end,
            end=after.canonical_op_stages.end,
        ),
        findings=ReplaySignalRange(
            start=before.findings.end,
            end=after.findings.end,
        ),
        source_pathologies=ReplaySignalRange(
            start=before.source_pathologies.end,
            end=after.source_pathologies.end,
        ),
        write_audits=ReplaySignalRange(
            start=before.write_audits.end,
            end=after.write_audits.end,
        ),
        write_receipts=ReplaySignalRange(
            start=before.write_receipts.end,
            end=after.write_receipts.end,
        ),
        migration_events=ReplaySignalRange(
            start=before.migration_events.end,
            end=after.migration_events.end,
        ),
        temporal_events=ReplaySignalRange(
            start=before.temporal_events.end,
            end=after.temporal_events.end,
        ),
        source_effects=ReplaySignalRange(
            start=before.source_effects.end,
            end=after.source_effects.end,
        ),
        effect_relations=ReplaySignalRange(
            start=before.effect_relations.end,
            end=after.effect_relations.end,
        ),
        effect_lifecycle_events=ReplaySignalRange(
            start=before.effect_lifecycle_events.end,
            end=after.effect_lifecycle_events.end,
        ),
    )


def _normalize_stop_before(stop_before: str) -> str:
    if not stop_before:
        return ""
    token = stop_before.replace("-", "/")
    if "/" not in token:
        return token
    parts = token.split("/")
    return f"{parts[0]}/{parts[1]}" if len(parts[0]) == 4 else f"{parts[1]}/{parts[0]}"


def _truncate_amendment_records_before_source(
    records: list[dict[str, Any]],
    marker_id: str,
) -> list[dict[str, Any]]:
    """Apply ``--before`` at the source-act boundary, not list position.

    The legal-PIT selector orders records by effective date.  A delayed
    commencement can therefore place an act issued before the marker after it
    in that list (for example 2017/923 before 2018/404).  Truncating by list
    index would silently discard that earlier source act and make ``--before``
    depend on commencement timing.  The marker is an amendment-source
    boundary, so compare the authoritative issue-date carriers and retain the
    selector's effective-date order for replay.
    """
    marker = next(
        (record for record in records if str(record.get("statute_id") or "") == marker_id),
        None,
    )
    if marker is None:
        return records
    marker_issue = _parse_iso_date(str(marker.get("issue_date") or ""))
    if marker_issue is None:
        marker_index = next(
            index
            for index, record in enumerate(records)
            if str(record.get("statute_id") or "") == marker_id
        )
        return records[:marker_index]
    marker_index = next(
        index
        for index, record in enumerate(records)
        if str(record.get("statute_id") or "") == marker_id
    )

    def _id_key(statute_id: str) -> tuple[int, int, str]:
        year_text, separator, number_text = statute_id.partition("/")
        if not separator:
            return (0, 0, statute_id)
        try:
            return (int(year_text), int(number_text), statute_id)
        except ValueError:
            return (0, 0, statute_id)

    marker_key = _id_key(marker_id)
    retained: list[dict[str, Any]] = []
    for index, record in enumerate(records):
        if index == marker_index:
            continue
        issue = _parse_iso_date(str(record.get("issue_date") or ""))
        if issue is None:
            # Preserve the old positional prefix for an un-dated record that
            # was already before the marker; do not invent an issue date for a
            # record that appears after the source boundary.
            if index < marker_index:
                retained.append(record)
            continue
        if issue < marker_issue or (
            issue == marker_issue
            and _id_key(str(record.get("statute_id") or "")) < marker_key
        ):
            retained.append(record)
    return retained


def build_stop_before_replay_notice(
    stop_before: str,
    amendment_records: list[dict[str, Any]],
) -> StopBeforeReplayNotice | None:
    normalized_stop_before = _normalize_stop_before(stop_before)
    if not normalized_stop_before:
        return None
    plan_lineage_ids = [str(record["statute_id"]) for record in amendment_records]
    return StopBeforeReplayNotice(
        raw_stop_before=stop_before,
        normalized_stop_before=normalized_stop_before,
        found_in_lineage=normalized_stop_before in plan_lineage_ids,
    )


def _dedupe_consecutive_amendment_records(
    amendment_records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Collapse exact consecutive duplicate amendment records.

    Resolver output can occasionally contain the same amendment statute twice in
    a row with only the synthetic ``sequence`` field differing. Replaying both
    copies is structurally dishonest: the second pass can manufacture fake
    failed ops and mutation-boundary violations even though the real source law
    should only execute once.

    We keep this dedupe narrow on purpose:
    - only consecutive duplicates are collapsed
    - only records equal on all substantive fields (everything except
      ``sequence``) are considered duplicates
    """

    def _dedupe_key(record: dict[str, Any]) -> tuple[tuple[str, Any], ...]:
        return tuple(sorted((key, value) for key, value in record.items() if key != "sequence"))

    deduped: list[dict[str, Any]] = []
    previous_key: tuple[tuple[str, Any], ...] | None = None
    for record in amendment_records:
        current_key = _dedupe_key(record)
        if previous_key == current_key:
            continue
        deduped.append(record)
        previous_key = current_key
    return deduped


def _coerce_amendment_selection_resolution(
    value: AmendmentSelectionResolutionLike,
) -> AmendmentSelectionResolution:
    """Admit the named selection carrier or one legacy tuple at this seam.

    Injected tools and older tests still return the historical three-value
    tuple.  Compatibility is explicit and fail-loud: malformed tuple shape or
    cutoff/version fields are rejected here rather than being unpacked by
    replay code and silently assigning semantic roles by position.
    """

    if type(value) is AmendmentSelectionResolution:
        return value
    if type(value) is not tuple or len(value) != 3:
        raise TypeError(
            "amendment selection resolver must return AmendmentSelectionResolution "
            "or a three-field legacy tuple"
        )
    records, cutoff_date, oracle_version = value
    if type(records) is not list:
        raise TypeError("legacy amendment selection records must be a list")
    if any(type(record) is not dict for record in records):
        raise TypeError(
            "legacy amendment selection records must be a list of dict rows"
        )
    if cutoff_date is not None and type(cutoff_date) is not dt.date:
        raise TypeError("legacy amendment selection cutoff_date must be date or None")
    if oracle_version is not None and type(oracle_version) is not str:
        raise TypeError(
            "legacy amendment selection oracle version must be str or None"
        )
    return AmendmentSelectionResolution(
        records=records,
        cutoff_date=cutoff_date,
        oracle_version_amendment_id=oracle_version,
    )


def prepare_replay_plan(
    parent_id: str,
    *,
    mode: Literal["official_consolidation", "legal_pit"],
    strict_profile: Any,
    corpus: CorpusStore,
    stop_before: str,
    label_postprocessor: Callable[[str, str], str],
    get_replay_profile: Callable[..., Any],
    resolve_applicable_amendment_records: Callable[..., AmendmentSelectionResolutionLike],
    get_consolidated_oracle_suspect: Callable[..., str | None],
    include_attachment_supplements: bool = True,
    expression_lane: FinlandExpressionLane | None = None,
) -> ReplayPlan:
    """Build the typed replay plan and initial state for one statute.

    The incoming ``parent_id`` is normalized to the engine ``year/num`` form at
    this single boundary so that the corpus (keyed ``finlex://sd/{year}/{num}``)
    and the amendment index (keyed ``year/num``) agree. Without this, a
    canonical ``num/year`` säädös id (e.g. ``"301/2004"``) would read no base —
    or, on any path that supplied base IR independently, resolve to an *empty*
    amendment set and silently degrade to a base-only materialization.
    """
    requested_id = parent_id
    normalized_id = engine_statute_id(parent_id)
    orig_bytes = corpus.read_source(normalized_id)
    if orig_bytes is None and normalized_id != requested_id:
        # The normalizer reordered the id but it still does not resolve — fall
        # back to the literal id only to produce a precise diagnostic below.
        orig_bytes = corpus.read_source(requested_id)
        if orig_bytes is not None:
            normalized_id = requested_id
    if orig_bytes is None:
        hint = ""
        if looks_like_statute_id(requested_id):
            hint = (
                f" Normalized engine id {normalized_id!r} (year/num) was tried; "
                "neither ordering resolves a base statute."
            )
        raise RuntimeError(
            "FI_STATUTE_ID_UNRESOLVED: säädös id "
            f"{requested_id!r} did not resolve to a base statute in the corpus."
            f"{hint} An id that does not resolve must NOT silently degrade to a "
            "base-only materialization; check the id ordering (canonical "
            "'num/year' vs engine 'year/num'), for typos, and that the corpus "
            "(LAWVM_FARCHIVE_DB) actually contains this statute."
        )
    parent_id = normalized_id

    corr_gate = strict_profile is None or strict_profile.allows_source_correction_rules
    base_source_correction = apply_base_source_corrections(
        orig_bytes, parent_id, allow_corrections=corr_gate,
    )
    orig_bytes = base_source_correction.source_bytes

    base_expression_source_pair: FinlandExpressionSourcePair | None = None
    base_expression_payload_source_ir: IRNode | None = None
    base_expression_structure_projection: ExpressionStructureProjection | None = None
    if expression_lane is not None:
        # Keep the FI operation/metadata source and the exact payload body as
        # separate source artifacts.  A merged FI-document/SV-body XML value
        # is only a compatibility/debug projection; it must not own the base
        # IR, metadata identity, or replay fallbacks.
        base_expression_source_pair = expression_lane.source_pair(
            require_expression_source_reader(corpus),
            parent_id,
            operation_bytes=orig_bytes,
        )
        payload_tree = expression_lane.normalized_payload_tree(
            base_expression_source_pair.payload_bytes
        )
        # Capture the typed payload shape before the FI-owned structural
        # projection.  The projected tree below is the legal-state source;
        # this separate IR is evidence for later comparison adjudication and
        # prevents a bench/projection stage from reparsing raw SV bytes.
        payload_source_bytes = etree.tostring(payload_tree, encoding="utf-8")
        label_postprocessor = _sv_label_postprocessor_for_expression_lane(
            expression_lane, label_postprocessor
        )
        normalization_profile = (
            SourceNormalizationProfile.EXPRESSION_PAYLOAD
            if expression_lane.payload_language is not FinlandExpressionLanguage.FI
            else SourceNormalizationProfile.NATIVE_FINLEX
        )
        base_expression_payload_source_ir = StatuteContext.from_xml(
            payload_source_bytes,
            label_postprocessor=label_postprocessor,
            normalization_profile=normalization_profile,
        ).base_ir
        payload_tree, base_expression_structure_projection = (
            expression_lane.project_operation_structure_onto_payload(
                operation_bytes=orig_bytes,
                payload_tree=payload_tree,
            )
        )
        payload_body_bytes = etree.tostring(payload_tree, encoding="utf-8")
        ctx = StatuteContext.from_xml_with_body_source(
            metadata_xml_bytes=orig_bytes,
            body_xml_bytes=payload_body_bytes,
            label_postprocessor=label_postprocessor,
            normalization_profile=normalization_profile,
        )
    else:
        ctx = StatuteContext.from_xml(orig_bytes, label_postprocessor)
    ctx = dataclasses_replace(
        ctx,
        work_identity_binding=bind_fi_base_work_identity(
            engine_work_id=parent_id,
            source_doc_number=ctx.id,
        ),
    )
    # PDF-spine base-loader fallback (FI PDF spine Phase 1). When the base body
    # is an ``hcontainer``-only metadata wrapper (no ``SECTION``/``PARAGRAPH``
    # in ``ctx.base_ir``) AND a ``fin`` attachment PDF exposes an ``N §`` spine,
    # graft the PDF-derived spine IR in as the base so section-targeted ops can
    # resolve (pilot: ``2011/38``). The store hook fires ONLY on a
    # non-substantial base, so a substantial XML body is a hard non-fire and is
    # never overridden (lower-authority lane discipline); the swap uses the
    # patched base XML bytes so the attachment links are read post-corrigendum.
    spine_base_ir = corpus.load_spine_base_ir(parent_id, ctx.base_ir, orig_bytes)
    if spine_base_ir is not None:
        ctx = dataclasses_replace(ctx, base_ir=spine_base_ir)
    # Build the attachment-supplement tuple for this statute — extract
    # ``<a href="media/N.pdf">`` links from the (patched) consolidated XML
    # and fetch + parse each PDF via the corpus store. The supplements
    # ride on StatuteContext as a projection-sidecar tuple; the replay
    # fold does not consume them (they're attachment content, not body
    # effect), but ``lawvm show`` / ``lawvm dump`` projection paths
    # surface them per SDOC-13 (a projection must include attachments
    # unless explicitly scoped out). Built here so the supplement tuple
    # traces through master.ctx as part of the standard replay plan —
    # existing tests that build StatuteContext indirectly continue to
    # receive an empty tuple.
    data_input_findings: list[Finding] = []
    if include_attachment_supplements:
        from lawvm.finland.attachment_ir import (
            build_attachment_ir_supplements,
            extract_attachment_pdf_links,
        )

        att_links = extract_attachment_pdf_links(orig_bytes)
        if att_links:
            attachment_store_finding = build_attachment_ir_store_absent_finding(
                parent_id=parent_id,
                pdf_names=tuple(link.pdf_name for link in att_links),
            )
            if attachment_store_finding is not None:
                data_input_findings.append(attachment_store_finding)
            att_supplements = build_attachment_ir_supplements(
                cs=corpus,
                sid=parent_id,
                links=att_links,
                source_ref_prefix=f"finlex://sd-cons/{parent_id}/media",
            )
            if att_supplements:
                ctx = dataclasses_replace(
                    ctx, attachment_supplements=tuple(att_supplements)
                )
    initial_state = ReplayState(ir=ctx.base_ir)
    from lawvm.finland.ops import ReplayProfile

    replay_profile = get_replay_profile(mode)
    if type(replay_profile) is not ReplayProfile:
        raise TypeError("parent population requires the exact maintained ReplayProfile")
    amendment_selection_residuals: list[AmendmentSourcePathology] = []
    selection_resolution = _coerce_amendment_selection_resolution(
        resolve_applicable_amendment_records(
            parent_id,
            mode,
            corpus=corpus,
            residuals_out=amendment_selection_residuals,
            apply_source_corrections=corr_gate,
        )
    )
    amendment_records = list(selection_resolution.records)
    cutoff_date = selection_resolution.cutoff_date
    oracle_version_amendment_id = selection_resolution.oracle_version_amendment_id
    blocking_selection_residuals = tuple(
        residual for residual in amendment_selection_residuals if residual.blocking
    )
    if blocking_selection_residuals:
        raise BlockingAmendmentSelectionResiduals(blocking_selection_residuals)
    amendment_records = _dedupe_consecutive_amendment_records(amendment_records)
    amendment_ids = [str(rec["statute_id"]) for rec in amendment_records]

    stop_before_norm = _normalize_stop_before(stop_before)
    if stop_before_norm:
        truncated_records = _truncate_amendment_records_before_source(
            amendment_records,
            stop_before_norm,
        )
        if len(truncated_records) != len(amendment_records):
            amendment_records = truncated_records
            amendment_ids = [str(record["statute_id"]) for record in amendment_records]

    if expression_lane is None:
        # Preserve the long-standing injected callback contract for the native
        # FI lane; callers in tests/tools may intentionally provide a tiny
        # one-argument witness function.
        oracle_suspect = get_consolidated_oracle_suspect(parent_id)
    else:
        expression_language = expression_lane.payload_language.value
        oracle_suspect = get_consolidated_oracle_suspect(
            parent_id,
            corpus=corpus,
            lang=expression_language,
            # The paired lane's FI expression owns the johtolause and its
            # effective-date authority; the payload language is only the
            # selected body manifestation.  Keep that ownership explicit at
            # the source/adjudication seam instead of asking the SV body to
            # re-derive Finnish commencement semantics.
            effective_date_language=expression_lane.operation_language.value,
        )
    return ReplayPlan(
        parent_id=parent_id,
        replay_mode=mode,
        replay_profile=replay_profile,
        ctx=ctx,
        initial_state=initial_state,
        amendment_records=amendment_records,
        amendment_ids=amendment_ids,
        cutoff_date=cutoff_date,
        oracle_version_amendment_id=oracle_version_amendment_id or "",
        oracle_suspect=oracle_suspect or "",
        base_source_correction=base_source_correction,
        amendment_selection_residuals=tuple(amendment_selection_residuals),
        data_input_findings=tuple(data_input_findings),
        expression_lane=expression_lane,
        base_expression_source_pair=base_expression_source_pair,
        base_expression_payload_source_ir=base_expression_payload_source_ir,
        base_expression_structure_projection=base_expression_structure_projection,
    )


def populate_replay_meta(
    plan: ReplayPlan,
    replay_meta_out: MutableMapping[str, object] | None,
) -> None:
    """Emit backward-compatible replay metadata from a typed replay plan."""
    if replay_meta_out is None:
        return
    replay_meta_out.clear()
    replay_meta_out.update(
        {
            "cutoff_date": plan.cutoff_date.isoformat() if plan.cutoff_date else "",
            "oracle_version_amendment_id": plan.oracle_version_amendment_id or "",
            "lineage": plan.amendment_records,
            "oracle_suspect": plan.oracle_suspect or "",
        }
    )


def build_attachment_ir_store_absent_finding(
    *,
    parent_id: str,
    pdf_names: tuple[str, ...],
) -> Finding | None:
    """Observe a statute whose attachment supplements cannot use the IR store.

    The store is an OPTIONAL input: the fold does not consume supplements, so
    replay stays lenient (strict too), but a stored IR can differ from a live
    parse of the same PDF, so the reader is told the projection was parsed live.
    """
    from lawvm.corpus_store import resolve_data_path
    from lawvm.finland.ir_serialize import attachment_ir_store_dir

    store = attachment_ir_store_dir()
    if store.is_dir():
        return None
    return Finding(
        kind="FI.ATTACHMENT_IR_STORE_ABSENT",
        role=OBSERVATION_ROLE,
        stage="prepare_replay_plan",
        blocking=False,
        source_statute=parent_id,
        detail={
            "store_path": str(store),
            "resolution_root": str(resolve_data_path()),
            "attachment_pdfs": list(pdf_names),
            "disposition": "parsed_live_from_selected_pdf_bytes",
        },
    )


def build_amendment_selection_source_pathologies(
    residuals: tuple[AmendmentSourcePathology, ...],
    *,
    parent_id: str,
) -> list[SourcePathology]:
    """Project amendment-selection source residuals onto the replay sink.

    The selection layer records a candidate amendment dropped from the replay
    plan for a source reason (missing source XML bytes) as an
    ``AmendmentSourcePathology``. The backward tuple adapter used by the live
    replay path discards the structured selection object, so without this
    projection a missing amendment source would silently shorten the replay
    plan with no production-visible witness. Here the residuals are converted to
    the same ``SourcePathology`` carrier the rest of the replay pipeline already
    surfaces (warnings + ``source_pathologies`` meta + strict findings).
    """

    pathologies: list[SourcePathology] = []
    for residual in residuals:
        pathologies.append(
            SourcePathology(
                code=residual.rule_id,
                message=residual.reason,
                source_statute=residual.amendment_id,
                detail=_source_pathology_detail({
                    "family": residual.family,
                    "phase": residual.phase,
                    "amendment_id": residual.amendment_id,
                    "parent_statute": parent_id,
                    "blocking": residual.blocking,
                    "strict_disposition": residual.strict_disposition,
                    "source_snippet": residual.source_snippet,
                    "source_correction_evidence": (
                        residual.source_correction_evidence.as_jsonable()
                        if residual.source_correction_evidence is not None
                        else None
                    ),
                    "rejected_source_correction_evidence": (
                        residual.rejected_source_correction_evidence.as_jsonable()
                        if residual.rejected_source_correction_evidence is not None
                        else None
                    ),
                }),
            )
        )
    return pathologies


def build_chapter_seed_finding(diagnostic: ChapterSeedDiagnostic) -> Finding:
    """Project chapter-seed diagnostics onto the governed finding ledger."""
    detail = diagnostic.as_detail()
    if diagnostic.rule_id == "fi_chapter_seed_abridged_base_chapter_unreconstructable":
        # An expected source-completeness limitation, not an acquisition fault:
        # the abridged base omits a whole chapter span and no amendment body can
        # restate it, so the oracle's provisions there diverge by construction.
        # Record it as a non-blocking observation so the divergence is attributed
        # to the source witness rather than masquerading as a replay fault.
        return Finding(
            kind="SOURCE.ABRIDGED_BASE_CHAPTER_UNRECONSTRUCTABLE",
            role=OBSERVATION_ROLE,
            stage="execute_replay_plan",
            blocking=False,
            source_statute=diagnostic.source_statute,
            detail=detail,
        )
    if diagnostic.family == "source_pathology":
        return Finding(
            kind="ELAB.CHAPTER_SEED_SOURCE_PATHOLOGY",
            role=OBLIGATION_ROLE,
            stage="execute_replay_plan",
            blocking=True,
            source_statute=diagnostic.source_statute,
            detail=detail,
        )
    return Finding(
        kind="ELAB.CHAPTER_SEED_REPAIR",
        role=OBSERVATION_ROLE,
        stage="execute_replay_plan",
        blocking=False,
        source_statute=diagnostic.source_statute,
        detail=detail,
    )


def append_chapter_seed_compiled_ops(
    compiled_ops_out: list[dict[str, object]] | None,
    diagnostics: list[ChapterSeedDiagnostic],
) -> None:
    """Project chapter-seed repairs onto the compiled-op witness surface."""
    if compiled_ops_out is None:
        return
    for diagnostic in diagnostics:
        if diagnostic.family == "source_pathology":
            continue
        chapter_label = str(diagnostic.chapter_label or "").strip()
        if not chapter_label:
            continue
        sequence = len(compiled_ops_out) + 1
        compiled_ops_out.append(
            {
                "sequence": sequence,
                "op_id": (
                    "chapter_seed:"
                    f"{diagnostic.source_statute or ''}:"
                    f"{chapter_label}"
                ),
                "action": "seed",
                "source_statute": diagnostic.source_statute,
                "source_title": None,
                # Typed provenance (canonical schema): a chapter-seed scaffold op
                # carries the SCOPE_CHAPTER_SEED scope recognizer. The serialized
                # form supersedes the three raw bag columns; serialized_bag_tags
                # reconstructs scope_provenance_tags == ("chapter_seed",) from it.
                "provenance": serialize_provenance(
                    Recovered(
                        surface=RecoverySurface.SCOPE,
                        recognizer_ids=frozenset({RecognizerId.SCOPE_CHAPTER_SEED}),
                        tier=ConfidenceTier.ANCHORED,
                    )
                ),
                "witness_rule_id": diagnostic.rule_id,
                "target_unit_kind": "chapter",
                "target_norm": chapter_label,
                "target_chapter": "",
                "target_part": "",
                "target_paragraph": "",
                "target_item": "",
                "target_special": "",
                "scope_source": "chapter_seed_diagnostic",
                "scope_confidence": "fallback",
            }
        )


def build_prescan_finding(
    record: VtsSkippedTarget | VtsSourceDiagnostic | PreScanRepealDiagnostic,
) -> Finding:
    """Project future-repeal pre-scan visibility records onto the finding ledger.

    A blocking record (a withheld repeal) is an obligation, so strict mode rejects it.
    """
    return Finding(
        kind=record.rule_id,
        role=OBLIGATION_ROLE if record.blocking else OBSERVATION_ROLE,
        stage=record.phase,
        blocking=record.blocking,
        source_statute=record.source_statute,
        detail={**record.as_detail(), "prescan_phase": "future_repeal_scan"},
    )


def _effective_dates_by_amendment_record(
    amendment_records: Iterable[Mapping[str, Any]],
) -> dict[str, dt.date]:
    effective_dates: dict[str, dt.date] = {}
    for record in amendment_records:
        amendment_id = str(record.get("statute_id") or "")
        effective_date = _parse_iso_date(str(record.get("effective_date") or ""))
        if amendment_id and effective_date is not None:
            effective_dates[amendment_id] = effective_date
    return effective_dates


def _selection_metadata_by_amendment_record(
    amendment_records: Iterable[Mapping[str, Any]],
) -> dict[str, SourceMetadataSeed]:
    metadata_by_amendment: dict[str, SourceMetadataSeed] = {}
    for record in amendment_records:
        amendment_id = str(record.get("statute_id") or "")
        effective_date_step = str(record.get("effective_date_step") or "")
        if not amendment_id or not effective_date_step:
            continue
        effective_date_qualification = restore_fixed_entry_into_force_qualification(
            record["effective_date_qualification"]
            if "effective_date_qualification" in record
            else None
        )
        effective_date_authority = (
            effective_date_qualification.authority
            if effective_date_qualification is not None
            else None
        )
        if (
            effective_date_authority is not None
            and effective_date_authority.source_ref != amendment_id
        ):
            raise EffectiveDateAuthorityProjectionError(
                "typed effective-date authority source_ref disagrees with replay-plan amendment"
            )
        metadata_by_amendment[amendment_id] = SourceMetadataSeed(
            source_issue_date=_parse_iso_date(str(record.get("issue_date") or "")),
            source_title=str(record.get("title") or ""),
            effective_date=_parse_iso_date(str(record.get("effective_date") or "")),
            effective_date_step=effective_date_step,
            effective_date_qualification=effective_date_qualification,
            source_correction_evidence=(
                restore_amendment_source_correction_evidence(
                    record["source_correction_evidence"]
                    if "source_correction_evidence" in record
                    else None
                )
            ),
            rejected_source_correction_evidence=(
                restore_amendment_source_correction_evidence(
                    record["rejected_source_correction_evidence"]
                    if "rejected_source_correction_evidence" in record
                    else None
                )
            ),
        )
    return metadata_by_amendment


def _snapshot_commitment_matches_owned_tree(
    snapshot: ImmutableIRStateSnapshot,
) -> bool:
    """Prove snapshot_root and node_count still commit the owned IR tree."""

    from lawvm.core.promotion_chain_carriers.state_snapshot import IRStateSnapshotError

    try:
        rebuilt = ImmutableIRStateSnapshot(
            exclusively_owned_root=snapshot.to_ir_node()
        )
    except IRStateSnapshotError:
        return False
    return (
        rebuilt.snapshot_root == snapshot.snapshot_root
        and rebuilt.node_count == snapshot.node_count
    )


def _nested_process_accounting_is_benign_empty(
    evidence: "FinlandCompositionProcessEvidence",
) -> bool:
    """Reconstruct the admission body before proving benign emptiness."""

    from lawvm.finland.apply_loop_state import (
        TimelineCandidateIdentityAdmission,
        admit_final_timeline_candidates,
    )

    admission = evidence.candidate_admission
    if (
        admission.input_items
        or admission.accepted_items
        or admission.rejected_items
        or admission.findings
        or admission.input_count != 0
        or admission.identity_account.op_ids
        or admission.identity_account.blank_positions
        or admission.identity_account.duplicate_ids
    ):
        return False
    try:
        rebuilt_admission = admit_final_timeline_candidates(
            admission.input_items,
            amendment_id=admission.amendment_id,
        )
        if (
            rebuilt_admission.input_items != admission.input_items
            or rebuilt_admission.accepted_items != admission.accepted_items
            or rebuilt_admission.rejected_items != admission.rejected_items
            or rebuilt_admission.findings != admission.findings
            or rebuilt_admission.input_count != admission.input_count
            or rebuilt_admission.identity_account.op_ids
            != admission.identity_account.op_ids
            or rebuilt_admission.identity_account.blank_positions
            != admission.identity_account.blank_positions
            or rebuilt_admission.identity_account.duplicate_ids
            != admission.identity_account.duplicate_ids
            or rebuilt_admission.amendment_id != admission.amendment_id
        ):
            return False
        # Re-validate retained carriers through their constructors so marker
        # tampering that keeps empty arrays but breaks nested identity fails.
        TimelineCandidateIdentityAdmission(
            input_items=admission.input_items,
            accepted_items=admission.accepted_items,
            rejected_items=admission.rejected_items,
            identity_account=admission.identity_account,
            findings=admission.findings,
            amendment_id=admission.amendment_id,
            input_count=admission.input_count,
        )
    except (TypeError, ValueError):
        return False
    return True


def _process_evidence_holds_non_benign_process_custody(
    evidence: "FinlandCompositionProcessEvidence",
) -> bool:
    """True when process custody retains any non-benign population or waypoint drift."""

    from lawvm.core.promotion_chain_carriers.state_snapshot import IRStateSnapshotError

    admission = evidence.candidate_admission
    if (
        evidence.rollback is not None
        or bool(evidence.attempted_mutation_events)
        or bool(evidence.attempted_write_audits)
        or bool(evidence.attempted_write_receipts)
        or bool(evidence.attempted_temporal_events)
        or bool(evidence.attempted_migration_events)
        or bool(evidence.resolved_operations)
        or bool(evidence.applied_members)
        or bool(evidence.member_emission_captures)
        or bool(evidence.emitted_operations)
        or bool(admission.input_items)
        or bool(admission.accepted_items)
        or bool(admission.rejected_items)
        or bool(admission.findings)
        or admission.input_count != 0
        or bool(admission.identity_account.op_ids)
        or bool(evidence.unjoined_emission_population.applied_members)
        or bool(evidence.unjoined_emission_population.emitted_operations)
        or evidence.attempted_revision != evidence.before_apply_revision
        or evidence.returned_revision != evidence.before_apply_revision
    ):
        return True
    if not _nested_process_accounting_is_benign_empty(evidence):
        return True
    try:
        before_node = evidence.before_apply_state.to_ir_node()
        if evidence.attempted_state.to_ir_node() != before_node:
            return True
        if evidence.returned_state.to_ir_node() != before_node:
            return True
        if evidence.initial_state.to_ir_node() != before_node:
            return True
    except IRStateSnapshotError:
        return True
    return False


def _influence_only_original_custody_populations_join(
    *,
    parser_operation_partition_results: tuple["FinlandSourcePartitionResult", ...],
    source_formula_construction_accounts: tuple[
        "FinlandSourceFormulaOccurrenceAccount", ...
    ],
    source_formula_occurrence_results: tuple[
        "FinlandSourceFormulaOccurrenceResult", ...
    ],
    original_process_result: FinlandProcessPhaseResult | None,
    parent_slot: "FinlandParentSourcePlanSlot",
    base_state: ImmutableIRStateSnapshot,
    input_state: ImmutableIRStateSnapshot,
    input_revision: int,
    producer_capture: FrontendNormalizationCapture | None = None,
    source_compilation_history_account: (
        "TimelineCheckedTransitionHistoryInputAccount | None"
    ) = None,
) -> bool:
    """Exact original-custody joins required before influence-only clear.

    Singleton cardinality is not enough: partition inputs must join the frozen
    source/work selection; retained partition outputs must match a fresh
    ordered reconstruction; provenance must join acquired bytes and the
    canonical denominator/receiving/eligibility bodies retained on the
    partition evidence; unit-row membership, multiplicity, weights, terminal
    correspondence, and overflows must bind to an independent reconstruction
    from those retained upstream bodies; and retained construction bodies must
    recompute before that binding. Empty partition/construction populations
    alone are not typed absence evidence and cannot admit influence-only clear.
    """

    from lawvm.core.timeline_results import (
        TimelineCheckedTransitionHistoryInputAccount,
    )
    from lawvm.finland.checked_transition_history_ingress import (
        rebuild_finland_source_compilation_eligible_pre_occurrence_block_history_input,
        rebuild_finland_source_compilation_eligibility_negatives_history_input,
    )
    from lawvm.finland.checked_transition_history_ingress_check import (
        FinlandSourceCompilationHistoryBindingAgreement,
        check_finland_source_compilation_history_binding,
    )
    from lawvm.finland.johtolause.source_expression_denominator import (
        SourceExpressionDenominatorAccount,
    )
    from lawvm.finland.parser_denominator_eligibility import (
        FinlandExactWholeSectionReplaceEligibilityAccount,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
        ParserOperationPartitionAgreement,
        ParserOperationPartitionDisagreement,
        recheck_parser_operation_partition,
    )
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandSourceFormulaOccurrenceAccount,
    )

    def _same_ordered_refs(left: tuple[object, ...], right: tuple[object, ...]) -> bool:
        return (
            type(left) is tuple
            and type(right) is tuple
            and len(left) == len(right)
            and all(a is b for a, b in zip(left, right, strict=True))
        )

    def _provenance_binds_to_retained_upstream(
        *,
        construction: "FinlandSourceFormulaOccurrenceAccount | None",
    ) -> bool:
        """Bind proposed provenance to independent reconstruction of retained bodies."""

        if type(source_compilation_history_account) is not (
            TimelineCheckedTransitionHistoryInputAccount
        ):
            return False
        provenance = source_compilation_history_account.source_compilation_provenance
        if provenance is None:
            return False
        if (
            provenance.affecting_work_id != parent_slot.source_work_id
            or provenance.affected_work_id != parent_slot.source_parent_id
            or source_compilation_history_account.affecting_work_id
            != parent_slot.source_work_id
            or source_compilation_history_account.affected_work_id
            != parent_slot.source_parent_id
        ):
            return False
        if type(proof_inputs.raw_source_bytes) is not bytes:
            return False
        live_acquired = (
            "sha256:" + hashlib.sha256(proof_inputs.raw_source_bytes).hexdigest()
        )
        receiving = proof_inputs.receiving_relation
        receiving_xml_root = "sha256:" + receiving.source_xml_hash
        if provenance.acquired_revision_root != live_acquired:
            return False
        if live_acquired != receiving_xml_root:
            return False
        if provenance.receiving_relation_root != receiving.relation_root:
            return False
        denominator = proof_inputs.parse_result.source_expression_denominator
        if type(denominator) is not SourceExpressionDenominatorAccount:
            return False
        if provenance.denominator_account_root != denominator.account_root:
            return False
        eligibility = proof_inputs.eligibility_account
        if type(eligibility) is not FinlandExactWholeSectionReplaceEligibilityAccount:
            return False
        if provenance.eligibility_account_root != eligibility.account_root:
            return False
        if (
            eligibility.denominator_account_root != denominator.account_root
            or eligibility.receiving_relation_root != receiving.relation_root
        ):
            return False
        if construction is not None:
            if type(construction) is not FinlandSourceFormulaOccurrenceAccount:
                return False
            # Live construction body must recompute before reconstruction.
            if construction.recompute_evidence_root() != construction.evidence_root:
                return False
            expected = (
                rebuild_finland_source_compilation_eligible_pre_occurrence_block_history_input(
                    eligibility_account=eligibility,
                    receiving_relation=receiving,
                    acquired_source_bytes=proof_inputs.raw_source_bytes,
                    denominator=denominator,
                    blocked_upstream_root=construction.evidence_root,
                    reason_code=(
                        "eligible_pre_occurrence_block:"
                        f"{construction.disposition.value}"
                    ),
                )
            )
        else:
            expected = (
                rebuild_finland_source_compilation_eligibility_negatives_history_input(
                    eligibility_account=eligibility,
                    receiving_relation=receiving,
                    acquired_source_bytes=proof_inputs.raw_source_bytes,
                    denominator=denominator,
                )
            )
        try:
            binding = check_finland_source_compilation_history_binding(
                proposed=source_compilation_history_account,
                expected=expected,
            )
        except (TypeError, ValueError):
            return False
        return type(binding) is FinlandSourceCompilationHistoryBindingAgreement

    # Optional observer occurrence results are non-authorizing custody only.
    # Admit them when they exactly join the frozen request; refuse stray rows.
    if parent_slot.source_formula_request is None:
        if source_formula_occurrence_results:
            return False
    else:
        from lawvm.finland.source_formula_carriage import (
            FinlandSourceFormulaOccurrenceResult,
        )

        if len(source_formula_occurrence_results) != 1:
            return False
        observer_row = source_formula_occurrence_results[0]
        if type(observer_row) is not FinlandSourceFormulaOccurrenceResult:
            return False
        if observer_row.request != parent_slot.source_formula_request:
            return False
    if original_process_result is None:
        return False
    if (
        len(original_process_result.parent_source_slots) != 1
        or original_process_result.parent_source_slots[0] is not parent_slot
    ):
        return False
    if len(parser_operation_partition_results) > 1:
        return False
    if len(source_formula_construction_accounts) > 1:
        return False
    # Empty partition/construction populations are not independently validated
    # typed upstream evidence of absence; refuse rather than treat emptiness as
    # a provenance substitute.
    if not parser_operation_partition_results:
        return False
    retained = parser_operation_partition_results[0]
    if not isinstance(
        retained,
        (
            ParserOperationPartitionAgreement,
            ParserOperationOutsideFamilyAgreement,
            ParserOperationPartitionDisagreement,
        ),
    ):
        # Final predecessor partition species only. A selected unit
        # partition owns checked member meaning; it is never influence-only
        # source-negative absence.
        return False
    proof_inputs = retained.evidence.inputs
    if (
        proof_inputs.affecting_work_id != parent_slot.source_work_id
        or proof_inputs.affected_work_id != parent_slot.source_parent_id
    ):
        return False
    if type(retained) is ParserOperationOutsideFamilyAgreement:
        fresh = recheck_parser_operation_partition(
            retained.evidence, base_state=base_state, input_state=input_state, input_revision=input_revision,
            source_slot=parent_slot, producer_capture=producer_capture,
        )
        if type(fresh) is not ParserOperationOutsideFamilyAgreement:
            return False
        if not _same_ordered_refs(
            fresh.original_operations, retained.original_operations
        ):
            return False
        if not _same_ordered_refs(
            fresh.normalized_operations, retained.normalized_operations
        ):
            return False
        if (
            fresh.normalized_operation_value_roots
            != retained.normalized_operation_value_roots
        ):
            return False
        if len(source_formula_construction_accounts) != 0:
            return False
        if source_compilation_history_account is None:
            return True
        return _provenance_binds_to_retained_upstream(construction=None)
    if type(retained) is not ParserOperationPartitionAgreement:
        return False
    fresh = recheck_parser_operation_partition(
        retained.evidence, base_state=base_state, input_state=input_state, input_revision=input_revision,
    )
    if type(fresh) is not ParserOperationPartitionAgreement:
        return False
    # Retained partition outputs must match fresh ordered occurrence populations.
    if not _same_ordered_refs(
        fresh.selected_operations, retained.selected_operations
    ):
        return False
    if not _same_ordered_refs(
        fresh.ordinary_operations, retained.ordinary_operations
    ):
        return False
    # Exact join: construction cardinality follows selected-family participation.
    expected_construction = 1 if fresh.selected_operations else 0
    if len(source_formula_construction_accounts) != expected_construction:
        return False
    if expected_construction == 0:
        if source_compilation_history_account is None:
            return True
        return _provenance_binds_to_retained_upstream(construction=None)
    if type(source_compilation_history_account) is not (
        TimelineCheckedTransitionHistoryInputAccount
    ):
        return False
    return _provenance_binds_to_retained_upstream(
        construction=source_formula_construction_accounts[0]
    )


def _original_process_custody_admits_influence_only_absence(
    *,
    expected_waves: tuple["TimelineHistoryCompositionExpectedWave", ...],
    checked_waves: tuple["FinlandCheckedTransitionHistoryProcessEvidence", ...],
    process_evidence_rows: tuple["FinlandCompositionProcessEvidence", ...],
    parser_operation_partition_results: tuple["FinlandSourcePartitionResult", ...],
    source_formula_construction_accounts: tuple[
        "FinlandSourceFormulaOccurrenceAccount", ...
    ],
    source_formula_occurrence_results: tuple[
        "FinlandSourceFormulaOccurrenceResult", ...
    ],
    original_process_result: FinlandProcessPhaseResult | None,
    parent_slot: "FinlandParentSourcePlanSlot",
    producer_capture: FrontendNormalizationCapture | None,
    source_compilation_history_account: (
        "TimelineCheckedTransitionHistoryInputAccount | None"
    ),
    input_state: ImmutableIRStateSnapshot,
    input_revision: int,
    base_state: ImmutableIRStateSnapshot,
    returned_snapshot: ImmutableIRStateSnapshot | None,
    returned_revision: int | None,
) -> bool:
    """Admit influence-only clear only from original custody bodies.

    Runs before singleton projection. Refuses unsupported expected/checked
    cardinality, parser/construction/slot subject joins, process-evidence
    multiplicity, non-benign nested process accounting, stale snapshot
    commitments (root and node_count), and checkpoints that do not join the
    actual parent input/return witnesses. Failed joins refuse regardless of
    whether a process-evidence row is present.
    """

    from lawvm.core.promotion_chain_carriers.state_snapshot import IRStateSnapshotError

    # Admissible absence is original zero expected/checked rows, not a
    # multi-row collapse to None.
    if len(expected_waves) != 0 or len(checked_waves) != 0:
        return False
    if len(process_evidence_rows) > 1:
        return False
    if not _influence_only_original_custody_populations_join(
        parser_operation_partition_results=parser_operation_partition_results,
        source_formula_construction_accounts=source_formula_construction_accounts,
        source_formula_occurrence_results=source_formula_occurrence_results,
        original_process_result=original_process_result,
        parent_slot=parent_slot,
        producer_capture=producer_capture,
        base_state=base_state,
        input_state=input_state,
        input_revision=input_revision,
        source_compilation_history_account=source_compilation_history_account,
    ):
        return False
    if len(process_evidence_rows) == 0:
        return True
    if returned_snapshot is None or returned_revision is None:
        return False
    evidence = process_evidence_rows[0]
    # Complete benign emptiness of process populations, including nested
    # admission accounting bodies — not event rails only.
    if _process_evidence_holds_non_benign_process_custody(evidence):
        return False
    # Live snapshot commitments (root + node_count) and join to actual parent.
    for snapshot in (
        evidence.initial_state,
        evidence.before_apply_state,
        evidence.attempted_state,
        evidence.returned_state,
        input_state,
        returned_snapshot,
    ):
        if not _snapshot_commitment_matches_owned_tree(snapshot):
            return False
    try:
        parent_input_node = input_state.to_ir_node()
        parent_returned_node = returned_snapshot.to_ir_node()
        if parent_returned_node != parent_input_node:
            return False
        if returned_revision != input_revision:
            return False
        for snapshot, revision in (
            (evidence.initial_state, evidence.before_apply_revision),
            (evidence.before_apply_state, evidence.before_apply_revision),
            (evidence.attempted_state, evidence.attempted_revision),
            (evidence.returned_state, evidence.returned_revision),
        ):
            if snapshot.to_ir_node() != parent_input_node:
                return False
            if revision != input_revision:
                return False
            if snapshot.snapshot_root != input_state.snapshot_root:
                return False
            if snapshot.node_count != input_state.node_count:
                return False
        if returned_snapshot.snapshot_root != input_state.snapshot_root:
            return False
        if returned_snapshot.node_count != input_state.node_count:
            return False
    except IRStateSnapshotError:
        return False
    return True


def _matches_reviewed_primary_amendment_use(
    plan: ReplayPlan,
    amendment_id: str,
    slot: "FinlandParentSourcePlanSlot",
    handoff: "FinlandSelectedFamilyProcessHandoffBundle",
) -> bool:
    """Check this invocation's selected bytes and use against its frozen slot."""
    from lawvm.finland.compiler_source_selection.requirement import (
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    )
    from lawvm.finland.compiler_source_selection.universe import (
        reviewed_farchive_content_commitment,
    )

    work_binding = plan.ctx.work_identity_binding
    selection = handoff.selection_computation
    selected_input = handoff.staged_admission.input_computation.input
    if (
        work_binding is None
        or selection.requirement_set != FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0
        or selection.selected_set is None
        or selected_input is None
    ):
        return False

    use = selected_input.selected_use
    (requirement,) = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.requirements
    reviewed_revision = reviewed_farchive_content_commitment(
        selection.requirement_set.claim.tip_pin, requirement.work_binding_amending,
    )
    return (
        selection.selected_set.selected_uses == (use,)
        and use.requirement_id == requirement.requirement_id
        and amendment_id == slot.source_work_id == requirement.work_binding_amending
        and use.selected_amendment_id == use.work_binding_amending == amendment_id
        and plan.parent_id == slot.source_parent_id == requirement.work_binding_affected
        and use.work_binding_affected == work_binding.engine_work_id == plan.parent_id
        and reviewed_revision == (use.content_digest, use.selected_revision_id)
        and selected_input.content_digest_matches_selected_use()
    )


def execute_replay_plan(
    plan: ReplayPlan,
    *,
    corpus: CorpusStore,
    process_muutoslaki: Callable[
        [ProcessAmendmentRequest, ProcessAmendmentSinks],
        PhaseResult[ReplayState],
    ],
    seed_missing_chapters: Callable[..., tuple[Any, Any]],
    pre_scan_repeal_targets: Callable[..., Any],
    future_repeals_for_index: Callable[..., Any],
    post_process_tree: Callable[[Any, bool], Any],
    check_tree_invariants: Callable[[IRNode], Iterable[TreeInvariantViolation]] = iter_tree_invariant_violations,
    compiled_ops_out: list[dict[str, object]] | None = None,
    lo_ops_out: list[Any] | None = None,
    failed_ops_out: list[Any] | None = None,
    findings_out: list[Finding] | None = None,
    source_pathologies_out: list[Any] | None = None,
    elaboration_observations_out: list[Any] | None = None,
    sparse_slot_bindings_out: list[Any] | None = None,
    sparse_leftovers_out: list[Any] | None = None,
    regex_recognition_coverage_out: list[Any] | None = None,
    commencement_expiry_overrides_out: list[EffectLifecycleOverride] | None = None,
    mutation_events_out: list[Any] | None = None,
    write_audits_out: list[Any] | None = None,
    write_receipts_out: list[Any] | None = None,
    migration_events_out: list[MigrationEvent] | None = None,
    temporal_events_out: list[Any] | None = None,
    source_witness_projections_out: list["FiSourceWitnessProjection"] | None = None,
    promotion_apply_occurrences_out: list["FiPromotionApplyOccurrence"] | None = None,
    ordinary_apply_subject_crosswalk_rejections_out: list["FiOrdinaryApplySubjectCrosswalkRejection"] | None = None,
    promotion_apply_terminal_residuals_out: list["FiPromotionApplyTerminalResidual"] | None = None,
    fi_creation_observations_out: list["FiCreationApplyObservation"] | None = None,
    strict_profile: Any = None,
    logger: Any = None,
    checkpoint_callback: ReplayCheckpointCallback | None = None,
    restructure_plans_out: list[Any] | None = None,
    signal_buffers: ReplaySignalBuffers | None = None,
    draft_evidence_inputs: "FiReplayEvidenceInputs | None" = None,
    capture_source_group_bindings: bool = False,
    capture_ordinary_candidate_dossiers: bool = False,
    retain_history_composition_process_evidence: bool = False,
    _parent_source_formula_routes: tuple["_ReplayParentSourceFormulaRoute", ...] = (),
    _ordinary_cli_bound_amendment_policy: bool = False,
    _ordinary_dated_amendment_policy: bool = False,
    _dated_whole_work_amendment_policy: bool = False,
) -> ReplayState:
    """Execute the replay fold for a prepared plan."""
    if type(retain_history_composition_process_evidence) is not bool:
        raise TypeError(
            "retain_history_composition_process_evidence must be exactly bool"
        )
    if type(_parent_source_formula_routes) is not tuple:
        raise TypeError("private parent source-formula routes must be an exact tuple")
    from lawvm.finland.process_request import _ReplayParentSourceFormulaRoute
    from lawvm.finland.ops import ReplayProfile
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentSourcePlanSlot,
        FinlandParentSourcePopulation,
    )

    parent_route_by_source: dict[str, _ReplayParentSourceFormulaRoute] = {}
    if _parent_source_formula_routes:
        if any(
            type(route) is not _ReplayParentSourceFormulaRoute
            for route in _parent_source_formula_routes
        ):
            raise TypeError("private parent source-formula route has an unsupported type")
        if any(
            not route.request.matches_route(
                amendment_id=route.source_work_id,
                parent_id=plan.parent_id,
            )
            for route in _parent_source_formula_routes
        ):
            raise ValueError("private parent source-formula route names another replay")
        parent_route_by_source = {
            route.source_work_id: route for route in _parent_source_formula_routes
        }
        if len(parent_route_by_source) != len(_parent_source_formula_routes):
            raise ValueError("private parent source-formula routes contain duplicate sources")
        if any(source_id not in plan.amendment_ids for source_id in parent_route_by_source):
            raise ValueError("private parent source-formula route is absent from the prepared plan")
    if type(plan.replay_profile) is not ReplayProfile:
        raise TypeError("parent population requires the exact maintained ReplayProfile")
    source_slots: list[FinlandParentSourcePlanSlot] = []
    for order_index, record in enumerate(plan.amendment_records):
        source_id = record["statute_id"]
        source_parent_id = record["source_parent_id"]
        effective_date = record["effective_date"]
        edge_kind = record["edge_kind"]
        if type(source_id) is not str or not source_id:
            raise TypeError("prepared source record statute_id must be exact non-empty text")
        if type(source_parent_id) is not str or not source_parent_id:
            raise TypeError("prepared source record source_parent_id must be exact non-empty text")
        if type(effective_date) is not str:
            raise TypeError("prepared source record effective_date must be exact text")
        if type(edge_kind) is not str or not edge_kind:
            raise TypeError("prepared source record edge_kind must be exact non-empty text")
        route = parent_route_by_source.get(source_id)
        source_slots.append(
            FinlandParentSourcePlanSlot(
                source_work_id=source_id,
                order_index=order_index,
                source_parent_id=source_parent_id,
                effective_date=effective_date,
                edge_kind=edge_kind,
                # Private route request is non-authorizing custody only.
                source_formula_request=(route.request if route is not None else None),
            )
        )
    if tuple(slot.source_work_id for slot in source_slots) != tuple(plan.amendment_ids):
        raise ValueError(
            "parent source population does not exactly join prepared amendment order"
        )
    cutoff_date = (
        plan.cutoff_date.isoformat() if plan.cutoff_date is not None else ""
    )
    state_snapshots = OwnedStateSnapshots()
    initial_population = FinlandParentSourcePopulation(
        parent_id=plan.parent_id,
        replay_mode=plan.replay_mode,
        cutoff_date=cutoff_date,
        # The assembler substitutes the checked commencement before the parent
        # population reaches the compiler-input relation. The plan itself does
        # not own a source-derived base date.
        base_date="",
        synthesize_repeal_placeholders=plan.replay_profile.synthesize_repeal_placeholders,
        replace_same_numbered_section_insert=plan.replay_profile.replace_same_numbered_section_insert,
        replace_same_numbered_container_insert=plan.replay_profile.replace_same_numbered_container_insert,
        normalize_replay_text=plan.replay_profile.normalize_replay_text,
        allows_context_dependent_anchor_resolution=(
            plan.replay_profile.allows_context_dependent_anchor_resolution
        ),
        source_slots=tuple(source_slots),
        selection_residuals=tuple(plan.amendment_selection_residuals),
        initial_state=state_snapshots.capture(plan.initial_state.ir),
        initial_revision=plan.initial_state.revision,
    )
    state = plan.initial_state
    capture_sinks = resolve_replay_capture_sinks(
        ReplayCaptureRequest(
            compiled_ops_out=compiled_ops_out,
            lo_ops_out=lo_ops_out,
            failed_ops_out=failed_ops_out,
            build_full_products=False,
        )
    )
    # Even the lower-level compatibility adapter gets private operation and
    # failure populations.  The public entrypoint already supplies private
    # buffers, so this also prevents a second alias when it delegates here.
    compiled_ops_out = capture_sinks.compiled_ops
    lo_ops_out = capture_sinks.legal_operations
    failed_ops_out = capture_sinks.failed_ops
    signals = signal_buffers or ReplaySignalBuffers.from_legacy_sinks(
        findings_out=findings_out,
        source_pathologies_out=source_pathologies_out,
        elaboration_observations_out=elaboration_observations_out,
        sparse_slot_bindings_out=sparse_slot_bindings_out,
        sparse_leftovers_out=sparse_leftovers_out,
        regex_recognition_coverage_out=regex_recognition_coverage_out,
        commencement_expiry_overrides_out=commencement_expiry_overrides_out,
        mutation_events_out=mutation_events_out,
        write_audits_out=write_audits_out,
        write_receipts_out=write_receipts_out,
        migration_events_out=migration_events_out,
        temporal_events_out=temporal_events_out,
        source_witness_projections_out=source_witness_projections_out,
        promotion_apply_occurrences_out=promotion_apply_occurrences_out,
        ordinary_apply_subject_crosswalk_rejections_out=(
            ordinary_apply_subject_crosswalk_rejections_out
        ),
        promotion_apply_terminal_residuals_out=(
            promotion_apply_terminal_residuals_out
        ),
        fi_creation_observations_out=fi_creation_observations_out,
        restructure_plans_out=restructure_plans_out,
    )
    if initial_population is not None:
        if (
            signals.parent_source_population is not None
            or signals.parent_normalization_captures
            or signals.parent_source_terminals
            or signals.parent_finalization_observation is not None
        ):
            raise ValueError("parent receiving buffers already contain another run")
        signals.parent_source_population = initial_population
        signals.parent_normalization_captures.extend([None] * len(initial_population.source_slots))
    correction = plan.base_source_correction
    if correction is not None and correction.evidence is not None:
        applied = correction.disposition is BaseSourceCorrectionDisposition.APPLIED
        evidence = correction.evidence.as_jsonable()
        signals.findings.extend(
            Finding(
                kind=(
                    "APPLY.SOURCE_CORRECTED_BY_PATCH" if applied
                    else "APPLY.STRICT_REJECTED_CORRIGENDUM_PATCH"
                ),
                role=OBLIGATION_ROLE,
                stage="base_source_acquisition",
                blocking=False,
                source_statute=plan.parent_id,
                detail={
                    "op_id": op_id,
                    "source_role": "base_statute_xml",
                    "correction_disposition": correction.disposition.value,
                    "source_correction_evidence": evidence,
                },
            )
            for op_id in correction.evidence.correction_op_ids
        )
    if plan.base_expression_source_pair is not None:
        pair_kind = (
            "SOURCE.EXPRESSION_BASE_PAIR_CONTRADICTION"
            if plan.base_expression_source_pair.missing_payload_section_labels
            else "SOURCE.EXPRESSION_BASE_PAIR_BOUND"
        )
        signals.findings.append(
            Finding(
                kind=pair_kind,
                role=(
                    OBLIGATION_ROLE
                    if pair_kind == "SOURCE.EXPRESSION_BASE_PAIR_CONTRADICTION"
                    else OBSERVATION_ROLE
                ),
                stage="base_source_acquisition",
                blocking=pair_kind == "SOURCE.EXPRESSION_BASE_PAIR_CONTRADICTION",
                source_statute=plan.parent_id,
                detail={
                    **plan.base_expression_source_pair.as_detail(),
                    "source_role": "base_statute_body_xml",
                    "structure_projection": (
                        plan.base_expression_structure_projection.as_detail()
                        if plan.base_expression_structure_projection is not None
                        else None
                    ),
                },
            )
        )
        for section_label in (
            plan.base_expression_source_pair.divergent_structure_section_labels
        ):
            signals.findings.append(
                Finding(
                    kind="SOURCE.EXPRESSION_BASE_STRUCTURE_DIVERGENCE",
                    role=OBSERVATION_ROLE,
                    stage="base_source_acquisition",
                    blocking=False,
                    source_statute=plan.parent_id,
                    detail={
                        **plan.base_expression_source_pair.as_detail(),
                        "target_path": (("section", section_label),),
                        "structure_witness_role": "direct_source_unit_shape",
                        "source_role": "base_statute_body_xml",
                    },
                )
            )

    # Source availability is a source-plane fact, so establish it before the
    # amendment fold. Without this preflight a missing payload expression can
    # be discovered only after every earlier amendment has been compiled and
    # applied (the Swedish corpus had 30-second source-unavailable rows). The
    # typed gap is carried into the existing per-amendment pathology emission;
    # no fallback expression is admitted and no replay authority is created.
    expression_source_gaps: dict[str, FinlandExpressionSourceGap] = {}
    if plan.expression_lane is not None:
        expression_source_reader = require_expression_source_reader(corpus)
        for amendment_id in plan.amendment_ids:
            try:
                plan.expression_lane.require_source_availability(
                    expression_source_reader,
                    amendment_id,
                )
            except ExpressionLaneSourceMissing as exc:
                if not plan.expression_lane.allow_missing_payload_source:
                    raise
                # A missing FI operation expression cannot be replayed safely.
                # When only the selected payload expression is absent, retain
                # the exact FI source seam for a typed operation-only pass;
                # payload-bearing operations are blocked later by the canonical
                # LegalOperation payload carrier.
                if exc.language is not plan.expression_lane.payload_language:
                    continue
                operation_bytes = expression_source_reader.read_source_expression(
                    plan.expression_lane.expression_ref(
                        amendment_id,
                        plan.expression_lane.operation_language,
                    )
                )
                if operation_bytes is None:
                    continue
                expression_source_gaps[amendment_id] = FinlandExpressionSourceGap(
                    statute_id=amendment_id,
                    operation_language=plan.expression_lane.operation_language,
                    payload_language=plan.expression_lane.payload_language,
                    missing_language=exc.language,
                    operation_digest=hashlib.sha256(operation_bytes).hexdigest(),
                )

    chapter_seed_diagnostics: list[ChapterSeedDiagnostic] = []
    chapter_seed_ingest_findings: list[Finding] = []
    seeded_ir, chapter_seed_skip = seed_missing_chapters(
        state.ir,
        plan.amendment_ids,
        corpus,
        diagnostics_out=chapter_seed_diagnostics,
        ingest_findings_out=chapter_seed_ingest_findings,
    )
    if seeded_ir is not state.ir:
        state = state.with_ir(seeded_ir)
    signals.findings.extend(
        build_chapter_seed_finding(diagnostic)
        for diagnostic in chapter_seed_diagnostics
    )
    signals.findings.extend(chapter_seed_ingest_findings)
    append_chapter_seed_compiled_ops(compiled_ops_out, chapter_seed_diagnostics)

    # Adopt base-authored trailing flat sections into a base-declared empty
    # trailing chapter (the editor closed the chapter element too early). This is
    # a base-tree repair: the base source itself names the target chapter, and
    # the in-force consolidation nests the sections into it.
    adopted_ir, empty_chapter_adoptions = adopt_empty_trailing_chapter_flat_sections(
        state.ir
    )
    if adopted_ir is not state.ir:
        state = state.with_ir(adopted_ir)
        signals.findings.extend(
            Finding(
                kind="BASE_EMPTY_TRAILING_CHAPTER_ADOPTED",
                role=OBSERVATION_ROLE,
                stage="base_source_analysis",
                blocking=False,
                source_statute=plan.parent_id,
                detail={
                    "chapter_label": adoption.chapter_label,
                    "adopted_section_labels": list(adoption.adopted_section_labels),
                },
            )
            for adoption in empty_chapter_adoptions
        )

    if initial_population is not None:
        signals.parent_pre_process_state = state_snapshots.capture(state.ir)
        signals.parent_pre_process_revision = state.revision

    vts_skipped_targets: list[VtsSkippedTarget] = []
    vts_source_diagnostics: list[VtsSourceDiagnostic] = []
    prescan_diagnostics: list[PreScanRepealDiagnostic] = []
    repeal_schedule = pre_scan_repeal_targets(
        PreScanRepealTargetsRequest(
            muutoslait=plan.amendment_ids,
            corpus_store=corpus,
            parent_id=plan.parent_id,
            parent_title=plan.ctx.title,
            cutoff_date=plan.cutoff_date,
            effective_dates_by_amendment=_effective_dates_by_amendment_record(
                plan.amendment_records,
            ),
        ),
        PreScanRepealTargetsSinks(
            vts_skipped_targets_out=vts_skipped_targets,
            vts_source_diagnostics_out=vts_source_diagnostics,
            prescan_diagnostics_out=prescan_diagnostics,
        ),
    )
    signals.findings.extend(
        build_prescan_finding(record)
        for record in (*vts_skipped_targets, *vts_source_diagnostics, *prescan_diagnostics)
    )
    repeal_suffix = future_repeals_for_index(repeal_schedule)
    processed_amendment_titles: dict[str, str] = {}
    effective_migration_events_out = signals.migration_events
    record_titles = {
        str(record.get("statute_id") or ""): str(record.get("title") or "")
        for record in plan.amendment_records
    }
    record_edge_kinds = {
        str(record.get("statute_id") or ""): str(record.get("edge_kind") or "oracle_amendedBy")
        for record in plan.amendment_records
    }
    record_metadata = _selection_metadata_by_amendment_record(plan.amendment_records)

    def append_parent_source_terminal(
        *,
        slot: "FinlandParentSourcePlanSlot",
        terminal_kind: "FinlandParentSourceTerminalKind",
        input_state: ImmutableIRStateSnapshot,
        input_revision: int,
        returned_state: ReplayState | None,
        offsets: _ParentSourceProcessOffsets,
        invocation_subject: "FinlandParentSourceInvocationSubject | None" = None,
        parser_operation_partition_results: tuple["FinlandSourcePartitionResult", ...] = (),
        source_formula_construction_accounts: tuple["FinlandSourceFormulaOccurrenceAccount", ...] = (),
        original_process_result: FinlandProcessPhaseResult | None = None,
        unresolved_detail: str = "",
    ) -> None:
        if initial_population is None:
            return
        from lawvm.finland.checked_transition_history_ingress import (
            FinlandParentSourcePlanSlot,
            FinlandParentSourceProcessTerminal,
            FinlandParentSourceTerminalKind,
        )

        if type(slot) is not FinlandParentSourcePlanSlot:
            raise TypeError("parent process custody requires its frozen source slot")
        from lawvm.finland.parser_operation_partition_check import (
            ParserOperationPartitionAgreement, ParserOperationOutsideFamilyAgreement,
        )
        from lawvm.finland.amendment_source_unit.selected_unit_partition import (
            FinlandSelectedUnitPartitionAgreement,
        )
        if type(terminal_kind) is not FinlandParentSourceTerminalKind:
            raise TypeError("parent process custody requires a closed terminal kind")
        expected_waves = tuple(
            signals.checked_transition_history_expectations[
                offsets.expected_wave_start:
            ]
        )
        checked_waves = tuple(
            signals.checked_transition_history_evidence[offsets.checked_wave_start:]
        )
        process_evidence_rows = tuple(
            signals.composition_process_evidence[offsets.process_evidence_start:]
        )
        source_formula_results = tuple(
            signals.parent_source_formula_occurrence_results[
                offsets.source_formula_result_start:
            ]
        )
        detail = unresolved_detail
        if (
            len(expected_waves) > 1
            or len(checked_waves) > 1
            or len(process_evidence_rows) > 1
            or len(source_formula_results) > 1
            or len(parser_operation_partition_results) > 1
        ):
            terminal_kind = FinlandParentSourceTerminalKind.UNRESOLVED
            detail = (
                "one source process returned multiple checked custody rows where "
                "the bounded parent receiver retains one"
            )
        request_present = slot.source_formula_request is not None
        if terminal_kind in {
            FinlandParentSourceTerminalKind.CHECKED,
            FinlandParentSourceTerminalKind.ORDINARY,
            FinlandParentSourceTerminalKind.ZERO_OUTPUT,
        } and (
            len(parser_operation_partition_results) != 1
            or type(parser_operation_partition_results[0]) not in (
                ParserOperationPartitionAgreement,
                ParserOperationOutsideFamilyAgreement,
                FinlandSelectedUnitPartitionAgreement,
            )
        ):
            terminal_kind = FinlandParentSourceTerminalKind.UNRESOLVED
            suffix = "source process parser operation partition result is missing or disagreed"
            detail = f"{detail[:400 - len(suffix) - 3]} | {suffix}" if detail else suffix
        if (
            terminal_kind is not FinlandParentSourceTerminalKind.CHECKED
            and terminal_kind is not FinlandParentSourceTerminalKind.UNRESOLVED
            and len(parser_operation_partition_results) == 1
            and type(parser_operation_partition_results[0])
            is FinlandSelectedUnitPartitionAgreement
        ):
            terminal_kind = FinlandParentSourceTerminalKind.UNRESOLVED
            detail = "selected unit partition returned without checked-wave participation"
        if (
            terminal_kind is FinlandParentSourceTerminalKind.CHECKED
            and len(parser_operation_partition_results) == 1
            and type(parser_operation_partition_results[0]) is ParserOperationOutsideFamilyAgreement
        ):
            terminal_kind = FinlandParentSourceTerminalKind.UNRESOLVED
            detail = "outside-family handoff contradicts checked-wave participation"
        # Singleton projection only after original-body admission. Unsupported
        # expected/checked cardinality retains a discriminating witness instead
        # of collapsing to None (which previously looked like admissible absence).
        if len(expected_waves) == 1:
            expected_wave = expected_waves[0]
        elif len(expected_waves) > 1:
            expected_wave = expected_waves[0]
        else:
            expected_wave = None
        if len(checked_waves) == 1:
            checked_wave = checked_waves[0]
        elif len(checked_waves) > 1:
            checked_wave = checked_waves[0]
        else:
            checked_wave = None

        if len(process_evidence_rows) == 1:
            process_evidence = process_evidence_rows[0]
        elif len(process_evidence_rows) > 1:
            # Unsupported cardinality: retain a discriminating custody witness
            # (prefer non-benign populations) so influence-only clearing cannot
            # vacate multi-row process evidence into a silent absence.
            process_evidence = next(
                (
                    row
                    for row in process_evidence_rows
                    if _process_evidence_holds_non_benign_process_custody(row)
                ),
                process_evidence_rows[0],
            )
        else:
            process_evidence = None
        source_formula_result = (
            source_formula_results[0] if len(source_formula_results) == 1 else None
        )
        incomplete_checked_custody = (expected_wave is None) != (checked_wave is None)
        # Outside is only the distinct OutsideFamilyAgreement, never an empty
        # selected_operations PartitionAgreement. Caller request/sink presence
        # is observer accounting only — it must not impose checked-wave custody.
        proved_outside = (
            len(parser_operation_partition_results) == 1
            and type(parser_operation_partition_results[0])
            is ParserOperationOutsideFamilyAgreement
        )
        if incomplete_checked_custody:
            if terminal_kind not in {
                FinlandParentSourceTerminalKind.UNAVAILABLE,
                FinlandParentSourceTerminalKind.REJECTED,
                FinlandParentSourceTerminalKind.UNRESOLVED,
            }:
                terminal_kind = FinlandParentSourceTerminalKind.UNRESOLVED
            missing_custody_detail = (
                "checked-family custody returned without exactly one joined "
                "expected wave and checked process body"
            )
            if detail:
                prefix_limit = 400 - len(missing_custody_detail) - 3
                detail = f"{detail[:prefix_limit]} | {missing_custody_detail}"
            else:
                detail = missing_custody_detail
        returned_snapshot = (
            state_snapshots.capture(returned_state.ir)
            if returned_state is not None
            else None
        )
        # Outside terminals join operation/evidence populations to the original
        # FI process body. Temporal and migration carriers may still be extended
        # after that return by the bounded post-process lowering that publishes
        # the next apply prefix onto the signal bag; parent membership compares
        # terminal temporal populations to that aggregate, so Outside terminals
        # retain the post-process signal slice rather than the pre-synthesis
        # process return alone (which would drop a commence/expire that product
        # assembly still sees on the direct compiler-input population). Publish
        # the same exact carriers onto the retained original phase-result so
        # Outside SOURCE_PROCESS_JOIN identity against
        # original.temporal_events / original.migration_events stays sound.
        if (
            proved_outside
            and original_process_result is not None
            and process_evidence is not None
            and len(original_process_result.composition_process_evidence) == 1
            and process_evidence
            is original_process_result.composition_process_evidence[0]
        ):
            terminal_operations = process_evidence.emitted_operations
            terminal_temporal = tuple(
                signals.temporal_events[offsets.temporal_event_start:]
            )
            terminal_migrations = tuple(
                signals.migration_events[offsets.migration_event_start:]
            )
            if terminal_temporal is not original_process_result.temporal_events:
                object.__setattr__(
                    original_process_result,
                    "temporal_events",
                    terminal_temporal,
                )
            if terminal_migrations is not original_process_result.migration_events:
                object.__setattr__(
                    original_process_result,
                    "migration_events",
                    terminal_migrations,
                )
            # The Outside terminal publishes the post-process temporal/migration
            # prefix. Retain that same aggregate on the attempt-owned slice so
            # the checked non-rollback return preserves its exact event custody.
            if process_evidence.attempted_temporal_events != terminal_temporal:
                object.__setattr__(
                    process_evidence,
                    "attempted_temporal_events",
                    terminal_temporal,
                )
            if process_evidence.attempted_migration_events != terminal_migrations:
                object.__setattr__(
                    process_evidence,
                    "attempted_migration_events",
                    terminal_migrations,
                )
            if process_evidence.rollback is None:
                terminal_mutations = process_evidence.attempted_mutation_events
                terminal_audits = process_evidence.attempted_write_audits
                terminal_receipts = process_evidence.attempted_write_receipts
            else:
                # Rollback preserves attempted evidence on the rollback carrier;
                # installed terminal slices stay empty/restored.
                terminal_mutations = tuple(
                    signals.mutation_events[offsets.mutation_event_start:]
                )
                terminal_audits = tuple(
                    signals.write_audits[offsets.write_audit_start:]
                )
                terminal_receipts = tuple(
                    signals.write_receipts[offsets.write_receipt_start:]
                )
        else:
            terminal_operations = (
                tuple(lo_ops_out[offsets.operation_start:])
                if lo_ops_out is not None
                else ()
            )
            terminal_mutations = tuple(
                signals.mutation_events[offsets.mutation_event_start:]
            )
            terminal_audits = tuple(signals.write_audits[offsets.write_audit_start:])
            terminal_receipts = tuple(
                signals.write_receipts[offsets.write_receipt_start:]
            )
            terminal_temporal = tuple(
                signals.temporal_events[offsets.temporal_event_start:]
            )
            terminal_migrations = tuple(
                signals.migration_events[offsets.migration_event_start:]
            )
        if (
            terminal_kind is FinlandParentSourceTerminalKind.CHECKED
            and checked_wave is not None
            and process_evidence is not None
        ):
            from lawvm.core.temporal import TemporalEvent
            from lawvm.core.timeline_results import TimelineCommittedVersionInput

            committed_terminals = tuple(
                row
                for row in checked_wave.wave_evidence.account.member_terminals
                if type(row) is TimelineCommittedVersionInput
            )
            expiries = {
                row.candidate_facts.expires
                for row in committed_terminals
                if row.candidate_facts.expires
            }
            if len(expiries) == 1:
                (expiry,) = expiries
                target_paths = {
                    row.resolved_target_path
                    for row in committed_terminals
                    if row.candidate_facts.expires == expiry
                }

                def _represented_expiry_event(event: object) -> bool:
                    if type(event) is not TemporalEvent:
                        return False
                    return (
                        event.kind == "expire"
                        and event.expires == expiry
                        and event.effective == ""
                        and event.activation_rule is None
                        and event.source is not None
                        and event.source.statute_id == slot.source_work_id
                        and event.scope.target_statute
                        == checked_wave.wave_evidence.account.affected_work_id
                        and not event.scope.address_prefixes
                        and not event.scope.predicates
                        and bool(event.scope.exact_addresses)
                        and all(
                            address.path in target_paths
                            for address in event.scope.exact_addresses
                        )
                        and event.target_operation is None
                    )

                def _represented_lifecycle_expiry(lifecycle_event: object) -> bool:
                    """The contribution version already owns this exact expiry."""

                    if _represented_expiry_event(
                        getattr(lifecycle_event, "temporal_event", None)
                    ):
                        return True
                    kind = getattr(lifecycle_event, "kind", None)
                    if kind not in {"expire_effect", "change_effect_expiry"}:
                        return False
                    if (
                        getattr(lifecycle_event, "expires", "") != expiry
                        and getattr(lifecycle_event, "effective", "") != expiry
                    ):
                        return False
                    effect = getattr(lifecycle_event, "effect", None)
                    if effect is None or (
                        getattr(effect, "target_statute", "")
                        != checked_wave.wave_evidence.account.affected_work_id
                    ):
                        return False
                    address = getattr(effect, "target_address", None)
                    return address is not None and address.path in target_paths

                original_count = len(terminal_temporal)
                terminal_temporal = tuple(
                    event
                    for event in terminal_temporal
                    if not _represented_expiry_event(event)
                )
                if len(terminal_temporal) != original_count:
                    signals.temporal_events[
                        offsets.temporal_event_start:
                        offsets.temporal_event_start + original_count
                    ] = terminal_temporal
                    process_evidence = dataclasses_replace(
                        process_evidence,
                        attempted_temporal_events=tuple(
                            event
                            for event in process_evidence.attempted_temporal_events
                            if not _represented_expiry_event(event)
                        ),
                    )
                retained_lifecycle = tuple(
                    (
                        dataclasses_replace(
                            event,
                            executable=False,
                            temporal_event=None,
                        )
                        if event.executable
                        and _represented_lifecycle_expiry(event)
                        else event
                    )
                    for event in signals.effect_lifecycle_events
                )
                if retained_lifecycle != tuple(signals.effect_lifecycle_events):
                    signals.effect_lifecycle_events[:] = retained_lifecycle
        source_compilation_account = None
        if (
            original_process_result is not None
            and original_process_result.source_compilation_history_accounts
        ):
            if len(original_process_result.source_compilation_history_accounts) != 1:
                terminal_kind = FinlandParentSourceTerminalKind.UNRESOLVED
                detail = (
                    "one source process returned multiple source-compilation "
                    "history accounts where the bounded parent receiver retains one"
                )
            else:
                source_compilation_account = (
                    original_process_result.source_compilation_history_accounts[0]
                )
        # Influence-only source-negative: omit process rails so receiving does
        # not invent EMPTY_CAPTURE unresolved member-emission custody. Admit
        # only after one deterministic validator over the original custody
        # bodies (cardinality, snapshot commitments, parent join, and complete
        # benign emptiness) — never from projected singletons alone.
        if (
            terminal_kind is FinlandParentSourceTerminalKind.UNRESOLVED
            and source_compilation_account is not None
            and source_compilation_account.influence_count >= 1
            and source_compilation_account.source_compilation_provenance is not None
            and expected_wave is None
            and checked_wave is None
            and returned_snapshot is not None
            and returned_state is not None
            and returned_snapshot.same_canonical_tree(input_state)
            and returned_state.revision == input_revision
            and not terminal_operations
            and not terminal_mutations
            and not terminal_audits
            and not terminal_receipts
            and not terminal_temporal
            and not terminal_migrations
            and _original_process_custody_admits_influence_only_absence(
                expected_waves=expected_waves,
                checked_waves=checked_waves,
                process_evidence_rows=process_evidence_rows,
                parser_operation_partition_results=(
                    parser_operation_partition_results
                ),
                source_formula_construction_accounts=(
                    source_formula_construction_accounts
                ),
                source_formula_occurrence_results=source_formula_results,
                original_process_result=original_process_result,
                parent_slot=slot,
                producer_capture=signals.parent_normalization_captures[slot.order_index],
                source_compilation_history_account=source_compilation_account,
                input_state=input_state,
                input_revision=input_revision,
                base_state=initial_population.initial_state,
                returned_snapshot=returned_snapshot,
                returned_revision=returned_state.revision,
            )
        ):
            process_evidence = None
        signals.parent_source_terminals.append(
            FinlandParentSourceProcessTerminal(
                source_work_id=slot.source_work_id,
                order_index=slot.order_index,
                terminal_kind=terminal_kind,
                source_formula_request_present=request_present,
                input_state=input_state,
                input_revision=input_revision,
                returned_state=returned_snapshot,
                returned_revision=(
                    returned_state.revision if returned_state is not None else None
                ),
                process_evidence=process_evidence,
                expected_source_wave=expected_wave,
                checked_wave_evidence=checked_wave,
                source_formula_occurrence_result=source_formula_result,
                operations=terminal_operations,
                mutation_events=terminal_mutations,
                write_audits=terminal_audits,
                write_receipts=terminal_receipts,
                temporal_events=terminal_temporal,
                migration_events=terminal_migrations,
                source_formula_occurrence_results=source_formula_results,
                parser_operation_partition_results=parser_operation_partition_results,
                source_formula_construction_accounts=source_formula_construction_accounts,
                original_process_result=original_process_result,
                source_compilation_history_account=source_compilation_account,
                invocation_subject=invocation_subject,
                unresolved_detail=detail,
            )
        )

    for idx, mid in enumerate(plan.amendment_ids):
        draft_active = (
            draft_evidence_inputs is not None
            and mid == FI_DRAFT_AMENDING_WORK_ID
        )
        lo_ops_start = len(lo_ops_out) if lo_ops_out is not None else 0
        parent_slot = (
            initial_population.source_slots[idx]
            if initial_population is not None
            else None
        )
        parent_input_state = (
            state_snapshots.capture(state.ir) if parent_slot is not None else None
        )
        parent_input_revision = state.revision
        parent_process_offsets = _ParentSourceProcessOffsets(
            operation_start=lo_ops_start,
            failed_op_start=(len(failed_ops_out) if failed_ops_out is not None else 0),
            mutation_event_start=len(signals.mutation_events),
            write_audit_start=len(signals.write_audits),
            write_receipt_start=len(signals.write_receipts),
            temporal_event_start=len(signals.temporal_events),
            migration_event_start=len(signals.migration_events),
            expected_wave_start=len(signals.checked_transition_history_expectations),
            checked_wave_start=len(signals.checked_transition_history_evidence),
            process_evidence_start=len(signals.composition_process_evidence),
            source_formula_result_start=len(
                signals.parent_source_formula_occurrence_results
            ),
        )
        parent_source_formula_result_sink: (
            list["FinlandSourceFormulaOccurrenceResult"] | None
        ) = [] if parent_slot is not None else None
        parent_source_formula_results_transferred = False
        parent_source_parser_partition_sink: list["FinlandSourcePartitionResult"] | None = (
            [] if parent_slot is not None else None
        )
        normalization_captures: list[FrontendNormalizationCapture] | None = (
            [] if parent_slot is not None else None
        )

        def transfer_parent_source_formula_results(
            source_result_sink: (
                list["FinlandSourceFormulaOccurrenceResult"] | None
            ) = parent_source_formula_result_sink,
        ) -> None:
            nonlocal parent_source_formula_results_transferred
            if source_result_sink is None:
                return
            if parent_source_formula_results_transferred:
                raise RuntimeError(
                    "parent source formula result rows were transferred twice"
                )
            if source_result_sink is signals.parent_source_formula_occurrence_results:
                raise RuntimeError(
                    "parent source formula result sink aliases its aggregate"
                )
            signals.parent_source_formula_occurrence_results.extend(
                source_result_sink
            )
            parent_source_formula_results_transferred = True

        signal_counts_before: ReplayCheckpointSignalOffsets | None = None
        if checkpoint_callback is not None:
            signal_counts_before = _checkpoint_signal_counts(
                signals,
                compiled_ops_out=compiled_ops_out,
                lo_ops_out=lo_ops_out,
                failed_ops_out=failed_ops_out,
            )
        future_repeals = repeal_suffix[idx] if idx < len(repeal_suffix) else set()
        expression_source_pair = None
        expression_source_gap = None
        if plan.expression_lane is not None:
            preflight_gap = expression_source_gaps.get(mid)
            if preflight_gap is not None:
                record = plan.amendment_records[idx]
                effective_date = str(record.get("effective_date") or "")
                signals.source_pathologies.append(
                    SourcePathology(
                        code="fi.expression_lane.amendment_payload_source_gap",
                        message=(
                            "Paired expression replay left one amendment as an "
                            "explicit gap because its payload-language source XML "
                            "is absent; no other language was substituted."
                        ),
                        source_statute=mid,
                        detail=_source_pathology_detail({
                            "rule_id": "fi.expression_lane.amendment_payload_source_gap.v1",
                            "family": "source_pathology",
                            "phase": "amendment_source_acquisition",
                            "parent_statute": plan.parent_id,
                            "language": plan.expression_lane.payload_language.value,
                            "effective_date": effective_date,
                            "operation_language": (
                                plan.expression_lane.operation_language.value
                            ),
                            "strict_disposition": "record_gap",
                            "source_exception": str(preflight_gap),
                            "preflight": True,
                            **preflight_gap.as_detail(),
                        }),
                    )
                )
                # Keep the FI operation source available to the ordinary
                # compiler.  The process boundary receives a typed gap and
                # authorizes only payload-free legal operations.
                expression_source_gap = preflight_gap
            else:
                expression_source_gap = None
            if expression_source_gap is None:
                try:
                    expression_source_pair = plan.expression_lane.source_pair(
                        require_expression_source_reader(corpus),
                        mid,
                    )
                except ExpressionLaneSourceMissing as exc:
                    if not plan.expression_lane.allow_missing_payload_source:
                        raise
                    record = plan.amendment_records[idx]
                    effective_date = str(record.get("effective_date") or "")
                    signals.source_pathologies.append(
                        SourcePathology(
                            code="fi.expression_lane.amendment_payload_source_gap",
                            message=(
                                "Paired expression replay left one amendment as an "
                                "explicit gap because its payload-language source XML "
                                "is absent; no other language was substituted."
                            ),
                            source_statute=mid,
                            detail={
                                "rule_id": "fi.expression_lane.amendment_payload_source_gap.v1",
                                "family": "source_pathology",
                                "phase": "amendment_source_acquisition",
                                "parent_statute": plan.parent_id,
                                "language": plan.expression_lane.payload_language.value,
                                "effective_date": effective_date,
                                "operation_language": (
                                    plan.expression_lane.operation_language.value
                                ),
                                "strict_disposition": "record_gap",
                                "source_exception": str(exc),
                            },
                        )
                    )
                    if parent_slot is not None and parent_input_state is not None:
                        from lawvm.finland.checked_transition_history_ingress import (
                            FinlandParentSourceTerminalKind,
                        )

                        append_parent_source_terminal(
                            slot=parent_slot,
                            terminal_kind=FinlandParentSourceTerminalKind.UNAVAILABLE,
                            input_state=parent_input_state,
                            input_revision=parent_input_revision,
                            returned_state=state,
                            offsets=parent_process_offsets,
                            unresolved_detail=(
                                "the selected expression source was unavailable and "
                                "did not enter process_muutoslaki"
                            ),
                        )
                    continue
        canonical_stage_start = len(signals.canonical_op_stages)
        # Qualified W3A selected-family: pre-process admit once, then bind the
        # handoff so in-process WAIST #1 does not re-choose/reread. Unmatched
        # pairs keep compiler_source_handoff=None (incumbent unbound path) and
        # disclose retained outside-profile compatibility so process returns
        # the outside disposition (non-authorizing).
        compiler_source_handoff = construct_selected_compiler_source_process_handoff(
            corpus,
            amendment_id=mid,
            parent_id=plan.parent_id,
        )
        amendment_strict_profile = strict_profile
        provision_cli = (
            (_ordinary_cli_bound_amendment_policy and plan.replay_mode == "official_consolidation")
            or (_ordinary_dated_amendment_policy and plan.replay_mode == "legal_pit")
        )
        dated_whole_work_read = (
            _dated_whole_work_amendment_policy and plan.replay_mode == "legal_pit"
        )
        if (
            (provision_cli or dated_whole_work_read)
            and strict_profile is None
            and plan.expression_lane is None
            and parent_slot is not None
            and compiler_source_handoff is not None
            and _matches_reviewed_primary_amendment_use(
                plan, mid, parent_slot, compiler_source_handoff,
            )
        ):
            if provision_cli:
                from lawvm.finland.strict_profile import FINLAND_INGESTION_V1

                amendment_strict_profile = FINLAND_INGESTION_V1
            else:
                from lawvm.finland.strict_profile import FINLAND_DATED_WHOLE_WORK_SHOW_V1

                amendment_strict_profile = FINLAND_DATED_WHOLE_WORK_SHOW_V1
        from lawvm.finland.subsection_context_account import SparseReplacementReplayPrefix

        def capture_sparse_replay_prefix(
            current_slot: "FinlandParentSourcePlanSlot | None" = parent_slot,
            input_snapshot: ImmutableIRStateSnapshot | None = parent_input_state,
            input_tree: IRNode = state.ir,
            input_revision: int = parent_input_revision,
        ) -> SparseReplacementReplayPrefix:
            if not (current_slot is not None and input_snapshot is not None):
                raise AssertionError("invariant violated: current_slot is not None and input_snapshot is not None")
            return SparseReplacementReplayPrefix(
                current_slot,
                input_snapshot,
                input_tree,
                input_revision,
                tuple(signals.parent_source_terminals[:current_slot.order_index]),
            )

        process_request = ProcessAmendmentRequest(
                amendment_id=mid,
                state=state,
                ctx=plan.ctx,
                replay_mode=plan.replay_mode,
                parent_id=plan.parent_id,
                strict_profile=amendment_strict_profile,
                chapter_seed_skip=chapter_seed_skip,
                corpus=corpus,
                future_repeals=future_repeals if future_repeals else None,
                prior_migration_events=tuple(effective_migration_events_out),
                prior_temporal_events=tuple(signals.temporal_events),
                processed_amendment_titles=processed_amendment_titles,
                selection_metadata=record_metadata.get(str(mid)),
                expression_source_pair=expression_source_pair,
                expression_source_gap=expression_source_gap,
                amendment_edge_kind=record_edge_kinds.get(str(mid), "oracle_amendedBy"),
                parent_source_slot=parent_slot,
                capture_sparse_replay_prefix=(
                    capture_sparse_replay_prefix
                    if parent_slot is not None and parent_input_state is not None
                    else None
                ),
                source_formula_occurrence_request=(
                    parent_slot.source_formula_request
                    if parent_slot is not None
                    else None
                ),
                retain_history_composition_process_evidence=(
                    retain_history_composition_process_evidence
                    or initial_population is not None
                ),
                draft_label_trust_policy=(
                    draft_evidence_inputs.label_trust_policy
                    if draft_active
                    else None
                ),
                draft_closed_label_attestation=(
                    draft_evidence_inputs.closed_label_attestation
                    if draft_active
                    else None
                ),
                draft_promotion_assessment_policy=(
                    draft_evidence_inputs.promotion_assessment_policy
                    if draft_active
                    else None
                ),
                draft_transition_context=(
                    draft_evidence_inputs.transition_context
                    if draft_active
                    else None
                ),
                draft_transition_selection=(
                    draft_evidence_inputs.transition_selection
                    if draft_active
                    else None
                ),
                draft_local_namespace_owner=(
                    draft_evidence_inputs.local_namespace_owner
                    if draft_active
                    else None
                ),
                compiler_source_handoff=compiler_source_handoff,
                explicit_outside_selected_family_compatibility=(
                    compiler_source_handoff is None
                ),
            )
        process_sinks = signals.process_sinks(
                compiled_ops_out=compiled_ops_out,
                lo_ops_out=lo_ops_out,
                failed_ops_out=failed_ops_out,
                migration_events_out=effective_migration_events_out,
                temporal_events_out=signals.temporal_events,
                draft_local_transition_commits_out=(
                    signals.draft_local_transition_commits
                    if draft_active
                    else None
                ),
                draft_main_fold_publications_out=(
                    signals.draft_main_fold_publications
                    if draft_active
                    else None
                ),
                source_group_binding_results_out=(
                    signals.source_group_binding_results
                    if capture_source_group_bindings
                    else None
                ),
                ordinary_candidate_dossiers_out=(
                    signals.ordinary_candidate_dossiers
                    if capture_ordinary_candidate_dossiers
                    else None
                ),
                promotion_apply_occurrences_out=(
                    signals.promotion_apply_occurrences
                ),
                ordinary_apply_subject_crosswalk_rejections_out=(
                    signals.ordinary_apply_subject_crosswalk_rejections
                ),
                promotion_apply_terminal_residuals_out=(
                    signals.promotion_apply_terminal_residuals
                ),
                fi_creation_observations_out=(
                    signals.fi_creation_observations
                ),
                fi_creation_canonical_members_out=(
                    signals.fi_creation_canonical_members
                ),
                source_formula_occurrence_results_out=(
                    parent_source_formula_result_sink
                ),
                parser_operation_partition_results_out=parent_source_parser_partition_sink,
                normalization_capture_out=normalization_captures,
            )

        # Every actual process call on a planned slot is captured here before
        # it runs; the terminal joins the sole captured subject.
        parent_invocation_subjects: list["FinlandParentSourceInvocationSubject"] = []

        def invoke_amendment_process(
            process_request_for_source: ProcessAmendmentRequest = process_request,
            process_sinks_for_source: ProcessAmendmentSinks = process_sinks,
            source_slot: "FinlandParentSourcePlanSlot | None" = parent_slot,
            input_state: ImmutableIRStateSnapshot | None = parent_input_state,
            input_revision: int = parent_input_revision,
            source_offsets: _ParentSourceProcessOffsets = parent_process_offsets,
            source_partition_results: list["FinlandSourcePartitionResult"] | None = parent_source_parser_partition_sink,
            invocation_subjects_out: list["FinlandParentSourceInvocationSubject"] = parent_invocation_subjects,
        ) -> PhaseResult[ReplayState]:
            if source_slot is not None and input_state is not None:
                invocation_subjects_out.append(
                    _capture_parent_source_invocation_subject(
                        process_request_for_source,
                        input_state=input_state,
                        input_revision=input_revision,
                    )
                )
            try:
                result = process_muutoslaki(
                    process_request_for_source,
                    process_sinks_for_source,
                )
            except Exception as exc:
                transfer_parent_source_formula_results()
                if source_slot is not None and input_state is not None:
                    from lawvm.finland.checked_transition_history_ingress import (
                        FinlandParentSourceTerminalKind,
                    )

                    append_parent_source_terminal(
                        slot=source_slot,
                        terminal_kind=FinlandParentSourceTerminalKind.UNRESOLVED,
                        input_state=input_state,
                        input_revision=input_revision,
                        returned_state=None,
                        offsets=source_offsets,
                        invocation_subject=invocation_subjects_out[-1],
                        parser_operation_partition_results=tuple(source_partition_results or ()),
                        unresolved_detail=(
                            "process_muutoslaki raised at the retained source boundary: "
                            f"{type(exc).__name__}: {str(exc)[:300]}"
                        ),
                    )
                raise
            transfer_parent_source_formula_results()
            return result

        _pm_result = invoke_amendment_process()
        if parent_slot is not None and normalization_captures is not None and len(normalization_captures) == 1:
            signals.parent_normalization_captures[parent_slot.order_index] = normalization_captures[0]
        if type(_pm_result) is FinlandProcessPhaseResult:
            signals.checked_transition_history_expectations.extend(
                _pm_result.expected_source_waves
            )
            signals.checked_transition_history_evidence.extend(
                _pm_result.checked_transition_history_evidence
            )
            signals.composition_process_evidence.extend(
                _pm_result.composition_process_evidence
            )
        state = _pm_result.output
        if len(signals.canonical_op_stages) > canonical_stage_start:
            from lawvm.finland.replay_products import FiSourceCompilationStage

            signals.source_compilation_stages.extend(
                FiSourceCompilationStage(amendment_id=mid, stage=stage)
                for stage in signals.canonical_op_stages[canonical_stage_start:]
            )
        processed_amendment_titles[str(mid)] = record_titles.get(str(mid), "")
        phase_findings = _pm_result.findings()
        signals.temporal_events.extend(_pm_result.temporal_events)
        # Publish the existing typed FI temporal fallback immediately after an
        # amendment so the next apply boundary receives a canonical temporal
        # prefix.  This is the same bounded lowering used by product assembly;
        # carrying it forward here prevents an apply proof from consulting
        # source dates directly while preserving the eventual event population.
        if lo_ops_out is not None:
            from lawvm.finland.replay_products import (
                _merge_temporal_events,
                _temporal_events_from_lo_ops,
            )

            synthesized_temporal_events = _temporal_events_from_lo_ops(
                list(lo_ops_out[lo_ops_start:]),
                target_statute=plan.parent_id,
                covered_commence_group_ids=frozenset(
                    event.group_id
                    for event in signals.temporal_events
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
                    for event in signals.temporal_events
                    if event.kind == "expire"
                    and event.group_id
                    and event.expires
                ),
            )
            signals.temporal_events[:] = list(
                _merge_temporal_events(
                    tuple(signals.temporal_events),
                    synthesized_temporal_events,
                )
            )
        append_unique_effect_refs(
            signals.source_effects,
            _pm_result.source_effects,
            subject="replay phase result",
        )
        append_unique_effect_relations(
            signals.effect_relations,
            _pm_result.effect_relations,
            subject="replay phase result",
        )
        append_unique_effect_lifecycle_events(
            signals.effect_lifecycle_events,
            _pm_result.effect_lifecycle_events,
            subject="replay phase result",
        )
        signals.findings.extend(phase_findings)
        if parent_slot is not None and parent_input_state is not None:
            from lawvm.finland.checked_transition_history_ingress import (
                FinlandParentSourceTerminalKind,
            )

            returned_snapshot = state_snapshots.capture(state.ir)
            returned_body_matches_input = returned_snapshot.same_canonical_tree(
                parent_input_state
            )
            new_checked_wave_count = (
                len(signals.checked_transition_history_evidence)
                - parent_process_offsets.checked_wave_start
            )
            new_expected_wave_count = (
                len(signals.checked_transition_history_expectations)
                - parent_process_offsets.expected_wave_start
            )
            original_fi_result = (
                _pm_result if type(_pm_result) is FinlandProcessPhaseResult else None
            )
            # Prefer the original returned-body partition anchor when present;
            # exception paths may retain only the sink copy.
            if original_fi_result is not None and (
                original_fi_result.parser_operation_partition_results
            ):
                source_partition_rows = (
                    original_fi_result.parser_operation_partition_results
                )
            else:
                source_partition_rows = tuple(parent_source_parser_partition_sink or ())
            if (
                new_checked_wave_count == 1
                and new_expected_wave_count == 1
            ):
                terminal_kind = (
                    FinlandParentSourceTerminalKind.CHECKED
                )
            elif (
                new_checked_wave_count != 0
                or new_expected_wave_count != 0
            ):
                # Partial checked-wave custody that is not exactly one
                # expected/evidence pair remains unresolved. Observer request
                # presence and replay mode must not select a different terminal
                # kind for the same retained wave population.
                terminal_kind = FinlandParentSourceTerminalKind.UNRESOLVED
            elif (
                failed_ops_out is not None
                and len(failed_ops_out) > parent_process_offsets.failed_op_start
            ):
                terminal_kind = FinlandParentSourceTerminalKind.REJECTED
            elif (
                returned_body_matches_input
                and state.revision == parent_input_revision
                and (
                    lo_ops_out is None
                    or not tuple(lo_ops_out[lo_ops_start:])
                )
                and len(signals.mutation_events)
                == parent_process_offsets.mutation_event_start
                and len(signals.write_audits)
                == parent_process_offsets.write_audit_start
                and len(signals.write_receipts)
                == parent_process_offsets.write_receipt_start
                and len(signals.temporal_events)
                == parent_process_offsets.temporal_event_start
                and len(signals.migration_events)
                == parent_process_offsets.migration_event_start
            ):
                # Prefer influence-only UNRESOLVED when source-compilation
                # history retains unresolved influence without a checked wave.
                history_accounts = (
                    original_fi_result.source_compilation_history_accounts
                    if original_fi_result is not None
                    else ()
                )
                if (
                    len(history_accounts) == 1
                    and history_accounts[0].influence_count >= 1
                    and history_accounts[0].source_compilation_provenance is not None
                ):
                    terminal_kind = FinlandParentSourceTerminalKind.UNRESOLVED
                else:
                    terminal_kind = FinlandParentSourceTerminalKind.ZERO_OUTPUT
            else:
                from lawvm.finland.parser_operation_partition_check import (
                    ParserOperationOutsideFamilyAgreement,
                    ParserOperationPartitionAgreement,
                )

                # Empty terminal-bound forward with unchanged body must not
                # fall through to ORDINARY when amendment-wide signal counters
                # grew for other reasons — receiving joins on the terminal
                # slice (SOURCE_PROCESS_JOIN otherwise). Covers Outside and
                # in-profile Agreement pending-compose / empty-forward shapes;
                # nonempty forwards land on the amendment lo_ops slice by
                # kind-selection time.
                empty_forward_terminal = (
                    returned_body_matches_input
                    and state.revision == parent_input_revision
                    and len(source_partition_rows) == 1
                    and type(source_partition_rows[0])
                    in (
                        ParserOperationOutsideFamilyAgreement,
                        ParserOperationPartitionAgreement,
                    )
                    and original_fi_result is not None
                    and (
                        lo_ops_out is None
                        or not tuple(lo_ops_out[lo_ops_start:])
                    )
                )
                if empty_forward_terminal:
                    history_accounts = (
                        original_fi_result.source_compilation_history_accounts
                    )
                    if (
                        len(history_accounts) == 1
                        and history_accounts[0].influence_count >= 1
                        and history_accounts[0].source_compilation_provenance
                        is not None
                    ):
                        terminal_kind = FinlandParentSourceTerminalKind.UNRESOLVED
                    else:
                        terminal_kind = FinlandParentSourceTerminalKind.ZERO_OUTPUT
                else:
                    terminal_kind = FinlandParentSourceTerminalKind.ORDINARY
            if len(parent_invocation_subjects) != 1:
                raise RuntimeError(
                    "FI_PARENT_SOURCE_INVOCATION_CUSTODY: one parent source slot "
                    "requires exactly one captured process invocation"
                )
            append_parent_source_terminal(
                slot=parent_slot,
                terminal_kind=terminal_kind,
                input_state=parent_input_state,
                input_revision=parent_input_revision,
                returned_state=state,
                offsets=parent_process_offsets,
                invocation_subject=parent_invocation_subjects[0],
                parser_operation_partition_results=source_partition_rows,
                source_formula_construction_accounts=(
                    original_fi_result.source_formula_construction_accounts
                    if original_fi_result is not None
                    else ()
                ),
                original_process_result=original_fi_result,
                unresolved_detail=(
                    "source-compilation retained unresolved influence without a "
                    "checked wave"
                    if (
                        terminal_kind is FinlandParentSourceTerminalKind.UNRESOLVED
                        and original_fi_result is not None
                        and len(
                            original_fi_result.source_compilation_history_accounts
                        )
                        == 1
                        and original_fi_result.source_compilation_history_accounts[
                            0
                        ].influence_count
                        >= 1
                    )
                    else (
                        "checked-family custody did not return exactly one "
                        "expected wave and checked process body"
                        if terminal_kind is FinlandParentSourceTerminalKind.UNRESOLVED
                        else ""
                    )
                ),
            )
        # Per-amendment invariant checks are expensive for heavily-amended
        # statutes (O(amendments * nodes)).  Skip them when the final
        # post-process check (below) is sufficient — i.e. when the caller
        # did not request a checkpoint callback (diagnostic/explain mode).
        if checkpoint_callback is not None:
            sorted_ir = _resort_children(state.ir)
            for violation in check_tree_invariants(sorted_ir):
                signals.findings.append(
                    build_tree_invariant_finding(
                        violation=violation,
                        source_statute=mid,
                        phase="post_amendment",
                        message="Replay tree invariant violated after amendment application.",
                    )
                )

        # The checkpoint is the complete per-amendment boundary.  Emit it only
        # after every signal stream owned by this amendment has been finalized:
        # temporal lowering/synthesis, effect relations/lifecycle events, phase
        # findings, and the optional post-amendment invariant scan above.  The
        # callback remains observation-only, but consumers that build a
        # transition account may now safely correlate the checkpoint with the
        # caller-owned typed signal sinks without racing a late append.
        if checkpoint_callback is not None:
            _cp_state = state  # capture for lazy closure
            if signal_counts_before is None:
                raise RuntimeError(
                    "checkpoint signal counts were not captured before the amendment"
                )
            signal_counts_after = _checkpoint_signal_counts(
                signals,
                compiled_ops_out=compiled_ops_out,
                lo_ops_out=lo_ops_out,
                failed_ops_out=failed_ops_out,
            )
            checkpoint_callback(ReplayCheckpoint(
                parent_id=plan.parent_id,
                amendment_id=mid,
                step_index=idx,
                total_steps=len(plan.amendment_ids),
                serialize_text=lambda _s=_cp_state: _serialize_text(_s.ir),
                ir_snapshot=lambda _s=_cp_state: _s.ir,
                signal_offsets=_checkpoint_signal_ranges(
                    signal_counts_before,
                    signal_counts_after,
                ),
            ))

    if initial_population is None:
        state = state.with_ir(
            post_process_tree(
                state.ir,
                plan.replay_profile.normalize_replay_text,
            )
        )
    else:
        from lawvm.finland.checked_transition_history_ingress import (
            FinlandParentFinalizationObservation,
        )

        finalizer_before = state_snapshots.capture(state.ir)
        finalizer_before_revision = state.revision
        operations_before_finalizer = tuple(lo_ops_out or ())
        temporal_events_before_finalizer = tuple(signals.temporal_events)
        migration_events_before_finalizer = tuple(signals.migration_events)
        write_receipts_before_finalizer = tuple(signals.write_receipts)
        mutation_events_before_finalizer = tuple(signals.mutation_events)
        write_audits_before_finalizer = tuple(signals.write_audits)
        finalized_ir = post_process_tree(
            state.ir,
            plan.replay_profile.normalize_replay_text,
        )
        finalized_snapshot = state_snapshots.capture(finalized_ir)
        state = state.with_ir(finalized_ir)
        installed_snapshot = state_snapshots.capture(state.ir)
        raw_parent_return = state_snapshots.capture(state.ir)
        signals.parent_finalization_observation = FinlandParentFinalizationObservation(
            before_state=finalizer_before,
            before_revision=finalizer_before_revision,
            returned_state=finalized_snapshot,
            returned_revision=state.revision,
            installed_state=installed_snapshot,
            installed_revision=state.revision,
            raw_parent_return=raw_parent_return,
            raw_parent_return_revision=state.revision,
            replay_mode=plan.replay_mode,
            normalize_replay_text=plan.replay_profile.normalize_replay_text,
            invocation_count=1,
            operations_before=operations_before_finalizer,
            operations_after=tuple(lo_ops_out or ()),
            temporal_events_before=temporal_events_before_finalizer,
            temporal_events_after=tuple(signals.temporal_events),
            migration_events_before=migration_events_before_finalizer,
            migration_events_after=tuple(signals.migration_events),
            write_receipts_before=write_receipts_before_finalizer,
            write_receipts_after=tuple(signals.write_receipts),
            mutation_events_before=mutation_events_before_finalizer,
            mutation_events_after=tuple(signals.mutation_events),
            write_audits_before=write_audits_before_finalizer,
            write_audits_after=tuple(signals.write_audits),
        )
    # Sort before checking so transient sort_order violations from post-processing
    # are not emitted as replay findings.
    sorted_ir = _resort_children(state.ir)
    for violation in check_tree_invariants(sorted_ir):
        signals.findings.append(
            build_tree_invariant_finding(
                violation=violation,
                source_statute=plan.parent_id,
                phase="post_process",
                message="Replay tree invariant violated after replay post-processing.",
            )
        )

    if logger is not None and logger.isEnabledFor(10):  # logging.DEBUG
        for violation in check_tree_invariants(state.ir):
            logger.debug("  INVARIANT: %s", violation.message)

    capture_sinks.export_legacy_destinations()
    if signal_buffers is None:
        signals.export_legacy_destinations()
    return state


__all__ = [
    "ReplayPlan",
    "ReplaySignalBuffers",
    "append_chapter_seed_compiled_ops",
    "prepare_replay_plan",
    "populate_replay_meta",
    "execute_replay_plan",
]
