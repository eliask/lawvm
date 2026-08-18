"""Explicit replay-plan stages for the Finnish frontend."""
from __future__ import annotations

import datetime as dt
import hashlib
from collections.abc import Iterable, Mapping, MutableMapping
from dataclasses import dataclass, replace as dataclasses_replace
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Literal, Optional

from lxml import etree

if TYPE_CHECKING:
    from lawvm.core.source_read_result import SourceReadResult
    from lawvm.core.stage_result import StageResult
    from lawvm.finland.replay_products import FiSourceCompilationStage
    from lawvm.finland.ops import ResolvedOp
    from lawvm.finland.process_acquisition import FiSourceWitnessProjection
    from lawvm.finland.source_group_binding import FiSourceGroupBinding
    from lawvm.finland.ordinary_candidate_population import (
        FiOrdinaryCandidateDossierResult,
    )
    from lawvm.finland.fi_s2_member_account import FiS2MemberSlotScopeAccount
    from lawvm.finland.pilot_execution_admission import (
        FiPilotLocalCommitResult,
        FiPilotMainFoldPublicationResult,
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
    from lawvm.finland.replay_request import FiPilotReplayEvidenceInputs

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
from lawvm.core.regex_recognition_coverage import RegexRecognitionCoverage
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.phase_result import Finding, OBLIGATION_ROLE, OBSERVATION_ROLE, PhaseResult
from lawvm.core.replay_contracts import (
    ReplayCheckpoint,
    ReplayCheckpointCallback,
    ReplayCheckpointSignalOffsets,
    ReplaySignalRange,
)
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
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.pilot_text_occurrence import FI_PILOT_AMENDING_WORK_ID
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
    restore_amendment_source_correction_evidence,
)
from lawvm.finland.vts import VtsSkippedTarget, VtsSourceDiagnostic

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
    base_source_correction_op_ids: tuple[str, ...] = ()
    amendment_selection_residuals: tuple[AmendmentSourcePathology, ...] = ()
    expression_lane: FinlandExpressionLane | None = None
    base_expression_source_pair: FinlandExpressionSourcePair | None = None
    # Evidence-only raw payload IR captured before FI structure is projected
    # onto the selected expression.  The legal-state ``ctx.base_ir`` remains
    # the projected FI-structure/SV-text tree; this carrier lets later
    # comparison accounting cite the authentic payload shape without
    # reparsing source bytes behind the typed source waist.
    base_expression_payload_source_ir: IRNode | None = None
    base_expression_structure_projection: ExpressionStructureProjection | None = None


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

    findings_out: Optional[List[Finding]] = None
    source_pathologies_out: Optional[List[Any]] = None
    elaboration_observations_out: Optional[List[Any]] = None
    sparse_slot_bindings_out: Optional[List[Any]] = None
    sparse_leftovers_out: Optional[List[Any]] = None
    regex_recognition_coverage_out: Optional[List[Any]] = None
    commencement_expiry_overrides_out: Optional[List[EffectLifecycleOverride]] = None
    mutation_events_out: Optional[List[Any]] = None
    write_audits_out: Optional[List[Any]] = None
    write_receipts_out: Optional[List[Any]] = None
    migration_events_out: Optional[List[MigrationEvent]] = None
    temporal_events_out: Optional[List[Any]] = None
    restructure_plans_out: Optional[List[Any]] = None
    source_witness_projections_out: Optional[
        List["FiSourceWitnessProjection"]
    ] = None
    promotion_apply_occurrences_out: Optional[
        List["FiPromotionApplyOccurrence"]
    ] = None
    ordinary_apply_subject_crosswalk_rejections_out: Optional[
        List["FiOrdinaryApplySubjectCrosswalkRejection"]
    ] = None
    promotion_apply_terminal_residuals_out: Optional[
        List["FiPromotionApplyTerminalResidual"]
    ] = None
    fi_creation_observations_out: Optional[
        List["FiCreationApplyObservation"]
    ] = None
    fi_creation_canonical_members_out: Optional[
        List["FiCreationCanonicalMember"]
    ] = None

    def export(
        self,
        signals: "ReplaySignalBuffers",
    ) -> tuple[ReplayProjectionFailure, ...]:
        """Append private signal populations to terminal destinations."""

        projections: tuple[tuple[Optional[List[Any]], list[Any], str], ...] = (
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

    These are not semantic inputs. They are the named evidence/artifact streams
    produced while folding amendment acts over the statute state. Keeping them
    behind a typed carrier prevents replay orchestration from growing another
    anonymous list farm and makes new instrumentation channels visible at the
    replay boundary.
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
        "StageResult[tuple[FiSourceGroupBinding, ...]]"
    ]
    ordinary_candidate_dossiers: list["FiOrdinaryCandidateDossierResult"]
    fi_s2_member_accounts: list["FiS2MemberSlotScopeAccount"]
    source_witness_projections: list["FiSourceWitnessProjection"]
    # Exact per-amendment source-read accounts returned by the acquisition
    # waist.  This is immutable-result plumbing only; replay never consumes it.
    source_read_results: list["SourceReadResult"]
    pilot_local_transition_commits: list["FiPilotLocalCommitResult"]
    pilot_main_fold_publications: list["FiPilotMainFoldPublicationResult"]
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
    legacy_destinations: ReplayLegacySignalDestinations | None = None

    @classmethod
    def empty(cls) -> "ReplaySignalBuffers":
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
            fi_s2_member_accounts=[],
            source_witness_projections=[],
            source_read_results=[],
            pilot_local_transition_commits=[],
            pilot_main_fold_publications=[],
            promotion_apply_occurrences=[],
            ordinary_apply_subject_crosswalk_rejections=[],
            promotion_apply_terminal_residuals=[],
            fi_creation_observations=[],
            fi_creation_canonical_members=[],
            fi_creation_capture_enabled=False,
            legacy_destinations=None,
        )

    @classmethod
    def from_legacy_sinks(
        cls,
        *,
        findings_out: Optional[List[Finding]] = None,
        source_pathologies_out: Optional[List[Any]] = None,
        elaboration_observations_out: Optional[List[Any]] = None,
        sparse_slot_bindings_out: Optional[List[Any]] = None,
        sparse_leftovers_out: Optional[List[Any]] = None,
        regex_recognition_coverage_out: Optional[List[Any]] = None,
        commencement_expiry_overrides_out: Optional[List[EffectLifecycleOverride]] = None,
        mutation_events_out: Optional[List[Any]] = None,
        write_audits_out: Optional[List[Any]] = None,
        write_receipts_out: Optional[List[Any]] = None,
        migration_events_out: Optional[List[MigrationEvent]] = None,
        temporal_events_out: Optional[List[Any]] = None,
        restructure_plans_out: Optional[List[Any]] = None,
        source_witness_projections_out: Optional[
            List["FiSourceWitnessProjection"]
        ] = None,
        promotion_apply_occurrences_out: Optional[
            List["FiPromotionApplyOccurrence"]
        ] = None,
        ordinary_apply_subject_crosswalk_rejections_out: Optional[
            List["FiOrdinaryApplySubjectCrosswalkRejection"]
        ] = None,
        promotion_apply_terminal_residuals_out: Optional[
            List["FiPromotionApplyTerminalResidual"]
        ] = None,
        fi_creation_observations_out: Optional[
            List["FiCreationApplyObservation"]
        ] = None,
        fi_creation_canonical_members_out: Optional[
            List["FiCreationCanonicalMember"]
        ] = None,
    ) -> "ReplaySignalBuffers":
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
            fi_s2_member_accounts=[],
            source_witness_projections=[],
            source_read_results=[],
            pilot_local_transition_commits=[],
            pilot_main_fold_publications=[],
            promotion_apply_occurrences=[],
            ordinary_apply_subject_crosswalk_rejections=[],
            promotion_apply_terminal_residuals=[],
            fi_creation_observations=[],
            fi_creation_canonical_members=[],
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
        compiled_ops_out: Optional[List[dict[str, object]]],
        lo_ops_out: Optional[List[Any]],
        failed_ops_out: Optional[List[Any]],
        migration_events_out: Optional[List[MigrationEvent]],
        temporal_events_out: Optional[List[Any]] = None,
        pilot_local_transition_commits_out: Optional[
            List["FiPilotLocalCommitResult"]
        ] = None,
        pilot_main_fold_publications_out: Optional[
            List["FiPilotMainFoldPublicationResult"]
        ] = None,
        source_group_binding_results_out: Optional[
            List["StageResult[tuple[FiSourceGroupBinding, ...]]"]
        ] = None,
        ordinary_candidate_dossiers_out: Optional[
            List["FiOrdinaryCandidateDossierResult"]
        ] = None,
        fi_s2_member_accounts_out: Optional[
            List["FiS2MemberSlotScopeAccount"]
        ] = None,
        promotion_apply_occurrences_out: Optional[
            List["FiPromotionApplyOccurrence"]
        ] = None,
        ordinary_apply_subject_crosswalk_rejections_out: Optional[
            List["FiOrdinaryApplySubjectCrosswalkRejection"]
        ] = None,
        promotion_apply_terminal_residuals_out: Optional[
            List["FiPromotionApplyTerminalResidual"]
        ] = None,
        fi_creation_observations_out: Optional[
            List["FiCreationApplyObservation"]
        ] = None,
        fi_creation_canonical_members_out: Optional[
            List["FiCreationCanonicalMember"]
        ] = None,
    ) -> ProcessAmendmentSinks:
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
            # S2 is an explicitly requested evidence population.  Do not
            # substitute the private buffer when the caller did not opt in:
            # that would make a missing capture-policy bit silently activate
            # the producer and manufacture an unowned account population.
            fi_s2_member_accounts_out=fi_s2_member_accounts_out,
            source_witness_projections_out=self.source_witness_projections,
            source_read_results_out=self.source_read_results,
            pilot_local_transition_commits_out=(
                pilot_local_transition_commits_out
            ),
            pilot_main_fold_publications_out=(
                pilot_main_fold_publications_out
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
        )


