"""FI-local shadow execution of one exact promotion subject.

This driver is a deliberately narrow integration seam around
``apply_resolved_op_with_audit``.  It runs only the supplied, already-resolved
FI operations against an unpublished shadow state, owns every mutable evidence
sink locally, and closes the resulting terminal population through the FI
promotion batch finalizer.  It does not publish replay state or grant mutation,
transition, occupancy, atomicity, timeline, or PIT authority.
"""

import hashlib
from copy import deepcopy
from dataclasses import dataclass, replace as dc_replace
from enum import StrEnum
from typing import ClassVar, Literal, TypeAlias

from lawvm.core.compile_result import SourcePathology, StrictProfile
from lawvm.core.ir import IRNode, LegalOperation, OperationSource
from lawvm.core.mutation_boundary import (
    TreePath,
    operation_storage_boundary_prefixes,
    path_is_strict_prefix,
)
from lawvm.core.mutation_accounting import MutationAccountingResult
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.phase_result import Finding
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.promotion_chain_carriers.transition_account import (
    ResolverBindingAccountRecord,
    capture_resolver_binding_account_record,
)
from lawvm.core.promotion_chain_carriers.transition_account_validation import (
    AccountLocalLandedEvidence,
    AccountLocalMutationBoundaryEvidence,
    AccountLocalResolverEvidence,
    AccountLocalSubjectPopulation,
    LandedWriteValidationFrame,
    MutationBoundaryValidationFrame,
)
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.tree_ops import normalized_label_key
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland._receipt_path_norm import (
    _normalize_receipt_path_for_comparison,
)
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpResult,
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    apply_resolved_op_with_audit,
)
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.ops import AmendmentOp, FailedOp, ResolvedOp
from lawvm.finland.promotion_apply_batch import (
    FI_PROMOTION_MUTATION_BOUNDARY_STRIP_ROOT_PREFIX,
    FiPromotionApplyBatchClosed,
    FiPromotionApplyBatchIncomplete,
    FiPromotionApplyBatchRejected,
    FiPromotionApplyBatchResult,
    FiPromotionBatchRejectionCode,
    FiPromotionBatchExecutionStatus,
    finalize_fi_promotion_apply_batch,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiFailedApplyRecord,
    FiMigrationEventRecord,
    FiMigrationWitnessDisposition,
    FiPromotionApplyAudit,
    FiPromotionApplyOccurrence,
    FiPromotionApplyTerminalStatus,
    FiPromotionApplyTerminalResidual,
    capture_fi_migration_event,
)
from lawvm.finland.promotion_occupancy import (
    FiPreApplyOccupancyAssessment,
    FiPreApplyOccupancyAssessed,
    FiPreApplyOccupancyNotApplicable,
    FiPreApplyOccupancyUnresolved,
    FiPromotionApplySequencer,
    FiPromotionPreApplyOccupancyInput,
    FiResolverLegalPathEquivalenceWitness,
)
from lawvm.finland.fi_validation_traversal import deduplicate_nested_validation
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.fi_candidate_account import _source_semantic_resolved_op
from lawvm.finland.execution_subject_reconcile import (
    ActionReconciliationError,
    FiClaimActionFamily,
    reconcile_action_family,
)
from lawvm.finland.standalone_targets import StandaloneSectionTarget
from lawvm.substrate.canonical_json import nfc

_MAX_SHADOW_MEMBERS = 100_000

def _atomic_boundaries_overlap(boundaries: list[TreePath]) -> bool:
    """Detect equal/prefix-aliasing boundaries in bounded O(n log n) time."""

    ordered = tuple(sorted(boundaries))
    return any(
        left == right or path_is_strict_prefix(left, right)
        for left, right in zip(ordered, ordered[1:], strict=False)
    )


class FiPromotionShadowDisposition(StrEnum):
    """Closed result space for the FI shadow integration seam."""

    RESOLVED_OP_CANDIDATE_COMPLETE = "resolved_op_candidate_complete"
    ACCOUNTED_NOT_CANDIDATE = "accounted_not_candidate"
    PREFLIGHT_REJECTED = "preflight_rejected"
    EXECUTION_INTERRUPTED = "execution_interrupted"


class FiPromotionShadowRejectionCode(StrEnum):
    """Fail-closed contradictions detected before the first apply call."""

    INPUT_SHAPE_INVALID = "input_shape_invalid"
    AMENDMENT_IDENTITY_MISMATCH = "amendment_identity_mismatch"
    SUBJECT_IDENTITY_STALE = "subject_identity_stale"
    SUBJECT_KIND_UNSUPPORTED = "subject_kind_unsupported"
    ATOMIC_TARGET_DISJOINTNESS_UNPROVEN = (
        "atomic_target_disjointness_unproven"
    )
    BINDING_COUNT_MISMATCH = "binding_count_mismatch"
    BINDING_MEMBER_MISMATCH = "binding_member_mismatch"
    BINDING_RESOLVER_MISMATCH = "binding_resolver_mismatch"
    OPERATION_RECONCILIATION_FAILED = "operation_reconciliation_failed"
    EXECUTION_ENVIRONMENT_INVALID = "execution_environment_invalid"
    PREFLIGHT_ACCOUNTING_REJECTED = "preflight_accounting_rejected"
    PREFLIGHT_ACCOUNTING_UNEXPECTED = "preflight_accounting_unexpected"


@dataclass(frozen=True, slots=True)
class FiPromotionShadowApplyBinding:
    """One exact subject member, detached resolver record, and FI operation."""

    member: ExecutionSubjectMember
    resolver_record: ResolverBindingAccountRecord
    resolved_op: ResolvedOp

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.member) is not ExecutionSubjectMember:
            raise TypeError("member must be exactly ExecutionSubjectMember")
        if type(self.resolver_record) is not ResolverBindingAccountRecord:
            raise TypeError("resolver_record must be exactly ResolverBindingAccountRecord")
        if type(self.resolved_op) is not ResolvedOp:
            raise TypeError("resolved_op must be exactly ResolvedOp")


