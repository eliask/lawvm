"""PhaseResult construction for ``process_muutoslaki``.

The process function still owns compilation/replay sequencing. This module owns
the boundary projection: local process signals become PhaseResult findings,
legacy out-parameter sinks are populated, and mutation-boundary reports are
projected as registered findings.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, ClassVar, final

from lawvm.finland.compiled_exact_section_replace import (
    FinlandCompiledExactSectionReplaceAccount,
)
from lawvm.finland.sparse_emission_projection import (
    FiProcessEmissionProjectionAccount,
    FiProjectedSparseMemberEmissionCapture,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    FinlandCompiledExactSectionReplaceVerificationDisagreement,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandSourceFormulaOccurrenceAccount,
)

if TYPE_CHECKING:
    from lawvm.core.timeline_results import (
        TimelineCheckedTransitionHistoryInputAccount,
        TimelineHistoryCompositionExpectedWave,
        TimelineHistoryCompositionWaveEvidence,
    )
    from lawvm.finland.apply_loop_state import (
        AppliedGroupMemberEvidence,
        AmendmentTransactionRollback,
        FinlandTimelineHistoryCoalescenceResult,
        TimelineCandidateIdentityAdmission,
    )
    from lawvm.finland.checked_transition_history_ingress import (
        FinlandCheckedTransitionHistoryIngressInput,
        FinlandParentSourcePlanSlot,
    )
    from lawvm.finland.checked_transition_history_ingress_check import (
        FinlandCheckedTransitionHistoryIngressAgreement,
    )
    from lawvm.finland.effective_time_programme_consumption import (
        EffectiveTimeProgrammeConsumption,
    )
    from lawvm.finland.compiler_source_selection.selected_compilation_account import (
        SelectedCompilerSourceCompilationAccount,
    )
    from lawvm.finland.source_compilation_plan.shadow_observation import (
        FinlandAmendmentVerticalShadowObservation,
    )
    from lawvm.core.source_read_result import SourceReadResult
    from lawvm.core.stage_result import StageResult
    from lawvm.finland.ops import ResolvedOp
    from lawvm.finland.source_group_binding import FiSourceGroupBinding
    from lawvm.finland.ordinary_candidate_population import (
        FiOrdinaryCandidateDossierResult,
    )
    from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
        OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0,
        SourceGroupBindingUnavailable,
    )
    from lawvm.finland.fi_member_slot_scope_account import FiMemberSlotScopeAccount
    from lawvm.finland.process_acquisition import FiSourceWitnessProjection
    from lawvm.finland.fi_dry_run_admission_assessment import (
        FiAuthorizationAssessmentResult,
    )
    from lawvm.finland.fi_candidate_account import FiCandidateAccountResult
    from lawvm.finland.fi_candidate_qualification import (
        FiCandidatePopulationQualificationResult,
    )
    from lawvm.finland.fi_candidate_apply_join import (
        FiCandidateApplyJoinResult,
    )
    from lawvm.finland.fi_dry_run_shadow import (
        FiDryRunTransitionVerificationResult,
        FiPromotionDossierProjectionResult,
    )
    from lawvm.finland.fi_local_execution_admission import (
        FiLocalAdmissionResult,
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
    from lawvm.finland.fi_creation_population import FiCreationApplyObservation
    from lawvm.finland.fi_creation_population import FiCreationCanonicalMember
    from lawvm.finland.fi_closed_label_account import (
        FiClosedLabelAccountResult,
        FiLabelAttestationVerificationResult,
    )
    from lawvm.finland.fi_machine_cue_account import FiCueAccountResult
    from lawvm.finland.fi_substitutions_occurrence import FiOccurrenceResult
    from lawvm.finland.source_formula_carriage import (
        FinlandSourceFormulaOccurrenceResult,
    )
    from lawvm.finland.parser_operation_partition_check import ParserOperationPartitionResult
    from lawvm.finland.frontend_compile import FiOriginalOperationCaptureRefusalCustody
    from lawvm.finland.amendment_member_effect import (
        FinlandAmendmentMemberEffectPopulation,
    )
    from lawvm.finland.phase_local_admission import (
        FinlandReplaceAttemptPopulation,
    )
    from lawvm.finland.structural_replace_transition import (
        FinlandStructuralReplaceTransitionPopulation,
    )
    from lawvm.finland.structural_replace_transition_consumer import (
        FinlandStructuralReplaceConsumerAccount,
        FinlandStructuralReplaceConsumerBlocked,
    )
    from lawvm.finland.e2_shadow_history import FinlandE2ShadowHistory
    from lawvm.finland.actual_enacted_fixed_date_plan import (
        FinlandActualEnactedFixedDateClosedInput,
        PlanContradicted,
        PlanUnavailable,
        Produced,
    )
    from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
        FinlandActualEnactedFixedDatePlanDisagreementCode,
        FinlandActualEnactedFixedDatePlanVerificationDisagreement,
        FinlandCheckedActualEnactedFixedDatePlan,
    )

from lawvm.core.effect_lifecycle import (
    EffectLifecycleEvent,
    EffectRef,
    EffectRelation,
    append_unique_effect_lifecycle_events,
    append_unique_effect_refs,
    append_unique_effect_relations,
    merge_unique_effect_lifecycle_events,
    merge_unique_effect_refs,
    merge_unique_effect_relations,
)
from lawvm.core.compile_result import SourcePathology
from lawvm.core.ir import LegalOperation
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.mutation_accounting import MutationInvariantReport as ApplyMutationInvariantReport
from lawvm.core.observation_registry import get_finding_spec
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.provenance import MigrationEvent
from lawvm.core.regex_recognition_coverage import RegexRecognitionCoverage
from lawvm.core.temporal import TemporalEvent
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.apply_events import (
    ApplyMutationEvent,
    build_apply_mutation_invariant_reports,
)
from lawvm.finland.effect_lifecycle_signals import EffectLifecycleOverride, EffectRelationSignal
from lawvm.finland.effect_lifecycle_projection import build_finland_effect_lifecycle
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.statute import ReplayState
from lawvm.finland.ops import FailedOp
from lawvm.finland.replay_findings import (
    _apply_mutation_fallback_event_finding,
    _apply_mutation_invariant_report_finding,
)
from lawvm.finland.restructure_plan import StructuralTransformPlan
from lawvm.finland.vts import VtsSkippedTarget
from lawvm.finland.replay_history_emission import (
    FiAppliedMemberEmissionCapture,
    FiUnjoinedEmissionPopulationResidual,
)

_APPLY_FALLBACK_FINDING_KINDS: tuple[str, ...] = (
    "APPLY.LEGACY_DISPATCH_FALLBACK",
    "APPLY.RELABEL_SKIPPED",
    "APPLY.SCOPE_CONFIDENCE_GLOBAL_FALLBACK",
    "APPLY.SAME_WAVE_MIGRATION_REBASE",
    "APPLY.RESOLVER_BINDING_CONTRACT_ERROR",
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCheckedCompiledExactSectionReplace:
    """Private checked W2A compilation result passed to local plan construction.

    This process-local carrier is not part of ``PhaseResult`` or a caller-owned
    sink. It has no execution, state, history, timeline, or serving authority.
    """

    account: FinlandCompiledExactSectionReplaceAccount
    agreement: FinlandCompiledExactSectionReplaceVerificationAgreement

    def __post_init__(self) -> None:
        if type(self.account) is not FinlandCompiledExactSectionReplaceAccount:
            raise TypeError("checked compiled Replace account must be exactly typed")
        if (
            type(self.agreement)
            is not FinlandCompiledExactSectionReplaceVerificationAgreement
        ):
            raise TypeError("checked compiled Replace agreement must be exactly typed")
        if (
            self.agreement.checked_population_root
            != self.account.source_population.population_root
        ):
            raise ValueError("checked compiled Replace source population does not join")
        if (
            self.agreement.successful_population_root
            != self.account.successful_population_root
        ):
            raise ValueError("checked compiled Replace successful population does not join")
        if self.agreement.account_root != self.account.account_root:
            raise ValueError("checked compiled Replace account root does not join")
        if self.agreement.input_member_total != self.account.coverage.input_member_total:
            raise ValueError("checked compiled Replace input cardinality does not join")
        if (
            self.agreement.positive_terminal_total
            != self.account.coverage.positive_terminal_total
        ):
            raise ValueError("checked compiled Replace positive cardinality does not join")
        if (
            self.agreement.non_positive_terminal_total
            != self.account.coverage.non_positive_terminal_total
        ):
            raise ValueError("checked compiled Replace non-positive cardinality does not join")
        if (
            self.agreement.upstream_residual_terminal_total
            != self.account.coverage.upstream_residual_terminal_total
        ):
            raise ValueError("checked compiled Replace residual cardinality does not join")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCheckedTransitionHistoryProcessEvidence:
    """Process-owned transition bodies and their independently received account."""

    expected_source_wave: "TimelineHistoryCompositionExpectedWave"
    ingress: "FinlandCheckedTransitionHistoryIngressInput"
    account: "TimelineCheckedTransitionHistoryInputAccount"
    receiving_agreement: "FinlandCheckedTransitionHistoryIngressAgreement"
    wave_evidence: "TimelineHistoryCompositionWaveEvidence"
    # History-joined programme receipt. Not an input of the history roots.
    programme_consumption: "EffectiveTimeProgrammeConsumption | None" = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        from lawvm.core.timeline_results import (
            TimelineCompositionConsumerDisposition,
            TimelineCheckedTransitionHistoryInputAccount,
            TimelineCheckedTransitionSourceAccountRoots,
            TimelineHistoryCompositionExpectedWave,
            TimelineHistoryCompositionWaveEvidence,
        )
        from lawvm.finland.checked_transition_history_ingress import (
            FinlandCheckedTransitionHistoryIngressInput,
        )
        from lawvm.finland.checked_transition_history_ingress_check import (
            FinlandCheckedTransitionHistoryIngressAgreement,
        )
        from lawvm.finland.structural_replace_transition_consumer import (
            FinlandStructuralReplaceConsumerAccount,
            FinlandStructuralReplaceConsumerBlocked,
        )

        if type(self.expected_source_wave) is not TimelineHistoryCompositionExpectedWave:
            raise TypeError("process history evidence requires a retained source/plan denominator")
        if type(self.ingress) is not FinlandCheckedTransitionHistoryIngressInput:
            raise TypeError("process history evidence requires exact ingress bodies")
        if type(self.account) is not TimelineCheckedTransitionHistoryInputAccount:
            raise TypeError("process history evidence requires an exact history account")
        if type(self.receiving_agreement) is not FinlandCheckedTransitionHistoryIngressAgreement:
            raise TypeError("process history evidence requires the independent FI agreement")
        if type(self.wave_evidence) is not TimelineHistoryCompositionWaveEvidence:
            raise TypeError("process history evidence requires its neutral sequence projection")
        if (
            self.receiving_agreement.history_input_account_root
            != self.account.history_input_account_root
            or self.receiving_agreement.checkpoint_expectation_root
            != self.ingress.checkpoint.expectation_root
        ):
            raise ValueError(
                "process history receiving agreement does not join its exact inputs"
            )
        if (
            self.wave_evidence.source_subject_root
            != self.expected_source_wave.source_subject_root
            or self.wave_evidence.account != self.account
            or self.wave_evidence.process_pre_state_root
            != self.ingress.checkpoint.pre_w2c_state_root
            or self.wave_evidence.process_pre_revision
            != self.ingress.checkpoint.pre_w2c_revision
            or self.wave_evidence.process_post_state_root
            != self.ingress.checkpoint.post_w2c_state_root
            or self.wave_evidence.process_post_revision
            != self.ingress.checkpoint.post_w2c_revision
        ):
            raise ValueError("neutral sequence projection does not join process-owned evidence")
        roots = self.account.source_account_roots
        if type(roots) is not TimelineCheckedTransitionSourceAccountRoots:
            raise TypeError(
                "process checked wave requires exact checked-transition source roots"
            )
        if (
            self.expected_source_wave.affecting_work_id
            != self.account.affecting_work_id
            or self.expected_source_wave.affected_work_id
            != self.account.affected_work_id
            or self.expected_source_wave.checked_input_account_root
            != roots.checked_input_account_root
            or self.expected_source_wave.checked_closure_root
            != roots.checked_closure_root
            or self.expected_source_wave.checked_plan_account_root
            != roots.checked_plan_account_root
            or self.expected_source_wave.plan_value_root != roots.plan_value_root
        ):
            raise ValueError("process source/plan denominator does not join its received account")
        if (
            self.receiving_agreement.checked_disposition_root
            != roots.checked_disposition_root
        ):
            raise ValueError(
                "process receiving disposition does not join its account"
            )
        bodies = self.ingress.transition_bodies
        if bodies is None:
            if roots.checked_disposition_root is not None:
                raise ValueError(
                    "process disposition root exists without retained transition bodies"
                )
            raise ValueError(
                "process consumer absence: mandatory wave claim lacks retained transition bodies and checked disposition"
            )
        if (
            self.receiving_agreement.checked_sequence_evidence_root
            != self.wave_evidence.sequence_evidence_root
        ):
            raise ValueError(
                "process history receiving agreement does not join its exact sequence evidence"
            )
        consumer = bodies.consumer_result
        if type(consumer) is FinlandStructuralReplaceConsumerAccount:
            actual_consumer_root = consumer.account_root
            actual_consumer_disposition = (
                TimelineCompositionConsumerDisposition.INSTALLED_CHANGED
                if self.wave_evidence.process_post_state_root
                != self.wave_evidence.process_pre_state_root
                else TimelineCompositionConsumerDisposition.INSTALLED_UNCHANGED
            )
        elif type(consumer) is FinlandStructuralReplaceConsumerBlocked:
            actual_consumer_root = consumer.blocked_root
            actual_consumer_disposition = TimelineCompositionConsumerDisposition.BLOCKED
        else:
            raise TypeError("process ingress retained an unknown consumer result")
        if (
            roots.checked_disposition_root != actual_consumer_root
            or self.receiving_agreement.checked_disposition_root
            != actual_consumer_root
            or self.wave_evidence.consumer_result_root != actual_consumer_root
            or self.wave_evidence.consumer_disposition
            is not actual_consumer_disposition
        ):
            raise ValueError(
                "process consumer root or disposition does not join the retained consumer body"
            )
        if self.programme_consumption is not None:
            from lawvm.finland.effective_time_programme_consumption import (
                EffectiveTimeProgrammeConsumption,
            )

            if type(self.programme_consumption) is not EffectiveTimeProgrammeConsumption:
                raise TypeError(
                    "process history evidence programme consumption has the wrong species"
                )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCompositionProcessEvidence:
    """Exact process-owned state and apply evidence for composition receiving.

    This is an internal evidence projection over existing process/apply owners.
    It does not authorize replay and is returned only when the caller explicitly
    requested composition evidence retention.
    """

    initial_state: ImmutableIRStateSnapshot
    before_apply_state: ImmutableIRStateSnapshot
    before_apply_revision: int
    attempted_state: ImmutableIRStateSnapshot
    attempted_revision: int
    returned_state: ImmutableIRStateSnapshot
    returned_revision: int
    resolved_operations: tuple["ResolvedOp", ...]
    applied_members: tuple["AppliedGroupMemberEvidence", ...]
    coalescence: "FinlandTimelineHistoryCoalescenceResult"
    candidate_admission: "TimelineCandidateIdentityAdmission"
    emitted_operations: tuple[LegalOperation, ...]
    member_emission_captures: tuple[FiAppliedMemberEmissionCapture | FiProjectedSparseMemberEmissionCapture, ...]
    unjoined_emission_population: FiUnjoinedEmissionPopulationResidual
    attempted_mutation_events: tuple[ApplyMutationEvent, ...]
    attempted_write_audits: tuple[ObservedWriteAudit, ...]
    attempted_write_receipts: tuple[WriteReceipt, ...]
    attempted_temporal_events: tuple[TemporalEvent, ...]
    attempted_migration_events: tuple[MigrationEvent, ...]
    rollback: "AmendmentTransactionRollback | None"
    emission_projection_account: FiProcessEmissionProjectionAccount | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        from lawvm.finland.apply_loop_state import (
            AppliedGroupMemberEvidence,
            AmendmentTransactionRollback,
            FinlandTimelineHistoryCoalescenceResult,
            TimelineCandidateIdentityAdmission,
        )
        from lawvm.finland.ops import ResolvedOp

        for field_name, snapshot in (
            ("initial_state", self.initial_state),
            ("before_apply_state", self.before_apply_state),
            ("attempted_state", self.attempted_state),
            ("returned_state", self.returned_state),
        ):
            if type(snapshot) is not ImmutableIRStateSnapshot:
                raise TypeError(
                    f"process composition {field_name} must be an exact state snapshot"
                )
        for field_name, revision in (
            ("before_apply_revision", self.before_apply_revision),
            ("attempted_revision", self.attempted_revision),
            ("returned_revision", self.returned_revision),
        ):
            if type(revision) is not int or revision < 0:
                raise ValueError(
                    f"process composition {field_name} must be a non-negative integer"
                )
        if self.attempted_revision < self.before_apply_revision:
            raise ValueError("process composition attempted revision precedes apply")
        if type(self.resolved_operations) is not tuple or not all(
            type(operation) is ResolvedOp
            for operation in self.resolved_operations
        ):
            raise TypeError("process composition resolved operations must be exact ResolvedOp rows")
        if type(self.applied_members) is not tuple or not all(
            type(member) is AppliedGroupMemberEvidence
            for member in self.applied_members
        ):
            raise TypeError("process composition applied members must be exact member evidence")
        if type(self.coalescence) is not FinlandTimelineHistoryCoalescenceResult:
            raise TypeError("process composition requires the exact coalescence result")
        if type(self.candidate_admission) is not TimelineCandidateIdentityAdmission:
            raise TypeError("process composition requires the exact candidate admission")
        if type(self.emitted_operations) is not tuple or not all(
            type(operation) is LegalOperation
            for operation in self.emitted_operations
        ):
            raise TypeError("process composition emitted operations must be exact LegalOperation rows")
        if type(self.member_emission_captures) is not tuple or not all(
            type(capture) in (FiAppliedMemberEmissionCapture, FiProjectedSparseMemberEmissionCapture)
            for capture in self.member_emission_captures
        ):
            raise TypeError("process composition captures must be exact member emissions")
        if type(self.unjoined_emission_population) is not FiUnjoinedEmissionPopulationResidual:
            raise TypeError("process composition requires the exact unjoined population residual")
        if (
            self.unjoined_emission_population.applied_members != self.applied_members
            or self.unjoined_emission_population.emitted_operations
            != self.emitted_operations
        ):
            raise ValueError("process composition residual must retain exact populations")
        for field_name, rows, expected_type in (
            ("attempted_mutation_events", self.attempted_mutation_events, ApplyMutationEvent),
            ("attempted_write_audits", self.attempted_write_audits, ObservedWriteAudit),
            ("attempted_write_receipts", self.attempted_write_receipts, WriteReceipt),
            ("attempted_temporal_events", self.attempted_temporal_events, TemporalEvent),
            ("attempted_migration_events", self.attempted_migration_events, MigrationEvent),
        ):
            if type(rows) is not tuple or not all(type(row) is expected_type for row in rows):
                raise TypeError(
                    f"process composition {field_name} must retain exact typed rows"
                )
        if self.rollback is not None and type(self.rollback) is not AmendmentTransactionRollback:
            raise TypeError("process composition rollback must be exact when present")


@final
@dataclass(frozen=True, slots=True, init=False, match_args=False)
class FinlandProcessPhaseResult(PhaseResult[ReplayState]):
    """Finland result retaining source construction and received history evidence."""

    expected_source_waves: tuple["TimelineHistoryCompositionExpectedWave", ...]
    checked_transition_history_evidence: tuple[
        FinlandCheckedTransitionHistoryProcessEvidence, ...
    ]
    composition_process_evidence: tuple[FinlandCompositionProcessEvidence, ...]
    source_formula_construction_accounts: tuple[FinlandSourceFormulaOccurrenceAccount, ...]
    selected_compiler_source_compilation_accounts: tuple[
        "SelectedCompilerSourceCompilationAccount", ...
    ]
    parser_operation_partition_results: tuple["ParserOperationPartitionResult", ...]
    original_operation_capture_refusal_accounts: tuple[
        "FiOriginalOperationCaptureRefusalCustody", ...
    ]
    parent_source_slots: tuple["FinlandParentSourcePlanSlot", ...]
    source_compilation_history_accounts: tuple[
        "TimelineCheckedTransitionHistoryInputAccount", ...
    ]
    amendment_vertical_shadow_observations: tuple[
        "FinlandAmendmentVerticalShadowObservation", ...
    ]

    def __init__(
        self,
        *,
        output: ReplayState,
        findings: tuple[Finding, ...] = (),
        temporal_events: tuple[TemporalEvent, ...] = (),
        migration_events: tuple[MigrationEvent, ...] = (),
        source_effects: tuple[EffectRef, ...] = (),
        effect_relations: tuple[EffectRelation, ...] = (),
        effect_lifecycle_events: tuple[EffectLifecycleEvent, ...] = (),
        expected_source_waves: tuple[
            "TimelineHistoryCompositionExpectedWave", ...
        ],
        checked_transition_history_evidence: tuple[
            FinlandCheckedTransitionHistoryProcessEvidence, ...
        ],
        composition_process_evidence: tuple[FinlandCompositionProcessEvidence, ...] = (),
        source_formula_construction_accounts: tuple[FinlandSourceFormulaOccurrenceAccount, ...] = (),
        selected_compiler_source_compilation_accounts: tuple[
            "SelectedCompilerSourceCompilationAccount", ...
        ] = (),
        parser_operation_partition_results: tuple[
            "ParserOperationPartitionResult", ...
        ] = (),
        original_operation_capture_refusal_accounts: tuple[
            "FiOriginalOperationCaptureRefusalCustody", ...
        ] = (),
        parent_source_slots: tuple["FinlandParentSourcePlanSlot", ...] = (),
        source_compilation_history_accounts: tuple[
            "TimelineCheckedTransitionHistoryInputAccount", ...
        ] = (),
        amendment_vertical_shadow_observations: tuple[
            "FinlandAmendmentVerticalShadowObservation", ...
        ] = (),
    ) -> None:
        from lawvm.core.timeline_results import (
            TimelineCheckedTransitionHistoryInputAccount,
            TimelineHistoryCompositionExpectedWave,
        )
        from lawvm.finland.checked_transition_history_ingress import FinlandParentSourcePlanSlot
        from lawvm.finland.compiler_source_selection.selected_compilation_account import (
            SelectedCompilerSourceCompilationAccount,
        )
        from lawvm.finland.frontend_compile import (
            FiOriginalOperationCaptureRefusalCustody,
        )
        from lawvm.finland.parser_operation_partition_check import (
            ParserOperationOutsideFamilyAgreement,
            ParserOperationPartitionAgreement,
            ParserOperationPartitionDisagreement,
        )
        from lawvm.finland.source_compilation_plan.shadow_observation import (
            FinlandAmendmentVerticalShadowObservation,
        )

        if type(expected_source_waves) is not tuple or not all(
            type(wave) is TimelineHistoryCompositionExpectedWave
            for wave in expected_source_waves
        ):
            raise TypeError("expected source waves must be an exact typed tuple")
        if type(checked_transition_history_evidence) is not tuple or not all(
            type(evidence) is FinlandCheckedTransitionHistoryProcessEvidence
            for evidence in checked_transition_history_evidence
        ):
            raise TypeError("checked transition history evidence must be an exact typed tuple")
        if type(composition_process_evidence) is not tuple or not all(
            type(evidence) is FinlandCompositionProcessEvidence
            for evidence in composition_process_evidence
        ):
            raise TypeError("process composition evidence must be an exact typed tuple")
        if type(source_formula_construction_accounts) is not tuple or any(
            type(account) is not FinlandSourceFormulaOccurrenceAccount
            for account in source_formula_construction_accounts
        ):
            raise TypeError("source formula construction accounts must be an exact typed tuple")
        if type(selected_compiler_source_compilation_accounts) is not tuple or any(
            type(account) is not SelectedCompilerSourceCompilationAccount
            for account in selected_compiler_source_compilation_accounts
        ):
            raise TypeError(
                "selected compiler source compilation accounts must be an exact typed tuple"
            )
        if type(parser_operation_partition_results) is not tuple or any(
            type(result)
            not in (
                ParserOperationPartitionAgreement,
                ParserOperationOutsideFamilyAgreement,
                ParserOperationPartitionDisagreement,
            )
            for result in parser_operation_partition_results
        ):
            raise TypeError(
                "parser operation partition results must be an exact typed tuple"
            )
        if type(original_operation_capture_refusal_accounts) is not tuple or any(
            type(account) is not FiOriginalOperationCaptureRefusalCustody
            for account in original_operation_capture_refusal_accounts
        ):
            raise TypeError(
                "original operation capture refusal accounts must be an exact typed tuple"
            )
        if type(source_compilation_history_accounts) is not tuple or any(
            type(account) is not TimelineCheckedTransitionHistoryInputAccount
            for account in source_compilation_history_accounts
        ):
            raise TypeError(
                "source compilation history accounts must be an exact typed tuple"
            )
        if any(
            account.source_compilation_provenance is None
            for account in source_compilation_history_accounts
        ):
            raise ValueError(
                "source compilation history accounts require source-compilation provenance"
            )
        if type(amendment_vertical_shadow_observations) is not tuple or any(
            type(observation) is not FinlandAmendmentVerticalShadowObservation
            for observation in amendment_vertical_shadow_observations
        ):
            raise TypeError(
                "amendment vertical shadow observations must be an exact typed tuple"
            )
        if (
            not checked_transition_history_evidence
            and not composition_process_evidence
            and not source_formula_construction_accounts
            and not selected_compiler_source_compilation_accounts
            and not parser_operation_partition_results
            and not original_operation_capture_refusal_accounts
            and not parent_source_slots
            and not source_compilation_history_accounts
            and not amendment_vertical_shadow_observations
        ):
            raise ValueError(
                "FinlandProcessPhaseResult requires retained source construction, "
                "selected compiler-source compilation, transition, composition, "
                "parser-partition, original-operation capture refusal, "
                "source-compilation, or amendment-vertical shadow evidence"
            )
        if type(parent_source_slots) is not tuple or any(
            type(slot) is not FinlandParentSourcePlanSlot for slot in parent_source_slots
        ):
            raise TypeError("parent source slots must be an exact typed tuple")
        if len(expected_source_waves) != len(checked_transition_history_evidence):
            raise ValueError("source expectations and process evidence must be conserved")
        if any(
            expected != evidence.expected_source_wave
            for expected, evidence in zip(
                expected_source_waves,
                checked_transition_history_evidence,
                strict=True,
            )
        ):
            raise ValueError("process evidence differs from the separately retained source expectations")
        PhaseResult.__init__(
            self,
            output=output,
            findings=findings,
            temporal_events=temporal_events,
            migration_events=migration_events,
            source_effects=source_effects,
            effect_relations=effect_relations,
            effect_lifecycle_events=effect_lifecycle_events,
        )
        object.__setattr__(
            self,
            "expected_source_waves",
            expected_source_waves,
        )
        object.__setattr__(
            self,
            "checked_transition_history_evidence",
            checked_transition_history_evidence,
        )
        object.__setattr__(
            self,
            "composition_process_evidence",
            composition_process_evidence,
        )
        object.__setattr__(
            self, "source_formula_construction_accounts", source_formula_construction_accounts
        )
        object.__setattr__(
            self,
            "selected_compiler_source_compilation_accounts",
            selected_compiler_source_compilation_accounts,
        )
        object.__setattr__(
            self,
            "parser_operation_partition_results",
            parser_operation_partition_results,
        )
        object.__setattr__(
            self,
            "original_operation_capture_refusal_accounts",
            original_operation_capture_refusal_accounts,
        )
        object.__setattr__(self, "parent_source_slots", parent_source_slots)
        object.__setattr__(
            self,
            "source_compilation_history_accounts",
            source_compilation_history_accounts,
        )
        object.__setattr__(
            self,
            "amendment_vertical_shadow_observations",
            amendment_vertical_shadow_observations,
        )

    def merge(
        self,
        other: PhaseResult[ReplayState],
    ) -> "FinlandProcessPhaseResult":
        """Preserve custody when a Finland phase result is merged downstream."""

        other_evidence: tuple[FinlandCheckedTransitionHistoryProcessEvidence, ...] = ()
        other_expectations: tuple["TimelineHistoryCompositionExpectedWave", ...] = ()
        other_composition_evidence: tuple[FinlandCompositionProcessEvidence, ...] = ()
        other_construction_accounts: tuple[FinlandSourceFormulaOccurrenceAccount, ...] = ()
        other_selected_accounts: tuple[
            "SelectedCompilerSourceCompilationAccount", ...
        ] = ()
        other_partition_results: tuple["ParserOperationPartitionResult", ...] = ()
        other_refusal_accounts: tuple[
            "FiOriginalOperationCaptureRefusalCustody", ...
        ] = ()
        other_parent_slots: tuple["FinlandParentSourcePlanSlot", ...] = ()
        other_source_compilation: tuple[
            "TimelineCheckedTransitionHistoryInputAccount", ...
        ] = ()
        other_shadow: tuple["FinlandAmendmentVerticalShadowObservation", ...] = ()
        if type(other) is FinlandProcessPhaseResult:
            other_evidence = other.checked_transition_history_evidence
            other_expectations = other.expected_source_waves
            other_composition_evidence = other.composition_process_evidence
            other_construction_accounts = other.source_formula_construction_accounts
            other_selected_accounts = other.selected_compiler_source_compilation_accounts
            other_partition_results = other.parser_operation_partition_results
            other_refusal_accounts = other.original_operation_capture_refusal_accounts
            other_parent_slots = other.parent_source_slots
            other_source_compilation = other.source_compilation_history_accounts
            other_shadow = other.amendment_vertical_shadow_observations
        elif type(other) is not PhaseResult:
            raise TypeError("Finland process result can merge only a phase result")
        return FinlandProcessPhaseResult(
            output=other.output,
            findings=self.finding_ledger + other.finding_ledger,
            temporal_events=self.temporal_events + other.temporal_events,
            migration_events=self.migration_events + other.migration_events,
            source_effects=merge_unique_effect_refs(
                self.source_effects,
                other.source_effects,
                subject="FinlandProcessPhaseResult.source_effects",
            ),
            effect_relations=merge_unique_effect_relations(
                self.effect_relations,
                other.effect_relations,
                subject="FinlandProcessPhaseResult.effect_relations",
            ),
            effect_lifecycle_events=merge_unique_effect_lifecycle_events(
                self.effect_lifecycle_events,
                other.effect_lifecycle_events,
                subject="FinlandProcessPhaseResult.effect_lifecycle_events",
            ),
            expected_source_waves=(
                self.expected_source_waves + other_expectations
            ),
            checked_transition_history_evidence=(
                self.checked_transition_history_evidence + other_evidence
            ),
            composition_process_evidence=(
                self.composition_process_evidence + other_composition_evidence
            ),
            source_formula_construction_accounts=(
                self.source_formula_construction_accounts + other_construction_accounts
            ),
            selected_compiler_source_compilation_accounts=(
                self.selected_compiler_source_compilation_accounts
                + other_selected_accounts
            ),
            parser_operation_partition_results=(
                self.parser_operation_partition_results + other_partition_results
            ),
            original_operation_capture_refusal_accounts=(
                self.original_operation_capture_refusal_accounts + other_refusal_accounts
            ),
            parent_source_slots=self.parent_source_slots + other_parent_slots,
            source_compilation_history_accounts=(
                self.source_compilation_history_accounts + other_source_compilation
            ),
            amendment_vertical_shadow_observations=(
                self.amendment_vertical_shadow_observations + other_shadow
            ),
        )


@final
class FinlandCompiledExactSectionReplaceHandoffDisagreement(ValueError):
    """Loud refusal to admit a checked compilation disagreement."""

    disagreement: FinlandCompiledExactSectionReplaceVerificationDisagreement

    def __init__(
        self,
        disagreement: FinlandCompiledExactSectionReplaceVerificationDisagreement,
    ) -> None:
        if (
            type(disagreement)
            is not FinlandCompiledExactSectionReplaceVerificationDisagreement
        ):
            raise TypeError("handoff disagreement must be exactly typed")
        self.disagreement = disagreement
        super().__init__(
            "FI_COMPILED_EXACT_SECTION_REPLACE_HANDOFF_DISAGREEMENT: "
            f"{disagreement.code.value} at {disagreement.path}: "
            f"{disagreement.detail}"
        )


@final
class FinlandCompiledExactSectionReplaceUnknownVerificationResult(TypeError):
    """Loud refusal of a W2A checker result outside its closed result union."""


class FinlandFixedDatePlanRouteBlockReason(Enum):
    """Finite typed reasons for refusing the selected fixed-date route."""

    PLAN_UNAVAILABLE = "plan_unavailable"
    PLAN_CONTRADICTED = "plan_contradicted"
    WRONG_CONTEXT = "wrong_context"
    MEMBERSHIP_MISMATCH = "membership_mismatch"
    ORDER_MISMATCH = "order_mismatch"
    INSTANT_MISMATCH = "instant_mismatch"
    NON_POSITIVE_MEMBERS = "non_positive_members"
    UPSTREAM_RESIDUALS = "upstream_residuals"
    TRANSITION_RESIDUALS = "transition_residuals"


@final
class FinlandFixedDatePlanRouteDisagreement(ValueError):
    """A plan verifier disagreement blocks route entry before the seal."""

    disagreement: "FinlandActualEnactedFixedDatePlanVerificationDisagreement"
    checked_handoff: FinlandCheckedCompiledExactSectionReplace
    closed_input: "FinlandActualEnactedFixedDateClosedInput"
    product: "Produced | PlanUnavailable | PlanContradicted"
    code: "FinlandActualEnactedFixedDatePlanDisagreementCode"
    path: str
    detail: str

    def __init__(
        self,
        *,
        disagreement: "FinlandActualEnactedFixedDatePlanVerificationDisagreement",
        checked_handoff: FinlandCheckedCompiledExactSectionReplace,
        closed_input: "FinlandActualEnactedFixedDateClosedInput",
        product: "Produced | PlanUnavailable | PlanContradicted",
    ) -> None:
        self.disagreement = disagreement
        self.checked_handoff = checked_handoff
        self.closed_input = closed_input
        self.product = product
        self.code = disagreement.code
        self.path = disagreement.path
        self.detail = disagreement.detail
        super().__init__(
            "FI_FIXED_DATE_PLAN_ROUTE_DISAGREEMENT: "
            f"{disagreement.code.value}:{disagreement.path}:{disagreement.detail}"
        )


@final
class FinlandFixedDatePlanRouteBlocked(RuntimeError):
    """A checked plan/live-population relation blocks route entry or realization."""

    diagnostic_code = "FI_FIXED_DATE_PLAN_ROUTE_BLOCKED"
    checked_handoff: FinlandCheckedCompiledExactSectionReplace
    checked_plan: "FinlandCheckedActualEnactedFixedDatePlan"
    reason: FinlandFixedDatePlanRouteBlockReason
    field_path: str
    detail: str
    sealed_population: "FinlandStructuralReplaceTransitionPopulation | None"
    consumer_blocked: "FinlandStructuralReplaceConsumerBlocked | None"
    history_evidence: FinlandCheckedTransitionHistoryProcessEvidence | None

    def __init__(
        self,
        *,
        checked_handoff: FinlandCheckedCompiledExactSectionReplace,
        checked_plan: "FinlandCheckedActualEnactedFixedDatePlan",
        reason: FinlandFixedDatePlanRouteBlockReason,
        field_path: str,
        detail: str,
        sealed_population: "FinlandStructuralReplaceTransitionPopulation | None" = None,
        consumer_blocked: "FinlandStructuralReplaceConsumerBlocked | None" = None,
        history_evidence: FinlandCheckedTransitionHistoryProcessEvidence | None = None,
    ) -> None:
        if type(reason) is not FinlandFixedDatePlanRouteBlockReason:
            raise TypeError("fixed-date route block reason must be exactly typed")
        for value, name in ((field_path, "field_path"), (detail, "detail")):
            if type(value) is not str or not value or value != value.strip():
                raise TypeError(f"{name} must be non-empty stripped text")
        if (reason is FinlandFixedDatePlanRouteBlockReason.TRANSITION_RESIDUALS) != (
            sealed_population is not None and consumer_blocked is not None
        ):
            raise TypeError(
                "transition residuals require sealed and blocked consumer accounts"
            )
        if sealed_population is not None:
            from lawvm.finland.structural_replace_transition import (
                FinlandStructuralReplaceTransitionPopulation,
            )

            if type(sealed_population) is not FinlandStructuralReplaceTransitionPopulation:
                raise TypeError(
                    "sealed population must be exactly typed for transition residuals"
                )
        if consumer_blocked is not None:
            from lawvm.finland.structural_replace_transition_consumer import (
                FinlandStructuralReplaceConsumerBlocked,
            )

            if type(consumer_blocked) is not FinlandStructuralReplaceConsumerBlocked:
                raise TypeError("consumer_blocked must be exactly typed")
        if history_evidence is not None and (
            type(history_evidence) is not FinlandCheckedTransitionHistoryProcessEvidence
        ):
            raise TypeError("blocked history evidence must be exactly typed")
        if reason is FinlandFixedDatePlanRouteBlockReason.TRANSITION_RESIDUALS and (
            history_evidence is None
        ):
            raise TypeError(
                "transition residual refusal must retain its process history evidence"
            )
        self.checked_handoff = checked_handoff
        self.checked_plan = checked_plan
        self.reason = reason
        self.field_path = field_path
        self.detail = detail
        self.sealed_population = sealed_population
        self.consumer_blocked = consumer_blocked
        self.history_evidence = history_evidence
        super().__init__(
            f"{self.diagnostic_code}:{reason.value}:{field_path}:{detail}"
        )


@final
class FinlandFixedDatePlanRouteAdmissionError(ValueError):
    """A selected fixed-date route input fails exact boundary admission."""

    diagnostic_code: str
    field_path: str
    repair: str
    actual_cardinality: int | None

    def __init__(
        self,
        diagnostic_code: str,
        field_path: str,
        repair: str,
        actual_cardinality: int | None = None,
    ) -> None:
        for value, name in (
            (diagnostic_code, "diagnostic_code"),
            (field_path, "field_path"),
            (repair, "repair"),
        ):
            if type(value) is not str or not value or value != value.strip():
                raise TypeError(f"{name} must be non-empty stripped text")
        if actual_cardinality is not None and type(actual_cardinality) is not int:
            raise TypeError("actual_cardinality must be an exact integer or None")
        self.diagnostic_code = diagnostic_code
        self.field_path = field_path
        self.repair = repair
        self.actual_cardinality = actual_cardinality
        cardinality = (
            ""
            if actual_cardinality is None
            else f":actual_cardinality={actual_cardinality}"
        )
        super().__init__(
            f"{diagnostic_code}:{field_path}:{repair}{cardinality}"
        )


@dataclass(slots=True)
class ProcessSignalBuffers:
    """Mutable per-amendment signals accumulated before PhaseResult projection."""

    process_findings: list[Finding]
    amendment_temporal_events: list[TemporalEvent]
    source_effects: list[EffectRef]
    effect_relations: list[EffectRelation]
    effect_lifecycle_events: list[EffectLifecycleEvent]
    failed_ops: list[FailedOp]
    source_pathologies: list[SourcePathology]
    elaboration_observations: list[dict[str, object]]
    sparse_slot_bindings: list[dict[str, object]]
    sparse_leftovers: list[dict[str, object]]
    commencement_expiry_override_notes: list[EffectLifecycleOverride]
    effect_relation_signals: list[EffectRelationSignal]
    vts_skipped_targets: list[VtsSkippedTarget]

    @classmethod
    def empty(cls) -> "ProcessSignalBuffers":
        return cls(
            process_findings=[],
            amendment_temporal_events=[],
            source_effects=[],
            effect_relations=[],
            effect_lifecycle_events=[],
            failed_ops=[],
            source_pathologies=[],
            elaboration_observations=[],
            sparse_slot_bindings=[],
            sparse_leftovers=[],
            commencement_expiry_override_notes=[],
            effect_relation_signals=[],
            vts_skipped_targets=[],
        )


@dataclass(frozen=True, slots=True)
class ProcessCompatSinks:
    """Legacy process out-parameter sinks retained for CLI/test compatibility."""

    failed_ops_out: list[FailedOp] | None
    source_pathologies_out: list[SourcePathology] | None
    elaboration_observations_out: list[dict[str, object]] | None
    sparse_slot_bindings_out: list[dict[str, object]] | None
    sparse_leftovers_out: list[dict[str, object]] | None
    commencement_expiry_overrides_out: list[EffectLifecycleOverride] | None
    mutation_events_out: list[ApplyMutationEvent] | None
    mutation_invariant_reports_out: list[ApplyMutationInvariantReport] | None


@dataclass(frozen=True, slots=True)
class ProcessAmendmentSinks:
    """Typed external sinks for one ``process_muutoslaki`` invocation.

    This is the call-boundary carrier. ``ProcessCompatSinks`` remains the
    smaller PhaseResult-projection subset used by ``ProcessResultBuilder``.
    """

    compiled_ops_out: list[dict[str, object]] | None = None
    lo_ops_out: list[LegalOperation] | None = None
    failed_ops_out: list[FailedOp] | None = None
    source_pathologies_out: list[SourcePathology] | None = None
    elaboration_observations_out: list[dict[str, object]] | None = None
    sparse_slot_bindings_out: list[dict[str, object]] | None = None
    sparse_leftovers_out: list[dict[str, object]] | None = None
    regex_recognition_coverage_out: list[RegexRecognitionCoverage] | None = None
    commencement_expiry_overrides_out: list[EffectLifecycleOverride] | None = None
    mutation_events_out: list[ApplyMutationEvent] | None = None
    mutation_invariant_reports_out: list[ApplyMutationInvariantReport] | None = None
    write_audits_out: list[ObservedWriteAudit] | None = None
    write_receipts_out: list[WriteReceipt] | None = None
    migration_events_out: list[MigrationEvent] | None = None
    # Shared replay-owned temporal stream.  A later amendment may rewrite the
    # expiry of an earlier source operation; the postprocessor updates this
    # mutable stream in the same transaction as the historical operation list.
    temporal_events_out: list[TemporalEvent] | None = None
    restructure_plans_out: list[StructuralTransformPlan] | None = None
    # StageResult-endgame WAIST #6: the per-amendment canonical-op StageResult
    # account sink. ``compile_amendment_ops`` APPENDS the stage it already builds
    # (the same account that backs the typed-residual decline single-channel) so
    # the replay can aggregate the per-amendment accounts onto
    # ``ReplayProducts.canonical_op_stage`` faithfully — NOT re-derived from the
    # stage-tagless union findings. The carrier only OBSERVES; the decline channel is
    # unchanged.
    canonical_op_stages: list["StageResult[list[ResolvedOp]]"] | None = None
    # Evidence-only FI source-group qualification account. Replay never reads
    # this sink; it preserves the typed value/residual account for callers.
    source_group_binding_results_out: list[
        "StageResult[tuple[FiSourceGroupBinding, ...]] | SourceGroupBindingUnavailable"
    ] | None = None
    # Evidence-only A3b sink for the exact 2026/87 ordinary-candidate dossier.
    # The process/replay fold never reads this carrier and it grants no
    # resolver, occurrence, or mutation authority. May also retain the
    # amendment-vertical observation-unavailable terminal when compile is poisoned.
    ordinary_candidate_dossiers_out: list[
        "FiOrdinaryCandidateDossierResult | OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0"
    ] | None = None
    # Evidence-only fixed 2022/526 member/slot/scope account.  Replay never
    # consumes it and it carries no candidate, subject, or mutation authority.
    fi_member_slot_accounts_out: list["FiMemberSlotScopeAccount"] | None = None
    # Evidence-only source-root projection from the real staged acquisition.
    # This is not consumed by replay or promotion admission.
    source_witness_projections_out: list["FiSourceWitnessProjection"] | None = None
    # Private source-acquisition account carrier.  Replay owns the immutable
    # returned projection; this is not a public capture sink or replay input.
    source_read_results_out: list["SourceReadResult"] | None = None
    # Evidence-only source/promotion sidecar for the pinned FI vertical. The
    # production process coordinator appends the exact source-root account
    # immediately after its staged source read; replay never consumes this sink.
    draft_occurrence_scopes_out: list["FiOccurrenceResult"] | None = None
    # Evidence-only lexical/cue proposal derived from the reconciled pilot
    # occurrence. It is a process-local audit sink, never a replay input.
    draft_target_cue_accounts_out: list["FiCueAccountResult"] | None = None
    # Evidence-only D2 sidecar for the same pinned vertical. It consumes the
    # live parse result and canonical resolved-op stage, but replay never reads it.
    draft_candidate_accounts_out: list["FiCandidateAccountResult"] | None = None
    # Exact human-review ledger and detached signature-verification result for
    # the pinned pilot. Both remain evidence-only and are never replay inputs.
    draft_closed_label_accounts_out: list["FiClosedLabelAccountResult"] | None = None
    draft_label_attestation_verifications_out: list["FiLabelAttestationVerificationResult"] | None = None
    # Evidence-only join of the real candidate account and exact label account.
    # Its current carrier is deliberately incomplete and never read by replay.
    draft_candidate_population_qualifications_out: list["FiCandidatePopulationQualificationResult"] | None = None
    # Evidence-only join reconstructed from the exact production prefix-state
    # resolver attempt and the real pilot candidate account.
    draft_candidate_apply_joins_out: list["FiCandidateApplyJoinResult"] | None = None
    # Process-local dry-run verification for the pinned FI profile.  The
    # production coordinator resolves caller-owned context/selection before
    # invoking two unpublished executions; the sink remains evidence-only.
    draft_repeated_shadows_out: list["FiDryRunTransitionVerificationResult"] | None = None
    # Total projection result: a representable exact verified terminal becomes
    # the existing generic unresolved dossier; unrepresentable projections and
    # every upstream refusal remain typed and inspectable.
    # This sink never mints authority.
    promotion_dossier_projection_results_out: list["FiPromotionDossierProjectionResult"] | None = None
    # Process-local exact-head admission plus one isolated checked attempt.
    # This remains unpublished and grants no reusable capability.
    draft_admitted_attempts_out: list["FiLocalAdmissionResult"] | None = None
    # One isolated process-local namespace-head swap. This is not an
    # authorized/public replay commit and does not mutate the main fold.
    draft_local_transition_commits_out: list["FiLocalCommitResult"] | None = None
    # Sealed postcondition that the executor published the exact admitted
    # terminal after ordinary group finalization and supplemental recovery.
    draft_main_fold_publications_out: list["FiMainFoldPublicationResult"] | None = None
    # Evidence-only policy assessment for entry into the pilot's isolated dry
    # run. It never grants replay authority or an execution permit.
    draft_authorization_assessments_out: list["FiAuthorizationAssessmentResult"] | None = None
    # Evidence-only occurrence stream from the typed apply boundary.  It is
    # threaded here solely so replay-level FI–FI attribution can consume the
    # original member-bound no-write observation.
    promotion_apply_occurrences_out: list["FiPromotionApplyOccurrence"] | None = None
    ordinary_apply_subject_crosswalk_rejections_out: list["FiOrdinaryApplySubjectCrosswalkRejection"] | None = None
    promotion_apply_terminal_residuals_out: list["FiPromotionApplyTerminalResidual"] | None = None
    # FI-C0B apply-local compact observations; evidence only.
    fi_creation_observations_out: list["FiCreationApplyObservation"] | None = None
    fi_creation_canonical_members_out: list["FiCreationCanonicalMember"] | None = None
    # Evidence-only carriage of the existing source formula occurrence account.
    # The private process sink appends exactly one row when explicitly requested.
    source_formula_occurrence_results_out: list["FinlandSourceFormulaOccurrenceResult"] | None = None
    parser_operation_partition_results_out: list["ParserOperationPartitionResult"] | None = None
    member_effect_populations_out: list["FinlandAmendmentMemberEffectPopulation"] | None = None
    # Evidence-only exact-prestate + phase-local admission attempt accounts for
    # closed Replace members. Replay never consumes this sink; it grants no
    # serving write, portable permit, or history/PIT authority.
    replace_attempt_populations_out: list["FinlandReplaceAttemptPopulation"] | None = None
    # Evidence-only sealed structural Replace transition outcomes. Observation
    # for the maintained fold; no portable permit mint and no history/PIT owner.
    structural_replace_transition_populations_out: (
        list["FinlandStructuralReplaceTransitionPopulation"] | None
    ) = None
    # Source-order consumer accounts over sealed transition outcomes. Evidence
    # for the maintained selected-family fold after ResolvedOp predecessor
    # deletion; not a portable permit or history owner.
    structural_replace_consumer_accounts_out: (
        list["FinlandStructuralReplaceConsumerAccount"] | None
    ) = None
    # Private non-durable E2 shadow histories captured at the sealed write
    # boundary when explicitly sunk. Observation only; B remains serving.
    e2_shadow_histories_out: list["FinlandE2ShadowHistory"] | None = None
    # Optional mirror of the §13.3 selected compilation terminal. Completeness
    # does not depend on this sink; the PhaseResult / typed failure owns it.
    selected_compiler_source_compilation_accounts_out: (
        list["SelectedCompilerSourceCompilationAccount"] | None
    ) = None
    amendment_vertical_shadow_observations_out: (
        list["FinlandAmendmentVerticalShadowObservation"] | None
    ) = None


@dataclass(slots=True)
class ProcessResultBuilder:
    amendment_id: str
    buffers: ProcessSignalBuffers
    migration_ledger: MigrationLedger
    migration_ledger_initial_len: int
    sinks: ProcessCompatSinks
    mutation_cursor: int = 0
    target_statute: str = ""
    checked_transition_history_evidence: (
        FinlandCheckedTransitionHistoryProcessEvidence | None
    ) = None
    expected_source_wave: "TimelineHistoryCompositionExpectedWave | None" = None
    composition_process_evidence: FinlandCompositionProcessEvidence | None = None
    source_formula_construction_accounts: tuple[FinlandSourceFormulaOccurrenceAccount, ...] = ()
    selected_compiler_source_compilation_accounts: tuple[
        "SelectedCompilerSourceCompilationAccount", ...
    ] = ()
    parser_operation_partition_results: tuple["ParserOperationPartitionResult", ...] = ()
    original_operation_capture_refusal_accounts: tuple[
        "FiOriginalOperationCaptureRefusalCustody", ...
    ] = ()
    parent_source_slots: tuple["FinlandParentSourcePlanSlot", ...] = ()
    source_compilation_history_accounts: tuple[
        "TimelineCheckedTransitionHistoryInputAccount", ...
    ] = ()
    amendment_vertical_shadow_observations: tuple[
        "FinlandAmendmentVerticalShadowObservation", ...
    ] = ()

    def build(self, output_state: Any) -> PhaseResult[Any]:
        """Build PhaseResult from local phase-owned signals and project compat sinks."""
        amendment_temporal_events = list(self.buffers.amendment_temporal_events)
        merged_findings: list[Finding] = list(self.buffers.process_findings)
        if self.buffers.source_pathologies:
            merged_findings.extend(
                Finding(
                    kind="ELAB.SOURCE_PATHOLOGY",
                    role="observation",
                    stage="process_muutoslaki",
                    detail=p.as_detail(),
                    source_statute=p.source_statute or self.amendment_id,
                    blocking=False,
                )
                for p in self.buffers.source_pathologies
            )
        if self.buffers.elaboration_observations:
            for observation in self.buffers.elaboration_observations:
                kind = str(observation.get("kind", "")).strip()
                if not kind:
                    continue
                spec = get_finding_spec(kind)
                role = (
                    spec.role
                    if spec is not None and spec.role != "barrier"
                    else "observation"
                )
                blocking = (
                    spec.role != "observation"
                    and spec.default_enforcement in ("strict_fail", "hard_fail")
                    if spec is not None
                    else False
                )
                merged_findings.append(
                    Finding(
                        kind=str(observation.get("kind", "")),
                        role=role,
                        stage=str(observation.get("stage") or "process_muutoslaki"),
                        detail=dict(observation),
                        source_statute=(
                            str(observation.get("source_statute") or self.amendment_id)
                        ),
                        blocking=blocking,
                    )
                )
        if self.buffers.vts_skipped_targets:
            merged_findings.extend(
                Finding(
                    kind=record.rule_id,
                    role="observation",
                    stage=record.phase,
                    detail=record.as_detail(),
                    source_statute=record.source_statute or self.amendment_id,
                    blocking=record.blocking,
                )
                for record in self.buffers.vts_skipped_targets
            )
        if self.buffers.failed_ops:
            merged_findings.extend(
                Finding(
                    kind="APPLY.FAILED_OPERATION",
                    role="obligation",
                    stage="process_muutoslaki",
                    detail={**f.as_detail(), "barrier_code": "APPLY.FAILED_OPERATION"},
                    blocking=True,
                    source_statute="",
                )
                for f in self.buffers.failed_ops
            )

        current_events = (self.sinks.mutation_events_out or [])[self.mutation_cursor:]
        self.mutation_cursor = len(self.sinks.mutation_events_out or [])
        mutation_invariant_reports = build_apply_mutation_invariant_reports(current_events)
        if self.sinks.mutation_invariant_reports_out is not None:
            self.sinks.mutation_invariant_reports_out.extend(mutation_invariant_reports)
        self._append_apply_mutation_findings(merged_findings, mutation_invariant_reports)
        self._append_apply_fallback_findings(merged_findings)
        self._append_effect_lifecycle_projection()

        self.project_compat_sinks()
        evidence_rows = (
            ()
            if self.checked_transition_history_evidence is None
            else (self.checked_transition_history_evidence,)
        )
        expectation_rows = (
            () if self.expected_source_wave is None else (self.expected_source_wave,)
        )
        if bool(evidence_rows) != bool(expectation_rows):
            raise ValueError("process result must retain both source expectation and returned evidence")
        if (
            self.checked_transition_history_evidence is not None
            or self.composition_process_evidence is not None
            or self.source_formula_construction_accounts
            or self.selected_compiler_source_compilation_accounts
            or self.parser_operation_partition_results
            or self.original_operation_capture_refusal_accounts
            or self.parent_source_slots
            or self.source_compilation_history_accounts
            or self.amendment_vertical_shadow_observations
        ):
            return FinlandProcessPhaseResult(
                output=output_state,
                findings=tuple(self._dedupe_findings(merged_findings)),
                temporal_events=tuple(amendment_temporal_events),
                migration_events=tuple(
                    self.migration_ledger.events[self.migration_ledger_initial_len:]
                ),
                source_effects=tuple(self.buffers.source_effects),
                effect_relations=tuple(self.buffers.effect_relations),
                effect_lifecycle_events=tuple(
                    self.buffers.effect_lifecycle_events
                ),
                expected_source_waves=expectation_rows,
                checked_transition_history_evidence=evidence_rows,
                composition_process_evidence=(
                    ()
                    if self.composition_process_evidence is None
                    else (self.composition_process_evidence,)
                ),
                source_formula_construction_accounts=self.source_formula_construction_accounts,
                selected_compiler_source_compilation_accounts=(
                    self.selected_compiler_source_compilation_accounts
                ),
                parser_operation_partition_results=self.parser_operation_partition_results,
                original_operation_capture_refusal_accounts=(
                    self.original_operation_capture_refusal_accounts
                ),
                parent_source_slots=self.parent_source_slots,
                source_compilation_history_accounts=(
                    self.source_compilation_history_accounts
                ),
                amendment_vertical_shadow_observations=(
                    self.amendment_vertical_shadow_observations
                ),
            )
        return PhaseResult(
            output=output_state,
            findings=tuple(self._dedupe_findings(merged_findings)),
            temporal_events=tuple(amendment_temporal_events),
            migration_events=tuple(self.migration_ledger.events[self.migration_ledger_initial_len:]),
            source_effects=tuple(self.buffers.source_effects),
            effect_relations=tuple(self.buffers.effect_relations),
            effect_lifecycle_events=tuple(self.buffers.effect_lifecycle_events),
        )

    def _append_effect_lifecycle_projection(self) -> None:
        """Project process-level relation notes that do not require canonical ops.

        Effective-date commencement overrides are projected only after the
        relevant canonical operations exist. Route-rejected exact cross-act
        candidates therefore wait for final replay-product assembly, where
        prior operations are available. Expiry/repeal rows remain safe here.
        """
        non_commencement_overrides = tuple(
            row
            for row in self.buffers.commencement_expiry_override_notes
            if not row.effective
        )
        lifecycle_projection = build_finland_effect_lifecycle(
            target_statute=self.target_statute,
            canonical_ops=(),
            temporal_events=(),
            lifecycle_overrides=non_commencement_overrides,
            relation_signals=tuple(self.buffers.effect_relation_signals),
            known_source_effects=tuple(self.buffers.source_effects),
        )
        source_effects = lifecycle_projection.source_effects
        relations = lifecycle_projection.relations
        lifecycle_events = lifecycle_projection.lifecycle_events
        append_unique_effect_refs(
            self.buffers.source_effects,
            source_effects,
            subject="process effect lifecycle projection",
        )
        append_unique_effect_relations(
            self.buffers.effect_relations,
            relations,
            subject="process effect lifecycle projection",
        )
        append_unique_effect_lifecycle_events(
            self.buffers.effect_lifecycle_events,
            lifecycle_events,
            subject="process effect lifecycle projection",
        )

    def project_compat_sinks(self) -> None:
        if self.sinks.failed_ops_out is not None:
            self.sinks.failed_ops_out.extend(self.buffers.failed_ops)
        if self.sinks.source_pathologies_out is not None:
            self.sinks.source_pathologies_out.extend(self.buffers.source_pathologies)
        if self.sinks.elaboration_observations_out is not None:
            self.sinks.elaboration_observations_out.extend(self.buffers.elaboration_observations)
        if self.sinks.sparse_slot_bindings_out is not None:
            self.sinks.sparse_slot_bindings_out.extend(self.buffers.sparse_slot_bindings)
        if self.sinks.sparse_leftovers_out is not None:
            self.sinks.sparse_leftovers_out.extend(self.buffers.sparse_leftovers)
        if self.sinks.commencement_expiry_overrides_out is not None:
            self.sinks.commencement_expiry_overrides_out.extend(
                self.buffers.commencement_expiry_override_notes
            )

    def _append_apply_mutation_findings(
        self,
        merged_findings: list[Finding],
        mutation_invariant_reports: Sequence[ApplyMutationInvariantReport],
    ) -> None:
        seen: set[tuple[str, str, str]] = set()
        for report in mutation_invariant_reports:
            for accounting_result in report.results:
                finding = _apply_mutation_invariant_report_finding(
                    report=report,
                    result=accounting_result,
                    source_statute=self.amendment_id,
                )
                if finding is None:
                    continue
                dedupe_key = (finding.kind, report.op_id, report.helper)
                if dedupe_key in seen:
                    continue
                merged_findings.append(finding)
                seen.add(dedupe_key)

    def _append_apply_fallback_findings(self, merged_findings: list[Finding]) -> None:
        seen: set[tuple[str, str, str, str]] = set()
        for event in self.sinks.mutation_events_out or []:
            if not event.used_fallback_tags:
                continue
            fallback_tags = frozenset(
                str(tag).strip()
                for tag in event.used_fallback_tags
                if str(tag).strip()
            )
            if not fallback_tags:
                continue
            for fallback_kind in _APPLY_FALLBACK_FINDING_KINDS:
                if fallback_kind not in fallback_tags:
                    continue
                finding = _apply_mutation_fallback_event_finding(
                    event=event,
                    fallback_kind=fallback_kind,
                )
                if finding is None:
                    continue
                reason_code = str(finding.detail.get("reason_code") or finding.detail.get("reason_tag") or "")
                dedupe_key = (finding.kind, event.source_statute, event.op_id, reason_code)
                if dedupe_key in seen:
                    continue
                merged_findings.append(finding)
                seen.add(dedupe_key)

    @staticmethod
    def _dedupe_findings(findings: list[Finding]) -> list[Finding]:
        deduped: list[Finding] = []
        seen: set[tuple[str, str, str, str, bool]] = set()
        for finding in findings:
            key = (
                str(finding.kind or ""),
                str(finding.role or ""),
                str(finding.source_statute or ""),
                repr(finding.detail),
                bool(finding.blocking),
            )
            if key in seen:
                continue
            seen.add(key)
            deduped.append(finding)
        return deduped