def _checkpoint_signal_counts(
    signals: ReplaySignalBuffers,
    *,
    compiled_ops_out: Optional[List[dict[str, object]]],
    lo_ops_out: Optional[List[Any]],
    failed_ops_out: Optional[List[Any]],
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
    get_consolidated_oracle_suspect: Callable[..., Optional[str]],
    extract_inline_corrections: Callable[[bytes, str], tuple[list[Any], bytes]],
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
    if corr_gate:
        _, orig_bytes = extract_inline_corrections(orig_bytes, parent_id)
        # Apply Population-B body patches (prose/footnote corrigenda keyed by the
        # statute's own ID) to the base-statute XML.  These are the same patches that
        # patch_source_body_xml applies to amendment bodies, but the base statute is
        # never processed by process_muutoslaki, so we must apply them here.
        from lawvm.finland.corrigendum import get_patch_table as _get_corr_patch_table
        orig_bytes, base_source_correction_op_ids = _get_corr_patch_table().patch_source_body_xml(
            orig_bytes,
            parent_id,
        )
    else:
        base_source_correction_op_ids = []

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
    if include_attachment_supplements:
        from lawvm.finland.attachment_ir import (
            build_attachment_ir_supplements,
            extract_attachment_pdf_links,
        )

        att_links = extract_attachment_pdf_links(orig_bytes)
        if att_links:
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
    replay_profile = get_replay_profile(mode)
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
        base_source_correction_op_ids=tuple(base_source_correction_op_ids),
        amendment_selection_residuals=tuple(amendment_selection_residuals),
        expression_lane=expression_lane,
        base_expression_source_pair=base_expression_source_pair,
        base_expression_payload_source_ir=base_expression_payload_source_ir,
        base_expression_structure_projection=base_expression_structure_projection,
    )