@dataclass(frozen=True, slots=True)
class FiPromotionShadowRequest:
    """All inputs for one unpublished FI promotion apply batch."""

    execution_subject: ExecutionSubjectDescriptor
    occurrence_population: AccountLocalSubjectPopulation
    resolver_evidence: AccountLocalResolverEvidence
    ordered_bindings: tuple[FiPromotionShadowApplyBinding, ...]
    starting_state: ReplayState
    context: StatuteContext
    amendment_id: str
    replay_mode: Literal["official_consolidation", "legal_pit"]
    strict_profile: StrictProfile | None = None
    path_hint: tuple[tuple[str, str], ...] | None = None
    standalone_section_targets: frozenset[StandaloneSectionTarget] = frozenset()
    migration_history_seed: tuple[MigrationEvent, ...] = ()
    replay_history_seed: tuple[LegalOperation, ...] = ()
    expected_preapply_occupancy: FiPreApplyOccupancyAssessment | None = None

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.execution_subject) is not ExecutionSubjectDescriptor:
            raise TypeError("execution_subject must be exactly ExecutionSubjectDescriptor")
        if type(self.occurrence_population) is not AccountLocalSubjectPopulation:
            raise TypeError("occurrence_population must be exactly AccountLocalSubjectPopulation")
        if type(self.resolver_evidence) is not AccountLocalResolverEvidence:
            raise TypeError("resolver_evidence must be exactly AccountLocalResolverEvidence")
        if type(self.ordered_bindings) is not tuple:
            raise TypeError("ordered_bindings must be exactly tuple")
        if any(type(binding) is not FiPromotionShadowApplyBinding for binding in self.ordered_bindings):
            raise TypeError("ordered_bindings values must be exactly FiPromotionShadowApplyBinding")
        if type(self.starting_state) is not ReplayState:
            raise TypeError("starting_state must be exactly ReplayState")
        if type(self.context) is not StatuteContext:
            raise TypeError("context must be exactly StatuteContext")
        if (
            type(self.amendment_id) is not str
            or not self.amendment_id
            or self.amendment_id != self.amendment_id.strip()
            or self.amendment_id != nfc(self.amendment_id)
            or len(self.amendment_id) > 400
        ):
            raise ValueError("amendment_id must be bounded non-empty canonical NFC text")
        if self.replay_mode not in {"official_consolidation", "legal_pit"}:
            raise ValueError("replay_mode must be a registered FI replay mode")
        if self.strict_profile is not None and type(self.strict_profile) is not StrictProfile:
            raise TypeError("strict_profile must be exactly StrictProfile or None")
        if self.path_hint is not None:
            if type(self.path_hint) is not tuple or not self.path_hint:
                raise TypeError("path_hint must be an exact non-empty tuple or None")
            if any(
                type(step) is not tuple
                or len(step) != 2
                or type(step[0]) is not str
                or not step[0]
                or type(step[1]) is not str
                for step in self.path_hint
            ):
                raise TypeError("path_hint steps must be exact (non-empty str, str) pairs")
        if type(self.standalone_section_targets) is not frozenset or any(
            type(target) is not StandaloneSectionTarget
            for target in self.standalone_section_targets
        ):
            raise TypeError(
                "standalone_section_targets must be an exact frozenset of typed targets"
            )
        if type(self.migration_history_seed) is not tuple or any(
            type(event) is not MigrationEvent for event in self.migration_history_seed
        ):
            raise TypeError("migration_history_seed must be an exact tuple of MigrationEvent")
        if type(self.replay_history_seed) is not tuple or any(
            type(operation) is not LegalOperation for operation in self.replay_history_seed
        ):
            raise TypeError("replay_history_seed must be an exact tuple of LegalOperation")
        if self.expected_preapply_occupancy is not None:
            if type(self.expected_preapply_occupancy) not in {
                FiPreApplyOccupancyAssessed,
                FiPreApplyOccupancyNotApplicable,
                FiPreApplyOccupancyUnresolved,
            }:
                raise TypeError(
                    "expected_preapply_occupancy has the wrong exact carrier type"
                )
            if len(self.execution_subject.members) != 1:
                raise ValueError(
                    "pre-run occupancy expectation is scoped only to one member"
                )


class FiPromotionExcludedRunnerLane(StrEnum):
    """Material named full-runner lanes this resolved-op seam does not execute.

    This is an explicit non-exhaustive frontier, not a proof that every omitted
    full-runner behavior has been enumerated.
    """

    OP_FOLD_SCHEDULING_RETARGETING = "op_fold_scheduling_retargeting"
    RESTRUCTURE_PLAN = "restructure_plan"
    CHAPTER_PRECREATION = "chapter_precreation"
    SUPPLEMENTAL_RECOVERY = "supplemental_recovery"
    UNCOVERED_REPEAL_RECOVERY = "uncovered_repeal_recovery"
    POST_FOLD_DUPLICATE_NORMALIZATION = "post_fold_duplicate_normalization"
    GROUP_SNAPSHOT_PROJECTION = "group_snapshot_projection"
    TEMPORAL_POSTPROCESSING = "temporal_postprocessing"
    FAILED_OP_GOVERNANCE = "failed_op_governance"
    EFFECT_LIFECYCLE_CONSTRUCTION = "effect_lifecycle_construction"
    TRANSITION_DETECTOR_PROJECTION = "transition_detector_projection"
    PROCESS_APPLY_MIGRATION_PROJECTION = "process_apply_migration_projection"
    PAYLOAD_REALIZATION_AUDIT = "payload_realization_audit"


_EXCLUDED_RUNNER_LANES = tuple(FiPromotionExcludedRunnerLane)


@dataclass(frozen=True, slots=True)
class FiPromotionShadowEnvironmentReceipt:
    """Exact FI apply environment plus explicit full-runner exclusions."""

    statute_id: str
    context_title: str
    context_base_snapshot: ImmutableIRStateSnapshot
    context_base_xml_sha256: str
    amendment_id: str
    replay_mode: Literal["official_consolidation", "legal_pit"]
    strict_profile: StrictProfile | None
    path_hint: tuple[tuple[str, str], ...] | None
    standalone_section_targets: frozenset[StandaloneSectionTarget]
    migration_history_seed: tuple[FiMigrationEventRecord, ...]
    replay_history_seed: tuple[LegalOperation, ...]
    excluded_runner_lanes: tuple[FiPromotionExcludedRunnerLane, ...]

    authorizes_mutation: ClassVar[bool] = False
    proves_full_runner_equivalence: ClassVar[bool] = False
    proves_timeline: ClassVar[bool] = False
    proves_pit_materialization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name, value in (
            ("statute_id", self.statute_id),
            ("context_title", self.context_title),
            ("amendment_id", self.amendment_id),
        ):
            if type(value) is not str or value != value.strip() or value != nfc(value):
                raise ValueError(f"{field_name} must be canonical NFC text")
        if not self.statute_id or not self.amendment_id:
            raise ValueError("statute_id and amendment_id must be non-empty")
        if (
            type(self.context_base_xml_sha256) is not str
            or len(self.context_base_xml_sha256) != 64
            or any(char not in "0123456789abcdef" for char in self.context_base_xml_sha256)
        ):
            raise ValueError("context_base_xml_sha256 must be a lowercase SHA-256 digest")
        if type(self.context_base_snapshot) is not ImmutableIRStateSnapshot:
            raise TypeError("context_base_snapshot must be exactly ImmutableIRStateSnapshot")
        if (
            self.context_base_snapshot.recompute_root()
            != self.context_base_snapshot.snapshot_root
        ):
            raise ValueError("context_base_snapshot cached identity is stale")
        if self.replay_mode not in {"official_consolidation", "legal_pit"}:
            raise ValueError("replay_mode must be a registered FI replay mode")
        if self.strict_profile is not None and type(self.strict_profile) is not StrictProfile:
            raise TypeError("strict_profile must be exactly StrictProfile or None")
        if self.path_hint is not None:
            if type(self.path_hint) is not tuple or not self.path_hint:
                raise TypeError("path_hint must be an exact non-empty tuple or None")
            if any(
                type(step) is not tuple
                or len(step) != 2
                or type(step[0]) is not str
                or not step[0]
                or type(step[1]) is not str
                for step in self.path_hint
            ):
                raise TypeError("path_hint steps must be exact (non-empty str, str) pairs")
        if type(self.standalone_section_targets) is not frozenset or any(
            type(target) is not StandaloneSectionTarget
            for target in self.standalone_section_targets
        ):
            raise TypeError(
                "standalone_section_targets must be an exact frozenset of typed targets"
            )
        if type(self.migration_history_seed) is not tuple or any(
            type(record) is not FiMigrationEventRecord
            for record in self.migration_history_seed
        ):
            raise TypeError("migration_history_seed must contain detached FI records")
        if type(self.replay_history_seed) is not tuple or any(
            type(operation) is not LegalOperation for operation in self.replay_history_seed
        ):
            raise TypeError("replay_history_seed must contain exact LegalOperation values")
        if self.excluded_runner_lanes != _EXCLUDED_RUNNER_LANES:
            raise ValueError("excluded_runner_lanes must name the registered material frontier")


class FiPromotionShadowArtifactSource(StrEnum):
    FAILED_OP = "failed_op"
    MIGRATION_EVENT = "migration_event"


@dataclass(frozen=True, slots=True)
class FiPromotionShadowArtifactResidual:
    """Ownership for one aggregate sink unit that could not be detached."""

    source: FiPromotionShadowArtifactSource
    source_index: int
    runtime_type: str
    diagnostic: str

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.source) is not FiPromotionShadowArtifactSource:
            raise TypeError("source must be exactly FiPromotionShadowArtifactSource")
        if type(self.source_index) is not int or self.source_index < 0:
            raise TypeError("source_index must be an exact non-negative int")
        for field_name, value in (
            ("runtime_type", self.runtime_type),
            ("diagnostic", self.diagnostic),
        ):
            if (
                type(value) is not str
                or not value
                or value != value.strip()
                or value != nfc(value)
                or len(value) > 400
            ):
                raise ValueError(f"{field_name} must be bounded canonical NFC text")


@dataclass(frozen=True, slots=True)
class FiPromotionShadowExecutionFailure:
    """Named fail-loud driver-boundary receipt for one raised apply invocation."""

    member_ordinal: int
    exception_type: str
    diagnostic: str

    phase: ClassVar[str] = "fi_promotion_shadow_apply_boundary"
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.member_ordinal) is not int or self.member_ordinal < 0:
            raise TypeError("member_ordinal must be an exact non-negative int")
        for field_name, value in (
            ("exception_type", self.exception_type),
            ("diagnostic", self.diagnostic),
        ):
            if (
                type(value) is not str
                or not value
                or value != value.strip()
                or value != nfc(value)
                or len(value) > 400
            ):
                raise ValueError(f"{field_name} must be bounded non-empty canonical NFC text")


@dataclass(frozen=True, slots=True)
class FiPromotionShadowArtifacts:
    """Immutable snapshot of every driver-local evidence/artifact lane."""

    apply_results: tuple[ApplyResolvedOpResult, ...]
    emitted_legal_operations: tuple[LegalOperation, ...]
    aggregate_failed_records: tuple[FiFailedApplyRecord, ...]
    source_pathologies: tuple[SourcePathology, ...]
    mutation_events: tuple[ApplyMutationEvent, ...]
    findings: tuple[Finding, ...]
    observed_touch_results: tuple[MutationAccountingResult, ...]
    assessments: tuple[FiPreApplyOccupancyAssessment, ...]
    occurrences: tuple[FiPromotionApplyOccurrence, ...]
    terminal_residuals: tuple[FiPromotionApplyTerminalResidual, ...]
    write_receipts: tuple[WriteReceipt, ...]
    write_audits: tuple[ObservedWriteAudit, ...]
    emitted_migration_records: tuple[FiMigrationEventRecord, ...]
    projection_residuals: tuple[FiPromotionShadowArtifactResidual, ...]

    authorizes_mutation: ClassVar[bool] = False


@dataclass(frozen=True, slots=True)
class FiPromotionShadowRejected:
    code: FiPromotionShadowRejectionCode
    diagnostic: str
    batch_rejection: FiPromotionApplyBatchRejected | None = None

    disposition: ClassVar[FiPromotionShadowDisposition] = (
        FiPromotionShadowDisposition.PREFLIGHT_REJECTED
    )
    authorizes_mutation: ClassVar[bool] = False
    publishes_state: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not FiPromotionShadowRejectionCode:
            raise TypeError("code must be exactly FiPromotionShadowRejectionCode")
        if (
            type(self.diagnostic) is not str
            or not self.diagnostic
            or self.diagnostic != self.diagnostic.strip()
            or self.diagnostic != nfc(self.diagnostic)
            or len(self.diagnostic) > 400
        ):
            raise ValueError("diagnostic must be bounded non-empty canonical NFC text")
        if self.batch_rejection is not None and type(self.batch_rejection) is not FiPromotionApplyBatchRejected:
            raise TypeError("batch_rejection must be exactly FiPromotionApplyBatchRejected or None")


@dataclass(frozen=True, slots=True)
class FiPromotionShadowExecuted:
    disposition: FiPromotionShadowDisposition
    starting_snapshot: ImmutableIRStateSnapshot
    environment: FiPromotionShadowEnvironmentReceipt
    batch_result: FiPromotionApplyBatchResult
    artifacts: FiPromotionShadowArtifacts
    execution_failures: tuple[FiPromotionShadowExecutionFailure, ...]
    candidate_snapshot: ImmutableIRStateSnapshot | None

    authorizes_mutation: ClassVar[bool] = False
    publishes_state: ClassVar[bool] = False
    proves_atomic_commit: ClassVar[bool] = False
    proves_full_runner_equivalence: ClassVar[bool] = False
    proves_timeline: ClassVar[bool] = False
    proves_pit_materialization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if self.disposition not in {
            FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE,
            FiPromotionShadowDisposition.ACCOUNTED_NOT_CANDIDATE,
            FiPromotionShadowDisposition.EXECUTION_INTERRUPTED,
        }:
            raise ValueError("executed shadow result has an invalid disposition")
        if type(self.starting_snapshot) is not ImmutableIRStateSnapshot:
            raise TypeError("starting_snapshot must be exactly ImmutableIRStateSnapshot")
        if type(self.environment) is not FiPromotionShadowEnvironmentReceipt:
            raise TypeError("environment must be exactly FiPromotionShadowEnvironmentReceipt")
        if type(self.batch_result) not in {
            FiPromotionApplyBatchClosed,
            FiPromotionApplyBatchIncomplete,
            FiPromotionApplyBatchRejected,
        }:
            raise TypeError("batch_result has the wrong closed result type")
        if type(self.artifacts) is not FiPromotionShadowArtifacts:
            raise TypeError("artifacts must be exactly FiPromotionShadowArtifacts")
        if type(self.execution_failures) is not tuple or any(
            type(item) is not FiPromotionShadowExecutionFailure
            for item in self.execution_failures
        ):
            raise TypeError("execution_failures must be an exact tuple of typed failures")
        if self.candidate_snapshot is not None and type(self.candidate_snapshot) is not ImmutableIRStateSnapshot:
            raise TypeError("candidate_snapshot must be exactly ImmutableIRStateSnapshot or None")
        should_have_candidate = (
            self.disposition
            is FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
        )
        if should_have_candidate != (self.candidate_snapshot is not None):
            raise ValueError("candidate disposition and candidate snapshot disagree")


FiPromotionShadowResult: TypeAlias = FiPromotionShadowRejected | FiPromotionShadowExecuted