def populate_replay_meta(
    plan: ReplayPlan,
    replay_meta_out: Optional[MutableMapping[str, object]],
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


def build_tree_invariant_finding(
    *,
    violation: str,
    source_statute: str,
    phase: str,
    message: str,
) -> Finding:
    """Build the replay-time tree invariant finding carried by Finland execution."""
    return Finding(
        kind="APPLY.TREE_INVARIANT_VIOLATION",
        role="violation",
        stage="apply",
        blocking=True,
        source_statute=source_statute,
        detail={
            "message": message,
            "phase": phase,
            "violation": violation,
            "barrier_code": "APPLY.TREE_INVARIANT_VIOLATION",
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
    compiled_ops_out: Optional[List[Dict[str, object]]],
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
    """Project future-repeal pre-scan visibility records onto the finding ledger."""
    return Finding(
        kind=record.rule_id,
        role=OBSERVATION_ROLE,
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
    check_tree_invariants: Callable[[Any], list[str]],
    compiled_ops_out: Optional[List[Dict[str, object]]] = None,
    lo_ops_out: Optional[List[Any]] = None,
    failed_ops_out: Optional[List[Any]] = None,
    findings_out: Optional[List[Finding]] = None,
    source_pathologies_out: Optional[List[Any]] = None,
    elaboration_observations_out: Optional[List[Any]] = None,
    sparse_slot_bindings_out: Optional[List[Any]] = None,
    sparse_leftovers_out: Optional[List[Any]] = None,
    regex_recognition_coverage_out: Optional[List[Any]] = None,
    commencement_expiry_overrides_out: Optional[List[EffectLifecycleOverride]] = None,
    mutation_events_out: Optional[List[Any]] = None,
    write_audits_out: Optional[List[Any]] = None,
    write_receipts_out: Optional[List[Any]] = None,
    migration_events_out: Optional[List[MigrationEvent]] = None,
    temporal_events_out: Optional[List[Any]] = None,
    source_witness_projections_out: Optional[
        List["FiSourceWitnessProjection"]
    ] = None,
    promotion_apply_occurrences_out: Optional[
        List["FiPromotionApplyOccurrence"]
    ] = None,
    ordinary_apply_subject_crosswalk_rejections_out: Optional[
        List["FiOrdinaryApplySubjectCrosswalkRejection"]
    ] = None,
    promotion_apply_terminal_residuals_out: Optional[
        List["FiPromotionApplyTerminalResidual"]
    ] = None,
    fi_creation_observations_out: Optional[
        List["FiCreationApplyObservation"]
    ] = None,
    strict_profile: Any = None,
    logger: Any = None,
    checkpoint_callback: Optional[ReplayCheckpointCallback] = None,
    restructure_plans_out: Optional[List[Any]] = None,
    signal_buffers: Optional[ReplaySignalBuffers] = None,
    pilot_evidence_inputs: Optional["FiPilotReplayEvidenceInputs"] = None,
    capture_source_group_bindings: bool = False,
    capture_ordinary_candidate_dossiers: bool = False,
    capture_fi_s2_member_accounts: bool = False,
) -> ReplayState:
    """Execute the replay fold for a prepared plan."""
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
    signals.findings.extend(
        Finding(
            kind="APPLY.SOURCE_CORRECTED_BY_PATCH",
            role=OBLIGATION_ROLE,
            stage="base_source_acquisition",
            blocking=False,
            source_statute=plan.parent_id,
            detail={
                "op_id": op_id,
                "corrected_by": "corrigendum_patch_table",
                "source_role": "base_statute_xml",
            },
        )
        for op_id in plan.base_source_correction_op_ids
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
    seeded_ir, chapter_seed_skip = seed_missing_chapters(
        state.ir,
        plan.amendment_ids,
        corpus,
        diagnostics_out=chapter_seed_diagnostics,
    )
    if seeded_ir is not state.ir:
        state = state.with_ir(seeded_ir)
    signals.findings.extend(
        build_chapter_seed_finding(diagnostic)
        for diagnostic in chapter_seed_diagnostics
    )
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
    for idx, mid in enumerate(plan.amendment_ids):
        pilot_active = (
            pilot_evidence_inputs is not None
            and mid == FI_PILOT_AMENDING_WORK_ID
        )
        lo_ops_start = len(lo_ops_out) if lo_ops_out is not None else 0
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
                    continue
        canonical_stage_start = len(signals.canonical_op_stages)
        compiled_start = (
            len(compiled_ops_out) if compiled_ops_out is not None else 0
        )
        receipt_start = len(signals.write_receipts)
        process_request = ProcessAmendmentRequest(
                amendment_id=mid,
                state=state,
                ctx=plan.ctx,
                replay_mode=plan.replay_mode,
                parent_id=plan.parent_id,
                strict_profile=strict_profile,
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
                pilot_label_trust_policy=(
                    pilot_evidence_inputs.label_trust_policy
                    if pilot_active
                    else None
                ),
                pilot_closed_label_attestation=(
                    pilot_evidence_inputs.closed_label_attestation
                    if pilot_active
                    else None
                ),
                pilot_promotion_assessment_policy=(
                    pilot_evidence_inputs.promotion_assessment_policy
                    if pilot_active
                    else None
                ),
                pilot_transition_context=(
                    pilot_evidence_inputs.transition_context
                    if pilot_active
                    else None
                ),
                pilot_transition_selection=(
                    pilot_evidence_inputs.transition_selection
                    if pilot_active
                    else None
                ),
                pilot_local_namespace_owner=(
                    pilot_evidence_inputs.local_namespace_owner
                    if pilot_active
                    else None
                ),
            )
        from lawvm.finland.selected_family_predecessor_deletion import (
            SELECTED_FAMILY_AFFECTED_WORK_ID,
            SELECTED_FAMILY_AFFECTING_WORK_ID,
            refuse_selected_family_replay_xml_route,
        )

        selected_family_replay_xml = (
            engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
            and engine_statute_id(plan.parent_id)
            == SELECTED_FAMILY_AFFECTED_WORK_ID
        )
        if selected_family_replay_xml:
            refuse_selected_family_replay_xml_route(
                source_formula_request=(
                    process_request.source_formula_occurrence_request
                ),
            )
        _pm_result = process_muutoslaki(
            process_request,
            signals.process_sinks(
                compiled_ops_out=compiled_ops_out,
                lo_ops_out=lo_ops_out,
                failed_ops_out=failed_ops_out,
                migration_events_out=effective_migration_events_out,
                temporal_events_out=signals.temporal_events,
                pilot_local_transition_commits_out=(
                    signals.pilot_local_transition_commits
                    if pilot_active
                    else None
                ),
                pilot_main_fold_publications_out=(
                    signals.pilot_main_fold_publications
                    if pilot_active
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
                fi_s2_member_accounts_out=(
                    signals.fi_s2_member_accounts
                    if capture_fi_s2_member_accounts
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
            ),
        )
        if selected_family_replay_xml:
            refuse_selected_family_replay_xml_route(
                source_formula_request=(
                    process_request.source_formula_occurrence_request
                ),
                receipts=signals.write_receipts[receipt_start:],
                compiled_ops=(
                    compiled_ops_out[compiled_start:]
                    if compiled_ops_out is not None
                    else None
                ),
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

    state = state.with_ir(post_process_tree(state.ir, plan.replay_profile.normalize_replay_text))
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
            logger.debug("  INVARIANT: %s", violation)

    capture_sinks.export_legacy_destinations()
    if signal_buffers is None:
        signals.export_legacy_destinations()
    return state


__all__ = [
    "ReplayPlan",
    "ReplaySignalBuffers",
    "append_chapter_seed_compiled_ops",
    "build_tree_invariant_finding",
    "prepare_replay_plan",
    "populate_replay_meta",
    "execute_replay_plan",
]