def _shadow_candidate_reconciliation_failure(
    *,
    starting_snapshot: ImmutableIRStateSnapshot,
    batch_result: FiPromotionApplyBatchResult,
    artifacts: FiPromotionShadowArtifacts,
    execution_failures: tuple[FiPromotionShadowExecutionFailure, ...],
    candidate_snapshot: ImmutableIRStateSnapshot | None,
) -> str | None:
    """Return the one canonical reason a shadow is not a clean candidate."""

    if type(batch_result) is not FiPromotionApplyBatchClosed or candidate_snapshot is None:
        return "shadow result has no exact closed candidate batch"
    batch = batch_result
    candidate = candidate_snapshot
    if (
        starting_snapshot.recompute_root()
        != starting_snapshot.snapshot_root
        or candidate.recompute_root() != candidate.snapshot_root
        or batch.batch_before.recompute_root() != batch.batch_before.snapshot_root
        or batch.batch_after.recompute_root() != batch.batch_after.snapshot_root
        or batch.batch_before != starting_snapshot
        or batch.batch_after != candidate
    ):
        return "shadow candidate snapshots are stale or internally divergent"
    occurrence_authority_clean = all(
        occurrence.terminal_status is FiPromotionApplyTerminalStatus.APPLIED
        and not occurrence.failed_records
        and not occurrence.projection_residuals
        and not any(finding.blocking for finding in occurrence.findings)
        and occurrence.landed_write_evidence is not None
        and occurrence.landed_write_evidence.audit.audit_status != "violation"
        for occurrence in batch.ordered_occurrences
    )
    candidate_subject_supported = all(
        occurrence.operation_frame.legal_operation.target.path
        and occurrence.operation_frame.legal_operation.target.path[-1][0]
        == "section"
        and occurrence.operation_frame.legal_operation.action
        in {StructuralAction.REPLACE, StructuralAction.REPEAL}
        for occurrence in batch.ordered_occurrences
    )
    if (
        execution_failures
        or len(artifacts.apply_results) != len(batch.ordered_occurrences)
        or artifacts.aggregate_failed_records
        or artifacts.source_pathologies
        or artifacts.projection_residuals
        or artifacts.terminal_residuals
        or any(finding.blocking for finding in artifacts.findings)
        or any(
            accounting.out_of_scope_paths
            for accounting in artifacts.observed_touch_results
        )
        or any(audit.audit_status == "violation" for audit in artifacts.write_audits)
        or not occurrence_authority_clean
        or not candidate_subject_supported
        or artifacts.occurrences != batch.ordered_occurrences
        or batch.execution_status
        is not FiPromotionBatchExecutionStatus.ALL_MEMBERS_APPLIED
        or not batch.coverage.is_partition()
        or batch.coverage.owned != batch.coverage.total
        or batch.coverage.residual != 0
        or batch.coverage.violation != 0
    ):
        return "shadow result fails the canonical clean-candidate predicate"
    for result, occurrence in zip(
        artifacts.apply_results,
        batch.ordered_occurrences,
        strict=True,
    ):
        if type(result) is not ApplyResolvedOpResult:
            return "shadow canonical apply terminal has the wrong exact type"
        try:
            if type(result.state.revision) is not int or result.state.revision < 0:
                raise TypeError(
                    "shadow canonical apply terminal revision must be "
                    "an exact non-negative int"
                )
            result_snapshot = ImmutableIRStateSnapshot(
                exclusively_owned_root=result.state.ir
            )
            result_migrations = tuple(
                capture_fi_migration_event(event)
                for event in result.migration_events
            )
            expected_audit = FiPromotionApplyAudit(
                source_statute=result.audit.source_statute,
                source_effective=result.audit.source_effective,
                source_expires=result.audit.source_expires,
                op_id=result.audit.op_id,
                action_type=result.audit.action_type,
                description=result.audit.description,
                target_unit_kind=result.audit.target_unit_kind,
                target_norm=result.audit.target_norm,
                target_chapter=result.audit.target_chapter,
                target_part=result.audit.target_part,
                target_paragraph=result.audit.target_paragraph,
                target_item=result.audit.target_item,
                target_special=result.audit.target_special,
                disposition={
                    "APPLIED": FiPromotionApplyTerminalStatus.APPLIED,
                    "APPLY_FAILED": (
                        FiPromotionApplyTerminalStatus.APPLY_FAILED
                    ),
                    "NO_APPLY_PASS": (
                        FiPromotionApplyTerminalStatus.NO_APPLY_PASS
                    ),
                }[result.disposition],
            )
        except (AttributeError, KeyError, TypeError, ValueError):
            return "shadow canonical apply terminal could not be revalidated"
        if (
            occurrence.after_state is None
            or result_snapshot != occurrence.after_state
            or result.landed_evidence != occurrence.landed_write_evidence
            or result_migrations != occurrence.migration_events
            or expected_audit != occurrence.apply_audit
        ):
            return "shadow canonical apply terminal differs from its occurrence"
    if (
        tuple(record.receipt for record in batch.write_receipts)
        != artifacts.write_receipts
        or tuple(record.audit for record in batch.write_audits)
        != artifacts.write_audits
    ):
        return "shadow batch receipt/audit accounts differ from artifacts"
    if (
        tuple(
            occurrence.assessment
            for occurrence in batch.ordered_occurrences
        )
        != artifacts.assessments
        or tuple(
            event
            for occurrence in batch.ordered_occurrences
            for event in occurrence.mutation_events
        )
        != artifacts.mutation_events
        or tuple(
            event
            for occurrence in batch.ordered_occurrences
            for event in occurrence.migration_events
        )
        != artifacts.emitted_migration_records
        or tuple(
            finding
            for occurrence in batch.ordered_occurrences
            for finding in occurrence.findings
        )
        != artifacts.findings
    ):
        return "shadow aggregate evidence does not exactly partition by occurrence"
    member_leaves = {
        occurrence.member_ordinal: occurrence.subject_leaf_hash
        for occurrence in batch.ordered_occurrences
    }
    landed_occurrences = tuple(
        occurrence
        for occurrence in batch.ordered_occurrences
        if occurrence.landed_write_evidence is not None
    )
    if (
        type(batch.mutation_boundary_evidence)
        is not AccountLocalMutationBoundaryEvidence
        or type(batch.mutation_boundary_evidence.frames) is not tuple
        or len(batch.mutation_boundary_evidence.frames)
        != len(batch.ordered_occurrences)
        or any(
            type(frame) is not MutationBoundaryValidationFrame
            for frame in batch.mutation_boundary_evidence.frames
        )
    ):
        return "shadow batch mutation-boundary evidence is not total"
    for occurrence, frame in zip(
        batch.ordered_occurrences,
        batch.mutation_boundary_evidence.frames,
        strict=True,
    ):
        operation_frame = occurrence.operation_frame
        if (
            frame.member_ordinal != occurrence.member_ordinal
            or frame.subject_leaf_hash != occurrence.subject_leaf_hash
            or frame.subject_operation_commitment
            != operation_frame.closed_executable_operation_hash
            or frame.operation != operation_frame.legal_operation
            or frame.operation_projection_hash
            != operation_frame.legal_operation_projection_hash
            or frame.before_state != occurrence.before_state
            or frame.after_state != occurrence.after_state
            or frame.strip_root_prefix
            != FI_PROMOTION_MUTATION_BOUNDARY_STRIP_ROOT_PREFIX
        ):
            return "shadow batch mutation-boundary frame differs from its occurrence"
    if (
        type(batch.landed_evidence) is not AccountLocalLandedEvidence
        or type(batch.landed_evidence.frames) is not tuple
        or any(
            type(frame) is not LandedWriteValidationFrame
            for frame in batch.landed_evidence.frames
        )
    ):
        return "shadow batch landed-evidence carrier has invalid exact shape"
    if (
        len(member_leaves) != len(batch.ordered_occurrences)
        or len(batch.write_receipts) != len(batch.write_audits)
        or len(batch.write_receipts) != len(landed_occurrences)
        or len(batch.write_receipts) != len(batch.landed_evidence.frames)
    ):
        return "shadow batch landed occurrences and receipt/audit accounts are not total"
    previous_frame_after_root = batch.batch_before.snapshot_root
    for index, (occurrence, receipt_record, audit_record, frame) in enumerate(
        zip(
            landed_occurrences,
            batch.write_receipts,
            batch.write_audits,
            batch.landed_evidence.frames,
            strict=True,
        )
    ):
        landed = occurrence.landed_write_evidence
        if landed is None:
            raise AssertionError("invariant violated: landed is not None")
        if (
            type(frame.before_state) is not ImmutableIRStateSnapshot
            or type(frame.after_state) is not ImmutableIRStateSnapshot
        ):
            return "shadow batch landed frame has invalid snapshot carrier shape"
        try:
            frame_before_root = frame.before_state.recompute_root()
            frame_after_root = frame.after_state.recompute_root()
        except (TypeError, ValueError):
            return "shadow batch landed frame snapshot cannot be recomputed"
        expected_leaf = member_leaves.get(receipt_record.member_ordinal)
        if (
            expected_leaf is None
            or frame_before_root != frame.before_state.snapshot_root
            or frame_after_root != frame.after_state.snapshot_root
            or frame_before_root != previous_frame_after_root
            or receipt_record.member_ordinal != occurrence.member_ordinal
            or audit_record.member_ordinal != receipt_record.member_ordinal
            or receipt_record.subject_leaf_hash != expected_leaf
            or audit_record.subject_leaf_hash != expected_leaf
            or receipt_record.receipt_ordinal != index
            or audit_record.receipt_ordinal != index
            or receipt_record.receipt.op_id != audit_record.audit.op_id
            or receipt_record.receipt != landed.receipt
            or audit_record.audit != landed.audit
            or frame.receipt != receipt_record
            or frame.audit != audit_record
            or frame.before_state != occurrence.before_state
            or frame.after_state != occurrence.after_state
        ):
            return "shadow batch landed frames differ from their owned occurrences"
        previous_frame_after_root = frame_after_root
    if previous_frame_after_root != batch.batch_after.snapshot_root:
        return "shadow batch landed frame chain does not reach the batch after-state"
    for record in batch.write_receipts:
        if record.recompute_leaf_hash() != record.write_receipt_account_leaf_hash:
            return "shadow batch carries a stale write-receipt account"
    for record in batch.write_audits:
        if (
            record.recompute_leaf_hash()
            != record.observed_write_audit_account_leaf_hash
        ):
            return "shadow batch carries a stale write-audit account"
    return None


@deduplicate_nested_validation
def validate_fi_promotion_shadow_candidate(
    result: FiPromotionShadowExecuted,
) -> FiPromotionShadowExecuted:
    """Live-reconcile the one canonical clean-candidate predicate."""

    if type(result) is not FiPromotionShadowExecuted:
        raise TypeError("result must be exactly FiPromotionShadowExecuted")
    if (
        result.disposition
        is not FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
    ):
        raise ValueError("shadow result is not labelled as a complete candidate")
    failure = _shadow_candidate_reconciliation_failure(
        starting_snapshot=result.starting_snapshot,
        batch_result=result.batch_result,
        artifacts=result.artifacts,
        execution_failures=result.execution_failures,
        candidate_snapshot=result.candidate_snapshot,
    )
    if failure is not None:
        raise ValueError(failure)
    return result


def _rejected(
    code: FiPromotionShadowRejectionCode,
    diagnostic: str,
    *,
    batch_rejection: FiPromotionApplyBatchRejected | None = None,
) -> FiPromotionShadowRejected:
    return FiPromotionShadowRejected(
        code=code,
        diagnostic=(nfc(diagnostic.strip())[:400] or code.value),
        batch_rejection=batch_rejection,
    )


def _validate_bindings(
    request: FiPromotionShadowRequest,
) -> FiPromotionShadowRejected | None:
    subject = request.execution_subject
    if subject.kind not in {SubjectKind.SINGLE, SubjectKind.ATOMIC_GROUP}:
        return _rejected(
            FiPromotionShadowRejectionCode.SUBJECT_KIND_UNSUPPORTED,
            "the FI shadow driver received an unregistered execution-subject kind",
        )
    if subject.kind is SubjectKind.ATOMIC_GROUP and (
        request.migration_history_seed
        or request.replay_history_seed
        or request.path_hint is not None
    ):
        return _rejected(
            FiPromotionShadowRejectionCode
            .ATOMIC_TARGET_DISJOINTNESS_UNPROVEN,
            "atomic-group shadow execution is scoped to no path hint and "
            "empty migration and replay-history seeds; rerouting and "
            "historical recovery boundaries are not scheduled here",
        )
    try:
        live_root = subject.recompute_root()
        stale_member = any(
            member.recompute_leaf_hash() != member.member_leaf_hash
            for member in subject.members
        )
    except (TypeError, ValueError) as error:
        return _rejected(
            FiPromotionShadowRejectionCode.SUBJECT_IDENTITY_STALE,
            str(error) or type(error).__name__,
        )
    if live_root != subject.execution_subject_root or stale_member:
        return _rejected(
            FiPromotionShadowRejectionCode.SUBJECT_IDENTITY_STALE,
            "execution subject or member cached identity is stale",
        )
    bindings = request.ordered_bindings
    if len(bindings) != len(subject.members) or len(bindings) > _MAX_SHADOW_MEMBERS:
        return _rejected(
            FiPromotionShadowRejectionCode.BINDING_COUNT_MISMATCH,
            "ordered shadow bindings do not cover the exact execution-subject denominator",
        )
    expected_members = {member.member_leaf_hash: member for member in subject.members}
    seen: set[str] = set()
    resolver_records = request.resolver_evidence.resolver_bindings
    if len(resolver_records) != len(subject.members):
        return _rejected(
            FiPromotionShadowRejectionCode.BINDING_RESOLVER_MISMATCH,
            "resolver evidence does not cover the exact execution-subject denominator",
        )
    try:
        expected_resolvers = {
            captured.subject_leaf_hash: captured
            for captured in (
                capture_resolver_binding_account_record(record)
                for record in resolver_records
            )
        }
    except (AttributeError, TypeError, ValueError) as error:
        return _rejected(
            FiPromotionShadowRejectionCode.BINDING_RESOLVER_MISMATCH,
            str(error) or type(error).__name__,
        )
    if len(expected_resolvers) != len(resolver_records):
        return _rejected(
            FiPromotionShadowRejectionCode.BINDING_RESOLVER_MISMATCH,
            "resolver evidence contains duplicate subject-member envelopes",
        )
    atomic_boundaries: list[tuple[tuple[str, str], ...]] = []
    for binding in bindings:
        member = binding.member
        resolved_op = binding.resolved_op
        amendment_op = resolved_op.op
        resolved_source = resolved_op.resolved_op_source
        if (
            type(amendment_op) is not AmendmentOp
            or type(resolved_source) is not OperationSource
        ):
            return _rejected(
                FiPromotionShadowRejectionCode.AMENDMENT_IDENTITY_MISMATCH,
                "ordered shadow binding source carriers have malformed types",
            )
        legal_operation = amendment_op.lo
        if (
            resolved_op.resolved_source_statute != request.amendment_id
            or resolved_source.statute_id != request.amendment_id
            or type(legal_operation) is not LegalOperation
            or type(legal_operation.source) is not OperationSource
            or legal_operation.source.statute_id != request.amendment_id
        ):
            return _rejected(
                FiPromotionShadowRejectionCode.AMENDMENT_IDENTITY_MISMATCH,
                "ordered shadow binding source identities do not all equal "
                "the request amendment_id",
            )
        live_leaf = member.recompute_leaf_hash()
        if (
            live_leaf != member.member_leaf_hash
            or expected_members.get(live_leaf) is not member
            or live_leaf in seen
        ):
            return _rejected(
                FiPromotionShadowRejectionCode.BINDING_MEMBER_MISMATCH,
                "ordered binding member is duplicate, stale, or not the exact subject member",
            )
        seen.add(live_leaf)
        try:
            resolver = capture_resolver_binding_account_record(binding.resolver_record)
        except (AttributeError, TypeError, ValueError) as error:
            return _rejected(
                FiPromotionShadowRejectionCode.BINDING_RESOLVER_MISMATCH,
                str(error) or type(error).__name__,
            )
        if expected_resolvers.get(live_leaf) != resolver:
            return _rejected(
                FiPromotionShadowRejectionCode.BINDING_RESOLVER_MISMATCH,
                "ordered binding resolver differs from detached resolver evidence",
            )
        try:
            family = reconcile_action_family(
                binding.resolved_op,
                presented_projection=member.closed_executable_operation,
                presented_action_family=member.candidate_claim.action_family(),
            )
        except (ActionReconciliationError, TypeError, ValueError) as error:
            return _rejected(
                FiPromotionShadowRejectionCode.OPERATION_RECONCILIATION_FAILED,
                str(error) or type(error).__name__,
            )
        is_accounted_single_relabel = (
            subject.kind is SubjectKind.SINGLE
            and family is FiClaimActionFamily.RELABEL
        )
        if (
            family
            not in {FiClaimActionFamily.REPLACE, FiClaimActionFamily.REPEAL}
            and not is_accounted_single_relabel
        ):
            return _rejected(
                FiPromotionShadowRejectionCode.OPERATION_RECONCILIATION_FAILED,
                "the FI shadow vertical accepts replace/repeal plus SINGLE "
                "relabel only for accounted migration falsification",
            )
        is_whole_section = binding.resolved_op.targets_whole_unit("section")
        is_accounted_single_subsection_repeal = (
            subject.kind is SubjectKind.SINGLE
            and family is FiClaimActionFamily.REPEAL
            and binding.resolved_op.targets_subsection_only()
        )
        if not (
            is_whole_section or is_accounted_single_subsection_repeal
        ):
            return _rejected(
                FiPromotionShadowRejectionCode.OPERATION_RECONCILIATION_FAILED,
                "the FI shadow vertical accepts whole-section operations and "
                "single-member subsection repeal only for accounted falsification",
            )
        if subject.kind is SubjectKind.ATOMIC_GROUP:
            resolver_target = resolver.binding.target_path
            legal_operation = binding.resolved_op.op.lo
            if resolver_target is None or type(legal_operation) is not LegalOperation:
                return _rejected(
                    FiPromotionShadowRejectionCode
                    .ATOMIC_TARGET_DISJOINTNESS_UNPROVEN,
                    "atomic-group execution requires every detached resolver "
                    "target to equal its freshly reconciled LegalOperation target",
                )
            try:
                target_equivalence = FiResolverLegalPathEquivalenceWitness(
                    resolver_target_path=resolver_target,
                    legal_target_path=tuple(legal_operation.target.path),
                )
                if any(
                    kind in {"chapter", "part"}
                    for kind, _label in (
                        target_equivalence.normalized_legal_path[:-1]
                    )
                ):
                    raise ValueError(
                        "scoped section replace can consume an unscoped "
                        "duplicate through a named recovery lane"
                    )
                executable_payload = binding.resolved_op.muutos_ir
                if (
                    legal_operation.action is StructuralAction.REPLACE
                    and type(executable_payload) is not IRNode
                ):
                    raise TypeError(
                        "whole-section replace lacks an exact executable payload"
                    )
                executable_operation = dc_replace(
                    legal_operation,
                    payload=executable_payload,
                )
                live_section_path = request.starting_state.find_section_path(
                    target_equivalence.normalized_legal_path[-1][1]
                )
                if live_section_path is None:
                    raise ValueError(
                        "atomic-group target has no unique live FI section resolution"
                    )
                normalized_live_section_path = (
                    _normalize_receipt_path_for_comparison(live_section_path)
                )
                if (
                    normalized_live_section_path
                    != target_equivalence.normalized_legal_path
                ):
                    raise ValueError(
                        "atomic-group nominal target would rekey a distinct "
                        "live FI section slot"
                    )
                live_label_paths = (request.starting_state.provision_index[(
                        "section",
                        normalized_label_key(
                            target_equivalence.normalized_legal_path[-1][1]
                        ),
                    )] if (
                        "section",
                        normalized_label_key(
                            target_equivalence.normalized_legal_path[-1][1]
                        ),
                    ) in request.starting_state.provision_index else ())
                if len(live_label_paths) != 1:
                    raise ValueError(
                        "atomic-group target label is not unique in the live "
                        "FI section index"
                    )
                member_boundaries = tuple(
                    dict.fromkeys(
                        _normalize_receipt_path_for_comparison(path)
                        for path in (
                            *operation_storage_boundary_prefixes(
                                executable_operation
                            ),
                            normalized_live_section_path,
                        )
                    )
                )
            except (TypeError, ValueError):
                return _rejected(
                    FiPromotionShadowRejectionCode
                    .ATOMIC_TARGET_DISJOINTNESS_UNPROVEN,
                    "atomic-group resolver and live LegalOperation targets "
                    "lack the named FI path-equivalence witness",
                )
            if (
                not member_boundaries
                or target_equivalence.normalized_legal_path
                != target_equivalence.normalized_resolver_path
            ):
                return _rejected(
                    FiPromotionShadowRejectionCode
                    .ATOMIC_TARGET_DISJOINTNESS_UNPROVEN,
                    "atomic-group member has no exact normalized typed "
                    "mutation boundary",
                )
            atomic_boundaries.extend(member_boundaries)
    if subject.kind is SubjectKind.ATOMIC_GROUP:
        if _atomic_boundaries_overlap(atomic_boundaries):
            return _rejected(
                FiPromotionShadowRejectionCode
                .ATOMIC_TARGET_DISJOINTNESS_UNPROVEN,
                "atomic-group typed mutation boundaries overlap; the shadow "
                "driver has no precedence or conflict-resolution authority",
            )
    return None


def _artifacts(
    *,
    apply_results: list[ApplyResolvedOpResult],
    legal_operations: list[LegalOperation],
    failed_ops: list[FailedOp],
    source_pathologies: list[SourcePathology],
    mutation_events: list[ApplyMutationEvent],
    findings: list[Finding],
    observed_touch_results: list[MutationAccountingResult],
    assessments: list[FiPreApplyOccupancyAssessment],
    occurrences: list[FiPromotionApplyOccurrence],
    terminal_residuals: list[FiPromotionApplyTerminalResidual],
    write_receipts: list[WriteReceipt],
    write_audits: list[ObservedWriteAudit],
    replay_history_seed_count: int,
    migration_ledger: MigrationLedger,
    migration_history_seed_count: int,
) -> FiPromotionShadowArtifacts:
    failed_records: list[FiFailedApplyRecord] = []
    migration_records: list[FiMigrationEventRecord] = []
    projection_residuals: list[FiPromotionShadowArtifactResidual] = []
    for index, failed in enumerate(failed_ops):
        try:
            if type(failed) is not FailedOp:
                raise TypeError("aggregate failed-op lane value is not exactly FailedOp")
            failed_records.append(
                FiFailedApplyRecord(
                    amendment_id=failed.amendment_id,
                    description=failed.description,
                    reason=failed.reason,
                    target_section=failed.target_section,
                    target_unit_kind=failed.target_unit_kind,
                    target_chapter=failed.target_chapter or "",
                    target_part=failed.target_part or "",
                    target_subsection=failed.target_subsection or "",
                    target_item=failed.target_item or "",
                    reason_code=failed.reason_code,
                    target_statute_id=failed.target_statute_id or "",
                )
            )
        except (AttributeError, TypeError, ValueError) as error:
            projection_residuals.append(
                _artifact_residual(
                    FiPromotionShadowArtifactSource.FAILED_OP,
                    index,
                    failed,
                    error,
                )
            )
    emitted_migrations = migration_ledger.events[migration_history_seed_count:]
    for index, event in enumerate(emitted_migrations):
        try:
            migration_records.append(capture_fi_migration_event(event))
        except (AttributeError, TypeError, ValueError) as error:
            projection_residuals.append(
                _artifact_residual(
                    FiPromotionShadowArtifactSource.MIGRATION_EVENT,
                    index,
                    event,
                    error,
                )
            )
    return FiPromotionShadowArtifacts(
        apply_results=tuple(deepcopy(result) for result in apply_results),
        emitted_legal_operations=tuple(legal_operations[replay_history_seed_count:]),
        aggregate_failed_records=tuple(failed_records),
        source_pathologies=tuple(source_pathologies),
        mutation_events=tuple(mutation_events),
        findings=tuple(findings),
        observed_touch_results=tuple(observed_touch_results),
        assessments=tuple(assessments),
        occurrences=tuple(occurrences),
        terminal_residuals=tuple(terminal_residuals),
        write_receipts=tuple(write_receipts),
        write_audits=tuple(write_audits),
        emitted_migration_records=tuple(migration_records),
        projection_residuals=tuple(projection_residuals),
    )


def _artifact_residual(
    source: FiPromotionShadowArtifactSource,
    source_index: int,
    value: object,
    error: Exception,
) -> FiPromotionShadowArtifactResidual:
    runtime_type = nfc(f"{type(value).__module__}.{type(value).__qualname__}")
    diagnostic = nfc(str(error).strip())[:400] or type(error).__name__
    return FiPromotionShadowArtifactResidual(
        source=source,
        source_index=source_index,
        runtime_type=runtime_type,
        diagnostic=diagnostic,
    )


def _capture_environment(
    request: FiPromotionShadowRequest,
) -> tuple[FiPromotionShadowEnvironmentReceipt, MigrationLedger] | FiPromotionShadowRejected:
    try:
        if type(request.context.base_xml_bytes) is not bytes:
            raise TypeError("StatuteContext.base_xml_bytes must be exactly bytes")
        context_base_snapshot = ImmutableIRStateSnapshot(
            exclusively_owned_root=request.context.base_ir
        )
        detached_migrations: list[FiMigrationEventRecord] = []
        owned_migrations: list[MigrationEvent] = []
        for event in request.migration_history_seed:
            for field_name, value in (
                ("event_id", event.event_id),
                ("effective", event.effective),
                ("source_statute", event.source_statute),
            ):
                if (
                    type(value) is not str
                    or value != value.strip()
                    or value != nfc(value)
                ):
                    raise ValueError(
                        f"migration_history_seed {field_name} must be canonical NFC text"
                    )
            detached = capture_fi_migration_event(event)
            detached_migrations.append(detached)
            witness_record = detached.witness
            if (
                witness_record.disposition
                is FiMigrationWitnessDisposition.UNREPRESENTABLE_TYPED_RESIDUAL
            ):
                raise ValueError(
                    "migration seed contains an open witness shape the shadow environment cannot own"
                )
            witness: object | None = None
            if (
                witness_record.disposition
                is FiMigrationWitnessDisposition.CANONICAL_STRING_MAP
            ):
                witness = dict(witness_record.string_map_entries)
            owned_migrations.append(
                MigrationEvent(
                    event_id=detached.event_id,
                    kind=event.kind,
                    from_address=detached.from_address,
                    to_address=detached.to_address,
                    effective=detached.effective,
                    source_statute=detached.source_statute,
                    witness=witness,
                )
            )
        replay_history = tuple(dc_replace(operation) for operation in request.replay_history_seed)
        strict_profile = (
            dc_replace(request.strict_profile)
            if request.strict_profile is not None
            else None
        )
        receipt = FiPromotionShadowEnvironmentReceipt(
            statute_id=request.context.id,
            context_title=request.context.title,
            context_base_snapshot=context_base_snapshot,
            context_base_xml_sha256=hashlib.sha256(
                request.context.base_xml_bytes
            ).hexdigest(),
            amendment_id=request.amendment_id,
            replay_mode=request.replay_mode,
            strict_profile=strict_profile,
            path_hint=(tuple(request.path_hint) if request.path_hint is not None else None),
            standalone_section_targets=frozenset(request.standalone_section_targets),
            migration_history_seed=tuple(detached_migrations),
            replay_history_seed=replay_history,
            excluded_runner_lanes=_EXCLUDED_RUNNER_LANES,
        )
    except (AttributeError, TypeError, ValueError) as error:
        return _rejected(
            FiPromotionShadowRejectionCode.EXECUTION_ENVIRONMENT_INVALID,
            str(error) or type(error).__name__,
        )
    return receipt, MigrationLedger(owned_migrations)


def run_fi_promotion_shadow_batch(
    request: FiPromotionShadowRequest,
) -> FiPromotionShadowResult:
    """Run one exact FI subject against an unpublished state and account for it."""

    if type(request) is not FiPromotionShadowRequest:
        return _rejected(
            FiPromotionShadowRejectionCode.INPUT_SHAPE_INVALID,
            "request must be exactly FiPromotionShadowRequest",
        )
    binding_rejection = _validate_bindings(request)
    if binding_rejection is not None:
        return binding_rejection
    try:
        starting_snapshot = ImmutableIRStateSnapshot(
            exclusively_owned_root=request.starting_state.ir
        )
    except (AttributeError, TypeError, ValueError) as error:
        return _rejected(
            FiPromotionShadowRejectionCode.INPUT_SHAPE_INVALID,
            str(error) or type(error).__name__,
        )
    captured_environment = _capture_environment(request)
    if isinstance(captured_environment, FiPromotionShadowRejected):
        return captured_environment
    environment, migration_ledger = captured_environment

    # Reuse the finalizer as the sole owner of subject/population/resolver
    # accounting validation.  With no terminals, a valid non-empty subject must
    # produce exactly the complete missing-denominator Incomplete arm.
    preflight = finalize_fi_promotion_apply_batch(
        execution_subject=request.execution_subject,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        expected_batch_before=starting_snapshot,
        occurrences=(),
        terminal_residuals=(),
    )
    if type(preflight) is FiPromotionApplyBatchRejected:
        return _rejected(
            FiPromotionShadowRejectionCode.PREFLIGHT_ACCOUNTING_REJECTED,
            "FI promotion batch accounting rejected the supplied denominator before apply",
            batch_rejection=preflight,
        )
    expected_ordinals = tuple(range(len(request.execution_subject.members)))
    if (
        type(preflight) is not FiPromotionApplyBatchIncomplete
        or preflight.missing_member_ordinals != expected_ordinals
        or preflight.missing_sequence_ordinals != expected_ordinals
    ):
        return _rejected(
            FiPromotionShadowRejectionCode.PREFLIGHT_ACCOUNTING_UNEXPECTED,
            "empty-terminal preflight did not expose the exact missing subject denominator",
        )

    legal_operations: list[LegalOperation] = list(environment.replay_history_seed)
    replay_history_seed_count = len(legal_operations)
    apply_results: list[ApplyResolvedOpResult] = []
    failed_ops: list[FailedOp] = []
    source_pathologies: list[SourcePathology] = []
    mutation_events: list[ApplyMutationEvent] = []
    findings: list[Finding] = []
    observed_touch_results: list[MutationAccountingResult] = []
    assessments: list[FiPreApplyOccupancyAssessment] = []
    occurrences: list[FiPromotionApplyOccurrence] = []
    terminal_residuals: list[FiPromotionApplyTerminalResidual] = []
    write_receipts: list[WriteReceipt] = []
    write_audits: list[ObservedWriteAudit] = []
    sinks = ApplyResolvedOpSinks(
        write_receipts_out=write_receipts,
        write_audits_out=write_audits,
        lo_ops_out=legal_operations,
        failed_ops_out=failed_ops,
        source_pathologies_out=source_pathologies,
        mutation_events_out=mutation_events,
        findings_out=findings,
        observed_touch_results_out=observed_touch_results,
        promotion_preapply_occupancy_assessments_out=assessments,
        promotion_apply_occurrences_out=occurrences,
        promotion_apply_terminal_residuals_out=terminal_residuals,
    )
    sequencer = FiPromotionApplySequencer(request.execution_subject)
    # A fresh shell prevents lazy resolver/index caches from mutating the
    # caller-owned ReplayState.  The snapshot reconstruction also gives this
    # shadow fold its own complete IR object graph.
    state = ReplayState(
        ir=starting_snapshot.to_ir_node(),
        revision=request.starting_state.revision,
    )
    failures: list[FiPromotionShadowExecutionFailure] = []
    batch_rejection_from_execution: FiPromotionApplyBatchRejected | None = None
    for binding in request.ordered_bindings:
        occurrence_cursor = len(occurrences)
        semantic_resolved_op = _source_semantic_resolved_op(binding.resolved_op)
        promotion_input = FiPromotionPreApplyOccupancyInput(
            member=binding.member,
            resolver_record=binding.resolver_record,
            sequencer=sequencer,
        )
        try:
            applied = apply_resolved_op_with_audit(
                ApplyResolvedOpRequest(
                    state=state,
                    ctx=request.context,
                    rop=semantic_resolved_op,
                    amendment_id=request.amendment_id,
                    replay_mode=request.replay_mode,
                    path_hint=environment.path_hint,
                    standalone_section_targets=environment.standalone_section_targets,
                    migration_ledger=migration_ledger,
                    strict_profile=environment.strict_profile,
                    promotion_preapply_occupancy_input=promotion_input,
                    promotion_expected_preapply_occupancy_assessment=(
                        request.expected_preapply_occupancy
                    ),
                ),
                sinks,
            )
        except Exception as error:  # noqa: BLE001 - named total-accounting boundary
            diagnostic = nfc(str(error).strip())[:400] or type(error).__name__
            if diagnostic in {
                "landed path state before-node disagrees with receipt",
                "landed path state after-node disagrees with receipt",
                "landed path state is missing its receipt hash commitment",
            }:
                # A forged post-apply occurrence can fail its carrier
                # constructor before the batch finalizer receives the
                # occurrence.  Preserve that typed contradiction as the batch
                # rejection arm instead of letting a raw execution interruption
                # hide the forged receipt evidence.
                batch_rejection_from_execution = FiPromotionApplyBatchRejected(
                    code=FiPromotionBatchRejectionCode.LANDED_EVIDENCE_CONTRADICTION,
                    diagnostic=diagnostic,
                    carrier_path=(
                        f"occurrences[{binding.member.member_ordinal}]"
                        ".landed_write_evidence"
                    ),
                )
            failures.append(
                FiPromotionShadowExecutionFailure(
                    member_ordinal=binding.member.member_ordinal,
                    exception_type=(
                        f"{type(error).__module__}.{type(error).__qualname__}"
                    )[:400],
                    diagnostic=diagnostic,
                )
            )
            # No returned ReplayState exists.  Any post-write state remains
            # factual evidence in the occurrence snapshot, never a state to
            # continue folding or publish.
            break
        if len(occurrences) == occurrence_cursor + 1:
            # Keep the original typed resolved-op carrier as the occurrence's
            # source witness.  The apply/frame/state identity was computed from
            # the source-semantic projection above; the adapter's projection
            # hash deliberately proves those carriers equivalent.
            occurrence = occurrences[occurrence_cursor]
            if occurrence.resolved_op != binding.resolved_op:
                occurrences[occurrence_cursor] = dc_replace(
                    occurrence,
                    resolved_op=binding.resolved_op,
                )
        apply_results.append(applied)
        state = applied.state

    batch_result = (
        batch_rejection_from_execution
        if batch_rejection_from_execution is not None
        else finalize_fi_promotion_apply_batch(
            execution_subject=request.execution_subject,
            occurrence_population=request.occurrence_population,
            resolver_evidence=request.resolver_evidence,
            expected_batch_before=starting_snapshot,
            occurrences=tuple(occurrences),
            terminal_residuals=tuple(terminal_residuals),
        )
    )
    artifacts = _artifacts(
        apply_results=apply_results,
        legal_operations=legal_operations,
        failed_ops=failed_ops,
        source_pathologies=source_pathologies,
        mutation_events=mutation_events,
        findings=findings,
        observed_touch_results=observed_touch_results,
        assessments=assessments,
        occurrences=occurrences,
        terminal_residuals=terminal_residuals,
        write_receipts=write_receipts,
        write_audits=write_audits,
        replay_history_seed_count=replay_history_seed_count,
        migration_ledger=migration_ledger,
        migration_history_seed_count=len(environment.migration_history_seed),
    )
    candidate_snapshot = (
        batch_result.batch_after
        if type(batch_result) is FiPromotionApplyBatchClosed
        else None
    )
    candidate_failure = _shadow_candidate_reconciliation_failure(
        starting_snapshot=starting_snapshot,
        batch_result=batch_result,
        artifacts=artifacts,
        execution_failures=tuple(failures),
        candidate_snapshot=candidate_snapshot,
    )
    clean_candidate = candidate_failure is None
    if not clean_candidate:
        candidate_snapshot = None
    if failures:
        disposition = FiPromotionShadowDisposition.EXECUTION_INTERRUPTED
    elif clean_candidate:
        disposition = FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
    else:
        disposition = FiPromotionShadowDisposition.ACCOUNTED_NOT_CANDIDATE
    result = FiPromotionShadowExecuted(
        disposition=disposition,
        starting_snapshot=starting_snapshot,
        environment=environment,
        batch_result=batch_result,
        artifacts=artifacts,
        execution_failures=tuple(failures),
        candidate_snapshot=candidate_snapshot,
    )
    if clean_candidate:
        validate_fi_promotion_shadow_candidate(result)
    return result


__all__ = [
    "FiPromotionShadowApplyBinding",
    "FiPromotionShadowArtifactResidual",
    "FiPromotionShadowArtifactSource",
    "FiPromotionShadowArtifacts",
    "FiPromotionShadowDisposition",
    "FiPromotionExcludedRunnerLane",
    "FiPromotionShadowEnvironmentReceipt",
    "FiPromotionShadowExecuted",
    "FiPromotionShadowExecutionFailure",
    "FiPromotionShadowRejected",
    "FiPromotionShadowRejectionCode",
    "FiPromotionShadowRequest",
    "FiPromotionShadowResult",
    "run_fi_promotion_shadow_batch",
    "validate_fi_promotion_shadow_candidate",
]
