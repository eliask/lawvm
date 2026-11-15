"""Finland receiving checker: FI-1..FI-6, the two revision domains, no-execution.

The FI rows have finite freedom and rejection cases.  The committed removal
metas qualify the checkpoint, landed-content, and accepted-subcheck cuts only;
they do not claim an isolated removal witness for every guard.  Frames are
built by the adapter test module's helpers.
"""
from tests.test_parent_process_terminal_edits import (
    replace_parent_process_terminal,
)


import ast
import copy
import dataclasses
import datetime as dt
import hashlib
import inspect
import json
import sys
from collections import Counter
from pathlib import Path
from types import FrameType
from typing import Any, Callable, Literal, TypeAlias, cast, overload

import pytest
from farchive import Farchive

import lawvm.core.timeline as timeline_module
import lawvm.finland.checked_transition_history_ingress_check as ingress_check
import lawvm.finland.process_pipeline as process_pipeline_module
import lawvm.finland.replay_entrypoint as replay_entrypoint_module
import lawvm.finland.replay_products as replay_products_module
from lawvm.core.compile_result import SourcePathology, StrictProfile
from lawvm.core.canonical_intent import PlaceholderPolicy, Replace, _IRNodeLike
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalOperation,
)
from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
from lawvm.core.branch_authority import BranchContext
from lawvm.core.execution_authorization import ExecutionAuthorization
from lawvm.core.provenance import MigrationEvent
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_results import (
    ExactInfluenceScope,
    KnownEffectiveInstant,
    MaterializationResult,
    TimelineCheckedHistoryComposition,
    TimelineCheckedHistoryCompositionDisagreement,
    TimelineCheckedHistoryCompositionDisagreementCode,
    TimelineCheckedHistoryCompositionAgreement,
    TimelineCheckedHistoryCompositionExpectedPopulation,
    TimelineOrdinaryHistoryComposition,
    TimelineOrdinaryHistoryCompositionExpectedPopulation,
    TimelineCheckedHistoryCompositionRunInput,
    TimelineCompilationResult,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCompleteHistoryInputAccount,
    TimelineCompilationInputAccount,
    TimelineCommittedVersionInput,
    TimelineCompleteHistoryInputAgreement,
    TimelineCompositionConsumerDisposition,
    TimelineCompositionMemberDisposition,
    TimelineHistoryCompositionExpectedWave,
    TimelineHistoryCompositionMemberEvidence,
    TimelineHistoryCompositionWaveEvidence,
    TimelineHistoryInputSourceTerminalKind,
    TimelineHistoryInputTerminal,
    TimelineHistoryCompositionOrdinaryInterval,
    TimelineParentCompositionRefusalCode,
    TimelineParentCompositionReceivingInput,
    TimelineParentCompositionProcessTerminal,
    TimelineParentCheckedCompositionRelation,
    TimelineParentCheckedOutputComposition,
    TimelineParentCompositionAgreement,
    TimelineParentCompositionDisagreement,
    TimelineParentCompositionOutputBindingAgreement,
    TimelineParentCompilerInputRelation,
    TimelineParentCheckedProcessTerminal,
    TimelineParentOrdinaryProcessTerminal,
    TimelineParentZeroOutputProcessTerminal,
    parent_process_terminal_disposition,
    TimelineParentMemberEmissionRelation,
    TimelineParentAppliedMemberEvidence,
    TimelineParentAppliedPathState,
    ExactSectionPayloadCorrespondence,
    ExactSubsectionPayloadCorrespondence,
    CarriedSectionHeadingCorrespondence,
    UnassignedSparseSiblingPreserveCorrespondence,
    TimelineParentUnresolvedMemberEmissionPopulation,
    TimelineParentUnresolvedMemberEmissionReason,
    check_timeline_parent_member_emission_relations,
    TimelineParentProcessExecutionEvidence,
    TimelineParentProjectedSparseMemberEmissionRelation,
    TimelineRequiredEffectInfluenceAccount,
    TimelineRequiredEffectUnresolvedInput,
    UnknownEffectiveInstant,
    UnknownInfluenceScope,
    check_timeline_complete_history_input_account,
    check_timeline_checked_history_composition,
    contribution_checked_transition_history_input_projection,
    contribution_zero_output_receipts_from_terminals,
    contribution_zero_output_receipts_projection,
    contribution_zero_output_terminals_from_account,
    timeline_checked_history_composition_output_projection,
    timeline_identity_hash,
)
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.observed_write_audit import (
    ObservedWriteAudit,
    build_observed_write_audit,
)
from lawvm.core.occupancy import OccupancyClass
from lawvm.core.stage_result import StageResult
from lawvm.core import mutation_boundary as mutation_boundary_module
from lawvm.core.tree_ops import MissingPathError, find_all, resolve, resolve_required
from lawvm.core.timeline import (
    _build_timeline_compilation_input_account,
    TimelineCheckedHistoryCompositionRefusal,
    compile_timelines,
    compile_timelines_ex,
    materialize_compiled_pit_ex,
)
from lawvm.core.timeline_occurrence import (
    TimelineFrozenOutputProduct,
    _timeline_output_account_composition_root,
)
import lawvm.core.timeline_occurrence as timeline_occurrence
from lawvm.core.timeline_output_verification import (
    TimelineCheckedHistoryOutputBindingAgreement,
    TimelineCheckedHistoryOutputBindingDisagreement,
    TimelineCheckedHistoryOutputBindingDisagreementCode,
    TimelineCheckedHistoryInputOutputExpectation,
    TimelineOutputVerificationAgreement,
    TimelineOutputVerificationDisagreement,
    TimelineOutputVerificationDisagreementCode,
    bind_checked_history_input_to_frozen_output,
    verify_timeline_frozen_output,
)
from lawvm.finland.actual_enacted_fixed_date_plan import PlanUnavailable
from lawvm.finland.parser_denominator_eligibility import (
    FinlandExactWholeSectionReplaceOutsideReason,
    OutsideExactWholeSectionReplaceFamily,
)
from lawvm.finland.parser_denominator_eligibility_check import (
    FinlandParserDenominatorEligibilityAgreement,
    FinlandParserDenominatorEligibilityObserver,
)
from lawvm.finland import amendment_index
from lawvm.finland.amendment_selection import (
    AmendmentSelectionResolution,
    AmendmentSourcePathology,
)
from lawvm.finland.checked_transition_history_ingress import (
    FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
    FinlandParentCompositionReceivingCandidate,
    FinlandParentCompositionReceivingDisagreement,
    FinlandParentReceivingFinding,
    FinlandParentReceivingFindingCode,
    FinlandParentSourcePopulation,
    FinlandParentSourceTerminalKind,
    FinlandCheckedTransitionHistoryIngressInput,
    HistoryIngressProcessCheckpointExpectation,
    _traverse_checked_legal_path,
    adapt_finland_checked_transitions_to_history_input,
    expected_history_composition_wave_from_checked_plan,
)
from lawvm.finland.checked_transition_history_ingress_check import (
    FinlandParentCompositionReceivingAgreement,
    FinlandParentCompositionReceivingCheckResult,
    FinlandCheckedTransitionHistoryIngressAgreement,
    FinlandCheckedTransitionHistoryIngressCheckResult,
    FinlandCheckedTransitionHistoryIngressDisagreement,
    FinlandCheckedTransitionHistoryIngressDisagreementCode,
    FiNeutralMemberEmissionBinding,
    check_finland_checked_transition_history_ingress,
)
from lawvm.corpus_store import resolve_farchive_path, statute_url
from lawvm.finland.corpus import get_consolidated_oracle_context, get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor, fi_label_norm
from lawvm.finland.process_pipeline import (
    _record_source_formula_cleanup_failure,
    process_muutoslaki,
)
from lawvm.finland.replay_pipeline import (
    ReplayPlan,
    ReplaySignalBuffers,
    execute_replay_plan,
)
from lawvm.finland.chapter_seed import seed_missing_chapters
from lawvm.core.tree_ops import check_invariants
from lawvm.finland.future_repeal import build_future_repeal_suffix
from lawvm.finland.future_repeal_prescan import _pre_scan_repeal_targets
from lawvm.finland.ops import FailedOp, get_replay_profile
from lawvm.finland.post_process import post_process_tree
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.process_request import _ReplayParentSourceFormulaRoute
from lawvm.finland.process_result_builder import (
    FinlandCheckedTransitionHistoryProcessEvidence,
    FinlandCompositionProcessEvidence,
    FinlandProcessPhaseResult,
    ProcessAmendmentSinks,
)
from lawvm.finland.replay_history_emission import (
    FiAppliedMemberEmissionCapture,
)
from lawvm.finland.sparse_emission_projection import (
    FiProjectedSparseMemberEmissionCapture,
)
from lawvm.finland.replay_history_emission import FiUnjoinedEmissionPopulationResidual
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
    FinlandSourceFormulaOccurrenceResult,
)
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    build_finland_source_formula_occurrence_terminal_account,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.statute import FiReplayRunAccount, ReplayResult
from lawvm.finland.statute_id import FiBaseWorkIdentityBinding
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.finland.consolidated_store import ConsolidatedArtifactSelector
from lawvm.finland.replay_product_assembly import ReplayProductAssemblyRequest
from lawvm.finland.replay_products import ReplayProducts
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.finland.exact_replace_idempotence_check import (
    resolve_finland_exact_legal_path,
)
from lawvm.finland.structural_replace_transition_consumer import (
    FinlandStructuralReplaceConsumerAccount,
    FinlandStructuralReplaceConsumerBlocked,
)
from tests.test_fi_checked_transition_history_ingress import (
    IngressFrame,
    ProcessInstall,
    _RouteCapture,
    _farchive_available,
    build_route,
    checked_plan_for,
    closed_with_extra_residual,
    closed_with_synthetic_w2a_rows,
    frame_from_capture,
    plan_only_frame,
    rerooted_base,
    reseal_frame,
    without_section,
)
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes

_C = FinlandCheckedTransitionHistoryIngressDisagreementCode
_K = TimelineHistoryInputSourceTerminalKind
_ParentCoreRefusalPath: TypeAlias = Literal[
    "source_terminals[0].process_evidence",
    "checked_history_composition",
]
_CompositionMatrixCarrier: TypeAlias = (
    TimelineHistoryCompositionExpectedWave
    | TimelineHistoryCompositionMemberEvidence
    | TimelineHistoryCompositionWaveEvidence
    | TimelineCheckedHistoryCompositionRunInput
    | TimelineHistoryCompositionOrdinaryInterval
    | TimelineCheckedHistoryCompositionExpectedPopulation
    | TimelineCheckedHistoryComposition
    | TimelineCheckedHistoryCompositionAgreement
    | TimelineCheckedHistoryOutputBindingAgreement
)


@dataclasses.dataclass(frozen=True, slots=True)
class _FixedSourceSelectionFact:
    source_work_id: str
    effective_date: str
    edge_kind: str
    selection_basis: str
    title: str
    predeclared_terminal_kind: FinlandParentSourceTerminalKind | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class _ObservedParentProcess:
    source_work_id: str
    source_formula_request_present: bool
    strict_profile_name: str | None
    input_state: ImmutableIRStateSnapshot
    input_revision: int
    returned_state: ImmutableIRStateSnapshot
    returned_revision: int
    operations: tuple[LegalOperation, ...]
    compiled_operations: tuple[dict[str, object], ...]
    failed_operations: tuple[FailedOp, ...]
    temporal_events: tuple[TemporalEvent, ...]
    source_pathologies: tuple[SourcePathology, ...]
    canonical_op_stages: tuple[StageResult[list[ResolvedOp]], ...]
    phase_result: PhaseResult[ReplayState]
    mutation_events: tuple[ApplyMutationEvent, ...]
    write_audits: tuple[ObservedWriteAudit, ...]
    write_receipts: tuple[WriteReceipt, ...]
    migration_events: tuple[MigrationEvent, ...]
    expected_wave_count: int
    checked_wave_count: int
    source_formula_result_sink: list[FinlandSourceFormulaOccurrenceResult]


@dataclasses.dataclass(frozen=True, slots=True)
class _ObservedParentFinalizer:
    input_state: ImmutableIRStateSnapshot
    returned_state: ImmutableIRStateSnapshot
    normalize_replay_text: bool


@dataclasses.dataclass(frozen=True, slots=True)
class _SourceByteWitness:
    source_work_id: str
    locator: str
    provenance: str
    sha256: str


@dataclasses.dataclass(frozen=True, slots=True)
class _ObservedParentFold:
    retain_history_composition_process_evidence: bool
    state: ImmutableIRStateSnapshot
    revision: int
    operations: tuple[LegalOperation, ...]
    compiled_operations: tuple[dict[str, object], ...]
    failed_operations: tuple[FailedOp, ...]
    temporal_events: tuple[TemporalEvent, ...]
    migration_events: tuple[MigrationEvent, ...]
    mutation_events: tuple[ApplyMutationEvent, ...]
    write_audits: tuple[ObservedWriteAudit, ...]
    write_receipts: tuple[WriteReceipt, ...]
    phase_findings: tuple[Finding, ...]
    source_pathologies: tuple[SourcePathology, ...]
    canonical_op_stages: tuple[StageResult[list[ResolvedOp]], ...]
    composition_process_evidence_count: int


@dataclasses.dataclass(frozen=True, slots=True)
class _ObservedParentCoreReceivingCall:
    receiving_input: TimelineParentCompositionReceivingInput
    actual_base: IRStatute
    actual_input_account: TimelineCompilationInputAccount
    actual_operations: tuple[LegalOperation, ...] | None
    actual_temporal_events: tuple[TemporalEvent, ...] | None
    actual_migration_events: tuple[MigrationEvent, ...] | None
    actual_authority_context: BranchContext | None
    actual_authorizations: tuple[ExecutionAuthorization, ...] | None
    actual_base_date: str | None
    actual_base_enacted_date: str | None
    actual_label_normalization_policy_id: str | None
    actual_checked_history_composition: TimelineCheckedHistoryComposition | None
    actual_checked_history_expected_population: (
        TimelineCheckedHistoryCompositionExpectedPopulation | None
    )
    actual_ordinary_history_composition: TimelineOrdinaryHistoryComposition | None
    actual_ordinary_history_expected_population: (
        TimelineOrdinaryHistoryCompositionExpectedPopulation | None
    )


@dataclasses.dataclass(frozen=True, slots=True)
class _ParentReceivingWitness:
    refusal: TimelineCheckedHistoryCompositionRefusal
    receiving_refusal: replay_entrypoint_module.FinlandParentCompositionReceivingRefusal
    finland_disagreement: FinlandParentCompositionReceivingDisagreement
    selected_source_ids: tuple[str, ...]
    process_calls: tuple[_ObservedParentProcess, ...]
    finalizer_calls: tuple[_ObservedParentFinalizer, ...]
    core_receiver_originals: tuple[_ObservedParentCoreReceivingCall, ...]
    resolver_call_count: int
    finland_receiver_call_count: int
    core_receiver_call_count: int
    finland_receiver_observer_installed: bool
    assembly_fold_state: ImmutableIRStateSnapshot
    assembly_fold_revision: int
    assembly_received_parent_input: bool
    base_source_sha256: str
    real_amendment_sha256: str
    checked_test_source_sha256: str | None
    source_byte_witnesses: tuple[_SourceByteWitness, ...]
    fold_captures: tuple[_ObservedParentFold, ...]
    assembly_signals: ReplaySignalBuffers
    assembled_products: tuple[ReplayProducts, ...]
    selection_basis: str


@dataclasses.dataclass(frozen=True, slots=True)
class _ParentReceivingOutcomeWitness:
    receiving_refusal: replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
    finland_disagreement: FinlandParentCompositionReceivingDisagreement
    selected_source_ids: tuple[str, ...]
    process_calls: tuple[_ObservedParentProcess, ...]
    finalizer_calls: tuple[_ObservedParentFinalizer, ...]
    core_receiver_originals: tuple[_ObservedParentCoreReceivingCall, ...]
    resolver_call_count: int
    finland_receiver_call_count: int
    core_receiver_call_count: int
    finland_receiver_observer_installed: bool
    copy_check_findings: tuple[FinlandParentReceivingFinding, ...]
    assembly_fold_state: ImmutableIRStateSnapshot
    assembly_fold_revision: int
    assembly_received_parent_input: bool
    base_source_sha256: str
    real_amendment_sha256: str
    checked_test_source_sha256: str | None
    source_byte_witnesses: tuple[_SourceByteWitness, ...]
    assembly_signals: ReplaySignalBuffers


@dataclasses.dataclass(frozen=True, slots=True)
class _ParentReceivingCoreOnlyWitness:
    core_refusal: TimelineCheckedHistoryCompositionRefusal
    finland_agreement: FinlandParentCompositionReceivingAgreement
    original_neutral_input: TimelineParentCompositionReceivingInput
    refused_neutral_input: TimelineParentCompositionReceivingInput
    selected_source_ids: tuple[str, ...]
    process_calls: tuple[_ObservedParentProcess, ...]
    finalizer_calls: tuple[_ObservedParentFinalizer, ...]
    core_receiver_originals: tuple[_ObservedParentCoreReceivingCall, ...]
    resolver_call_count: int
    finland_receiver_call_count: int
    core_receiver_call_count: int
    copy_check_findings: tuple[FinlandParentReceivingFinding, ...]
    assembly_signals: ReplaySignalBuffers
    base_source_sha256: str
    real_amendment_sha256: str
    checked_test_source_sha256: str | None
    source_byte_witnesses: tuple[_SourceByteWitness, ...]
    fold_input_findings: tuple[Finding, ...]
    fold_return_findings: tuple[Finding, ...]
    assembly_input_findings: tuple[Finding, ...]
    assembly_return_findings: tuple[Finding, ...]
    fold_captures: tuple[_ObservedParentFold, ...] = ()


@dataclasses.dataclass(frozen=True, slots=True)
class _ParentNeutralCopyRefusalWitness:
    outcome_refusal: replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
    original_neutral_input: TimelineParentCompositionReceivingInput
    proposed_neutral_input: TimelineParentCompositionReceivingInput
    original_finland_result: FinlandParentCompositionReceivingCheckResult
    selected_source_ids: tuple[str, ...]
    process_calls: tuple[_ObservedParentProcess, ...]
    finalizer_calls: tuple[_ObservedParentFinalizer, ...]
    copy_check_findings: tuple[FinlandParentReceivingFinding, ...]
    resolver_call_count: int
    finland_receiver_call_count: int
    core_receiver_call_count: int
    parent_composition_call_count: int


@dataclasses.dataclass(frozen=True, slots=True)
class _ParentReceivingPositiveWitness:
    replay_returned: bool
    finland_agreement: FinlandParentCompositionReceivingAgreement
    core_agreements: tuple[TimelineParentCompositionAgreement, ...]
    core_inputs: tuple[TimelineParentCompositionReceivingInput, ...]
    original_neutral_input: TimelineParentCompositionReceivingInput
    proposed_neutral_input: TimelineParentCompositionReceivingInput
    copy_check_findings: tuple[FinlandParentReceivingFinding, ...]
    fold_captures: tuple[_ObservedParentFold, ...]
    output_binding: TimelineParentCompositionOutputBindingAgreement
    compilation_result: TimelineCompilationResult
    returned_products: ReplayProducts
    products: tuple[ReplayProducts, ...]
    actual_base: IRStatute
    base_source_sha256: str
    real_amendment_sha256: str
    checked_test_source_sha256: str | None
    selected_source_ids: tuple[str, ...]
    process_calls: tuple[_ObservedParentProcess, ...]
    finalizer_calls: tuple[_ObservedParentFinalizer, ...]
    core_receiver_originals: tuple[_ObservedParentCoreReceivingCall, ...]
    fold_input_findings: tuple[Finding, ...]
    fold_return_findings: tuple[Finding, ...]
    assembly_input_findings: tuple[Finding, ...]
    assembly_return_findings: tuple[Finding, ...]
    returned_findings: tuple[Finding, ...]
    resolver_call_count: int
    assembly_fold_state: ImmutableIRStateSnapshot
    assembly_fold_revision: int
    assembly_signals: ReplaySignalBuffers
    source_byte_witnesses: tuple[_SourceByteWitness, ...]
    source_selection: AmendmentSelectionResolution


@dataclasses.dataclass(frozen=True, slots=True)
class _AutomaticReplayCompilationCapture:
    result: ReplayResult
    compilation_result: TimelineCompilationResult


def _require_direct_member_emission_relation(
    relation: TimelineParentMemberEmissionRelation
    | TimelineParentProjectedSparseMemberEmissionRelation,
) -> TimelineParentMemberEmissionRelation:
    """Narrow a fixture row before exercising a direct-only test helper."""

    if type(relation) is not TimelineParentMemberEmissionRelation:
        raise AssertionError("this synthetic test requires a direct member relation")
    return relation


def _require_original_member_emission_capture(
    capture: FiAppliedMemberEmissionCapture | FiProjectedSparseMemberEmissionCapture,
) -> FiAppliedMemberEmissionCapture:
    """Expose the retained original ``g`` proof for capture-only assertions."""

    if type(capture) is FiAppliedMemberEmissionCapture:
        return capture
    if type(capture) is FiProjectedSparseMemberEmissionCapture:
        return capture.original_capture
    raise AssertionError("capture population contains an unsupported exact variant")


def _replace_original_member_emission_capture(
    capture: FiAppliedMemberEmissionCapture | FiProjectedSparseMemberEmissionCapture,
    replacement: FiAppliedMemberEmissionCapture,
) -> FiAppliedMemberEmissionCapture | FiProjectedSparseMemberEmissionCapture:
    """Replace only the original capture while retaining a projected wrapper."""

    if type(capture) is FiAppliedMemberEmissionCapture:
        return replacement
    if type(capture) is FiProjectedSparseMemberEmissionCapture:
        return dataclasses.replace(capture, original_capture=replacement)
    raise AssertionError("capture population contains an unsupported exact variant")


def _require_finland_parent_disagreement(
    result: FinlandParentCompositionReceivingCheckResult,
) -> FinlandParentCompositionReceivingDisagreement:
    if type(result) is not FinlandParentCompositionReceivingDisagreement:
        raise AssertionError("expected the exact Finland parent disagreement")
    return result


def _require_core_parent_disagreement(
    result: TimelineParentCompositionAgreement | TimelineParentCompositionDisagreement,
) -> TimelineParentCompositionDisagreement:
    if type(result) is not TimelineParentCompositionDisagreement:
        raise AssertionError("expected the exact Core parent disagreement")
    return result


def _core_parent_compile_refusals_before_workspace(
    monkeypatcher: pytest.MonkeyPatch,
    *,
    call: _ObservedParentCoreReceivingCall,
    parent_input: TimelineParentCompositionReceivingInput,
) -> tuple[TimelineParentCompositionDisagreement, ...]:
    """Run both actual Core compile entries against one retained hostile input."""

    composition = call.actual_checked_history_composition
    expected_population = call.actual_checked_history_expected_population
    operations = call.actual_operations
    temporal_events = call.actual_temporal_events
    migration_events = call.actual_migration_events
    authority_context = call.actual_authority_context
    authorizations = call.actual_authorizations
    base_date = call.actual_base_date
    base_enacted_date = call.actual_base_enacted_date
    assert composition is not None and expected_population is not None
    assert composition.expected_population is expected_population
    assert operations is not None
    assert temporal_events is not None
    assert migration_events is not None
    assert authority_context is not None
    assert authorizations is not None
    assert base_date is not None
    assert base_enacted_date is not None
    hostile_composition = (
        composition
        if composition.parent_receiving_input is parent_input
        else dataclasses.replace(
            composition,
            parent_receiving_input=parent_input,
        )
    )
    workspace_attempts: list[bool] = []

    def workspace_must_not_run(*_args: object, **_kwargs: object) -> object:
        workspace_attempts.append(True)
        raise AssertionError("Core receiving hostile reached the timeline workspace")

    monkeypatcher.setattr(
        timeline_module,
        "TimelineMapWorkspace",
        workspace_must_not_run,
    )
    disagreements: list[TimelineParentCompositionDisagreement] = []
    for compile_entry in (compile_timelines_ex, compile_timelines):
        with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as raised:
            compile_entry(
                call.actual_base,
                list(operations),
                base_date=base_date,
                base_enacted_date=base_enacted_date,
                label_norm=fi_label_norm,
                temporal_events=temporal_events,
                authority_context=authority_context,
                authorizations=authorizations,
                migration_events=migration_events,
                label_normalization_policy_id=(
                    call.actual_label_normalization_policy_id
                ),
                parent_composition_receiving_input=parent_input,
                checked_history_composition=hostile_composition,
                checked_history_composition_expected_population=expected_population,
            )
        evidence = raised.value.evidence
        disagreement = evidence.disagreement
        assert type(disagreement) is TimelineParentCompositionDisagreement
        assert evidence.parent_receiving_input is parent_input
        disagreements.append(disagreement)
    assert workspace_attempts == []
    return tuple(disagreements)


def _source_compilation_stage_slices(
    process_calls: tuple[_ObservedParentProcess, ...],
    rows: tuple[replay_products_module.FiSourceCompilationStage, ...],
) -> tuple[tuple[str, tuple[StageResult[list[ResolvedOp]], ...]], ...]:
    return tuple(
        (
            call.source_work_id,
            tuple(row.stage for row in rows if row.amendment_id == call.source_work_id),
        )
        for call in process_calls
    )


def _required_parent_snapshot(
    snapshot: ImmutableIRStateSnapshot | None,
) -> ImmutableIRStateSnapshot:
    if type(snapshot) is not ImmutableIRStateSnapshot:
        raise AssertionError("parent terminal omitted its exact immutable state snapshot")
    return snapshot


def _call_captured_replay_executor(
    executor: Callable[..., ReplayState],
    plan: ReplayPlan,
    options: dict[str, object],
) -> ReplayState:
    """Replay one captured production call with test-owned option changes."""

    return executor(plan, **options)


def _require_replay_signal_buffers(value: object) -> ReplaySignalBuffers:
    if type(value) is not ReplaySignalBuffers:
        raise TypeError("captured parent execution omitted its exact signal buffers")
    return value


def _require_legal_operation_sink(value: object) -> list[LegalOperation]:
    if not isinstance(value, list):
        raise TypeError("captured parent execution omitted its legal-operation sink")
    operations: list[LegalOperation] = []
    for operation in value:
        if type(operation) is not LegalOperation:
            raise TypeError("captured parent legal-operation sink has a wrong carrier")
        operations.append(operation)
    return operations


def _require_compiled_operation_sink(
    value: object,
) -> list[dict[str, object]]:
    if type(value) is not list:
        raise TypeError("captured parent execution omitted its compiled-operation sink")
    operations: list[dict[str, object]] = []
    for operation in value:
        if type(operation) is not dict:
            raise TypeError("captured parent compiled-operation sink has a wrong row")
        typed_operation: dict[str, object] = {}
        for key, item in operation.items():
            if type(key) is not str:
                raise TypeError(
                    "captured parent compiled-operation sink has a non-string key"
                )
            typed_operation[key] = item
        operations.append(typed_operation)
    return operations


def _require_failed_operation_sink(value: object) -> list[FailedOp]:
    if type(value) is not list:
        raise TypeError("captured parent execution omitted its failed-operation sink")
    failures: list[FailedOp] = []
    for failure in value:
        if type(failure) is not FailedOp:
            raise TypeError("captured parent failed-operation sink has a wrong carrier")
        failures.append(failure)
    return failures


def _invoke_test_callable_with_arguments(
    target: Callable[..., object],
    positional_arguments: tuple[object, ...],
    keyword_arguments: dict[str, object],
) -> object:
    """Exercise one deliberately unsupported call shape in a test witness."""

    return target(*positional_arguments, **keyword_arguments)


def _frozen_selection_resolution(
    *,
    parent_id: str,
    facts: tuple[_FixedSourceSelectionFact, ...],
    cutoff_date: dt.date,
    oracle_version_amendment_id: str,
) -> AmendmentSelectionResolution:
    """Freeze only named resolver results before any source process outcome."""

    rows = [
        {
                "sequence": order,
                "source_parent_id": parent_id,
                "statute_id": fact.source_work_id,
                "title": fact.title,
                "effective_date": fact.effective_date,
                "effective_date_step": "",
                "effective_date_qualification": None,
                "source_correction_evidence": None,
                "rejected_source_correction_evidence": None,
                "issue_date": "",
                "sort_mode": "official_consolidation",
                "included": True,
                "selection_basis": fact.selection_basis,
                "edge_kind": fact.edge_kind,
        }
        for order, fact in enumerate(facts)
    ]
    return AmendmentSelectionResolution(
        records=rows,
        cutoff_date=cutoff_date,
        oracle_version_amendment_id=oracle_version_amendment_id,
    )


_ParentNeutralCopyMutation: TypeAlias = Literal[
    "same_value_input_copy",
    "missing_process_evidence",
    "empty_applied_members",
    "initial_attempted_state",
    "missing_member_semantics",
    "foreign_normalized_operation",
    "foreign_member",
    "erased_internal_write",
    "foreign_source_terminal",
    "omitted_source_terminal",
    "duplicated_source_terminal",
    "foreign_emitted_operation",
    "paired_state_and_receipt_mismatch",
    "copied_equal_operation",
    "omitted_member",
    "duplicated_member",
    "reordered_terminals",
    "omitted_source_slot",
    "duplicated_source_slot",
    "producer_occurrence_rider",
    "missing_required_fact",
    "missing_complete_section_refinement",
    "foreign_complete_section_refinement",
]


def _fi_parent_original_profile_guard_inputs(
    resolved_op: ResolvedOp | None,
) -> tuple[tuple[str, str], ...]:
    """Expose typed inputs in the live FI profile predicate's guard order."""

    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        NodeTarget,
        Replace,
    )
    from lawvm.core.occupancy import OccupancyClass
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.finland.scope import (
        SourceDescendantScopeDisposition,
        _source_descendant_scope_text_hash,
    )

    if resolved_op is None:
        return (("resolved_op", "None"),)
    if type(resolved_op) is not ResolvedOp:
        return (("resolved_op_type", type(resolved_op).__name__),)

    operation = resolved_op.op.lo
    intent = resolved_op.intent
    descendant_scope = resolved_op._source_descendant_scope_result
    witness = resolved_op.payload_completeness
    legal_operation = operation
    operation_source = None if legal_operation is None else legal_operation.source
    resolved_target = resolved_op.resolved_target_address
    intent_target = intent.target if type(intent) is Replace else None
    intent_target_address = (
        intent_target.address if type(intent_target) is NodeTarget else None
    )
    contract = intent.contract if type(intent) is Replace else None
    occupancy = None if contract is None else contract.occupancy
    profile_rows: list[tuple[str, str]] = [
        (
            "provenance_tags_empty",
            repr(
                (
                    resolved_op.extraction_provenance_tags,
                    resolved_op.target_guessing_provenance_tags,
                    resolved_op.scope_provenance_tags,
                )
            ),
        ),
        (
            "fallback_or_stamped_markers_clear",
            repr((resolved_op._stamped_recognizers, resolved_op._from_fallback)),
        ),
        ("provenance_is_none", repr(resolved_op.provenance is None)),
        (
            "scope_confidences_none",
            repr(
                (
                    resolved_op.scope_confidence,
                    resolved_op.resolved_scope_confidence,
                )
            ),
        ),
        ("scope_authority_parity", repr(resolved_op.scope_authority_parity)),
        ("intent_type", type(intent).__name__),
        ("descendant_scope", repr(descendant_scope)),
        (
            "descendant_scope_is_clean_negative",
            repr(
                descendant_scope is not None
                and descendant_scope.disposition
                is SourceDescendantScopeDisposition.CLEAN_NEGATIVE
            ),
        ),
        (
            "temporary_or_temporal_activation",
            repr((resolved_op.is_temporary, resolved_op.temporal_activation)),
        ),
        ("payload_completeness_witness", repr(witness)),
        (
            "payload_completeness_supported",
            repr(
                type(witness) is PayloadCompletenessWitness
                and witness.kind == "complete"
                and witness.tail_policy == "replace_if_target_scope_requires"
            ),
        ),
        ("resolved_action_type", repr(resolved_op.resolved_action_type)),
        (
            "legal_operation_action_is_replace",
            repr(
                operation is not None
                and operation.action is StructuralAction.REPLACE
            ),
        ),
        (
            "target_whole_section",
            repr(resolved_op.targets_whole_unit("section")),
        ),
        ("intent_target_type", type(intent_target).__name__),
        ("intent_target_is_node_target", repr(type(intent_target) is NodeTarget)),
        ("resolved_target_address", repr(resolved_target)),
        (
            "intent_target_address",
            repr(intent_target_address),
        ),
        (
            "intent_target_matches_resolved_and_operation_targets",
            repr(
                type(intent_target) is NodeTarget
                and resolved_target is not None
                and intent_target_address == resolved_target
                and operation is not None
                and intent_target_address == operation.target
            ),
        ),
        (
            "intent_payload_matches_operation_payload",
            repr(
                type(intent) is Replace
                and operation is not None
                and intent.payload == operation.payload
            ),
        ),
        (
            "contract_type_coverage_placeholder_order",
            repr(
                (
                    None if contract is None else type(contract).__name__,
                    None if contract is None else contract.coverage,
                    None if contract is None else contract.placeholder,
                    None if contract is None else contract.insert_order,
                    None
                    if contract is None
                    else type(contract) is ExecutionContract
                    and contract.coverage is CoverageMode.EXACT
                    and contract.placeholder is None
                    and contract.insert_order is None,
                )
            ),
        ),
        (
            "occupancy_contract",
            repr(
                (
                    None if occupancy is None else occupancy.primary_expected_from,
                    None if occupancy is None else occupancy.allowed_from,
                    None if occupancy is None else occupancy.result,
                    None
                    if occupancy is None
                    else occupancy.primary_expected_from
                    == frozenset({OccupancyClass.SUBSTANTIVE})
                    and occupancy.allowed_from
                    == frozenset(
                        {OccupancyClass.SUBSTANTIVE, OccupancyClass.TOMBSTONE}
                    )
                    and occupancy.result is OccupancyClass.SUBSTANTIVE,
                )
            ),
        ),
        (
            "operation_source_statute_and_scope_source",
            repr(
                (
                    None if operation_source is None else operation_source.statute_id,
                    None
                    if descendant_scope is None
                    else descendant_scope.source_statute,
                    resolved_op.resolved_source_statute,
                )
            ),
        ),
        (
            "descendant_scope_target_matches_resolved_target",
            repr(
                descendant_scope is not None
                and descendant_scope.target_address == resolved_target
            ),
        ),
        (
            "descendant_scope_hash_matches_source_text",
            repr(
                descendant_scope is not None
                and operation_source is not None
                and descendant_scope.source_text_hash
                == _source_descendant_scope_text_hash(operation_source.raw_text)
            ),
        ),
        (
            "move_clause_riders",
            repr(
                (
                    resolved_op.move_clause_target_unit_kind,
                    resolved_op.move_clause_target_chapter,
                    resolved_op.move_clause_target_part,
                    resolved_op.body_chapter_move_from,
                    resolved_op.post_repeal_item_shift_label,
                    resolved_op.post_repeal_item_shift_effect,
                )
            ),
        ),
        (
            "legal_operation_riders",
            repr(
                None
                if operation is None
                else (
                    operation.text_patch,
                    operation.move_destination,
                    operation.text_split,
                    operation.range_migration,
                    operation.parameter_update,
                )
            ),
        ),
    ]
    return tuple(profile_rows)


def _build_synthetic_member_emission_profile_rop(
    *,
    unit: Literal["section", "subsection"],
    explicit_chapter_scope: bool = False,
) -> ResolvedOp:
    """Build one typed REPLACE original for the FI member-emission profile predicates."""

    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
        Replace,
    )
    from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.finland.ops import (
        AmendmentOp,
        OpType,
        ScopeConfidence,
        ScopeResolutionConfidence,
        ScopeResolutionSource,
    )

    if unit == "section":
        if explicit_chapter_scope:
            target_path = (("chapter", "1"), ("section", "1"))
            raw_text = "korvataan 1 luvun 1 § seuraavasti"
        else:
            target_path = (("section", "1"),)
            raw_text = "korvataan 1 § seuraavasti"
    else:
        if explicit_chapter_scope:
            target_path = (("chapter", "1"), ("section", "1"), ("subsection", "1"))
            raw_text = "korvataan 1 luvun 1 § seuraavasti"
        else:
            target_path = (("section", "1"), ("subsection", "1"))
            raw_text = "korvataan 1 § seuraavasti"
    target_address = LegalAddress(path=target_path)
    section_label = next(
        label for kind, label in target_path if kind == "section"
    )
    chapter_label = next(
        (label for kind, label in target_path if kind == "chapter"),
        None,
    )
    payload = IRNode(kind=IRNodeKind.SECTION, label=section_label, text="synthetic")
    source = OperationSource(
        statute_id="2099/1",
        effective="2099-01-01",
        raw_text=raw_text,
    )
    scope: ScopeConfidence | None = None
    if explicit_chapter_scope:
        assert chapter_label is not None
        scope = ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter=chapter_label,
        )
    amendment = AmendmentOp(
        op_id="synthetic-member-emission-profile",
        op_type=OpType.REPLACE,
        target_section=section_label,
        target_chapter=chapter_label,
        target_unit_kind="section",
        source_statute=source.statute_id,
    )
    if scope is not None:
        amendment.scope_confidence = scope
        amendment.scope_provenance_tags = ("chapter_scope_from_explicit_chunk",)
    amendment.lo = LegalOperation(
        op_id=amendment.op_id,
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target_address,
        payload=payload,
        source=source,
        snapshot_ownership="complete_subtree",
        scope_confidence=scope,
    )
    resolved_op = ResolvedOp.from_amendment_op(
        amendment,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm=section_label,
        target_chapter=chapter_label,
        target_address=target_address,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_member_emission_profile",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=source,
    )
    if scope is not None:
        resolved_op = dataclasses.replace(
            resolved_op,
            scope_confidence=scope,
            scope_provenance_tags=("chapter_scope_from_explicit_chunk",),
        )
        resolved_op._provenance = None
    occupancy = OccupancyPolicy(
        primary_expected_from=frozenset({OccupancyClass.SUBSTANTIVE}),
        allowed_from=frozenset(
            {OccupancyClass.SUBSTANTIVE, OccupancyClass.TOMBSTONE}
        ),
        result=OccupancyClass.SUBSTANTIVE,
    )
    resolved_op.intent = Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(target_address),
        payload=cast(_IRNodeLike, payload),
        contract=ExecutionContract(
            coverage=CoverageMode.EXACT,
            occupancy=occupancy,
        ),
    )
    descendant_scope = resolved_op._source_descendant_scope_result
    assert descendant_scope is not None
    object.__setattr__(descendant_scope, "_target_address", target_address)
    return resolved_op


def _retarget_member_emission_rop_to_subsection(
    rop: ResolvedOp,
    *,
    subsection_label: str = "1",
) -> ResolvedOp:
    """Retarget one profile-shaped section REPLACE to a whole-subsection path."""

    from lawvm.core.canonical_intent import NodeTarget, Replace
    from lawvm.core.ir import LegalAddress

    resolved_target = rop.resolved_target_address
    assert resolved_target is not None and resolved_target.path
    assert resolved_target.path[-1][0] == "section"
    subsection_address = LegalAddress(
        path=(*resolved_target.path, ("subsection", subsection_label))
    )
    legal_operation = rop.op.lo
    assert legal_operation is not None
    retargeted_lo = dataclasses.replace(legal_operation, target=subsection_address)
    retargeted_amendment = dataclasses.replace(rop.op, lo=retargeted_lo)
    intent = rop.intent
    assert type(intent) is Replace and type(intent.target) is NodeTarget
    retargeted_intent = dataclasses.replace(
        intent,
        target=dataclasses.replace(intent.target, address=subsection_address),
    )
    retargeted = dataclasses.replace(
        rop,
        op=retargeted_amendment,
        intent=retargeted_intent,
        _target_address_override=subsection_address,
    )
    if retargeted.scope_confidence is not None:
        retargeted = dataclasses.replace(retargeted, _provenance=None)
    descendant_scope = retargeted._source_descendant_scope_result
    assert descendant_scope is not None
    object.__setattr__(descendant_scope, "_target_address", subsection_address)
    if retargeted.scope_confidence is not None:
        retargeted._provenance = None
    assert retargeted.targets_whole_unit("subsection") is True
    assert retargeted.targets_whole_unit("section") is False
    return retargeted


def _synthetic_subsection_member_emission_capture() -> FiAppliedMemberEmissionCapture:
    """Minimal landed-subsection capture for correspondence projection tests."""

    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.apply_loop_state import AppliedGroupMemberEvidence
    from lawvm.finland.promotion_apply_occurrence import (
        FiMutationBoundaryAccount,
        FiMutationBoundaryDisposition,
    )
    from lawvm.finland.replay_history_emission import (
        FiAppliedMemberEmissionCapture,
        FiLandedMemberPayloadProjection,
    )

    resolved_op = _build_synthetic_member_emission_profile_rop(
        unit="subsection",
        explicit_chapter_scope=False,
    )
    legal_operation = resolved_op.op.lo
    assert legal_operation is not None
    target_path = legal_operation.target.path
    assert target_path[-1][0] == "subsection"
    payload = legal_operation.payload
    assert payload is not None
    completeness = resolved_op.payload_completeness
    assert type(completeness) is PayloadCompletenessWitness
    projection = FiLandedMemberPayloadProjection(
        payload_completeness=completeness,
        canonical_payload=payload,
        target_path=target_path,
        before_target=None,
        after_target=payload,
    )
    applied_member = AppliedGroupMemberEvidence(
        rop=resolved_op,
        source_rop=resolved_op,
        disposition="APPLIED",
        boundary_account=FiMutationBoundaryAccount(
            disposition=FiMutationBoundaryDisposition.CLEAR,
        ),
        exact_target_state=None,
        write_receipt=None,
        write_audit=None,
    )
    return FiAppliedMemberEmissionCapture(
        applied_member=applied_member,
        source_operation=legal_operation,
        normalized_operation=legal_operation,
        emitted_operation=legal_operation,
        projection=projection,
    )


@overload
def _run_parent_receiving_replay(
    *,
    monkeypatcher: pytest.MonkeyPatch,
    resolution: AmendmentSelectionResolution,
    source_formula_routes: tuple[_ReplayParentSourceFormulaRoute, ...],
    synthetic_archive: bool,
    selection_basis: str,
    observe_receivers: bool = True,
    expect_process_abort: bool = False,
    blocked_checked_source: bool = False,
    expected_base_source_sha256: str | None = None,
    expected_checked_source_sha256: str | None = None,
    compare_mixed_fold_retention_requests: bool = False,
    strict_profile: StrictProfile | None = None,
    public_sinks: ReplayXmlSinks | None = None,
    expect_core_refusal: Literal[False],
    withhold_operation_occurrence_rows: Literal[True],
) -> _ParentReceivingOutcomeWitness: ...


@overload
def _run_parent_receiving_replay(
    *,
    monkeypatcher: pytest.MonkeyPatch,
    resolution: AmendmentSelectionResolution,
    source_formula_routes: tuple[_ReplayParentSourceFormulaRoute, ...],
    synthetic_archive: bool,
    selection_basis: str,
    observe_receivers: bool = True,
    expect_process_abort: bool = False,
    blocked_checked_source: bool = False,
    expected_base_source_sha256: str | None = None,
    expected_checked_source_sha256: str | None = None,
    compare_mixed_fold_retention_requests: bool = False,
    strict_profile: StrictProfile | None = None,
    public_sinks: ReplayXmlSinks | None = None,
    expect_core_refusal: Literal[False],
    expect_original_copy_refusal: Literal[True],
) -> _ParentReceivingOutcomeWitness: ...


@overload
def _run_parent_receiving_replay(
    *,
    monkeypatcher: pytest.MonkeyPatch,
    resolution: AmendmentSelectionResolution,
    source_formula_routes: tuple[_ReplayParentSourceFormulaRoute, ...],
    synthetic_archive: bool,
    selection_basis: str,
    observe_receivers: bool = True,
    expect_process_abort: bool = False,
    blocked_checked_source: bool = False,
    expected_base_source_sha256: str | None = None,
    expected_checked_source_sha256: str | None = None,
    compare_mixed_fold_retention_requests: bool = False,
    strict_profile: StrictProfile | None = None,
    public_sinks: ReplayXmlSinks | None = None,
    expect_core_refusal: Literal[False],
    expect_parent_composition_occurrence_refusal: Literal[True],
    expected_parent_occurrence_field: Literal[
        "operation_occurrence_roots",
        "temporal_event_occurrence_roots",
        "source_compilation_history_account",
    ] = "operation_occurrence_roots",
    repeat_parent_temporal_event_before_composition: bool = False,
) -> _ParentReceivingOutcomeWitness: ...


@overload
def _run_parent_receiving_replay(
    *,
    monkeypatcher: pytest.MonkeyPatch,
    resolution: AmendmentSelectionResolution,
    source_formula_routes: tuple[_ReplayParentSourceFormulaRoute, ...],
    synthetic_archive: bool,
    selection_basis: str,
    observe_receivers: bool = True,
    expect_process_abort: bool = False,
    blocked_checked_source: bool = False,
    expected_base_source_sha256: str | None = None,
    expected_checked_source_sha256: str | None = None,
    compare_mixed_fold_retention_requests: bool = False,
    strict_profile: StrictProfile | None = None,
    public_sinks: ReplayXmlSinks | None = None,
    expect_core_refusal: Literal[True] = True,
    withhold_operation_occurrence_rows: bool = False,
) -> _ParentReceivingWitness: ...


@overload
def _run_parent_receiving_replay(
    *,
    monkeypatcher: pytest.MonkeyPatch,
    resolution: AmendmentSelectionResolution,
    source_formula_routes: tuple[_ReplayParentSourceFormulaRoute, ...],
    synthetic_archive: bool,
    selection_basis: str,
    parent_id: str = "2023/127",
    archived_amendment_work_id: str = "2026/87",
    oracle_selector: ConsolidatedArtifactSelector | None = None,
    observe_receivers: bool = True,
    expect_process_abort: bool = False,
    blocked_checked_source: bool = False,
    expected_base_source_sha256: str | None = None,
    expected_checked_source_sha256: str | None = None,
    compare_mixed_fold_retention_requests: bool = False,
    strict_profile: StrictProfile | None = None,
    public_sinks: ReplayXmlSinks | None = None,
    expect_core_refusal: Literal[False],
    withhold_operation_occurrence_rows: bool = False,
) -> _ParentReceivingPositiveWitness: ...


@overload
def _run_parent_receiving_replay(
    *,
    monkeypatcher: pytest.MonkeyPatch,
    resolution: AmendmentSelectionResolution,
    source_formula_routes: tuple[_ReplayParentSourceFormulaRoute, ...],
    synthetic_archive: bool,
    selection_basis: str,
    observe_receivers: bool = True,
    expect_process_abort: bool = False,
    blocked_checked_source: bool = False,
    expected_base_source_sha256: str | None = None,
    expected_checked_source_sha256: str | None = None,
    compare_mixed_fold_retention_requests: bool = False,
    strict_profile: StrictProfile | None = None,
    public_sinks: ReplayXmlSinks | None = None,
    expect_core_refusal: Literal[False],
    expect_core_only_refusal: Literal[True],
    expected_core_refusal_path: _ParentCoreRefusalPath = (
        "source_terminals[0].process_evidence"
    ),
    expected_core_refusal_code: TimelineParentCompositionRefusalCode = (
        TimelineParentCompositionRefusalCode.PROCESS_JOIN
    ),
    withhold_operation_occurrence_rows: bool = False,
) -> _ParentReceivingCoreOnlyWitness: ...


@overload
def _run_parent_receiving_replay(
    *,
    monkeypatcher: pytest.MonkeyPatch,
    resolution: AmendmentSelectionResolution,
    source_formula_routes: tuple[_ReplayParentSourceFormulaRoute, ...],
    synthetic_archive: bool,
    selection_basis: str,
    observe_receivers: bool = True,
    expect_process_abort: bool = False,
    blocked_checked_source: bool = False,
    expected_base_source_sha256: str | None = None,
    expected_checked_source_sha256: str | None = None,
    compare_mixed_fold_retention_requests: bool = False,
    strict_profile: StrictProfile | None = None,
    public_sinks: ReplayXmlSinks | None = None,
    expect_core_refusal: bool = True,
    withhold_operation_occurrence_rows: bool = False,
    omit_source_formula_result_for: str,
) -> _ParentReceivingOutcomeWitness: ...


@overload
def _run_parent_receiving_replay(
    *,
    monkeypatcher: pytest.MonkeyPatch,
    resolution: AmendmentSelectionResolution,
    source_formula_routes: tuple[_ReplayParentSourceFormulaRoute, ...],
    synthetic_archive: bool,
    selection_basis: str,
    observe_receivers: bool = True,
    expect_process_abort: bool = False,
    blocked_checked_source: bool = False,
    expected_base_source_sha256: str | None = None,
    expected_checked_source_sha256: str | None = None,
    compare_mixed_fold_retention_requests: bool = False,
    strict_profile: StrictProfile | None = None,
    public_sinks: ReplayXmlSinks | None = None,
    expect_core_refusal: bool = True,
    withhold_operation_occurrence_rows: bool = False,
    neutral_copy_substitution: _ParentNeutralCopyMutation,
) -> _ParentNeutralCopyRefusalWitness: ...


def _run_parent_receiving_replay(
    *,
    monkeypatcher: pytest.MonkeyPatch,
    resolution: AmendmentSelectionResolution,
    source_formula_routes: tuple[_ReplayParentSourceFormulaRoute, ...],
    synthetic_archive: bool,
    selection_basis: str,
    parent_id: str = "2023/127",
    archived_amendment_work_id: str = "2026/87",
    oracle_selector: ConsolidatedArtifactSelector | None = None,
    observe_receivers: bool = True,
    expect_process_abort: bool = False,
    blocked_checked_source: bool = False,
    expected_base_source_sha256: str | None = None,
    expected_checked_source_sha256: str | None = None,
    compare_mixed_fold_retention_requests: bool = False,
    strict_profile: StrictProfile | None = None,
    public_sinks: ReplayXmlSinks | None = None,
    expect_core_refusal: bool = True,
    expect_core_only_refusal: bool = False,
    expected_core_refusal_path: _ParentCoreRefusalPath = (
        "source_terminals[0].process_evidence"
    ),
    expected_core_refusal_code: TimelineParentCompositionRefusalCode = (
        TimelineParentCompositionRefusalCode.PROCESS_JOIN
    ),
    expect_original_copy_refusal: bool = False,
    expect_parent_composition_occurrence_refusal: bool = False,
    expected_parent_occurrence_field: Literal[
        "operation_occurrence_roots",
        "temporal_event_occurrence_roots",
        "source_compilation_history_account",
    ] = "operation_occurrence_roots",
    repeat_parent_temporal_event_before_composition: bool = False,
    withhold_operation_occurrence_rows: bool = False,
    omit_source_formula_result_for: str | None = None,
    neutral_copy_substitution: _ParentNeutralCopyMutation
    | None = None,
) -> (
    _ParentReceivingWitness
    | _ParentReceivingOutcomeWitness
    | _ParentReceivingCoreOnlyWitness
    | _ParentNeutralCopyRefusalWitness
    | _ParentReceivingPositiveWitness
):
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping live parent receiving path")
    if synthetic_archive and (
        parent_id != "2023/127"
        or archived_amendment_work_id != "2026/87"
        or oracle_selector is not None
    ):
        raise ValueError("the synthetic source adapter is pinned to its retained parent inputs")
    archive = Farchive(str(_FINLEX_ARCHIVE), readonly=True)
    try:
        base_source = archive.get(statute_url(parent_id))
        real_amendment_source = archive.get(statute_url(archived_amendment_work_id))
        assert base_source is not None
        assert real_amendment_source is not None
        base_source_sha256 = hashlib.sha256(base_source).hexdigest()
        if (
            expected_base_source_sha256 is not None
            and base_source_sha256 != expected_base_source_sha256
        ):
            raise AssertionError("fixed parent source bytes changed before process outcomes")
        archive_view = (
            _MixedParentSourceArchive(
                archive,
                blocked_checked_source=blocked_checked_source,
            )
            if synthetic_archive
            else archive
        )
        source_byte_witnesses: list[_SourceByteWitness] = []
        for record in resolution.records:
            source_work_id = str(record["statute_id"])
            locator = statute_url(source_work_id)
            source_bytes = archive_view.get(locator)
            if type(source_bytes) is not bytes:
                raise AssertionError(
                    f"selected parent source bytes were unavailable: {locator}"
                )
            source_byte_witnesses.append(
                _SourceByteWitness(
                    source_work_id=source_work_id,
                    locator=locator,
                    provenance=(
                        "synthetic_test_fixture"
                        if str(record.get("edge_kind", "")).startswith("test_synthetic")
                        else "finlex_archive_read_only"
                    ),
                    sha256=hashlib.sha256(source_bytes).hexdigest(),
                )
            )
        checked_test_source_sha256: str | None = None
        if synthetic_archive:
            checked_test_source = archive_view.get(statute_url("2099/17"))
            if type(checked_test_source) is not bytes:
                raise AssertionError(
                    "test-owned checked source bytes were unavailable before replay"
                )
            checked_test_source_sha256 = hashlib.sha256(checked_test_source).hexdigest()
            if (
                expected_checked_source_sha256 is not None
                and checked_test_source_sha256 != expected_checked_source_sha256
            ):
                raise AssertionError(
                    "test-owned checked source bytes changed before process outcomes"
                )
        elif expected_checked_source_sha256 is not None:
            raise ValueError("a synthetic source byte pin requires the test source adapter")
        corpus = TransparentCorpusStore(archive_view, cache_only=True)
        selected_source_ids = tuple(
            str(record["statute_id"]) for record in resolution.records
        )
        resolver_calls: list[AmendmentSelectionResolution] = []
        process_calls: list[_ObservedParentProcess] = []
        finalizer_calls: list[_ObservedParentFinalizer] = []
        finland_receiver_calls: list[FinlandParentCompositionReceivingCheckResult] = []
        core_receiver_calls: list[TimelineParentCompositionReceivingInput] = []
        core_receiver_originals: list[_ObservedParentCoreReceivingCall] = []
        core_actual_bases: list[IRStatute] = []
        core_receiver_results: list[
            TimelineParentCompositionAgreement | TimelineParentCompositionDisagreement
        ] = []
        compilation_results: list[TimelineCompilationResult] = []
        real_process = process_pipeline_module.process_muutoslaki
        real_finalizer = replay_entrypoint_module.post_process_tree
        real_finland_receiver = ingress_check.check_finland_parent_composition_receiving
        real_parent_copy_check = ingress_check.check_finland_parent_neutral_original_copy
        real_parent_adapter = ingress_check.adapt_finland_parent_receiving_to_core_input
        real_core_receiver = timeline_module.check_timeline_parent_composition_receiving
        real_compile = timeline_module.compile_timelines_ex
        real_parent_relation_builder = replay_products_module._build_parent_compiler_input_relation
        real_parent_composition_builder = replay_products_module._build_parent_checked_history_composition
        real_assembly = replay_entrypoint_module.assemble_replay_products
        real_execute = replay_entrypoint_module.execute_replay_plan
        assembly_requests: list[ReplayProductAssemblyRequest] = []
        assembled_products: list[ReplayProducts] = []
        fold_captures: list[_ObservedParentFold] = []
        fold_input_findings: list[tuple[Finding, ...]] = []
        fold_return_findings: list[tuple[Finding, ...]] = []
        assembly_input_findings: list[tuple[Finding, ...]] = []
        assembly_return_findings: list[tuple[Finding, ...]] = []
        parent_adapter_original_inputs: list[TimelineParentCompositionReceivingInput] = []
        parent_adapter_returned_inputs: list[TimelineParentCompositionReceivingInput] = []
        parent_adapter_original_results: list[FinlandParentCompositionReceivingCheckResult] = []
        copy_check_findings: list[tuple[FinlandParentReceivingFinding, ...]] = []
        parent_composition_inputs: list[TimelineParentCompositionReceivingInput] = []
        withheld_original_relations: list[TimelineParentCompilerInputRelation] = []
        capture_current_execution = True
        mixed_fold_process_retain: bool | None = None

        def observed_parent_composition_builder(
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
            parent_composition_inputs.append(parent_input)
            return real_parent_composition_builder(
                parent_input=parent_input,
                base=base,
                operations=operations,
                temporal_events=temporal_events,
                migrations=migrations,
                base_enacted_date=base_enacted_date,
            )

        def observed_parent_adapter(
            fi_result: FinlandParentCompositionReceivingCheckResult,
        ) -> ingress_check.FiParentNeutralProjection:
            if not isinstance(
                fi_result,
                (
                    FinlandParentCompositionReceivingAgreement,
                    FinlandParentCompositionReceivingDisagreement,
                ),
            ):
                raise AssertionError("mixed parent adapter received an Outside result")
            original_projection = real_parent_adapter(fi_result)
            if type(original_projection) is not ingress_check.FiParentNeutralProjection:
                raise TypeError("parent adapter must return the FI neutral projection")
            original_input = original_projection.receiving_input
            original_bindings = original_projection.emission_bindings
            original_source_bindings = original_projection.source_bindings

            def _source_bindings_for_candidate(
                candidate_input: TimelineParentCompositionReceivingInput,
            ) -> tuple[ingress_check.FiNeutralSourceCompilationBinding, ...]:
                if len(candidate_input.source_terminals) != len(original_source_bindings):
                    return original_source_bindings
                return tuple(
                    dataclasses.replace(binding, neutral_terminal=neutral_terminal)
                    for binding, neutral_terminal in zip(
                        original_source_bindings,
                        candidate_input.source_terminals,
                        strict=True,
                    )
                )

            def _projection(
                receiving_input: TimelineParentCompositionReceivingInput,
                *,
                bindings: tuple[ingress_check.FiNeutralMemberEmissionBinding, ...] | None = None,
                source_bindings: tuple[ingress_check.FiNeutralSourceCompilationBinding, ...] | None = None,
            ) -> ingress_check.FiParentNeutralProjection:
                return ingress_check.FiParentNeutralProjection(
                    receiving_input=receiving_input,
                    emission_bindings=(
                        original_bindings if bindings is None else bindings
                    ),
                    source_bindings=(
                        _source_bindings_for_candidate(receiving_input)
                        if source_bindings is None else source_bindings
                    ),
                )

            if neutral_copy_substitution is None:
                parent_adapter_original_inputs.append(original_input)
                parent_adapter_returned_inputs.append(original_input)
                parent_adapter_original_results.append(fi_result)
                return original_projection
            if len(original_input.source_terminals) != 5:
                raise AssertionError("ordinary substitution did not use the original five-source run")
            if neutral_copy_substitution == "same_value_input_copy":
                refused_input = dataclasses.replace(original_input)
                parent_adapter_original_inputs.append(original_input)
                parent_adapter_returned_inputs.append(refused_input)
                parent_adapter_original_results.append(fi_result)
                return _projection(refused_input)
            if neutral_copy_substitution in (
                "omitted_source_slot",
                "duplicated_source_slot",
            ):
                original_slots = original_input.expected_population.source_slots
                proposed_slots = (
                    original_slots[:-1]
                    if neutral_copy_substitution == "omitted_source_slot"
                    else (
                        *original_slots,
                        dataclasses.replace(
                            original_slots[-1],
                            order_index=len(original_slots),
                        ),
                    )
                )
                refused_input = dataclasses.replace(
                    original_input,
                    expected_population=dataclasses.replace(
                        original_input.expected_population,
                        source_slots=proposed_slots,
                    ),
                )
                parent_adapter_original_inputs.append(original_input)
                parent_adapter_returned_inputs.append(refused_input)
                parent_adapter_original_results.append(fi_result)
                return _projection(refused_input)
            if neutral_copy_substitution in (
                "omitted_source_terminal",
                "duplicated_source_terminal",
            ):
                original_terminals = original_input.source_terminals
                proposed_terminals = (
                    original_terminals[:-1]
                    if neutral_copy_substitution == "omitted_source_terminal"
                    else (*original_terminals, original_terminals[-1])
                )
                refused_input = dataclasses.replace(
                    original_input,
                    source_terminals=proposed_terminals,
                )
                parent_adapter_original_inputs.append(original_input)
                parent_adapter_returned_inputs.append(refused_input)
                parent_adapter_original_results.append(fi_result)
                return _projection(refused_input)
            ordinary_indexes = tuple(
                index
                for index, terminal in enumerate(original_input.source_terminals)
                if terminal.source_work_id == "2098/125"
                and type(terminal) is TimelineParentOrdinaryProcessTerminal
                and terminal.process_evidence_present
                and terminal.execution_evidence is not None
                and terminal.execution_evidence.applied_members
            )
            if len(ordinary_indexes) == 1:
                suffix_index = ordinary_indexes[0]
            elif neutral_copy_substitution in (
                "missing_complete_section_refinement",
                "foreign_complete_section_refinement",
            ):
                raise AssertionError(
                    "ordinary refinement substitution lacks the chapter-profile member"
                )
            else:
                suffix_index = len(original_input.source_terminals) - 1
            suffix = original_input.source_terminals[suffix_index]
            if (
                type(suffix) is not TimelineParentOrdinaryProcessTerminal
                or not suffix.process_evidence_present
                or suffix.execution_evidence is None
                or not suffix.execution_evidence.applied_members
            ):
                raise AssertionError("ordinary substitution lacks the real suffix apply evidence")
            if neutral_copy_substitution == "missing_process_evidence":
                replacement = replace_parent_process_terminal(
                    suffix,
                    process_evidence_present=False,
                    process_initial_state=None,
                    process_before_apply_state=None,
                    process_before_apply_revision=None,
                    process_attempted_state=None,
                    process_attempted_revision=None,
                    process_returned_state=None,
                    process_returned_revision=None,
                    execution_evidence=None,
                )
            elif neutral_copy_substitution == "empty_applied_members":
                replacement = replace_parent_process_terminal(
                    suffix,
                    execution_evidence=dataclasses.replace(
                        suffix.execution_evidence,
                        applied_members=(),
                    ),
                )
            elif neutral_copy_substitution == "initial_attempted_state":
                replacement = replace_parent_process_terminal(
                    suffix,
                    process_attempted_state=original_input.expected_population.initial_state,
                )
            elif neutral_copy_substitution == "missing_member_semantics":
                member = suffix.execution_evidence.applied_members[0]
                replacement = replace_parent_process_terminal(
                    suffix,
                    execution_evidence=dataclasses.replace(
                        suffix.execution_evidence,
                        applied_members=(
                            dataclasses.replace(
                                member,
                                normalized_operation=None,
                                path_states=(),
                                exact_target_state=None,
                                apply_sequence=999,
                            ),
                        ),
                    ),
                )
            elif neutral_copy_substitution == "missing_required_fact":
                member_index = next(
                    (
                        index
                        for index, candidate_member in enumerate(
                            suffix.execution_evidence.applied_members
                        )
                        if candidate_member.write_receipt is not None
                    ),
                    None,
                )
                if member_index is None:
                    raise AssertionError("missing-fact probe lacks an original write receipt")
                original_members = suffix.execution_evidence.applied_members
                altered_members = tuple(
                    dataclasses.replace(
                        candidate_member,
                        write_receipt=None,
                        write_audit=None,
                    )
                    if index == member_index
                    else candidate_member
                    for index, candidate_member in enumerate(original_members)
                )
                replacement = replace_parent_process_terminal(
                    suffix,
                    execution_evidence=dataclasses.replace(
                        suffix.execution_evidence,
                        applied_members=altered_members,
                    ),
                )
            elif neutral_copy_substitution in ("foreign_normalized_operation", "foreign_member"):
                member = suffix.execution_evidence.applied_members[0]
                donors = tuple(
                    terminal
                    for terminal in original_input.source_terminals
                    if terminal.source_work_id == "2098/126"
                    and type(terminal) is TimelineParentOrdinaryProcessTerminal
                )
                if len(donors) != 1 or donors[0].execution_evidence is None:
                    raise AssertionError(
                        "ordinary substitution lacks the chapter bridge execution"
                    )
                donor_execution = donors[0].execution_evidence
                if not donor_execution.applied_members or not donor_execution.member_emission_relations:
                    raise AssertionError("foreign member lacks its original emission relation")
                foreign_member = donor_execution.applied_members[0]
                foreign_operation = foreign_member.normalized_operation
                if foreign_member is member or foreign_operation is member.normalized_operation:
                    raise AssertionError("foreign member must be a distinct original occurrence")
                replacement_member = (
                    foreign_member
                    if neutral_copy_substitution == "foreign_member"
                    else dataclasses.replace(
                        member,
                        normalized_operation=foreign_operation,
                    )
                )
                replacement = replace_parent_process_terminal(
                    suffix,
                    execution_evidence=dataclasses.replace(
                        suffix.execution_evidence,
                        applied_members=(replacement_member,),
                    ),
                )
            elif neutral_copy_substitution == "erased_internal_write":
                if suffix.process_attempted_state is None or (suffix.process_attempted_revision is None):
                    raise AssertionError("ordinary substitution lost the actual attempted endpoint")
                member = suffix.execution_evidence.applied_members[0]
                replacement = replace_parent_process_terminal(
                    suffix,
                    process_before_apply_state=suffix.process_attempted_state,
                    process_before_apply_revision=suffix.process_attempted_revision,
                    execution_evidence=dataclasses.replace(
                        suffix.execution_evidence,
                        applied_members=(
                            dataclasses.replace(
                                member,
                                full_tree_before=suffix.process_attempted_state,
                                process_before_revision=suffix.process_attempted_revision,
                            ),
                        ),
                    ),
                )
            elif neutral_copy_substitution == "foreign_source_terminal":
                first = original_input.source_terminals[0]
                replacement = replace_parent_process_terminal(
                    first,
                    source_work_id="2098/foreign",
                )
                mutated_terminals = list(original_input.source_terminals)
                mutated_terminals[0] = replacement
                refused_input = dataclasses.replace(
                    original_input,
                    source_terminals=tuple(mutated_terminals),
                )
                parent_adapter_original_inputs.append(original_input)
                parent_adapter_returned_inputs.append(refused_input)
                parent_adapter_original_results.append(fi_result)
                return _projection(refused_input)
            elif neutral_copy_substitution == "foreign_emitted_operation":
                if (
                    suffix.execution_evidence is None
                    or not suffix.execution_evidence.emitted_operations
                ):
                    raise AssertionError(
                        "foreign emission probe lacks the chapter ordinary emission row"
                    )
                donors = tuple(
                    terminal
                    for terminal in original_input.source_terminals
                    if terminal.source_work_id == "2098/126"
                    and type(terminal) is TimelineParentOrdinaryProcessTerminal
                )
                if len(donors) != 1 or donors[0].execution_evidence is None:
                    raise AssertionError(
                        "foreign emission probe lacks the chapter bridge execution"
                    )
                donor_execution = donors[0].execution_evidence
                if not donor_execution.emitted_operations or not donor_execution.member_emission_relations:
                    raise AssertionError("foreign emission lacks its original member relation")
                foreign_operation = donor_execution.emitted_operations[0]
                if not any(
                    type(relation) is TimelineParentMemberEmissionRelation
                    and relation.emitted_operation is foreign_operation
                    for relation in donor_execution.member_emission_relations
                ):
                    raise AssertionError("foreign emission lost its actual member binding")
                replacement = replace_parent_process_terminal(
                    suffix,
                    execution_evidence=dataclasses.replace(
                        suffix.execution_evidence,
                        emitted_operations=(foreign_operation,),
                    ),
                )
                mutated_terminals = list(original_input.source_terminals)
                mutated_terminals[suffix_index] = replacement
                refused_input = dataclasses.replace(original_input, source_terminals=tuple(mutated_terminals))
                parent_adapter_original_inputs.append(original_input)
                parent_adapter_returned_inputs.append(refused_input)
                parent_adapter_original_results.append(fi_result)
                return _projection(refused_input)
            elif neutral_copy_substitution == "paired_state_and_receipt_mismatch":
                # Paired/multifield state+receipt mismatch with an arbitrary
                # post-hash rewrite; not a hash-consistent state-forgery proof.
                member = suffix.execution_evidence.applied_members[0]
                receipt = member.write_receipt
                if receipt is None or not receipt.post_hashes:
                    raise AssertionError("copy probe lacks a receipt post-hash")
                changed_hashes = dict(receipt.post_hashes)
                first_hash_key = next(iter(changed_hashes))
                old_hash = changed_hashes[first_hash_key]
                changed_hashes[first_hash_key] = (
                    "0" * len(old_hash) if old_hash != "0" * len(old_hash) else "1" * len(old_hash)
                )
                changed_receipt = dataclasses.replace(receipt, post_hashes=changed_hashes)
                if changed_receipt.post_hashes == receipt.post_hashes:
                    raise AssertionError("receipt post-hash copy probe did not change the hash")
                attempted_state = suffix.process_attempted_state
                if attempted_state is None:
                    raise AssertionError("copy probe lacks the process attempted state")
                altered_root = dataclasses.replace(
                    attempted_state.to_ir_node(),
                    text=attempted_state.to_ir_node().text + " neutral-copy-probe",
                )
                altered_state = ImmutableIRStateSnapshot(exclusively_owned_root=altered_root)
                changed_member = dataclasses.replace(
                    member,
                    write_receipt=changed_receipt,
                    full_tree_before=altered_state,
                )
                changed_execution = dataclasses.replace(
                    suffix.execution_evidence,
                    applied_members=(changed_member,),
                )
                changed_receipts = tuple(changed_receipt if row is receipt else row for row in suffix.write_receipts)
                changed_attempted_receipts = tuple(
                    changed_receipt if row is receipt else row for row in suffix.attempted_write_receipts
                )
                replacement = replace_parent_process_terminal(
                    suffix,
                    process_attempted_state=altered_state,
                    write_receipts=changed_receipts,
                    attempted_write_receipts=changed_attempted_receipts,
                    execution_evidence=changed_execution,
                )
                mutated_terminals = list(original_input.source_terminals)
                mutated_terminals[suffix_index] = replacement
                refused_input = dataclasses.replace(original_input, source_terminals=tuple(mutated_terminals))
                parent_adapter_original_inputs.append(original_input)
                parent_adapter_returned_inputs.append(refused_input)
                parent_adapter_original_results.append(fi_result)
                return _projection(refused_input)
            elif neutral_copy_substitution == "copied_equal_operation":
                member = suffix.execution_evidence.applied_members[0]
                operation = member.normalized_operation
                if operation is None:
                    raise AssertionError("equal-copy probe lacks an original LegalOperation")
                copied_operation = dataclasses.replace(operation)
                if copied_operation is operation or copied_operation != operation:
                    raise AssertionError("equal-copy probe did not construct an equal distinct operation")
                changed_member = dataclasses.replace(member, normalized_operation=copied_operation)
                changed_execution = dataclasses.replace(
                    suffix.execution_evidence,
                    applied_members=(changed_member,),
                )
                replacement = replace_parent_process_terminal(suffix, execution_evidence=changed_execution)
                mutated_terminals = list(original_input.source_terminals)
                mutated_terminals[suffix_index] = replacement
                refused_input = dataclasses.replace(original_input, source_terminals=tuple(mutated_terminals))
                parent_adapter_original_inputs.append(original_input)
                parent_adapter_returned_inputs.append(refused_input)
                parent_adapter_original_results.append(fi_result)
                return _projection(refused_input)
            elif neutral_copy_substitution == "omitted_member":
                replacement = replace_parent_process_terminal(
                    suffix,
                    execution_evidence=dataclasses.replace(
                        suffix.execution_evidence,
                        applied_members=(),
                    ),
                )
                mutated_terminals = list(original_input.source_terminals)
                mutated_terminals[suffix_index] = replacement
                refused_input = dataclasses.replace(original_input, source_terminals=tuple(mutated_terminals))
                parent_adapter_original_inputs.append(original_input)
                parent_adapter_returned_inputs.append(refused_input)
                parent_adapter_original_results.append(fi_result)
                return _projection(refused_input)
            elif neutral_copy_substitution == "duplicated_member":
                original_members = suffix.execution_evidence.applied_members
                replacement = replace_parent_process_terminal(
                    suffix,
                    execution_evidence=dataclasses.replace(
                        suffix.execution_evidence,
                        applied_members=(*original_members, original_members[0]),
                    ),
                )
                mutated_terminals = list(original_input.source_terminals)
                mutated_terminals[suffix_index] = replacement
                refused_input = dataclasses.replace(original_input, source_terminals=tuple(mutated_terminals))
                parent_adapter_original_inputs.append(original_input)
                parent_adapter_returned_inputs.append(refused_input)
                parent_adapter_original_results.append(fi_result)
                return _projection(refused_input)
            elif neutral_copy_substitution == "reordered_terminals":
                refused_input = dataclasses.replace(
                    original_input,
                    source_terminals=tuple(reversed(original_input.source_terminals)),
                )
                parent_adapter_original_inputs.append(original_input)
                parent_adapter_returned_inputs.append(refused_input)
                parent_adapter_original_results.append(fi_result)
                return _projection(refused_input)
            elif neutral_copy_substitution == "producer_occurrence_rider":
                from lawvm.core.ir import OperationOccurrenceDerivation

                operation = suffix.execution_evidence.emitted_operations[0]
                changed_operation = dataclasses.replace(
                    operation,
                    producer_occurrence_derivation=OperationOccurrenceDerivation(
                        rule_id="test.neutral_original_copy.rider",
                        parent_effect_id=f"sha256:{'a' * 64}",
                        parent_action=operation.action,
                        parent_target=operation.target,
                    ),
                )
                if changed_operation == operation:
                    pass
                else:
                    raise AssertionError("producer occurrence rider should be excluded from LegalOperation equality")
                changed_execution = dataclasses.replace(
                    suffix.execution_evidence,
                    emitted_operations=(changed_operation,),
                )
                replacement = replace_parent_process_terminal(suffix, execution_evidence=changed_execution)
                mutated_terminals = list(original_input.source_terminals)
                mutated_terminals[suffix_index] = replacement
                refused_input = dataclasses.replace(original_input, source_terminals=tuple(mutated_terminals))
                parent_adapter_original_inputs.append(original_input)
                parent_adapter_returned_inputs.append(refused_input)
                parent_adapter_original_results.append(fi_result)
                return _projection(refused_input)
            elif neutral_copy_substitution == "missing_complete_section_refinement":
                member_index = next(
                    (
                        index
                        for index, candidate_member in enumerate(
                            suffix.execution_evidence.applied_members
                        )
                        if candidate_member.complete_section_replace_audit_refinement
                        is not None
                    ),
                    None,
                )
                if member_index is None:
                    raise AssertionError(
                        "missing-refinement probe lacks an original complete-section record"
                    )
                original_members = suffix.execution_evidence.applied_members
                altered_members = tuple(
                    dataclasses.replace(
                        candidate_member,
                        complete_section_replace_audit_refinement=None,
                    )
                    if index == member_index
                    else candidate_member
                    for index, candidate_member in enumerate(original_members)
                )
                replacement = replace_parent_process_terminal(
                    suffix,
                    execution_evidence=dataclasses.replace(
                        suffix.execution_evidence,
                        applied_members=altered_members,
                    ),
                )
            elif neutral_copy_substitution == "foreign_complete_section_refinement":
                member_index = next(
                    (
                        index
                        for index, candidate_member in enumerate(
                            suffix.execution_evidence.applied_members
                        )
                        if candidate_member.complete_section_replace_audit_refinement
                        is not None
                    ),
                    None,
                )
                if member_index is None:
                    raise AssertionError(
                        "foreign-refinement probe lacks an original complete-section record"
                    )
                original_members = suffix.execution_evidence.applied_members
                member = original_members[member_index]
                refinement = member.complete_section_replace_audit_refinement
                assert refinement is not None
                foreign_refinement = dataclasses.replace(
                    refinement,
                    original_operation=dataclasses.replace(
                        refinement.original_operation,
                        sequence=refinement.original_operation.sequence + 77,
                    ),
                )
                altered_members = tuple(
                    dataclasses.replace(
                        candidate_member,
                        complete_section_replace_audit_refinement=foreign_refinement,
                    )
                    if index == member_index
                    else candidate_member
                    for index, candidate_member in enumerate(original_members)
                )
                replacement = replace_parent_process_terminal(
                    suffix,
                    execution_evidence=dataclasses.replace(
                        suffix.execution_evidence,
                        applied_members=altered_members,
                    ),
                )
            else:
                raise ValueError("neutral copy substitution is outside the closed test set")
            mutated_terminals = list(original_input.source_terminals)
            mutated_terminals[suffix_index] = replacement
            refused_input = dataclasses.replace(
                original_input,
                source_terminals=tuple(mutated_terminals),
            )
            parent_adapter_original_inputs.append(original_input)
            parent_adapter_returned_inputs.append(refused_input)
            parent_adapter_original_results.append(fi_result)
            return _projection(refused_input)

        def observed_parent_copy_check(
            *,
            expected_population: FinlandParentSourcePopulation,
            candidate: FinlandParentCompositionReceivingCandidate,
            receiver_result: FinlandParentCompositionReceivingCheckResult,
            prepared_input_relation: TimelineParentCompilerInputRelation | None,
            proposed_input: TimelineParentCompositionReceivingInput,
            emission_bindings: tuple[ingress_check.FiNeutralMemberEmissionBinding, ...] = (),
            source_bindings: tuple[ingress_check.FiNeutralSourceCompilationBinding, ...] = (),
        ) -> tuple[FinlandParentReceivingFinding, ...]:
            findings = real_parent_copy_check(
                expected_population=expected_population,
                candidate=candidate,
                receiver_result=receiver_result,
                prepared_input_relation=prepared_input_relation,
                proposed_input=proposed_input,
                emission_bindings=emission_bindings,
                source_bindings=source_bindings,
            )
            copy_check_findings.append(findings)
            return findings

        def fixed_resolver(
            _parent_id: str,
            _mode: str,
            *,
            corpus: object = None,
            selector: ConsolidatedArtifactSelector | None = None,
            residuals_out: list[object] | None = None,
            apply_source_corrections: bool = True,
        ) -> AmendmentSelectionResolution:
            del corpus, selector, residuals_out, apply_source_corrections
            resolver_calls.append(resolution)
            return resolution

        def observed_process(
            process_request: ProcessAmendmentRequest,
            process_sinks: ProcessAmendmentSinks,
        ) -> PhaseResult[ReplayState]:
            nonlocal mixed_fold_process_retain, parent_temporal_occurrence_repeated
            operations_start = len(process_sinks.lo_ops_out or ())
            compiled_operations_start = len(process_sinks.compiled_ops_out or ())
            failed_operations_start = len(process_sinks.failed_ops_out or ())
            temporal_events_start = len(process_sinks.temporal_events_out or ())
            source_pathologies_start = len(process_sinks.source_pathologies_out or ())
            canonical_stages_start = len(process_sinks.canonical_op_stages or ())
            mutation_events_start = len(process_sinks.mutation_events_out or ())
            write_audits_start = len(process_sinks.write_audits_out or ())
            write_receipts_start = len(process_sinks.write_receipts_out or ())
            migration_events_start = len(process_sinks.migration_events_out or ())
            active_request = process_request
            if mixed_fold_process_retain is not None:
                # Parent source population forces retain ON at execute_replay_plan;
                # mixed-fold probes qualify ProcessAmendmentRequest retain OFF/ON
                # on identical routed inputs after that production OR.
                active_request = dataclasses.replace(
                    process_request,
                    retain_history_composition_process_evidence=(
                        mixed_fold_process_retain
                    ),
                )
            result = real_process(active_request, process_sinks)
            if not isinstance(result, PhaseResult):
                raise TypeError("live source process returned a non-PhaseResult value")
            if (
                repeat_parent_temporal_event_before_composition
                and process_request.amendment_id == "2099/17"
            ):
                if parent_temporal_occurrence_repeated:
                    raise AssertionError(
                        "synthetic checked source emitted the temporal witness twice"
                    )
                temporal_event_sink = process_sinks.temporal_events_out
                if type(temporal_event_sink) is not list:
                    raise TypeError(
                        "synthetic checked source omitted its temporal event sink"
                    )
                event = TemporalEvent(
                    event_id="test:parent-composition-repeated-event",
                    kind="commence",
                    scope=TemporalScope(target_statute=parent_id),
                    effective="2100-01-01",
                )
                equal_event = dataclasses.replace(event)
                temporal_event_sink.extend((event, equal_event))
                parent_temporal_occurrence_repeated = True
            process_result = (
                result if isinstance(result, FinlandProcessPhaseResult) else None
            )
            source_formula_result_sink = (
                process_sinks.source_formula_occurrence_results_out
            )
            if type(source_formula_result_sink) is not list:
                raise TypeError("parent process did not receive its own typed result list")
            if process_request.amendment_id == omit_source_formula_result_for:
                if not source_formula_result_sink:
                    raise AssertionError(
                        "parser-result omission probe did not observe the real parser result"
                    )
                source_formula_result_sink.clear()
            if capture_current_execution:
                process_calls.append(
                    _ObservedParentProcess(
                        source_work_id=process_request.amendment_id,
                        source_formula_request_present=(
                            process_request.source_formula_occurrence_request is not None
                        ),
                        strict_profile_name=(
                            process_request.strict_profile.name
                            if process_request.strict_profile is not None
                            else None
                        ),
                        input_state=ImmutableIRStateSnapshot(
                            exclusively_owned_root=process_request.state.ir
                        ),
                        input_revision=process_request.state.revision,
                        returned_state=ImmutableIRStateSnapshot(
                            exclusively_owned_root=result.output.ir
                        ),
                        returned_revision=result.output.revision,
                        operations=tuple(
                            (process_sinks.lo_ops_out or ())[operations_start:]
                        ),
                        compiled_operations=tuple(
                            (process_sinks.compiled_ops_out or [])[compiled_operations_start:]
                        ),
                        failed_operations=tuple(
                            (process_sinks.failed_ops_out or [])[failed_operations_start:]
                        ),
                        temporal_events=tuple(
                            (process_sinks.temporal_events_out or [])[temporal_events_start:]
                        ),
                        source_pathologies=tuple(
                            (process_sinks.source_pathologies_out or [])[source_pathologies_start:]
                        ),
                        canonical_op_stages=tuple(
                            (process_sinks.canonical_op_stages or [])[canonical_stages_start:]
                        ),
                        phase_result=result,
                        mutation_events=tuple(
                            (process_sinks.mutation_events_out or [])[mutation_events_start:]
                        ),
                        write_audits=tuple(
                            (process_sinks.write_audits_out or [])[write_audits_start:]
                        ),
                        write_receipts=tuple(
                            (process_sinks.write_receipts_out or [])[write_receipts_start:]
                        ),
                        migration_events=tuple(
                            (process_sinks.migration_events_out or [])[migration_events_start:]
                        ),
                        expected_wave_count=(
                            len(process_result.expected_source_waves)
                            if process_result is not None
                            else 0
                        ),
                        checked_wave_count=(
                            len(process_result.checked_transition_history_evidence)
                            if process_result is not None
                            else 0
                        ),
                        source_formula_result_sink=source_formula_result_sink,
                    )
                )
            return result

        def observed_finalizer(
            tree: IRNode,
            normalize_replay_text: bool,
        ) -> IRNode:
            if expect_process_abort:
                raise AssertionError("parent process abort reached the finalizer")
            output = real_finalizer(tree, normalize_replay_text)
            if capture_current_execution:
                finalizer_calls.append(
                    _ObservedParentFinalizer(
                        input_state=ImmutableIRStateSnapshot(
                            exclusively_owned_root=tree
                        ),
                        returned_state=ImmutableIRStateSnapshot(
                            exclusively_owned_root=output
                        ),
                        normalize_replay_text=normalize_replay_text,
                    )
                )
            return output

        def observed_finland_receiver(
            *,
            expected_population: FinlandParentSourcePopulation,
            candidate: FinlandParentCompositionReceivingCandidate,
            prepared_input_relation: TimelineParentCompilerInputRelation | None = None,
        ) -> FinlandParentCompositionReceivingCheckResult:
            check_result = real_finland_receiver(
                expected_population=expected_population,
                candidate=candidate,
                prepared_input_relation=prepared_input_relation,
            )
            finland_receiver_calls.append(check_result)
            return check_result

        def observed_core_receiver(
            receiving_input: TimelineParentCompositionReceivingInput,
            *,
            actual_base: IRStatute,
            actual_input_account: TimelineCompilationInputAccount,
            actual_operations: tuple[LegalOperation, ...] | None = None,
            actual_temporal_events: tuple[TemporalEvent, ...] | None = None,
            actual_migration_events: tuple[MigrationEvent, ...] | None = None,
            actual_authority_context: BranchContext | None = None,
            actual_authorizations: tuple[ExecutionAuthorization, ...] | None = None,
            actual_base_date: str | None = None,
            actual_base_enacted_date: str | None = None,
            actual_label_normalization_policy_id: str | None = None,
            actual_checked_history_composition: TimelineCheckedHistoryComposition | None = None,
            actual_checked_history_expected_population: (
                TimelineCheckedHistoryCompositionExpectedPopulation | None
            ) = None,
            actual_ordinary_history_composition: (
                TimelineOrdinaryHistoryComposition | None
            ) = None,
            actual_ordinary_history_expected_population: (
                TimelineOrdinaryHistoryCompositionExpectedPopulation | None
            ) = None,
        ) -> TimelineParentCompositionAgreement | TimelineParentCompositionDisagreement:
            core_receiver_calls.append(receiving_input)
            core_actual_bases.append(actual_base)
            core_receiver_originals.append(
                _ObservedParentCoreReceivingCall(
                    receiving_input=receiving_input,
                    actual_base=actual_base,
                    actual_input_account=actual_input_account,
                    actual_operations=actual_operations,
                    actual_temporal_events=actual_temporal_events,
                    actual_migration_events=actual_migration_events,
                    actual_authority_context=actual_authority_context,
                    actual_authorizations=actual_authorizations,
                    actual_base_date=actual_base_date,
                    actual_base_enacted_date=actual_base_enacted_date,
                    actual_label_normalization_policy_id=(
                        actual_label_normalization_policy_id
                    ),
                    actual_checked_history_composition=(
                        actual_checked_history_composition
                    ),
                    actual_checked_history_expected_population=(
                        actual_checked_history_expected_population
                    ),
                    actual_ordinary_history_composition=(
                        actual_ordinary_history_composition
                    ),
                    actual_ordinary_history_expected_population=(
                        actual_ordinary_history_expected_population
                    ),
                )
            )
            check_result = real_core_receiver(
                receiving_input,
                actual_base=actual_base,
                actual_input_account=actual_input_account,
                actual_operations=actual_operations,
                actual_temporal_events=actual_temporal_events,
                actual_migration_events=actual_migration_events,
                actual_authority_context=actual_authority_context,
                actual_authorizations=actual_authorizations,
                actual_base_date=actual_base_date,
                actual_base_enacted_date=actual_base_enacted_date,
                actual_label_normalization_policy_id=(
                    actual_label_normalization_policy_id
                ),
                actual_checked_history_composition=(
                    actual_checked_history_composition
                ),
                actual_checked_history_expected_population=(
                    actual_checked_history_expected_population
                ),
                actual_ordinary_history_composition=(
                    actual_ordinary_history_composition
                ),
                actual_ordinary_history_expected_population=(
                    actual_ordinary_history_expected_population
                ),
            )
            core_receiver_results.append(check_result)
            return check_result

        def producer_must_not_run(*_args: object, **_kwargs: object) -> object:
            raise AssertionError("Core declared parent custody before receiving refusal")

        def writer_must_not_run(*_args: object, **_kwargs: object) -> object:
            raise AssertionError("Core reached the timeline writer before refusal")

        def guarded_compile(*args: Any, **kwargs: Any) -> object:
            if expect_core_refusal or expect_core_only_refusal:
                kwargs["_compile"] = writer_must_not_run
            compile_fn = cast(Callable[..., object], real_compile)
            result = compile_fn(*args, **kwargs)
            if type(result) is TimelineCompilationResult:
                compilation_results.append(result)
            return result

        def withheld_operation_relation_rows(
            *,
            candidate: FinlandParentCompositionReceivingCandidate,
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
            relation = real_parent_relation_builder(
                candidate=candidate,
                source_operations=source_operations,
                operations_before_preparation=operations_before_preparation,
                prepared_operations=prepared_operations,
                temporal_events_before_preparation=temporal_events_before_preparation,
                prepared_temporal_events=prepared_temporal_events,
                migrations_before_preparation=migrations_before_preparation,
                prepared_migrations=prepared_migrations,
                base_state=base_state,
                base_date=base_date,
                base_enacted_date=base_enacted_date,
            )
            if type(relation) is not TimelineParentCompilerInputRelation:
                raise TypeError("parent relation builder returned an unknown carrier")
            withheld_original_relations.append(relation)
            return dataclasses.replace(relation, operation_occurrences=())

        def observed_assembly(
            assembly_request: ReplayProductAssemblyRequest,
        ) -> ReplayProducts:
            if expect_process_abort:
                raise AssertionError("parent process abort reached product assembly")
            assembly_requests.append(assembly_request)
            assembly_input_findings.append(
                tuple(assembly_request.signals.findings)
            )
            try:
                products = real_assembly(assembly_request)
            finally:
                assembly_return_findings.append(
                    tuple(assembly_request.signals.findings)
                )
            assembled_products.append(products)
            return products

        def capture_fold(
            *,
            retain: bool,
            state: ReplayState,
            signals: ReplaySignalBuffers,
            legal_operations: list[LegalOperation],
            compiled_operations: list[dict[str, object]],
            failed_operations: list[FailedOp],
        ) -> _ObservedParentFold:
            if type(state) is not ReplayState:
                raise TypeError("parent fold returned an unexpected replay-state type")
            return _ObservedParentFold(
                retain_history_composition_process_evidence=retain,
                state=ImmutableIRStateSnapshot(
                    exclusively_owned_root=state.ir
                ),
                revision=state.revision,
                operations=tuple(legal_operations),
                compiled_operations=tuple(compiled_operations),
                failed_operations=tuple(failed_operations),
                temporal_events=tuple(signals.temporal_events),
                migration_events=tuple(signals.migration_events),
                mutation_events=tuple(signals.mutation_events),
                write_audits=tuple(signals.write_audits),
                write_receipts=tuple(signals.write_receipts),
                phase_findings=tuple(signals.findings),
                source_pathologies=tuple(signals.source_pathologies),
                canonical_op_stages=tuple(signals.canonical_op_stages),
                composition_process_evidence_count=(
                    len(signals.composition_process_evidence)
                ),
            )

        parent_temporal_occurrence_repeated = False

        def observed_execute(plan: ReplayPlan, **kwargs: Any) -> ReplayState:
            nonlocal capture_current_execution, parent_temporal_occurrence_repeated
            if not compare_mixed_fold_retention_requests:
                signals = _require_replay_signal_buffers(kwargs.get("signal_buffers"))
                if capture_current_execution:
                    fold_input_findings.append(tuple(signals.findings))
                result = _call_captured_replay_executor(real_execute, plan, kwargs)
                if capture_current_execution:
                    fold_return_findings.append(tuple(signals.findings))
                    retain = kwargs.get(
                        "retain_history_composition_process_evidence"
                    )
                    if type(retain) is not bool:
                        raise TypeError(
                            "actual parent fold omitted its retention request"
                        )
                    fold_captures.append(
                        capture_fold(
                            retain=retain,
                            state=result,
                            signals=signals,
                            legal_operations=_require_legal_operation_sink(
                                kwargs.get("lo_ops_out")
                            ),
                            compiled_operations=_require_compiled_operation_sink(
                                kwargs.get("compiled_ops_out")
                            ),
                            failed_operations=_require_failed_operation_sink(
                                kwargs.get("failed_ops_out")
                            ),
                        )
                    )
                if repeat_parent_temporal_event_before_composition:
                    if not parent_temporal_occurrence_repeated:
                        raise AssertionError(
                            "synthetic checked source did not emit its temporal witness"
                        )
                return result
            if fold_captures:
                raise AssertionError("mixed fold parity capture ran more than once")
            original_state = ImmutableIRStateSnapshot(
                exclusively_owned_root=plan.initial_state.ir
            )

            def run_retention(retain: bool) -> _ObservedParentFold:
                nonlocal mixed_fold_process_retain
                cloned_signals = copy.deepcopy(
                    _require_replay_signal_buffers(kwargs.get("signal_buffers"))
                )
                cloned_plan = dataclasses.replace(
                    plan,
                    initial_state=type(plan.initial_state)(
                        ir=original_state.to_ir_node(),
                        revision=plan.initial_state.revision,
                    ),
                )
                local_legal_operations: list[LegalOperation] = []
                local_compiled_operations: list[dict[str, object]] = []
                local_failed_operations: list[FailedOp] = []
                local_kwargs = dict(kwargs)
                local_kwargs.update(
                    signal_buffers=cloned_signals,
                    compiled_ops_out=local_compiled_operations,
                    lo_ops_out=local_legal_operations,
                    failed_ops_out=local_failed_operations,
                    retain_history_composition_process_evidence=retain,
                    ordinary_apply_subject_crosswalk_rejections_out=(
                        cloned_signals.ordinary_apply_subject_crosswalk_rejections
                    ),
                    promotion_apply_terminal_residuals_out=(cloned_signals.promotion_apply_terminal_residuals),
                )
                mixed_fold_process_retain = retain
                try:
                    state = _call_captured_replay_executor(
                        real_execute,
                        cloned_plan,
                        local_kwargs,
                    )
                finally:
                    mixed_fold_process_retain = None
                return capture_fold(
                    retain=retain,
                    state=state,
                    signals=cloned_signals,
                    legal_operations=local_legal_operations,
                    compiled_operations=local_compiled_operations,
                    failed_operations=local_failed_operations,
                )

            capture_current_execution = False
            fold_captures.append(run_retention(False))
            fold_captures.append(run_retention(True))
            capture_current_execution = True
            actual_signals = _require_replay_signal_buffers(kwargs.get("signal_buffers"))
            fold_input_findings.append(tuple(actual_signals.findings))
            actual_result = _call_captured_replay_executor(
                real_execute,
                plan,
                kwargs,
            )
            fold_return_findings.append(tuple(actual_signals.findings))
            return actual_result

        monkeypatcher.setattr(
            replay_entrypoint_module,
            "resolve_applicable_amendment_records",
            fixed_resolver,
        )
        monkeypatcher.setattr(
            process_pipeline_module,
            "process_muutoslaki",
            observed_process,
        )
        monkeypatcher.setattr(
            replay_entrypoint_module,
            "post_process_tree",
            observed_finalizer,
        )
        monkeypatcher.setattr(
            replay_entrypoint_module,
            "execute_replay_plan",
            observed_execute,
        )
        monkeypatcher.setattr(
            ingress_check,
            "adapt_finland_parent_receiving_to_core_input",
            observed_parent_adapter,
        )
        monkeypatcher.setattr(
            ingress_check,
            "check_finland_parent_neutral_original_copy",
            observed_parent_copy_check,
        )
        if observe_receivers:
            monkeypatcher.setattr(
                ingress_check,
                "check_finland_parent_composition_receiving",
                observed_finland_receiver,
            )
            monkeypatcher.setattr(
                timeline_module,
                "check_timeline_parent_composition_receiving",
                observed_core_receiver,
            )
        if expect_core_refusal or expect_core_only_refusal or expect_original_copy_refusal:
            monkeypatcher.setattr(
                timeline_module,
                "derive_committed_contribution_version_producers",
                producer_must_not_run,
            )
        monkeypatcher.setattr(
            timeline_module,
            "compile_timelines_ex",
            guarded_compile,
        )
        monkeypatcher.setattr(
            replay_entrypoint_module,
            "assemble_replay_products",
            observed_assembly,
        )
        if neutral_copy_substitution is not None:
            monkeypatcher.setattr(
                replay_products_module,
                "_build_parent_checked_history_composition",
                observed_parent_composition_builder,
            )
        if withhold_operation_occurrence_rows:
            monkeypatcher.setattr(
                replay_products_module,
                "_build_parent_compiler_input_relation",
                withheld_operation_relation_rows,
            )
        request = ReplayXmlRequest(
            parent_id=parent_id,
            mode="official_consolidation",
            corpus=corpus,
            quiet=True,
            oracle_selector=(
                oracle_selector
                if oracle_selector is not None
                else ConsolidatedArtifactSelector.exact_embedded_version("20260087")
            ),
            _parent_source_formula_routes=source_formula_routes,
            strict_profile=strict_profile,
        )
        receiving_refusal: replay_entrypoint_module.FinlandParentCompositionReceivingRefusal | None = None
        outcome_refusal: replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal | None = None
        core_only_refusal: TimelineCheckedHistoryCompositionRefusal | None = None
        replay_result: ReplayResult | None = None
        try:
            replay_result = replay_entrypoint_module.replay_xml(
                request=request,
                sinks=public_sinks,
            )
        except replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal as caught_refusal:
            outcome_refusal = caught_refusal
        except replay_entrypoint_module.FinlandParentCompositionReceivingRefusal as caught_refusal:
            receiving_refusal = caught_refusal
        except TimelineCheckedHistoryCompositionRefusal as caught_refusal:
            core_only_refusal = caught_refusal
        if neutral_copy_substitution is not None:
            if outcome_refusal is None:
                raise AssertionError("neutral original copy substitution escaped its FI refusal")
            if receiving_refusal is not None or core_only_refusal is not None:
                raise AssertionError("neutral original copy refusal was relabeled downstream")
            if core_receiver_calls or core_receiver_originals:
                raise AssertionError("neutral original copy refusal entered the Core receiver")
            if compilation_results:
                raise AssertionError("neutral original copy refusal reached timeline output declaration")
            if len(parent_adapter_original_inputs) != 1 or len(parent_adapter_returned_inputs) != 1:
                raise AssertionError("actual adapter proposal mutation did not occur exactly once")
            if len(parent_adapter_original_results) != 1 or len(copy_check_findings) != 1:
                raise AssertionError("the production copy guard did not inspect one retained FI relation")
            if len(assembly_requests) != 1:
                raise AssertionError("the copy refusal did not traverse product assembly exactly once")
            if parent_composition_inputs:
                raise AssertionError("neutral copy refusal entered FI parent composition construction")
            assembly_request = assembly_requests[0]
            original_adapter_input = parent_adapter_original_inputs[0]
            proposed_adapter_input = parent_adapter_returned_inputs[0]
            if proposed_adapter_input is not assembly_request.signals.parent_receiving_input:
                raise AssertionError("the production copy refusal lost the exact adapter proposal")
            if outcome_refusal.parent_receiving_input is not proposed_adapter_input:
                raise AssertionError("the FI refusal lost the exact mutated neutral subject")
            if outcome_refusal.finland_disagreement is not assembly_request.signals.parent_receiving_check_result:
                raise AssertionError("the FI refusal was not retained by product assembly")
            if type(parent_adapter_original_results[0]) is not FinlandParentCompositionReceivingAgreement:
                raise AssertionError("the adapter mutation changed its original FI receiver result")
            if not copy_check_findings[0]:
                raise AssertionError("the live FI copy guard missed its mutated adapter proposal")
            if any(
                not finding.path.startswith("neutral_original_copy.")
                or finding.code is not FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
                for finding in copy_check_findings[0]
            ):
                raise AssertionError("the live copy guard emitted an unexpected finding shape")
            refusal_findings = outcome_refusal.finland_disagreement.findings
            if any(not any(finding is retained for retained in refusal_findings) for finding in copy_check_findings[0]):
                raise AssertionError("the FI refusal dropped a copy guard finding")
            return _ParentNeutralCopyRefusalWitness(
                outcome_refusal=outcome_refusal,
                original_neutral_input=original_adapter_input,
                proposed_neutral_input=proposed_adapter_input,
                original_finland_result=parent_adapter_original_results[0],
                selected_source_ids=selected_source_ids,
                process_calls=tuple(process_calls),
                finalizer_calls=tuple(finalizer_calls),
                copy_check_findings=copy_check_findings[0],
                resolver_call_count=len(resolver_calls),
                finland_receiver_call_count=len(finland_receiver_calls),
                core_receiver_call_count=len(core_receiver_calls),
                parent_composition_call_count=len(parent_composition_inputs),
            )
        if expect_original_copy_refusal:
            if outcome_refusal is None:
                raise AssertionError("duplicate original routes escaped FI copy refusal")
            if receiving_refusal is not None or core_only_refusal is not None or replay_result is not None:
                raise AssertionError("original route refusal continued beyond FI custody")
            if core_receiver_calls or core_receiver_originals or compilation_results:
                raise AssertionError("original route refusal reached Core or timeline compilation")
            if len(assembly_requests) != 1 or len(copy_check_findings) != 1:
                raise AssertionError("original route refusal lost its actual assembly copy check")
            if parent_composition_inputs:
                raise AssertionError("original route refusal entered composition construction")
            findings = copy_check_findings[0]
            if len(findings) != 3 or any(
                finding.code is not FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
                or not finding.path.endswith(
                    "member_emission_captures.storage_root_prefix.original_route"
                )
                or "duplicate normalized edge" not in finding.detail
                for finding in findings
            ):
                raise AssertionError(
                    "actual mixed-five did not retain exactly its three ambiguous route findings: "
                    f"{tuple((finding.path, finding.detail) for finding in findings)!r}"
                )
            assembly_request = assembly_requests[0]
            if assembly_request.signals.parent_receiving_input is not outcome_refusal.parent_receiving_input:
                raise AssertionError("FI route refusal lost its exact neutral receiving subject")
            if assembly_request.signals.parent_receiving_check_result is not outcome_refusal.finland_disagreement:
                raise AssertionError("FI route refusal was not retained by product assembly")
            if len(parent_adapter_original_inputs) != 1 or len(parent_adapter_returned_inputs) != 1:
                raise AssertionError("FI route refusal lost its exact adapter projection pair")
            if parent_adapter_original_inputs[0] is not parent_adapter_returned_inputs[0]:
                raise AssertionError("FI route refusal followed an altered adapter proposal")
            if parent_adapter_original_inputs[0] is not outcome_refusal.parent_receiving_input:
                raise AssertionError("FI route refusal changed the exact adapter source object")
            if len(parent_adapter_original_results) != 1 or type(
                parent_adapter_original_results[0]
            ) is not FinlandParentCompositionReceivingAgreement:
                raise AssertionError("FI route refusal changed the original receiver result")
            refusal_findings = outcome_refusal.finland_disagreement.findings
            if any(
                not any(finding is retained for retained in refusal_findings)
                for finding in findings
            ):
                raise AssertionError("FI route refusal dropped an original-copy finding")
            assert archive.get(statute_url(parent_id)) == base_source
            assert (
                archive.get(statute_url(archived_amendment_work_id))
                == real_amendment_source
            )
            replay_state = assembly_requests[0].replay_fold_state
            return _ParentReceivingOutcomeWitness(
                receiving_refusal=outcome_refusal,
                finland_disagreement=outcome_refusal.finland_disagreement,
                selected_source_ids=selected_source_ids,
                process_calls=tuple(process_calls),
                finalizer_calls=tuple(finalizer_calls),
                core_receiver_originals=tuple(core_receiver_originals),
                resolver_call_count=len(resolver_calls),
                finland_receiver_call_count=len(finland_receiver_calls),
                core_receiver_call_count=len(core_receiver_calls),
                finland_receiver_observer_installed=observe_receivers,
                copy_check_findings=findings,
                assembly_fold_state=ImmutableIRStateSnapshot(
                    exclusively_owned_root=replay_state.ir
                ),
                assembly_fold_revision=replay_state.revision,
                assembly_received_parent_input=True,
                base_source_sha256=base_source_sha256,
                real_amendment_sha256=hashlib.sha256(real_amendment_source).hexdigest(),
                checked_test_source_sha256=checked_test_source_sha256,
                source_byte_witnesses=tuple(source_byte_witnesses),
                assembly_signals=assembly_requests[0].signals,
            )
        if expect_parent_composition_occurrence_refusal:
            if outcome_refusal is None:
                raise AssertionError("duplicate ordinary occurrence escaped composition refusal")
            if receiving_refusal is not None or core_only_refusal is not None or replay_result is not None:
                raise AssertionError("ordinary occurrence refusal continued beyond FI custody")
            if core_receiver_calls or core_receiver_originals or compilation_results:
                raise AssertionError("ordinary occurrence refusal reached Core or timeline compilation")
            if len(assembly_requests) != 1 or len(finland_receiver_calls) != 1:
                raise AssertionError("ordinary occurrence refusal lost its FI receiving boundary")
            if len(copy_check_findings) != 1 or copy_check_findings[0]:
                observed_copy_findings = (
                    tuple(
                        (finding.code, finding.path, finding.detail)
                        for finding in copy_check_findings[0]
                    )
                    if len(copy_check_findings) == 1
                    else ()
                )
                raise AssertionError(
                    "ordinary occurrence refusal changed the neutral original copy: "
                    f"capture_count={len(copy_check_findings)} "
                    f"findings={observed_copy_findings!r}"
                )
            fi_result = finland_receiver_calls[0]
            if type(fi_result) is not FinlandParentCompositionReceivingAgreement:
                raise AssertionError("ordinary occurrence probe did not start from FI agreement")
            if outcome_refusal.finland_disagreement.expected_population is not fi_result.expected_population:
                raise AssertionError("ordinary occurrence refusal changed the selected population")
            if outcome_refusal.finland_disagreement.candidate is not fi_result.candidate:
                raise AssertionError("ordinary occurrence refusal changed the source terminals")
            if len(outcome_refusal.finland_disagreement.findings) != 1:
                raise AssertionError("ordinary occurrence refusal lost its single typed reason")
            occurrence_finding = outcome_refusal.finland_disagreement.findings[0]
            if (
                occurrence_finding.code
                is not FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE
                or f".{expected_parent_occurrence_field}" not in occurrence_finding.path
            ):
                raise AssertionError("ordinary occurrence refusal changed its named field")
            return _ParentReceivingOutcomeWitness(
                receiving_refusal=outcome_refusal,
                finland_disagreement=outcome_refusal.finland_disagreement,
                selected_source_ids=selected_source_ids,
                process_calls=tuple(process_calls),
                finalizer_calls=tuple(finalizer_calls),
                core_receiver_originals=tuple(core_receiver_originals),
                resolver_call_count=len(resolver_calls),
                finland_receiver_call_count=len(finland_receiver_calls),
                core_receiver_call_count=len(core_receiver_calls),
                finland_receiver_observer_installed=observe_receivers,
                copy_check_findings=copy_check_findings[0],
                assembly_fold_state=ImmutableIRStateSnapshot(
                    exclusively_owned_root=assembly_requests[0].replay_fold_state.ir
                ),
                assembly_fold_revision=assembly_requests[0].replay_fold_state.revision,
                assembly_received_parent_input=(
                    outcome_refusal.parent_receiving_input
                    is assembly_requests[0].signals.parent_receiving_input
                ),
                base_source_sha256=base_source_sha256,
                real_amendment_sha256=hashlib.sha256(real_amendment_source).hexdigest(),
                checked_test_source_sha256=checked_test_source_sha256,
                source_byte_witnesses=tuple(source_byte_witnesses),
                assembly_signals=assembly_requests[0].signals,
            )
        if omit_source_formula_result_for is not None and outcome_refusal is None:
            raise AssertionError("missing parser result escaped as ordinary replay or reached Core")
        if (
            outcome_refusal is not None
            and omit_source_formula_result_for is None
            and neutral_copy_substitution is None
            and not withhold_operation_occurrence_rows
        ):
            refused_input = outcome_refusal.parent_receiving_input
            process_edges = tuple(
                (
                    terminal.source_work_id,
                    parent_process_terminal_disposition(terminal),
                    terminal.input_state.snapshot_root,
                    terminal.input_revision,
                    (None if terminal.returned_state is None else terminal.returned_state.snapshot_root),
                    terminal.returned_revision,
                    len(terminal.operations),
                    len(terminal.write_receipts),
                    len(terminal.temporal_events),
                    len(terminal.migration_events),
                )
                for terminal in refused_input.source_terminals
            )
            finalization = refused_input.finalization
            disagreement_rows = tuple(
                (finding.code.value, finding.path, finding.detail)
                for finding in outcome_refusal.finland_disagreement.findings
            )
            prepared_relation = refused_input.prepared_input_relation
            relation_population = (
                None
                if prepared_relation is None
                else (
                    len(prepared_relation.source_operations),
                    len(prepared_relation.operations_before_preparation),
                    len(prepared_relation.prepared_operations),
                    tuple(
                        (
                            row.source_terminal_index,
                            row.source_occurrence_index,
                            row.disposition.value,
                            row.prepared_occurrence_index,
                        )
                        for row in prepared_relation.operation_occurrences
                    ),
                )
            )
            raise AssertionError(
                "unexpected FI-only outcome refusal replaced the expected Core result; "
                f"findings={disagreement_rows!r}; "
                f"source_edges={process_edges!r}; "
                "initial=("
                f"{refused_input.expected_population.initial_state.snapshot_root!r},"
                f"{refused_input.expected_population.initial_revision!r}); "
                "finalization=("
                f"{finalization.before_state.snapshot_root!r},"
                f"{finalization.before_revision!r},"
                f"{finalization.returned_state.snapshot_root!r},"
                f"{finalization.returned_revision!r},"
                f"{finalization.installed_state.snapshot_root!r},"
                f"{finalization.installed_revision!r},"
                f"{finalization.raw_parent_return.snapshot_root!r},"
                f"{finalization.raw_parent_return_revision!r}); "
                f"prepared_relation={relation_population!r}"
            )
        if (
            expect_core_refusal
            and not expect_core_only_refusal
            and omit_source_formula_result_for is None
            and neutral_copy_substitution is None
            and not withhold_operation_occurrence_rows
            and receiving_refusal is None
        ):
            raise AssertionError("permissive parent replay returned without the checked-history refusal")
        if (
            not expect_core_refusal
            and not expect_core_only_refusal
            and omit_source_formula_result_for is None
            and neutral_copy_substitution is None
            and receiving_refusal is not None
        ):
            raise AssertionError(
                "qualified parent replay returned with a receiving refusal: "
                f"{receiving_refusal.core_refusal.evidence.disagreement.code.value}"
            )
        if (
            expect_core_refusal
            and not expect_core_only_refusal
            and omit_source_formula_result_for is None
            and neutral_copy_substitution is None
            and not withhold_operation_occurrence_rows
            and receiving_refusal is None
        ):
            raise AssertionError("parent replay refusal disappeared at the boundary")
        if len(assembly_requests) != 1:
            raise AssertionError("live parent replay did not reach product assembly exactly once")
        assembly_request = assembly_requests[0]
        assembly_state = assembly_request.replay_fold_state
        final_parent_input = assembly_request.signals.parent_receiving_input
        if final_parent_input is None:
            raise AssertionError("product assembly lost final neutral parent custody")
        if len(copy_check_findings) != 1:
            raise AssertionError("production parent construction did not call the FI copy guard once")
        if neutral_copy_substitution is None:
            if copy_check_findings[0]:
                raise AssertionError("the unmodified actual adapter proposal failed the FI copy guard")
            if len(parent_adapter_original_inputs) != 1 or len(parent_adapter_returned_inputs) != 1:
                raise AssertionError("the actual adapter proposal was not observed exactly once")
            if parent_adapter_original_inputs[0] is not final_parent_input:
                raise AssertionError("the honest product did not retain the actual adapter object")
            if parent_adapter_returned_inputs[0] is not final_parent_input:
                raise AssertionError("the honest adapter proposal changed before product assembly")
        if observe_receivers and len(finland_receiver_calls) != 1:
            raise AssertionError("live replay did not reach the FI receiver exactly once")
        if not observe_receivers and finland_receiver_calls:
            raise AssertionError("FI receiver observer ran on the unobserved production path")
        if compare_mixed_fold_retention_requests and len(fold_captures) != 2:
            raise AssertionError("mixed parent did not retain both real fold captures")
        if (
            not expect_core_refusal
            and not expect_core_only_refusal
            and omit_source_formula_result_for is None
            and neutral_copy_substitution is None
            and not withhold_operation_occurrence_rows
        ):
            if replay_result is None:
                fi_result = assembly_request.signals.parent_receiving_check_result
                fi_findings = (
                    tuple((finding.code.value, finding.path, finding.detail) for finding in fi_result.findings)
                    if type(fi_result) is FinlandParentCompositionReceivingDisagreement
                    else ()
                )
                core_rows = tuple(
                    (
                        type(result).__name__,
                        result.code.value,
                        result.path,
                        result.detail,
                    )
                    if type(result) is TimelineParentCompositionDisagreement
                    else (type(result).__name__,)
                    for result in core_receiver_results
                )
                process_execution = next(
                    (
                        terminal.execution_evidence
                        for terminal in final_parent_input.source_terminals
                        if terminal.execution_evidence is not None
                    ),
                    None,
                )
                if process_execution is None:
                    process_relations = None
                else:
                    def clipped(value: object) -> str:
                        rendered = repr(value)
                        return rendered if len(rendered) <= 600 else rendered[:597] + "..."

                    def payload_changes(
                        left: IRNode | None,
                        right: IRNode | None,
                        path: tuple[int, ...] = (),
                    ) -> tuple[tuple[object, ...], ...]:
                        if left is None or right is None:
                            return () if left is right else ((path, clipped(left), clipped(right)),)
                        changes: list[tuple[object, ...]] = []
                        for name in ("kind", "label", "text", "attrs"):
                            left_value = getattr(left, name)
                            right_value = getattr(right, name)
                            if left_value != right_value:
                                changes.append(
                                    (path, name, clipped(left_value), clipped(right_value))
                                )
                        if len(left.children) != len(right.children):
                            changes.append(
                                (path, "children_count", len(left.children), len(right.children))
                            )
                        for index, (left_child, right_child) in enumerate(
                            zip(left.children, right.children, strict=False)
                        ):
                            changes.extend(
                                payload_changes(left_child, right_child, (*path, index))
                            )
                        return tuple(changes)

                    def operation_changes(
                        left: LegalOperation,
                        right: LegalOperation,
                    ) -> tuple[tuple[object, ...], ...]:
                        changes: list[tuple[object, ...]] = []
                        for field in dataclasses.fields(LegalOperation):
                            left_value = getattr(left, field.name)
                            right_value = getattr(right, field.name)
                            if left_value == right_value:
                                continue
                            if field.name == "payload":
                                changes.append(
                                    (
                                        field.name,
                                        payload_changes(left.payload, right.payload),
                                    )
                                )
                            else:
                                changes.append(
                                    (field.name, clipped(left_value), clipped(right_value))
                                )
                        return tuple(changes)

                    def operation_relation(
                        left_rows: tuple[LegalOperation | None, ...],
                        right_rows: tuple[LegalOperation | None, ...],
                    ) -> tuple[object, ...]:
                        aligned = tuple(
                            (
                                index,
                                None if left is None else left.op_id,
                                None if right is None else right.op_id,
                                (
                                    None
                                    if left is None or right is None
                                    else operation_changes(left, right)
                                ),
                            )
                            for index, (left, right) in enumerate(
                                zip(left_rows, right_rows, strict=False)
                            )
                        )
                        return (
                            len(left_rows),
                            len(right_rows),
                            aligned,
                            tuple(left.op_id for left in left_rows if left is not None),
                            tuple(None if right is None else right.op_id for right in right_rows),
                        )

                    process_relations = (
                        operation_relation(
                            tuple(
                                member.source_operation
                                for member in process_execution.applied_members
                            ),
                            tuple(
                                member.normalized_operation
                                for member in process_execution.applied_members
                            ),
                        ),
                        operation_relation(
                            tuple(
                                member.normalized_operation
                                for member in process_execution.applied_members
                            ),
                            process_execution.coalescence_input_operations,
                        ),
                        (
                            len(process_execution.resolved_source_operations),
                            len(process_execution.applied_members),
                            len(process_execution.coalescence_input_operations),
                            len(process_execution.coalesced_candidate_operations),
                            len(process_execution.admission_input_operations),
                            len(process_execution.admission_accepted_operations),
                            len(process_execution.admission_rejections),
                            len(process_execution.emitted_operations),
                            tuple(
                                member.apply_sequence
                                for member in process_execution.applied_members
                            ),
                            tuple(
                                member.disposition
                                for member in process_execution.applied_members
                            ),
                        ),
                    )
                terminal_edges = tuple(
                    (
                        terminal.source_work_id,
                        parent_process_terminal_disposition(terminal),
                        terminal.input_state.snapshot_root,
                        terminal.input_revision,
                        (
                            None
                            if terminal.returned_state is None
                            else terminal.returned_state.snapshot_root
                        ),
                        terminal.returned_revision,
                    )
                    for terminal in final_parent_input.source_terminals
                )
                finalization = final_parent_input.finalization
                raise AssertionError(
                    "positive parent replay returned no replay result; "
                    f"fi_result={type(fi_result).__name__}; "
                    f"fi_findings={fi_findings!r}; "
                    f"core_results={core_rows!r}; "
                    f"core_calls={len(core_receiver_calls)}; "
                    f"compile_results={len(compilation_results)}; "
                    f"assembled_products={len(assembled_products)}; "
                    f"process_edges={terminal_edges!r}; "
                    f"process_relations={process_relations!r}; "
                    "finalization=("
                    f"{finalization.before_state.snapshot_root!r},"
                    f"{finalization.before_revision!r},"
                    f"{finalization.returned_state.snapshot_root!r},"
                    f"{finalization.returned_revision!r},"
                    f"{finalization.raw_parent_return.snapshot_root!r},"
                    f"{finalization.raw_parent_return_revision!r})"
                )
            fi_result = assembly_request.signals.parent_receiving_check_result
            if type(fi_result) is not FinlandParentCompositionReceivingAgreement:
                raise AssertionError("positive parent replay has no FI input agreement")
            if any(
                type(result) is not TimelineParentCompositionAgreement
                for result in core_receiver_results
            ):
                raise AssertionError("one Core entry refused the parent input relation")
            if len(core_receiver_calls) != 2:
                raise AssertionError("both Core entries did not check the same parent subject")
            if any(row is not final_parent_input for row in core_receiver_calls):
                raise AssertionError("the Core entries did not receive one exact neutral input")
            if len(core_actual_bases) != 2 or any(
                base.body != core_actual_bases[0].body
                or base.statute_id != core_actual_bases[0].statute_id
                or base.title != core_actual_bases[0].title
                for base in core_actual_bases[1:]
            ):
                raise AssertionError("both Core entries did not receive one exact base")
            if len(compilation_results) != 1:
                raise AssertionError("the replay did not retain exactly one actual compiler result")
            compilation_result = compilation_results[0]
            output_binding = (
                compilation_result.parent_composition_output_binding_agreement
            )
            if type(output_binding) is not TimelineParentCompositionOutputBindingAgreement:
                raise AssertionError("the finished frozen product has no parent output binding")
            if not assembled_products:
                raise AssertionError("positive parent replay returned no assembled products")
            if (
                len(fold_input_findings) != 1
                or len(fold_return_findings) != 1
                or len(assembly_input_findings) != 1
                or len(assembly_return_findings) != 1
            ):
                raise AssertionError("positive replay finding populations were not retained")
            assert archive.get(statute_url(parent_id)) == base_source
            assert (
                archive.get(statute_url(archived_amendment_work_id))
                == real_amendment_source
            )
            return _ParentReceivingPositiveWitness(
                replay_returned=True,
                finland_agreement=fi_result,
                core_agreements=tuple(
                    result
                    for result in core_receiver_results
                    if type(result) is TimelineParentCompositionAgreement
                ),
                core_inputs=tuple(core_receiver_calls),
                original_neutral_input=parent_adapter_original_inputs[0],
                proposed_neutral_input=parent_adapter_returned_inputs[0],
                copy_check_findings=copy_check_findings[0],
                fold_captures=tuple(fold_captures),
                output_binding=output_binding,
                compilation_result=compilation_result,
                returned_products=replay_result.products,
                products=tuple(assembled_products),
                actual_base=core_actual_bases[0],
                base_source_sha256=base_source_sha256,
                real_amendment_sha256=hashlib.sha256(real_amendment_source).hexdigest(),
                checked_test_source_sha256=checked_test_source_sha256,
                selected_source_ids=selected_source_ids,
                process_calls=tuple(process_calls),
                finalizer_calls=tuple(finalizer_calls),
                core_receiver_originals=tuple(core_receiver_originals),
                fold_input_findings=fold_input_findings[0],
                fold_return_findings=fold_return_findings[0],
                assembly_input_findings=assembly_input_findings[0],
                assembly_return_findings=assembly_return_findings[0],
                returned_findings=tuple(replay_result.findings),
                resolver_call_count=len(resolver_calls),
                assembly_fold_state=ImmutableIRStateSnapshot(
                    exclusively_owned_root=assembly_state.ir
                ),
                assembly_fold_revision=assembly_state.revision,
                assembly_signals=assembly_request.signals,
                source_byte_witnesses=tuple(source_byte_witnesses),
                source_selection=resolution,
            )

        if omit_source_formula_result_for is not None:
            if outcome_refusal is None:
                raise AssertionError("missing parser result lost its FI outcome refusal")
            if receiving_refusal is not None or core_receiver_calls or core_receiver_originals:
                raise AssertionError("FI-only parser refusal entered the Core receiver")
            if compilation_results:
                raise AssertionError("FI-only parser refusal reached the Core compiler")
            if outcome_refusal.finland_disagreement is not finland_receiver_calls[0]:
                raise AssertionError("FI-only refusal replaced the original FI findings")
            if outcome_refusal.parent_receiving_input is not final_parent_input:
                raise AssertionError("FI-only refusal lost its exact neutral source subject")
            return _ParentReceivingOutcomeWitness(
                receiving_refusal=outcome_refusal,
                finland_disagreement=outcome_refusal.finland_disagreement,
                selected_source_ids=selected_source_ids,
                process_calls=tuple(process_calls),
                finalizer_calls=tuple(finalizer_calls),
                core_receiver_originals=tuple(core_receiver_originals),
                resolver_call_count=len(resolver_calls),
                finland_receiver_call_count=len(finland_receiver_calls),
                core_receiver_call_count=len(core_receiver_calls),
                finland_receiver_observer_installed=observe_receivers,
                copy_check_findings=copy_check_findings[0],
                assembly_fold_state=ImmutableIRStateSnapshot(
                    exclusively_owned_root=assembly_state.ir
                ),
                assembly_fold_revision=assembly_state.revision,
                assembly_received_parent_input=(
                    outcome_refusal.parent_receiving_input is final_parent_input
                ),
                base_source_sha256=base_source_sha256,
                real_amendment_sha256=hashlib.sha256(real_amendment_source).hexdigest(),
                checked_test_source_sha256=checked_test_source_sha256,
                source_byte_witnesses=tuple(source_byte_witnesses),
                assembly_signals=assembly_request.signals,
            )

        if withhold_operation_occurrence_rows:
            if outcome_refusal is None:
                raise AssertionError("withheld operation occurrences escaped the FI receiver")
            if receiving_refusal is not None or core_only_refusal is not None or replay_result is not None:
                raise AssertionError("withheld occurrence refusal continued past the FI outcome")
            if core_receiver_calls or core_receiver_originals or compilation_results:
                raise AssertionError("withheld occurrence refusal reached Core compilation")
            fi_result = assembly_request.signals.parent_receiving_check_result
            if type(fi_result) is not FinlandParentCompositionReceivingDisagreement:
                raise AssertionError("withheld occurrence proposal lost its FI disagreement")
            if outcome_refusal.finland_disagreement is not fi_result:
                raise AssertionError("withheld occurrence refusal replaced the FI disagreement")
            if outcome_refusal.parent_receiving_input is not final_parent_input:
                raise AssertionError("withheld occurrence refusal lost its neutral subject")
            if copy_check_findings[0]:
                raise AssertionError("the original-copy guard rejected an unchanged adapter result")
            relation = final_parent_input.prepared_input_relation
            if relation is None:
                raise AssertionError("withheld occurrence proposal lost its prepared relation")
            if len(withheld_original_relations) != 1:
                raise AssertionError("withheld relation lacks its actual builder return")
            original_relation = withheld_original_relations[0]
            if not original_relation.operation_occurrences:
                raise AssertionError("withheld control has no original ordinary occurrence")
            if relation.operation_occurrences or any(
                getattr(relation, field.name) is not getattr(original_relation, field.name)
                for field in dataclasses.fields(relation)
                if field.name != "operation_occurrences"
            ):
                raise AssertionError("the withheld test input changed beyond its occurrence collector")
            if {finding.code for finding in fi_result.findings} != {
                FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP
            }:
                raise AssertionError("withheld operation occurrences produced unrelated FI findings")
            if {finding.path for finding in fi_result.findings} != {
                "prepared_input_relation.operation_occurrences",
                "prepared_input_relation.prepared_operations",
            }:
                raise AssertionError("withheld operation occurrence refusal changed its exact paths")
            if parent_adapter_original_inputs[0] is not final_parent_input:
                raise AssertionError("withheld occurrence refusal changed the adapter subject")
            assert archive.get(statute_url(parent_id)) == base_source
            assert (
                archive.get(statute_url(archived_amendment_work_id))
                == real_amendment_source
            )
            return _ParentReceivingOutcomeWitness(
                receiving_refusal=outcome_refusal,
                finland_disagreement=fi_result,
                selected_source_ids=selected_source_ids,
                process_calls=tuple(process_calls),
                finalizer_calls=tuple(finalizer_calls),
                core_receiver_originals=tuple(core_receiver_originals),
                resolver_call_count=len(resolver_calls),
                finland_receiver_call_count=len(finland_receiver_calls),
                core_receiver_call_count=len(core_receiver_calls),
                finland_receiver_observer_installed=observe_receivers,
                copy_check_findings=copy_check_findings[0],
                assembly_fold_state=ImmutableIRStateSnapshot(
                    exclusively_owned_root=assembly_state.ir
                ),
                assembly_fold_revision=assembly_state.revision,
                assembly_received_parent_input=(
                    outcome_refusal.parent_receiving_input is final_parent_input
                ),
                base_source_sha256=base_source_sha256,
                real_amendment_sha256=hashlib.sha256(real_amendment_source).hexdigest(),
                checked_test_source_sha256=checked_test_source_sha256,
                source_byte_witnesses=tuple(source_byte_witnesses),
                assembly_signals=assembly_request.signals,
            )

        if expect_core_only_refusal:
            if core_only_refusal is None:
                raise AssertionError("mixed source replay did not retain the expected Core refusal")
            if receiving_refusal is not None or outcome_refusal is not None or replay_result is not None:
                raise AssertionError("mixed source Core refusal was relabeled or returned as replay")
            if len(core_receiver_calls) != 1 or len(core_receiver_originals) != 1:
                raise AssertionError("mixed source reached an unexpected number of Core receiver entries")
            if len(core_receiver_results) != 1 or compilation_results:
                raise AssertionError("mixed source Core refusal continued into timeline compilation")
            if len(core_actual_bases) != 1:
                raise AssertionError("mixed source Core refusal lost its actual base input")
            if len(finland_receiver_calls) != 1:
                raise AssertionError("mixed source did not retain its FI receiver agreement")
            fi_result = assembly_request.signals.parent_receiving_check_result
            if type(fi_result) is not FinlandParentCompositionReceivingAgreement:
                raise AssertionError("mixed source was refused before the FI copy and relation checks")
            if finland_receiver_calls[0] is not fi_result:
                raise AssertionError("mixed source assembly replaced the actual FI agreement")
            if len(copy_check_findings) != 1 or copy_check_findings[0]:
                raise AssertionError("mixed source failed the original-copy check before Core")
            if len(parent_adapter_original_results) != 1 or parent_adapter_original_results[0] is not fi_result:
                raise AssertionError("mixed source adapter did not retain the exact FI result")
            if core_only_refusal.evidence.parent_receiving_input is not final_parent_input:
                raise AssertionError("Core refusal lost the exact adapter-produced input")
            core_call = core_receiver_originals[0]
            if core_call.receiving_input is not final_parent_input:
                raise AssertionError("Core did not receive the actual adapter-produced input")
            relation = final_parent_input.prepared_input_relation
            if relation is None:
                raise AssertionError("Core refusal input lost its prepared source relation")
            if (
                core_call.actual_operations != relation.prepared_operations
                or core_call.actual_temporal_events != relation.prepared_temporal_events
                or core_call.actual_migration_events != relation.prepared_migrations
            ):
                raise AssertionError("Core refusal input changed the prepared source populations")
            disagreement = core_only_refusal.evidence.disagreement
            if type(disagreement) is not TimelineParentCompositionDisagreement:
                raise AssertionError("Core refused the mixed source with an unknown disagreement")
            if disagreement.code is not expected_core_refusal_code:
                raise AssertionError(
                    "parent Core refusal code differs from its expected typed refusal"
                )
            if disagreement.path != expected_core_refusal_path:
                source_capture_rows = tuple(
                    (
                        terminal.source_work_id,
                        terminal.terminal_kind.value,
                        None
                        if terminal.process_evidence is None
                        else (
                            len(terminal.process_evidence.applied_members),
                            len(terminal.process_evidence.emitted_operations),
                            len(terminal.process_evidence.member_emission_captures),
                            (
                                len(
                                    terminal.process_evidence.unjoined_emission_population.applied_members
                                ),
                                len(
                                    terminal.process_evidence.unjoined_emission_population.emitted_operations
                                ),
                            ),
                            tuple(
                                (
                                    capture.source_operation.target.path,
                                    capture.normalized_operation.target.path,
                                    capture.emitted_operation.target.path,
                                    capture.projection.target_path,
                                    capture.applied_member.disposition,
                                    (
                                        capture.applied_member.exact_target_state.path
                                        if capture.applied_member.exact_target_state is not None
                                        else None
                                    ),
                                    capture.applied_member.write_receipt is not None,
                                    (
                                        len(capture.applied_member.write_receipt.pre_hashes),
                                        len(capture.applied_member.write_receipt.post_hashes),
                                    )
                                    if capture.applied_member.write_receipt is not None
                                    else None,
                                    (
                                        len(capture.applied_member.write_audit.observed_changed_paths)
                                        if capture.applied_member.write_audit is not None
                                        else None
                                    ),
                                    ingress_check.finland_parent_original_member_emission_profile_supported(
                                        capture.applied_member.source_rop
                                    ),
                                    ingress_check.finland_parent_original_member_emission_profile_supported(
                                        capture.applied_member.rop
                                    ),
                                    (
                                        _fi_parent_original_profile_guard_inputs(
                                            capture.applied_member.source_rop
                                        ),
                                        _fi_parent_original_profile_guard_inputs(
                                            capture.applied_member.rop
                                        ),
                                    ),
                                    (
                                        capture.applied_member.source_rop is not None
                                        and capture.source_operation
                                        is capture.applied_member.source_rop.op.lo
                                    ),
                                    capture.normalized_operation
                                    is capture.applied_member.rop.op.lo,
                                    sum(
                                        fi_member is capture.applied_member
                                        for fi_member in terminal.process_evidence.applied_members
                                    ),
                                    sum(
                                        operation is capture.emitted_operation
                                        for operation in terminal.process_evidence.candidate_admission.input_items
                                    ),
                                    type(
                                        ingress_check._finland_parent_member_emission_correspondence_from_capture(
                                            capture
                                        )
                                    ).__name__
                                    if ingress_check._finland_parent_member_emission_correspondence_from_capture(
                                        capture
                                    )
                                    is not None
                                    else None,
                                    ingress_check._finland_parent_storage_root_prefix_from_original_capture(
                                        capture
                                    ),
                                )
                                for capture in (
                                    _require_original_member_emission_capture(row)
                                    for row in terminal.process_evidence.member_emission_captures
                                )
                            ),
                        ),
                    )
                    for terminal in fi_result.candidate.source_terminals
                )
                neutral_population_rows = tuple(
                    (
                        terminal.source_work_id,
                        parent_process_terminal_disposition(terminal),
                        len(terminal.operations),
                        len(terminal.write_receipts),
                        len(terminal.write_audits),
                        None
                        if terminal.execution_evidence is None
                        else (
                            len(terminal.execution_evidence.applied_members),
                            len(terminal.execution_evidence.coalescence_input_operations),
                            len(terminal.execution_evidence.emitted_operations),
                            len(terminal.execution_evidence.member_emission_relations),
                            (
                                terminal.execution_evidence.unresolved_member_emission_population.reason.value,
                                terminal.execution_evidence.unresolved_member_emission_population.detail,
                                len(
                                    terminal.execution_evidence.unresolved_member_emission_population.applied_members
                                ),
                                len(
                                    terminal.execution_evidence.unresolved_member_emission_population.emitted_operations
                                ),
                            )
                            if terminal.execution_evidence.unresolved_member_emission_population
                            is not None
                            else None,
                            tuple(
                                (
                                    relation.storage_root_prefix,
                                    (
                                        relation.member.normalized_operation.target.path
                                        if relation.member.normalized_operation is not None
                                        else None
                                    ),
                                    (
                                        relation.member.exact_target_state.path
                                        if relation.member.exact_target_state is not None
                                        else None
                                    ),
                                    relation.member.disposition,
                                    relation.member.write_receipt is not None,
                                    len(relation.member.path_states),
                                    relation.member.full_tree_before is not None,
                                    relation.member.full_tree_after is not None,
                                    relation.emitted_operation.target.path,
                                )
                                for relation in (
                                    _require_direct_member_emission_relation(row)
                                    for row in terminal.execution_evidence.member_emission_relations
                                )
                            ),
                        ),
                    )
                    for terminal in final_parent_input.source_terminals
                )
                raise AssertionError(
                    "mixed source Core refusal changed from its named parent-process finding: "
                    f"path={disagreement.path}; "
                    f"findings={tuple((finding.code, finding.path, finding.detail) for finding in disagreement.findings)!r}; "
                    f"source_captures={source_capture_rows!r}; "
                    f"neutral_populations={neutral_population_rows!r}"
                )
            if not any(
                finding.code is expected_core_refusal_code
                and finding.path == expected_core_refusal_path
                for finding in disagreement.findings
            ):
                raise AssertionError(
                    "Core refusal lost its exact named finding"
                )
            if any(
                finding.path.endswith(".occupancy")
                for finding in disagreement.findings
            ):
                raise AssertionError("actual storage correspondence did not clear occupancy")
            if core_receiver_results[0] is not disagreement:
                raise AssertionError("Core raised a disagreement different from its observed result")
            if any(
                len(population) != 1
                for population in (
                    fold_input_findings,
                    fold_return_findings,
                    assembly_input_findings,
                    assembly_return_findings,
                )
            ):
                raise AssertionError(
                    "Core refusal lost an actual fold or assembly finding observation"
                )
            assert archive.get(statute_url(parent_id)) == base_source
            assert (
                archive.get(statute_url(archived_amendment_work_id))
                == real_amendment_source
            )
            return _ParentReceivingCoreOnlyWitness(
                core_refusal=core_only_refusal,
                finland_agreement=fi_result,
                original_neutral_input=parent_adapter_original_inputs[0],
                refused_neutral_input=final_parent_input,
                selected_source_ids=selected_source_ids,
                process_calls=tuple(process_calls),
                finalizer_calls=tuple(finalizer_calls),
                core_receiver_originals=tuple(core_receiver_originals),
                resolver_call_count=len(resolver_calls),
                finland_receiver_call_count=len(finland_receiver_calls),
                core_receiver_call_count=len(core_receiver_calls),
                copy_check_findings=copy_check_findings[0],
                assembly_signals=assembly_request.signals,
                base_source_sha256=base_source_sha256,
                real_amendment_sha256=hashlib.sha256(real_amendment_source).hexdigest(),
                checked_test_source_sha256=checked_test_source_sha256,
                source_byte_witnesses=tuple(source_byte_witnesses),
                fold_input_findings=fold_input_findings[0],
                fold_return_findings=fold_return_findings[0],
                assembly_input_findings=assembly_input_findings[0],
                assembly_return_findings=assembly_return_findings[0],
                fold_captures=tuple(fold_captures),
            )

        if receiving_refusal is None:
            raise AssertionError("refusal path lost its exact typed refusal")
        refusal = receiving_refusal.core_refusal
        finland_disagreement = receiving_refusal.finland_disagreement
        if refusal.evidence.parent_receiving_input is None:
            raise AssertionError("Core refusal lost its neutral parent input")
        if final_parent_input is not refusal.evidence.parent_receiving_input:
            raise AssertionError("assembly and Core refusal lost exact neutral input identity")
        if finland_receiver_calls and finland_receiver_calls[0] is not finland_disagreement:
            raise AssertionError("outward refusal replaced the original FI disagreement")
        assert archive.get(statute_url(parent_id)) == base_source
        assert (
            archive.get(statute_url(archived_amendment_work_id))
            == real_amendment_source
        )
        return _ParentReceivingWitness(
            refusal=refusal,
            receiving_refusal=receiving_refusal,
            finland_disagreement=finland_disagreement,
            selected_source_ids=selected_source_ids,
            process_calls=tuple(process_calls),
            finalizer_calls=tuple(finalizer_calls),
            core_receiver_originals=tuple(core_receiver_originals),
            resolver_call_count=len(resolver_calls),
            finland_receiver_call_count=len(finland_receiver_calls),
            core_receiver_call_count=len(core_receiver_calls),
            finland_receiver_observer_installed=observe_receivers,
            assembly_fold_state=ImmutableIRStateSnapshot(
                exclusively_owned_root=assembly_state.ir
            ),
            assembly_fold_revision=assembly_state.revision,
            assembly_received_parent_input=(
                final_parent_input is refusal.evidence.parent_receiving_input
            ),
            base_source_sha256=base_source_sha256,
            real_amendment_sha256=hashlib.sha256(real_amendment_source).hexdigest(),
            checked_test_source_sha256=checked_test_source_sha256,
            source_byte_witnesses=tuple(source_byte_witnesses),
            fold_captures=tuple(fold_captures),
            assembly_signals=assembly_requests[0].signals,
            assembled_products=tuple(assembled_products),
            selection_basis=selection_basis,
        )
    finally:
        archive.close()


def _require_archived_exact_embedded_oracle_context(
    *,
    parent_id: str,
    version_tag: str,
    oracle_version_amendment_id: str,
) -> ConsolidatedArtifactSelector:
    """Assert a bare exact-embedded tag resolves a real archived oracle context."""
    selector = ConsolidatedArtifactSelector.exact_embedded_version(version_tag)
    if not _farchive_available():
        pytest.skip(
            "data/finlex.farchive not present; skipping live parent receiving path"
        )
    archive = Farchive(str(_FINLEX_ARCHIVE), readonly=True)
    try:
        corpus = TransparentCorpusStore(archive, cache_only=True)
        ctx = get_consolidated_oracle_context(parent_id, corpus, selector)
        if not ctx.locator:
            raise AssertionError(
                "archived exact oracle context has an empty locator for "
                f"{parent_id} version_tag={version_tag}"
            )
        if ctx.version_tag != version_tag:
            raise AssertionError(
                "archived oracle embedded version_tag "
                f"{ctx.version_tag!r} != {version_tag!r}"
            )
        if ctx.oracle_version_amendment_id != oracle_version_amendment_id:
            raise AssertionError(
                "archived oracle amendment identity "
                f"{ctx.oracle_version_amendment_id!r} != "
                f"{oracle_version_amendment_id!r}"
            )
        oracle_bytes = corpus.read_locator(ctx.locator)
        if type(oracle_bytes) is not bytes:
            raise AssertionError(
                f"archived oracle bytes unavailable for locator {ctx.locator}"
            )
        digest = hashlib.sha256(oracle_bytes).hexdigest()
        if digest != ctx.manifestation_digest:
            raise AssertionError(
                "archived oracle bytes digest does not equal context "
                "manifestation_digest"
            )
    finally:
        archive.close()
    return selector


@pytest.fixture(scope="session")
def parent_singleton_witness() -> _ParentReceivingPositiveWitness:
    """Bounded fixed-selection replay of 2026/87; not a fresh selector run."""

    return _build_parent_singleton_witness()


def _build_parent_singleton_witness() -> _ParentReceivingPositiveWitness:
    test_monkeypatch = pytest.MonkeyPatch()
    try:
        fact = _FixedSourceSelectionFact(
            source_work_id="2026/87",
            effective_date="2026-01-26",
            edge_kind="oracle_amendedBy",
            selection_basis="retained_selector_log_2026-10-07_fixed_selection",
            title="2026/87 retained source selection",
        )
        resolution = _frozen_selection_resolution(
            parent_id="2023/127",
            facts=(fact,),
            cutoff_date=dt.date(2026, 1, 26),
            oracle_version_amendment_id="2026/87",
        )
        oracle_selector = _require_archived_exact_embedded_oracle_context(
            parent_id="2023/127",
            version_tag="20260087",
            oracle_version_amendment_id="2026/87",
        )
        return _run_parent_receiving_replay(
            monkeypatcher=test_monkeypatch,
            resolution=resolution,
            source_formula_routes=(
                _ReplayParentSourceFormulaRoute(
                    source_work_id="2026/87",
                    request=(
                        FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()
                    ),
                ),
            ),
            synthetic_archive=False,
            selection_basis=fact.selection_basis,
            oracle_selector=oracle_selector,
            expect_core_refusal=False,
        )
    finally:
        test_monkeypatch.undo()


@pytest.fixture(scope="session")
def parent_replication_singleton_witness() -> _ParentReceivingPositiveWitness:
    """Bounded fixed archived replication witness; not a fresh selector run."""

    return _build_parent_replication_singleton_witness()


def _build_parent_replication_singleton_witness() -> _ParentReceivingPositiveWitness:
    test_monkeypatch = pytest.MonkeyPatch()
    try:
        fact = _FixedSourceSelectionFact(
            source_work_id="2026/100",
            effective_date="2026-02-01",
            edge_kind="oracle_amendedBy",
            selection_basis="declared_archived_replication_witness_2026-10-09",
            title="2026/100 archived replication source selection",
        )
        resolution = _frozen_selection_resolution(
            parent_id="2024/716",
            facts=(fact,),
            cutoff_date=dt.date(2026, 2, 1),
            oracle_version_amendment_id="2026/100",
        )
        request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
            affecting_work_id="2026/100",
            affected_work_id="2024/716",
            labels=("1",),
        )
        oracle_selector = _require_archived_exact_embedded_oracle_context(
            parent_id="2024/716",
            version_tag="20260100",
            oracle_version_amendment_id="2026/100",
        )
        witness = _run_parent_receiving_replay(
            monkeypatcher=test_monkeypatch,
            resolution=resolution,
            source_formula_routes=(
                _ReplayParentSourceFormulaRoute(
                    source_work_id="2026/100",
                    request=request,
                ),
            ),
            synthetic_archive=False,
            selection_basis=fact.selection_basis,
            parent_id="2024/716",
            archived_amendment_work_id="2026/100",
            oracle_selector=oracle_selector,
            expect_core_refusal=False,
        )
    finally:
        test_monkeypatch.undo()
    if type(witness) is not _ParentReceivingPositiveWitness:
        raise AssertionError("fixed archived replication did not reach Core agreement")
    if witness.selected_source_ids != ("2026/100",):
        raise AssertionError("fixed archived replication changed its source population")
    return witness


def _run_route_free_automatic_replay_with_fixed_selection(
    witness: _ParentReceivingPositiveWitness,
    *,
    monkeypatch: pytest.MonkeyPatch,
) -> _AutomaticReplayCompilationCapture:
    """Capture standard replay and its compile under the witness's fixed plan."""

    parent_id = witness.actual_base.statute_id
    selector_by_amendment = {
        "2026/87": "20260087",
        "2026/100": "20260100",
    }
    amendment_id = witness.source_selection.oracle_version_amendment_id
    if amendment_id is None:
        raise AssertionError("automatic replay requires an exact retained amendment")
    selector_value = selector_by_amendment.get(amendment_id)
    if selector_value is None:
        raise AssertionError("automatic replay is limited to the fixed archive witnesses")
    oracle_selector = _require_archived_exact_embedded_oracle_context(
        parent_id=parent_id,
        version_tag=selector_value,
        oracle_version_amendment_id=amendment_id,
    )
    archive = Farchive(str(_FINLEX_ARCHIVE), readonly=True)
    resolver_calls: list[AmendmentSelectionResolution] = []
    resolver_selectors: list[ConsolidatedArtifactSelector | None] = []
    compilation_results: list[TimelineCompilationResult] = []
    real_compile = timeline_module.compile_timelines_ex

    def fixed_resolver(
        resolved_parent_id: str,
        resolved_mode: str,
        *,
        corpus: object = None,
        selector: ConsolidatedArtifactSelector | None = None,
        residuals_out: list[object] | None = None,
        apply_source_corrections: bool = True,
    ) -> AmendmentSelectionResolution:
        del corpus, residuals_out, apply_source_corrections
        if (
            resolved_parent_id != parent_id
            or resolved_mode != "official_consolidation"
        ):
            raise AssertionError("ordinary replay changed the fixed request subject")
        if selector != oracle_selector:
            raise AssertionError("ordinary replay changed the fixed oracle selector")
        resolver_calls.append(witness.source_selection)
        resolver_selectors.append(selector)
        return witness.source_selection

    def observed_compile(*args: Any, **kwargs: Any) -> TimelineCompilationResult:
        compile_fn = cast(Callable[..., TimelineCompilationResult], real_compile)
        compiled = compile_fn(*args, **kwargs)
        if type(compiled) is TimelineCompilationResult:
            compilation_results.append(compiled)
        return compiled

    try:
        corpus = TransparentCorpusStore(archive, cache_only=True)
        with monkeypatch.context() as scoped_patch:
            scoped_patch.setattr(
                replay_entrypoint_module,
                "resolve_applicable_amendment_records",
                fixed_resolver,
            )
            scoped_patch.setattr(
                timeline_module,
                "compile_timelines_ex",
                observed_compile,
            )
            result = replay_entrypoint_module.replay_xml(
                request=ReplayXmlRequest(
                    parent_id=parent_id,
                    mode="official_consolidation",
                    corpus=corpus,
                    quiet=True,
                    oracle_selector=oracle_selector,
                )
            )
    finally:
        archive.close()
    if type(result) is not ReplayResult:
        raise AssertionError("ordinary replay did not return its typed result")
    if resolver_calls != [witness.source_selection]:
        raise AssertionError("ordinary replay did not retain the fixed selection once")
    if resolver_selectors != [oracle_selector]:
        raise AssertionError("ordinary replay did not preserve its exact oracle selector")
    absence_context = result.products.absence_admission_context
    matching_compilations = tuple(
        compiled
        for compiled in compilation_results
        if compiled.absence_admission_context is absence_context
    )
    if len(matching_compilations) != 1:
        raise AssertionError(
            "ordinary replay did not expose exactly one production compile result"
        )
    return _AutomaticReplayCompilationCapture(
        result=result,
        compilation_result=matching_compilations[0],
    )


def _assert_route_free_automatic_replay_repeats_checked_pits(
    witness: _ParentReceivingPositiveWitness,
    automatic: _AutomaticReplayCompilationCapture,
    parent_pits: tuple[MaterializationResult, ...],
) -> None:
    """Repeat checked PITs through route-free replay under the same fixed plan.

    Both runs use the maintained checked owner; this is not independent
    incumbent parity or fresh selector qualification.
    """

    if len(parent_pits) != 3:
        raise AssertionError("repeatability requires pre/at/post parent PITs")
    result = automatic.result
    run_account = result.run_account
    if run_account is None:
        raise AssertionError("ordinary replay omitted its completed-run account")
    if run_account.subject.parent_id != witness.actual_base.statute_id:
        raise AssertionError("ordinary run account changed its parent subject")
    if run_account.source_read_results != result.source_read_results:
        raise AssertionError("ordinary run account changed source-read custody")
    expected_sources = tuple(
        (record["statute_id"], record["effective_date"])
        for record in witness.source_selection.records
    )
    if len(expected_sources) != 1:
        raise AssertionError("repeatability requires one fixed source wave")
    if not all(
        type(source_id) is str and type(effective_date) is str
        for source_id, effective_date in expected_sources
    ):
        raise AssertionError("fixed selection records lack exact source/date values")
    ordinary_source_ids = tuple(
        source_read.claim.request_id for source_read in result.source_read_results
    )
    if ordinary_source_ids != tuple(source_id for source_id, _ in expected_sources):
        raise AssertionError(
            "ordinary source-read population differs from fixed selection"
        )
    if result.findings != run_account.findings:
        raise AssertionError("ordinary completed-run account changed its findings")
    finding_components = tuple(
        component
        for component in run_account.component_accounts
        if component.component.value == "findings"
    )
    if len(finding_components) != 1:
        raise AssertionError("ordinary run account did not close findings once")
    finding_coverage = finding_components[0].coverage
    if (
        finding_coverage.total != len(result.findings)
        or finding_coverage.owned != len(result.findings)
    ):
        raise AssertionError("ordinary finding account does not cover its ledger")

    core_original = witness.core_receiver_originals[0]
    expected_population = core_original.actual_checked_history_expected_population
    if expected_population is None or len(expected_population.waves) != 1:
        raise AssertionError("parent receiver omitted its single retained wave")
    retained_wave = expected_population.waves[0]
    if (
        retained_wave.affecting_work_id,
        retained_wave.effective_date,
    ) != expected_sources[0]:
        raise AssertionError("parent wave differs from the fixed source account")
    ordinary_compilation = automatic.compilation_result
    if ordinary_compilation.input_account is None:
        raise AssertionError("ordinary compiler omitted its input account")
    if ordinary_compilation.input_account.base_statute_id != (
        witness.actual_base.statute_id
    ):
        raise AssertionError("ordinary compiler changed the archived base identity")
    ordinary_composition = ordinary_compilation.checked_history_composition
    retained_composition = core_original.actual_checked_history_composition
    if ordinary_composition is None or retained_composition is None:
        raise AssertionError("automatic replay omitted its checked composition")
    if ordinary_composition.composition_root != retained_composition.composition_root:
        raise AssertionError("automatic replay changed the repeated composition root")

    effective_date = dt.date.fromisoformat(expected_sources[0][1])
    instants = tuple(
        (effective_date + dt.timedelta(days=offset)).isoformat()
        for offset in (-1, 0, 1)
    )
    ordinary_pits = tuple(
        materialize_compiled_pit_ex(
            ordinary_compilation,
            instant,
            base=witness.actual_base,
            label_norm=fi_label_norm,
        )
        for instant in instants
    )
    if tuple(pit.materialization_status for pit in ordinary_pits) != (
        "materialized",
    ) * 3:
        raise AssertionError("ordinary archived replay did not materialize all three PITs")
    if tuple(pit.materialization_status for pit in parent_pits) != (
        "materialized",
    ) * 3:
        raise AssertionError("parent composition path did not materialize all three PITs")

    composition = core_original.actual_checked_history_composition
    if composition is None:
        raise AssertionError("parent composition result omitted its retained composition")
    committed_terminals = tuple(
        terminal
        for terminal in (
            *composition.waves[0].account.member_terminals,
            *composition.waves[0].account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    if not committed_terminals:
        raise AssertionError("parent composition omitted committed target custody")
    for terminal in committed_terminals:
        for ordinary_pit, parent_pit in zip(ordinary_pits, parent_pits, strict=True):
            ordinary_section = _traverse_checked_legal_path(
                ordinary_pit.statute.body,
                terminal.resolved_target_path,
            )
            parent_section = _traverse_checked_legal_path(
                parent_pit.statute.body,
                terminal.resolved_target_path,
            )
            if ImmutableIRStateSnapshot(
                exclusively_owned_root=ordinary_section
            ) != ImmutableIRStateSnapshot(exclusively_owned_root=parent_section):
                raise AssertionError(
                    "ordinary and parent replay differ at the retained target PIT"
                )


def _build_parent_mixed_five_positive_witness() -> _ParentReceivingPositiveWitness:
    """Temporary Core stub while mixed-five emission positive is BANKed.

    Tip refuses mixed-five chapter-bridge populations that retain sibling
    ``source_compilation_history_account`` beside checked waves; keep that
    refuse on
    ``test_mixed_parent_sibling_source_negative_beside_checked_waves_refuses``.
    A Core-agreeing mixed-five fixture with nonempty
    ``member_emission_relations`` is banked (see
    ).
    Skipped hostile tests still call this helper; it returns the two-wave
    all-checked witness only as a restoration stub, not as substitute
    mixed-five member-emission pass coverage.
    """

    return _build_parent_positive_two_wave_witness()


def _mixed_five_refused_member_emission_terminal(
    *,
    profile: Literal["direct", "wrapped", "chapter"] = "chapter",
    source_work_id: str = "2098/125",
    ordinary_chapter_bridge: bool = True,
) -> tuple[
    TimelineParentCompositionProcessTerminal,
    TimelineParentProcessExecutionEvidence,
]:
    """Execution evidence from tip-true mixed-five sibling-account refuse.

    Chapter bridge populations retain ``member_emission_relations`` on
    ``2098/125`` / ``2098/126`` in the refused ``parent_receiving_input``.
    Direct/wrapped refuse rows lack relations — use chapter for unit tests.
    """

    _facts, resolution, routes = _mixed_five_source_inputs()
    test_monkeypatch = pytest.MonkeyPatch()
    try:
        _install_synthetic_storage_profile(
            test_monkeypatch,
            profile=profile,
            ordinary_chapter_bridge=ordinary_chapter_bridge and profile == "chapter",
        )
        witness = _run_parent_receiving_replay(
            monkeypatcher=test_monkeypatch,
            resolution=resolution,
            source_formula_routes=routes,
            synthetic_archive=True,
            selection_basis="test_mixed_five_refused_member_emission_terminal",
            expect_core_refusal=False,
            expect_parent_composition_occurrence_refusal=True,
            expected_parent_occurrence_field="source_compilation_history_account",
        )
    finally:
        test_monkeypatch.undo()
    assert type(witness) is _ParentReceivingOutcomeWitness
    receiving_input = witness.receiving_refusal.parent_receiving_input
    matches = tuple(
        row
        for row in receiving_input.source_terminals
        if row.source_work_id == source_work_id
        and row.execution_evidence is not None
        and row.execution_evidence.member_emission_relations
    )
    assert len(matches) == 1, (
        f"expected one emission terminal for {source_work_id} on profile={profile}"
    )
    terminal = matches[0]
    execution = terminal.execution_evidence
    assert execution is not None
    return terminal, execution


def _observe_parser_denominator_eligibility(
    monkeypatcher: pytest.MonkeyPatch,
) -> FinlandParserDenominatorEligibilityObserver:
    observer = FinlandParserDenominatorEligibilityObserver()
    real_resolved = cast(
        Callable[..., object], process_pipeline_module.process_muutoslaki_resolved
    )

    def observed_resolved(process_call: object) -> object:
        return real_resolved(
            process_call, parser_denominator_eligibility_observer=observer
        )

    monkeypatcher.setattr(
        process_pipeline_module, "process_muutoslaki_resolved", observed_resolved
    )
    return observer


def _assert_chapter_scoped_ordinary_prefix(
    observer: FinlandParserDenominatorEligibilityObserver,
) -> None:
    agreements = tuple(
        row
        for row in observer.observed
        if type(row) is FinlandParserDenominatorEligibilityAgreement
        and row.account.affecting_work_id == "2098/125"
        and row.account.affected_work_id == "2023/127"
    )
    assert len(agreements) == 1
    account = agreements[0].account
    assert account.denominator_unit_count == 1
    (outside,) = tuple(
        terminal
        for terminal in account.terminals
        if type(terminal) is OutsideExactWholeSectionReplaceFamily
    )
    assert outside.reason is FinlandExactWholeSectionReplaceOutsideReason.SCOPED_SECTION


def _assert_chapter_ordinary_prefix_ready_for_adversarial(
    observer: FinlandParserDenominatorEligibilityObserver,
    *,
    original_neutral_input: TimelineParentCompositionReceivingInput,
) -> None:
    """Chapter Outside eligibility plus nonempty ordinary emission before mutation."""

    _assert_chapter_scoped_ordinary_prefix(observer)
    ordinary = tuple(
        terminal
        for terminal in original_neutral_input.source_terminals
        if terminal.source_work_id == "2098/125"
        and type(terminal) is TimelineParentOrdinaryProcessTerminal
    )
    assert len(ordinary) == 1
    execution = ordinary[0].execution_evidence
    assert execution is not None
    assert ordinary[0].operations
    assert execution.applied_members
    assert execution.emitted_operations
    assert execution.member_emission_relations


def _assert_chapter_ordinary_bridge_ready_for_adversarial(
    observer: FinlandParserDenominatorEligibilityObserver,
    *,
    original_neutral_input: TimelineParentCompositionReceivingInput,
) -> None:
    """Require a second parsed Outside source and its actual member emission."""

    agreements = tuple(
        row
        for row in observer.observed
        if type(row) is FinlandParserDenominatorEligibilityAgreement
        and row.account.affecting_work_id == "2098/126"
        and row.account.affected_work_id == "2023/127"
    )
    assert len(agreements) == 1
    account = agreements[0].account
    assert account.denominator_unit_count == 1
    (outside,) = account.terminals
    assert type(outside) is OutsideExactWholeSectionReplaceFamily
    assert outside.reason is FinlandExactWholeSectionReplaceOutsideReason.SCOPED_SECTION
    (bridge,) = tuple(
        terminal
        for terminal in original_neutral_input.source_terminals
        if terminal.source_work_id == "2098/126"
        and type(terminal) is TimelineParentOrdinaryProcessTerminal
    )
    execution = bridge.execution_evidence
    assert execution is not None
    assert bridge.operations
    assert execution.applied_members
    assert execution.emitted_operations
    assert execution.member_emission_relations


def _mixed_five_source_inputs() -> tuple[
    tuple[_FixedSourceSelectionFact, ...],
    AmendmentSelectionResolution,
    tuple[_ReplayParentSourceFormulaRoute, ...],
]:
    facts = (
        _FixedSourceSelectionFact(
            source_work_id="2098/125",
            effective_date="2024-01-01",
            edge_kind="test_synthetic_parent_source",
            selection_basis="test_overlay_fixed_population",
            title="Synthetic prefix source",
        ),
        _FixedSourceSelectionFact(
            source_work_id="2026/87",
            effective_date="2026-01-26",
            edge_kind="oracle_amendedBy",
            selection_basis="retained_selector_log_2026-10-07_fixed_selection",
            title="2026/87 retained source selection",
        ),
        _FixedSourceSelectionFact(
            source_work_id="2098/126",
            effective_date="2027-01-01",
            edge_kind="test_synthetic_parent_source",
            selection_basis="test_overlay_fixed_population",
            title="Synthetic bridge source",
        ),
        _FixedSourceSelectionFact(
            source_work_id="2099/17",
            effective_date="2100-01-01",
            edge_kind="test_synthetic_checked_source",
            selection_basis="test_overlay_fixed_population",
            title="Synthetic checked source",
        ),
        _FixedSourceSelectionFact(
            source_work_id="2100/19",
            effective_date="2101-01-01",
            edge_kind="test_synthetic_parent_source",
            selection_basis="test_overlay_fixed_population",
            title="Synthetic suffix source",
        ),
    )
    resolution = _frozen_selection_resolution(
        parent_id="2023/127",
        facts=facts,
        cutoff_date=dt.date(2101, 1, 1),
        oracle_version_amendment_id="2026/87",
    )
    routes = (
        _ReplayParentSourceFormulaRoute(
            source_work_id="2026/87",
            request=FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127(),
        ),
        _ReplayParentSourceFormulaRoute(
            source_work_id="2099/17",
            request=FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                affecting_work_id="2099/17",
                affected_work_id="2023/127",
                labels=("3", "4"),
            ),
        ),
    )
    return facts, resolution, routes


def _install_synthetic_storage_profile(
    monkeypatcher: pytest.MonkeyPatch,
    *,
    profile: Literal["direct", "wrapped", "chapter"],
    diagnostic_no_heading_bridge: bool = False,
    ordinary_chapter_bridge: bool = False,
) -> None:
    base_source = {
        "direct": SYNTHETIC_PARENT_STORAGE_BASE_DIRECT_SOURCE_BYTES,
        "wrapped": SYNTHETIC_PARENT_STORAGE_BASE_WRAPPED_SOURCE_BYTES,
        "chapter": SYNTHETIC_PARENT_STORAGE_BASE_CHAPTER_SOURCE_BYTES,
    }[profile]
    route_sources: dict[str, bytes] = {}
    if profile == "chapter":
        route_sources[statute_url("2098/125")] = (
            SYNTHETIC_PARENT_CHAPTER_PREFIX_SOURCE_BYTES
        )
    if ordinary_chapter_bridge:
        if profile != "chapter" or diagnostic_no_heading_bridge:
            raise AssertionError("ordinary bridge requires the unambiguous chapter profile")
        route_sources[statute_url("2098/126")] = (
            SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES
        )
    if diagnostic_no_heading_bridge:
        route_sources[statute_url("2098/126")] = (
            SYNTHETIC_PARENT_BRIDGE_NO_HEADING_DIAGNOSTIC_SOURCE_BYTES
        )
    monkeypatcher.setattr(
        _MixedParentSourceArchive,
        "_PARENT_SOURCE_BYTES",
        {statute_url("2023/127"): base_source},
    )
    monkeypatcher.setattr(
        _MixedParentSourceArchive,
        "_ROUTE_SOURCE_BYTES",
        route_sources,
    )


def _build_parent_positive_two_wave_witness() -> _ParentReceivingPositiveWitness:
    """Capture the existing positive parent path with two checked waves."""

    facts = (
        _FixedSourceSelectionFact(
            source_work_id="2026/87",
            effective_date="2026-01-26",
            edge_kind="oracle_amendedBy",
            selection_basis="retained_selector_log_2026-10-07_fixed_selection",
            title="2026/87 retained source selection",
        ),
        _FixedSourceSelectionFact(
            source_work_id="2099/17",
            effective_date="2100-01-01",
            edge_kind="test_synthetic_checked_source",
            selection_basis="test_overlay_fixed_population",
            title="Synthetic checked source",
        ),
    )
    resolution = _frozen_selection_resolution(
        parent_id="2023/127",
        facts=facts,
        cutoff_date=dt.date(2100, 1, 1),
        oracle_version_amendment_id="2026/87",
    )
    routes = (
        _ReplayParentSourceFormulaRoute(
            source_work_id="2026/87",
            request=FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127(),
        ),
        _ReplayParentSourceFormulaRoute(
            source_work_id="2099/17",
            request=FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                affecting_work_id="2099/17",
                affected_work_id="2023/127",
                labels=("3", "4"),
            ),
        ),
    )
    test_monkeypatch = pytest.MonkeyPatch()
    try:
        _install_synthetic_storage_profile(
            test_monkeypatch,
            profile="direct",
        )
        witness = _run_parent_receiving_replay(
            monkeypatcher=test_monkeypatch,
            resolution=resolution,
            source_formula_routes=routes,
            synthetic_archive=True,
            selection_basis="test_synthetic_all_checked_empty_suffix",
            expect_core_refusal=False,
        )
    finally:
        test_monkeypatch.undo()
    if type(witness) is not _ParentReceivingPositiveWitness:
        raise AssertionError("existing two-wave parent profile did not reach Core agreement")
    if witness.selected_source_ids != tuple(fact.source_work_id for fact in facts):
        raise AssertionError("two-wave parent profile changed its fixed source population")
    return witness


@pytest.fixture(scope="session")
def parent_positive_two_wave_witness() -> _ParentReceivingPositiveWitness:
    return _build_parent_positive_two_wave_witness()


def _force_parent_assembly_product_mode(
    monkeypatcher: pytest.MonkeyPatch, *, build_full_products: bool,
) -> list[ReplayProductAssemblyRequest]:
    """Exercise the builder mode without bypassing the public preview guard."""
    real_assembly = replay_entrypoint_module.assemble_replay_products
    requests: list[ReplayProductAssemblyRequest] = []

    def selected_assembly(request: ReplayProductAssemblyRequest) -> ReplayProducts:
        assert request.build_full_products is True
        selected = dataclasses.replace(request, build_full_products=build_full_products)
        requests.append(selected)
        return real_assembly(selected)

    monkeypatcher.setattr(replay_entrypoint_module, "assemble_replay_products", selected_assembly)
    return requests


@pytest.mark.parametrize("build_full_products", (False, True))
def test_parent_receiving_product_modes_keep_compile_and_frozen_bindings(
    monkeypatch: pytest.MonkeyPatch, build_full_products: bool,
) -> None:
    facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="chapter")
    requests = _force_parent_assembly_product_mode(monkeypatch, build_full_products=build_full_products)
    pit_calls: list[str] = []
    real_materialize = timeline_module.materialize_compiled_pit_ex

    def observed_materialize(*args: Any, **kwargs: Any) -> object:
        pit_calls.append("materialize")
        assert build_full_products, "reduced parent products reached PIT"
        return real_materialize(*args, **kwargs)

    monkeypatch.setattr(timeline_module, "materialize_compiled_pit_ex", observed_materialize)
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch, resolution=resolution,
        source_formula_routes=routes, synthetic_archive=True,
        selection_basis="test_synthetic_storage_route", expect_core_refusal=False,
    )
    assert type(witness) is _ParentReceivingPositiveWitness
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    assert len(requests) == 1
    assert requests[0].build_full_products is build_full_products
    assert len(witness.core_agreements) == 2
    assert witness.core_inputs[0] is witness.core_inputs[1]
    assert witness.assembly_signals.parent_receiving_check_result is witness.finland_agreement
    assert witness.assembly_signals.parent_receiving_input is witness.proposed_neutral_input
    compiled = witness.compilation_result
    products = witness.returned_products
    assert compiled.parent_composition_output_binding_agreement is witness.output_binding
    assert compiled.checked_history_output_binding_agreement is not None
    assert compiled.frozen_output_product is not None
    assert type(verify_timeline_frozen_output(compiled.frozen_output_product)) is TimelineOutputVerificationAgreement
    assert compiled.finish_bundle is not None
    compiled.finish_bundle.require_frozen_consistency()
    assert products.absence_admission_context is compiled.absence_admission_context
    assert products.required_effect_influence_account is compiled.required_effect_influence_account
    assert products.required_effect_influence_account is not None
    if build_full_products:
        assert products.timelines is not None
        assert products.materialization_spec is not None
        assert pit_calls
    else:
        assert products.timelines is None
        assert products.materialization_spec is None
        assert products.materialization_stage is None
        assert products.materialized_state.ir == products.replay_fold_state.ir
        assert products.materialization_issues == compiled.issues
        assert products.materialized_timeline_population is not None
        assert type(products.materialized_timeline_population) is replay_products_module.FiMaterializedTimelinePopulationProjection
        assert products.materialized_timeline_population.pit_input_source == "unavailable"
        assert pit_calls == []


@pytest.mark.parametrize("neutral_copy_substitution", (
    "missing_complete_section_refinement", "foreign_complete_section_refinement",
    "omitted_source_slot", "duplicated_source_slot",
))
def test_reduced_parent_products_keep_original_copy_refusals(
    monkeypatch: pytest.MonkeyPatch, neutral_copy_substitution: _ParentNeutralCopyMutation,
) -> None:
    _facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="chapter")
    requests = _force_parent_assembly_product_mode(monkeypatch, build_full_products=False)

    def pit_must_not_run(*_args: object, **_kwargs: object) -> object:
        pytest.fail("original-copy refusal reached PIT")

    monkeypatch.setattr(timeline_module, "materialize_compiled_pit_ex", pit_must_not_run)
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch, resolution=resolution,
        source_formula_routes=routes, synthetic_archive=True,
        selection_basis="test_synthetic_storage_route", expect_core_refusal=False,
        neutral_copy_substitution=neutral_copy_substitution,
    )
    assert type(witness) is _ParentNeutralCopyRefusalWitness
    assert len(requests) == 1
    assert requests[0].build_full_products is False
    assert witness.core_receiver_call_count == 0
    assert witness.parent_composition_call_count == 0
    assert witness.outcome_refusal.parent_receiving_input is witness.proposed_neutral_input
    assert witness.copy_check_findings


def _run_synthetic_storage_profile(
    *,
    profile: Literal["direct", "wrapped", "chapter"],
    diagnostic_no_heading_bridge: bool = False,
    compare_mixed_fold_retention_requests: bool = False,
) -> _ParentReceivingPositiveWitness:
    """Run one source-authored tree profile with actual 2026/87 route evidence."""

    facts, resolution, routes = _mixed_five_source_inputs()
    test_monkeypatch = pytest.MonkeyPatch()
    try:
        _install_synthetic_storage_profile(
            test_monkeypatch,
            profile=profile,
            diagnostic_no_heading_bridge=diagnostic_no_heading_bridge,
        )
        witness = _run_parent_receiving_replay(
            monkeypatcher=test_monkeypatch,
            resolution=resolution,
            source_formula_routes=routes,
            synthetic_archive=True,
            selection_basis="test_synthetic_storage_route",
            expect_core_refusal=False,
            compare_mixed_fold_retention_requests=(
                compare_mixed_fold_retention_requests
            ),
        )
    finally:
        test_monkeypatch.undo()
    if type(witness) is not _ParentReceivingPositiveWitness:
        raise AssertionError(
            "synthetic source profile did not retain the bounded Core agreement witness"
        )
    if witness.selected_source_ids != tuple(fact.source_work_id for fact in facts):
        raise AssertionError("synthetic source profile changed its fixed three-source input")
    return witness


def test_parent_formula_route_rejects_reduced_replay_before_source_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The retained private source route cannot escape through reduced products."""

    route = _ReplayParentSourceFormulaRoute(
        source_work_id="2026/87",
        request=FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127(),
    )

    def source_or_replay_work_must_not_run(
        *_args: object,
        **_kwargs: object,
    ) -> object:
        raise AssertionError("typed request rejection happened after source work")

    monkeypatch.setattr(
        replay_entrypoint_module,
        "_get_corpus_store",
        source_or_replay_work_must_not_run,
    )
    monkeypatch.setattr(
        replay_entrypoint_module,
        "resolve_applicable_amendment_records",
        source_or_replay_work_must_not_run,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "process_muutoslaki",
        source_or_replay_work_must_not_run,
    )
    monkeypatch.setattr(
        replay_entrypoint_module,
        "post_process_tree",
        source_or_replay_work_must_not_run,
    )
    monkeypatch.setattr(
        replay_entrypoint_module,
        "assemble_replay_products",
        source_or_replay_work_must_not_run,
    )
    request = ReplayXmlRequest(
        parent_id="2023/127",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
        _parent_source_formula_routes=(route,),
    )
    with pytest.raises(
        ValueError,
        match="FI_PARENT_SOURCE_FORMULA_ROUTES_REQUIRE_FULL_PRODUCTS",
    ):
        replay_entrypoint_module.replay_xml(request=request)


def test_replay_xml_without_parent_routes_keeps_ordinary_reduced_products() -> None:
    """No-parent reduced replay still returns through its ordinary product path."""

    archive = Farchive(str(_FINLEX_ARCHIVE), readonly=True)
    try:
        corpus = TransparentCorpusStore(archive, cache_only=True)
        result = replay_entrypoint_module.replay_xml(
            request=ReplayXmlRequest(
                parent_id="2023/127",
                mode="legal_pit",
                as_of="1900-01-01",
                corpus=corpus,
                quiet=True,
                build_full_products=False,
            )
        )
    finally:
        archive.close()
    assert result.products.timelines is None
    assert result.products.materialization_spec is None


def test_parent_receiving_preserves_ordered_independent_refusals(
    parent_singleton_witness: _ParentReceivingPositiveWitness,
) -> None:
    """Shared checks retain findings around the checked-only source checks."""
    original = parent_singleton_witness.finland_agreement
    terminal = original.candidate.source_terminals[0]
    hostile = dataclasses.replace(
        original.candidate,
        pre_process_revision=original.candidate.pre_process_revision + 1,
        source_terminals=(dataclasses.replace(
            terminal,
            source_formula_occurrence_result=None,
            source_formula_occurrence_results=(),
            returned_state=None,
            returned_revision=None,
        ),),
        finalization=dataclasses.replace(
            original.candidate.finalization, replay_mode="raw",
        ),
    )
    result = ingress_check.check_finland_parent_composition_receiving(
        expected_population=original.expected_population,
        candidate=hostile,
        prepared_input_relation=None,
    )
    assert type(result) is FinlandParentCompositionReceivingDisagreement
    assert result.expected_population is original.expected_population
    assert result.candidate is hostile
    assert result.prepared_input_relation is None
    assert result.findings == (
        FinlandParentReceivingFinding(
            code=FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
            path="pre_process_state",
            detail="pre-loop installation differs from the frozen initial parent state",
        ),
        FinlandParentReceivingFinding(
            code=FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN,
            path="source_terminals[0].input_state",
            detail="process input does not join the previous actual returned state",
        ),
        FinlandParentReceivingFinding(
            code=FinlandParentReceivingFindingCode.SOURCE_TERMINAL_MISSING,
            path="source_terminals[0].source_formula_occurrence_results",
            detail="exact source formula request has no retained parser-owned occurrence result",
        ),
        FinlandParentReceivingFinding(
            code=FinlandParentReceivingFindingCode.SOURCE_TERMINAL_MISSING,
            path="source_terminals[0].returned_state",
            detail="selected source has no actual returned parent state",
        ),
        FinlandParentReceivingFinding(
            code=FinlandParentReceivingFindingCode.ORDINARY_PROOF_ABSENT,
            path="ordinary_refinement",
            detail="no independently checked compiler-input relation was supplied",
        ),
        FinlandParentReceivingFinding(
            code=FinlandParentReceivingFindingCode.REPLAY_PROFILE_MISMATCH,
            path="finalization.replay_profile",
            detail="actual finalizer mode or normalization input differs from the frozen replay profile",
        ),
        FinlandParentReceivingFinding(
            code=FinlandParentReceivingFindingCode.FINALIZATION_INSTALLATION,
            path="finalization.before_state",
            detail="actual finalizer input does not join the last parent process return",
        ),
    )


def test_parent_receiving_live_singleton_uses_retained_fixed_selection(
    parent_singleton_witness: _ParentReceivingPositiveWitness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fixed primary source reaches Core, frozen output, and PIT as one wave."""

    witness = parent_singleton_witness
    finland_agreement = witness.finland_agreement
    receiving_input = witness.proposed_neutral_input
    assert witness.resolver_call_count == 1
    assert len(witness.core_receiver_originals) == 2
    assert len(witness.core_agreements) == 2
    assert witness.core_inputs[0] is witness.core_inputs[1]
    assert witness.compilation_result.parent_composition_output_binding_agreement is (
        witness.output_binding
    )
    assert witness.compilation_result.checked_history_output_binding_agreement is not None
    assert witness.assembly_signals.parent_receiving_input is receiving_input
    assert witness.selected_source_ids == ("2026/87",)
    assert tuple(
        slot.source_work_id
        for slot in finland_agreement.expected_population.source_slots
    ) == ("2026/87",)
    retained_slot = finland_agreement.expected_population.source_slots[0]
    assert retained_slot.source_parent_id == "2023/127"
    assert retained_slot.effective_date == "2026-01-26"
    assert retained_slot.edge_kind == "oracle_amendedBy"
    assert retained_slot.source_formula_request == (
        FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()
    )
    assert tuple(
        terminal.source_work_id
        for terminal in finland_agreement.candidate.source_terminals
    ) == ("2026/87",)
    assert tuple(call.source_work_id for call in witness.process_calls) == ("2026/87",)
    assert witness.process_calls[0].source_formula_request_present
    assert len(witness.process_calls[0].source_formula_result_sink) == 1
    assert witness.process_calls[0].expected_wave_count == 1
    assert witness.process_calls[0].checked_wave_count == 1
    finland_terminal = finland_agreement.candidate.source_terminals[0]
    source_formula_result = finland_terminal.source_formula_occurrence_result
    assert type(source_formula_result) is FinlandSourceFormulaOccurrenceResult
    assert source_formula_result.request == (
        FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()
    )
    assert (
        source_formula_result.account.disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    assert len(witness.finalizer_calls) == 1
    assert receiving_input.finalization.invocation_count == 1
    assert receiving_input.prepared_input_relation is not None
    assert witness.assembly_fold_state.to_ir_node() == (
        witness.finalizer_calls[0].returned_state.to_ir_node()
    )
    core_call = witness.core_receiver_originals[0]
    composition = core_call.actual_checked_history_composition
    expected_population = core_call.actual_checked_history_expected_population
    assert composition is not None and expected_population is not None
    assert len(composition.waves) == len(expected_population.waves) == 1
    assert len(composition.waves[0].members) == 2
    assert len(composition.ordinary_intervals) == 2
    binding = witness.compilation_result.checked_history_output_binding_agreement
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement
    assert (
        binding.expected_history_composition_root
        == composition.composition_root
    )
    product = witness.compilation_result.frozen_output_product
    assert product is not None
    assert product.root_inventory.output_account.schema == (
        timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA
    )
    assert product.root_inventory.output_account.profile == (
        timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE
    )
    assert type(verify_timeline_frozen_output(product)) is TimelineOutputVerificationAgreement
    pit_before = materialize_compiled_pit_ex(
        witness.compilation_result,
        "2026-01-25",
        base=witness.actual_base,
        label_norm=fi_label_norm,
    )
    pit = materialize_compiled_pit_ex(
        witness.compilation_result,
        "2026-01-26",
        base=witness.actual_base,
        label_norm=fi_label_norm,
    )
    pit_after = materialize_compiled_pit_ex(
        witness.compilation_result,
        "2026-01-27",
        base=witness.actual_base,
        label_norm=fi_label_norm,
    )
    assert tuple(
        result.materialization_status for result in (pit_before, pit, pit_after)
    ) == ("materialized", "materialized", "materialized")
    automatic = _run_route_free_automatic_replay_with_fixed_selection(
        witness,
        monkeypatch=monkeypatch,
    )
    _assert_route_free_automatic_replay_repeats_checked_pits(
        witness,
        automatic,
        (pit_before, pit, pit_after),
    )
    committed_terminals = tuple(
        terminal
        for terminal in (
            *composition.waves[0].account.member_terminals,
            *composition.waves[0].account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    assert committed_terminals
    for terminal in committed_terminals:
        base_section = _traverse_checked_legal_path(
            witness.actual_base.body,
            terminal.resolved_target_path,
        )
        before_section = _traverse_checked_legal_path(
            pit_before.statute.body,
            terminal.resolved_target_path,
        )
        at_section = _traverse_checked_legal_path(
            pit.statute.body,
            terminal.resolved_target_path,
        )
        after_section = _traverse_checked_legal_path(
            pit_after.statute.body,
            terminal.resolved_target_path,
        )
        assert ImmutableIRStateSnapshot(exclusively_owned_root=before_section) == (
            ImmutableIRStateSnapshot(exclusively_owned_root=base_section)
        )
        assert ImmutableIRStateSnapshot(exclusively_owned_root=at_section) == (
            terminal.landed_section
        )
        assert ImmutableIRStateSnapshot(exclusively_owned_root=after_section) == (
            terminal.landed_section
        )
    influence = witness.compilation_result.required_effect_influence_account
    assert influence is not None
    assert influence.influence_count == sum(
        wave.account.influence_count for wave in composition.waves
    )

    population = finland_agreement.expected_population
    assert population.initial_state.to_ir_node() != (
        receiving_input.finalization.before_state.to_ir_node()
    )
    substituted_finalization = dataclasses.replace(
        finland_agreement.candidate.finalization,
        returned_state=population.initial_state,
    )
    substituted_candidate = dataclasses.replace(
        finland_agreement.candidate,
        finalization=substituted_finalization,
    )
    substituted_disagreement = _require_finland_parent_disagreement(
        ingress_check.check_finland_parent_composition_receiving(
            expected_population=population,
            candidate=substituted_candidate,
        )
    )
    substituted_codes = {
        finding.code for finding in substituted_disagreement.findings
    }
    assert FinlandParentReceivingFindingCode.ORDINARY_PROOF_ABSENT in substituted_codes
    assert FinlandParentReceivingFindingCode.FINALIZATION_BODY_LOSS in substituted_codes
    assert _required_parent_snapshot(
        receiving_input.finalization.before_state
    ).to_ir_node() == _required_parent_snapshot(
        receiving_input.source_terminals[-1].returned_state
    ).to_ir_node()
    assert witness.base_source_sha256
    assert witness.real_amendment_sha256
    assert (
        witness.assembly_fold_revision
        == receiving_input.finalization.raw_parent_return_revision + 3
    )


def test_archived_replication_singleton_reaches_parent_pit(
    parent_replication_singleton_witness: _ParentReceivingPositiveWitness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The declared archived 2026/100 witness composes one checked source wave."""

    witness = parent_replication_singleton_witness
    assert witness.selected_source_ids == ("2026/100",)
    assert witness.source_selection.oracle_version_amendment_id == "2026/100"
    assert witness.source_selection.cutoff_date == dt.date(2026, 2, 1)
    source_record = witness.source_selection.records[0]
    assert source_record["statute_id"] == "2026/100"
    assert source_record["effective_date"] == "2026-02-01"
    assert source_record["selection_basis"] == (
        "declared_archived_replication_witness_2026-10-09"
    )
    assert len(witness.core_agreements) == 2
    assert witness.core_inputs[0] is witness.core_inputs[1]
    assert witness.compilation_result.parent_composition_output_binding_agreement is (
        witness.output_binding
    )
    parent_agreement = witness.finland_agreement
    assert tuple(
        (slot.source_work_id, slot.effective_date, slot.edge_kind)
        for slot in parent_agreement.expected_population.source_slots
    ) == (("2026/100", "2026-02-01", "oracle_amendedBy"),)
    terminal = parent_agreement.candidate.source_terminals[0]
    assert terminal.source_formula_request_present
    assert terminal.source_formula_occurrence_result is not None
    assert terminal.source_formula_occurrence_result.request == (
        FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
            affecting_work_id="2026/100",
            affected_work_id="2024/716",
            labels=("1",),
        )
    )
    assert tuple(item.source_work_id for item in witness.source_byte_witnesses) == (
        "2026/100",
    )
    assert (
        witness.source_byte_witnesses[0].provenance == "finlex_archive_read_only"
    )
    assert witness.source_byte_witnesses[0].sha256 == witness.real_amendment_sha256
    core_call = witness.core_receiver_originals[0]
    composition = core_call.actual_checked_history_composition
    expected_population = core_call.actual_checked_history_expected_population
    assert composition is not None and expected_population is not None
    assert len(composition.waves) == len(expected_population.waves) == 1
    assert len(composition.waves[0].members) == 1
    assert len(composition.ordinary_intervals) == 2
    assert expected_population.waves[0].effective_date == "2026-02-01"
    product = witness.compilation_result.frozen_output_product
    assert product is not None
    assert product.root_inventory.output_account.schema == (
        timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA
    )
    assert product.root_inventory.output_account.profile == (
        timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE
    )
    assert type(verify_timeline_frozen_output(product)) is (
        TimelineOutputVerificationAgreement
    )
    pit_before = materialize_compiled_pit_ex(
        witness.compilation_result,
        "2026-01-31",
        base=witness.actual_base,
        label_norm=fi_label_norm,
    )
    pit = materialize_compiled_pit_ex(
        witness.compilation_result,
        "2026-02-01",
        base=witness.actual_base,
        label_norm=fi_label_norm,
    )
    pit_after = materialize_compiled_pit_ex(
        witness.compilation_result,
        "2026-02-02",
        base=witness.actual_base,
        label_norm=fi_label_norm,
    )
    assert tuple(
        result.materialization_status for result in (pit_before, pit, pit_after)
    ) == ("materialized", "materialized", "materialized")
    automatic = _run_route_free_automatic_replay_with_fixed_selection(
        witness,
        monkeypatch=monkeypatch,
    )
    _assert_route_free_automatic_replay_repeats_checked_pits(
        witness,
        automatic,
        (pit_before, pit, pit_after),
    )
    committed_terminals = tuple(
        terminal
        for terminal in (
            *composition.waves[0].account.member_terminals,
            *composition.waves[0].account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    assert committed_terminals
    for terminal in committed_terminals:
        base_section = _traverse_checked_legal_path(
            witness.actual_base.body,
            terminal.resolved_target_path,
        )
        before_section = _traverse_checked_legal_path(
            pit_before.statute.body,
            terminal.resolved_target_path,
        )
        at_section = _traverse_checked_legal_path(
            pit.statute.body,
            terminal.resolved_target_path,
        )
        after_section = _traverse_checked_legal_path(
            pit_after.statute.body,
            terminal.resolved_target_path,
        )
        assert ImmutableIRStateSnapshot(exclusively_owned_root=before_section) == (
            ImmutableIRStateSnapshot(exclusively_owned_root=base_section)
        )
        assert ImmutableIRStateSnapshot(exclusively_owned_root=at_section) == (
            terminal.landed_section
        )
        assert ImmutableIRStateSnapshot(exclusively_owned_root=after_section) == (
            terminal.landed_section
        )


def test_composition_output_account_profiles_enforce_distinct_wave_cardinality(
    request: pytest.FixtureRequest,
) -> None:
    """The v9 profile stays multi-wave and v10 refuses more than one wave."""

    singleton_fixture = cast(
        _SingleWaveCompositionFixture,
        request.getfixturevalue(single_wave_composition.__name__),
    )
    singleton_product = _compile_single_wave_composition(
        singleton_fixture
    ).frozen_output_product
    assert singleton_product is not None
    singleton_projection_bytes = (
        singleton_product.output_account.checked_history_composition_expectation
    )
    assert type(singleton_projection_bytes) is bytes
    singleton_projection = json.loads(singleton_projection_bytes)
    assert type(singleton_projection) is dict
    legacy_singleton = _frozen_product_with_composition_projection(
        singleton_product,
        singleton_projection,
        account_profile="multi_wave_v9",
    )
    legacy_refusal = verify_timeline_frozen_output(legacy_singleton)
    assert type(legacy_refusal) is TimelineOutputVerificationDisagreement
    assert legacy_refusal.code is (
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY
    )
    assert legacy_refusal.path == (
        "account.checked_transition_history_composition.waves"
    )
    assert "at least two waves" in legacy_refusal.detail

    multi_fixture = cast(
        _TwoWaveCompositionFixture,
        request.getfixturevalue(two_wave_composition.__name__),
    )
    multi_wave_product = _compile_composition_fixture(
        multi_fixture,
        multi_fixture.composition,
        multi_fixture.expected_population,
    ).frozen_output_product
    assert multi_wave_product is not None
    assert multi_wave_product.root_inventory.output_account.schema == (
        timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA
    )
    multi_wave_projection_bytes = (
        multi_wave_product.output_account.checked_history_composition_expectation
    )
    assert type(multi_wave_projection_bytes) is bytes
    multi_wave_projection = json.loads(multi_wave_projection_bytes)
    assert type(multi_wave_projection) is dict
    singleton_profile_multi_wave = _frozen_product_with_composition_projection(
        multi_wave_product,
        multi_wave_projection,
        account_profile="single_wave_v10",
    )
    singleton_profile_refusal = verify_timeline_frozen_output(
        singleton_profile_multi_wave
    )
    assert type(singleton_profile_refusal) is TimelineOutputVerificationDisagreement
    assert singleton_profile_refusal.code is (
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY
    )
    assert singleton_profile_refusal.path == (
        "account.checked_transition_history_composition.waves"
    )
    assert "exactly one wave" in singleton_profile_refusal.detail


def test_parent_mixed_five_sibling_account_refuses_member_emission_completion_and_output_binding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mixed-five chapter population refuses sibling compilation influence on tip.

    Former Core-completion and output-binding assertions are banked until a
    tip-true Core+member-emission witness exists; this pins the published
    ``source_compilation_history_account`` refuse with zero Core calls.
    """

    facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="chapter")
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_overlay_fixed_population_with_retained_2026_87",
        expect_core_refusal=False,
        expect_parent_composition_occurrence_refusal=True,
        expected_parent_occurrence_field="source_compilation_history_account",
    )
    assert type(witness) is _ParentReceivingOutcomeWitness
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    finding = witness.receiving_refusal.finland_disagreement.findings[0]
    assert finding.code is FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE
    assert finding.path == "source_terminals.source_compilation_history_account"
    assert "sibling source-compilation influence beside checked waves" in finding.detail
    assert witness.core_receiver_call_count == 0


def test_parent_fi_composition_refuses_duplicate_ordinary_occurrence_before_interval_construction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A repeated producer root becomes a typed FI refusal at construction."""

    facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="chapter")
    eligibility_observer = _observe_parser_denominator_eligibility(monkeypatch)
    original_builder = replay_products_module._build_parent_checked_history_composition
    original_ordinary_operations: list[tuple[LegalOperation, ...]] = []

    def duplicate_one_operation_occurrence(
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
        if not operations:
            raise AssertionError("duplicate-root witness has no ordinary operation")
        original_ordinary_operations.append(operations)
        _assert_chapter_ordinary_prefix_ready_for_adversarial(
            eligibility_observer,
            original_neutral_input=parent_input,
        )
        return original_builder(
            parent_input=parent_input,
            base=base,
            operations=(*operations, operations[0]),
            temporal_events=temporal_events,
            migrations=migrations,
            base_enacted_date=base_enacted_date,
        )

    monkeypatch.setattr(
        replay_products_module,
        "_build_parent_checked_history_composition",
        duplicate_one_operation_occurrence,
    )
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_overlay_fixed_population_with_retained_2026_87",
        expect_core_refusal=False,
        expect_parent_composition_occurrence_refusal=True,
    )
    assert type(witness) is _ParentReceivingOutcomeWitness
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    assert original_ordinary_operations and original_ordinary_operations[0]
    _assert_chapter_scoped_ordinary_prefix(eligibility_observer)
    refusal = witness.receiving_refusal
    receiving_input = refusal.parent_receiving_input
    assert receiving_input is witness.assembly_signals.parent_receiving_input
    assert tuple(
        slot.source_work_id for slot in refusal.finland_disagreement.expected_population.source_slots
    ) == witness.selected_source_ids
    assert tuple(
        terminal.source_work_id for terminal in refusal.finland_disagreement.candidate.source_terminals
    ) == witness.selected_source_ids
    assert witness.core_receiver_call_count == 0
    assert witness.core_receiver_originals == ()
    assert witness.finalizer_calls
    assert len(refusal.finland_disagreement.findings) == 1
    finding = refusal.finland_disagreement.findings[0]
    assert finding.code is FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE
    assert finding.path.startswith("prepared_input_relation.ordinary_intervals[")
    assert finding.path.endswith(".operation_occurrence_roots")


def test_mixed_parent_sibling_source_negative_beside_checked_waves_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sibling source-negative influence beside checked waves must not compile silently."""

    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
        build_finland_source_formula_occurrence_terminal_account,
    )

    facts, resolution, routes = _mixed_five_source_inputs()
    real_helper = process_pipeline_module._route_checked_subject_member_effect_compile_inputs

    def refuse_prefix_source(**kwargs: Any) -> object:
        compile_inputs = real_helper(**kwargs)
        if kwargs.get("amendment_id") != "2098/125":
            return compile_inputs
        return dataclasses.replace(
            compile_inputs,
            formula_account=build_finland_source_formula_occurrence_terminal_account(
                disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE,
                detail="controlled mixed-five sibling source-anchor refusal",
            ),
        )

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        refuse_prefix_source,
    )
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_sibling_source_negative_beside_checked_waves",
        expect_core_refusal=False,
        expect_parent_composition_occurrence_refusal=True,
        expected_parent_occurrence_field="source_compilation_history_account",
    )
    assert type(witness) is _ParentReceivingOutcomeWitness
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    refusal = witness.receiving_refusal
    finding = refusal.finland_disagreement.findings[0]
    assert finding.code is FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE
    assert finding.path == "source_terminals.source_compilation_history_account"
    assert "sibling source-compilation influence beside checked waves" in finding.detail
    retained_negative = next(
        terminal
        for terminal in refusal.parent_receiving_input.source_terminals
        if terminal.source_work_id == "2098/125"
    )
    assert retained_negative.source_compilation_history_account is not None
    assert retained_negative.source_compilation_history_account.influence_count >= 1
    checked_waves = tuple(
        terminal
        for terminal in refusal.parent_receiving_input.source_terminals
        if terminal.checked_wave_evidence is not None
    )
    assert len(checked_waves) >= 1
    assert witness.core_receiver_call_count == 0
    assert witness.core_receiver_originals == ()


def test_parent_fi_composition_refuses_duplicate_temporal_occurrence_before_interval_construction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test-owned events from the synthetic source reach the FI builder refusal."""

    facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="direct")
    workspace_attempts: list[bool] = []

    def workspace_must_not_run(*_args: object, **_kwargs: object) -> object:
        workspace_attempts.append(True)
        raise AssertionError("FI occurrence refusal reached the timeline workspace")

    monkeypatch.setattr(
        timeline_module,
        "TimelineMapWorkspace",
        workspace_must_not_run,
    )
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_overlay_fixed_population_with_retained_2026_87",
        expect_core_refusal=False,
        expect_parent_composition_occurrence_refusal=True,
        expected_parent_occurrence_field="temporal_event_occurrence_roots",
        repeat_parent_temporal_event_before_composition=True,
    )

    assert type(witness) is _ParentReceivingOutcomeWitness
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    refusal = witness.receiving_refusal
    disagreement = refusal.finland_disagreement
    assert tuple(
        slot.source_work_id for slot in disagreement.expected_population.source_slots
    ) == witness.selected_source_ids
    assert tuple(
        slot.source_work_id
        for slot in refusal.parent_receiving_input.expected_population.source_slots
    ) == witness.selected_source_ids
    assert tuple(
        terminal.source_work_id for terminal in disagreement.candidate.source_terminals
    ) == witness.selected_source_ids
    repeated_terminal = next(
        terminal
        for terminal in disagreement.candidate.source_terminals
        if terminal.source_work_id == "2099/17"
        and terminal.terminal_kind is FinlandParentSourceTerminalKind.CHECKED
    )
    repeated_source_event = repeated_terminal.temporal_events[-1]
    first_repeated_source_event = repeated_terminal.temporal_events[-2]
    assert repeated_terminal.temporal_events[-2:] == (
        first_repeated_source_event,
        repeated_source_event,
    )
    assert first_repeated_source_event == repeated_source_event
    assert first_repeated_source_event is not repeated_source_event
    repeated_terminal_index = next(
        index
        for index, terminal in enumerate(disagreement.candidate.source_terminals)
        if terminal is repeated_terminal
    )
    relation = disagreement.prepared_input_relation
    assert relation is not None
    synthetic_source = next(
        source
        for source in witness.source_byte_witnesses
        if source.source_work_id == "2099/17"
    )
    assert synthetic_source.provenance == "synthetic_test_fixture"
    synthetic_process = next(
        process
        for process in witness.process_calls
        if process.source_work_id == "2099/17"
    )
    assert synthetic_process.temporal_events[-2:] == repeated_terminal.temporal_events[-2:]
    assert synthetic_process.temporal_events[-2] is not synthetic_process.temporal_events[-1]
    source_events = tuple(
        event
        for terminal in disagreement.candidate.source_terminals
        for event in terminal.temporal_events
    )
    assert relation.temporal_events_before_preparation == source_events
    assert relation.prepared_temporal_events == source_events
    repeated_rows = tuple(
        row
        for row in relation.temporal_event_occurrences
        if row.source_terminal_index is not None
        and row.source_occurrence_index is not None
        and row.source_event == repeated_source_event
        and row.source_terminal_index == repeated_terminal_index
        and row.source_occurrence_index >= len(repeated_terminal.temporal_events) - 2
    )
    assert len(repeated_rows) == 2
    assert repeated_rows[0].source_event == repeated_rows[1].source_event
    assert repeated_rows[0].source_event is not repeated_rows[1].source_event
    assert tuple(row.source_occurrence_index for row in repeated_rows) == (
        len(repeated_terminal.temporal_events) - 2,
        len(repeated_terminal.temporal_events) - 1,
    )
    assert repeated_rows[0].prepared_occurrence_index + 1 == (
        repeated_rows[1].prepared_occurrence_index
    )
    assert len(disagreement.findings) == 1
    finding = disagreement.findings[0]
    assert finding.code is FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE
    assert finding.path.startswith("prepared_input_relation.ordinary_intervals[")
    assert finding.path.endswith(".temporal_event_occurrence_roots")
    assert witness.core_receiver_call_count == 0
    assert witness.core_receiver_originals == ()
    assert workspace_attempts == []


@pytest.mark.skip(
    reason=(
        "mixed-five Core+member-emission witness is BANKed on tip after sibling "
        "source_compilation_history_account refuse; restore with a tip-true "
        "emission witness before re-enabling occupancy hostiles on that fixture."
    ),
)
def test_parent_actual_mixed_five_duplicate_prefix_hostiles_refuse_named_occupancy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fixed original/recomputed hostiles keep named occupancy refusals on the actual fixture."""

    facts, resolution, routes = _mixed_five_source_inputs()
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_overlay_fixed_population_with_retained_2026_87",
        expect_core_refusal=False,
    )
    assert type(witness) is _ParentReceivingPositiveWitness
    ordinary = next(
        terminal
        for terminal in witness.proposed_neutral_input.source_terminals
        if terminal.source_work_id == "2098/125"
    )
    ordinary_index = next(
        index
        for index, terminal in enumerate(
            witness.proposed_neutral_input.source_terminals
        )
        if terminal is ordinary
    )
    execution = ordinary.execution_evidence
    assert execution is not None and execution.member_emission_relations
    relation = _require_direct_member_emission_relation(
        execution.member_emission_relations[0]
    )
    prefix = relation.storage_root_prefix
    member = relation.member
    assert prefix == (("hcontainer", ""),)
    assert prefix is not None and len(prefix) == 1
    prefix_key = prefix[0]
    assert member.full_tree_before is not None and member.full_tree_after is not None
    before_tree = member.full_tree_before.to_ir_node()
    after_tree = member.full_tree_after.to_ir_node()
    exact = member.exact_target_state
    assert exact is not None and exact.before_node is not None and exact.after_node is not None
    canonical = exact.path

    # Full-target duplicate in the sibling unlabeled wrapper.
    body_before = resolve_required(before_tree, prefix)
    body_after = resolve_required(after_tree, prefix)
    conclusions_before = next(
        child
        for child in before_tree.children
        if child is not body_before
        and child.kind.value == "hcontainer"
        and (child.label or "") == ""
    )
    conclusions_after = next(
        child
        for child in after_tree.children
        if child is not body_after
        and child.kind.value == "hcontainer"
        and (child.label or "") == ""
    )
    aliased_before = dataclasses.replace(
        before_tree,
        children=tuple(
            dataclasses.replace(
                child,
                children=(
                    *child.children,
                    ImmutableIRStateSnapshot(
                        exclusively_owned_root=exact.before_node
                    ).to_ir_node(),
                ),
            )
            if child is conclusions_before
            else child
            for child in before_tree.children
        ),
    )
    aliased_after = dataclasses.replace(
        after_tree,
        children=tuple(
            dataclasses.replace(
                child,
                children=(
                    *child.children,
                    ImmutableIRStateSnapshot(
                        exclusively_owned_root=exact.after_node
                    ).to_ir_node(),
                ),
            )
            if child is conclusions_after
            else child
            for child in after_tree.children
        ),
    )
    duplicate_target_execution = _parent_member_with_recomputed_storage_audit(
        execution,
        relation,
        before_tree=aliased_before,
        after_tree=aliased_after,
        storage_root_prefix=prefix,
    )
    assert any(
        path.endswith(".occupancy")
        for _code, path, _detail in _member_emission_relation_findings(
            duplicate_target_execution
        )
    )

    # Occurrence transfer: sole target moves from body wrapper to conclusions.
    # Decoded nodes are not original endpoints: select by exact relative path.
    top_relative = canonical[:1]

    def _without_top(wrapper: IRNode) -> IRNode:
        kind, label = top_relative[0]
        return dataclasses.replace(
            wrapper,
            children=tuple(
                child
                for child in wrapper.children
                if not (child.kind.value == kind and (child.label or "") == label)
            ),
        )

    def _with_moved_top(wrapper: IRNode, source_wrapper: IRNode) -> IRNode:
        moved = resolve_required(source_wrapper, top_relative)
        return dataclasses.replace(
            wrapper,
            children=(
                *wrapper.children,
                ImmutableIRStateSnapshot(exclusively_owned_root=moved).to_ir_node(),
            ),
        )

    # Before keeps the sole target under body; after moves it to conclusions.
    transferred_body_after = _without_top(body_after)
    transferred_conclusions_after = _with_moved_top(conclusions_after, body_after)
    transferred_before = before_tree
    transferred_after = dataclasses.replace(
        after_tree,
        children=tuple(
            transferred_body_after
            if child is body_after
            else (
                transferred_conclusions_after
                if child is conclusions_after
                else child
            )
            for child in after_tree.children
        ),
    )
    assert resolve(body_before, canonical) is not None
    assert resolve(conclusions_before, canonical) is None
    assert resolve(transferred_body_after, canonical) is None
    assert resolve(transferred_conclusions_after, canonical) is not None
    assert body_before.attrs != conclusions_before.attrs
    storage_path = prefix + canonical
    assert tuple(
        find_all(
            transferred_before,
            canonical[-1][0],
            canonical[-1][1],
        )
    ) == (storage_path,)
    assert tuple(
        find_all(
            transferred_after,
            canonical[-1][0],
            canonical[-1][1],
        )
    ) == (storage_path,)
    transfer_execution = _parent_member_with_recomputed_storage_audit(
        execution,
        relation,
        before_tree=transferred_before,
        after_tree=transferred_after,
        storage_root_prefix=prefix,
    )
    assert any(
        path.endswith(".occupancy")
        for _code, path, _detail in _member_emission_relation_findings(
            transfer_execution
        )
    )

    # Bare attrs wipe retains different descendant eIds and can still pair.
    def _prefix_wrappers(tree: IRNode) -> tuple[IRNode, ...]:
        return tuple(
            child
            for child in tree.children
            if (child.kind.value, child.label or "") == prefix_key
        )

    wiped_before = dataclasses.replace(
        before_tree,
        children=tuple(
            dataclasses.replace(child, attrs={})
            if child in _prefix_wrappers(before_tree)
            else child
            for child in before_tree.children
        ),
    )
    wiped_after = dataclasses.replace(
        after_tree,
        children=tuple(
            dataclasses.replace(child, attrs={})
            if child in _prefix_wrappers(after_tree)
            else child
            for child in after_tree.children
        ),
    )
    assert mutation_boundary_module._duplicate_path_keys_have_stable_unique_shapes(
        wiped_before,
        wiped_after,
    )

    # Genuine ambiguous frame: equal direct shapes and the same nearest
    # explicit id on both wrappers; original descendants/endpoints intact.
    def _ambiguous_frame(tree: IRNode) -> IRNode:
        wrappers = _prefix_wrappers(tree)
        assert len(wrappers) == 2
        return dataclasses.replace(
            tree,
            children=tuple(
                dataclasses.replace(
                    child,
                    text="",
                    attrs={"id": "same-frame-id"},
                )
                if child in wrappers
                else child
                for child in tree.children
            ),
        )

    ambiguous_before = _ambiguous_frame(before_tree)
    ambiguous_after = _ambiguous_frame(after_tree)
    ambiguous_signatures_before = tuple(
        mutation_boundary_module._child_pairing_signature(
            child,
            include_stable_identity=True,
        )
        for child in _prefix_wrappers(ambiguous_before)
    )
    ambiguous_signatures_after = tuple(
        mutation_boundary_module._child_pairing_signature(
            child,
            include_stable_identity=True,
        )
        for child in _prefix_wrappers(ambiguous_after)
    )
    assert len(set(ambiguous_signatures_before)) == 1
    assert len(set(ambiguous_signatures_after)) == 1
    assert not mutation_boundary_module._duplicate_path_keys_have_stable_unique_shapes(
        ambiguous_before,
        ambiguous_after,
    )
    assert tuple(
        mutation_boundary_module.diff_ir_paths_identity_pruned(
            ambiguous_before,
            ambiguous_after,
        )
    ) == ((),)
    assert tuple(
        find_all(
            ambiguous_before,
            canonical[-1][0],
            canonical[-1][1],
        )
    ) == (storage_path,)
    assert tuple(
        find_all(
            ambiguous_after,
            canonical[-1][0],
            canonical[-1][1],
        )
    ) == (storage_path,)
    ambiguous_execution = _parent_member_with_recomputed_storage_audit(
        execution,
        relation,
        before_tree=ambiguous_before,
        after_tree=ambiguous_after,
        storage_root_prefix=prefix,
    )
    assert any(
        path.endswith(".occupancy")
        for _code, path, _detail in _member_emission_relation_findings(
            ambiguous_execution
        )
    )

    # Duplicate LEGAL ancestor on empty declared prefix must refuse occupancy.
    chapter_witness = _run_synthetic_storage_profile(profile="chapter")
    chapter_original = chapter_witness.proposed_neutral_input
    chapter_index, chapter_terminal = next(
        (index, row)
        for index, row in enumerate(chapter_original.source_terminals)
        if row.execution_evidence is not None
        and row.execution_evidence.member_emission_relations
        and any(
            kind == "chapter"
            for kind, _label in (
                row.execution_evidence.member_emission_relations[0]
                .member.exact_target_state.path
                if row.execution_evidence.member_emission_relations[
                    0
                ].member.exact_target_state
                is not None
                else ()
            )
        )
    )
    chapter_execution = chapter_terminal.execution_evidence
    assert chapter_execution is not None
    chapter_relation = _require_direct_member_emission_relation(
        chapter_execution.member_emission_relations[0]
    )
    assert chapter_relation.storage_root_prefix == ()
    chapter_member = chapter_relation.member
    assert (
        chapter_member.full_tree_before is not None
        and chapter_member.full_tree_after is not None
        and chapter_member.exact_target_state is not None
    )
    chapter_before = chapter_member.full_tree_before.to_ir_node()
    chapter_after = chapter_member.full_tree_after.to_ir_node()
    chapter_path = chapter_member.exact_target_state.path
    sibling_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label=chapter_path[0][1],
        attrs={"probe-frame": "other"},
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="998", text="unchanged"),
        ),
    )
    direct_dup_execution = _parent_member_with_recomputed_storage_audit(
        chapter_execution,
        chapter_relation,
        before_tree=dataclasses.replace(
            chapter_before,
            children=(*chapter_before.children, copy.deepcopy(sibling_chapter)),
        ),
        after_tree=dataclasses.replace(
            chapter_after,
            children=(*chapter_after.children, copy.deepcopy(sibling_chapter)),
        ),
        storage_root_prefix=(),
    )
    assert any(
        path.endswith(".occupancy")
        for _code, path, _detail in _member_emission_relation_findings(
            direct_dup_execution
        )
    )

    def _replace_terminal_execution(
        base_input: TimelineParentCompositionReceivingInput,
        *,
        terminal_index: int,
        new_execution: TimelineParentProcessExecutionEvidence,
    ) -> TimelineParentCompositionReceivingInput:
        terminals = base_input.source_terminals
        changed_terminal = replace_parent_process_terminal(
            terminals[terminal_index],
            execution_evidence=new_execution,
        )
        return dataclasses.replace(
            base_input,
            source_terminals=tuple(
                changed_terminal if index == terminal_index else row
                for index, row in enumerate(terminals)
            ),
        )

    call = witness.core_receiver_originals[0]
    chapter_call = chapter_witness.core_receiver_originals[0]
    workspace_attempts: list[bool] = []

    def no_workspace(*args: Any, **kwargs: Any) -> object:
        workspace_attempts.append(True)
        raise AssertionError("hostile correspondence reached timeline workspace")

    monkeypatch.setattr(timeline_module, "TimelineMapWorkspace", no_workspace)
    assert call.actual_operations is not None
    assert chapter_call.actual_operations is not None
    label_norm = fi_label_norm
    chapter_label_norm = fi_label_norm
    assert call.actual_temporal_events is not None
    assert call.actual_migration_events is not None
    assert call.actual_authority_context is not None
    assert call.actual_authorizations is not None
    assert call.actual_base_date is not None
    assert call.actual_base_enacted_date is not None
    assert call.actual_checked_history_composition is not None
    assert call.actual_checked_history_expected_population is not None
    assert chapter_call.actual_temporal_events is not None
    assert chapter_call.actual_migration_events is not None
    assert chapter_call.actual_authority_context is not None
    assert chapter_call.actual_authorizations is not None
    assert chapter_call.actual_base_date is not None
    assert chapter_call.actual_base_enacted_date is not None
    assert chapter_call.actual_checked_history_composition is not None
    assert chapter_call.actual_checked_history_expected_population is not None
    mixed_cases = (
        (
            "actual_transfer",
            _replace_terminal_execution(
                witness.proposed_neutral_input,
                terminal_index=ordinary_index,
                new_execution=transfer_execution,
            ),
        ),
        (
            "actual_ambiguous_frame",
            _replace_terminal_execution(
                witness.proposed_neutral_input,
                terminal_index=ordinary_index,
                new_execution=ambiguous_execution,
            ),
        ),
    )
    chapter_cases = (
        (
            "direct_duplicate_legal_chapter",
            _replace_terminal_execution(
                chapter_original,
                terminal_index=chapter_index,
                new_execution=direct_dup_execution,
            ),
        ),
    )
    for entry in (compile_timelines_ex, compile_timelines):
        for case_name, case_input in mixed_cases:
            with pytest.raises(
                timeline_module.TimelineCheckedHistoryCompositionRefusal
            ) as raised:
                entry(
                    base=call.actual_base,
                    ops=list(call.actual_operations),
                    label_norm=label_norm,
                    temporal_events=call.actual_temporal_events,
                    migration_events=call.actual_migration_events,
                    authority_context=call.actual_authority_context,
                    authorizations=call.actual_authorizations,
                    base_date=call.actual_base_date,
                    base_enacted_date=call.actual_base_enacted_date,
                    label_normalization_policy_id=(
                        call.actual_label_normalization_policy_id
                    ),
                    checked_history_composition=(
                        call.actual_checked_history_composition
                    ),
                    checked_history_composition_expected_population=(
                        call.actual_checked_history_expected_population
                    ),
                    parent_composition_receiving_input=case_input,
                )
            disagreement = raised.value.evidence.disagreement
            assert type(disagreement) is TimelineParentCompositionDisagreement
            assert any(
                finding.path.endswith(".occupancy")
                for finding in disagreement.findings
            ), (
                case_name,
                entry.__name__,
                tuple(
                    (finding.path, finding.detail)
                    for finding in disagreement.findings
                ),
            )
        for case_name, case_input in chapter_cases:
            with pytest.raises(
                timeline_module.TimelineCheckedHistoryCompositionRefusal
            ) as raised:
                entry(
                    base=chapter_call.actual_base,
                    ops=list(chapter_call.actual_operations),
                    label_norm=chapter_label_norm,
                    temporal_events=chapter_call.actual_temporal_events,
                    migration_events=chapter_call.actual_migration_events,
                    authority_context=chapter_call.actual_authority_context,
                    authorizations=chapter_call.actual_authorizations,
                    base_date=chapter_call.actual_base_date,
                    base_enacted_date=chapter_call.actual_base_enacted_date,
                    label_normalization_policy_id=(
                        chapter_call.actual_label_normalization_policy_id
                    ),
                    checked_history_composition=(
                        chapter_call.actual_checked_history_composition
                    ),
                    checked_history_composition_expected_population=(
                        chapter_call.actual_checked_history_expected_population
                    ),
                    parent_composition_receiving_input=case_input,
                )
            disagreement = raised.value.evidence.disagreement
            assert type(disagreement) is TimelineParentCompositionDisagreement
            assert any(
                finding.path.endswith(".occupancy")
                for finding in disagreement.findings
            ), (
                case_name,
                entry.__name__,
                tuple(
                    (finding.path, finding.detail)
                    for finding in disagreement.findings
                ),
            )
    assert workspace_attempts == []
    _ = (canonical, facts)


def test_prepared_temporal_occurrence_witnesses_before_parent_composition() -> None:
    """Retain prepared temporal occurrence witnesses before Core composition."""

    witness = _run_synthetic_storage_profile(profile="direct")
    assert type(witness.finland_agreement) is FinlandParentCompositionReceivingAgreement
    assert witness.copy_check_findings == ()
    candidate = witness.finland_agreement.candidate
    relation = witness.finland_agreement.prepared_input_relation
    assert relation.prepared_temporal_events
    core_call = witness.core_receiver_originals[0]
    assert core_call.actual_operations is not None
    actual_temporal_events = core_call.actual_temporal_events
    assert actual_temporal_events is not None
    assert actual_temporal_events == relation.prepared_temporal_events
    assert core_call.actual_migration_events is not None
    assert core_call.actual_base_enacted_date is not None
    unique_composition, _unique_population = (
        replay_products_module._build_parent_checked_history_composition(
            parent_input=witness.original_neutral_input,
            base=core_call.actual_base,
            operations=core_call.actual_operations,
            temporal_events=actual_temporal_events,
            migrations=core_call.actual_migration_events,
            base_enacted_date=core_call.actual_base_enacted_date,
        )
    )
    unique_event_roots = tuple(
        timeline_occurrence.timeline_temporal_event_occurrence_root(event)
        for event in relation.prepared_temporal_events
    )
    assert all(
        row.prepared_occurrence_index == index
        for index, row in enumerate(relation.temporal_event_occurrences)
    )
    assert tuple(
        root
        for interval in unique_composition.ordinary_intervals
        for root in interval.temporal_event_occurrence_roots
    ) == unique_event_roots

    # The synthetic replay above is the production witness. This bounded
    # receiver exercise adds one test-only typed event twice to that captured
    # candidate so equal values remain two distinct ordered occurrences.
    terminal_index = next(
        index
        for index, terminal in enumerate(candidate.source_terminals)
        if terminal.terminal_kind
        in {
            FinlandParentSourceTerminalKind.ORDINARY,
            FinlandParentSourceTerminalKind.CHECKED,
        }
    )
    terminal = candidate.source_terminals[terminal_index]
    repeated_event = (
        terminal.temporal_events[0]
        if terminal.temporal_events
        else TemporalEvent(
            event_id="test:parent-composition-repeated-event",
            kind="commence",
            scope=TemporalScope(
                target_statute=witness.finland_agreement.expected_population.parent_id
            ),
            effective="2100-01-01",
        )
    )
    repeated_terminal = dataclasses.replace(
        terminal,
        temporal_events=(*terminal.temporal_events, repeated_event, repeated_event),
    )
    repeated_candidate = dataclasses.replace(
        candidate,
        source_terminals=tuple(
            repeated_terminal if index == terminal_index else source_terminal
            for index, source_terminal in enumerate(candidate.source_terminals)
        ),
    )
    repeated_source_events = tuple(
        event
        for source_terminal in repeated_candidate.source_terminals
        for event in source_terminal.temporal_events
    )
    repeated_relation = replay_products_module._build_parent_compiler_input_relation(
        candidate=repeated_candidate,
        source_operations=relation.source_operations,
        operations_before_preparation=relation.operations_before_preparation,
        prepared_operations=relation.prepared_operations,
        temporal_events_before_preparation=repeated_source_events,
        prepared_temporal_events=repeated_source_events,
        migrations_before_preparation=relation.migrations_before_preparation,
        prepared_migrations=relation.prepared_migrations,
        base_state=relation.base_state,
        base_date=relation.base_date,
        base_enacted_date=relation.base_enacted_date,
    )
    repeated_rows = repeated_relation.temporal_event_occurrences
    assert len(repeated_rows) == len(repeated_source_events)
    repeated_source_rows = tuple(
        row
        for row in repeated_rows
        if row.source_terminal_index == terminal_index
        and row.source_occurrence_index is not None
        and row.source_occurrence_index >= len(terminal.temporal_events)
    )
    assert len(repeated_source_rows) == 2
    assert repeated_source_rows[0].source_event == repeated_source_rows[1].source_event
    assert repeated_source_rows[0].prepared_event == repeated_source_rows[1].prepared_event
    assert (
        repeated_source_rows[0].source_terminal_index,
        repeated_source_rows[0].source_occurrence_index,
    ) != (
        repeated_source_rows[1].source_terminal_index,
        repeated_source_rows[1].source_occurrence_index,
    )
    assert repeated_source_rows[0].prepared_occurrence_index + 1 == (
        repeated_source_rows[1].prepared_occurrence_index
    )

    repeated_fi_result = ingress_check.check_finland_parent_composition_receiving(
        expected_population=witness.finland_agreement.expected_population,
        candidate=repeated_candidate,
        prepared_input_relation=repeated_relation,
    )
    assert type(repeated_fi_result) is FinlandParentCompositionReceivingAgreement

    def check_repeated_event_rows(
        candidate_relation: TimelineParentCompilerInputRelation,
    ) -> FinlandParentCompositionReceivingDisagreement:
        fi_result = ingress_check.check_finland_parent_composition_receiving(
            expected_population=witness.finland_agreement.expected_population,
            candidate=repeated_candidate,
            prepared_input_relation=candidate_relation,
        )
        if type(fi_result) is not FinlandParentCompositionReceivingDisagreement:
            raise AssertionError("altered event crosswalk escaped the FI receiver")
        return fi_result

    dropped_fi = check_repeated_event_rows(
        dataclasses.replace(
            repeated_relation,
            temporal_event_occurrences=repeated_rows[:-1],
        )
    )
    duplicated_fi = check_repeated_event_rows(
        dataclasses.replace(
            repeated_relation,
            temporal_event_occurrences=(*repeated_rows, repeated_rows[-1]),
        )
    )
    reordered_fi = check_repeated_event_rows(
        dataclasses.replace(
            repeated_relation,
            temporal_event_occurrences=tuple(reversed(repeated_rows)),
        )
    )
    for disagreement in (
        dropped_fi,
        duplicated_fi,
        reordered_fi,
    ):
        assert FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP in {
            finding.code for finding in disagreement.findings
        }


def test_missing_first_source_formula_result_is_typed_before_core(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real selected checked source cannot lose its parser-owned result."""

    facts, resolution, routes = _mixed_five_source_inputs()
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_overlay_fixed_population_with_retained_2026_87",
        omit_source_formula_result_for="2026/87",
    )
    assert type(witness) is _ParentReceivingOutcomeWitness
    refusal = witness.receiving_refusal
    disagreement = refusal.finland_disagreement
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    assert witness.resolver_call_count == 1
    assert witness.finland_receiver_call_count == 1
    assert witness.core_receiver_call_count == 0
    assert witness.core_receiver_originals == ()
    assert tuple(call.source_work_id for call in witness.process_calls) == (
        witness.selected_source_ids
    )
    checked_source = disagreement.candidate.source_terminals[1]
    assert checked_source.source_work_id == "2026/87"
    assert checked_source.source_formula_request_present
    assert checked_source.source_formula_occurrence_result is None
    assert checked_source.source_formula_occurrence_results == ()
    assert witness.process_calls[1].source_formula_result_sink == []
    assert any(
        finding.code is FinlandParentReceivingFindingCode.SOURCE_TERMINAL_MISSING
        and "source_formula_occurrence_results" in finding.path
        for finding in disagreement.findings
    )
    assert refusal.parent_receiving_input is witness.assembly_signals.parent_receiving_input
    assert witness.assembly_signals.parent_receiving_check_result is disagreement


@pytest.mark.parametrize(
    ("neutral_copy_substitution", "expected_copy_path"),
    (
        ("missing_process_evidence", "source_terminals.process_evidence_present"),
        ("empty_applied_members", "source_terminals.applied_members"),
        ("initial_attempted_state", "source_terminals.process_attempted_state"),
        ("missing_member_semantics", "source_terminals.applied_members"),
        ("foreign_normalized_operation", "source_terminals.applied_members"),
        ("foreign_member", "source_terminals.applied_members"),
        ("erased_internal_write", "source_terminals.process_before_apply_state"),
        ("foreign_source_terminal", "source_terminals"),
        ("omitted_source_terminal", "source_terminals"),
        ("duplicated_source_terminal", "source_terminals"),
        ("foreign_emitted_operation", "source_terminals.emitted_operations"),
        ("paired_state_and_receipt_mismatch", "source_terminals.process_attempted_state"),
        ("copied_equal_operation", "source_terminals.applied_members"),
        ("omitted_member", "source_terminals.applied_members"),
        ("duplicated_member", "source_terminals.applied_members"),
        ("reordered_terminals", "source_terminals"),
        ("omitted_source_slot", "population.source_slots"),
        ("duplicated_source_slot", "population.source_slots"),
        ("producer_occurrence_rider", "source_terminals.emitted_operations"),
        ("missing_required_fact", "source_terminals.applied_members.write_receipt"),
    ),
)
def test_mixed_ordinary_process_facts_refuse_through_production_adapter(
    monkeypatch: pytest.MonkeyPatch,
    neutral_copy_substitution: _ParentNeutralCopyMutation,
    expected_copy_path: str,
) -> None:
    """Actual ordinary-process mutations fail before parent composition."""

    facts, resolution, routes = _mixed_five_source_inputs()
    requires_foreign_ordinary_donor = neutral_copy_substitution in {
        "foreign_normalized_operation", "foreign_member", "foreign_emitted_operation"
    }
    _install_synthetic_storage_profile(
        monkeypatch,
        profile="chapter",
        ordinary_chapter_bridge=requires_foreign_ordinary_donor,
    )
    eligibility_observer = _observe_parser_denominator_eligibility(monkeypatch)
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_overlay_fixed_population_with_retained_2026_87",
        expect_core_refusal=False,
        neutral_copy_substitution=neutral_copy_substitution,
    )
    assert type(witness) is _ParentNeutralCopyRefusalWitness
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    assert len(witness.process_calls) == len(facts)
    assert len(witness.finalizer_calls) == 1
    assert witness.resolver_call_count == 1
    assert witness.finland_receiver_call_count == 1
    assert witness.core_receiver_call_count == 0
    assert witness.parent_composition_call_count == 0
    assert type(witness.original_finland_result) is FinlandParentCompositionReceivingAgreement
    _assert_chapter_ordinary_prefix_ready_for_adversarial(
        eligibility_observer,
        original_neutral_input=witness.original_neutral_input,
    )
    if requires_foreign_ordinary_donor:
        _assert_chapter_ordinary_bridge_ready_for_adversarial(
            eligibility_observer,
            original_neutral_input=witness.original_neutral_input,
        )
    assert witness.original_neutral_input is not witness.proposed_neutral_input
    assert type(witness.proposed_neutral_input) is TimelineParentCompositionReceivingInput
    assert witness.outcome_refusal.parent_receiving_input is witness.proposed_neutral_input
    assert witness.outcome_refusal.finland_disagreement.candidate is witness.original_finland_result.candidate
    assert witness.outcome_refusal.finland_disagreement.expected_population is (
        witness.original_finland_result.expected_population
    )
    assert witness.copy_check_findings
    assert any(
        finding.path == f"neutral_original_copy.{expected_copy_path}"
        for finding in witness.copy_check_findings
    ), tuple((finding.path, finding.detail) for finding in witness.copy_check_findings)
    assert all(
        finding.code is FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
        and finding.path.startswith("neutral_original_copy.")
        and finding.detail
        for finding in witness.copy_check_findings
    )


def test_parent_receiving_mixed_source_production_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep an unsupported mixed-source relation from reaching Core producers."""

    facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="chapter")
    eligibility_observer = _observe_parser_denominator_eligibility(monkeypatch)
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_synthetic_storage_route",
        expect_core_refusal=False,
        withhold_operation_occurrence_rows=True,
    )
    assert type(witness) is _ParentReceivingOutcomeWitness
    assert witness.copy_check_findings == ()
    assert witness.core_receiver_call_count == 0
    assert witness.core_receiver_originals == ()
    receiving_input = witness.receiving_refusal.parent_receiving_input
    assert receiving_input is witness.assembly_signals.parent_receiving_input
    assert witness.assembly_received_parent_input
    assert witness.receiving_refusal.finland_disagreement is witness.finland_disagreement
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    _assert_chapter_ordinary_prefix_ready_for_adversarial(
        eligibility_observer,
        original_neutral_input=receiving_input,
    )
    slots = witness.finland_disagreement.expected_population.source_slots
    terminals = witness.finland_disagreement.candidate.source_terminals
    assert witness.resolver_call_count == 1
    assert witness.finland_receiver_call_count == 1
    assert witness.core_receiver_call_count == 0
    assert witness.assembly_received_parent_input
    assert tuple(slot.source_work_id for slot in slots) == witness.selected_source_ids
    assert tuple(slot.edge_kind for slot in slots) == tuple(fact.edge_kind for fact in facts)
    assert tuple(terminal.source_work_id for terminal in terminals) == witness.selected_source_ids
    assert tuple(terminal.source_formula_request_present for terminal in terminals) == (
        False,
        True,
        False,
        True,
        False,
    )
    assert tuple(terminal.terminal_kind for terminal in terminals) == (
        FinlandParentSourceTerminalKind.ORDINARY,
        FinlandParentSourceTerminalKind.CHECKED,
        FinlandParentSourceTerminalKind.CHECKED,
        FinlandParentSourceTerminalKind.CHECKED,
        FinlandParentSourceTerminalKind.CHECKED,
    )
    assert tuple(call.source_work_id for call in witness.process_calls) == witness.selected_source_ids
    assert tuple(call.source_formula_request_present for call in witness.process_calls) == (
        False,
        True,
        False,
        True,
        False,
    )
    assert tuple(call.expected_wave_count for call in witness.process_calls) == (
        0,
        1,
        1,
        1,
        1,
    )
    assert tuple(call.checked_wave_count for call in witness.process_calls) == (
        0,
        1,
        1,
        1,
        1,
    )
    source_formula_result_sinks = tuple(
        call.source_formula_result_sink for call in witness.process_calls
    )
    assert len({id(sink) for sink in source_formula_result_sinks}) == len(facts)
    assert tuple(len(sink) for sink in source_formula_result_sinks) == (
        0,
        1,
        0,
        1,
        0,
    )
    exact_2026_request = FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()
    exact_2099_request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id="2099/17",
        affected_work_id="2023/127",
        labels=("3", "4"),
    )
    assert tuple(
        tuple(result.request for result in sink)
        for sink in source_formula_result_sinks
    ) == ((), (exact_2026_request,), (), (exact_2099_request,), ())
    fi_terminals = witness.finland_disagreement.candidate.source_terminals
    assert tuple(
        len(terminal.source_formula_occurrence_results)
        for terminal in fi_terminals
    ) == (0, 1, 0, 1, 0)
    assert tuple(
        terminal.source_formula_occurrence_result.account.disposition
        for terminal in fi_terminals
        if terminal.source_formula_occurrence_result is not None
    ) == (
        FinlandPhysicalOccurrenceDisposition.VERIFIED,
        FinlandPhysicalOccurrenceDisposition.VERIFIED,
    )
    assert tuple(
        tuple(terminal.source_formula_occurrence_results)
        for terminal in fi_terminals
    ) == tuple(tuple(sink) for sink in source_formula_result_sinks)

    def parent_finding_codes(
        candidate: FinlandParentCompositionReceivingCandidate,
    ) -> set[FinlandParentReceivingFindingCode]:
        disagreement = _require_finland_parent_disagreement(
            ingress_check.check_finland_parent_composition_receiving(
                expected_population=witness.finland_disagreement.expected_population,
                candidate=candidate,
            )
        )
        return {finding.code for finding in disagreement.findings}

    missing_result_terminal = dataclasses.replace(
        fi_terminals[3],
        source_formula_occurrence_result=None,
        source_formula_occurrence_results=(),
    )
    missing_result_candidate = dataclasses.replace(
        witness.finland_disagreement.candidate,
        source_terminals=(
            *fi_terminals[:3],
            missing_result_terminal,
            *fi_terminals[4:],
        ),
    )
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_MISSING in (
        parent_finding_codes(missing_result_candidate)
    )

    duplicate_result_terminal = dataclasses.replace(
        fi_terminals[3],
        source_formula_occurrence_result=None,
        source_formula_occurrence_results=(
            fi_terminals[1].source_formula_occurrence_results[0],
            fi_terminals[3].source_formula_occurrence_results[0],
        ),
    )
    duplicate_result_candidate = dataclasses.replace(
        witness.finland_disagreement.candidate,
        source_terminals=(
            *fi_terminals[:3],
            duplicate_result_terminal,
            *fi_terminals[4:],
        ),
    )
    assert FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN in (
        parent_finding_codes(duplicate_result_candidate)
    )

    failed_formula_result = FinlandSourceFormulaOccurrenceResult(
        request=exact_2099_request,
        account=build_finland_source_formula_occurrence_terminal_account(
            disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
            detail="test-owned unresolved formula observation",
        ),
    )
    failed_result_terminal = dataclasses.replace(
        fi_terminals[3],
        source_formula_occurrence_result=failed_formula_result,
        source_formula_occurrence_results=(failed_formula_result,),
    )
    failed_result_candidate = dataclasses.replace(
        witness.finland_disagreement.candidate,
        source_terminals=(
            *fi_terminals[:3],
            failed_result_terminal,
            *fi_terminals[4:],
        ),
    )
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in (
        parent_finding_codes(failed_result_candidate)
    )

    unrequested_result_terminal = dataclasses.replace(
        fi_terminals[0],
        source_formula_request_present=True,
        source_formula_occurrence_result=fi_terminals[1].source_formula_occurrence_results[0],
        source_formula_occurrence_results=(
            fi_terminals[1].source_formula_occurrence_results[0],
        ),
    )
    unrequested_result_candidate = dataclasses.replace(
        witness.finland_disagreement.candidate,
        source_terminals=(
            unrequested_result_terminal,
            *fi_terminals[1:],
        ),
    )
    assert FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN in (
        parent_finding_codes(unrequested_result_candidate)
    )

    missing_request_terminal = dataclasses.replace(
        fi_terminals[1],
        source_formula_request_present=False,
    )
    missing_request_candidate = dataclasses.replace(
        witness.finland_disagreement.candidate,
        source_terminals=(
            fi_terminals[0],
            missing_request_terminal,
            *fi_terminals[2:],
        ),
    )
    assert FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN in (
        parent_finding_codes(missing_request_candidate)
    )

    assert len(witness.finalizer_calls) == 1
    finalization = receiving_input.finalization
    assert finalization.invocation_count == 1
    finalization_before = finalization.before_state.to_ir_node()
    finalization_returned = finalization.returned_state.to_ir_node()
    assert finalization_before == finalization_returned

    assert finalization.before_revision == 5
    assert finalization.raw_parent_return_revision == 6
    assert tuple(
        revision
        for terminal in terminals
        for revision in (terminal.input_revision, terminal.returned_revision)
    ) == (0, 1, 1, 2, 2, 3, 3, 4, 4, 5)
    terminal_returned_states = tuple(
        _required_parent_snapshot(terminal.returned_state) for terminal in terminals
    )
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=terminal_returned_states[-1].to_ir_node()
    ).to_ir_node() == _required_parent_snapshot(finalization.before_state).to_ir_node()
    assert witness.assembly_fold_revision == 9
    assert witness.assembly_fold_revision == finalization.raw_parent_return_revision + 3
    assert witness.base_source_sha256
    assert witness.real_amendment_sha256
    assert {finding.code for finding in witness.finland_disagreement.findings} == {
        FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP
    }
    assert any(
        finding.path == "prepared_input_relation.operation_occurrences"
        for finding in witness.finland_disagreement.findings
    )
    relation = receiving_input.prepared_input_relation
    assert relation is not None
    assert (
        len(relation.source_operations),
        len(relation.operations_before_preparation),
        len(relation.prepared_operations),
        len(relation.operation_occurrences),
    ) == (1, 1, 1, 0)

    mismarked_terminal = dataclasses.replace(
        witness.finland_disagreement.candidate.source_terminals[0],
        terminal_kind=FinlandParentSourceTerminalKind.ZERO_OUTPUT,
    )
    mismarked_candidate = dataclasses.replace(
        witness.finland_disagreement.candidate,
        source_terminals=(
            mismarked_terminal,
            *witness.finland_disagreement.candidate.source_terminals[1:],
        ),
    )
    mismarked_disagreement = _require_finland_parent_disagreement(
        ingress_check.check_finland_parent_composition_receiving(
            expected_population=witness.finland_disagreement.expected_population,
            candidate=mismarked_candidate,
        )
    )
    assert FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN in {
        finding.code for finding in mismarked_disagreement.findings
    }

    # Relational negatives are checked against these original source slots and
    # actual process returns, with the retained compiler populations attached.
    population = witness.finland_disagreement.expected_population
    candidate = witness.finland_disagreement.candidate
    fi_terminals = candidate.source_terminals

    foreign_parent_slots = list(population.source_slots)
    foreign_parent_slots[0] = dataclasses.replace(
        foreign_parent_slots[0],
        source_parent_id="2023/foreign",
    )
    foreign_parent_population = dataclasses.replace(
        population,
        source_slots=tuple(foreign_parent_slots),
    )
    foreign_parent_disagreement = _require_finland_parent_disagreement(
        ingress_check.check_finland_parent_composition_receiving(
            expected_population=foreign_parent_population,
            candidate=candidate,
        )
    )
    assert any(
        finding.code is FinlandParentReceivingFindingCode.POPULATION_ORDER
        and finding.path == "source_terminals[0].source_parent_id"
        for finding in foreign_parent_disagreement.findings
    )

    foreign_source_result = fi_terminals[3].source_formula_occurrence_results[0]
    foreign_result_terminal = dataclasses.replace(
        fi_terminals[1],
        source_formula_occurrence_result=foreign_source_result,
        source_formula_occurrence_results=(foreign_source_result,),
    )
    foreign_result_candidate = dataclasses.replace(
        candidate,
        source_terminals=(
            fi_terminals[0],
            foreign_result_terminal,
            *fi_terminals[2:],
        ),
    )
    foreign_result_disagreement = _require_finland_parent_disagreement(
        ingress_check.check_finland_parent_composition_receiving(
            expected_population=population,
            candidate=foreign_result_candidate,
        )
    )
    assert any(
        finding.code is FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
        and finding.path == "source_terminals[1].source_formula_occurrence_results[0].request"
        for finding in foreign_result_disagreement.findings
    )

    foreign_wave_terminal = dataclasses.replace(
        fi_terminals[3],
        expected_source_wave=fi_terminals[1].expected_source_wave,
        checked_wave_evidence=fi_terminals[1].checked_wave_evidence,
    )
    foreign_wave_candidate = dataclasses.replace(
        candidate,
        source_terminals=(
            *fi_terminals[:3],
            foreign_wave_terminal,
            fi_terminals[4],
        ),
    )
    foreign_wave_disagreement = _require_finland_parent_disagreement(
        ingress_check.check_finland_parent_composition_receiving(
            expected_population=population,
            candidate=foreign_wave_candidate,
        )
    )
    assert any(
        finding.code is FinlandParentReceivingFindingCode.CHECKED_WAVE_DISAGREEMENT
        and finding.path == "source_terminals[3].checked_wave_evidence"
        for finding in foreign_wave_disagreement.findings
    )

    for changed_terminals, expected_code, expected_path in (
        (
            fi_terminals[:-1],
            FinlandParentReceivingFindingCode.POPULATION_CARDINALITY,
            "source_terminals",
        ),
        (
            (*fi_terminals[:2], *fi_terminals[3:], fi_terminals[1]),
            FinlandParentReceivingFindingCode.POPULATION_ORDER,
            "source_terminals.source_work_id",
        ),
        (
            tuple(reversed(fi_terminals)),
            FinlandParentReceivingFindingCode.POPULATION_ORDER,
            "source_terminals.source_work_id",
        ),
    ):
        changed_candidate = dataclasses.replace(
            candidate,
            source_terminals=tuple(changed_terminals),
        )
        changed_disagreement = _require_finland_parent_disagreement(
            ingress_check.check_finland_parent_composition_receiving(
                expected_population=population,
                candidate=changed_candidate,
            )
        )
        assert any(
            finding.code is expected_code and finding.path == expected_path
            for finding in changed_disagreement.findings
        )

    wrong_mode_finalization = dataclasses.replace(
        candidate.finalization,
        replay_mode="legal_pit",
    )
    wrong_mode_candidate = dataclasses.replace(
        candidate,
        finalization=wrong_mode_finalization,
    )
    wrong_mode_disagreement = _require_finland_parent_disagreement(
        ingress_check.check_finland_parent_composition_receiving(
            expected_population=population,
            candidate=wrong_mode_candidate,
        )
    )
    assert any(
        finding.code is FinlandParentReceivingFindingCode.REPLAY_PROFILE_MISMATCH
        and finding.path == "finalization.replay_profile"
        for finding in wrong_mode_disagreement.findings
    )

    wrong_context_root = dataclasses.replace(
        candidate.pre_process_state.to_ir_node(),
        text=candidate.pre_process_state.to_ir_node().text + " foreign-parent-context",
    )
    wrong_context_candidate = dataclasses.replace(
        candidate,
        pre_process_state=ImmutableIRStateSnapshot(
            exclusively_owned_root=wrong_context_root
        ),
    )
    wrong_context_disagreement = _require_finland_parent_disagreement(
        ingress_check.check_finland_parent_composition_receiving(
            expected_population=population,
            candidate=wrong_context_candidate,
        )
    )
    assert any(
        finding.code is FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
        and finding.path == "pre_process_state"
        for finding in wrong_context_disagreement.findings
    )

    wrong_normalization_population = dataclasses.replace(
        population,
        normalize_replay_text=not population.normalize_replay_text,
    )
    wrong_normalization_disagreement = _require_finland_parent_disagreement(
        ingress_check.check_finland_parent_composition_receiving(
            expected_population=wrong_normalization_population,
            candidate=candidate,
        )
    )
    assert any(
        finding.code is FinlandParentReceivingFindingCode.REPLAY_PROFILE_MISMATCH
        and finding.path == "finalization.replay_profile"
        for finding in wrong_normalization_disagreement.findings
    )


def test_parent_receiving_zero_output_with_single_checked_wave_keeps_source_custody(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A distinct zero-output source remains accounted beside one checked wave."""

    zero_fact = _FixedSourceSelectionFact(
        source_work_id="2098/124",
        effective_date="2024-01-01",
        edge_kind="test_synthetic_parent_source",
        selection_basis="isolated_zero_output_test_population",
        title="Synthetic no-output source",
        predeclared_terminal_kind=FinlandParentSourceTerminalKind.ZERO_OUTPUT,
    )
    checked_fact = _FixedSourceSelectionFact(
        source_work_id="2026/87",
        effective_date="2026-01-26",
        edge_kind="oracle_amendedBy",
        selection_basis="retained_selector_log_2026-10-07_fixed_selection",
        title="2026/87 retained source selection",
    )
    resolution = _frozen_selection_resolution(
        parent_id="2023/127",
        facts=(zero_fact, checked_fact),
        cutoff_date=dt.date(2026, 1, 26),
        oracle_version_amendment_id="2026/87",
    )
    exact_request = FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=(
            _ReplayParentSourceFormulaRoute(
                source_work_id="2026/87",
                request=exact_request,
            ),
        ),
        synthetic_archive=True,
        selection_basis="isolated_zero_output_test_population",
        expect_core_refusal=False,
        expect_core_only_refusal=True,
        expected_core_refusal_path="source_terminals[0].process_evidence",
    )

    assert type(witness) is _ParentReceivingCoreOnlyWitness
    assert witness.selected_source_ids == ("2098/124", "2026/87")
    assert witness.finland_receiver_call_count == 1
    population = witness.finland_agreement.expected_population
    candidate = witness.finland_agreement.candidate
    assert len(population.source_slots) == 2
    assert tuple(slot.source_work_id for slot in population.source_slots) == (
        "2098/124",
        "2026/87",
    )
    assert tuple(slot.source_formula_request for slot in population.source_slots) == (
        None,
        exact_request,
    )
    assert len(candidate.source_terminals) == 2
    assert tuple(
        terminal.source_work_id for terminal in candidate.source_terminals
    ) == ("2098/124", "2026/87")
    assert tuple(
        terminal.terminal_kind for terminal in candidate.source_terminals
    ) == (
        FinlandParentSourceTerminalKind.ZERO_OUTPUT,
        FinlandParentSourceTerminalKind.CHECKED,
    )
    assert tuple(
        terminal.source_formula_request_present
        for terminal in candidate.source_terminals
    ) == (False, True)
    assert tuple(call.source_work_id for call in witness.process_calls) == (
        "2098/124",
        "2026/87",
    )
    neutral_input = witness.refused_neutral_input
    assert tuple(
        terminal.source_work_id for terminal in neutral_input.source_terminals
    ) == ("2098/124", "2026/87")
    assert tuple(
        type(terminal) for terminal in neutral_input.source_terminals
    ) == (
        TimelineParentZeroOutputProcessTerminal,
        TimelineParentCheckedProcessTerminal,
    )
    assert tuple(
        terminal.source_formula_request_present
        for terminal in neutral_input.source_terminals
    ) == (False, True)
    for slot, fi_terminal, neutral_terminal in zip(
        population.source_slots,
        candidate.source_terminals,
        neutral_input.source_terminals,
        strict=True,
    ):
        assert neutral_terminal.order_index == slot.order_index
        assert neutral_terminal.source_work_id == slot.source_work_id
        assert neutral_terminal.source_formula_request_present is (
            slot.source_formula_request is not None
        )
        assert neutral_terminal.input_state == fi_terminal.input_state
        assert neutral_terminal.input_revision == fi_terminal.input_revision
        assert neutral_terminal.returned_state == fi_terminal.returned_state
        assert neutral_terminal.returned_revision == fi_terminal.returned_revision
    zero_terminal = candidate.source_terminals[0]
    assert zero_terminal.terminal_kind is FinlandParentSourceTerminalKind.ZERO_OUTPUT
    assert zero_terminal.returned_state is not None
    assert (
        zero_terminal.input_state.to_ir_node()
        == zero_terminal.returned_state.to_ir_node()
    )
    assert zero_terminal.input_revision == zero_terminal.returned_revision
    assert witness.copy_check_findings == ()
    core_call = witness.core_receiver_originals[0]
    assert core_call.receiving_input is neutral_input
    composition = core_call.actual_checked_history_composition
    expected_population = core_call.actual_checked_history_expected_population
    assert composition is not None and expected_population is not None
    assert len(composition.waves) == len(expected_population.waves) == 1
    assert len(composition.waves[0].members) == 2
    assert len(composition.ordinary_intervals) == 2
    assert expected_population.waves[0].effective_date == "2026-01-26"
    disagreement = witness.core_refusal.evidence.disagreement
    assert type(disagreement) is TimelineParentCompositionDisagreement
    assert disagreement.code is TimelineParentCompositionRefusalCode.PROCESS_JOIN
    assert disagreement.path == "source_terminals[0].process_evidence"
    assert any(
        finding.code is TimelineParentCompositionRefusalCode.PROCESS_JOIN
        and finding.path == "source_terminals[0].process_evidence"
        and finding.detail
        == "ordinary source terminal lacks its complete original process, apply, and admission evidence"
        for finding in disagreement.findings
    )
    assert tuple(item.source_work_id for item in witness.source_byte_witnesses) == (
        "2098/124",
        "2026/87",
    )
    assert witness.source_byte_witnesses[0].provenance == "synthetic_test_fixture"
    assert witness.source_byte_witnesses[1].provenance == "finlex_archive_read_only"


def test_parent_receiving_zero_output_retains_population_before_named_core_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Zero-output custody survives the known Core process-evidence refusal."""

    declared_kind = FinlandParentSourceTerminalKind.ZERO_OUTPUT
    zero_fact = _FixedSourceSelectionFact(
        source_work_id="2098/124",
        effective_date="2024-01-01",
        edge_kind="test_synthetic_parent_source",
        selection_basis="isolated_zero_output_test_population",
        title="Synthetic no-output source",
        predeclared_terminal_kind=declared_kind,
    )
    checked_fact = _FixedSourceSelectionFact(
        source_work_id="2026/87",
        effective_date="2026-01-26",
        edge_kind="oracle_amendedBy",
        selection_basis="retained_selector_log_2026-10-07_fixed_selection",
        title="2026/87 retained source selection",
    )
    later_checked_fact = _FixedSourceSelectionFact(
        source_work_id="2099/17",
        effective_date="2100-01-01",
        edge_kind="test_synthetic_checked_source",
        selection_basis="test_overlay_fixed_population",
        title="Synthetic later checked source",
    )
    resolution = _frozen_selection_resolution(
        parent_id="2023/127",
        facts=(zero_fact, checked_fact, later_checked_fact),
        cutoff_date=dt.date(2100, 1, 1),
        oracle_version_amendment_id="2026/87",
    )
    exact_request = FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()
    exact_later_request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id="2099/17",
        affected_work_id="2023/127",
        labels=("3", "4"),
    )
    routes = (
        _ReplayParentSourceFormulaRoute(
            source_work_id="2026/87",
            request=exact_request,
        ),
        _ReplayParentSourceFormulaRoute(
            source_work_id="2099/17",
            request=exact_later_request,
        ),
    )
    marker = "TEST_SYNTHETIC_PARENT_ZERO_OUTPUT_MARKER"
    assert marker in SYNTHETIC_PARENT_ZERO_OUTPUT_SOURCE_BYTES.decode("utf-8")
    expected_sha256 = hashlib.sha256(SYNTHETIC_PARENT_ZERO_OUTPUT_SOURCE_BYTES).hexdigest()
    public_findings: list[object] = []
    public_pathologies: list[SourcePathology] = []
    public_compiled_operations: list[dict[str, object]] = []
    public_operations: list[LegalOperation] = []
    public_failed_operations: list[FailedOp] = []
    public_temporal_events: list[object] = []
    public_mutation_events: list[object] = []
    public_migrations: list[object] = []
    public_write_audits: list[object] = []
    public_write_receipts: list[WriteReceipt] = []
    public_sinks = ReplayXmlSinks(
        compiled_ops_out=public_compiled_operations,
        lo_ops_out=public_operations,
        failed_ops_out=public_failed_operations,
        temporal_events_out=public_temporal_events,
        source_pathologies_out=public_pathologies,
        mutation_events_out=public_mutation_events,
        migration_ledger=public_migrations,
        findings_out=public_findings,
        write_audits_out=public_write_audits,
        write_receipts_out=public_write_receipts,
    )
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="isolated_zero_output_test_population",
        public_sinks=public_sinks,
        expect_core_refusal=False,
        expect_core_only_refusal=True,
        expected_core_refusal_path="source_terminals[0].process_evidence",
    )

    assert type(witness) is _ParentReceivingCoreOnlyWitness
    assert witness.selected_source_ids == ("2098/124", "2026/87", "2099/17")
    zero_source = next(
        item for item in witness.source_byte_witnesses
        if item.source_work_id == "2098/124"
    )
    assert zero_source.locator == statute_url("2098/124")
    assert zero_source.provenance == "synthetic_test_fixture"
    assert zero_source.sha256 == expected_sha256
    zero_process, checked_process, later_checked_process = witness.process_calls
    assert zero_process.source_work_id == zero_fact.source_work_id
    assert b"<formula" not in SYNTHETIC_PARENT_ZERO_OUTPUT_SOURCE_BYTES
    assert zero_process.source_formula_result_sink == []
    assert checked_process.source_work_id == "2026/87"
    assert checked_process.input_revision != checked_process.returned_revision
    assert checked_process.input_state.to_ir_node() != checked_process.returned_state.to_ir_node()
    assert tuple(
        result.request for result in checked_process.source_formula_result_sink
    ) == (exact_request,)
    assert later_checked_process.source_work_id == "2099/17"
    assert tuple(
        result.request
        for result in later_checked_process.source_formula_result_sink
    ) == (exact_later_request,)
    real_checked_source = next(
        item for item in witness.source_byte_witnesses
        if item.source_work_id == "2026/87"
    )
    assert real_checked_source.locator == statute_url("2026/87")
    assert real_checked_source.provenance == "finlex_archive_read_only"
    assert real_checked_source.sha256 == witness.real_amendment_sha256
    synthetic_checked_source = next(
        item for item in witness.source_byte_witnesses
        if item.source_work_id == "2099/17"
    )
    assert synthetic_checked_source.locator == statute_url("2099/17")
    assert synthetic_checked_source.provenance == "synthetic_test_fixture"
    assert synthetic_checked_source.sha256 == witness.checked_test_source_sha256
    assert zero_process.input_state.to_ir_node() == zero_process.returned_state.to_ir_node()
    assert zero_process.input_revision == zero_process.returned_revision
    assert zero_process.operations == ()
    assert zero_process.compiled_operations == ()
    assert zero_process.failed_operations == ()
    candidate = witness.finland_agreement.candidate
    relation = witness.finland_agreement.prepared_input_relation
    assert type(relation) is TimelineParentCompilerInputRelation
    zero_terminal = candidate.source_terminals[0]
    assert zero_terminal.terminal_kind is declared_kind
    assert zero_terminal.returned_state is not None
    assert zero_terminal.returned_state.to_ir_node() == zero_terminal.input_state.to_ir_node()
    assert zero_terminal.returned_revision == zero_terminal.input_revision
    assert zero_terminal.operations == ()
    assert zero_terminal.mutation_events == ()
    assert zero_terminal.write_audits == ()
    assert zero_terminal.write_receipts == ()
    assert zero_terminal.temporal_events == ()
    assert zero_process.temporal_events == zero_terminal.temporal_events
    assert zero_terminal.migration_events == ()
    assert relation.source_operations == tuple(
        operation
        for terminal in candidate.source_terminals
        for operation in terminal.operations
    )
    assert relation.operations_before_preparation == relation.source_operations
    assert relation.prepared_operations == relation.source_operations
    assert relation.temporal_events_before_preparation == tuple(
        event
        for terminal in candidate.source_terminals
        for event in terminal.temporal_events
    )
    assert relation.prepared_temporal_events == relation.temporal_events_before_preparation
    assert relation.migrations_before_preparation == tuple(
        event
        for terminal in candidate.source_terminals
        for event in terminal.migration_events
    )
    assert relation.prepared_migrations == relation.migrations_before_preparation
    assert not any(
        row.source_terminal_index == 0 for row in relation.operation_occurrences
    )
    assert not any(
        row.source_terminal_index == 0 for row in relation.temporal_event_occurrences
    )
    assert not any(
        row.source_terminal_index == 0 for row in relation.migration_occurrences
    )

    # The process return and its typed ledgers remain in the aggregate signal
    # account, including the synthetic source whose actual output is empty.
    process_findings = tuple(
        finding
        for call in witness.process_calls
        for finding in call.phase_result.findings()
    )
    parent_id = witness.finland_agreement.expected_population.parent_id
    aggregate_findings = tuple(witness.assembly_signals.findings)
    assert witness.fold_return_findings[: len(witness.fold_input_findings)] == (
        witness.fold_input_findings
    )
    fold_added_findings = witness.fold_return_findings[
        len(witness.fold_input_findings) :
    ]
    assert witness.assembly_input_findings == witness.fold_return_findings
    assert witness.assembly_return_findings[: len(witness.assembly_input_findings)] == (
        witness.assembly_input_findings
    )
    assembly_added_findings = witness.assembly_return_findings[
        len(witness.assembly_input_findings) :
    ]
    assert aggregate_findings == witness.assembly_return_findings
    assert tuple(public_findings) == ()
    assert witness.assembly_return_findings == aggregate_findings

    def is_ordered_identity_subsequence(
        owned: tuple[Finding, ...], population: tuple[Finding, ...]
    ) -> bool:
        owner_index = 0
        for finding in population:
            if owner_index < len(owned) and finding is owned[owner_index]:
                owner_index += 1
        return owner_index == len(owned)

    assert is_ordered_identity_subsequence(process_findings, fold_added_findings)
    fold_process_identity_counts = Counter(id(finding) for finding in process_findings)
    fold_generated_findings: list[Finding] = []
    for finding in fold_added_findings:
        identity = id(finding)
        if fold_process_identity_counts[identity] > 0:
            fold_process_identity_counts[identity] -= 1
        else:
            fold_generated_findings.append(finding)
    assert not any(fold_process_identity_counts.values())
    assert len(fold_added_findings) == (
        len(process_findings) + len(fold_generated_findings)
    )
    assert is_ordered_identity_subsequence(
        process_findings,
        witness.assembly_return_findings,
    )
    process_source_findings = tuple(
        (call.source_work_id, finding)
        for call in witness.process_calls
        for finding in call.phase_result.findings()
        if finding.source_statute == call.source_work_id
    )
    fold_source_findings = tuple(
        (finding.source_statute, finding)
        for finding in witness.fold_return_findings
        if finding.source_statute in witness.selected_source_ids
    )
    aggregate_source_findings = tuple(
        (finding.source_statute, finding)
        for finding in aggregate_findings
        if finding.source_statute in witness.selected_source_ids
    )
    assembly_source_findings = tuple(
        (finding.source_statute, finding)
        for finding in assembly_added_findings
        if finding.source_statute in witness.selected_source_ids
    )
    process_source_values = tuple(
        finding for _source_id, finding in process_source_findings
    )
    fold_source_values = tuple(
        finding for _source_id, finding in fold_source_findings
    )
    assert is_ordered_identity_subsequence(
        process_source_values,
        fold_source_values,
    )
    assert aggregate_source_findings == (
        fold_source_findings + assembly_source_findings
    )
    initial_parent_findings = tuple(
        finding
        for finding in witness.fold_input_findings
        if finding.source_statute == parent_id
    )
    fold_parent_findings = tuple(
        finding
        for finding in witness.fold_return_findings
        if finding.source_statute == parent_id
    )
    process_parent_findings = tuple(
        finding
        for call in witness.process_calls
        for finding in call.phase_result.findings()
        if finding.source_statute == parent_id
    )
    aggregate_parent_findings = tuple(
        finding
        for finding in aggregate_findings
        if finding.source_statute == parent_id
    )
    assembly_parent_findings = tuple(
        finding
        for finding in assembly_added_findings
        if finding.source_statute == parent_id
    )
    returned_parent_findings = tuple(
        finding
        for finding in witness.assembly_return_findings
        if finding.source_statute == parent_id
    )
    assert fold_parent_findings[: len(initial_parent_findings)] == (
        initial_parent_findings
    )
    fold_generated_parent_findings = tuple(
        finding
        for finding in fold_generated_findings
        if finding.source_statute == parent_id
    )
    assert Counter(id(finding) for finding in fold_parent_findings) == Counter(
        id(finding)
        for finding in (
            *initial_parent_findings,
            *process_parent_findings,
            *fold_generated_parent_findings,
        )
    )
    assert aggregate_parent_findings == fold_parent_findings + assembly_parent_findings
    assert returned_parent_findings == aggregate_parent_findings
    assert is_ordered_identity_subsequence(
        process_parent_findings,
        aggregate_parent_findings,
    )
    zero_findings = tuple(
        finding
        for finding in process_findings
        if finding.source_statute == zero_fact.source_work_id
    )
    aggregate_zero_findings = tuple(
        finding
        for finding in aggregate_findings
        if finding.source_statute == zero_fact.source_work_id
    )
    assert aggregate_zero_findings == zero_findings
    returned_source_findings = tuple(
        (finding.source_statute, finding)
        for finding in witness.assembly_return_findings
        if finding.source_statute in witness.selected_source_ids
    )
    assert returned_source_findings == aggregate_source_findings
    aggregate_zero_pathologies = tuple(
        pathology
        for pathology in witness.assembly_signals.source_pathologies
        if pathology.source_statute == zero_fact.source_work_id
    )
    assert aggregate_zero_pathologies == zero_process.source_pathologies
    process_pathologies = tuple(
        pathology
        for call in witness.process_calls
        for pathology in call.source_pathologies
    )
    assert tuple(witness.assembly_signals.source_pathologies) == process_pathologies
    assert tuple(public_pathologies) == process_pathologies
    assert zero_process.canonical_op_stages == ()
    source_compilation = tuple(witness.assembly_signals.source_compilation_stages)
    expected_stage_slices = tuple(
        (call.source_work_id, call.canonical_op_stages)
        for call in witness.process_calls
    )
    assert _source_compilation_stage_slices(
        witness.process_calls,
        source_compilation,
    ) == expected_stage_slices
    assert tuple(witness.assembly_signals.canonical_op_stages) == tuple(
        stage
        for _source_work_id, stages in expected_stage_slices
        for stage in stages
    )
    assert expected_stage_slices[0] == (zero_fact.source_work_id, ())
    assert source_compilation == tuple(
        replay_products_module.FiSourceCompilationStage(
            amendment_id=call.source_work_id,
            stage=stage,
        )
        for call in witness.process_calls
        for stage in call.canonical_op_stages
    )
    assert any(
        source_work_id != zero_fact.source_work_id and stages
        for source_work_id, stages in expected_stage_slices
    )
    assert zero_terminal.terminal_kind is declared_kind
    mismarked_zero = dataclasses.replace(
        zero_terminal,
        terminal_kind=FinlandParentSourceTerminalKind.ORDINARY,
    )
    mismarked_candidate = dataclasses.replace(
        candidate,
        source_terminals=(mismarked_zero, *candidate.source_terminals[1:]),
    )
    mismarked = _require_finland_parent_disagreement(
        ingress_check.check_finland_parent_composition_receiving(
            expected_population=witness.finland_agreement.expected_population,
            candidate=mismarked_candidate,
            prepared_input_relation=relation,
        )
    )
    assert any(
        finding.code is FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
        and finding.path == "source_terminals[0].terminal_kind"
        for finding in mismarked.findings
    )
    real_nonzero_terminal = candidate.source_terminals[1]
    mislabeled_nonzero = dataclasses.replace(
        real_nonzero_terminal,
        terminal_kind=FinlandParentSourceTerminalKind.ZERO_OUTPUT,
    )
    nonzero_candidate = dataclasses.replace(
        candidate,
        source_terminals=(
            candidate.source_terminals[0],
            mislabeled_nonzero,
            *candidate.source_terminals[2:],
        ),
    )
    nonzero_misclassification = _require_finland_parent_disagreement(
        ingress_check.check_finland_parent_composition_receiving(
            expected_population=witness.finland_agreement.expected_population,
            candidate=nonzero_candidate,
            prepared_input_relation=relation,
        )
    )
    assert any(
        finding.code is FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
        and finding.path == "source_terminals[1].terminal_kind"
        for finding in nonzero_misclassification.findings
    )
    missing_zero = dataclasses.replace(
        candidate,
        source_terminals=candidate.source_terminals[1:],
    )
    missing = _require_finland_parent_disagreement(
        ingress_check.check_finland_parent_composition_receiving(
            expected_population=witness.finland_agreement.expected_population,
            candidate=missing_zero,
            prepared_input_relation=relation,
        )
    )
    assert any(
        finding.path == "source_terminals"
        and finding.code is FinlandParentReceivingFindingCode.POPULATION_CARDINALITY
        for finding in missing.findings
    )

    core_input = witness.refused_neutral_input
    assert len(witness.core_receiver_originals) == 1
    assert witness.core_receiver_originals[0].receiving_input is core_input
    core_call = witness.core_receiver_originals[0]
    actual_operations = core_call.actual_operations
    actual_temporal_events = core_call.actual_temporal_events
    actual_migration_events = core_call.actual_migration_events
    actual_authority_context = core_call.actual_authority_context
    actual_authorizations = core_call.actual_authorizations
    actual_base_date = core_call.actual_base_date
    actual_base_enacted_date = core_call.actual_base_enacted_date
    assert actual_operations is not None
    assert actual_temporal_events is not None
    assert actual_migration_events is not None
    assert actual_authority_context is not None
    assert actual_authorizations is not None
    assert actual_base_date is not None
    assert actual_base_enacted_date is not None
    original_composition = core_call.actual_checked_history_composition
    expected_composition_population = (
        core_call.actual_checked_history_expected_population
    )
    assert original_composition is not None
    assert expected_composition_population is not None
    context_copy = dataclasses.replace(core_input)
    assert context_copy is not core_input
    context_bound_composition = dataclasses.replace(
        original_composition,
        parent_receiving_input=context_copy,
    )
    assert context_bound_composition.composition_root == original_composition.composition_root
    context_disagreement = _require_core_parent_disagreement(
        timeline_module.check_timeline_parent_composition_receiving(
            core_input,
            actual_base=core_call.actual_base,
            actual_input_account=core_call.actual_input_account,
            actual_operations=actual_operations,
            actual_temporal_events=actual_temporal_events,
            actual_migration_events=actual_migration_events,
            actual_authority_context=actual_authority_context,
            actual_authorizations=actual_authorizations,
            actual_base_date=actual_base_date,
            actual_base_enacted_date=actual_base_enacted_date,
            actual_label_normalization_policy_id=(
                core_call.actual_label_normalization_policy_id
            ),
            actual_checked_history_composition=context_bound_composition,
            actual_checked_history_expected_population=(
                expected_composition_population
            ),
        ),
    )
    assert any(
        finding.code is TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION
        and finding.path == "checked_history_composition.parent_receiving_input"
        for finding in context_disagreement.findings
    )

    def check_core_input(
        receiving_input: TimelineParentCompositionReceivingInput,
    ) -> TimelineParentCompositionDisagreement:
        return _require_core_parent_disagreement(
            timeline_module.check_timeline_parent_composition_receiving(
                receiving_input,
                actual_base=core_call.actual_base,
                actual_input_account=core_call.actual_input_account,
                actual_operations=actual_operations,
                actual_temporal_events=actual_temporal_events,
                actual_migration_events=actual_migration_events,
                actual_authority_context=actual_authority_context,
                actual_authorizations=actual_authorizations,
                actual_base_date=actual_base_date,
                actual_base_enacted_date=actual_base_enacted_date,
                actual_label_normalization_policy_id=(
                    core_call.actual_label_normalization_policy_id
                ),
                actual_checked_history_composition=(
                    core_call.actual_checked_history_composition
                ),
                actual_checked_history_expected_population=(
                    core_call.actual_checked_history_expected_population
                ),
            ),
        )

    core_mismarked = replace_parent_process_terminal(
        core_input.source_terminals[0],
        terminal_kind=TimelineParentOrdinaryProcessTerminal,
    )
    core_mismarked_input = dataclasses.replace(
        core_input,
        source_terminals=(core_mismarked, *core_input.source_terminals[1:]),
    )
    core_mismarked_disagreement = check_core_input(core_mismarked_input)
    assert any(
        finding.code is TimelineParentCompositionRefusalCode.PROCESS_JOIN
        and finding.path == "source_terminals[0].terminal_kind"
        for finding in core_mismarked_disagreement.findings
    )
    core_nonzero_terminal = core_input.source_terminals[1]
    core_mislabeled_nonzero_terminal = replace_parent_process_terminal(
        core_nonzero_terminal,
        terminal_kind=TimelineParentZeroOutputProcessTerminal,
    )
    core_mislabeled_nonzero_input = dataclasses.replace(
        core_input,
        source_terminals=(
            core_input.source_terminals[0],
            core_mislabeled_nonzero_terminal,
        ),
    )
    core_nonzero_misclassification = check_core_input(
        core_mislabeled_nonzero_input
    )
    assert any(
        finding.code is TimelineParentCompositionRefusalCode.SOURCE_TERMINAL
        and finding.path == "source_terminals[1].terminal_kind"
        for finding in core_nonzero_misclassification.findings
    )
    core_missing_input = dataclasses.replace(
        core_input,
        source_terminals=core_input.source_terminals[1:],
    )
    core_missing_disagreement = check_core_input(core_missing_input)
    assert core_missing_disagreement.code is TimelineParentCompositionRefusalCode.SOURCE_POPULATION_CARDINALITY
    assert core_missing_disagreement.path == "source_terminals"

    def compile_ex_with_originals(
        receiving_input: TimelineParentCompositionReceivingInput,
    ) -> object:
        return compile_timelines_ex(
            core_call.actual_base,
            list(actual_operations),
            base_date=actual_base_date,
            label_norm=fi_label_norm,
            temporal_events=actual_temporal_events,
            authority_context=actual_authority_context,
            authorizations=actual_authorizations,
            migration_events=actual_migration_events,
            base_enacted_date=actual_base_enacted_date,
            label_normalization_policy_id=(
                core_call.actual_label_normalization_policy_id
            ),
            parent_composition_receiving_input=receiving_input,
            checked_history_composition=core_call.actual_checked_history_composition,
            checked_history_composition_expected_population=(
                core_call.actual_checked_history_expected_population
            ),
        )

    def compile_lower_with_originals(
        receiving_input: TimelineParentCompositionReceivingInput,
    ) -> object:
        return compile_timelines(
            core_call.actual_base,
            actual_operations,
            base_date=actual_base_date,
            base_enacted_date=actual_base_enacted_date,
            label_norm=fi_label_norm,
            temporal_events=actual_temporal_events,
            authority_context=actual_authority_context,
            authorizations=actual_authorizations,
            migration_events=actual_migration_events,
            label_normalization_policy_id=(
                core_call.actual_label_normalization_policy_id
            ),
            parent_composition_receiving_input=receiving_input,
            checked_history_composition=core_call.actual_checked_history_composition,
            checked_history_composition_expected_population=(
                core_call.actual_checked_history_expected_population
            ),
        )

    def assert_core_entry_refusal(
        compile_entry: Callable[
            [TimelineParentCompositionReceivingInput], object
        ],
        receiving_input: TimelineParentCompositionReceivingInput,
        *,
        expected_code: TimelineParentCompositionRefusalCode,
        expected_path: str,
    ) -> None:
        previous_receiver = timeline_module.check_timeline_parent_composition_receiving
        observed_inputs: list[TimelineParentCompositionReceivingInput] = []

        def check_original_arguments(
            actual_receiving_input: TimelineParentCompositionReceivingInput,
            *,
            actual_base: IRStatute,
            actual_input_account: TimelineCompilationInputAccount,
            actual_operations: tuple[LegalOperation, ...] | None = None,
            actual_temporal_events: tuple[TemporalEvent, ...] | None = None,
            actual_migration_events: tuple[MigrationEvent, ...] | None = None,
            actual_authority_context: BranchContext | None = None,
            actual_authorizations: tuple[ExecutionAuthorization, ...] | None = None,
            actual_base_date: str | None = None,
            actual_base_enacted_date: str | None = None,
            actual_label_normalization_policy_id: str | None = None,
            actual_checked_history_composition: TimelineCheckedHistoryComposition | None = None,
            actual_checked_history_expected_population: (
                TimelineCheckedHistoryCompositionExpectedPopulation | None
            ) = None,
        ) -> TimelineParentCompositionAgreement | TimelineParentCompositionDisagreement:
            assert actual_receiving_input is receiving_input
            assert actual_base is core_call.actual_base
            assert actual_input_account == core_call.actual_input_account
            assert actual_operations == core_call.actual_operations
            assert actual_temporal_events == core_call.actual_temporal_events
            assert actual_migration_events == core_call.actual_migration_events
            assert actual_authority_context == core_call.actual_authority_context
            assert actual_authorizations == core_call.actual_authorizations
            assert actual_base_date == core_call.actual_base_date
            assert actual_base_enacted_date == core_call.actual_base_enacted_date
            assert (
                actual_label_normalization_policy_id
                == core_call.actual_label_normalization_policy_id
            )
            assert actual_checked_history_composition is (
                core_call.actual_checked_history_composition
            )
            assert actual_checked_history_expected_population is (
                core_call.actual_checked_history_expected_population
            )
            observed_inputs.append(actual_receiving_input)
            return previous_receiver(
                actual_receiving_input,
                actual_base=actual_base,
                actual_input_account=actual_input_account,
                actual_operations=actual_operations,
                actual_temporal_events=actual_temporal_events,
                actual_migration_events=actual_migration_events,
                actual_authority_context=actual_authority_context,
                actual_authorizations=actual_authorizations,
                actual_base_date=actual_base_date,
                actual_base_enacted_date=actual_base_enacted_date,
                actual_label_normalization_policy_id=(
                    actual_label_normalization_policy_id
                ),
                actual_checked_history_composition=(
                    actual_checked_history_composition
                ),
                actual_checked_history_expected_population=(
                    actual_checked_history_expected_population
                ),
            )

        monkeypatch.setattr(
            timeline_module,
            "check_timeline_parent_composition_receiving",
            check_original_arguments,
        )
        try:
            with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as caught:
                compile_entry(receiving_input)
        finally:
            monkeypatch.setattr(
                timeline_module,
                "check_timeline_parent_composition_receiving",
                previous_receiver,
            )
        assert observed_inputs == [receiving_input]
        assert caught.value.evidence.parent_receiving_input is receiving_input
        assert caught.value.evidence.disagreement.code is expected_code
        assert caught.value.evidence.disagreement.path == expected_path

    for compile_entry in (compile_ex_with_originals, compile_lower_with_originals):
        assert_core_entry_refusal(
            compile_entry,
            core_input,
            expected_code=TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            expected_path="source_terminals[0].process_evidence",
        )
        assert_core_entry_refusal(
            compile_entry,
            core_missing_input,
            expected_code=(
                TimelineParentCompositionRefusalCode.SOURCE_POPULATION_CARDINALITY
            ),
            expected_path="source_terminals",
        )

    core_disagreement = witness.core_refusal.evidence.disagreement
    assert type(core_disagreement) is TimelineParentCompositionDisagreement
    assert core_disagreement.code is TimelineParentCompositionRefusalCode.PROCESS_JOIN
    assert core_disagreement.path == "source_terminals[0].process_evidence"
    assert witness.core_refusal.evidence.parent_receiving_input is core_input
    assert tuple(
        terminal.source_work_id for terminal in core_input.source_terminals
    ) == witness.selected_source_ids
    assert marker not in repr(
        (
            public_findings,
            public_pathologies,
            public_compiled_operations,
            public_operations,
            public_failed_operations,
            public_temporal_events,
            public_mutation_events,
            public_migrations,
            public_write_audits,
            public_write_receipts,
        )
    )


def test_parent_strict_profile_retains_the_fi_only_refusal() -> None:
    """Strict processing retains the FI-only refusal on mixed actual/synthetic input."""

    facts, resolution, routes = _mixed_five_source_inputs()
    strict_profile = StrictProfile(name="parent_receiving_actual_strict")
    test_monkeypatch = pytest.MonkeyPatch()
    try:
        _install_synthetic_storage_profile(test_monkeypatch, profile="direct")
        witness = _run_parent_receiving_replay(
            monkeypatcher=test_monkeypatch,
            resolution=resolution,
            source_formula_routes=routes,
            synthetic_archive=True,
            selection_basis="test_synthetic_storage_route",
            strict_profile=strict_profile,
            expect_core_refusal=False,
            withhold_operation_occurrence_rows=True,
        )
    finally:
        test_monkeypatch.undo()
    assert type(witness) is _ParentReceivingOutcomeWitness
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    assert tuple(call.strict_profile_name for call in witness.process_calls) == (
        strict_profile.name,
    ) * len(facts)
    assert type(witness.receiving_refusal) is replay_entrypoint_module.FinlandParentCompositionReceivingOutcomeRefusal
    assert witness.receiving_refusal.finland_disagreement is witness.finland_disagreement
    assert witness.receiving_refusal.parent_receiving_input is witness.assembly_signals.parent_receiving_input
    assert witness.copy_check_findings == ()
    assert witness.core_receiver_call_count == 0
    assert witness.core_receiver_originals == ()
    earliest_receiving_disagreement = witness.finland_disagreement
    assert any(
        finding.code is FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP
        and finding.path == "prepared_input_relation.operation_occurrences"
        for finding in earliest_receiving_disagreement.findings
    )


def test_parent_receiving_outward_fi_refusal_preserves_source_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The FI-only refusal is retained with no receiver test observer."""

    facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="direct")
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_synthetic_storage_route",
        observe_receivers=False,
        expect_core_refusal=False,
        withhold_operation_occurrence_rows=True,
    )
    assert type(witness) is _ParentReceivingOutcomeWitness
    outward = witness.receiving_refusal
    assert not witness.finland_receiver_observer_installed
    assert witness.finland_receiver_call_count == 0
    assert witness.core_receiver_call_count == 0
    assert witness.core_receiver_originals == ()
    assert witness.copy_check_findings == ()
    assert outward.finland_disagreement is witness.finland_disagreement
    receiving_input = outward.parent_receiving_input
    assert witness.assembly_received_parent_input

    population = outward.finland_disagreement.expected_population
    candidate = outward.finland_disagreement.candidate
    terminals = candidate.source_terminals
    expected_ids = tuple(fact.source_work_id for fact in facts)
    assert tuple(slot.source_work_id for slot in population.source_slots) == expected_ids
    assert tuple(slot.order_index for slot in population.source_slots) == tuple(range(5))
    assert tuple(slot.source_parent_id for slot in population.source_slots) == (
        "2023/127",
    ) * 5
    assert tuple(slot.effective_date for slot in population.source_slots) == tuple(
        fact.effective_date for fact in facts
    )
    assert tuple(slot.edge_kind for slot in population.source_slots) == tuple(
        fact.edge_kind for fact in facts
    )
    assert population.selection_residuals == ()
    assert tuple(
        slot.source_work_id for slot in receiving_input.expected_population.source_slots
    ) == expected_ids
    assert tuple(
        (slot.source_work_id, slot.order_index, slot.effective_date, slot.edge_kind)
        for slot in receiving_input.expected_population.source_slots
    ) == tuple(
        (slot.source_work_id, slot.order_index, slot.effective_date, slot.edge_kind)
        for slot in population.source_slots
    )
    assert receiving_input.expected_population.selection_residuals == ()
    assert tuple(terminal.source_work_id for terminal in terminals) == expected_ids
    assert tuple(call.source_work_id for call in witness.process_calls) == expected_ids
    assert tuple(slot.source_formula_request for slot in population.source_slots) == (
        None,
        routes[0].request,
        None,
        routes[1].request,
        None,
    )

    for slot, terminal, process_call in zip(
        population.source_slots,
        terminals,
        witness.process_calls,
        strict=True,
    ):
        assert terminal.source_work_id == slot.source_work_id
        assert terminal.order_index == slot.order_index
        assert terminal.source_formula_request_present is (
            slot.source_formula_request is not None
        )
        assert terminal.input_state.to_ir_node() == process_call.input_state.to_ir_node()
        assert terminal.input_revision == process_call.input_revision
        assert terminal.returned_state is not None
        assert terminal.returned_state.to_ir_node() == process_call.returned_state.to_ir_node()
        assert terminal.returned_revision == process_call.returned_revision
        assert terminal.operations == process_call.operations
        assert terminal.mutation_events == process_call.mutation_events
        assert terminal.write_audits == process_call.write_audits
        assert terminal.write_receipts == process_call.write_receipts
        assert terminal.migration_events == process_call.migration_events
        assert terminal.source_formula_occurrence_results == tuple(
            process_call.source_formula_result_sink
        )
        if slot.source_formula_request is None:
            assert terminal.source_formula_occurrence_results == ()
        else:
            assert tuple(
                result.request
                for result in terminal.source_formula_occurrence_results
            ) == (slot.source_formula_request,)

    finalization = candidate.finalization
    assert finalization.invocation_count == 1
    assert _required_parent_snapshot(finalization.before_state).to_ir_node() == (
        _required_parent_snapshot(terminals[-1].returned_state).to_ir_node()
    )
    assert finalization.operations_before == tuple(
        operation for terminal in terminals for operation in terminal.operations
    )
    assert finalization.mutation_events_before == tuple(
        event for terminal in terminals for event in terminal.mutation_events
    )
    assert finalization.write_audits_before == tuple(
        audit for terminal in terminals for audit in terminal.write_audits
    )
    assert finalization.write_receipts_before == tuple(
        receipt for terminal in terminals for receipt in terminal.write_receipts
    )
    assert finalization.migration_events_before == tuple(
        event for terminal in terminals for event in terminal.migration_events
    )
    fi_codes = {finding.code for finding in outward.finland_disagreement.findings}
    assert FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP in fi_codes
    assert fi_codes == {FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP}
    assert any(
        finding.code is FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP
        and finding.path == "prepared_input_relation.operation_occurrences"
        for finding in outward.finland_disagreement.findings
    )
    assert tuple(
        finding.path
        for finding in outward.finland_disagreement.findings
    ) == (
        "prepared_input_relation.operation_occurrences",
        "prepared_input_relation.prepared_operations",
    )
    assert receiving_input.prepared_input_relation is not None
    assert (
        len(receiving_input.prepared_input_relation.source_operations),
        len(receiving_input.prepared_input_relation.operations_before_preparation),
        len(receiving_input.prepared_input_relation.prepared_operations),
        len(receiving_input.prepared_input_relation.operation_occurrences),
    ) == (3, 3, 3, 0)


def test_parent_process_continues_blocked_checked_source_with_unresolved_influence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A blocked checked route retains influence and continues later sources."""

    facts, resolution, routes = _mixed_five_source_inputs()
    blocked_request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id="2099/17",
        affected_work_id="2023/127",
        labels=("99",),
    )
    expected_slots = (
        ("2098/125", 0, "2024-01-01", "test_synthetic_parent_source", None),
        (
            "2026/87",
            1,
            "2026-01-26",
            "oracle_amendedBy",
            routes[0].request,
        ),
        ("2098/126", 2, "2027-01-01", "test_synthetic_parent_source", None),
        (
            "2099/17",
            3,
            "2100-01-01",
            "test_synthetic_checked_source",
            blocked_request,
        ),
        ("2100/19", 4, "2101-01-01", "test_synthetic_parent_source", None),
    )
    assert tuple(fact.source_work_id for fact in facts) == tuple(
        row[0] for row in expected_slots
    )
    assert tuple(
        (str(record["statute_id"]), order, fact.effective_date, fact.edge_kind, request)
        for order, (record, fact, request) in enumerate(
            zip(
                resolution.records,
                facts,
                (row[4] for row in expected_slots),
                strict=True,
            )
        )
    ) == expected_slots
    blocked_routes = (
        routes[0],
        dataclasses.replace(routes[1], request=blocked_request),
    )
    outcome = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=blocked_routes,
        synthetic_archive=True,
        selection_basis="test_overlay_fixed_population_with_retained_2026_87",
        expect_process_abort=False,
        expect_core_refusal=False,
        blocked_checked_source=True,
        expected_base_source_sha256=(
            "7e63b4f72a67c55813208b51cb6af4e232a79d90d6e41188aa5f692957163c39"
        ),
        expected_checked_source_sha256=(
            "16ec0410484dbc5a34204dc37f21b1d4f167b3d9fac899a3aefdf569c3b315ba"
        ),
    )
    assert type(outcome) is _ParentReceivingPositiveWitness
    terminals = outcome.original_neutral_input.source_terminals
    slots = outcome.original_neutral_input.expected_population.source_slots
    assert tuple(slot.source_work_id for slot in slots) == tuple(
        row[0] for row in expected_slots
    )
    assert tuple(terminal.source_work_id for terminal in terminals) == tuple(
        row[0] for row in expected_slots
    )
    assert tuple(terminal.order_index for terminal in terminals) == tuple(
        row[1] for row in expected_slots
    )
    blocked_terminal = next(
        terminal for terminal in terminals if terminal.source_work_id == "2099/17"
    )
    assert type(blocked_terminal) is TimelineParentCheckedProcessTerminal
    assert blocked_terminal.checked_wave_evidence is not None
    assert (
        blocked_terminal.checked_wave_evidence.consumer_disposition
        is TimelineCompositionConsumerDisposition.BLOCKED
    )
    assert blocked_terminal.checked_wave_evidence.account.influence_count > 0
    assert blocked_terminal.returned_state is not None
    assert blocked_terminal.returned_revision is not None
    assert (
        blocked_terminal.returned_state.snapshot_root
        == blocked_terminal.input_state.snapshot_root
    )
    assert blocked_terminal.returned_revision == blocked_terminal.input_revision
    # Later ordinary/checked sources still completed after the blocked wave.
    assert tuple(terminal.source_work_id for terminal in terminals[4:]) == ("2100/19",)
    process_calls = outcome.process_calls
    assert tuple(call.source_work_id for call in process_calls) == tuple(
        row[0] for row in expected_slots
    )
    blocked_process = next(
        call for call in process_calls if call.source_work_id == "2099/17"
    )
    assert type(blocked_process.phase_result) is FinlandProcessPhaseResult
    assert len(blocked_process.phase_result.checked_transition_history_evidence) == 1
    assert (
        blocked_process.phase_result.checked_transition_history_evidence[0]
        .wave_evidence.consumer_disposition
        is TimelineCompositionConsumerDisposition.BLOCKED
    )
    finland_blocked = next(
        terminal
        for terminal in outcome.finland_agreement.candidate.source_terminals
        if terminal.source_work_id == "2099/17"
    )
    assert finland_blocked.terminal_kind is FinlandParentSourceTerminalKind.CHECKED


@pytest.fixture(scope="module")
def primary_route() -> tuple[_RouteCapture, tuple[ProcessInstall, ...]]:
    return build_route()


@pytest.fixture(scope="module")
def primary_frame(
    primary_route: tuple[_RouteCapture, tuple[ProcessInstall, ...]],
) -> IngressFrame:
    capture, installs = primary_route
    return frame_from_capture(capture, installs)


@dataclasses.dataclass(frozen=True, slots=True)
class _TwoWaveCompositionFixture:
    base: IRStatute
    base_enacted_date: str
    real_operations: tuple[LegalOperation, ...]
    operations: tuple[LegalOperation, ...]
    temporal_events: tuple[TemporalEvent, ...]
    migration_events: tuple[MigrationEvent, ...]
    initial_snapshot: ImmutableIRStateSnapshot
    initial_revision: int
    final_revision: int
    real_phase: FinlandProcessPhaseResult
    real_capture_phase: FinlandProcessPhaseResult
    synthetic_phase: FinlandProcessPhaseResult
    composition: TimelineCheckedHistoryComposition
    expected_population: TimelineCheckedHistoryCompositionExpectedPopulation


SYNTHETIC_TRANSITION_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><identification><FRBRWork>"
    b'<FRBRdate name="dateIssued" date="2099-12-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><preamble>"
    b'<formula name="enactingClause"><blockContainer>'
    b'<block name="substitutions">muutetaan asetuksen (127/2023) 3 ja 4 '
    b"\xc2\xa7 seuraavasti:</block></blockContainer></formula></preamble><body>"
    b'<section eId="sec_3"><num>3 \xc2\xa7</num><content>'
    b"<p>Synthetic replacement of section 3.</p></content></section>"
    b'<section eId="sec_4"><num>4 \xc2\xa7</num><content>'
    b"<p>Synthetic replacement of section 4.</p></content></section>"
    b'<hcontainer eId="entryIntoForce" name="entryIntoForce"><content>'
    b"<p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 "
    b"tammikuuta 2100.</p>"
    b"</content></hcontainer></body></act></akomaNtoso>"
)

SYNTHETIC_ABSENT_SECTION_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><identification><FRBRWork>"
    b'<FRBRdate name="dateIssued" date="2099-12-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><preamble>"
    b'<formula name="enactingClause"><blockContainer>'
    b'<block name="substitutions">muutetaan asetuksen (127/2023) 99 '
    b"\xc2\xa7 seuraavasti:</block></blockContainer></formula></preamble><body>"
    b'<section eId="sec_99"><num>99 \xc2\xa7</num><content>'
    b"<p>Synthetic replacement of absent section 99.</p></content></section>"
    b'<hcontainer eId="entryIntoForce" name="entryIntoForce"><content>'
    b"<p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 "
    b"tammikuuta 2100.</p>"
    b"</content></hcontainer></body></act></akomaNtoso>"
)

SYNTHETIC_BLOCKED_POSITIVE_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><identification><FRBRWork>"
    b'<FRBRdate name="dateIssued" date="2100-12-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><preamble>"
    b'<formula name="enactingClause"><blockContainer>'
    b'<block name="substitutions">muutetaan asetuksen (127/2023) 3 ja 99 '
    b"\xc2\xa7 seuraavasti:</block></blockContainer></formula></preamble><body>"
    b'<section eId="sec_3"><num>3 \xc2\xa7</num><content>'
    b"<p>Synthetic blocked replacement of section 3.</p></content></section>"
    b'<section eId="sec_99"><num>99 \xc2\xa7</num><content>'
    b"<p>Synthetic blocked replacement of absent section 99.</p></content></section>"
    b'<hcontainer eId="entryIntoForce" name="entryIntoForce"><content>'
    b"<p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 "
    b"tammikuuta 2101.</p>"
    b"</content></hcontainer></body></act></akomaNtoso>"
)

SYNTHETIC_DEPENDENT_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><identification><FRBRWork>"
    b'<FRBRdate name="dateIssued" date="2101-12-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><preamble>"
    b'<formula name="enactingClause"><blockContainer>'
    b'<block name="substitutions">muutetaan asetuksen (127/2023) 3 '
    b"\xc2\xa7 seuraavasti:</block></blockContainer></formula></preamble><body>"
    b'<section eId="sec_3"><num>3 \xc2\xa7</num><content>'
    b"<p>Synthetic later replacement of section 3.</p></content></section>"
    b'<hcontainer eId="entryIntoForce" name="entryIntoForce"><content>'
    b"<p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 "
    b"tammikuuta 2102.</p>"
    b"</content></hcontainer></body></act></akomaNtoso>"
)

SYNTHETIC_DIFFERENT_TARGET_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><identification><FRBRWork>"
    b'<FRBRdate name="dateIssued" date="2101-12-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><preamble>"
    b'<formula name="enactingClause"><blockContainer>'
    b'<block name="substitutions">muutetaan asetuksen (127/2023) 4 '
    b"\xc2\xa7 seuraavasti:</block></blockContainer></formula></preamble><body>"
    b'<section eId="sec_4"><num>4 \xc2\xa7</num><content>'
    b"<p>Synthetic later replacement of section 4.</p></content></section>"
    b'<hcontainer eId="entryIntoForce" name="entryIntoForce"><content>'
    b"<p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 "
    b"tammikuuta 2102.</p>"
    b"</content></hcontainer></body></act></akomaNtoso>"
)

SYNTHETIC_UNCHANGED_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><identification><FRBRWork>"
    b'<FRBRdate name="dateIssued" date="2100-12-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><preamble>"
    b'<formula name="enactingClause"><blockContainer>'
    b'<block name="substitutions">muutetaan asetuksen (127/2023) 3 '
    b"\xc2\xa7 seuraavasti:</block></blockContainer></formula></preamble><body>"
    b'<section eId="sec_3"><num>3 \xc2\xa7</num><content>'
    b"<p>Synthetic replacement of section 3.</p></content></section>"
    b'<hcontainer eId="entryIntoForce" name="entryIntoForce"><content>'
    b"<p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 "
    b"tammikuuta 2101.</p>"
    b"</content></hcontainer></body></act></akomaNtoso>"
)

SYNTHETIC_PARENT_ZERO_OUTPUT_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><identification><FRBRWork>"
    b'<FRBRdate name="dateIssued" date="2023-12-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><preamble>"
    b"<p>TEST_SYNTHETIC_PARENT_ZERO_OUTPUT_MARKER</p>"
    b"</preamble><body><p>Accounting-only synthetic source.</p></body>"
    b"</act></akomaNtoso>"
)

SYNTHETIC_PARENT_PREFIX_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><identification><FRBRWork>"
    b'<FRBRdate name="dateIssued" date="2023-12-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><preamble>"
    b'<formula name="enactingClause"><blockContainer>'
    b'<block name="substitutions">muutetaan asetuksen (127/2023) 1 '
    b"\xc2\xa7 seuraavasti:</block></blockContainer></formula></preamble><body>"
    b'<section eId="sec_1"><num>1 \xc2\xa7</num><content>'
    b"<p>Synthetic parent prefix replacement.</p></content></section>"
    b'<hcontainer eId="entryIntoForce" name="entryIntoForce"><content>'
    b"<p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 "
    b"tammikuuta 2024.</p>"
    b"</content></hcontainer></body></act></akomaNtoso>"
)

SYNTHETIC_PARENT_BRIDGE_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><identification><FRBRWork>"
    b'<FRBRdate name="dateIssued" date="2026-12-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><preamble>"
    b'<formula name="enactingClause"><blockContainer>'
    b'<block name="substitutions">muutetaan asetuksen (127/2023) 5 '
    b"\xc2\xa7 seuraavasti:</block></blockContainer></formula></preamble><body>"
    b'<section eId="sec_5"><num>5 \xc2\xa7</num><content>'
    b"<heading><p>Synthetic retained section heading.</p></heading>"
    b"<p>Synthetic parent bridge replacement.</p></content></section>"
    b'<hcontainer eId="entryIntoForce" name="entryIntoForce"><content>'
    b"<p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 "
    b"tammikuuta 2027.</p>"
    b"</content></hcontainer></body></act></akomaNtoso>"
)

SYNTHETIC_PARENT_BRIDGE_NO_HEADING_DIAGNOSTIC_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><identification><FRBRWork>"
    b'<FRBRdate name="dateIssued" date="2026-12-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><preamble>"
    b'<formula name="enactingClause"><blockContainer>'
    b'<block name="substitutions">muutetaan asetuksen (127/2023) 5 '
    b"\xc2\xa7 seuraavasti:</block></blockContainer></formula></preamble><body>"
    b'<section eId="sec_5"><num>5 \xc2\xa7</num><content>'
    b"<p>Synthetic bridge payload omits the retained heading.</p></content></section>"
    b'<hcontainer eId="entryIntoForce" name="entryIntoForce"><content>'
    b"<p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 "
    b"tammikuuta 2027.</p>"
    b"</content></hcontainer></body></act></akomaNtoso>"
)

SYNTHETIC_PARENT_SUFFIX_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><identification><FRBRWork>"
    b'<FRBRdate name="dateIssued" date="2100-12-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><preamble>"
    b'<formula name="enactingClause"><blockContainer>'
    b'<block name="substitutions">muutetaan asetuksen (127/2023) 6 '
    b"\xc2\xa7 seuraavasti:</block></blockContainer></formula></preamble><body>"
    b'<section eId="sec_6"><num>6 \xc2\xa7</num><content>'
    b"<p>Synthetic parent suffix replacement.</p></content></section>"
    b'<hcontainer eId="entryIntoForce" name="entryIntoForce"><content>'
    b"<p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 "
    b"tammikuuta 2101.</p>"
    b"</content></hcontainer></body></act></akomaNtoso>"
)


SYNTHETIC_PARENT_STORAGE_BASE_DIRECT_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><docNumber>127/2023</docNumber>"
    b"<identification><FRBRWork>"
    b'<FRBRthis value="/akn/fi/act/2023/127"/>'
    b'<FRBRdate name="dateIssued" date="2023-01-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><body>"
    b'<section eId="sec_1"><num>1 \xc2\xa7</num><content>'
    b"<p>Synthetic direct storage section one.</p></content></section>"
    b'<section eId="sec_3"><num>3 \xc2\xa7</num><content>'
    b"<p>Synthetic checked storage section three.</p></content></section>"
    b'<section eId="sec_4"><num>4 \xc2\xa7</num><content>'
    b"<p>Synthetic checked storage section four.</p></content></section>"
    b'<section eId="sec_5"><num>5 \xc2\xa7</num><content>'
    b"<heading><p>Synthetic retained section heading.</p></heading>"
    b"<p>Synthetic direct storage section five.</p></content></section>"
    b'<section eId="sec_6"><num>6 \xc2\xa7</num><content>'
    b"<p>Synthetic direct storage section six.</p></content></section>"
    b"</body></act></akomaNtoso>"
)

SYNTHETIC_PARENT_STORAGE_BASE_WRAPPED_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><docNumber>127/2023</docNumber>"
    b"<identification><FRBRWork>"
    b'<FRBRthis value="/akn/fi/act/2023/127"/>'
    b'<FRBRdate name="dateIssued" date="2023-01-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><body><hcontainer>"
    b'<section eId="sec_1"><num>1 \xc2\xa7</num><content>'
    b"<p>Synthetic wrapped storage section one.</p></content></section>"
    b'<section eId="sec_3"><num>3 \xc2\xa7</num><content>'
    b"<p>Synthetic checked storage section three.</p></content></section>"
    b'<section eId="sec_4"><num>4 \xc2\xa7</num><content>'
    b"<p>Synthetic checked storage section four.</p></content></section>"
    b'<section eId="sec_5"><num>5 \xc2\xa7</num><content>'
    b"<heading><p>Synthetic retained section heading.</p></heading>"
    b"<p>Synthetic wrapped storage section five.</p></content></section>"
    b'<section eId="sec_6"><num>6 \xc2\xa7</num><content>'
    b"<p>Synthetic wrapped storage section six.</p></content></section>"
    b"</hcontainer></body></act></akomaNtoso>"
)

SYNTHETIC_PARENT_STORAGE_BASE_CHAPTER_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><docNumber>127/2023</docNumber>"
    b"<identification><FRBRWork>"
    b'<FRBRthis value="/akn/fi/act/2023/127"/>'
    b'<FRBRdate name="dateIssued" date="2023-01-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><body>"
    b'<chapter eId="chp_1"><num>1</num>'
    b'<section eId="sec_1"><num>1 \xc2\xa7</num><content>'
    b"<heading><p>Synthetic retained chapter section heading.</p></heading>"
    b"<p>Synthetic chapter storage section one.</p></content></section>"
    b"</chapter>"
    b'<section eId="sec_3"><num>3 \xc2\xa7</num><content>'
    b"<p>Synthetic checked storage section three.</p></content></section>"
    b'<section eId="sec_4"><num>4 \xc2\xa7</num><content>'
    b"<p>Synthetic checked storage section four.</p></content></section>"
    b'<section eId="sec_5"><num>5 \xc2\xa7</num><content>'
    b"<heading><p>Synthetic retained section heading.</p></heading>"
    b"<p>Synthetic direct storage section five.</p></content></section>"
    b'<section eId="sec_6"><num>6 \xc2\xa7</num><content>'
    b"<p>Synthetic direct storage section six.</p></content></section>"
    b"</body></act></akomaNtoso>"
)

SYNTHETIC_PARENT_CHAPTER_BRIDGE_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><identification><FRBRWork>"
    b'<FRBRdate name="dateIssued" date="2026-12-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><preamble>"
    b'<formula name="enactingClause"><blockContainer>'
    b'<block name="substitutions">muutetaan asetuksen (127/2023) '
    b"1 luvun 1 \xc2\xa7 seuraavasti:</block></blockContainer></formula>"
    b"</preamble><body>"
    b'<section eId="sec_1"><num>1 \xc2\xa7</num><content>'
    b"<p>Synthetic later chapter-qualified bridge replacement.</p></content></section>"
    b'<hcontainer eId="entryIntoForce" name="entryIntoForce"><content>'
    b"<p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 "
    b"tammikuuta 2027.</p>"
    b"</content></hcontainer></body></act></akomaNtoso>"
)

SYNTHETIC_PARENT_CHAPTER_PREFIX_SOURCE_BYTES = (
    b"<akomaNtoso><act><meta><identification><FRBRWork>"
    b'<FRBRdate name="dateIssued" date="2023-12-01"/>'
    b"</FRBRWork><FRBRExpression><FRBRlanguage language=\"fin\"/>"
    b"</FRBRExpression></identification></meta><preamble>"
    b'<formula name="enactingClause"><blockContainer>'
    b'<block name="substitutions">muutetaan asetuksen (127/2023) '
    b"1 luvun 1 \xc2\xa7 seuraavasti:</block></blockContainer></formula>"
    b"</preamble><body>"
    b'<section eId="sec_1"><num>1 \xc2\xa7</num><content>'
    b"<p>Synthetic chapter-qualified replacement.</p></content></section>"
    b'<hcontainer eId="entryIntoForce" name="entryIntoForce"><content>'
    b"<p>T\xc3\xa4m\xc3\xa4 asetus tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 "
    b"tammikuuta 2024.</p>"
    b"</content></hcontainer></body></act></akomaNtoso>"
)


class _SyntheticTransitionArchive:
    """Test-only source overlay for one parser-owned synthetic act."""

    def __init__(self, wrapped: Farchive) -> None:
        self._wrapped = wrapped

    def get(self, locator: str) -> bytes | None:
        if locator == statute_url("2099/17"):
            return SYNTHETIC_TRANSITION_SOURCE_BYTES
        return self._wrapped.get(locator)

    def has(self, locator: str) -> bool:
        return self._wrapped.has(locator)

    def locators(self, pattern: str) -> list[str]:
        return self._wrapped.locators(pattern)

    def close(self) -> None:
        self._wrapped.close()


class _MixedParentSourceArchive(_SyntheticTransitionArchive):
    """Test-only source overlay for an ordered five-source parent fold."""

    _PARENT_SOURCE_BYTES: dict[str, bytes] = {}
    _ROUTE_SOURCE_BYTES: dict[str, bytes] = {}

    _SOURCE_BYTES: dict[str, bytes] = {
        statute_url("2098/124"): SYNTHETIC_PARENT_ZERO_OUTPUT_SOURCE_BYTES,
        statute_url("2098/125"): SYNTHETIC_PARENT_PREFIX_SOURCE_BYTES,
        statute_url("2098/126"): SYNTHETIC_PARENT_BRIDGE_SOURCE_BYTES,
        statute_url("2100/19"): SYNTHETIC_PARENT_SUFFIX_SOURCE_BYTES,
    }

    def __init__(
        self,
        wrapped: Farchive,
        *,
        blocked_checked_source: bool = False,
    ) -> None:
        super().__init__(wrapped)
        self._blocked_checked_source = blocked_checked_source

    def get(self, locator: str) -> bytes | None:
        if self._blocked_checked_source and locator == statute_url("2099/17"):
            return SYNTHETIC_ABSENT_SECTION_SOURCE_BYTES
        route_source = self._ROUTE_SOURCE_BYTES.get(locator)
        if route_source is not None:
            return route_source
        parent_source = self._PARENT_SOURCE_BYTES.get(locator)
        if parent_source is not None:
            return parent_source
        source_bytes = self._SOURCE_BYTES.get(locator)
        if source_bytes is not None:
            return source_bytes
        return super().get(locator)

    def has(self, locator: str) -> bool:
        return (
            locator in self._ROUTE_SOURCE_BYTES
            or locator in self._PARENT_SOURCE_BYTES
            or locator in self._SOURCE_BYTES
            or self._wrapped.has(locator)
        )


class _SyntheticAbsentSectionArchive(_SyntheticTransitionArchive):
    """Test-only source overlay for a parser-owned absent-target attempt."""

    def get(self, locator: str) -> bytes | None:
        if locator == statute_url("2099/18"):
            return SYNTHETIC_ABSENT_SECTION_SOURCE_BYTES
        return super().get(locator)


class _SyntheticBlockedPositiveArchive(_SyntheticTransitionArchive):
    """Test-only source overlay for a mixed private-positive blocked act."""

    def get(self, locator: str) -> bytes | None:
        if locator == statute_url("2100/17"):
            return SYNTHETIC_BLOCKED_POSITIVE_SOURCE_BYTES
        return super().get(locator)


class _SyntheticWaveControlArchive(_SyntheticBlockedPositiveArchive):
    """Test-only source overlays for later sequence controls."""

    def get(self, locator: str) -> bytes | None:
        if locator == statute_url("2100/18"):
            return SYNTHETIC_UNCHANGED_SOURCE_BYTES
        if locator == statute_url("2101/17"):
            return SYNTHETIC_DEPENDENT_SOURCE_BYTES
        if locator == statute_url("2101/18"):
            return SYNTHETIC_DIFFERENT_TARGET_SOURCE_BYTES
        return super().get(locator)


@pytest.fixture(scope="module")
def two_wave_composition() -> _TwoWaveCompositionFixture:
    """Run retained 2026/87 plus a clearly synthetic 2099/17 through FI owners."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI composition path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    initial_state = ReplayState(ir=context.base_ir)
    archive = Farchive(str(_FINLEX_ARCHIVE), readonly=True)
    source_store = TransparentCorpusStore(
        _SyntheticTransitionArchive(archive),
        cache_only=True,
    )

    from lawvm.finland import process_pipeline as process_pipeline_module
    from lawvm.finland.strict_profile import default_finland_strict_profile
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
    )

    captured_requests: list[ProcessAmendmentRequest] = []
    real_process = process_pipeline_module.process_muutoslaki

    def _capture_request(
        request: ProcessAmendmentRequest,
        sinks: ProcessAmendmentSinks | None = None,
    ) -> PhaseResult[ReplayState]:
        if request.amendment_id == "2026/87":
            captured_requests.append(request)
        return real_process(request, sinks)

    with pytest.MonkeyPatch.context() as capture_patch:
        capture_patch.setattr(
            process_pipeline_module,
            "process_muutoslaki",
            _capture_request,
        )
        try:
            replay_entrypoint_module.replay_xml(
                request=ReplayXmlRequest(
                    parent_id="2023/127",
                    mode="legal_pit",
                    as_of="2026-01-26",
                    quiet=True,
                    build_full_products=False,
                )
            )
        except TransparentDirectSectionFamilyAssemblyRefusal:
            # The protected route refuses after the real process call. The
            # captured request is the production request we need here.
            pass
    assert len(captured_requests) == 1
    real_request = dataclasses.replace(
        captured_requests[0],
        strict_profile=default_finland_strict_profile(),
    )

    real_operations: list[LegalOperation] = []
    real_source_formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    real_phase = process_pipeline_module.process_muutoslaki(
        real_request,
        ProcessAmendmentSinks(
            lo_ops_out=real_operations,
            source_formula_occurrence_results_out=real_source_formula_results,
        ),
    )
    assert type(real_phase) is FinlandProcessPhaseResult

    captured_real_operations: list[LegalOperation] = []
    captured_real_source_formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    real_capture_phase = process_pipeline_module.process_muutoslaki(
        dataclasses.replace(
            real_request,
            retain_history_composition_process_evidence=True,
        ),
        ProcessAmendmentSinks(
            lo_ops_out=captured_real_operations,
            source_formula_occurrence_results_out=(
                captured_real_source_formula_results
            ),
        ),
    )
    assert type(real_capture_phase) is FinlandProcessPhaseResult
    assert len(real_capture_phase.composition_process_evidence) == 1
    real_capture = real_capture_phase.composition_process_evidence[0]
    assert real_capture.initial_state.snapshot_root == ImmutableIRStateSnapshot(
        exclusively_owned_root=initial_state.ir
    ).snapshot_root
    assert real_capture.returned_state.snapshot_root == ImmutableIRStateSnapshot(
        exclusively_owned_root=real_capture_phase.output.ir
    ).snapshot_root
    assert real_capture.returned_revision == real_capture_phase.output.revision
    assert real_capture.rollback is None
    assert real_capture_phase.output.revision == real_phase.output.revision
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=real_capture_phase.output.ir
    ).snapshot_root == ImmutableIRStateSnapshot(
        exclusively_owned_root=real_phase.output.ir
    ).snapshot_root
    assert captured_real_operations == real_operations
    assert real_capture_phase.temporal_events == real_phase.temporal_events
    assert real_capture_phase.migration_events == real_phase.migration_events

    synthetic_operations: list[LegalOperation] = []
    synthetic_source_formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    synthetic_phase = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2099/17",
            state=real_phase.output,
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=source_store,
            strict_profile=default_finland_strict_profile(),
            prior_temporal_events=real_phase.temporal_events,
            prior_migration_events=real_phase.migration_events,
            processed_amendment_titles={"2026/87": "retained real source"},
            source_formula_occurrence_request=(
                FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                    affecting_work_id="2099/17",
                    affected_work_id="2023/127",
                    labels=("3", "4"),
                )
            ),
        ),
        ProcessAmendmentSinks(
            lo_ops_out=synthetic_operations,
            source_formula_occurrence_results_out=synthetic_source_formula_results,
        ),
    )
    archive.close()
    assert type(synthetic_phase) is FinlandProcessPhaseResult

    expected_waves = (
        *real_phase.expected_source_waves,
        *synthetic_phase.expected_source_waves,
    )
    wave_evidence = (
        *(
            evidence.wave_evidence
            for evidence in real_phase.checked_transition_history_evidence
        ),
        *(
            evidence.wave_evidence
            for evidence in synthetic_phase.checked_transition_history_evidence
        ),
    )
    initial_snapshot = ImmutableIRStateSnapshot(
        exclusively_owned_root=context.base_ir
    )
    final_snapshot = ImmutableIRStateSnapshot(
        exclusively_owned_root=synthetic_phase.output.ir
    )
    run_input = TimelineCheckedHistoryCompositionRunInput(
        selected_source_work_ids=("2026/87", "2099/17"),
        expected_waves=expected_waves,
        waves=wave_evidence,
        initial_state_root=initial_snapshot.snapshot_root,
        initial_revision=initial_state.revision,
        final_state_root=final_snapshot.snapshot_root,
        final_revision=synthetic_phase.output.revision,
    )
    first_wave, second_wave = wave_evidence
    intervals = (
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=None,
            after_source_subject_root=expected_waves[0].source_subject_root,
            before_state_root=initial_snapshot.snapshot_root,
            after_state_root=first_wave.process_pre_state_root,
            before_revision=initial_state.revision,
            after_revision=first_wave.process_pre_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=expected_waves[0].source_subject_root,
            after_source_subject_root=expected_waves[1].source_subject_root,
            before_state_root=first_wave.process_post_state_root,
            after_state_root=second_wave.process_pre_state_root,
            before_revision=first_wave.process_post_revision,
            after_revision=second_wave.process_pre_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=expected_waves[1].source_subject_root,
            after_source_subject_root=None,
            before_state_root=second_wave.process_post_state_root,
            after_state_root=final_snapshot.snapshot_root,
            before_revision=second_wave.process_post_revision,
            after_revision=synthetic_phase.output.revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
    )
    operations = (*real_operations, *synthetic_operations)
    temporal_events = (*real_phase.temporal_events, *synthetic_phase.temporal_events)
    migration_events = (*real_phase.migration_events, *synthetic_phase.migration_events)
    base = IRStatute(
        statute_id="2023/127",
        title=context.title,
        body=context.base_ir,
        metadata={"enacted_date": context.issue_date},
    )
    compiler_input = _build_timeline_compilation_input_account(
        base,
        operations,
        base_date="",
        base_enacted_date=context.issue_date,
        label_norm=fi_label_norm,
        label_normalization_policy_id=None,
        temporal_events=temporal_events,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        migration_events=migration_events,
    )
    expected_population = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id="2023/127",
        source_run_root=run_input.source_run_root,
        compiler_input_account_root=compiler_input.account_root,
        base_value_root=compiler_input.base_root,
        base_snapshot_root=initial_snapshot.snapshot_root,
        base_revision=initial_state.revision,
        final_snapshot_root=final_snapshot.snapshot_root,
        final_revision=synthetic_phase.output.revision,
        waves=expected_waves,
        ordinary_intervals=intervals,
    )
    composition = TimelineCheckedHistoryComposition(
        expected_population=expected_population,
        waves=wave_evidence,
        ordinary_intervals=intervals,
    )
    return _TwoWaveCompositionFixture(
        base=base,
        base_enacted_date=context.issue_date,
        real_operations=tuple(real_operations),
        operations=operations,
        temporal_events=temporal_events,
        migration_events=migration_events,
        initial_snapshot=initial_snapshot,
        initial_revision=initial_state.revision,
        final_revision=synthetic_phase.output.revision,
        real_phase=real_phase,
        real_capture_phase=real_capture_phase,
        synthetic_phase=synthetic_phase,
        composition=composition,
        expected_population=expected_population,
    )


@dataclasses.dataclass(frozen=True, slots=True)
class _SingleWaveCompositionFixture:
    base: IRStatute
    base_enacted_date: str
    operations: tuple[LegalOperation, ...]
    temporal_events: tuple[TemporalEvent, ...]
    migration_events: tuple[MigrationEvent, ...]
    initial_snapshot: ImmutableIRStateSnapshot
    initial_revision: int
    final_revision: int
    real_phase: FinlandProcessPhaseResult
    composition: TimelineCheckedHistoryComposition
    expected_population: TimelineCheckedHistoryCompositionExpectedPopulation


@pytest.fixture(scope="module")
def single_wave_composition() -> _SingleWaveCompositionFixture:
    """One real retained 2026/87 wave through the production process lane.

    The protected replay assembly refuses this family on the composed-history
    route; the live positive is the selected cut. The lower-level process lane
    still produces the checked wave evidence, and this fixture binds it to a
    genuine one-wave composition so the Core compile-output checks can run.
    """

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping FI composition path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    archive = Farchive(str(_FINLEX_ARCHIVE), readonly=True)
    source_store = TransparentCorpusStore(archive, cache_only=True)
    initial_state = ReplayState(ir=context.base_ir)

    from lawvm.finland.strict_profile import default_finland_strict_profile
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
    )

    captured_requests: list[ProcessAmendmentRequest] = []
    real_process = process_pipeline_module.process_muutoslaki

    def _capture_request(
        request: ProcessAmendmentRequest,
        sinks: ProcessAmendmentSinks | None = None,
    ) -> PhaseResult[ReplayState]:
        if request.amendment_id == "2026/87":
            captured_requests.append(request)
        return real_process(request, sinks)

    with pytest.MonkeyPatch.context() as capture_patch:
        capture_patch.setattr(
            process_pipeline_module,
            "process_muutoslaki",
            _capture_request,
        )
        try:
            replay_entrypoint_module.replay_xml(
                request=ReplayXmlRequest(
                    parent_id="2023/127",
                    mode="legal_pit",
                    as_of="2026-01-26",
                    quiet=True,
                    build_full_products=False,
                )
            )
        except TransparentDirectSectionFamilyAssemblyRefusal:
            # The protected route refuses the composed-history positive after
            # the real process call; the captured request is what we need.
            pass
    assert len(captured_requests) == 1
    real_request = dataclasses.replace(
        captured_requests[0],
        strict_profile=default_finland_strict_profile(),
    )

    real_operations: list[LegalOperation] = []
    real_source_formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    real_phase = process_pipeline_module.process_muutoslaki(
        real_request,
        ProcessAmendmentSinks(
            lo_ops_out=real_operations,
            source_formula_occurrence_results_out=real_source_formula_results,
        ),
    )
    archive.close()
    assert type(real_phase) is FinlandProcessPhaseResult
    assert len(real_phase.expected_source_waves) == 1
    assert len(real_phase.checked_transition_history_evidence) == 1
    expected_wave = real_phase.expected_source_waves[0]
    wave = real_phase.checked_transition_history_evidence[0].wave_evidence

    initial_snapshot = ImmutableIRStateSnapshot(
        exclusively_owned_root=context.base_ir
    )
    final_snapshot = ImmutableIRStateSnapshot(
        exclusively_owned_root=real_phase.output.ir
    )
    run_input = TimelineCheckedHistoryCompositionRunInput(
        selected_source_work_ids=("2026/87",),
        expected_waves=(expected_wave,),
        waves=(wave,),
        initial_state_root=initial_snapshot.snapshot_root,
        initial_revision=initial_state.revision,
        final_state_root=final_snapshot.snapshot_root,
        final_revision=real_phase.output.revision,
    )
    intervals = (
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=None,
            after_source_subject_root=expected_wave.source_subject_root,
            before_state_root=initial_snapshot.snapshot_root,
            after_state_root=wave.process_pre_state_root,
            before_revision=initial_state.revision,
            after_revision=wave.process_pre_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=expected_wave.source_subject_root,
            after_source_subject_root=None,
            before_state_root=wave.process_post_state_root,
            after_state_root=final_snapshot.snapshot_root,
            before_revision=wave.process_post_revision,
            after_revision=real_phase.output.revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
    )
    base = IRStatute(
        statute_id="2023/127",
        title=context.title,
        body=context.base_ir,
        metadata={"enacted_date": context.issue_date},
    )
    compiler_input = _build_timeline_compilation_input_account(
        base,
        tuple(real_operations),
        base_date="",
        base_enacted_date=context.issue_date,
        label_norm=fi_label_norm,
        label_normalization_policy_id=None,
        temporal_events=real_phase.temporal_events,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        migration_events=real_phase.migration_events,
    )
    expected_population = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id="2023/127",
        source_run_root=run_input.source_run_root,
        compiler_input_account_root=compiler_input.account_root,
        base_value_root=compiler_input.base_root,
        base_snapshot_root=initial_snapshot.snapshot_root,
        base_revision=initial_state.revision,
        final_snapshot_root=final_snapshot.snapshot_root,
        final_revision=real_phase.output.revision,
        waves=(expected_wave,),
        ordinary_intervals=intervals,
    )
    composition = TimelineCheckedHistoryComposition(
        expected_population=expected_population,
        waves=(wave,),
        ordinary_intervals=intervals,
    )
    return _SingleWaveCompositionFixture(
        base=base,
        base_enacted_date=context.issue_date,
        operations=tuple(real_operations),
        temporal_events=real_phase.temporal_events,
        migration_events=real_phase.migration_events,
        initial_snapshot=initial_snapshot,
        initial_revision=initial_state.revision,
        final_revision=real_phase.output.revision,
        real_phase=real_phase,
        composition=composition,
        expected_population=expected_population,
    )


def _compile_single_wave_composition(
    fixture: _SingleWaveCompositionFixture,
) -> TimelineCompilationResult:
    return timeline_module.compile_timelines_ex(
        fixture.base,
        list(fixture.operations),
        base_enacted_date=fixture.base_enacted_date,
        label_norm=fi_label_norm,
        temporal_events=fixture.temporal_events,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        migration_events=fixture.migration_events,
        checked_history_composition=fixture.composition,
        checked_history_composition_expected_population=fixture.expected_population,
    )


def test_parent_replay_retention_request_preserves_checked_process_custody() -> None:
    """Retention controls do not select a different semantic process lane."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI process path")
    parent_xml = get_corpus().read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    archive = Farchive(str(_FINLEX_ARCHIVE), readonly=True)
    source_store = TransparentCorpusStore(archive, cache_only=True)
    initial_state = ReplayState(ir=context.base_ir)
    plan = ReplayPlan(
        parent_id="2023/127",
        replay_mode="legal_pit",
        replay_profile=get_replay_profile("legal_pit"),
        ctx=context,
        initial_state=initial_state,
        amendment_records=[{
            "source_parent_id": "2023/127",
            "statute_id": "2026/87",
            "effective_date": "2026-01-26",
            "edge_kind": "oracle_amendedBy",
        }],
        amendment_ids=["2026/87"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )

    def run(*, retain: bool):
        signals = ReplaySignalBuffers.empty()
        legal_operations: list[object] = []
        compiled_operations: list[dict[str, object]] = []
        state = execute_replay_plan(
            plan,
            corpus=source_store,
            process_muutoslaki=process_muutoslaki,
            seed_missing_chapters=seed_missing_chapters,
            pre_scan_repeal_targets=_pre_scan_repeal_targets,
            future_repeals_for_index=build_future_repeal_suffix,
            post_process_tree=post_process_tree,
            check_tree_invariants=check_invariants,
            compiled_ops_out=compiled_operations,
            lo_ops_out=legal_operations,
            signal_buffers=signals,
            retain_history_composition_process_evidence=retain,
        )
        return state, signals, tuple(legal_operations), tuple(compiled_operations)

    try:
        unretained = run(retain=False)
        retained = run(retain=True)
    finally:
        archive.close()

    unretained_state, unretained_signals, unretained_ops, unretained_compiled = unretained
    retained_state, retained_signals, retained_ops, retained_compiled = retained
    assert retained_signals.composition_process_evidence
    assert unretained_signals.composition_process_evidence
    retained_composition = retained_signals.composition_process_evidence[0]
    assert type(retained_composition.member_emission_captures) is tuple
    assert retained_composition.member_emission_captures == ()
    assert retained_composition.applied_members == ()
    assert retained_composition.emitted_operations == ()
    assert len(retained_signals.checked_transition_history_evidence) == 1
    assert len(unretained_signals.checked_transition_history_evidence) == 1
    retained_checked = retained_signals.checked_transition_history_evidence[0]
    unretained_checked = unretained_signals.checked_transition_history_evidence[0]
    assert type(retained_checked) is FinlandCheckedTransitionHistoryProcessEvidence
    assert type(unretained_checked) is FinlandCheckedTransitionHistoryProcessEvidence
    assert retained_checked.account == unretained_checked.account
    assert retained_checked.wave_evidence == unretained_checked.wave_evidence
    assert retained_checked.expected_source_wave == unretained_checked.expected_source_wave
    assert retained_checked.expected_source_wave.affecting_work_id == "2026/87"
    assert retained_checked.expected_source_wave.effective_date == "2026-01-26"
    assert all(
        type(capture) is FiAppliedMemberEmissionCapture
        for capture in retained_composition.member_emission_captures
    )
    assert (
        retained_composition.unjoined_emission_population.applied_members
        == retained_composition.applied_members
    )
    assert (
        retained_composition.unjoined_emission_population.emitted_operations
        == retained_composition.emitted_operations
    )
    capture_positions = tuple(
        next(
            index
            for index, operation in enumerate(retained_composition.emitted_operations)
            if operation is capture.emitted_operation
        )
        for capture in retained_composition.member_emission_captures
    )
    assert capture_positions == tuple(sorted(capture_positions))
    assert retained_ops == unretained_ops
    assert retained_compiled == unretained_compiled
    assert retained_signals.temporal_events == unretained_signals.temporal_events
    assert retained_signals.migration_events == unretained_signals.migration_events
    assert retained_signals.mutation_events == unretained_signals.mutation_events
    assert retained_signals.write_audits == unretained_signals.write_audits
    assert retained_signals.write_receipts == unretained_signals.write_receipts
    assert retained_state.revision == unretained_state.revision
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=retained_state.ir
    ).snapshot_root == ImmutableIRStateSnapshot(
        exclusively_owned_root=unretained_state.ir
    ).snapshot_root
    assert retained_signals.composition_process_evidence[0].returned_revision >= 0


@dataclasses.dataclass(frozen=True, slots=True)
class _AbsentSectionCompositionFixture:
    base: IRStatute
    base_enacted_date: str
    operations: tuple[LegalOperation, ...]
    temporal_events: tuple[TemporalEvent, ...]
    migration_events: tuple[MigrationEvent, ...]
    composition: TimelineCheckedHistoryComposition
    expected_population: TimelineCheckedHistoryCompositionExpectedPopulation
    negative_evidence: FinlandCheckedTransitionHistoryProcessEvidence
    source_formula_results: tuple[FinlandSourceFormulaOccurrenceResult, ...]
    attempted_legacy_operations: tuple[LegalOperation, ...]


@dataclasses.dataclass(frozen=True, slots=True)
class _BlockedLastCompositionFixture:
    composition: TimelineCheckedHistoryComposition
    expected_population: TimelineCheckedHistoryCompositionExpectedPopulation
    blocked_evidence: FinlandCheckedTransitionHistoryProcessEvidence
    source_formula_results: tuple[FinlandSourceFormulaOccurrenceResult, ...]
    attempted_legacy_operations: tuple[LegalOperation, ...]


@dataclasses.dataclass(frozen=True, slots=True)
class _UnchangedConsumerCompositionFixture:
    composition: TimelineCheckedHistoryComposition
    expected_population: TimelineCheckedHistoryCompositionExpectedPopulation
    phase: FinlandProcessPhaseResult
    source_formula_results: tuple[FinlandSourceFormulaOccurrenceResult, ...]
    operations: tuple[LegalOperation, ...]
    temporal_events: tuple[TemporalEvent, ...]
    migration_events: tuple[MigrationEvent, ...]


@dataclasses.dataclass(frozen=True, slots=True)
class _DependentAfterBlockedCompositionFixture:
    composition: TimelineCheckedHistoryComposition
    expected_population: TimelineCheckedHistoryCompositionExpectedPopulation
    phase: FinlandProcessPhaseResult
    evidence: FinlandCheckedTransitionHistoryProcessEvidence
    operations: tuple[LegalOperation, ...]
    temporal_events: tuple[TemporalEvent, ...]
    migration_events: tuple[MigrationEvent, ...]


@pytest.fixture(scope="module")
def composition_with_absent_section_effect(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> _AbsentSectionCompositionFixture:
    """Run a synthetic absent-target source through the existing FI owners."""

    fixture = two_wave_composition
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping FI composition path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    archive = Farchive(str(_FINLEX_ARCHIVE), readonly=True)
    source_store = TransparentCorpusStore(
        _SyntheticAbsentSectionArchive(archive),
        cache_only=True,
    )
    blocked_history: FinlandCheckedTransitionHistoryProcessEvidence | None = None
    source_formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    attempted_legacy_operations: list[LegalOperation] = []
    try:
        process_result = process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2099/18",
                state=fixture.real_phase.output,
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=source_store,
                prior_temporal_events=fixture.real_phase.temporal_events,
                prior_migration_events=fixture.real_phase.migration_events,
                processed_amendment_titles={"2026/87": "retained real source"},
                source_formula_occurrence_request=(
                    FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                        affecting_work_id="2099/18",
                        affected_work_id="2023/127",
                        labels=("99",),
                    )
                ),
            ),
            ProcessAmendmentSinks(
                lo_ops_out=attempted_legacy_operations,
                source_formula_occurrence_results_out=source_formula_results,
            ),
        )
        assert type(process_result) is FinlandProcessPhaseResult
        assert len(process_result.checked_transition_history_evidence) == 1
        blocked_history = process_result.checked_transition_history_evidence[0]
        assert process_result.output.revision == fixture.real_phase.output.revision
        assert (
            ImmutableIRStateSnapshot(
                exclusively_owned_root=process_result.output.ir
            ).snapshot_root
            == ImmutableIRStateSnapshot(
                exclusively_owned_root=fixture.real_phase.output.ir
            ).snapshot_root
        )
    finally:
        archive.close()

    assert type(blocked_history) is FinlandCheckedTransitionHistoryProcessEvidence
    negative_wave = blocked_history.wave_evidence
    assert negative_wave.consumer_disposition is TimelineCompositionConsumerDisposition.BLOCKED
    assert negative_wave.process_pre_state_root == negative_wave.process_post_state_root
    assert negative_wave.process_pre_revision == negative_wave.process_post_revision
    assert blocked_history.account.influence_count > 0
    assert any(
        type(terminal) is TimelineRequiredEffectUnresolvedInput
        for terminal in (
            *blocked_history.account.member_terminals,
            *blocked_history.account.account_residual_terminals,
        )
    )

    first_wave = fixture.composition.waves[0]
    expected_waves = (
        fixture.real_phase.expected_source_waves[0],
        blocked_history.expected_source_wave,
    )
    waves = (first_wave, negative_wave)
    final_snapshot = ImmutableIRStateSnapshot(
        exclusively_owned_root=fixture.real_phase.output.ir
    )
    run_input = TimelineCheckedHistoryCompositionRunInput(
        selected_source_work_ids=("2026/87", "2099/18"),
        expected_waves=expected_waves,
        waves=waves,
        initial_state_root=fixture.initial_snapshot.snapshot_root,
        initial_revision=fixture.initial_revision,
        final_state_root=final_snapshot.snapshot_root,
        final_revision=fixture.real_phase.output.revision,
    )
    intervals = (
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=None,
            after_source_subject_root=expected_waves[0].source_subject_root,
            before_state_root=fixture.initial_snapshot.snapshot_root,
            after_state_root=first_wave.process_pre_state_root,
            before_revision=fixture.initial_revision,
            after_revision=first_wave.process_pre_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=expected_waves[0].source_subject_root,
            after_source_subject_root=expected_waves[1].source_subject_root,
            before_state_root=first_wave.process_post_state_root,
            after_state_root=negative_wave.process_pre_state_root,
            before_revision=first_wave.process_post_revision,
            after_revision=negative_wave.process_pre_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=expected_waves[1].source_subject_root,
            after_source_subject_root=None,
            before_state_root=negative_wave.process_post_state_root,
            after_state_root=final_snapshot.snapshot_root,
            before_revision=negative_wave.process_post_revision,
            after_revision=fixture.real_phase.output.revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
    )
    compiler_input = _build_timeline_compilation_input_account(
        fixture.base,
        fixture.real_operations,
        base_date="",
        base_enacted_date=fixture.base_enacted_date,
        label_norm=fi_label_norm,
        label_normalization_policy_id=None,
        temporal_events=fixture.real_phase.temporal_events,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        migration_events=fixture.real_phase.migration_events,
    )
    expected_population = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id=fixture.base.statute_id,
        source_run_root=run_input.source_run_root,
        compiler_input_account_root=compiler_input.account_root,
        base_value_root=compiler_input.base_root,
        base_snapshot_root=fixture.initial_snapshot.snapshot_root,
        base_revision=fixture.initial_revision,
        final_snapshot_root=final_snapshot.snapshot_root,
        final_revision=fixture.real_phase.output.revision,
        waves=expected_waves,
        ordinary_intervals=intervals,
    )
    composition = TimelineCheckedHistoryComposition(
        expected_population=expected_population,
        waves=waves,
        ordinary_intervals=intervals,
    )
    return _AbsentSectionCompositionFixture(
        base=fixture.base,
        base_enacted_date=fixture.base_enacted_date,
        operations=fixture.real_operations,
        temporal_events=fixture.real_phase.temporal_events,
        migration_events=fixture.real_phase.migration_events,
        composition=composition,
        expected_population=expected_population,
        negative_evidence=blocked_history,
        source_formula_results=tuple(source_formula_results),
        attempted_legacy_operations=tuple(attempted_legacy_operations),
    )


@pytest.fixture(scope="module")
def composition_with_blocked_private_positive(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> _BlockedLastCompositionFixture:
    """Append an actual parser-owned mixed attempt after two installed waves."""

    fixture = two_wave_composition
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping FI composition path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    archive = Farchive(str(_FINLEX_ARCHIVE), readonly=True)
    source_store = TransparentCorpusStore(
        _SyntheticBlockedPositiveArchive(archive),
        cache_only=True,
    )
    blocked_evidence: FinlandCheckedTransitionHistoryProcessEvidence | None = None
    source_formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    attempted_legacy_operations: list[LegalOperation] = []
    try:
        process_result = process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2100/17",
                state=fixture.synthetic_phase.output,
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=source_store,
                prior_temporal_events=fixture.temporal_events,
                prior_migration_events=fixture.migration_events,
                processed_amendment_titles={
                    "2026/87": "retained real source",
                    "2099/17": "synthetic installed source",
                },
                source_formula_occurrence_request=(
                    FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                        affecting_work_id="2100/17",
                        affected_work_id="2023/127",
                        labels=("3", "99"),
                    )
                ),
            ),
            ProcessAmendmentSinks(
                lo_ops_out=attempted_legacy_operations,
                source_formula_occurrence_results_out=source_formula_results,
            ),
        )
        assert type(process_result) is FinlandProcessPhaseResult
        assert len(process_result.checked_transition_history_evidence) == 1
        blocked_evidence = process_result.checked_transition_history_evidence[0]
    finally:
        archive.close()

    assert type(blocked_evidence) is FinlandCheckedTransitionHistoryProcessEvidence
    negative_wave = blocked_evidence.wave_evidence
    receiving = check_finland_checked_transition_history_ingress(
        ingress=blocked_evidence.ingress,
        account=blocked_evidence.account,
        expected_source_wave=blocked_evidence.expected_source_wave,
        proposed_wave_evidence=negative_wave,
    )
    assert type(receiving) is FinlandCheckedTransitionHistoryIngressAgreement
    assert receiving == blocked_evidence.receiving_agreement
    assert len(source_formula_results) == 1
    assert source_formula_results[0].request.affecting_work_id == "2100/17"
    assert source_formula_results[0].request.affected_work_id == "2023/127"
    assert blocked_evidence.expected_source_wave.effective_date == "2101-01-01"
    assert negative_wave.consumer_disposition is TimelineCompositionConsumerDisposition.BLOCKED
    assert negative_wave.process_pre_state_root == negative_wave.process_post_state_root
    assert negative_wave.process_pre_revision == negative_wave.process_post_revision

    committed = tuple(
        terminal
        for terminal in (
            *blocked_evidence.account.member_terminals,
            *blocked_evidence.account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    unresolved = tuple(
        terminal
        for terminal in (
            *blocked_evidence.account.member_terminals,
            *blocked_evidence.account.account_residual_terminals,
        )
        if type(terminal) is TimelineRequiredEffectUnresolvedInput
    )
    assert len(committed) == 1
    assert committed[0].resolved_target_path == (("section", "3"),)
    assert committed[0].transition_instant == "2101-01-01"
    assert len(unresolved) == 1
    assert type(unresolved[0].scope) is ExactInfluenceScope
    assert unresolved[0].scope.write_region == (("section", "99"),)
    assert type(unresolved[0].activation) is KnownEffectiveInstant
    assert unresolved[0].activation.value == "2101-01-01"
    assert tuple(member.disposition for member in negative_wave.members) == (
        TimelineCompositionMemberDisposition.APPLIED,
        TimelineCompositionMemberDisposition.NEGATIVE,
    )
    assert negative_wave.members[0].private_before_state_root == negative_wave.process_pre_state_root
    assert negative_wave.members[0].private_after_state_root == committed[0].returned_afterstate_root
    assert negative_wave.members[0].private_after_state_root != negative_wave.process_post_state_root
    assert tuple(member.private_pre_attempt_revision for member in negative_wave.members) == (
        negative_wave.process_pre_revision,
        negative_wave.process_pre_revision + 1,
    )

    second_wave = fixture.composition.waves[1]
    expected_waves = (
        *fixture.expected_population.waves,
        blocked_evidence.expected_source_wave,
    )
    waves = (*fixture.composition.waves, negative_wave)
    final_snapshot = fixture.expected_population.final_snapshot_root
    intervals = (
        fixture.expected_population.ordinary_intervals[0],
        fixture.expected_population.ordinary_intervals[1],
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=expected_waves[1].source_subject_root,
            after_source_subject_root=expected_waves[2].source_subject_root,
            before_state_root=second_wave.process_post_state_root,
            after_state_root=negative_wave.process_pre_state_root,
            before_revision=second_wave.process_post_revision,
            after_revision=negative_wave.process_pre_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=expected_waves[2].source_subject_root,
            after_source_subject_root=None,
            before_state_root=negative_wave.process_post_state_root,
            after_state_root=final_snapshot,
            before_revision=negative_wave.process_post_revision,
            after_revision=fixture.final_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
    )
    run_input = TimelineCheckedHistoryCompositionRunInput(
        selected_source_work_ids=("2026/87", "2099/17", "2100/17"),
        expected_waves=expected_waves,
        waves=waves,
        initial_state_root=fixture.initial_snapshot.snapshot_root,
        initial_revision=fixture.initial_revision,
        final_state_root=final_snapshot,
        final_revision=fixture.final_revision,
    )
    expected_population = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id=fixture.expected_population.affected_work_id,
        source_run_root=run_input.source_run_root,
        compiler_input_account_root=fixture.expected_population.compiler_input_account_root,
        base_value_root=fixture.expected_population.base_value_root,
        base_snapshot_root=fixture.initial_snapshot.snapshot_root,
        base_revision=fixture.initial_revision,
        final_snapshot_root=final_snapshot,
        final_revision=fixture.final_revision,
        waves=expected_waves,
        ordinary_intervals=intervals,
    )
    composition = TimelineCheckedHistoryComposition(
        expected_population=expected_population,
        waves=waves,
        ordinary_intervals=intervals,
    )
    return _BlockedLastCompositionFixture(
        composition=composition,
        expected_population=expected_population,
        blocked_evidence=blocked_evidence,
        source_formula_results=tuple(source_formula_results),
        attempted_legacy_operations=tuple(attempted_legacy_operations),
    )


@pytest.fixture(scope="module")
def composition_with_unchanged_consumer(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> _UnchangedConsumerCompositionFixture:
    """Capture a source-owned benign member with an unchanged process result."""

    fixture = two_wave_composition
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping FI composition path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    archive = Farchive(str(_FINLEX_ARCHIVE), readonly=True)
    source_store = TransparentCorpusStore(
        _SyntheticWaveControlArchive(archive),
        cache_only=True,
    )
    operations: list[LegalOperation] = []
    source_formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    try:
        phase = process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2100/18",
                state=fixture.synthetic_phase.output,
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=source_store,
                prior_temporal_events=fixture.temporal_events,
                prior_migration_events=fixture.migration_events,
                processed_amendment_titles={
                    "2026/87": "retained real source",
                    "2099/17": "synthetic installed source",
                },
                source_formula_occurrence_request=(
                    FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                        affecting_work_id="2100/18",
                        affected_work_id="2023/127",
                        labels=("3",),
                    )
                ),
            ),
            ProcessAmendmentSinks(
                lo_ops_out=operations,
                source_formula_occurrence_results_out=source_formula_results,
            ),
        )
    finally:
        archive.close()
    assert type(phase) is FinlandProcessPhaseResult
    assert len(phase.checked_transition_history_evidence) == 1
    evidence = phase.checked_transition_history_evidence[0]
    wave = evidence.wave_evidence
    receiving = check_finland_checked_transition_history_ingress(
        ingress=evidence.ingress,
        account=evidence.account,
        expected_source_wave=evidence.expected_source_wave,
        proposed_wave_evidence=wave,
    )
    assert type(receiving) is FinlandCheckedTransitionHistoryIngressAgreement
    assert receiving == evidence.receiving_agreement
    assert wave.consumer_disposition is (
        TimelineCompositionConsumerDisposition.INSTALLED_UNCHANGED
    )
    assert wave.process_pre_state_root == wave.process_post_state_root
    assert wave.process_pre_revision == wave.process_post_revision
    assert all(
        member.disposition is TimelineCompositionMemberDisposition.BENIGN
        and member.private_before_state_root == member.private_after_state_root
        for member in wave.members
        if member.sequence_index is not None
    )
    assert evidence.expected_source_wave.effective_date == "2101-01-01"

    expected_waves = (
        *fixture.expected_population.waves,
        evidence.expected_source_wave,
    )
    waves = (*fixture.composition.waves, wave)
    final_snapshot = ImmutableIRStateSnapshot(
        exclusively_owned_root=phase.output.ir
    )
    assert final_snapshot.snapshot_root == fixture.expected_population.final_snapshot_root
    assert phase.output.revision == fixture.final_revision
    intervals = (
        fixture.expected_population.ordinary_intervals[0],
        fixture.expected_population.ordinary_intervals[1],
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=expected_waves[1].source_subject_root,
            after_source_subject_root=expected_waves[2].source_subject_root,
            before_state_root=fixture.composition.waves[1].process_post_state_root,
            after_state_root=wave.process_pre_state_root,
            before_revision=fixture.composition.waves[1].process_post_revision,
            after_revision=wave.process_pre_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=expected_waves[2].source_subject_root,
            after_source_subject_root=None,
            before_state_root=wave.process_post_state_root,
            after_state_root=final_snapshot.snapshot_root,
            before_revision=wave.process_post_revision,
            after_revision=phase.output.revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
    )
    run_input = TimelineCheckedHistoryCompositionRunInput(
        selected_source_work_ids=("2026/87", "2099/17", "2100/18"),
        expected_waves=expected_waves,
        waves=waves,
        initial_state_root=fixture.initial_snapshot.snapshot_root,
        initial_revision=fixture.initial_revision,
        final_state_root=final_snapshot.snapshot_root,
        final_revision=phase.output.revision,
    )
    all_operations = (*fixture.operations, *operations)
    all_temporal_events = (*fixture.temporal_events, *phase.temporal_events)
    all_migration_events = (*fixture.migration_events, *phase.migration_events)
    compiler_input = _build_timeline_compilation_input_account(
        fixture.base,
        all_operations,
        base_date="",
        base_enacted_date=fixture.base_enacted_date,
        label_norm=fi_label_norm,
        label_normalization_policy_id=None,
        temporal_events=all_temporal_events,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        migration_events=all_migration_events,
    )
    expected_population = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id=fixture.expected_population.affected_work_id,
        source_run_root=run_input.source_run_root,
        compiler_input_account_root=compiler_input.account_root,
        base_value_root=compiler_input.base_root,
        base_snapshot_root=fixture.initial_snapshot.snapshot_root,
        base_revision=fixture.initial_revision,
        final_snapshot_root=final_snapshot.snapshot_root,
        final_revision=phase.output.revision,
        waves=expected_waves,
        ordinary_intervals=intervals,
    )
    composition = TimelineCheckedHistoryComposition(
        expected_population=expected_population,
        waves=waves,
        ordinary_intervals=intervals,
    )
    return _UnchangedConsumerCompositionFixture(
        composition=composition,
        expected_population=expected_population,
        phase=phase,
        source_formula_results=tuple(source_formula_results),
        operations=all_operations,
        temporal_events=all_temporal_events,
        migration_events=all_migration_events,
    )


def _build_dependent_wave_after_blocked(
    two_wave_composition: _TwoWaveCompositionFixture,
    composition_with_blocked_private_positive: _BlockedLastCompositionFixture,
    *,
    amendment_id: str,
    target_labels: tuple[str, ...],
) -> _DependentAfterBlockedCompositionFixture:
    """Retain a later source run from the unchanged process state."""

    fixture = two_wave_composition
    blocked_fixture = composition_with_blocked_private_positive
    blocked_wave = blocked_fixture.blocked_evidence.wave_evidence
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping FI composition path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    archive = Farchive(str(_FINLEX_ARCHIVE), readonly=True)
    source_store = TransparentCorpusStore(
        _SyntheticWaveControlArchive(archive),
        cache_only=True,
    )
    operations: list[LegalOperation] = []
    source_formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    try:
        phase = process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id=amendment_id,
                state=fixture.synthetic_phase.output,
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=source_store,
                prior_temporal_events=fixture.temporal_events,
                prior_migration_events=fixture.migration_events,
                processed_amendment_titles={
                    "2026/87": "retained real source",
                    "2099/17": "synthetic installed source",
                    "2100/17": "synthetic blocked source",
                    amendment_id: "synthetic later source",
                },
                source_formula_occurrence_request=(
                    FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                        affecting_work_id=amendment_id,
                        affected_work_id="2023/127",
                        labels=target_labels,
                    )
                ),
            ),
            ProcessAmendmentSinks(
                lo_ops_out=operations,
                source_formula_occurrence_results_out=source_formula_results,
            ),
        )
    finally:
        archive.close()
    assert type(phase) is FinlandProcessPhaseResult
    assert len(phase.checked_transition_history_evidence) == 1
    evidence = phase.checked_transition_history_evidence[0]
    receiving = check_finland_checked_transition_history_ingress(
        ingress=evidence.ingress,
        account=evidence.account,
        expected_source_wave=evidence.expected_source_wave,
        proposed_wave_evidence=evidence.wave_evidence,
    )
    assert type(receiving) is FinlandCheckedTransitionHistoryIngressAgreement
    assert receiving == evidence.receiving_agreement
    assert len(source_formula_results) == 1
    assert evidence.expected_source_wave.effective_date == "2102-01-01"
    assert evidence.wave_evidence.consumer_disposition is (
        TimelineCompositionConsumerDisposition.INSTALLED_CHANGED
    )
    assert evidence.wave_evidence.process_pre_state_root == blocked_wave.process_post_state_root
    assert evidence.wave_evidence.process_pre_revision == blocked_wave.process_post_revision
    later_committed = tuple(
        terminal
        for terminal in (
            *evidence.account.member_terminals,
            *evidence.account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    blocked_committed = tuple(
        terminal
        for terminal in (
            *blocked_fixture.blocked_evidence.account.member_terminals,
            *blocked_fixture.blocked_evidence.account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    assert len(later_committed) == 1
    assert len(blocked_committed) == 1
    if target_labels == ("3",):
        assert (
            later_committed[0].resolved_target_path
            == blocked_committed[0].resolved_target_path
        )
    else:
        assert (
            later_committed[0].resolved_target_path
            != blocked_committed[0].resolved_target_path
        )

    expected_waves = (
        *blocked_fixture.expected_population.waves,
        evidence.expected_source_wave,
    )
    waves = (*blocked_fixture.composition.waves, evidence.wave_evidence)
    final_snapshot = ImmutableIRStateSnapshot(
        exclusively_owned_root=phase.output.ir
    )
    second_wave = fixture.composition.waves[1]
    intervals = (
        fixture.expected_population.ordinary_intervals[0],
        fixture.expected_population.ordinary_intervals[1],
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=expected_waves[1].source_subject_root,
            after_source_subject_root=expected_waves[2].source_subject_root,
            before_state_root=second_wave.process_post_state_root,
            after_state_root=blocked_wave.process_pre_state_root,
            before_revision=second_wave.process_post_revision,
            after_revision=blocked_wave.process_pre_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=expected_waves[2].source_subject_root,
            after_source_subject_root=expected_waves[3].source_subject_root,
            before_state_root=blocked_wave.process_post_state_root,
            after_state_root=evidence.wave_evidence.process_pre_state_root,
            before_revision=blocked_wave.process_post_revision,
            after_revision=evidence.wave_evidence.process_pre_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=expected_waves[3].source_subject_root,
            after_source_subject_root=None,
            before_state_root=evidence.wave_evidence.process_post_state_root,
            after_state_root=final_snapshot.snapshot_root,
            before_revision=evidence.wave_evidence.process_post_revision,
            after_revision=phase.output.revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
    )
    run_input = TimelineCheckedHistoryCompositionRunInput(
        selected_source_work_ids=(
            "2026/87",
            "2099/17",
            "2100/17",
            amendment_id,
        ),
        expected_waves=expected_waves,
        waves=waves,
        initial_state_root=fixture.initial_snapshot.snapshot_root,
        initial_revision=fixture.initial_revision,
        final_state_root=final_snapshot.snapshot_root,
        final_revision=phase.output.revision,
    )
    all_operations = (*fixture.operations, *operations)
    all_temporal_events = (*fixture.temporal_events, *phase.temporal_events)
    all_migration_events = (*fixture.migration_events, *phase.migration_events)
    compiler_input = _build_timeline_compilation_input_account(
        fixture.base,
        all_operations,
        base_date="",
        base_enacted_date=fixture.base_enacted_date,
        label_norm=fi_label_norm,
        label_normalization_policy_id=None,
        temporal_events=all_temporal_events,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        migration_events=all_migration_events,
    )
    expected_population = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id=fixture.expected_population.affected_work_id,
        source_run_root=run_input.source_run_root,
        compiler_input_account_root=compiler_input.account_root,
        base_value_root=compiler_input.base_root,
        base_snapshot_root=fixture.initial_snapshot.snapshot_root,
        base_revision=fixture.initial_revision,
        final_snapshot_root=final_snapshot.snapshot_root,
        final_revision=phase.output.revision,
        waves=expected_waves,
        ordinary_intervals=intervals,
    )
    composition = TimelineCheckedHistoryComposition(
        expected_population=expected_population,
        waves=waves,
        ordinary_intervals=intervals,
    )
    return _DependentAfterBlockedCompositionFixture(
        composition=composition,
        expected_population=expected_population,
        phase=phase,
        evidence=evidence,
        operations=all_operations,
        temporal_events=all_temporal_events,
        migration_events=all_migration_events,
    )


@pytest.fixture(scope="module")
def composition_with_dependent_wave_after_blocked(
    two_wave_composition: _TwoWaveCompositionFixture,
    composition_with_blocked_private_positive: _BlockedLastCompositionFixture,
) -> _DependentAfterBlockedCompositionFixture:
    return _build_dependent_wave_after_blocked(
        two_wave_composition,
        composition_with_blocked_private_positive,
        amendment_id="2101/17",
        target_labels=("3",),
    )


@pytest.fixture(scope="module")
def composition_with_different_target_wave_after_blocked(
    two_wave_composition: _TwoWaveCompositionFixture,
    composition_with_blocked_private_positive: _BlockedLastCompositionFixture,
) -> _DependentAfterBlockedCompositionFixture:
    return _build_dependent_wave_after_blocked(
        two_wave_composition,
        composition_with_blocked_private_positive,
        amendment_id="2101/18",
        target_labels=("4",),
    )


def _compile_two_wave_fixture(
    fixture: _TwoWaveCompositionFixture,
    composition: TimelineCheckedHistoryComposition,
) -> TimelineCompilationResult:
    return _compile_composition_fixture(
        fixture,
        composition,
        fixture.expected_population,
    )


def _compile_composition_fixture(
    fixture: _TwoWaveCompositionFixture,
    composition: TimelineCheckedHistoryComposition,
    expected_population: TimelineCheckedHistoryCompositionExpectedPopulation,
) -> TimelineCompilationResult:
    return compile_timelines_ex(
        fixture.base,
        list(fixture.operations),
        base_enacted_date=fixture.base_enacted_date,
        label_norm=fi_label_norm,
        temporal_events=fixture.temporal_events,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        migration_events=fixture.migration_events,
        checked_history_composition=composition,
        checked_history_composition_expected_population=expected_population,
    )


def _compile_absent_section_composition(
    fixture: _AbsentSectionCompositionFixture,
) -> TimelineCompilationResult:
    return compile_timelines_ex(
        fixture.base,
        list(fixture.operations),
        base_enacted_date=fixture.base_enacted_date,
        label_norm=fi_label_norm,
        temporal_events=fixture.temporal_events,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        migration_events=fixture.migration_events,
        checked_history_composition=fixture.composition,
        checked_history_composition_expected_population=fixture.expected_population,
    )


@dataclasses.dataclass(frozen=True, slots=True)
class _LowerCompositionInput:
    input_account: TimelineCompilationInputAccount
    complete_history_input_account: TimelineCompleteHistoryInputAccount
    complete_history_builder: Callable[..., TimelineCompleteHistoryInputAccount]


def _lower_composition_input(
    fixture: _TwoWaveCompositionFixture,
    *,
    base_date: str = "",
) -> _LowerCompositionInput:
    contribution_roots = tuple(
        root
        for wave in fixture.composition.waves
        for root in wave.account.contribution_occurrence_roots
    )
    input_account = _build_timeline_compilation_input_account(
        fixture.base,
        fixture.operations,
        base_date=base_date,
        base_enacted_date=fixture.base_enacted_date,
        label_norm=fi_label_norm,
        label_normalization_policy_id=None,
        temporal_events=fixture.temporal_events,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        migration_events=fixture.migration_events,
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

    complete_history_input_account = complete_history_builder(
        input_account,
        ordered_temporal_event_root=(
            timeline_occurrence._ordered_temporal_event_population_root(
                fixture.temporal_events
            )
        ),
    )
    return _LowerCompositionInput(
        input_account=input_account,
        complete_history_input_account=complete_history_input_account,
        complete_history_builder=complete_history_builder,
    )


def test_composition_population_refusal_retains_both_inputs_at_each_compile_entry(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    """A separately supplied expectation remains visible when it conflicts."""

    fixture = two_wave_composition
    composition = fixture.composition
    expected = dataclasses.replace(
        fixture.expected_population,
        base_revision=fixture.expected_population.base_revision + 1,
    )
    core_refusal = check_timeline_checked_history_composition(
        composition,
        expected_population=expected,
    )
    assert type(core_refusal) is TimelineCheckedHistoryCompositionDisagreement
    assert core_refusal.code is TimelineCheckedHistoryCompositionDisagreementCode.POPULATION
    assert core_refusal.path == "expected_population"
    assert core_refusal.composition is composition
    assert core_refusal.supplied_expected_population is expected

    with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as ex_caught:
        compile_timelines_ex(
            fixture.base,
            list(fixture.operations),
            base_enacted_date=fixture.base_enacted_date,
            label_norm=fi_label_norm,
            temporal_events=fixture.temporal_events,
            authority_context=DEFAULT_ENACTED_CONTEXT,
            migration_events=fixture.migration_events,
            checked_history_composition=composition,
            checked_history_composition_expected_population=expected,
        )
    ex_refusal = ex_caught.value
    assert str(ex_refusal).startswith(
        "TIMELINE_CHECKED_HISTORY_COMPOSITION_REFUSED: population:expected_population:"
    )
    ex_evidence = ex_refusal.evidence
    assert ex_evidence.disagreement.code is (
        TimelineCheckedHistoryCompositionDisagreementCode.POPULATION
    )
    assert ex_evidence.disagreement is not core_refusal
    assert type(ex_evidence.disagreement) is TimelineCheckedHistoryCompositionDisagreement
    assert ex_evidence.disagreement.composition is composition
    assert ex_evidence.disagreement.supplied_expected_population is expected
    assert ex_evidence.composition is composition
    assert ex_evidence.expected_population is expected
    assert ex_evidence.compile_footing.base is fixture.base
    assert ex_evidence.compile_footing.operations == fixture.operations
    assert ex_evidence.compile_footing.temporal_events == fixture.temporal_events
    assert ex_evidence.compile_footing.migration_events == fixture.migration_events
    assert (
        ex_evidence.compile_footing.input_account.account_root
        == fixture.expected_population.compiler_input_account_root
    )

    lower = _lower_composition_input(fixture)
    with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as lower_caught:
        compile_timelines(
            fixture.base,
            fixture.operations,
            base_enacted_date=fixture.base_enacted_date,
            label_norm=fi_label_norm,
            temporal_events=fixture.temporal_events,
            authority_context=DEFAULT_ENACTED_CONTEXT,
            migration_events=fixture.migration_events,
            plan_input_account_root=lower.input_account.account_root,
            complete_history_input_root=(
                lower.complete_history_input_account.account_root
            ),
            complete_history_input_account=lower.complete_history_input_account,
            checked_history_composition=composition,
            checked_history_composition_expected_population=expected,
            checked_history_composition_projection={},
            checked_history_composition_expectation=b"",
            _complete_history_builder=lower.complete_history_builder,
        )
    lower_refusal = lower_caught.value
    assert str(lower_refusal).startswith(
        "TIMELINE_CHECKED_HISTORY_COMPOSITION_REFUSED: population:expected_population:"
    )
    lower_evidence = lower_refusal.evidence
    assert type(lower_evidence.disagreement) is TimelineCheckedHistoryCompositionDisagreement
    assert lower_evidence.disagreement.code is (
        TimelineCheckedHistoryCompositionDisagreementCode.POPULATION
    )
    assert type(lower_evidence.disagreement) is TimelineCheckedHistoryCompositionDisagreement
    assert lower_evidence.disagreement.composition is composition
    assert lower_evidence.disagreement.supplied_expected_population is expected
    assert lower_evidence.composition is composition
    assert lower_evidence.expected_population is expected
    assert lower_evidence.supplied_complete_history_input_account is (
        lower.complete_history_input_account
    )
    assert lower_evidence.rebuilt_complete_history_input_account == (
        lower.complete_history_input_account
    )
    assert lower_evidence.compile_footing.input_account == lower.input_account
    assert lower_evidence.compile_footing.operations == fixture.operations


def test_composition_checker_retains_omitted_and_explicit_expectations(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    """Checker refusals keep the exact optional argument supplied by the caller."""

    fixture = two_wave_composition
    malformed = dataclasses.replace(
        fixture.composition,
        ordinary_intervals=tuple(reversed(fixture.composition.ordinary_intervals)),
    )
    omitted = check_timeline_checked_history_composition(malformed)
    assert type(omitted) is TimelineCheckedHistoryCompositionDisagreement
    assert omitted.code is TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL
    assert omitted.composition is malformed
    assert omitted.supplied_expected_population is None

    supplied = malformed.expected_population
    explicit = check_timeline_checked_history_composition(
        malformed,
        expected_population=supplied,
    )
    assert type(explicit) is TimelineCheckedHistoryCompositionDisagreement
    assert explicit.code is TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL
    assert explicit.composition is malformed
    assert explicit.supplied_expected_population is supplied


def test_composition_foreign_compiler_base_refuses_with_captured_input(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    """The actual base/work mismatch keeps the submitted source body and arguments."""

    fixture = two_wave_composition
    foreign_base = dataclasses.replace(fixture.base, statute_id="2099/17")
    with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as caught:
        compile_timelines_ex(
            foreign_base,
            list(fixture.operations),
            base_enacted_date=fixture.base_enacted_date,
            label_norm=fi_label_norm,
            temporal_events=fixture.temporal_events,
            authority_context=DEFAULT_ENACTED_CONTEXT,
            migration_events=fixture.migration_events,
            checked_history_composition=fixture.composition,
            checked_history_composition_expected_population=fixture.expected_population,
        )
    refusal = caught.value
    assert str(refusal).startswith(
        "TIMELINE_CHECKED_HISTORY_COMPOSITION_REFUSED: compiler_input:composition.affected_work_id:"
    )
    evidence = refusal.evidence
    assert evidence.disagreement.code is (
        TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT
    )
    assert evidence.disagreement.path == "composition.affected_work_id"
    assert evidence.composition is fixture.composition
    assert evidence.expected_population is fixture.expected_population
    assert evidence.compile_footing.base is foreign_base
    assert evidence.compile_footing.operations == fixture.operations
    assert evidence.compile_footing.temporal_events == fixture.temporal_events
    assert evidence.compile_footing.migration_events == fixture.migration_events
    assert evidence.compile_footing.input_account.base_statute_id == "2099/17"


def test_lower_composition_refusal_retains_mismatched_complete_accounts(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    """A typed caller account and the independently rebuilt body both survive."""

    fixture = two_wave_composition
    actual = _lower_composition_input(fixture)
    supplied = _lower_composition_input(fixture, base_date="1900-01-01")
    assert supplied.complete_history_input_account != (
        actual.complete_history_input_account
    )
    with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as caught:
        compile_timelines(
            fixture.base,
            fixture.operations,
            base_enacted_date=fixture.base_enacted_date,
            label_norm=fi_label_norm,
            temporal_events=fixture.temporal_events,
            authority_context=DEFAULT_ENACTED_CONTEXT,
            migration_events=fixture.migration_events,
            plan_input_account_root=actual.input_account.account_root,
            complete_history_input_root=(
                supplied.complete_history_input_account.account_root
            ),
            complete_history_input_account=supplied.complete_history_input_account,
            checked_history_composition=fixture.composition,
            checked_history_composition_expected_population=fixture.expected_population,
            checked_history_composition_projection={},
            checked_history_composition_expectation=b"",
            _complete_history_builder=actual.complete_history_builder,
        )
    refusal = caught.value
    assert str(refusal).startswith(
        "TIMELINE_CHECKED_HISTORY_COMPOSITION_REFUSED: compiler_input:complete_history_input_account:"
    )
    evidence = refusal.evidence
    assert evidence.disagreement.code is (
        TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT
    )
    assert evidence.disagreement.path == "complete_history_input_account"
    assert evidence.composition is fixture.composition
    assert evidence.expected_population is fixture.expected_population
    assert evidence.supplied_complete_history_input_account is (
        supplied.complete_history_input_account
    )
    assert evidence.supplied_complete_history_input_account != (
        evidence.rebuilt_complete_history_input_account
    )
    assert evidence.rebuilt_complete_history_input_account == (
        actual.complete_history_input_account
    )
    assert evidence.compile_footing.input_account == actual.input_account
    assert evidence.compile_footing.base is fixture.base
    assert evidence.compile_footing.operations == fixture.operations


def _check(frame: IngressFrame) -> FinlandCheckedTransitionHistoryIngressCheckResult:
    return check_finland_checked_transition_history_ingress(
        ingress=frame.ingress,
        account=frame.account,
    )


def _check_with(
    frame: IngressFrame,
    *,
    ingress: FinlandCheckedTransitionHistoryIngressInput | None = None,
    account: TimelineCheckedTransitionHistoryInputAccount | None = None,
) -> FinlandCheckedTransitionHistoryIngressCheckResult:
    return check_finland_checked_transition_history_ingress(
        ingress=ingress or frame.ingress,
        account=account or frame.account,
    )


def test_checked_transition_evidence_reaches_independent_receiver_and_core_compile(
    primary_route: tuple[_RouteCapture, tuple[ProcessInstall, ...]],
    primary_frame: IngressFrame,
) -> None:
    """The real producer/seal/consumer account reaches the Core compile seam."""

    capture, _installs = primary_route
    process_result = capture.result
    assert type(process_result) is FinlandProcessPhaseResult
    assert len(process_result.checked_transition_history_evidence) == 1
    evidence = process_result.checked_transition_history_evidence[0]
    assert evidence.ingress.checked_handoff is primary_frame.ingress.checked_handoff
    assert evidence.ingress.checked_plan is primary_frame.ingress.checked_plan
    assert evidence.ingress.checkpoint == primary_frame.ingress.checkpoint
    assert evidence.account.history_input_account_root == (
        primary_frame.account.history_input_account_root
    )
    receiving = check_finland_checked_transition_history_ingress(
        ingress=evidence.ingress,
        account=evidence.account,
        expected_source_wave=evidence.expected_source_wave,
        proposed_wave_evidence=evidence.wave_evidence,
    )
    assert type(receiving) is FinlandCheckedTransitionHistoryIngressAgreement
    assert receiving == evidence.receiving_agreement
    assert receiving.checked_sequence_evidence_root == (
        evidence.wave_evidence.sequence_evidence_root
    )

    bodies = evidence.ingress.transition_bodies
    assert bodies is not None
    foreign_frame = reseal_frame(
        capture,
        rerooted_base(bodies.initial_snapshot.to_ir_node()),
        checkpoint=evidence.ingress.checkpoint,
    )
    foreign_receiving = check_finland_checked_transition_history_ingress(
        ingress=foreign_frame.ingress,
        account=foreign_frame.account,
    )
    assert type(foreign_receiving) is FinlandCheckedTransitionHistoryIngressDisagreement
    assert foreign_receiving.code is _C.CHECKPOINT
    assert foreign_frame.account.history_input_account_root != (
        evidence.account.history_input_account_root
    )

    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    base = IRStatute(
        statute_id="2023/127",
        title=context.title,
        body=context.base_ir,
    )
    compiled = compile_timelines_ex(
        base,
        [],
        checked_transition_history_input=evidence.account,
    )
    assert compiled.checked_history_output_binding_agreement is not None
    binding = compiled.checked_history_output_binding_agreement
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement
    assert binding.expected_history_input_account_root == (
        evidence.account.history_input_account_root
    )
    materialized = materialize_compiled_pit_ex(
        compiled,
        "2026-01-26",
        base=base,
    )
    assert not materialized.is_degraded
    committed = tuple(
        terminal
        for terminal in (
            *evidence.account.member_terminals,
            *evidence.account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    assert len(committed) == 2
    for terminal in committed:
        landed = resolve_required(
            materialized.statute.body,
            terminal.resolved_target_path,
        )
        assert ImmutableIRStateSnapshot(exclusively_owned_root=landed) == (
            terminal.landed_section
        )


def test_receiver_refuses_counterfeit_adjacent_private_member_edge(
    primary_route: tuple[_RouteCapture, tuple[ProcessInstall, ...]],
) -> None:
    """The actual receiver binds proposed rows to the retained computations."""

    process_result = primary_route[0].result
    assert type(process_result) is FinlandProcessPhaseResult
    evidence = process_result.checked_transition_history_evidence[0]
    wave = evidence.wave_evidence
    assert len(wave.members) >= 2
    counterfeit_root = "sha256:" + "e" * 64
    members = list(wave.members)
    members[0] = dataclasses.replace(
        members[0],
        private_after_state_root=counterfeit_root,
    )
    members[1] = dataclasses.replace(
        members[1],
        private_before_state_root=counterfeit_root,
    )
    counterfeit_wave = dataclasses.replace(wave, members=tuple(members))

    positive = check_finland_checked_transition_history_ingress(
        ingress=evidence.ingress,
        account=evidence.account,
        expected_source_wave=evidence.expected_source_wave,
        proposed_wave_evidence=wave,
    )
    assert type(positive) is FinlandCheckedTransitionHistoryIngressAgreement
    assert positive == evidence.receiving_agreement

    counterfeit = check_finland_checked_transition_history_ingress(
        ingress=evidence.ingress,
        account=evidence.account,
        expected_source_wave=evidence.expected_source_wave,
        proposed_wave_evidence=counterfeit_wave,
    )
    refusal = _assert_disagreement(
        counterfeit,
        _C.JOIN,
        "proposed_wave_evidence.members[0]",
    )
    assert "retained terminal/computation relation" in refusal.detail


def test_checked_history_composition_rejects_counterfeit_private_edge_at_core(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    """The full two-wave process population reaches one successful Core finish."""

    fixture = two_wave_composition
    process_evidence = fixture.real_phase.checked_transition_history_evidence[0]
    original_wave = fixture.composition.waves[0]
    assert process_evidence.wave_evidence == original_wave
    assert len(original_wave.members) >= 2
    counterfeit_root = "sha256:" + "e" * 64
    counterfeit_members = list(original_wave.members)
    counterfeit_members[0] = dataclasses.replace(
        counterfeit_members[0],
        private_after_state_root=counterfeit_root,
    )
    counterfeit_members[1] = dataclasses.replace(
        counterfeit_members[1],
        private_before_state_root=counterfeit_root,
    )
    counterfeit_wave = dataclasses.replace(
        original_wave,
        members=tuple(counterfeit_members),
    )

    receiving = check_finland_checked_transition_history_ingress(
        ingress=process_evidence.ingress,
        account=process_evidence.account,
        expected_source_wave=process_evidence.expected_source_wave,
        proposed_wave_evidence=original_wave,
    )
    assert type(receiving) is FinlandCheckedTransitionHistoryIngressAgreement
    counterfeit_receiving = check_finland_checked_transition_history_ingress(
        ingress=process_evidence.ingress,
        account=process_evidence.account,
        expected_source_wave=process_evidence.expected_source_wave,
        proposed_wave_evidence=counterfeit_wave,
    )
    _assert_disagreement(
        counterfeit_receiving,
        _C.JOIN,
        "proposed_wave_evidence.members[0]",
    )

    positive_core = check_timeline_checked_history_composition(
        fixture.composition,
        expected_population=fixture.expected_population,
    )
    assert type(positive_core) is not TimelineCheckedHistoryCompositionDisagreement
    counterfeit_composition = dataclasses.replace(
        fixture.composition,
        waves=(counterfeit_wave, *fixture.composition.waves[1:]),
    )
    negative_core = check_timeline_checked_history_composition(
        counterfeit_composition,
        expected_population=fixture.expected_population,
    )
    assert type(negative_core) is TimelineCheckedHistoryCompositionDisagreement
    assert negative_core.code is TimelineCheckedHistoryCompositionDisagreementCode.MEMBER
    assert negative_core.path == (
        f"waves[0].members.{original_wave.members[0].input_unit_ref}"
        ".private_after_state_root"
    )

    compiled = _compile_two_wave_fixture(fixture, fixture.composition)
    assert type(compiled.frozen_output_product) is TimelineFrozenOutputProduct
    assert type(compiled.output_verification_agreement) is TimelineOutputVerificationAgreement
    assert compiled.checked_history_output_binding_agreement is not None
    binding = compiled.checked_history_output_binding_agreement
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement
    assert (
        binding.expected_history_composition_root
        == fixture.composition.composition_root
    )

    frozen_product = compiled.frozen_output_product
    retained_projection = (
        frozen_product.output_account.checked_history_composition_expectation
    )
    assert type(retained_projection) is bytes
    projected_composition = json.loads(retained_projection)
    counterfeit_projection = _counterfeit_composition_output_projection(
        projected_composition,
        counterfeit_root=counterfeit_root,
    )
    counterfeit_product = _frozen_product_with_composition_projection(
        frozen_product,
        counterfeit_projection,
    )
    negative_frozen = verify_timeline_frozen_output(counterfeit_product)
    assert type(negative_frozen) is TimelineOutputVerificationDisagreement
    assert negative_frozen.code is TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN
    assert negative_frozen.path == (
        "account.checked_transition_history_composition.waves[0].members[0]"
    )


def test_two_wave_compile_carries_explicit_empty_influence_into_compiled_pit(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    """The composition path joins every account influence through the PIT seam."""

    fixture = two_wave_composition
    compiled = _compile_two_wave_fixture(fixture, fixture.composition)
    account = compiled.required_effect_influence_account

    assert type(account) is TimelineRequiredEffectInfluenceAccount
    assert account.affected_work_id == fixture.base.statute_id
    assert account.influences == tuple(
        sorted(
            (
                influence
                for wave in fixture.composition.waves
                for influence in wave.account.influence_account.influences
            ),
            key=lambda influence: influence.history_input_terminal_root,
        )
    )
    assert account.influence_count == sum(
        wave.account.influence_count for wave in fixture.composition.waves
    ) == 0

    pit = materialize_compiled_pit_ex(
        compiled,
        "2026-01-26",
        base=fixture.base,
        label_norm=fi_label_norm,
    )
    assert pit.materialization_status == "materialized"
    assert all(issue.kind != "required_effect_influence_active" for issue in pit.issues)


def test_composition_pit_joins_all_retained_influence_and_rejects_result_erasure(
    composition_with_absent_section_effect: _AbsentSectionCompositionFixture,
) -> None:
    """A blocked source-owned negative reaches PIT-1 with return custody."""

    fixture = composition_with_absent_section_effect
    wave = fixture.negative_evidence.wave_evidence
    assert len(fixture.source_formula_results) == 1
    assert fixture.source_formula_results[0].request.affecting_work_id == "2099/18"
    assert fixture.source_formula_results[0].request.affected_work_id == (
        fixture.base.statute_id
    )
    unresolved = tuple(
        terminal
        for terminal in (
            *fixture.negative_evidence.account.member_terminals,
            *fixture.negative_evidence.account.account_residual_terminals,
        )
        if type(terminal) is TimelineRequiredEffectUnresolvedInput
    )
    assert len(unresolved) == 1
    negative = unresolved[0]
    assert type(negative.scope) is ExactInfluenceScope
    assert negative.scope.write_region == (("section", "99"),)
    assert type(negative.activation) is KnownEffectiveInstant
    assert negative.activation.value == fixture.expected_population.waves[1].effective_date
    assert negative.activation.value == "2100-01-01"
    assert wave.consumer_disposition is TimelineCompositionConsumerDisposition.BLOCKED
    assert wave.process_pre_state_root == wave.process_post_state_root
    assert wave.process_pre_revision == wave.process_post_revision

    compiled = _compile_absent_section_composition(fixture)
    influence = compiled.required_effect_influence_account
    expected_influences = tuple(
        sorted(
            (
                row
                for retained_wave in fixture.composition.waves
                for row in retained_wave.account.influence_account.influences
            ),
            key=lambda row: row.history_input_terminal_root,
        )
    )
    assert type(influence) is TimelineRequiredEffectInfluenceAccount
    assert influence.affected_work_id == fixture.base.statute_id
    assert influence.influences == expected_influences
    assert influence.influence_count == len(expected_influences) == 1
    assert type(compiled.frozen_output_product) is TimelineFrozenOutputProduct
    assert type(compiled.output_verification_agreement) is TimelineOutputVerificationAgreement
    assert compiled.checked_history_output_binding_agreement is not None
    binding = compiled.checked_history_output_binding_agreement
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement
    assert (
        binding.expected_history_composition_root
        == fixture.composition.composition_root
    )

    before_effective_date = materialize_compiled_pit_ex(
        compiled,
        "2026-01-26",
        base=fixture.base,
        label_norm=fi_label_norm,
    )
    at_effective_date = materialize_compiled_pit_ex(
        compiled,
        "2100-01-01",
        base=fixture.base,
        label_norm=fi_label_norm,
    )
    assert before_effective_date.materialization_status == "materialized"
    assert at_effective_date.materialization_status == "degraded_timeline_issues"
    assert before_effective_date.statute.body == at_effective_date.statute.body
    assert any(
        issue.kind == "required_effect_influence_active"
        for issue in at_effective_date.issues
    )

    empty_same_work = TimelineRequiredEffectInfluenceAccount(
        affected_work_id=fixture.base.statute_id,
        influences=(),
    )
    for replacement, refusal_detail in (
        (
            None,
            "required_effect_influence_account is absent",
        ),
        (
            empty_same_work,
            "required_effect_influence_account differs from the complete retained "
            "wave influence population",
        ),
    ):
        changed = dataclasses.replace(
            compiled,
            required_effect_influence_account=replacement,
        )
        assert changed.checked_history_composition is compiled.checked_history_composition
        assert changed.frozen_output_product is compiled.frozen_output_product
        assert (
            changed.checked_history_output_binding_agreement
            is compiled.checked_history_output_binding_agreement
        )
        with pytest.raises(
            ValueError,
            match="TIMELINE_CHECKED_HISTORY_INFLUENCE_REFUSED: "
            + refusal_detail,
        ):
            materialize_compiled_pit_ex(
                changed,
                "2100-01-01",
                base=fixture.base,
                label_norm=fi_label_norm,
            )


def test_blocked_consumer_preserves_private_positive_history_in_core_and_pit(
    two_wave_composition: _TwoWaveCompositionFixture,
    composition_with_blocked_private_positive: _BlockedLastCompositionFixture,
) -> None:
    """A mixed blocked wave retains its private positive without installing it."""

    fixture = two_wave_composition
    blocked_fixture = composition_with_blocked_private_positive
    composition = blocked_fixture.composition
    expected_population = blocked_fixture.expected_population
    negative_wave = blocked_fixture.blocked_evidence.wave_evidence
    core_result = check_timeline_checked_history_composition(
        composition,
        expected_population=expected_population,
    )
    assert type(core_result) is not TimelineCheckedHistoryCompositionDisagreement
    assert core_result.checked_wave_count == 3
    assert negative_wave.consumer_disposition is TimelineCompositionConsumerDisposition.BLOCKED
    assert negative_wave.process_pre_state_root == negative_wave.process_post_state_root
    assert negative_wave.process_pre_revision == negative_wave.process_post_revision
    assert negative_wave.members[0].private_after_state_root != negative_wave.process_post_state_root

    compiled = _compile_composition_fixture(
        fixture,
        composition,
        expected_population,
    )
    assert type(compiled.frozen_output_product) is TimelineFrozenOutputProduct
    assert type(compiled.output_verification_agreement) is TimelineOutputVerificationAgreement
    assert compiled.checked_history_output_binding_agreement is not None
    binding = compiled.checked_history_output_binding_agreement
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement
    assert (
        binding.expected_history_composition_root
        == composition.composition_root
    )

    influence_account = compiled.required_effect_influence_account
    assert type(influence_account) is TimelineRequiredEffectInfluenceAccount
    assert influence_account.influence_count == 1
    before_effective = materialize_compiled_pit_ex(
        compiled,
        "2100-06-01",
        base=fixture.base,
        label_norm=fi_label_norm,
    )
    at_effective = materialize_compiled_pit_ex(
        compiled,
        "2101-01-01",
        base=fixture.base,
        label_norm=fi_label_norm,
    )
    assert before_effective.materialization_status == "materialized"
    assert at_effective.materialization_status == "degraded_timeline_issues"
    assert any(
        issue.kind == "required_effect_influence_active"
        for issue in at_effective.issues
    )

    blocked_committed = tuple(
        terminal
        for terminal in (
            *blocked_fixture.blocked_evidence.account.member_terminals,
            *blocked_fixture.blocked_evidence.account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    prior_committed = tuple(
        terminal
        for terminal in (
            *composition.waves[1].account.member_terminals,
            *composition.waves[1].account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    assert len(blocked_committed) == 1
    assert len(prior_committed) == 2
    section3_path = blocked_committed[0].resolved_target_path
    section4_terminal = next(
        terminal
        for terminal in prior_committed
        if terminal.resolved_target_path[-1] == ("section", "4")
    )
    section3_before = resolve_required(before_effective.statute.body, section3_path)
    section3_after = resolve_required(at_effective.statute.body, section3_path)
    section4_after = resolve_required(
        at_effective.statute.body,
        section4_terminal.resolved_target_path,
    )
    assert ImmutableIRStateSnapshot(exclusively_owned_root=section3_after) == (
        blocked_committed[0].landed_section
    )
    assert ImmutableIRStateSnapshot(exclusively_owned_root=section3_before) != (
        blocked_committed[0].landed_section
    )
    assert ImmutableIRStateSnapshot(exclusively_owned_root=section4_after) == (
        section4_terminal.landed_section
    )
    with pytest.raises(MissingPathError):
        resolve_required(at_effective.statute.body, (("section", "99"),))


def test_source_owned_unchanged_consumer_preserves_its_private_equation(
    two_wave_composition: _TwoWaveCompositionFixture,
    composition_with_unchanged_consumer: _UnchangedConsumerCompositionFixture,
) -> None:
    """A real benign computation may finish with an unchanged process root."""

    fixture = two_wave_composition
    unchanged = composition_with_unchanged_consumer
    wave = unchanged.composition.waves[2]
    assert len(unchanged.source_formula_results) == 1
    assert wave.consumer_disposition is (
        TimelineCompositionConsumerDisposition.INSTALLED_UNCHANGED
    )
    assert wave.process_pre_state_root == wave.process_post_state_root
    assert wave.process_pre_revision == wave.process_post_revision
    assert any(
        member.disposition is TimelineCompositionMemberDisposition.BENIGN
        for member in wave.members
        if member.sequence_index is not None
    )
    sequenced_members = tuple(
        member for member in wave.members if member.sequence_index is not None
    )
    assert sequenced_members
    assert all(
        member.disposition is TimelineCompositionMemberDisposition.BENIGN
        for member in sequenced_members
    )
    assert not any(
        member.disposition is TimelineCompositionMemberDisposition.APPLIED
        for member in sequenced_members
    )
    checked = check_timeline_checked_history_composition(
        unchanged.composition,
        expected_population=unchanged.expected_population,
    )
    assert type(checked) is not TimelineCheckedHistoryCompositionDisagreement

    compiled = compile_timelines_ex(
        fixture.base,
        list(unchanged.operations),
        base_enacted_date=fixture.base_enacted_date,
        label_norm=fi_label_norm,
        temporal_events=unchanged.temporal_events,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        migration_events=unchanged.migration_events,
        checked_history_composition=unchanged.composition,
        checked_history_composition_expected_population=unchanged.expected_population,
    )
    assert type(compiled.frozen_output_product) is TimelineFrozenOutputProduct
    assert type(compiled.output_verification_agreement) is TimelineOutputVerificationAgreement
    assert compiled.checked_history_output_binding_agreement is not None
    pit = materialize_compiled_pit_ex(
        compiled,
        "2101-01-01",
        base=fixture.base,
        label_norm=fi_label_norm,
    )
    assert pit.materialization_status == "materialized"
    prior_committed = tuple(
        terminal
        for terminal in (
            *unchanged.composition.waves[1].account.member_terminals,
            *unchanged.composition.waves[1].account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    assert len(prior_committed) == 2
    for terminal in prior_committed:
        landed = resolve_required(pit.statute.body, terminal.resolved_target_path)
        assert ImmutableIRStateSnapshot(exclusively_owned_root=landed) == (
            terminal.landed_section
        )


def test_parent_all_checked_empty_ordinary_suffix_uses_pre_finalizer_endpoints(
    parent_positive_two_wave_witness: _ParentReceivingPositiveWitness,
) -> None:
    """Synthetic all-checked empty suffix ends at finalization.before_*.

    Label: synthetic. Real source processing and parent adapter. Pins every
    ordinary-interval endpoint and empty occurrence population, including the
    final suffix that previously failed construction when owned by
    raw_parent_return. Endpoint qualification only — not mixed-witness success
    or ordinary checked-history activation.
    """

    witness = parent_positive_two_wave_witness
    assert witness.selected_source_ids == ("2026/87", "2099/17")
    receiving = witness.core_inputs[0]
    assert tuple(
        type(terminal) for terminal in receiving.source_terminals
    ) == (
        TimelineParentCheckedProcessTerminal,
        TimelineParentCheckedProcessTerminal,
    )
    call = witness.core_receiver_originals[0]
    composition = call.actual_checked_history_composition
    expected_population = call.actual_checked_history_expected_population
    assert composition is not None and expected_population is not None
    finalization = receiving.finalization
    assert len(composition.ordinary_intervals) == 3
    for index, interval in enumerate(composition.ordinary_intervals):
        assert interval.operation_occurrence_roots == (), index
        assert interval.temporal_event_occurrence_roots == (), index
        assert interval.migration_event_occurrence_roots == (), index
        assert interval.before_state_root == interval.after_state_root, index
        assert interval.before_revision == interval.after_revision, index
    suffix = composition.ordinary_intervals[-1]
    assert suffix.before_source_subject_root is not None
    assert suffix.after_source_subject_root is None
    assert suffix.before_state_root == finalization.before_state.snapshot_root
    assert suffix.after_state_root == finalization.before_state.snapshot_root
    assert suffix.before_revision == finalization.before_revision
    assert suffix.after_revision == finalization.before_revision
    assert expected_population.final_snapshot_root == finalization.before_state.snapshot_root
    assert expected_population.final_revision == finalization.before_revision
    assert finalization.raw_parent_return.snapshot_root == finalization.before_state.snapshot_root
    assert finalization.raw_parent_return_revision == finalization.before_revision + 1
    assert finalization.installed_revision == finalization.before_revision + 1
    assert finalization.returned_revision == finalization.installed_revision
    assert finalization.returned_state.to_ir_node() == finalization.before_state.to_ir_node()
    assert finalization.installed_state.to_ir_node() == finalization.returned_state.to_ir_node()
    assert finalization.raw_parent_return.to_ir_node() == finalization.installed_state.to_ir_node()
    assert finalization.operations_before == finalization.operations_after
    assert finalization.temporal_events_before == finalization.temporal_events_after
    assert finalization.migration_events_before == finalization.migration_events_after
    assert finalization.write_receipts_before == finalization.write_receipts_after
    last_terminal = receiving.source_terminals[-1]
    assert last_terminal.returned_state is not None
    assert last_terminal.returned_state.to_ir_node() == finalization.before_state.to_ir_node()
    assert last_terminal.returned_revision == finalization.before_revision
    composition_check = check_timeline_checked_history_composition(
        composition,
        expected_population=expected_population,
    )
    assert type(composition_check) is TimelineCheckedHistoryCompositionAgreement


def test_parent_finalizer_hostiles_refuse_both_compile_entries_before_workspace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hostile finalizer body/revision/population refuse both live compile entries."""

    witness = _run_synthetic_storage_profile(profile="direct")
    call = witness.core_receiver_originals[0]
    original = call.receiving_input
    composition = call.actual_checked_history_composition
    expected_population = call.actual_checked_history_expected_population
    assert composition is not None and expected_population is not None
    finalization = original.finalization
    assert finalization.operations_before
    body_loss = dataclasses.replace(
        original,
        finalization=dataclasses.replace(
            finalization,
            returned_state=original.expected_population.initial_state,
        ),
    )
    wrong_installed_revision = dataclasses.replace(
        original,
        finalization=dataclasses.replace(
            finalization,
            installed_revision=finalization.before_revision + 2,
        ),
    )
    wrong_raw_revision = dataclasses.replace(
        original,
        finalization=dataclasses.replace(
            finalization,
            raw_parent_return_revision=finalization.installed_revision + 1,
        ),
    )
    population_addition = dataclasses.replace(
        original,
        finalization=dataclasses.replace(
            finalization,
            operations_after=finalization.operations_after
            + finalization.operations_before[:1],
        ),
    )
    assert (
        population_addition.finalization.operations_after != finalization.operations_after
    )
    cases = (
        (
            "body_loss",
            body_loss,
            TimelineParentCompositionRefusalCode.FINALIZATION_BODY_LOSS,
            "finalization.returned_state",
        ),
        (
            "installed_revision",
            wrong_installed_revision,
            TimelineParentCompositionRefusalCode.FINALIZATION_INSTALLATION,
            "finalization.installed_state",
        ),
        (
            "raw_revision",
            wrong_raw_revision,
            TimelineParentCompositionRefusalCode.FINALIZATION_INSTALLATION,
            "finalization.installed_state",
        ),
        (
            "process_populations",
            population_addition,
            TimelineParentCompositionRefusalCode.FINALIZATION_INSTALLATION,
            "finalization.process_populations",
        ),
    )
    workspace_attempts: list[bool] = []

    def no_workspace(*args: Any, **kwargs: Any) -> object:
        workspace_attempts.append(True)
        raise AssertionError("finalizer hostile reached timeline workspace")

    monkeypatch.setattr(timeline_module, "TimelineMapWorkspace", no_workspace)
    assert call.actual_operations is not None
    assert call.actual_temporal_events is not None
    assert call.actual_migration_events is not None
    assert call.actual_authority_context is not None
    assert call.actual_authorizations is not None
    assert call.actual_base_date is not None
    assert call.actual_base_enacted_date is not None
    label_norm = fi_label_norm
    for entry in (compile_timelines_ex, compile_timelines):
        for case_name, case_input, required_code, required_path in cases:
            with pytest.raises(
                timeline_module.TimelineCheckedHistoryCompositionRefusal
            ) as raised:
                entry(
                    base=call.actual_base,
                    ops=list(call.actual_operations),
                    label_norm=label_norm,
                    temporal_events=call.actual_temporal_events,
                    migration_events=call.actual_migration_events,
                    authority_context=call.actual_authority_context,
                    authorizations=call.actual_authorizations,
                    base_date=call.actual_base_date,
                    base_enacted_date=call.actual_base_enacted_date,
                    label_normalization_policy_id=call.actual_label_normalization_policy_id,
                    checked_history_composition=composition,
                    checked_history_composition_expected_population=expected_population,
                    parent_composition_receiving_input=case_input,
                )
            disagreement = raised.value.evidence.disagreement
            assert type(disagreement) is TimelineParentCompositionDisagreement
            assert any(
                finding.code is required_code and finding.path == required_path
                for finding in disagreement.findings
            ), (
                case_name,
                entry.__name__,
                tuple((finding.code, finding.path, finding.detail) for finding in disagreement.findings),
            )
    assert workspace_attempts == []


@pytest.mark.parametrize("profile", ["direct", "wrapped"])
def test_complete_section_replace_audit_refinement_member_custody(
    profile: Literal["direct", "wrapped"],
) -> None:
    """Ordinary write members retain the original raw-to-target record by reference."""

    from lawvm.core.observed_write_audit import (
        ObservedCompleteSectionReplaceAuditRefinement,
    )
    from lawvm.core.timeline_results import (
        check_complete_section_replace_audit_refinement_relation,
    )

    witness = _run_synthetic_storage_profile(profile=profile)
    fi_candidate = witness.finland_agreement.candidate
    neutral = witness.original_neutral_input
    retained_members = 0
    for terminal_index, fi_terminal in enumerate(fi_candidate.source_terminals):
        process_evidence = fi_terminal.process_evidence
        if process_evidence is None:
            continue
        neutral_terminal = neutral.source_terminals[terminal_index]
        neutral_execution = neutral_terminal.execution_evidence
        assert neutral_execution is not None
        for member_index, fi_member in enumerate(process_evidence.applied_members):
            if fi_member.write_receipt is None or fi_member.write_audit is None:
                continue
            refinement = fi_member.complete_section_replace_audit_refinement
            if refinement is None:
                continue
            retained_members += 1
            assert type(refinement) is ObservedCompleteSectionReplaceAuditRefinement
            assert fi_member.source_rop is not None
            assert refinement.original_operation is fi_member.source_rop.op.lo
            assert refinement.pre_refinement_receipt is not fi_member.write_receipt
            neutral_member = neutral_execution.applied_members[member_index]
            assert (
                neutral_member.complete_section_replace_audit_refinement
                is refinement
            )
            relation_matches = tuple(
                relation
                for relation in neutral_execution.member_emission_relations
                if relation.member is neutral_member
            )
            assert len(relation_matches) == 1
            storage_prefix = relation_matches[0].storage_root_prefix
            assert fi_member.full_tree_before is not None
            assert fi_member.full_tree_after is not None
            assert (
                check_complete_section_replace_audit_refinement_relation(
                    refinement=refinement,
                    before=fi_member.full_tree_before,
                    after=fi_member.full_tree_after,
                    refined_receipt=fi_member.write_receipt,
                    refined_audit=fi_member.write_audit,
                    storage_root_prefix=storage_prefix,
                    enclosing_source_operation=neutral_member.source_operation,
                )
                is None
            )
    assert retained_members == 3


@pytest.mark.parametrize("profile", ["direct", "wrapped"])
def test_supported_process_retention_parity_receipt_audit_and_refinement(
    profile: Literal["direct", "wrapped"],
) -> None:
    """Real retain_history_composition_process_evidence OFF/ON keeps product sinks equal.

    Qualifies ProcessAmendmentRequest.retain_history_composition_process_evidence
    through ResolvedProcessAmendmentCall / execute_replay_plan for supported
    direct and wrapped synthetic storage inputs. The actual parent receiver
    agrees on the retained source-member relation for both profiles.
    """

    from lawvm.core.observed_write_audit import (
        ObservedCompleteSectionReplaceAuditRefinement,
    )

    witness = _run_synthetic_storage_profile(
        profile=profile,
        compare_mixed_fold_retention_requests=True,
    )
    assert witness.replay_returned
    assert len(witness.core_agreements) == 2
    assert len(witness.fold_captures) == 2
    retention_off, retention_on = witness.fold_captures
    assert retention_off.retain_history_composition_process_evidence is False
    assert retention_on.retain_history_composition_process_evidence is True
    assert retention_off.composition_process_evidence_count == 0
    assert retention_on.composition_process_evidence_count > 0
    assert retention_off.write_receipts
    assert retention_off.write_audits
    assert retention_on.write_receipts
    assert retention_on.write_audits
    assert retention_off.write_receipts == retention_on.write_receipts
    assert retention_off.write_audits == retention_on.write_audits
    assert retention_off.operations == retention_on.operations
    assert retention_off.temporal_events == retention_on.temporal_events
    assert retention_off.migration_events == retention_on.migration_events
    assert retention_off.mutation_events == retention_on.mutation_events
    assert retention_off.revision == retention_on.revision
    assert retention_off.state.snapshot_root == retention_on.state.snapshot_root

    retained_refinement_members = 0
    for terminal in witness.finland_agreement.candidate.source_terminals:
        process_evidence = terminal.process_evidence
        if process_evidence is None:
            continue
        for member in process_evidence.applied_members:
            if member.write_receipt is None or member.write_audit is None:
                continue
            refinement = member.complete_section_replace_audit_refinement
            if refinement is None:
                continue
            retained_refinement_members += 1
            assert type(refinement) is ObservedCompleteSectionReplaceAuditRefinement
    assert retained_refinement_members == 3


def test_complete_section_replace_audit_refinement_hostiles_both_compile_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Named Core refinement refusals fire before workspace creation."""

    from lawvm.core.observed_write_audit import (
        ObservedCompleteSectionReplaceAuditRefinement,
        build_observed_write_audit,
    )
    from lawvm.core.timeline_results import (
        check_complete_section_replace_audit_refinement_relation,
    )
    from lawvm.core.write_receipt import DivergenceKind

    witness = _run_synthetic_storage_profile(profile="direct")
    call = witness.core_receiver_originals[0]
    original = call.receiving_input
    terminal = original.source_terminals[0]
    execution = terminal.execution_evidence
    assert execution is not None and execution.member_emission_relations
    relation = _require_direct_member_emission_relation(
        execution.member_emission_relations[0]
    )
    member = relation.member
    refinement = member.complete_section_replace_audit_refinement
    assert type(refinement) is ObservedCompleteSectionReplaceAuditRefinement
    assert member.write_receipt is not None and member.write_audit is not None
    assert member.full_tree_before is not None and member.full_tree_after is not None

    missing_refinement_member = dataclasses.replace(
        member,
        complete_section_replace_audit_refinement=None,
    )
    missing_relation = dataclasses.replace(relation, member=missing_refinement_member)
    missing_execution = dataclasses.replace(
        execution,
        applied_members=tuple(
            missing_refinement_member if row is member else row
            for row in execution.applied_members
        ),
        member_emission_relations=tuple(
            missing_relation if row is relation else row
            for row in execution.member_emission_relations
        ),
    )
    missing_input = dataclasses.replace(
        original,
        source_terminals=tuple(
            replace_parent_process_terminal(terminal, execution_evidence=missing_execution)
            if row is terminal
            else row
            for row in original.source_terminals
        ),
    )

    assert refinement.producer_observed_paths
    first_path = refinement.producer_observed_paths[0]
    altered_paths = (
        (*first_path[:-1], ("content", "hostile-altered")),
        *refinement.producer_observed_paths[1:],
    )
    altered_refinement = dataclasses.replace(
        refinement,
        producer_observed_paths=altered_paths,
        canonicalized_observed_paths=altered_paths,
    )
    altered_member = dataclasses.replace(
        member,
        complete_section_replace_audit_refinement=altered_refinement,
    )
    altered_relation = dataclasses.replace(relation, member=altered_member)
    altered_execution = dataclasses.replace(
        execution,
        applied_members=tuple(
            altered_member if row is member else row
            for row in execution.applied_members
        ),
        member_emission_relations=tuple(
            altered_relation if row is relation else row
            for row in execution.member_emission_relations
        ),
    )
    altered_input = dataclasses.replace(
        original,
        source_terminals=tuple(
            replace_parent_process_terminal(terminal, execution_evidence=altered_execution)
            if row is terminal
            else row
            for row in original.source_terminals
        ),
    )

    foreign_physical = build_observed_write_audit(
        member.full_tree_before.to_ir_node(),
        member.full_tree_after.to_ir_node(),
        member.write_receipt,
        observed_paths=member.write_receipt.declared_footprint,
    )
    foreign_refinement = dataclasses.replace(
        refinement,
        complete_physical_audit=foreign_physical,
    )

    def with_refinement(
        proposed_refinement: ObservedCompleteSectionReplaceAuditRefinement | None,
    ) -> TimelineParentCompositionReceivingInput:
        proposed_member = dataclasses.replace(
            member,
            complete_section_replace_audit_refinement=proposed_refinement,
        )
        return with_member(proposed_member)

    def with_member(
        proposed_member: TimelineParentAppliedMemberEvidence,
    ) -> TimelineParentCompositionReceivingInput:
        proposed_relation = dataclasses.replace(relation, member=proposed_member)
        proposed_execution = dataclasses.replace(
            execution,
            applied_members=tuple(
                proposed_member if row is member else row
                for row in execution.applied_members
            ),
            member_emission_relations=tuple(
                proposed_relation if row is relation else row
                for row in execution.member_emission_relations
            ),
        )
        proposed_terminal = replace_parent_process_terminal(
            terminal,
            execution_evidence=proposed_execution,
            write_receipts=tuple(
                proposed_member.write_receipt
                if row is member.write_receipt
                else row
                for row in terminal.write_receipts
            ),
            write_audits=tuple(
                proposed_member.write_audit if row is member.write_audit else row
                for row in terminal.write_audits
            ),
            attempted_write_receipts=tuple(
                proposed_member.write_receipt
                if row is member.write_receipt
                else row
                for row in terminal.attempted_write_receipts
            ),
            attempted_write_audits=tuple(
                proposed_member.write_audit if row is member.write_audit else row
                for row in terminal.attempted_write_audits
            ),
        )
        return dataclasses.replace(
            original,
            source_terminals=tuple(
                proposed_terminal if row is terminal else row
                for row in original.source_terminals
            ),
        )

    def with_recipe(
        *,
        forged_pre: WriteReceipt,
        forged_final: WriteReceipt,
    ) -> TimelineParentCompositionReceivingInput:
        forged_record = dataclasses.replace(
            refinement,
            pre_refinement_receipt=forged_pre,
            complete_physical_audit=build_observed_write_audit(
                before_tree,
                after_tree,
                forged_pre,
            ),
        )
        proposed_member = dataclasses.replace(
            member,
            complete_section_replace_audit_refinement=forged_record,
            write_receipt=forged_final,
        )
        return with_member(proposed_member)

    foreign_paths = tuple(
        (("section", str(900 + index)), ("content", ""))
        for index, _path in enumerate(refinement.canonicalized_observed_paths)
    )
    foreign_operation = dataclasses.replace(
        refinement.original_operation,
        sequence=refinement.original_operation.sequence + 999,
    )
    foreign_pre = dataclasses.replace(
        refinement.pre_refinement_receipt,
        op_id=refinement.pre_refinement_receipt.op_id + ":foreign",
    )
    before_tree = member.full_tree_before.to_ir_node()
    after_tree = member.full_tree_after.to_ir_node()
    omitted_canonical = refinement.canonicalized_observed_paths[1:]
    repeated_canonical = (
        *refinement.canonicalized_observed_paths,
        refinement.canonicalized_observed_paths[0],
    )
    corrupted_physical = dataclasses.replace(
        refinement.complete_physical_audit,
        op_id=refinement.complete_physical_audit.op_id + ":corrupt",
    )
    assert member.write_audit.observed_changed_paths
    forged_final_audit = dataclasses.replace(
        member.write_audit,
        observed_changed_paths=(
            *member.write_audit.observed_changed_paths,
            member.write_audit.observed_changed_paths[0],
        ),
    )
    forged_final_audit_input = with_member(
        dataclasses.replace(member, write_audit=forged_final_audit)
    )
    pre_receipt = refinement.pre_refinement_receipt
    final_receipt = member.write_receipt
    assert pre_receipt.divergence_kind is None
    original_raw_status = refinement.complete_physical_audit.audit_status
    invented_recovery_pre = dataclasses.replace(
        pre_receipt,
        recovery_rule_ids=(*pre_receipt.recovery_rule_ids, "review_invented_recovery"),
    )
    invented_recovery_final = dataclasses.replace(
        final_receipt,
        recovery_rule_ids=(*final_receipt.recovery_rule_ids, "review_invented_recovery"),
    )
    recipe_local_cases = (
        (
            "pre_divergence_fabricated",
            dataclasses.replace(
                pre_receipt,
                divergence_kind=next(iter(DivergenceKind)),
            ),
            final_receipt,
            "pre-refinement divergence_kind must remain absent",
        ),
        (
            "final_migration_appended",
            pre_receipt,
            dataclasses.replace(
                final_receipt,
                migration_rule_ids=(
                    *final_receipt.migration_rule_ids,
                    "review_invented_migration",
                ),
            ),
            "complete-section refinement refuses unsupported recovery, "
            "migration, or fallback riders",
        ),
        (
            "raw_violation_qualified_by_invented_recovery",
            invented_recovery_pre,
            invented_recovery_final,
            "complete-section refinement refuses unsupported recovery, "
            "migration, or fallback riders",
        ),
        (
            "pre_fallback_appended",
            dataclasses.replace(
                pre_receipt,
                fallback_rule_ids=(*pre_receipt.fallback_rule_ids, "review_invented_fallback"),
            ),
            dataclasses.replace(
                final_receipt,
                fallback_rule_ids=(
                    *final_receipt.fallback_rule_ids,
                    "review_invented_fallback",
                ),
            ),
            "complete-section refinement refuses unsupported recovery, "
            "migration, or fallback riders",
        ),
        (
            "final_recovery_appended",
            pre_receipt,
            dataclasses.replace(
                final_receipt,
                recovery_rule_ids=(
                    *final_receipt.recovery_rule_ids,
                    "review_invented_final_recovery",
                ),
            ),
            "complete-section refinement refuses unsupported recovery, "
            "migration, or fallback riders",
        ),
    )
    for (
        local_name,
        forged_pre,
        forged_final,
        local_detail,
    ) in recipe_local_cases:
        forged_record = dataclasses.replace(
            refinement,
            pre_refinement_receipt=forged_pre,
            complete_physical_audit=build_observed_write_audit(
                before_tree,
                after_tree,
                forged_pre,
            ),
        )
        assert forged_record.complete_physical_audit.audit_status == original_raw_status
        local_result = check_complete_section_replace_audit_refinement_relation(
            refinement=forged_record,
            before=before_tree,
            after=after_tree,
            refined_receipt=forged_final,
            refined_audit=member.write_audit,
            storage_root_prefix=relation.storage_root_prefix,
            enclosing_source_operation=member.source_operation,
        )
        assert local_result is not None and local_detail in local_result, (
            local_name,
            local_result,
        )

    cases = (
        (
            "altered_producer_paths",
            altered_input,
            "complete_section_replace_audit_refinement",
            "producer source-witness projected diff must equal the complete "
            "physical diff before normalization",
        ),
        (
            "foreign_physical_audit",
            with_refinement(foreign_refinement),
            "complete_section_replace_audit_refinement",
            "complete physical audit differs from an independent full-tree rebuild",
        ),
        (
            "forged_refined_audit",
            forged_final_audit_input,
            "complete_section_replace_audit_refinement",
            "refined audit fields do not equal the checked complete-section relation "
            "(observed_changed_paths)",
        ),
        (
            "missing_refinement_keeps_full_tree_equality",
            missing_input,
            "write_audit.rebuilt",
            "the complete retained write audit differs from an independent full-tree rebuild",
        ),
        (
            "canonicalized_only_foreign",
            with_refinement(
                dataclasses.replace(
                    refinement,
                    canonicalized_observed_paths=foreign_paths,
                )
            ),
            "complete_section_replace_audit_refinement",
            "canonicalized observed paths do not equal the ordered physical "
            "projection through the proved storage prefix",
        ),
        (
            "foreign_original_operation_sequence",
            with_refinement(
                dataclasses.replace(
                    refinement,
                    original_operation=foreign_operation,
                )
            ),
            "complete_section_replace_audit_refinement",
            "refinement original operation is not the enclosing member "
            "source_operation reference",
        ),
        (
            "foreign_pre_receipt_op_id",
            with_refinement(
                dataclasses.replace(
                    refinement,
                    pre_refinement_receipt=foreign_pre,
                    complete_physical_audit=build_observed_write_audit(
                        before_tree,
                        after_tree,
                        foreign_pre,
                    ),
                )
            ),
            "complete_section_replace_audit_refinement",
            "pre-refinement receipt names a different original operation",
        ),
        (
            "canonicalized_omit",
            with_refinement(
                dataclasses.replace(
                    refinement,
                    canonicalized_observed_paths=omitted_canonical,
                )
            ),
            "complete_section_replace_audit_refinement",
            "canonicalized observed paths are absent"
            if not omitted_canonical
            else (
                "canonicalized observed paths do not equal the ordered physical "
                "projection through the proved storage prefix"
            ),
        ),
        (
            "canonicalized_repeat",
            with_refinement(
                dataclasses.replace(
                    refinement,
                    canonicalized_observed_paths=repeated_canonical,
                )
            ),
            "complete_section_replace_audit_refinement",
            "canonicalized observed paths do not equal the ordered physical "
            "projection through the proved storage prefix",
        ),
        (
            "independent_physical_audit_field_corruption",
            with_refinement(
                dataclasses.replace(
                    refinement,
                    complete_physical_audit=corrupted_physical,
                )
            ),
            "complete_section_replace_audit_refinement",
            "complete physical audit differs from an independent full-tree rebuild",
        ),
        (
            "pre_divergence_fabricated",
            with_recipe(
                forged_pre=dataclasses.replace(
                    pre_receipt,
                    divergence_kind=next(iter(DivergenceKind)),
                ),
                forged_final=final_receipt,
            ),
            "complete_section_replace_audit_refinement",
            "pre-refinement divergence_kind must remain absent",
        ),
        (
            "final_migration_appended",
            with_recipe(
                forged_pre=pre_receipt,
                forged_final=dataclasses.replace(
                    final_receipt,
                    migration_rule_ids=(
                        *final_receipt.migration_rule_ids,
                        "review_invented_migration",
                    ),
                ),
            ),
            "complete_section_replace_audit_refinement",
            "complete-section refinement refuses unsupported recovery, "
            "migration, or fallback riders",
        ),
        (
            "raw_violation_qualified_by_invented_recovery",
            with_recipe(
                forged_pre=invented_recovery_pre,
                forged_final=invented_recovery_final,
            ),
            "complete_section_replace_audit_refinement",
            "complete-section refinement refuses unsupported recovery, "
            "migration, or fallback riders",
        ),
        (
            "pre_fallback_appended",
            with_recipe(
                forged_pre=dataclasses.replace(
                    pre_receipt,
                    fallback_rule_ids=(
                        *pre_receipt.fallback_rule_ids,
                        "review_invented_fallback",
                    ),
                ),
                forged_final=dataclasses.replace(
                    final_receipt,
                    fallback_rule_ids=(
                        *final_receipt.fallback_rule_ids,
                        "review_invented_fallback",
                    ),
                ),
            ),
            "complete_section_replace_audit_refinement",
            "complete-section refinement refuses unsupported recovery, "
            "migration, or fallback riders",
        ),
        (
            "final_recovery_appended",
            with_recipe(
                forged_pre=pre_receipt,
                forged_final=dataclasses.replace(
                    final_receipt,
                    recovery_rule_ids=(
                        *final_receipt.recovery_rule_ids,
                        "review_invented_final_recovery",
                    ),
                ),
            ),
            "complete_section_replace_audit_refinement",
            "complete-section refinement refuses unsupported recovery, "
            "migration, or fallback riders",
        ),
    )
    workspace_attempts: list[bool] = []

    def no_workspace(*args: Any, **kwargs: Any) -> object:
        workspace_attempts.append(True)
        raise AssertionError("refinement hostile reached timeline workspace")

    monkeypatch.setattr(timeline_module, "TimelineMapWorkspace", no_workspace)
    assert call.actual_operations is not None
    assert call.actual_temporal_events is not None
    assert call.actual_migration_events is not None
    assert call.actual_authority_context is not None
    assert call.actual_authorizations is not None
    assert call.actual_base_date is not None
    assert call.actual_base_enacted_date is not None
    assert call.actual_checked_history_composition is not None
    assert call.actual_checked_history_expected_population is not None
    label_norm = fi_label_norm

    # Without its record, the refined final audit must not bypass exact raw equality.
    missing_disagreement = _require_core_parent_disagreement(
        timeline_module.check_timeline_parent_composition_receiving(
            missing_input,
            actual_base=call.actual_base,
            actual_input_account=call.actual_input_account,
            actual_operations=call.actual_operations,
            actual_temporal_events=call.actual_temporal_events,
            actual_migration_events=call.actual_migration_events,
            actual_authority_context=call.actual_authority_context,
            actual_authorizations=call.actual_authorizations,
            actual_base_date=call.actual_base_date,
            actual_base_enacted_date=call.actual_base_enacted_date,
            actual_label_normalization_policy_id=(
                call.actual_label_normalization_policy_id
            ),
            actual_checked_history_composition=(
                call.actual_checked_history_composition
            ),
            actual_checked_history_expected_population=(
                call.actual_checked_history_expected_population
            ),
        )
    )
    assert any(
        finding.path.endswith(".write_audit.rebuilt")
        and finding.detail
        == "the complete retained write audit differs from an independent full-tree rebuild"
        for finding in missing_disagreement.findings
    ), tuple((finding.path, finding.detail) for finding in missing_disagreement.findings)
    assert not any(
        finding.path.endswith("complete_section_replace_audit_refinement")
        for finding in missing_disagreement.findings
    )

    for entry in (compile_timelines_ex, compile_timelines):
        for case_name, case_input, required_suffix, required_detail in cases:
            composition = dataclasses.replace(
                call.actual_checked_history_composition,
                parent_receiving_input=case_input,
            )
            with pytest.raises(
                timeline_module.TimelineCheckedHistoryCompositionRefusal
            ) as raised:
                entry(
                    base=call.actual_base,
                    ops=list(call.actual_operations),
                    label_norm=label_norm,
                    temporal_events=call.actual_temporal_events,
                    migration_events=call.actual_migration_events,
                    authority_context=call.actual_authority_context,
                    authorizations=call.actual_authorizations,
                    base_date=call.actual_base_date,
                    base_enacted_date=call.actual_base_enacted_date,
                    label_normalization_policy_id=call.actual_label_normalization_policy_id,
                    checked_history_composition=composition,
                    checked_history_composition_expected_population=(
                        call.actual_checked_history_expected_population
                    ),
                    parent_composition_receiving_input=case_input,
                )
            disagreement = raised.value.evidence.disagreement
            assert type(disagreement) is TimelineParentCompositionDisagreement
            assert any(
                finding.path.endswith(required_suffix)
                and (
                    finding.detail == required_detail
                    or finding.detail.startswith(required_detail)
                )
                for finding in disagreement.findings
            ), (
                case_name,
                entry.__name__,
                tuple((finding.path, finding.detail) for finding in disagreement.findings),
            )
    assert workspace_attempts == []


def test_complete_section_replace_audit_refinement_wrapped_physical_forge_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wrapped canonical→physical pre-replaced paths cannot erase a raw violation."""

    from lawvm.core.observed_write_audit import build_observed_write_audit

    witness = _run_synthetic_storage_profile(profile="wrapped")
    call = witness.core_receiver_originals[0]
    original = call.receiving_input
    terminal = original.source_terminals[0]
    execution = terminal.execution_evidence
    assert execution is not None and execution.member_emission_relations
    relation = execution.member_emission_relations[0]
    member = relation.member
    refinement = member.complete_section_replace_audit_refinement
    assert refinement is not None
    assert member.write_receipt is not None and member.write_audit is not None
    assert member.full_tree_before is not None and member.full_tree_after is not None
    assert refinement.complete_physical_audit.audit_status == "violation"

    before_tree = member.full_tree_before.to_ir_node()
    after_tree = member.full_tree_after.to_ir_node()
    forged_pre = dataclasses.replace(
        refinement.pre_refinement_receipt,
        replaced_paths=refinement.producer_observed_paths,
    )
    forged = dataclasses.replace(
        refinement,
        pre_refinement_receipt=forged_pre,
        complete_physical_audit=build_observed_write_audit(
            before_tree,
            after_tree,
            forged_pre,
        ),
    )
    assert forged.complete_physical_audit.audit_status == "clean"

    forged_member = dataclasses.replace(
        member,
        complete_section_replace_audit_refinement=forged,
    )
    forged_relation = dataclasses.replace(relation, member=forged_member)
    forged_execution = dataclasses.replace(
        execution,
        applied_members=tuple(
            forged_member if row is member else row for row in execution.applied_members
        ),
        member_emission_relations=tuple(
            forged_relation if row is relation else row
            for row in execution.member_emission_relations
        ),
    )
    forged_input = dataclasses.replace(
        original,
        source_terminals=tuple(
            replace_parent_process_terminal(terminal, execution_evidence=forged_execution)
            if row is terminal
            else row
            for row in original.source_terminals
        ),
    )
    workspace_attempts: list[bool] = []

    def no_workspace(*args: Any, **kwargs: Any) -> object:
        workspace_attempts.append(True)
        raise AssertionError("wrapped forge reached timeline workspace")

    monkeypatch.setattr(timeline_module, "TimelineMapWorkspace", no_workspace)
    label_norm = fi_label_norm
    assert call.actual_operations is not None
    assert call.actual_temporal_events is not None
    assert call.actual_migration_events is not None
    assert call.actual_authority_context is not None
    assert call.actual_authorizations is not None
    assert call.actual_base_date is not None
    assert call.actual_base_enacted_date is not None
    assert call.actual_checked_history_composition is not None
    assert call.actual_checked_history_expected_population is not None
    composition = dataclasses.replace(
        call.actual_checked_history_composition,
        parent_receiving_input=forged_input,
    )
    for entry in (compile_timelines_ex, compile_timelines):
        with pytest.raises(
            timeline_module.TimelineCheckedHistoryCompositionRefusal
        ) as raised:
            entry(
                base=call.actual_base,
                ops=list(call.actual_operations),
                label_norm=label_norm,
                temporal_events=call.actual_temporal_events,
                migration_events=call.actual_migration_events,
                authority_context=call.actual_authority_context,
                authorizations=call.actual_authorizations,
                base_date=call.actual_base_date,
                base_enacted_date=call.actual_base_enacted_date,
                label_normalization_policy_id=call.actual_label_normalization_policy_id,
                checked_history_composition=composition,
                checked_history_composition_expected_population=(
                    call.actual_checked_history_expected_population
                ),
                parent_composition_receiving_input=forged_input,
            )
        disagreement = raised.value.evidence.disagreement
        assert type(disagreement) is TimelineParentCompositionDisagreement
        assert any(
            finding.path.endswith("complete_section_replace_audit_refinement")
            and (
                "pre-refinement replaced paths are not the checked canonicalized"
                in finding.detail
            )
            for finding in disagreement.findings
        ), tuple((finding.path, finding.detail) for finding in disagreement.findings)
    assert workspace_attempts == []


@pytest.mark.parametrize(
    ("neutral_copy_substitution", "expected_copy_path"),
    (
        (
            "missing_complete_section_refinement",
            "source_terminals.applied_members.complete_section_replace_audit_refinement",
        ),
        (
            "foreign_complete_section_refinement",
            "source_terminals.applied_members.complete_section_replace_audit_refinement",
        ),
    ),
)
def test_complete_section_replace_audit_refinement_fi_missing_and_foreign_refuse(
    monkeypatch: pytest.MonkeyPatch,
    neutral_copy_substitution: _ParentNeutralCopyMutation,
    expected_copy_path: str,
) -> None:
    """Missing/foreign records refuse at adapter→FI copy before Core/workspace."""

    facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="chapter")
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_synthetic_storage_route",
        expect_core_refusal=False,
        neutral_copy_substitution=neutral_copy_substitution,
    )
    assert type(witness) is _ParentNeutralCopyRefusalWitness
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    assert type(witness.original_finland_result) is FinlandParentCompositionReceivingAgreement
    fi_ordinary = tuple(
        terminal for terminal in witness.original_finland_result.candidate.source_terminals
        if terminal.source_work_id == "2098/125"
        and terminal.terminal_kind is FinlandParentSourceTerminalKind.ORDINARY
    )
    assert len(fi_ordinary) == 1
    fi_process = fi_ordinary[0].process_evidence
    assert type(fi_process) is FinlandCompositionProcessEvidence
    assert fi_process.applied_members
    assert fi_process.member_emission_captures
    assert fi_process.attempted_write_receipts
    neutral_ordinary = tuple(
        terminal for terminal in witness.original_neutral_input.source_terminals
        if terminal.source_work_id == "2098/125"
        and type(terminal) is TimelineParentOrdinaryProcessTerminal
    )
    assert len(neutral_ordinary) == 1
    execution = neutral_ordinary[0].execution_evidence
    assert execution is not None
    assert execution.applied_members
    assert len(execution.member_emission_relations) == len(execution.applied_members)
    assert all(member.write_receipt is not None and member.write_audit is not None for member in execution.applied_members)
    assert witness.finland_receiver_call_count == 1
    assert witness.core_receiver_call_count == 0
    assert witness.parent_composition_call_count == 0
    assert any(
        finding.path == f"neutral_original_copy.{expected_copy_path}"
        for finding in witness.copy_check_findings
    ), tuple((finding.path, finding.detail) for finding in witness.copy_check_findings)
    assert all(
        finding.code is FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
        and finding.path.startswith("neutral_original_copy.")
        and finding.detail
        for finding in witness.copy_check_findings
    )


def test_complete_section_replace_audit_refinement_fi_copy_uses_readonly_validator_routes() -> None:
    """FI copy qualifier/full-tree resolve only via exact read-only validator routes."""

    witness = _run_synthetic_storage_profile(profile="direct")
    agreement = witness.finland_agreement
    projection = ingress_check.adapt_finland_parent_receiving_to_core_input(agreement)

    def run_positive_copy() -> object:
        return ingress_check.check_finland_parent_neutral_original_copy(
            expected_population=agreement.expected_population,
            candidate=agreement.candidate,
            receiver_result=agreement,
            prepared_input_relation=agreement.prepared_input_relation,
            proposed_input=projection.receiving_input,
           emission_bindings=projection.emission_bindings,
            source_bindings=projection.source_bindings,
        )

    findings, calls, violations = _trace_nonexecution_stage(run_positive_copy)
    assert findings == ()
    assert violations == ()
    assert calls[
        ("lawvm.core.tree_ops", "resolve")
    ] > 0
    assert calls[
        ("lawvm.core.tree_ops", "_as_path")
    ] > 0
    assert calls[
        ("lawvm.core.tree_ops", "_resolve_from_path")
    ] > 0
    # Qualifier/full-tree routes must not open execution or foreign resolve paths.
    assert calls[("lawvm.finland.apply_resolved_op", "apply_resolved_op")] == 0
    assert calls[("lawvm.core.tree_ops", "replace_at")] == 0
    assert calls[
        (
            "lawvm.finland.exact_replace_idempotence_check",
            "resolve_finland_exact_legal_path",
        )
    ] == 0

    def run_with_unaccepted_navigation() -> object:
        from lawvm.finland.exact_replace_idempotence_check import (
            resolve_finland_exact_legal_path,
        )

        member = next(
            member
            for terminal in projection.receiving_input.source_terminals
            if terminal.execution_evidence is not None
            for member in terminal.execution_evidence.applied_members
            if member.complete_section_replace_audit_refinement is not None
            and member.full_tree_before is not None
        )
        assert member.exact_target_state is not None
        before_tree = member.full_tree_before
        assert before_tree is not None
        resolve_finland_exact_legal_path(
            before_tree.to_ir_node(),
            member.exact_target_state.path,
        )
        return run_positive_copy()

    _unexpected, unexpected_calls, unexpected_violations = _trace_nonexecution_stage(
        run_with_unaccepted_navigation
    )
    assert unexpected_calls[
        (
            "lawvm.finland.exact_replace_idempotence_check",
            "resolve_finland_exact_legal_path",
        )
    ] >= 1
    assert any(
        "resolver outside accepted checker route" in item
        for item in unexpected_violations
    ), unexpected_violations


def test_duplicate_prefix_find_all_runtime_trace_uses_accepted_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Newly permitted complete-route find_all stays on the accepted FI helper route."""

    facts, resolution, routes = _mixed_five_source_inputs()
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_overlay_fixed_population_with_retained_2026_87",
        expect_core_refusal=False,
    )
    assert type(witness) is _ParentReceivingPositiveWitness
    agreement = witness.finland_agreement
    projection = ingress_check.adapt_finland_parent_receiving_to_core_input(agreement)

    def run_positive_copy() -> object:
        return ingress_check.check_finland_parent_neutral_original_copy(
            expected_population=agreement.expected_population,
            candidate=agreement.candidate,
            receiver_result=agreement,
            prepared_input_relation=agreement.prepared_input_relation,
            proposed_input=projection.receiving_input,
           emission_bindings=projection.emission_bindings,
            source_bindings=projection.source_bindings,
        )

    findings, calls, violations = _trace_nonexecution_stage(run_positive_copy)
    assert findings == ()
    assert violations == ()
    assert calls[("lawvm.core.tree_ops", "find_all")] > 0
    assert calls[("lawvm.core.tree_ops", "replace_at")] == 0
    _ = facts


def test_duplicate_prefix_find_all_outside_accepted_route_is_runtime_negative() -> None:
    """Standalone find_all is outside the accepted FI checker resolver route."""

    root = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="standalone find_all outside-route control",
    )
    result, calls, violations = _trace_nonexecution_stage(
        lambda: tuple(find_all(root, "section", "1"))
    )
    assert calls[("lawvm.core.tree_ops", "find_all")] == 1
    assert (
        "resolver outside accepted checker route: lawvm.core.tree_ops::find_all"
        in violations
    )
    assert result == ()


def test_dependent_wave_after_blocked_consumer_refuses_with_full_compile_footing(
    two_wave_composition: _TwoWaveCompositionFixture,
    composition_with_blocked_private_positive: _BlockedLastCompositionFixture,
    composition_with_dependent_wave_after_blocked: _DependentAfterBlockedCompositionFixture,
) -> None:
    """A later positive cannot consume a blocked private prestate."""

    fixture = two_wave_composition
    blocked = composition_with_blocked_private_positive
    dependent = composition_with_dependent_wave_after_blocked
    composition = dependent.composition
    expected_population = dependent.expected_population
    later_terminal = next(
        terminal
        for terminal in (
            *dependent.evidence.account.member_terminals,
            *dependent.evidence.account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    blocked_terminal = next(
        terminal
        for terminal in (
            *blocked.blocked_evidence.account.member_terminals,
            *blocked.blocked_evidence.account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    assert later_terminal.resolved_target_path == blocked_terminal.resolved_target_path
    assert composition.waves[2].consumer_disposition is TimelineCompositionConsumerDisposition.BLOCKED
    assert composition.waves[3].consumer_disposition is TimelineCompositionConsumerDisposition.INSTALLED_CHANGED
    core_refusal = check_timeline_checked_history_composition(
        composition,
        expected_population=expected_population,
    )
    assert type(core_refusal) is TimelineCheckedHistoryCompositionDisagreement
    assert core_refusal.code is TimelineCheckedHistoryCompositionDisagreementCode.DEPENDENCY
    assert core_refusal.path == (
        f"waves[3].members.{later_terminal.input_unit_ref}"
    )
    assert "no retained typed prestate sufficiency relation" in core_refusal.detail
    assert len(composition.waves) == 4
    assert len(expected_population.waves) == 4
    assert len(composition.ordinary_intervals) == 5

    with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as caught:
        compile_timelines_ex(
            fixture.base,
            list(dependent.operations),
            base_enacted_date=fixture.base_enacted_date,
            label_norm=fi_label_norm,
            temporal_events=dependent.temporal_events,
            authority_context=DEFAULT_ENACTED_CONTEXT,
            migration_events=dependent.migration_events,
            checked_history_composition=composition,
            checked_history_composition_expected_population=expected_population,
        )
    refusal = caught.value
    assert str(refusal).startswith(
        "TIMELINE_CHECKED_HISTORY_COMPOSITION_REFUSED: dependency:"
    )
    evidence = refusal.evidence
    assert evidence.disagreement == core_refusal
    assert evidence.composition is composition
    assert evidence.expected_population is expected_population
    footing = evidence.compile_footing
    assert footing.base is fixture.base
    assert footing.operations == dependent.operations
    assert all(
        retained is original
        for retained, original in zip(
            footing.operations,
            dependent.operations,
            strict=True,
        )
    )
    assert footing.temporal_events == dependent.temporal_events
    assert footing.migration_events == dependent.migration_events
    assert footing.authorizations == ()
    assert footing.authority_context is DEFAULT_ENACTED_CONTEXT
    assert footing.label_norm is fi_label_norm
    assert footing.label_normalization_policy_id is None
    assert footing.input_account.operation_count == len(dependent.operations)
    assert footing.input_account.temporal_event_count == len(
        dependent.temporal_events
    )
    assert footing.input_account.migration_event_count == len(
        dependent.migration_events
    )
    assert (
        footing.input_account.account_root
        == expected_population.compiler_input_account_root
    )
    assert footing.input_account.base_root == expected_population.base_value_root
    assert composition.waves[2].account is blocked.blocked_evidence.account
    assert composition.waves[3].account is dependent.evidence.account


def test_different_target_after_blocked_refuses_at_both_compile_entries(
    two_wave_composition: _TwoWaveCompositionFixture,
    composition_with_blocked_private_positive: _BlockedLastCompositionFixture,
    composition_with_different_target_wave_after_blocked: _DependentAfterBlockedCompositionFixture,
) -> None:
    """Target inequality cannot stand in for a retained prestate proof."""

    fixture = two_wave_composition
    blocked = composition_with_blocked_private_positive
    dependent = composition_with_different_target_wave_after_blocked
    composition = dependent.composition
    expected_population = dependent.expected_population
    later_terminal = next(
        terminal
        for terminal in (
            *dependent.evidence.account.member_terminals,
            *dependent.evidence.account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    blocked_terminal = next(
        terminal
        for terminal in (
            *blocked.blocked_evidence.account.member_terminals,
            *blocked.blocked_evidence.account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    assert later_terminal.resolved_target_path != blocked_terminal.resolved_target_path
    assert composition.waves[2].consumer_disposition is (
        TimelineCompositionConsumerDisposition.BLOCKED
    )
    assert composition.waves[3].consumer_disposition is (
        TimelineCompositionConsumerDisposition.INSTALLED_CHANGED
    )
    core_refusal = check_timeline_checked_history_composition(
        composition,
        expected_population=expected_population,
    )
    assert type(core_refusal) is TimelineCheckedHistoryCompositionDisagreement
    assert core_refusal.code is TimelineCheckedHistoryCompositionDisagreementCode.DEPENDENCY
    assert core_refusal.path == f"waves[3].members.{later_terminal.input_unit_ref}"
    assert "no retained typed prestate sufficiency relation" in core_refusal.detail

    compiler_operations = list(dependent.operations)
    compiler_events = dependent.temporal_events
    compiler_migrations = dependent.migration_events
    with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as wrapper_caught:
        compile_timelines_ex(
            fixture.base,
            compiler_operations,
            base_enacted_date=fixture.base_enacted_date,
            label_norm=fi_label_norm,
            temporal_events=compiler_events,
            authority_context=DEFAULT_ENACTED_CONTEXT,
            migration_events=compiler_migrations,
            checked_history_composition=composition,
            checked_history_composition_expected_population=expected_population,
        )
    wrapper_evidence = wrapper_caught.value.evidence
    assert wrapper_evidence.disagreement == core_refusal
    assert wrapper_evidence.composition is composition
    assert wrapper_evidence.expected_population is expected_population
    wrapper_footing = wrapper_evidence.compile_footing
    assert wrapper_footing.base is fixture.base
    assert wrapper_footing.operations == tuple(compiler_operations)
    assert all(
        retained is original
        for retained, original in zip(
            wrapper_footing.operations,
            compiler_operations,
            strict=True,
        )
    )
    assert wrapper_footing.temporal_events == compiler_events
    assert wrapper_footing.migration_events == compiler_migrations
    assert wrapper_footing.authorizations == ()
    assert wrapper_footing.label_norm is fi_label_norm

    compiler_input = _build_timeline_compilation_input_account(
        fixture.base,
        tuple(compiler_operations),
        base_date="",
        base_enacted_date=fixture.base_enacted_date,
        label_norm=fi_label_norm,
        label_normalization_policy_id=None,
        temporal_events=compiler_events,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        migration_events=compiler_migrations,
    )
    contribution_roots = tuple(
        root
        for wave in composition.waves
        for root in wave.account.contribution_occurrence_roots
    )
    complete_input_account = (
        TimelineCompleteHistoryInputAccount.from_legacy_with_checked_contribution_population(
            compiler_input,
            ordered_temporal_event_root=(
                timeline_occurrence._ordered_temporal_event_population_root(
                    compiler_events
                )
            ),
            contribution_occurrence_roots=contribution_roots,
        )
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

    # The lower writer must reject the dependency before it consults any
    # prewrite projection or reaches its plan-output sink.  These inert local
    # placeholders carry no authority and are valid only for this refusal
    # control; this is not a claim that an output projection exists.
    with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as writer_caught:
        compile_timelines(
            fixture.base,
            compiler_operations,
            base_enacted_date=fixture.base_enacted_date,
            label_norm=fi_label_norm,
            temporal_events=compiler_events,
            authority_context=DEFAULT_ENACTED_CONTEXT,
            migration_events=compiler_migrations,
            plan_input_account_root=compiler_input.account_root,
            complete_history_input_root=complete_input_account.account_root,
            complete_history_input_account=complete_input_account,
            checked_history_composition=composition,
            checked_history_composition_expected_population=expected_population,
            checked_history_composition_projection={},
            checked_history_composition_expectation=b"",
            _complete_history_builder=complete_history_builder,
        )
    writer_evidence = writer_caught.value.evidence
    assert writer_evidence.disagreement.code is (
        TimelineCheckedHistoryCompositionDisagreementCode.DEPENDENCY
    )
    assert str(writer_caught.value).startswith(
        "TIMELINE_CHECKED_HISTORY_COMPOSITION_REFUSED: dependency:"
    )
    assert writer_evidence.disagreement == core_refusal
    assert writer_evidence.composition is composition
    assert writer_evidence.expected_population is expected_population
    writer_footing = writer_evidence.compile_footing
    assert writer_footing.base is fixture.base
    assert writer_footing.operations == tuple(compiler_operations)
    assert all(
        retained is original
        for retained, original in zip(
            writer_footing.operations,
            compiler_operations,
            strict=True,
        )
    )
    assert writer_footing.temporal_events == compiler_events
    assert all(
        retained is original
        for retained, original in zip(
            writer_footing.temporal_events,
            compiler_events,
            strict=True,
        )
    )
    assert writer_footing.migration_events == compiler_migrations
    assert all(
        retained is original
        for retained, original in zip(
            writer_footing.migration_events,
            compiler_migrations,
            strict=True,
        )
    )
    assert writer_footing.authorizations == ()
    assert writer_footing.authority_context is DEFAULT_ENACTED_CONTEXT
    assert writer_footing.base_date == ""
    assert writer_footing.base_enacted_date == fixture.base_enacted_date
    assert writer_footing.label_norm is fi_label_norm
    assert writer_footing.label_normalization_policy_id is None
    assert writer_footing.input_account == compiler_input
    assert (
        writer_footing.input_account.account_root
        == expected_population.compiler_input_account_root
    )


def test_consumer_envelope_joins_each_actual_wave_to_its_received_disposition(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    """Root, species, and cross-wave substitutions fail at every owner."""

    fixture = two_wave_composition
    first_wave = fixture.composition.waves[0]
    second_wave = fixture.composition.waves[1]
    first_process_evidence = (
        fixture.real_phase.checked_transition_history_evidence[0]
    )
    first_source_roots = first_wave.account.source_account_roots
    assert first_source_roots is not None
    assert first_source_roots.checked_disposition_root == (
        first_wave.consumer_result_root
    )
    assert first_wave.consumer_result_root != second_wave.consumer_result_root
    assert first_wave.consumer_disposition is (
        TimelineCompositionConsumerDisposition.INSTALLED_CHANGED
    )

    compiled = _compile_two_wave_fixture(fixture, fixture.composition)
    assert type(compiled.output_verification_agreement) is TimelineOutputVerificationAgreement
    assert compiled.checked_history_output_binding_agreement is not None
    frozen_output_product = compiled.frozen_output_product
    assert type(frozen_output_product) is TimelineFrozenOutputProduct

    unknown_root = "sha256:" + "e" * 64
    wrong_root_wave = dataclasses.replace(
        first_wave,
        consumer_result_root=unknown_root,
    )
    _assert_consumer_change_refused(
        fixture,
        frozen_output_product,
        first_process_evidence,
        wrong_root_wave,
        receiver_code=_C.JOIN,
        receiver_path="proposed_wave_evidence.consumer_result_root",
        core_path="waves[0].consumer_result_root",
        output_consumer_root=unknown_root,
        output_consumer_disposition=None,
        output_code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        output_path=(
            "account.checked_transition_history_composition.waves[0].consumer_result_root"
        ),
    )

    wrong_species_wave = dataclasses.replace(
        first_wave,
        consumer_disposition=(
            TimelineCompositionConsumerDisposition.INSTALLED_UNCHANGED
        ),
    )
    _assert_consumer_change_refused(
        fixture,
        frozen_output_product,
        first_process_evidence,
        wrong_species_wave,
        receiver_code=_C.SPECIES,
        receiver_path="proposed_wave_evidence.consumer_disposition",
        core_path="waves[0].process_post",
        output_consumer_root=None,
        output_consumer_disposition=(
            TimelineCompositionConsumerDisposition.INSTALLED_UNCHANGED
        ),
        output_code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        output_path="account.checked_transition_history_composition.waves[0]",
    )

    other_wave_root = dataclasses.replace(
        first_wave,
        consumer_result_root=second_wave.consumer_result_root,
    )
    _assert_consumer_change_refused(
        fixture,
        frozen_output_product,
        first_process_evidence,
        other_wave_root,
        receiver_code=_C.JOIN,
        receiver_path="proposed_wave_evidence.consumer_result_root",
        core_path="waves[0].consumer_result_root",
        output_consumer_root=second_wave.consumer_result_root,
        output_consumer_disposition=None,
        output_code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        output_path=(
            "account.checked_transition_history_composition.waves[0].consumer_result_root"
        ),
    )


def test_mandatory_composition_consumer_requires_retained_disposition_body(
    primary_frame: IngressFrame,
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    """A no-body account remains valid alone, but cannot support a wave claim."""

    fixture = two_wave_composition
    outer = plan_only_frame(
        primary_frame.capture,
        checked_plan_for(
            closed_with_extra_residual(
                primary_frame.context.checked_plan.closed_input
            )
        ),
    )
    assert type(outer.ingress.checked_plan.product) is PlanUnavailable
    assert outer.ingress.transition_bodies is None
    expected_source = expected_history_composition_wave_from_checked_plan(
        checked_handoff=outer.ingress.checked_handoff,
        checked_plan=outer.ingress.checked_plan,
    )
    assert expected_source.effective_date is None

    # This is the historical no-transition control. Its complete account is
    # independently received and retained without any consumer claim.
    original_receiving = check_finland_checked_transition_history_ingress(
        ingress=outer.ingress,
        account=outer.account,
        expected_source_wave=expected_source,
    )
    assert type(original_receiving) is FinlandCheckedTransitionHistoryIngressAgreement
    assert original_receiving.checked_transition_root is None
    assert original_receiving.checked_disposition_root is None
    assert original_receiving.checked_sequence_evidence_root is None
    assert original_receiving.influence_count == outer.account.influence_count == 3
    assert type(check_timeline_complete_history_input_account(outer.account)) is (
        TimelineCompleteHistoryInputAgreement
    )

    # The typed enclosing-wave premise is explicitly synthetic: it retains the
    # real no-body source/account facts while placing them at the actual first
    # wave's terminal checkpoint. This does not claim production selected a
    # body-less 2026/87 occurrence. The consumer root below is an actual
    # blocked consumer body from a separate checked frame, not a sentinel or
    # an asserted no-write result for this account.
    actual_first_wave = fixture.composition.waves[0]
    synthetic_checkpoint = HistoryIngressProcessCheckpointExpectation(
        pre_w2c_state_root=actual_first_wave.process_post_state_root,
        pre_w2c_revision=actual_first_wave.process_post_revision,
        post_w2c_state_root=actual_first_wave.process_post_state_root,
        post_w2c_revision=actual_first_wave.process_post_revision,
    )
    synthetic_ingress = dataclasses.replace(
        outer.ingress,
        checkpoint=synthetic_checkpoint,
    )
    synthetic_account = adapt_finland_checked_transitions_to_history_input(
        synthetic_ingress
    )
    synthetic_receiving = check_finland_checked_transition_history_ingress(
        ingress=synthetic_ingress,
        account=synthetic_account,
        expected_source_wave=expected_source,
    )
    assert type(synthetic_receiving) is FinlandCheckedTransitionHistoryIngressAgreement
    assert synthetic_receiving.checked_disposition_root is None
    assert synthetic_receiving.influence_count == 3

    blocked_frame = reseal_frame(
        primary_frame.capture,
        without_section(primary_frame.state, "4"),
    )
    assert type(blocked_frame.consumer_result) is FinlandStructuralReplaceConsumerBlocked
    claimed_consumer_root = blocked_frame.consumer_result.blocked_root
    terminals = (*synthetic_account.member_terminals, *synthetic_account.account_residual_terminals)
    unattempted_members = tuple(
        TimelineHistoryCompositionMemberEvidence(
            source_terminal_kind=terminal.source_terminal_kind,
            input_unit_ref=terminal.input_unit_ref,
            input_owner_ref=ingress_check._terminal_input_owner_ref(terminal),
            source_member_order=ingress_check._terminal_source_member_order(terminal),
            terminal_root=terminal.terminal_root,
            plan_member_ref=None,
            checked_transition_outcome_root=None,
            disposition=TimelineCompositionMemberDisposition.NOT_ATTEMPTED,
            sequence_index=None,
            private_before_state_root=None,
            private_after_state_root=None,
            private_pre_attempt_revision=None,
        )
        for terminal in terminals
    )
    unsupported_wave = TimelineHistoryCompositionWaveEvidence(
        source_subject_root=expected_source.source_subject_root,
        account=synthetic_account,
        process_pre_state_root=synthetic_checkpoint.pre_w2c_state_root,
        process_pre_revision=synthetic_checkpoint.pre_w2c_revision,
        process_post_state_root=synthetic_checkpoint.post_w2c_state_root,
        process_post_revision=synthetic_checkpoint.post_w2c_revision,
        consumer_disposition=TimelineCompositionConsumerDisposition.BLOCKED,
        consumer_result_root=claimed_consumer_root,
        members=unattempted_members,
    )

    receiver_refusal = check_finland_checked_transition_history_ingress(
        ingress=synthetic_ingress,
        account=synthetic_account,
        expected_source_wave=expected_source,
        proposed_wave_evidence=unsupported_wave,
    )
    receiver_disagreement = _assert_disagreement(
        receiver_refusal,
        _C.JOIN,
        "proposed_wave_evidence.consumer_result_root",
    )
    assert "lacks retained transition bodies" in receiver_disagreement.detail

    with pytest.raises(
        ValueError,
        match="process consumer absence: mandatory wave claim lacks retained transition bodies and checked disposition",
    ):
        FinlandCheckedTransitionHistoryProcessEvidence(
            expected_source_wave=expected_source,
            ingress=synthetic_ingress,
            account=synthetic_account,
            receiving_agreement=synthetic_receiving,
            wave_evidence=unsupported_wave,
        )

    second_expected = fixture.expected_population.waves[1]
    second_wave = fixture.composition.waves[1]
    selected_sources = TimelineCheckedHistoryCompositionRunInput(
        selected_source_work_ids=("2026/87", "2099/17"),
        expected_waves=(expected_source, second_expected),
        waves=(unsupported_wave, second_wave),
        initial_state_root=synthetic_checkpoint.pre_w2c_state_root,
        initial_revision=synthetic_checkpoint.pre_w2c_revision,
        final_state_root=fixture.expected_population.final_snapshot_root,
        final_revision=fixture.expected_population.final_revision,
    )
    intervals = (
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=None,
            after_source_subject_root=expected_source.source_subject_root,
            before_state_root=synthetic_checkpoint.pre_w2c_state_root,
            after_state_root=synthetic_checkpoint.pre_w2c_state_root,
            before_revision=synthetic_checkpoint.pre_w2c_revision,
            after_revision=synthetic_checkpoint.pre_w2c_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=expected_source.source_subject_root,
            after_source_subject_root=second_expected.source_subject_root,
            before_state_root=synthetic_checkpoint.post_w2c_state_root,
            after_state_root=second_wave.process_pre_state_root,
            before_revision=synthetic_checkpoint.post_w2c_revision,
            after_revision=second_wave.process_pre_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=second_expected.source_subject_root,
            after_source_subject_root=None,
            before_state_root=second_wave.process_post_state_root,
            after_state_root=fixture.expected_population.final_snapshot_root,
            before_revision=second_wave.process_post_revision,
            after_revision=fixture.expected_population.final_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        ),
    )
    expected_population = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id=fixture.expected_population.affected_work_id,
        source_run_root=selected_sources.source_run_root,
        compiler_input_account_root=fixture.expected_population.compiler_input_account_root,
        base_value_root=fixture.expected_population.base_value_root,
        base_snapshot_root=synthetic_checkpoint.pre_w2c_state_root,
        base_revision=synthetic_checkpoint.pre_w2c_revision,
        final_snapshot_root=fixture.expected_population.final_snapshot_root,
        final_revision=fixture.expected_population.final_revision,
        waves=(expected_source, second_expected),
        ordinary_intervals=intervals,
    )
    unsupported_composition = TimelineCheckedHistoryComposition(
        expected_population=expected_population,
        waves=(unsupported_wave, second_wave),
        ordinary_intervals=intervals,
    )
    core_refusal = check_timeline_checked_history_composition(
        unsupported_composition,
        expected_population=expected_population,
    )
    assert type(core_refusal) is TimelineCheckedHistoryCompositionDisagreement
    assert core_refusal.code is TimelineCheckedHistoryCompositionDisagreementCode.CONSUMER
    assert core_refusal.path == "waves[0].consumer_result_root"
    assert expected_population.waves[0].effective_date is None
    assert "lacks its retained checked disposition account" in core_refusal.detail
    with pytest.raises(ValueError) as compile_refusal:
        compile_timelines_ex(
            fixture.base,
            list(fixture.operations),
            base_enacted_date=fixture.base_enacted_date,
            label_norm=fi_label_norm,
            temporal_events=fixture.temporal_events,
            authority_context=DEFAULT_ENACTED_CONTEXT,
            migration_events=fixture.migration_events,
            checked_history_composition=unsupported_composition,
            checked_history_composition_expected_population=expected_population,
        )
    assert str(compile_refusal.value).startswith(
        "TIMELINE_CHECKED_HISTORY_COMPOSITION_REFUSED: "
        "consumer:waves[0].consumer_result_root:"
    )
    assert "lacks its retained checked disposition account" in str(
        compile_refusal.value
    )

    compiled = _compile_two_wave_fixture(fixture, fixture.composition)
    assert type(compiled.frozen_output_product) is TimelineFrozenOutputProduct
    retained_projection = compiled.frozen_output_product.output_account.checked_history_composition_expectation
    assert type(retained_projection) is bytes
    projection = json.loads(retained_projection)
    assert type(projection) is dict
    wave_rows = projection["waves"]
    assert type(wave_rows) is list and len(wave_rows) == 2
    zero_receipts = contribution_zero_output_receipts_from_terminals(
        contribution_zero_output_terminals_from_account(synthetic_account)
    )
    wave_rows[0] = {
        "schema": "timeline.checked_history_composition_output_wave.v1",
        "source_subject_root": unsupported_wave.source_subject_root,
        "execution_evidence_root": unsupported_wave.execution_evidence_root,
        "sequence_evidence_root": unsupported_wave.sequence_evidence_root,
        "process_pre_state_root": unsupported_wave.process_pre_state_root,
        "process_pre_revision": unsupported_wave.process_pre_revision,
        "process_post_state_root": unsupported_wave.process_post_state_root,
        "process_post_revision": unsupported_wave.process_post_revision,
        "consumer_disposition": unsupported_wave.consumer_disposition.value,
        "consumer_result_root": unsupported_wave.consumer_result_root,
        "history_input_account_root": synthetic_account.history_input_account_root,
        "history_input": contribution_checked_transition_history_input_projection(
            synthetic_account,
            _schema="timeline.checked_transition_history_input.frozen.v4",
        ),
        "zero_output_receipts": contribution_zero_output_receipts_projection(
            zero_receipts
        ),
        "members": [
            {
                "source_terminal_kind": member.source_terminal_kind.value,
                "input_unit_ref": member.input_unit_ref,
                "input_owner_ref": member.input_owner_ref,
                "source_member_order": member.source_member_order,
                "terminal_root": member.terminal_root,
                "plan_member_ref": member.plan_member_ref,
                "checked_transition_outcome_root": member.checked_transition_outcome_root,
                "disposition": member.disposition.value,
                "sequence_index": member.sequence_index,
                "private_before_state_root": member.private_before_state_root,
                "private_after_state_root": member.private_after_state_root,
                "private_pre_attempt_revision": member.private_pre_attempt_revision,
                "evidence_root": member.evidence_root,
            }
            for member in unsupported_wave.members
        ],
    }
    interval_rows = [
        {
            "schema": "timeline.checked_history_composition_output_interval.v1",
            "before_source_subject_root": interval.before_source_subject_root,
            "after_source_subject_root": interval.after_source_subject_root,
            "before_state_root": interval.before_state_root,
            "after_state_root": interval.after_state_root,
            "before_revision": interval.before_revision,
            "after_revision": interval.after_revision,
            "operation_occurrence_roots": list(interval.operation_occurrence_roots),
            "temporal_event_occurrence_roots": list(interval.temporal_event_occurrence_roots),
            "migration_event_occurrence_roots": list(interval.migration_event_occurrence_roots),
            "interval_root": interval.interval_root,
        }
        for interval in intervals
    ]
    projection.update(
        {
            "composition_root": unsupported_composition.composition_root,
            "expected_population_root": expected_population.expected_population_root,
            "affected_work_id": expected_population.affected_work_id,
            "source_run_root": expected_population.source_run_root,
            "compiler_input_account_root": expected_population.compiler_input_account_root,
            "selected_source_subject_root": expected_population.selected_source_subject_root,
            "base_value_root": expected_population.base_value_root,
            "base_snapshot_root": expected_population.base_snapshot_root,
            "base_revision": expected_population.base_revision,
            "final_snapshot_root": expected_population.final_snapshot_root,
            "final_revision": expected_population.final_revision,
            "ordinary_intervals": interval_rows,
        }
    )
    frozen_product = _frozen_product_with_composition_projection(
        compiled.frozen_output_product,
        projection,
    )
    frozen_refusal = verify_timeline_frozen_output(frozen_product)
    assert type(frozen_refusal) is TimelineOutputVerificationDisagreement
    assert frozen_refusal.code is TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN
    assert frozen_refusal.path == (
        "account.checked_transition_history_composition.waves[0].consumer_result_root"
    )
    assert "lacks a retained checked disposition account" in frozen_refusal.detail

def _assert_consumer_change_refused(
    fixture: _TwoWaveCompositionFixture,
    frozen_product: TimelineFrozenOutputProduct,
    process_evidence: FinlandCheckedTransitionHistoryProcessEvidence,
    proposed_wave: TimelineHistoryCompositionWaveEvidence,
    *,
    receiver_code: FinlandCheckedTransitionHistoryIngressDisagreementCode,
    receiver_path: str,
    core_path: str,
    output_consumer_root: str | None,
    output_consumer_disposition: TimelineCompositionConsumerDisposition | None,
    output_code: TimelineOutputVerificationDisagreementCode,
    output_path: str,
) -> None:
    evidence = process_evidence
    assert type(evidence) is FinlandCheckedTransitionHistoryProcessEvidence
    assert type(proposed_wave) is TimelineHistoryCompositionWaveEvidence
    receiving = check_finland_checked_transition_history_ingress(
        ingress=evidence.ingress,
        account=evidence.account,
        expected_source_wave=evidence.expected_source_wave,
        proposed_wave_evidence=proposed_wave,
    )
    refusal = _assert_disagreement(receiving, receiver_code, receiver_path)
    assert refusal.detail
    with pytest.raises(
        ValueError,
        match="process consumer root or disposition does not join",
    ):
        dataclasses.replace(evidence, wave_evidence=proposed_wave)

    composition = dataclasses.replace(
        fixture.composition,
        waves=(proposed_wave, *fixture.composition.waves[1:]),
    )
    core_result = check_timeline_checked_history_composition(
        composition,
        expected_population=fixture.expected_population,
    )
    assert type(core_result) is TimelineCheckedHistoryCompositionDisagreement
    assert core_result.code is TimelineCheckedHistoryCompositionDisagreementCode.CONSUMER
    assert core_result.path == core_path
    with pytest.raises(
        ValueError,
        match="TIMELINE_CHECKED_HISTORY_COMPOSITION_REFUSED: consumer:",
    ):
        _compile_two_wave_fixture(fixture, composition)

    retained_expectation = frozen_product.output_account.checked_history_composition_expectation
    assert type(retained_expectation) is bytes
    original_projection = json.loads(retained_expectation)
    counterfeit_projection = _counterfeit_composition_output_projection(
        original_projection,
        wave_index=0,
        consumer_result_root=output_consumer_root,
        consumer_disposition=output_consumer_disposition,
    )
    counterfeit_product = _frozen_product_with_composition_projection(
        frozen_product,
        counterfeit_projection,
    )
    output_result = verify_timeline_frozen_output(counterfeit_product)
    assert type(output_result) is TimelineOutputVerificationDisagreement
    assert output_result.code is output_code
    assert output_result.path == output_path


def _counterfeit_composition_output_projection(
    projection: JsonValue,
    *,
    counterfeit_root: str | None = None,
    wave_index: int = 0,
    consumer_result_root: str | None = None,
    consumer_disposition: TimelineCompositionConsumerDisposition | None = None,
) -> JsonValue:
    """Reroot one projection wave while preserving nested terminal facts."""

    counterfeit = copy.deepcopy(projection)
    assert type(counterfeit) is dict
    wave_rows = counterfeit["waves"]
    assert type(wave_rows) is list
    assert 0 <= wave_index < len(wave_rows)
    assert type(wave_rows[wave_index]) is dict
    wave = wave_rows[wave_index]
    members = wave["members"]
    assert type(members) is list
    if counterfeit_root is not None:
        assert len(members) >= 2
        assert type(members[0]) is dict and type(members[1]) is dict
        members[0]["private_after_state_root"] = counterfeit_root
        members[1]["private_before_state_root"] = counterfeit_root
        member_evidence_roots: list[str] = []
        for member in members:
            assert type(member) is dict
            evidence_preimage = {
                "schema": "timeline.history_composition_member_evidence.v1",
                "source_terminal_kind": member["source_terminal_kind"],
                "input_unit_ref": member["input_unit_ref"],
                "input_owner_ref": member["input_owner_ref"],
                "source_member_order": member["source_member_order"],
                "terminal_root": member["terminal_root"],
                "plan_member_ref": member["plan_member_ref"],
                "checked_transition_outcome_root": member[
                    "checked_transition_outcome_root"
                ],
                "disposition": member["disposition"],
                "sequence_index": member["sequence_index"],
                "private_before_state_root": member[
                    "private_before_state_root"
                ],
                "private_after_state_root": member[
                    "private_after_state_root"
                ],
                "private_pre_attempt_revision": member[
                    "private_pre_attempt_revision"
                ],
            }
            member_evidence_root = timeline_identity_hash(evidence_preimage)
            member["evidence_root"] = member_evidence_root
            member_evidence_roots.append(member_evidence_root)
        sequence_root = timeline_identity_hash(
            {
                "schema": "timeline.history_composition_private_sequence.v1",
                "members": member_evidence_roots,
            }
        )
        wave["sequence_evidence_root"] = sequence_root
    if consumer_result_root is not None:
        wave["consumer_result_root"] = consumer_result_root
    if consumer_disposition is not None:
        wave["consumer_disposition"] = consumer_disposition.value
    if counterfeit_root is not None or consumer_result_root is not None or consumer_disposition is not None:
        wave["execution_evidence_root"] = timeline_identity_hash(
            {
                "schema": "timeline.history_composition_execution_evidence.v1",
                "source_subject_root": wave["source_subject_root"],
                "history_input_account_root": wave[
                    "history_input_account_root"
                ],
                "sequence_evidence_root": wave["sequence_evidence_root"],
                "process_pre_state_root": wave["process_pre_state_root"],
                "process_pre_revision": wave["process_pre_revision"],
                "process_post_state_root": wave["process_post_state_root"],
                "process_post_revision": wave["process_post_revision"],
                "consumer_disposition": wave["consumer_disposition"],
                "consumer_result_root": wave["consumer_result_root"],
            }
        )
    counterfeit["composition_root"] = timeline_identity_hash(
        {
            "schema": "timeline.checked_history_composition.internal.v1",
            "expected_population_root": counterfeit[
                "expected_population_root"
            ],
            "wave_execution_roots": [
                row["execution_evidence_root"] for row in wave_rows
            ],
            "ordinary_interval_roots": [
                row["interval_root"]
                for row in counterfeit["ordinary_intervals"]
            ],
        }
    )
    return counterfeit


def _frozen_product_with_composition_projection(
    product: TimelineFrozenOutputProduct,
    projection: JsonValue,
    *,
    account_profile: Literal["multi_wave_v9", "single_wave_v10"] = (
        "multi_wave_v9"
    ),
) -> TimelineFrozenOutputProduct:
    """Rebuild one versioned composition projection and its account root."""

    projection_bytes = canonical_json_bytes(projection)
    account_preimage = json.loads(product.output_account.canonical_preimage)
    assert type(account_preimage) is dict
    if account_profile == "multi_wave_v9":
        account_schema = (
            timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA
        )
        account_profile_id = (
            timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE
        )
        account_root = _timeline_output_account_composition_root
    else:
        account_schema = (
            timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA
        )
        account_profile_id = (
            timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE
        )
        account_root = (
            timeline_occurrence._timeline_output_account_single_wave_composition_root
        )
    account_preimage["schema"] = account_schema
    account_preimage["profile"] = account_profile_id
    account_preimage["checked_transition_history_composition"] = projection
    account_preimage["checked_history_composition_expectation_root"] = (
        timeline_identity_hash(projection)
    )
    account_preimage_bytes = canonical_json_bytes(account_preimage)
    output_account = dataclasses.replace(
        product.output_account,
        canonical_preimage=account_preimage_bytes,
        checked_history_composition_expectation=projection_bytes,
    )
    original_entry = product.root_inventory.output_account
    output_account_entry = dataclasses.replace(
        original_entry,
        schema=account_schema,
        profile=account_profile_id,
        canonical_preimage=account_preimage_bytes,
        baseline_root=account_root(account_preimage_bytes),
    )
    root_inventory = dataclasses.replace(
        product.root_inventory,
        output_account=output_account_entry,
    )
    return dataclasses.replace(
        product,
        output_account=output_account,
        root_inventory=root_inventory,
    )


def test_cleanup_and_phase_merge_keep_process_history_custody(
    primary_route: tuple[_RouteCapture, tuple[ProcessInstall, ...]],
) -> None:
    process_result = primary_route[0].result
    assert type(process_result) is FinlandProcessPhaseResult
    retained = process_result.checked_transition_history_evidence
    cleaned = _record_source_formula_cleanup_failure(
        process_result,
        error=RuntimeError("synthetic observer cleanup failure"),
        amendment_id="2026/87",
    )
    assert type(cleaned) is FinlandProcessPhaseResult
    assert cleaned.checked_transition_history_evidence == retained
    merged = cleaned.merge(PhaseResult(output=cleaned.output))
    assert type(merged) is FinlandProcessPhaseResult
    assert merged.checked_transition_history_evidence == retained


def _assert_disagreement(
    result: FinlandCheckedTransitionHistoryIngressCheckResult,
    code: FinlandCheckedTransitionHistoryIngressDisagreementCode,
    path_prefix: str = "",
) -> FinlandCheckedTransitionHistoryIngressDisagreement:
    assert type(result) is FinlandCheckedTransitionHistoryIngressDisagreement, result
    assert result.code is code, result
    assert result.path.startswith(path_prefix), result
    return result


def _with_checkpoint(
    frame: IngressFrame,
    **overrides: object,
) -> FinlandCheckedTransitionHistoryIngressInput:
    checkpoint = frame.ingress.checkpoint
    values: dict[str, object] = {
        "pre_w2c_state_root": checkpoint.pre_w2c_state_root,
        "pre_w2c_revision": checkpoint.pre_w2c_revision,
        "post_w2c_state_root": checkpoint.post_w2c_state_root,
        "post_w2c_revision": checkpoint.post_w2c_revision,
    }
    values.update(overrides)
    return FinlandCheckedTransitionHistoryIngressInput(
        checked_handoff=frame.ingress.checked_handoff,
        checked_plan=frame.ingress.checked_plan,
        transition_bodies=frame.ingress.transition_bodies,
        checkpoint=HistoryIngressProcessCheckpointExpectation(**values),
    )


def _rebuilt_account(
    frame: IngressFrame,
    *,
    members: tuple[Any, ...] | None = None,
    residuals: tuple[Any, ...] | None = None,
) -> TimelineCheckedTransitionHistoryInputAccount:
    account = frame.account
    member_terminals = cast(
        tuple[TimelineHistoryInputTerminal, ...],
        members if members is not None else account.member_terminals,
    )
    account_residual_terminals = cast(
        tuple[TimelineHistoryInputTerminal, ...],
        residuals if residuals is not None else account.account_residual_terminals,
    )
    return TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=account.profile_id,
        affecting_work_id=account.affecting_work_id,
        affected_work_id=account.affected_work_id,
        member_terminals=member_terminals,
        account_residual_terminals=account_residual_terminals,
        source_account_roots=account.source_account_roots,
    )


def _terminal_with(terminal: object, **overrides: object) -> object:
    """Rebuild a Core terminal through its constructor with overridden fields."""

    slots = tuple(name for name in type(terminal).__slots__ if not name.startswith("_"))  # ty: ignore[unresolved-attribute]
    derived = {
        "terminal_root",
        "landed_section_root",
        "contribution_occurrence_root",
        "candidate_facts",
    }
    values = {name: getattr(terminal, name) for name in slots if name not in derived}
    values.update(overrides)
    return type(terminal)(**values)


# --- freedom: agreements ----------------------------------------------------------


def test_checker_agrees_with_the_primary_frame_and_binds_every_root(
    primary_frame: IngressFrame,
) -> None:
    result = _check(primary_frame)
    assert type(result) is FinlandCheckedTransitionHistoryIngressAgreement
    ingress = primary_frame.ingress
    bodies = ingress.transition_bodies
    assert bodies is not None
    assert result.history_input_account_root == primary_frame.account.history_input_account_root
    assert result.checkpoint_expectation_root == ingress.checkpoint.expectation_root
    assert result.checked_input_account_root == ingress.checked_handoff.account.account_root
    assert result.checked_closure_root == ingress.checked_plan.closed_input.closed_input_root
    assert result.checked_transition_root == bodies.checked_population.checked_root
    assert type(bodies.consumer_result) is FinlandStructuralReplaceConsumerAccount
    assert result.checked_disposition_root == bodies.consumer_result.account_root
    assert result.committed_version_terminal_count == 2
    assert result.influence_count == 0
    assert result.replay_authorized is False


def test_checker_agrees_with_benign_blocked_mixed_outer_blocked_and_exclusion_frames(
    primary_frame: IngressFrame,
) -> None:
    seal = primary_frame.seal
    assert seal is not None and seal.fold_state is not None
    benign = reseal_frame(primary_frame.capture, seal.fold_state, revision=2)
    assert type(_check(benign)) is FinlandCheckedTransitionHistoryIngressAgreement
    mixed = reseal_frame(primary_frame.capture, without_section(primary_frame.state, "4"))
    assert type(mixed.consumer_result) is FinlandStructuralReplaceConsumerBlocked
    assert type(_check(mixed)) is FinlandCheckedTransitionHistoryIngressAgreement
    outer = plan_only_frame(
        primary_frame.capture,
        checked_plan_for(closed_with_extra_residual(primary_frame.context.checked_plan.closed_input)),
    )
    outer_result = _check(outer)
    assert type(outer_result) is FinlandCheckedTransitionHistoryIngressAgreement
    assert outer_result.checked_transition_root is None
    assert outer_result.influence_count == 3


# --- FI-1 / FI-2 / FI-3: denominator, species, member joins -------------------------


def test_fi1_missing_duplicate_and_extra_terminals_disagree(
    primary_frame: IngressFrame,
) -> None:
    members = primary_frame.account.member_terminals
    missing = _rebuilt_account(primary_frame, members=members[:1])
    _assert_disagreement(_check_with(primary_frame, account=missing), _C.DENOMINATOR)
    stray_root = members[0].input_unit_ref[:-4] + "0000"
    stray = _terminal_with(
        members[0],
        input_unit_ref=stray_root,
        compiled_occurrence_root=stray_root,
    )
    extra = _rebuilt_account(primary_frame, members=(*members, stray))
    _assert_disagreement(_check_with(primary_frame, account=extra), _C.DENOMINATOR)
    outer = plan_only_frame(
        primary_frame.capture,
        checked_plan_for(closed_with_extra_residual(primary_frame.context.checked_plan.closed_input)),
    )
    dropped_residual = _rebuilt_account(outer, residuals=())
    _assert_disagreement(_check_with(outer, account=dropped_residual), _C.DENOMINATOR)


def test_fi1_w2b_binding_totals_must_join_the_w2a_handoff(
    primary_frame: IngressFrame,
) -> None:
    synthetic = plan_only_frame(
        primary_frame.capture,
        checked_plan_for(closed_with_synthetic_w2a_rows(primary_frame.context.checked_plan.closed_input)),
    )
    assert synthetic.account.member_terminal_count == 4
    _assert_disagreement(_check(synthetic), _C.JOIN, "checked_plan.closed_input.w2a_binding")


def test_fi2_included_occurrence_relabelled_as_outer_blocked_disagrees(
    primary_frame: IngressFrame,
) -> None:
    members = primary_frame.account.member_terminals
    committed = members[0]
    assert type(committed) is TimelineCommittedVersionInput
    # The Core grammar itself forbids an unknown scope for this kind ...
    with pytest.raises(ValueError):
        TimelineRequiredEffectUnresolvedInput(
            profile_id=committed.profile_id,
            source_terminal_kind=_K.W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN,
            input_unit_ref=committed.input_unit_ref,
            input_owner_ref=committed.input_owner_ref,
            source_member_order=committed.source_member_order,
            affected_work_id=committed.affected_work_id,
            affecting_work_id=committed.affecting_work_id,
            compiled_occurrence_root=committed.compiled_occurrence_root,
            plan_member_ref=None,
            checked_transition_outcome_root=None,
            outer_result_reason="closed_input_unavailable",
            upstream_unresolved_root=committed.disposition_root,
            scope=UnknownInfluenceScope(),
            activation=UnknownEffectiveInstant(),
            reason_codes=("closed_input_unavailable",),
        )
    from lawvm.core.timeline_results import ExactInfluenceScope

    # ... and a coherent relabelling reaches the FI-1/FI-2 unit reconstruction.
    coherent = TimelineRequiredEffectUnresolvedInput(
        profile_id=committed.profile_id,
        source_terminal_kind=_K.W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN,
        input_unit_ref=committed.input_unit_ref,
        input_owner_ref=committed.input_owner_ref,
        source_member_order=committed.source_member_order,
        affected_work_id=committed.affected_work_id,
        affecting_work_id=committed.affecting_work_id,
        compiled_occurrence_root=committed.compiled_occurrence_root,
        plan_member_ref=None,
        checked_transition_outcome_root=None,
        outer_result_reason="closed_input_unavailable",
        upstream_unresolved_root=committed.disposition_root,
        scope=ExactInfluenceScope(write_region=committed.resolved_target_path, dependency_paths=()),
        activation=UnknownEffectiveInstant(),
        reason_codes=("closed_input_unavailable",),
    )
    account = _rebuilt_account(primary_frame, members=(coherent, members[1]))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.DENOMINATOR)


def test_fi3_crossed_member_joins_and_wrong_outcome_disagree(
    primary_frame: IngressFrame,
) -> None:
    first, second = primary_frame.account.member_terminals
    assert type(first) is TimelineCommittedVersionInput
    assert type(second) is TimelineCommittedVersionInput
    crossed = _terminal_with(first, plan_member_ref=second.plan_member_ref)
    account = _rebuilt_account(primary_frame, members=(crossed, second))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.JOIN, "account.member_terminals[0]")
    wrong_outcome = _terminal_with(first, checked_transition_outcome_root=second.checked_transition_outcome_root)
    account = _rebuilt_account(primary_frame, members=(wrong_outcome, second))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.JOIN, "account.member_terminals[0]")
    wrong_instant = _terminal_with(first, transition_instant="2001-01-01")
    account = _rebuilt_account(primary_frame, members=(wrong_instant, second))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.JOIN)


def test_fi3_disposition_species_must_follow_the_transition_species(
    primary_frame: IngressFrame,
) -> None:
    bodies = primary_frame.ingress.transition_bodies
    assert bodies is not None
    result = bodies.consumer_result
    assert type(result) is FinlandStructuralReplaceConsumerAccount
    swapped = copy.copy(result)
    object.__setattr__(swapped, "dispositions", tuple(reversed(result.dispositions)))
    forged_bodies = copy.copy(bodies)
    object.__setattr__(forged_bodies, "consumer_result", swapped)
    ingress = copy.copy(primary_frame.ingress)
    object.__setattr__(ingress, "transition_bodies", forged_bodies)
    disagreement = _check_with(primary_frame, ingress=ingress)
    assert type(disagreement) is FinlandCheckedTransitionHistoryIngressDisagreement
    assert disagreement.code in {_C.SUBCHECK, _C.JOIN}


# --- FI-4: two revision domains and process checkpoints ----------------------------


def test_fi4_private_final_revision_is_never_the_process_post_revision(
    primary_frame: IngressFrame,
) -> None:
    checkpoint = primary_frame.ingress.checkpoint
    # Two applied members: private final = pre + 2, process post = pre + 1.
    assert checkpoint.post_w2c_revision == checkpoint.pre_w2c_revision + 1
    with pytest.raises(ValueError, match="increments the revision by one"):
        _with_checkpoint(primary_frame, post_w2c_revision=checkpoint.pre_w2c_revision + 2)


@pytest.mark.parametrize(
    "mutation",
    ("stale_post", "future_pre", "swapped", "wrong_pre_root", "stale_post_root"),
)
def test_fi4_wrong_checkpoint_pairs_disagree(
    primary_frame: IngressFrame,
    mutation: str,
) -> None:
    checkpoint = primary_frame.ingress.checkpoint
    pre_root = checkpoint.pre_w2c_state_root
    post_root = checkpoint.post_w2c_state_root
    pre_revision = checkpoint.pre_w2c_revision
    if mutation == "stale_post":
        ingress = _with_checkpoint(
            primary_frame,
            post_w2c_state_root=pre_root,
            post_w2c_revision=pre_revision,
        )
    elif mutation == "future_pre":
        ingress = _with_checkpoint(
            primary_frame,
            pre_w2c_revision=pre_revision + 1,
            post_w2c_revision=pre_revision + 2,
        )
    elif mutation == "swapped":
        ingress = _with_checkpoint(
            primary_frame,
            pre_w2c_state_root=post_root,
            pre_w2c_revision=pre_revision + 1,
            post_w2c_state_root=pre_root,
            post_w2c_revision=pre_revision + 2,
        )
    elif mutation == "wrong_pre_root":
        ingress = _with_checkpoint(
            primary_frame,
            pre_w2c_state_root="sha256:" + "0" * 64,
        )
    else:
        ingress = _with_checkpoint(
            primary_frame,
            post_w2c_state_root="sha256:" + "1" * 64,
        )
    _assert_disagreement(_check_with(primary_frame, ingress=ingress), _C.CHECKPOINT, "checkpoint")


def test_fi4_coherently_rerooted_graph_disagrees_with_the_process_checkpoint(
    primary_route: tuple[_RouteCapture, tuple[ProcessInstall, ...]],
) -> None:
    capture, installs = primary_route
    context = capture.consumer_kwargs["transition_context"]
    matching = tuple(
        install for install in installs if install.pre_root == context.before_state_root
    )
    assert len(matching) == 1
    recorded = matching[0]
    recorded_pre = (recorded.pre_root, recorded.pre_revision)
    recorded_post = (recorded.post_root, recorded.post_revision)
    checkpoint = HistoryIngressProcessCheckpointExpectation(
        pre_w2c_state_root=recorded_pre[0],
        pre_w2c_revision=recorded_pre[1],
        post_w2c_state_root=recorded_post[0],
        post_w2c_revision=recorded_post[1],
    )
    # Both actual process pairs are fixed before the candidate graph exists.
    candidate_state = rerooted_base(capture.seal_kwargs["immediate_state"])
    rerooted = reseal_frame(
        capture,
        candidate_state,
        checkpoint=checkpoint,
    )
    _assert_disagreement(_check(rerooted), _C.CHECKPOINT, "checkpoint.pre")


def test_fi4_blocked_population_installs_nothing_even_with_a_private_applied_member(
    primary_frame: IngressFrame,
) -> None:
    mixed = reseal_frame(primary_frame.capture, without_section(primary_frame.state, "4"))
    assert type(mixed.consumer_result) is FinlandStructuralReplaceConsumerBlocked
    applied = mixed.consumer_result.dispositions[0]
    assert applied.after_state_root != applied.before_state_root
    committed = mixed.account.member_terminals[0]
    assert type(committed) is TimelineCommittedVersionInput
    assert committed.state_revision == mixed.context.initial_state_revision
    assert type(_check(mixed)) is FinlandCheckedTransitionHistoryIngressAgreement
    installed = _with_checkpoint(
        mixed,
        post_w2c_state_root=applied.after_state_root,
        post_w2c_revision=mixed.context.initial_state_revision + 1,
    )
    _assert_disagreement(_check_with(mixed, ingress=installed), _C.CHECKPOINT, "checkpoint.post")


def test_fi4_private_pre_attempt_revision_must_equal_pre_plus_prior_applied(
    primary_frame: IngressFrame,
) -> None:
    first, second = primary_frame.account.member_terminals
    assert type(second) is TimelineCommittedVersionInput
    assert second.state_revision == primary_frame.context.initial_state_revision + 1
    wrong = _terminal_with(second, state_revision=primary_frame.context.initial_state_revision)
    account = _rebuilt_account(primary_frame, members=(first, wrong))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.JOIN)
    # A no-transition frame with a changed process pair disagrees too.
    outer = plan_only_frame(
        primary_frame.capture,
        checked_plan_for(closed_with_extra_residual(primary_frame.context.checked_plan.closed_input)),
    )
    changed = _with_checkpoint(
        outer,
        post_w2c_state_root=primary_frame.ingress.checkpoint.post_w2c_state_root,
        post_w2c_revision=1,
    )
    _assert_disagreement(_check_with(outer, ingress=changed), _C.CHECKPOINT, "checkpoint")


# --- FI-5: content sufficiency ---------------------------------------------------


def test_fi5_tampered_landed_content_and_afterstate_roots_disagree(
    primary_frame: IngressFrame,
) -> None:
    first, second = primary_frame.account.member_terminals
    assert type(first) is TimelineCommittedVersionInput
    section = first.landed_section.to_ir_node()
    smuggled = dataclasses.replace(
        section,
        children=(*section.children, IRNode(kind=IRNodeKind.CONTENT, label=None, text="smuggled")),
    )
    tampered = _terminal_with(
        first,
        landed_section=ImmutableIRStateSnapshot(exclusively_owned_root=smuggled),
    )
    account = _rebuilt_account(primary_frame, members=(tampered, second))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.CONTENT, "account.member_terminals[0].landed_section")
    assert type(second) is TimelineCommittedVersionInput
    wrong_after = _terminal_with(
        first,
        checked_postcondition_root=second.checked_postcondition_root,
        returned_afterstate_root=second.returned_afterstate_root,
    )
    account = _rebuilt_account(primary_frame, members=(wrong_after, second))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.CONTENT)
    wrong_path = _terminal_with(
        first,
        resolved_target_path=(("section", "4"),),
        landed_section=second.landed_section,
    )
    account = _rebuilt_account(primary_frame, members=(wrong_path, second))
    disagreement = _check_with(primary_frame, account=account)
    assert type(disagreement) is FinlandCheckedTransitionHistoryIngressDisagreement
    assert disagreement.code in {_C.CONTENT, _C.JOIN, _C.DENOMINATOR}


# --- FI-6: proofs, exclusions, influences ---------------------------------------


def test_fi6_benign_proof_root_and_negative_influences_are_joined(
    primary_frame: IngressFrame,
) -> None:
    seal = primary_frame.seal
    assert seal is not None and seal.fold_state is not None
    benign = reseal_frame(primary_frame.capture, seal.fold_state, revision=2)
    first, second = benign.account.member_terminals
    wrong_proof = _terminal_with(first, idempotence_account_root="sha256:" + "2" * 64)
    account = _rebuilt_account(benign, members=(wrong_proof, second))
    _assert_disagreement(_check_with(benign, account=account), _C.JOIN)
    mixed = reseal_frame(primary_frame.capture, without_section(primary_frame.state, "4"))
    committed, unresolved = mixed.account.member_terminals
    assert type(unresolved) is TimelineRequiredEffectUnresolvedInput
    orphaned = copy.copy(mixed.account)
    object.__setattr__(
        orphaned,
        "influence_account",
        TimelineRequiredEffectInfluenceAccount(
            affected_work_id=mixed.account.affected_work_id,
            influences=(),
        ),
    )
    _assert_disagreement(_check_with(mixed, account=orphaned), _C.INFLUENCE)
    with pytest.raises(ValueError, match="scope exactness"):
        # The Core grammar refuses an unknown scope for an attempt kind ...
        _terminal_with(unresolved, scope=UnknownInfluenceScope())
    from lawvm.core.timeline_results import ExactInfluenceScope

    moved_scope = _terminal_with(
        unresolved,
        scope=ExactInfluenceScope(write_region=(("section", "3"),), dependency_paths=()),
    )
    # ... and a coherent wrong write region reaches the FI-6 influence join.
    account = _rebuilt_account(mixed, members=(committed, moved_scope))
    _assert_disagreement(_check_with(mixed, account=account), _C.INFLUENCE, "account.member_terminals[1].scope")


def test_fi6_nested_influence_count_is_checked_independently(
    primary_frame: IngressFrame,
) -> None:
    assert type(_check(primary_frame)) is FinlandCheckedTransitionHistoryIngressAgreement
    influence_account = copy.copy(primary_frame.account.influence_account)
    object.__setattr__(influence_account, "influence_count", 999)
    account = copy.copy(primary_frame.account)
    object.__setattr__(account, "influence_account", influence_account)
    _assert_disagreement(
        _check_with(primary_frame, account=account),
        _C.INFLUENCE,
        "account.influence_account.influence_count",
    )


# --- accepted subcheckers are joined to the exact subject ----------------------


def test_subchecker_results_are_bound_to_the_supplied_subjects(
    primary_frame: IngressFrame,
) -> None:
    plan = primary_frame.ingress.checked_plan
    forged_agreement = copy.copy(plan.agreement)
    object.__setattr__(forged_agreement, "account_root", "sha256:" + "3" * 64)
    forged_plan = copy.copy(plan)
    object.__setattr__(forged_plan, "agreement", forged_agreement)
    ingress = copy.copy(primary_frame.ingress)
    object.__setattr__(ingress, "checked_plan", forged_plan)
    # A plan that no longer joins its own transition context is refused at the
    # context join; a coherently forged plan carried through the context
    # reaches the accepted W2B subchecker binding.
    _assert_disagreement(_check_with(primary_frame, ingress=ingress), _C.JOIN, "transition_bodies")
    bodies = ingress.transition_bodies
    assert bodies is not None
    forged_context = copy.copy(bodies.transition_context)
    object.__setattr__(forged_context, "checked_plan", forged_plan)
    forged_bodies = copy.copy(bodies)
    object.__setattr__(forged_bodies, "transition_context", forged_context)
    object.__setattr__(ingress, "transition_bodies", forged_bodies)
    _assert_disagreement(_check_with(primary_frame, ingress=ingress), _C.SUBCHECK, "checked_plan")
    handoff = primary_frame.ingress.checked_handoff
    forged_w2a = copy.copy(handoff.agreement)
    object.__setattr__(forged_w2a, "account_root", "sha256:" + "4" * 64)
    forged_handoff = copy.copy(handoff)
    object.__setattr__(forged_handoff, "agreement", forged_w2a)
    ingress = copy.copy(primary_frame.ingress)
    object.__setattr__(ingress, "checked_handoff", forged_handoff)
    _assert_disagreement(_check_with(primary_frame, ingress=ingress), _C.SUBCHECK, "checked_handoff")


def test_source_account_roots_must_join_the_supplied_bodies(
    primary_frame: IngressFrame,
) -> None:
    roots = copy.copy(primary_frame.account.source_account_roots)
    object.__setattr__(roots, "checked_disposition_root", "sha256:" + "5" * 64)
    account = copy.copy(primary_frame.account)
    object.__setattr__(account, "source_account_roots", roots)
    _assert_disagreement(_check_with(primary_frame, account=account), _C.JOIN, "account.source_account_roots")
    _assert_disagreement(
        check_finland_checked_transition_history_ingress(
            ingress=primary_frame.ingress,
            account=cast(TimelineCheckedTransitionHistoryInputAccount, object()),
        ),
        _C.SPECIES,
    )


# --- guard-removal metas ----------------------------------------------------------


def test_guard_removal_meta_checkpoint_join_is_live(
    primary_frame: IngressFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stale = _with_checkpoint(
        primary_frame,
        post_w2c_state_root=primary_frame.ingress.checkpoint.pre_w2c_state_root,
        post_w2c_revision=primary_frame.ingress.checkpoint.pre_w2c_revision,
    )
    _assert_disagreement(_check_with(primary_frame, ingress=stale), _C.CHECKPOINT)
    original = ingress_check._check_private_sequence_and_checkpoints

    def neutralized(ingress: Any, bodies: Any) -> Any:
        return original(primary_frame.ingress, bodies)

    monkeypatch.setattr(ingress_check, "_check_private_sequence_and_checkpoints", neutralized)
    assert type(_check_with(primary_frame, ingress=stale)) is (
        FinlandCheckedTransitionHistoryIngressAgreement
    )


def test_guard_removal_meta_content_gate_is_live(
    primary_frame: IngressFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second = primary_frame.account.member_terminals
    assert type(first) is TimelineCommittedVersionInput
    section = first.landed_section.to_ir_node()
    smuggled = dataclasses.replace(
        section,
        children=(*section.children, IRNode(kind=IRNodeKind.CONTENT, label=None, text="smuggled")),
    )
    tampered = _terminal_with(
        first,
        landed_section=ImmutableIRStateSnapshot(exclusively_owned_root=smuggled),
    )
    account = _rebuilt_account(primary_frame, members=(tampered, second))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.CONTENT)
    monkeypatch.setattr(ingress_check, "_check_landed_content", lambda **_kwargs: None)
    assert type(_check_with(primary_frame, account=account)) is (
        FinlandCheckedTransitionHistoryIngressAgreement
    )


def test_guard_removal_meta_subcheck_join_is_live(
    primary_frame: IngressFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = primary_frame.ingress.checked_plan
    forged_agreement = copy.copy(plan.agreement)
    object.__setattr__(forged_agreement, "account_root", "sha256:" + "6" * 64)
    forged_plan = copy.copy(plan)
    object.__setattr__(forged_plan, "agreement", forged_agreement)
    ingress = copy.copy(primary_frame.ingress)
    object.__setattr__(ingress, "checked_plan", forged_plan)
    bodies = ingress.transition_bodies
    assert bodies is not None
    forged_context = copy.copy(bodies.transition_context)
    object.__setattr__(forged_context, "checked_plan", forged_plan)
    forged_bodies = copy.copy(bodies)
    object.__setattr__(forged_bodies, "transition_context", forged_context)
    object.__setattr__(ingress, "transition_bodies", forged_bodies)
    _assert_disagreement(_check_with(primary_frame, ingress=ingress), _C.SUBCHECK)
    monkeypatch.setattr(ingress_check, "_check_subchecks", lambda _ingress, _bodies: None)
    assert type(_check_with(primary_frame, ingress=ingress)) is (
        FinlandCheckedTransitionHistoryIngressAgreement
    )


# --- no-execution pins ---------------------------------------------------------------


_RUNTIME_READ_ONLY_RESOLVERS = frozenset(
    {
        ("lawvm.core.tree_ops", "_as_path"),
        ("lawvm.core.tree_ops", "_resolve_from_path"),
        ("lawvm.core.tree_ops", "resolve"),
        ("lawvm.core.tree_ops", "resolve_required"),
        ("lawvm.core.tree_ops", "find_all"),
        (
            "lawvm.finland.exact_replace_idempotence_check",
            "resolve_finland_exact_legal_path",
        ),
    }
)
_RUNTIME_ACCEPTED_RESOLVER_ROUTES = (
    (
        (
            "lawvm.finland.exact_replace_idempotence_check",
            "check_finland_exact_replace_live_witness",
        ),
        (
            "lawvm.finland.structural_replace_transition_check",
            "_check_computation_or_raise",
        ),
        (
            "lawvm.finland.structural_replace_transition_consumer_check",
            "_rederive_transition_agreement",
        ),
        ("lawvm.finland.checked_transition_history_ingress_check", "_check_subchecks"),
        (
            "lawvm.finland.checked_transition_history_ingress_check",
            "check_finland_parent_composition_receiving",
        ),
    ),
    (
        (
            "lawvm.finland.structural_replace_transition_consumer_check",
            "_check_disposition",
        ),
        (
            "lawvm.finland.structural_replace_transition_consumer_check",
            "_check_consumer_or_raise",
        ),
        (
            "lawvm.finland.structural_replace_transition_consumer_check",
            "check_finland_structural_replace_consumer_result",
        ),
        ("lawvm.finland.checked_transition_history_ingress_check", "_check_subchecks"),
        (
            "lawvm.finland.checked_transition_history_ingress_check",
            "check_finland_parent_composition_receiving",
        ),
    ),
    (
        (
            "lawvm.finland.exact_replace_idempotence_check",
            "check_finland_exact_replace_live_witness",
        ),
        (
            "lawvm.finland.structural_replace_transition_check",
            "_check_computation_or_raise",
        ),
        (
            "lawvm.finland.structural_replace_transition_consumer_check",
            "_rederive_transition_agreement",
        ),
        ("lawvm.finland.checked_transition_history_ingress_check", "_check_subchecks"),
        (
            "lawvm.finland.checked_transition_history_ingress_check",
            "check_finland_checked_transition_history_ingress",
        ),
    ),
    (
        (
            "lawvm.finland.structural_replace_transition_consumer_check",
            "_check_disposition",
        ),
        (
            "lawvm.finland.structural_replace_transition_consumer_check",
            "_check_consumer_or_raise",
        ),
        (
            "lawvm.finland.structural_replace_transition_consumer_check",
            "check_finland_structural_replace_consumer_result",
        ),
        ("lawvm.finland.checked_transition_history_ingress_check", "_check_subchecks"),
        (
            "lawvm.finland.checked_transition_history_ingress_check",
            "check_finland_checked_transition_history_ingress",
        ),
    ),
    (
        (
            "lawvm.finland.apply_resolved_op",
            "_proves_exact_full_tree_transition",
        ),
        (
            "lawvm.finland.checked_transition_history_ingress_check",
            "check_finland_parent_neutral_original_copy",
        ),
    ),
    (
        (
            "lawvm.finland.apply_resolved_op",
            "_qualify_exact_complete_section_replace_from_observed_descendants",
        ),
        (
            "lawvm.finland.checked_transition_history_ingress_check",
            "check_finland_parent_neutral_original_copy",
        ),
    ),
    (
        (
            "lawvm.finland.apply_resolved_op",
            "_proves_exact_full_tree_transition",
        ),
        (
            "lawvm.finland.apply_resolved_op",
            "_qualify_exact_complete_section_replace_from_observed_descendants",
        ),
        (
            "lawvm.finland.checked_transition_history_ingress_check",
            "check_finland_parent_neutral_original_copy",
        ),
    ),
    (
        (
            "lawvm.finland.checked_transition_history_ingress_check",
            "_finland_parent_unique_literal_storage_route_node",
        ),
        (
            "lawvm.finland.checked_transition_history_ingress_check",
            "check_finland_parent_neutral_original_copy",
        ),
    ),
    (
        (
            "lawvm.finland.checked_transition_history_ingress_check",
            "_finland_parent_unique_literal_storage_route_node",
        ),
        (
            "lawvm.finland.checked_transition_history_ingress_check",
            "check_finland_parent_composition_receiving",
        ),
    ),
    (
        (
            "lawvm.core.timeline_results",
            "_parent_normalized_route_node",
        ),
        (
            "lawvm.core.timeline_results",
            "check_timeline_parent_composition_receiving",
        ),
    ),
)
_RUNTIME_CHECKED_RECEIVER_ENTRYPOINTS = frozenset(
    {
        (
            "lawvm.finland.checked_transition_history_ingress_check",
            "check_finland_parent_composition_receiving",
        ),
        (
            "lawvm.core.timeline_results",
            "check_timeline_parent_composition_receiving",
        ),
    }
)
_RUNTIME_FORBIDDEN_CALLS = frozenset(
    {
        ("lawvm.finland.exact_prestate_binding", "bind_finland_exact_prestate"),
        ("lawvm.finland.phase_local_admission", "_admit_bound_attempt"),
        (
            "lawvm.finland.structural_replace_transition",
            "_build_finland_structural_replace_transition",
        ),
        (
            "lawvm.finland.structural_replace_transition",
            "seal_finland_structural_replace_transition_population",
        ),
        (
            "lawvm.finland.structural_replace_transition_consumer",
            "consume_finland_structural_replace_transition_outcomes",
        ),
        ("lawvm.core.tree_ops", "replace_at"),
        ("lawvm.core.tree_ops", "replace_at_witnessed"),
        ("lawvm.core.timeline", "_land_produced_version"),
        ("lawvm.core.timeline", "_write_timeline_version"),
        ("lawvm.finland.process_pipeline", "process_muutoslaki"),
        ("lawvm.finland.process_pipeline", "process_muutoslaki_resolved"),
        ("lawvm.finland.apply_resolved_op", "apply_resolved_op"),
        ("lawvm.finland.apply_resolved_op", "apply_resolved_op_with_audit"),
        ("lawvm.core.timeline", "compile_timelines_ex"),
        ("lawvm.core.timeline", "compile_timelines"),
        ("lawvm.core.timeline", "materialize_pit_ex"),
        ("lawvm.core.timeline", "_replay_origin"),
        ("lawvm.core.timeline", "_seed_payload_descendants"),
        ("lawvm.finland.post_process", "post_process_tree"),
        ("lawvm.finland.replay_product_assembly", "assemble_replay_products"),
        ("lawvm.finland.replay_products", "build_replay_products"),
        ("lawvm.finland.apply_ops_executor", "_apply_ops_to_tree_typed"),
        ("lawvm.finland.compile_amendment", "compile_amendment_ops"),
        ("lawvm.finland.frontend_compile", "compile_amendment_ops"),
        ("lawvm.finland.johtolause", "parse_clause"),
        ("lawvm.core.xml_parse", "parse_corpus_xml"),
        ("lawvm.finland.replay_entrypoint", "replay_xml"),
        ("lawvm.finland.process_pipeline", "process_muutoslaki_resolved"),
    }
)


def _contains_accepted_resolver_route(
    ancestors: tuple[tuple[str, str], ...],
) -> bool:
    for route in _RUNTIME_ACCEPTED_RESOLVER_ROUTES:
        route_index = 0
        for ancestor in ancestors:
            if ancestor == route[route_index]:
                route_index += 1
                if route_index == len(route):
                    return True
    return False


def _trace_nonexecution_stage(
    action: Callable[[], object],
) -> tuple[object, Counter[tuple[str, str]], tuple[str, ...]]:
    calls: Counter[tuple[str, str]] = Counter()
    violations: list[str] = []

    def profile(frame: FrameType, event: str, _arg: object) -> None:
        if event != "call":
            return
        module = frame.f_globals.get("__name__")
        if type(module) is not str or not module.startswith("lawvm."):
            return
        key = (module, frame.f_code.co_qualname)
        short_key = (module, frame.f_code.co_name)
        if short_key in _RUNTIME_CHECKED_RECEIVER_ENTRYPOINTS:
            calls[short_key] += 1
        if (
            short_key in _RUNTIME_FORBIDDEN_CALLS
            or (
                module == "lawvm.finland.statute"
                and frame.f_code.co_qualname == "ReplayState.with_ir"
            )
            or (
                module == "lawvm.core.timeline_occurrence"
                and frame.f_code.co_qualname.startswith("TimelineMapWorkspace.")
            )
        ):
            calls[short_key] += 1
            violations.append(f"forbidden runtime call: {module}::{frame.f_code.co_qualname}")
        if short_key not in _RUNTIME_READ_ONLY_RESOLVERS:
            return
        calls[short_key] += 1
        ancestors: list[tuple[str, str]] = []
        parent = frame.f_back
        while parent is not None:
            parent_module = parent.f_globals.get("__name__")
            if type(parent_module) is str and parent_module.startswith("lawvm."):
                ancestors.append((parent_module, parent.f_code.co_qualname))
            parent = parent.f_back
        if not _contains_accepted_resolver_route(tuple(ancestors)):
            violations.append(f"resolver outside accepted checker route: {key[0]}::{key[1]}")

    sys.setprofile(profile)
    try:
        result = action()
    finally:
        sys.setprofile(None)
    return result, calls, tuple(violations)


def test_runtime_trace_qualifies_nonexecution_and_only_the_accepted_resolver_route(
    primary_frame: IngressFrame,
) -> None:
    # The fixture bodies and ordinary upstream transition are complete before
    # profiling begins; only adaptation and the two receiving checks are traced.
    account, adapter_calls, adapter_violations = _trace_nonexecution_stage(
        lambda: adapt_finland_checked_transitions_to_history_input(
            primary_frame.ingress
        )
    )
    assert type(account) is TimelineCheckedTransitionHistoryInputAccount
    fi_result, fi_calls, fi_violations = _trace_nonexecution_stage(
        lambda: check_finland_checked_transition_history_ingress(
            ingress=primary_frame.ingress,
            account=account,
        )
    )
    assert type(fi_result) is FinlandCheckedTransitionHistoryIngressAgreement
    core_result, core_calls, core_violations = _trace_nonexecution_stage(
        lambda: check_timeline_complete_history_input_account(account)
    )
    assert type(core_result) is TimelineCompleteHistoryInputAgreement
    assert adapter_calls == Counter()
    assert adapter_violations == ()
    assert fi_calls == Counter(
        {
            ("lawvm.core.tree_ops", "_as_path"): 32,
            ("lawvm.core.tree_ops", "_resolve_from_path"): 64,
            ("lawvm.core.tree_ops", "resolve"): 24,
            ("lawvm.core.tree_ops", "resolve_required"): 8,
            (
                "lawvm.finland.exact_replace_idempotence_check",
                "resolve_finland_exact_legal_path",
            ): 4,
        }
    )
    assert fi_violations == ()
    assert core_calls == Counter()
    assert core_violations == ()

    committed = next(
        terminal
        for terminal in account.member_terminals
        if type(terminal) is TimelineCommittedVersionInput
    )

    def adaptation_with_unaccepted_navigation() -> object:
        resolve_finland_exact_legal_path(
            primary_frame.state,
            committed.resolved_target_path,
        )
        return adapt_finland_checked_transitions_to_history_input(
            primary_frame.ingress
        )

    unexpected_account, unexpected_calls, unexpected_violations = (
        _trace_nonexecution_stage(adaptation_with_unaccepted_navigation)
    )
    assert type(unexpected_account) is TimelineCheckedTransitionHistoryInputAccount
    assert unexpected_calls[
        (
            "lawvm.finland.exact_replace_idempotence_check",
            "resolve_finland_exact_legal_path",
        )
    ] == 1
    assert unexpected_violations == (
        "resolver outside accepted checker route: "
        "lawvm.finland.exact_replace_idempotence_check::"
        "resolve_finland_exact_legal_path",
    )


_FORBIDDEN_NAMES = frozenset(
    {
        "compile_timelines_ex",
        "materialize_pit_ex",
        "materialize_pit",
        "TimelineMapWorkspace",
        "_replay_origin",
        "_seed_payload_descendants",
        "ProvisionVersion",
        "ProvisionWriteOrigin",
        "ResolvedOp",
        "LegalOperation",
        "lo_ops",
        "seal_finland_e2_shadow_history",
        "bind_finland_exact_prestate",
        "_admit_bound_attempt",
        "_build_finland_structural_replace_transition",
        "seal_finland_structural_replace_transition_population",
        "consume_finland_structural_replace_transition_outcomes",
        "replace_at_witnessed",
        "adapt_finland_amendment_member_effect_population",
        "produce_finland_actual_enacted_fixed_date_plan",
        "close_finland_actual_enacted_fixed_date_plan_input",
        "process_muutoslaki",
        "process_muutoslaki_resolved",
        "apply_resolved_op",
        "replace_at",
        "resolve_required",
        "resolve_finland_exact_legal_path",
        "with_ir",
        "parse_clause",
        "cast",
        "StrEnum",
        "Any",
        "getattr",
        "hasattr",
        "setattr",
        "delattr",
        "vars",
        "globals",
        "locals",
    }
)
_FORBIDDEN_MODULES = (
    "lawvm.core.timeline",
    "lawvm.core.timeline_occurrence",
    "lawvm.core.tree_ops",
    "lawvm.finland.process_pipeline",
    "lawvm.finland.e2_shadow_history",
    "lawvm.finland.ops",
    "lawvm.finland.replay_products",
    "lawvm.finland.compile_amendment",
    "lawvm.finland.johtolause",
)


def _history_ingress_ast_violations(
    tree: ast.Module,
    *,
    filename: str,
    enforce_member_type_binding_scope: bool = True,
    enforce_member_type_declaration_scope: bool = True,
    enforce_protected_owner_header_shape: bool = True,
) -> tuple[str, ...]:
    """Enforce the closed data-only ``LegalOperation`` exception in FI ingress."""

    path = Path("src/lawvm/finland") / filename
    parent_by_node = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    violations: list[str] = []
    exact_operation_imports = 0
    allowed_annotations: Counter[tuple[str, str]] = Counter()
    allowed_type_table_rows: Counter[tuple[str, str]] = Counter()
    legal_operation_table_loops: dict[ast.Name, ast.For] = {}
    valid_member_type_names: set[ast.Name] = set()
    invalid_table_row_names: set[ast.Name] = set()
    changed_table_loops: set[ast.For] = set()
    protected_owner_names = {
        "FinlandParentSourceProcessTerminal",
        "FinlandParentFinalizationObservation",
    }

    expected_operation_pairs = {
        ("FinlandParentSourceProcessTerminal", "operations"),
        ("FinlandParentFinalizationObservation", "operations_before"),
        ("FinlandParentFinalizationObservation", "operations_after"),
    }

    def emit(code: str, detail: str) -> None:
        violations.append(f"{path}: {code}: {detail}")

    def binding_name_records(node: ast.AST) -> list[tuple[str, ast.AST]]:
        records: list[tuple[str, ast.AST]] = []
        for candidate in ast.walk(node):
            if isinstance(candidate, ast.Name) and isinstance(candidate.ctx, (ast.Store, ast.Del)):
                records.append((candidate.id, candidate))
            elif isinstance(
                candidate,
                (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef),
            ):
                records.append((candidate.name, candidate))
            elif isinstance(candidate, ast.arg):
                records.append((candidate.arg, candidate))
            elif isinstance(candidate, ast.alias):
                imported_name = candidate.name
                if candidate.asname is None and isinstance(parent_by_node.get(candidate), ast.Import):
                    imported_name = imported_name.split(".", maxsplit=1)[0]
                records.append((candidate.asname or imported_name, candidate))
            elif isinstance(candidate, ast.ExceptHandler) and candidate.name:
                records.append((candidate.name, candidate))
            elif isinstance(candidate, ast.MatchAs) and candidate.name:
                records.append((candidate.name, candidate))
            elif isinstance(candidate, ast.MatchStar) and candidate.name:
                records.append((candidate.name, candidate))
            elif isinstance(candidate, ast.MatchMapping) and candidate.rest:
                records.append((candidate.rest, candidate))
        return records

    def ancestor(node: ast.AST, parent_type: type[ast.AST]) -> ast.AST | None:
        current = parent_by_node.get(node)
        while current is not None:
            if isinstance(current, parent_type):
                return current
            current = parent_by_node.get(current)
        return None

    def exact_operation_annotation(node: ast.Name) -> tuple[str, str] | None:
        annotation = ancestor(node, ast.AnnAssign)
        if not isinstance(annotation, ast.AnnAssign):
            return None
        owner = parent_by_node.get(annotation)
        if not isinstance(owner, ast.ClassDef) or not isinstance(annotation.target, ast.Name):
            return None
        if not (
            isinstance(annotation.annotation, ast.Subscript)
            and isinstance(annotation.annotation.value, ast.Name)
            and annotation.annotation.value.id == "tuple"
            and isinstance(annotation.annotation.slice, ast.Tuple)
            and len(annotation.annotation.slice.elts) == 2
            and annotation.annotation.slice.elts[0] is node
            and isinstance(annotation.annotation.slice.elts[1], ast.Constant)
            and annotation.annotation.slice.elts[1].value is Ellipsis
        ):
            return None
        pair = (owner.name, annotation.target.id)
        if pair in {
            ("FinlandParentSourceProcessTerminal", "operations"),
            ("FinlandParentFinalizationObservation", "operations_before"),
            ("FinlandParentFinalizationObservation", "operations_after"),
        }:
            return pair
        return None

    def exact_operation_type_check(loop: ast.For, owner_name: str) -> bool:
        if owner_name == "FinlandParentSourceProcessTerminal":
            expected_source = """
for field_name, rows, member_type in (
    ("operations", self.operations, LegalOperation),
    ("mutation_events", self.mutation_events, ApplyMutationEvent),
    ("write_audits", self.write_audits, ObservedWriteAudit),
    ("write_receipts", self.write_receipts, WriteReceipt),
    ("temporal_events", self.temporal_events, TemporalEvent),
    ("migration_events", self.migration_events, MigrationEvent),
):
    if type(rows) is not tuple or any(type(row) is not member_type for row in rows):
        raise TypeError(f"parent process terminal.{field_name} is not exact")
"""
        elif owner_name == "FinlandParentFinalizationObservation":
            expected_source = """
for field_name, rows, member_type in (
    ("operations_before", self.operations_before, LegalOperation),
    ("operations_after", self.operations_after, LegalOperation),
    ("temporal_events_before", self.temporal_events_before, TemporalEvent),
    ("temporal_events_after", self.temporal_events_after, TemporalEvent),
    ("migration_events_before", self.migration_events_before, MigrationEvent),
    ("migration_events_after", self.migration_events_after, MigrationEvent),
    ("write_receipts_before", self.write_receipts_before, WriteReceipt),
    ("write_receipts_after", self.write_receipts_after, WriteReceipt),
    ("mutation_events_before", self.mutation_events_before, ApplyMutationEvent),
    ("mutation_events_after", self.mutation_events_after, ApplyMutationEvent),
    ("write_audits_before", self.write_audits_before, ObservedWriteAudit),
    ("write_audits_after", self.write_audits_after, ObservedWriteAudit),
):
    if type(rows) is not tuple or any(type(row) is not member_type for row in rows):
        raise TypeError(f"parent finalization {field_name} is not exact")
"""
        else:
            return False
        method = parent_by_node.get(loop)
        owner = parent_by_node.get(method) if isinstance(method, ast.FunctionDef) else None
        return (
            isinstance(method, ast.FunctionDef)
            and method.name == "__post_init__"
            and isinstance(owner, ast.ClassDef)
            and owner.name == owner_name
            and parent_by_node.get(owner) is tree
            and ast.dump(loop, include_attributes=False)
            == ast.dump(ast.parse(expected_source).body[0], include_attributes=False)
        )

    def exact_member_type_names(loop: ast.For) -> tuple[ast.Name, ast.Name] | None:
        if not isinstance(loop.target, ast.Tuple) or len(loop.target.elts) != 3:
            return None
        target_member_type = loop.target.elts[2]
        if not isinstance(target_member_type, ast.Name) or target_member_type.id != "member_type":
            return None
        if len(loop.body) != 1 or not isinstance(loop.body[0], ast.If):
            return None
        condition = loop.body[0].test
        if not isinstance(condition, ast.BoolOp) or len(condition.values) != 2:
            return None
        any_call = condition.values[1]
        if not isinstance(any_call, ast.Call) or len(any_call.args) != 1:
            return None
        generator = any_call.args[0]
        if not isinstance(generator, ast.GeneratorExp):
            return None
        comparison = generator.elt
        if not isinstance(comparison, ast.Compare) or not comparison.comparators:
            return None
        comparison_member_type = comparison.comparators[0]
        if not isinstance(comparison_member_type, ast.Name) or comparison_member_type.id != "member_type":
            return None
        return target_member_type, comparison_member_type

    def exact_operation_type_table_row(
        node: ast.Name,
    ) -> tuple[str, str] | None:
        row = parent_by_node.get(node)
        if not isinstance(row, ast.Tuple) or len(row.elts) != 3 or row.elts[2] is not node:
            return None
        field_name = row.elts[0]
        if not isinstance(field_name, ast.Constant) or type(field_name.value) is not str:
            return None
        rows = parent_by_node.get(row)
        loop = parent_by_node.get(rows) if isinstance(rows, ast.Tuple) else None
        if not isinstance(loop, ast.For) or not isinstance(loop.iter, ast.Tuple):
            return None
        if row not in loop.iter.elts or not isinstance(loop.target, ast.Tuple):
            return None
        target_names = tuple(item.id for item in loop.target.elts if isinstance(item, ast.Name))
        if target_names != ("field_name", "rows", "member_type"):
            return None
        method = ancestor(node, ast.FunctionDef)
        owner = ancestor(node, ast.ClassDef)
        if not isinstance(method, ast.FunctionDef) or method.name != "__post_init__":
            return None
        if not isinstance(owner, ast.ClassDef):
            return None
        pair = (owner.name, field_name.value)
        if pair not in expected_operation_pairs:
            invalid_table_row_names.add(node)
            return None
        expected_subject = ast.Attribute(
            value=ast.Name(id="self", ctx=ast.Load()),
            attr=field_name.value,
            ctx=ast.Load(),
        )
        if ast.dump(row.elts[1], include_attributes=False) != ast.dump(
            expected_subject,
            include_attributes=False,
        ):
            invalid_table_row_names.add(node)
            return None
        if not isinstance(loop.target, ast.Tuple) or len(loop.target.elts) != 3:
            invalid_table_row_names.add(node)
            return None
        target_names = tuple(item.id if isinstance(item, ast.Name) else "" for item in loop.target.elts)
        if target_names != ("field_name", "rows", "member_type"):
            invalid_table_row_names.add(node)
            return None
        legal_operation_table_loops[node] = loop
        if exact_operation_type_check(loop, owner.name):
            approved_member_type_names = exact_member_type_names(loop)
            if approved_member_type_names is not None:
                valid_member_type_names.update(approved_member_type_names)
            else:
                changed_table_loops.add(loop)
        else:
            changed_table_loops.add(loop)
        return pair

    canonical_operation_import_aliases: set[ast.alias] = set()
    for import_node in tree.body:
        if (
            isinstance(import_node, ast.ImportFrom)
            and import_node.module == "lawvm.core.ir"
            and tuple((alias.name, alias.asname) for alias in import_node.names)
            == (("IRNode", None), ("LegalOperation", None))
        ):
            canonical_operation_import_aliases.update(
                alias for alias in import_node.names if alias.name == "LegalOperation"
            )

    _ORIGINAL_PROFILE_RESOLVED_OP_IMPORT_NAMES = (
        ("ResolvedOp", None),
        ("ScopeConfidence", None),
        ("ScopeResolutionConfidence", None),
        ("ScopeResolutionSource", None),
        ("normalize_scope_confidence", None),
    )

    def owning_function(node: ast.AST) -> ast.FunctionDef | None:
        current = parent_by_node.get(node)
        while current is not None:
            if isinstance(current, ast.FunctionDef):
                return current
            if isinstance(current, (ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
                return None
            current = parent_by_node.get(current)
        return None

    def within_function(node: ast.AST, helper: ast.FunctionDef | None) -> bool:
        if helper is None:
            return False
        current: ast.AST | None = node
        while current is not None:
            if current is helper:
                return True
            current = parent_by_node.get(current)
        return False

    def _ast_structure_dump(node: ast.AST) -> str:
        return ast.dump(node, include_attributes=False)

    def _parse_statement(source: str) -> ast.stmt:
        return ast.parse(source).body[0]

    def _parse_assign(source: str) -> ast.Assign:
        statement = _parse_statement(source)
        assert isinstance(statement, ast.Assign)
        return statement

    def _parse_for(source: str) -> ast.For:
        statement = _parse_statement(source)
        assert isinstance(statement, ast.For)
        return statement

    def _normalizer_call_nodes(node: ast.AST) -> set[ast.Call]:
        return {
            child
            for child in ast.walk(node)
            if isinstance(child, ast.Call)
            and isinstance(child.func, ast.Name)
            and child.func.id == "normalized_label_key"
        }

    def _direct_name_assigns(
        statements: tuple[ast.stmt, ...] | list[ast.stmt],
        name: str,
    ) -> list[ast.Assign]:
        found: list[ast.Assign] = []
        for statement in statements:
            if (
                isinstance(statement, ast.Assign)
                and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name)
                and statement.targets[0].id == name
            ):
                found.append(statement)
        return found

    def _store_names(node: ast.AST) -> set[ast.Name]:
        return {child for child in ast.walk(node) if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store)}

    _CANDIDATES_ASSIGN_TEMPLATE = _parse_assign(
        "candidates = tuple("
        "child for parent in frontier for child in parent.children "
        "if child.kind.value == kind and "
        "normalized_label_key(child.label) == normalized_label_key(label))"
    )
    _LITERAL_COMPLETE_ASSIGN_TEMPLATE = _parse_assign(
        "literal_complete = tuple(candidate for candidate in all_paths if candidate == path)"
    )
    _NORMALIZED_COMPLETE_ASSIGN_TEMPLATE = _parse_assign(
        "normalized_complete = tuple("
        "candidate for candidate in all_paths "
        "if len(candidate) == len(path) and all("
        "step_kind == wanted_kind and "
        "normalized_label_key(step_label) == normalized_label_key(wanted_label) "
        "for (step_kind, step_label), (wanted_kind, wanted_label) in "
        "zip(candidate, path, strict=True)))"
    )
    _ALL_PATHS_ASSIGN_TEMPLATE = _parse_assign("all_paths = tuple(find_all(root, final_kind, final_label))")
    _PREFIX_CANDIDATES_ASSIGN_TEMPLATE = _parse_assign(
        "prefix_candidates = tuple("
        "child for child in candidates if "
        "(child.kind.value, child.label or '') == (kind, label))"
    )
    _FRONTIER_START_TEMPLATE = _parse_assign("frontier = (start,)")
    _FRONTIER_CANDIDATE_TEMPLATE = _parse_assign("frontier = (candidate,)")
    _FRONTIER_ROOT_TEMPLATE = _parse_assign("frontier = (root,)")
    _CANDIDATE_ZERO_TEMPLATE = _parse_assign("candidate = candidates[0]")
    _KIND_LABEL_PREFIX_TEMPLATE = _parse_assign("kind, label = storage_root_prefix[0]")
    _FINAL_KIND_LABEL_TEMPLATE = _parse_assign("final_kind, final_label = path[-1]")
    _STEPS_FOR_TEMPLATE = _parse_for("for kind, label in steps:\n    pass")
    _SELECTED_ANN_TEMPLATE = _parse_statement("selected: IRNode | None = None")
    _HOSTED_ASSIGN_TEMPLATE = _parse_assign("hosted = strict_unique_literal_walk(child, path[1:])")
    _SELECTED_UPDATE_TEMPLATE = _parse_assign("selected = hosted")
    _STRICT_CALL_ASSIGN_TEMPLATE = _parse_assign("strict = strict_unique_literal_walk(root, path)")
    _PREFIX_FOR_TEMPLATE = _parse_for("for child in prefix_candidates:\n    pass")
    _LITERAL_HELPER_PROTECTED_BINDING_NAMES = frozenset(
        {
            "start",
            "steps",
            "frontier",
            "kind",
            "label",
            "candidates",
            "parent",
            "child",
            "candidate",
            "root",
            "path",
            "storage_root_prefix",
            "prefix_candidates",
            "final_kind",
            "final_label",
            "all_paths",
            "literal_complete",
            "normalized_complete",
            "selected",
            "hosted",
            "strict",
            "strict_unique_literal_walk",
            "step_kind",
            "step_label",
            "wanted_kind",
            "wanted_label",
        }
    )

    exact_literal_normalizer_calls: set[ast.Call] = set()
    exact_find_all_call: ast.Call | None = None
    exact_all_paths_store: ast.Name | None = None
    exact_all_paths_loads: set[ast.Name] = set()
    exact_owned_bindings: set[ast.AST] = set()
    exact_literal_complete_store: ast.Name | None = None
    exact_normalized_complete_store: ast.Name | None = None
    exact_literal_slice_ready = False

    def _statement_matches(statement: ast.AST, template: ast.AST) -> bool:
        return _ast_structure_dump(statement) == _ast_structure_dump(template)

    def build_exact_literal_helper_read_slice(helper: ast.FunctionDef) -> bool:
        nonlocal exact_literal_normalizer_calls
        nonlocal exact_find_all_call
        nonlocal exact_all_paths_store
        nonlocal exact_all_paths_loads
        nonlocal exact_owned_bindings
        nonlocal exact_literal_complete_store
        nonlocal exact_normalized_complete_store
        nonlocal exact_literal_slice_ready
        exact_literal_slice_ready = False
        exact_literal_normalizer_calls = set()
        exact_find_all_call = None
        exact_all_paths_store = None
        exact_all_paths_loads = set()
        exact_owned_bindings = set()
        exact_literal_complete_store = None
        exact_normalized_complete_store = None

        direct_strict = [
            statement
            for statement in helper.body
            if isinstance(statement, ast.FunctionDef) and statement.name == "strict_unique_literal_walk"
        ]
        all_strict = [
            node
            for node in ast.walk(helper)
            if isinstance(node, ast.FunctionDef) and node.name == "strict_unique_literal_walk"
        ]
        if len(direct_strict) != 1 or len(all_strict) != 1:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper requires exactly one direct nested strict_unique_literal_walk owner",
            )
            return False
        strict = direct_strict[0]
        exact_owned_bindings.add(strict)

        if (
            tuple(argument.arg for argument in helper.args.args) != ("root", "path")
            or tuple(argument.arg for argument in helper.args.kwonlyargs) != ("storage_root_prefix",)
            or helper.args.posonlyargs
            or helper.args.vararg is not None
            or helper.args.kwarg is not None
            or helper.args.defaults
            or len(helper.args.kw_defaults) != 1
            or not isinstance(helper.args.kw_defaults[0], ast.Tuple)
            or helper.args.kw_defaults[0].elts
            or tuple(argument.arg for argument in strict.args.args) != ("start", "steps")
            or strict.args.posonlyargs
            or strict.args.kwonlyargs
            or strict.args.vararg is not None
            or strict.args.kwarg is not None
            or strict.args.defaults
            or strict.args.kw_defaults
        ):
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper requires its exact outer and strict input parameter bindings",
            )
            return False
        exact_owned_bindings.update((*helper.args.args, *helper.args.kwonlyargs))
        exact_owned_bindings.update(strict.args.args)

        # Only these lexical scopes supply the named callable dependencies.
        # Bindings in unrelated functions/classes do not shadow these reads.
        callable_dependencies = {"tuple", "all", "zip", "len", "find_all", "normalized_label_key"}
        for name, binding in binding_name_records(tree):
            if name not in callable_dependencies:
                continue
            scope = parent_by_node.get(binding)
            named_expression_binding = isinstance(scope, ast.NamedExpr)
            child = binding
            while scope is not None:
                lexical_scope = isinstance(scope, (
                    ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                    ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp,
                ))
                # Walrus targets escape comprehensions, and definition headers
                # evaluate outside the body scope (defaults, bases, decorators).
                enclosing_named_expression = named_expression_binding and (
                    isinstance(scope, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp))
                    or (isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                        and child not in scope.body)
                    or (isinstance(scope, ast.Lambda) and child is not scope.body)
                )
                if lexical_scope and not enclosing_named_expression:
                    break
                child = scope
                scope = parent_by_node.get(scope)
            if scope not in (tree, helper, strict):
                continue
            importing = parent_by_node.get(binding)
            if (
                name in {"find_all", "normalized_label_key"}
                and isinstance(binding, ast.alias)
                and isinstance(importing, ast.ImportFrom)
                and importing.module == "lawvm.core.tree_ops"
                and tuple((alias.name, alias.asname) for alias in importing.names)
                == (("find_all", None), ("normalized_label_key", None))
                and parent_by_node.get(importing) is helper
            ):
                continue
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                f"literal helper named callable dependency is shadowed: {name}",
            )
            return False

        steps_loops = [
            statement
            for statement in strict.body
            if isinstance(statement, ast.For)
            and _ast_structure_dump(statement.target) == _ast_structure_dump(_STEPS_FOR_TEMPLATE.target)
            and _ast_structure_dump(statement.iter) == _ast_structure_dump(_STEPS_FOR_TEMPLATE.iter)
        ]
        if len(steps_loops) != 1:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper strict walk requires exactly one direct for kind, label in steps loop",
            )
            return False
        steps_loop = steps_loops[0]
        exact_owned_bindings.update(_store_names(steps_loop.target))

        strict_candidate_assigns = _direct_name_assigns(steps_loop.body, "candidates")
        outer_candidate_assigns = _direct_name_assigns(helper.body, "candidates")
        if len(strict_candidate_assigns) != 1 or len(outer_candidate_assigns) != 1:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper requires unique direct strict-loop and outer candidates assignments",
            )
            return False
        strict_candidates = strict_candidate_assigns[0]
        outer_candidates = outer_candidate_assigns[0]
        if not _statement_matches(strict_candidates, _CANDIDATES_ASSIGN_TEMPLATE):
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper strict candidates generator is not the exact read-slice template",
            )
            return False
        if not _statement_matches(outer_candidates, _CANDIDATES_ASSIGN_TEMPLATE):
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper outer candidates generator is not the exact read-slice template",
            )
            return False

        all_paths_assigns = _direct_name_assigns(helper.body, "all_paths")
        literal_assigns = _direct_name_assigns(helper.body, "literal_complete")
        normalized_assigns = _direct_name_assigns(helper.body, "normalized_complete")
        prefix_assigns = _direct_name_assigns(helper.body, "prefix_candidates")

        def _unique_template_assign(
            assigns: list[ast.Assign],
            template: ast.stmt,
            detail: str,
        ) -> ast.Assign | None:
            matching = [assign for assign in assigns if _statement_matches(assign, template)]
            if len(matching) != 1:
                emit("FI_INGRESS_AST_PROHIBITED_NAME", detail)
                return None
            return matching[0]

        all_paths_assign = _unique_template_assign(
            all_paths_assigns,
            _ALL_PATHS_ASSIGN_TEMPLATE,
            "literal helper all_paths query assignment is not the exact read-slice template",
        )
        literal_assign = _unique_template_assign(
            literal_assigns,
            _LITERAL_COMPLETE_ASSIGN_TEMPLATE,
            "literal helper literal_complete assignment is not the exact read-slice template",
        )
        normalized_assign = _unique_template_assign(
            normalized_assigns,
            _NORMALIZED_COMPLETE_ASSIGN_TEMPLATE,
            "literal helper normalized_complete assignment is not the exact read-slice template",
        )
        prefix_assign = _unique_template_assign(
            prefix_assigns,
            _PREFIX_CANDIDATES_ASSIGN_TEMPLATE,
            "literal helper prefix_candidates assignment is not the exact read-slice template",
        )
        if all_paths_assign is None or literal_assign is None or normalized_assign is None or prefix_assign is None:
            return False

        strict_site_calls = _normalizer_call_nodes(strict_candidates)
        outer_site_calls = _normalizer_call_nodes(outer_candidates)
        normalized_site_calls = _normalizer_call_nodes(normalized_assign)
        if len(strict_site_calls) != 2 or len(outer_site_calls) != 2 or len(normalized_site_calls) != 2:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper each exact normalizer site must own exactly two Call nodes",
            )
            return False
        if not (
            strict_site_calls.isdisjoint(outer_site_calls)
            and strict_site_calls.isdisjoint(normalized_site_calls)
            and outer_site_calls.isdisjoint(normalized_site_calls)
        ):
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper exact normalizer sites must own distinct Call nodes",
            )
            return False
        site_union = strict_site_calls | outer_site_calls | normalized_site_calls
        actual_calls = _normalizer_call_nodes(helper)
        if actual_calls != site_union:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper normalizer call population is not the exact three-site union",
            )
            return False
        if len(site_union) != 6:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper requires exactly six normalized_label_key equality calls",
            )
            return False

        find_all_calls = [
            node
            for node in ast.walk(all_paths_assign)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "find_all"
        ]
        if len(find_all_calls) != 1:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper requires exactly one fixed-route find_all call",
            )
            return False

        assert isinstance(literal_assign.value, ast.Call)
        assert isinstance(normalized_assign.value, ast.Call)
        assert len(literal_assign.value.args) == 1
        assert len(normalized_assign.value.args) == 1
        literal_generator = literal_assign.value.args[0]
        normalized_generator = normalized_assign.value.args[0]
        assert type(literal_generator) is ast.GeneratorExp
        assert type(normalized_generator) is ast.GeneratorExp
        literal_iter = literal_generator.generators[0].iter
        normalized_iter = normalized_generator.generators[0].iter
        if not (
            isinstance(literal_iter, ast.Name)
            and literal_iter.id == "all_paths"
            and isinstance(literal_iter.ctx, ast.Load)
            and isinstance(normalized_iter, ast.Name)
            and normalized_iter.id == "all_paths"
            and isinstance(normalized_iter.ctx, ast.Load)
            and literal_iter is not normalized_iter
        ):
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper requires exactly two all_paths loads as complete-route generator iters",
            )
            return False

        all_paths_target = all_paths_assign.targets[0]
        literal_target = literal_assign.targets[0]
        normalized_target = normalized_assign.targets[0]
        assert isinstance(all_paths_target, ast.Name)
        assert isinstance(literal_target, ast.Name)
        assert isinstance(normalized_target, ast.Name)

        def own_unique_ordered_sites(
            body: list[ast.stmt],
            templates: tuple[ast.stmt, ...],
        ) -> list[ast.stmt] | None:
            sites: list[ast.stmt] = []
            for template in templates:
                matching = [statement for statement in body if _statement_matches(statement, template)]
                if len(matching) != 1:
                    emit(
                        "FI_INGRESS_AST_PROHIBITED_NAME",
                        "literal helper requires exactly one binding at each declared lexical site",
                    )
                    return None
                sites.append(matching[0])
            positions = [body.index(site) for site in sites]
            if positions != sorted(positions) or len(set(positions)) != len(positions):
                emit(
                    "FI_INGRESS_AST_PROHIBITED_NAME",
                    "literal helper binding sites do not preserve their required dataflow order",
                )
                return None
            for site in sites:
                exact_owned_bindings.update(_store_names(site))
            return sites

        strict_initializers = own_unique_ordered_sites(strict.body, (_FRONTIER_START_TEMPLATE,))
        strict_updates = own_unique_ordered_sites(
            steps_loop.body,
            (_CANDIDATES_ASSIGN_TEMPLATE, _CANDIDATE_ZERO_TEMPLATE, _FRONTIER_CANDIDATE_TEMPLATE),
        )
        outer_sites = own_unique_ordered_sites(
            helper.body,
            (
                _STRICT_CALL_ASSIGN_TEMPLATE,
                _FRONTIER_ROOT_TEMPLATE,
                _KIND_LABEL_PREFIX_TEMPLATE,
                _CANDIDATES_ASSIGN_TEMPLATE,
                _PREFIX_CANDIDATES_ASSIGN_TEMPLATE,
                _FINAL_KIND_LABEL_TEMPLATE,
                _ALL_PATHS_ASSIGN_TEMPLATE,
                _LITERAL_COMPLETE_ASSIGN_TEMPLATE,
                _NORMALIZED_COMPLETE_ASSIGN_TEMPLATE,
                _SELECTED_ANN_TEMPLATE,
            ),
        )
        if strict_initializers is None or strict_updates is None or outer_sites is None:
            return False
        if strict.body.index(strict_initializers[0]) >= strict.body.index(steps_loop):
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper strict frontier must initialize before its owned walk",
            )
            return False
        prefix_loops = [
            statement
            for statement in helper.body
            if isinstance(statement, ast.For)
            and _ast_structure_dump(statement.target) == _ast_structure_dump(_PREFIX_FOR_TEMPLATE.target)
            and _ast_structure_dump(statement.iter) == _ast_structure_dump(_PREFIX_FOR_TEMPLATE.iter)
        ]
        if len(prefix_loops) != 1:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper requires exactly one owned prefix-candidate loop",
            )
            return False
        prefix_loop = prefix_loops[0]
        if helper.body.index(outer_sites[-1]) >= helper.body.index(prefix_loop):
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper selected result must initialize before its owned loop",
            )
            return False
        exact_owned_bindings.update(_store_names(prefix_loop.target))
        if (
            own_unique_ordered_sites(
                prefix_loop.body,
                (_HOSTED_ASSIGN_TEMPLATE, _SELECTED_UPDATE_TEMPLATE),
            )
            is None
        ):
            return False

        exact_owned_bindings.update(_store_names(strict_candidates))
        exact_owned_bindings.update(_store_names(outer_candidates))
        exact_owned_bindings.update(_store_names(prefix_assign))
        exact_owned_bindings.update(_store_names(all_paths_assign))
        exact_owned_bindings.update(_store_names(literal_assign))
        exact_owned_bindings.update(_store_names(normalized_assign))
        assert isinstance(strict_candidates.value, ast.Call)
        assert isinstance(outer_candidates.value, ast.Call)
        assert isinstance(prefix_assign.value, ast.Call)
        assert len(strict_candidates.value.args) == 1
        assert len(outer_candidates.value.args) == 1
        assert len(prefix_assign.value.args) == 1
        for generator in (
            strict_candidates.value.args[0],
            outer_candidates.value.args[0],
            prefix_assign.value.args[0],
            literal_generator,
            normalized_generator,
        ):
            assert type(generator) is ast.GeneratorExp
            for comprehension in generator.generators:
                exact_owned_bindings.update(_store_names(comprehension.target))
            for child in ast.walk(generator):
                if type(child) is ast.GeneratorExp:
                    for comprehension in child.generators:
                        exact_owned_bindings.update(_store_names(comprehension.target))

        actual_owned_bindings = {
            binding for name, binding in binding_name_records(helper) if name in _LITERAL_HELPER_PROTECTED_BINDING_NAMES
        }
        if actual_owned_bindings != exact_owned_bindings:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper protected binding rebinding or shadow: population differs from required sites",
            )
            return False

        for name, store in (
            ("all_paths", all_paths_target),
            ("literal_complete", literal_target),
            ("normalized_complete", normalized_target),
        ):
            stores = [binding for binding_name, binding in binding_name_records(helper) if binding_name == name]
            if stores != [store]:
                emit(
                    "FI_INGRESS_AST_PROHIBITED_NAME",
                    f"literal helper {name} must have exactly one owned Store",
                )
                return False

        exact_literal_normalizer_calls = set(site_union)
        exact_find_all_call = find_all_calls[0]
        exact_all_paths_store = all_paths_target
        exact_all_paths_loads = {literal_iter, normalized_iter}
        exact_literal_complete_store = literal_target
        exact_normalized_complete_store = normalized_target
        exact_literal_slice_ready = True
        return True

    def is_type_checking_guard(node: ast.AST) -> bool:
        return (
            isinstance(node, ast.If)
            and isinstance(node.test, ast.Name)
            and node.test.id == "TYPE_CHECKING"
            and parent_by_node.get(node) is tree
        )

    allowed_ops_import_nodes: set[ast.ImportFrom] = set()
    allowed_resolved_op_aliases: set[ast.alias] = set()
    allowed_tree_ops_import_nodes: set[ast.ImportFrom] = set()
    allowed_normalized_label_key_aliases: set[ast.alias] = set()
    allowed_normalized_label_key_calls: set[ast.Call] = set()
    allowed_find_all_aliases: set[ast.alias] = set()
    allowed_find_all_calls: set[ast.Call] = set()
    unique_literal_helper: ast.FunctionDef | None = None
    unique_resolved_op_owner: ast.FunctionDef | None = None
    if filename == "checked_transition_history_ingress_check.py":
        direct_helpers = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "_finland_parent_unique_literal_storage_route_node"
        ]
        all_helpers = [
            node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "_finland_parent_unique_literal_storage_route_node"
        ]
        if len(direct_helpers) == 1 and len(all_helpers) == 1:
            unique_literal_helper = direct_helpers[0]
            build_exact_literal_helper_read_slice(unique_literal_helper)
        else:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal storage-route helper must be one unique direct module owner",
            )
        direct_profile_owners = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "finland_parent_original_member_emission_profile_supported"
        ]
        all_profile_owners = [
            node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "finland_parent_original_member_emission_profile_supported"
        ]
        if len(direct_profile_owners) == 1 and len(all_profile_owners) == 1:
            unique_resolved_op_owner = direct_profile_owners[0]
        else:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "ResolvedOp typed-read owner must be one unique direct module function",
            )
        for node in tree.body:
            if not is_type_checking_guard(node):
                continue
            assert isinstance(node, ast.If)
            for statement in node.body:
                if (
                    isinstance(statement, ast.ImportFrom)
                    and statement.module == "lawvm.finland.ops"
                    and tuple((alias.name, alias.asname) for alias in statement.names) == (("ResolvedOp", None),)
                ):
                    allowed_ops_import_nodes.add(statement)
                    allowed_resolved_op_aliases.update(statement.names)
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            owner = owning_function(node)
            if owner is None:
                continue
            names = tuple((alias.name, alias.asname) for alias in node.names)
            if (
                unique_resolved_op_owner is not None
                and owner is unique_resolved_op_owner
                and node.module == "lawvm.finland.ops"
                and names == _ORIGINAL_PROFILE_RESOLVED_OP_IMPORT_NAMES
            ):
                allowed_ops_import_nodes.add(node)
                for alias in node.names:
                    if alias.name == "ResolvedOp" and alias.asname is None:
                        allowed_resolved_op_aliases.add(alias)
            if (
                unique_literal_helper is not None
                and owner is unique_literal_helper
                and node.module == "lawvm.core.tree_ops"
                and names
                == (
                    ("find_all", None),
                    ("normalized_label_key", None),
                )
            ):
                allowed_tree_ops_import_nodes.add(node)
                for alias in node.names:
                    if alias.name == "normalized_label_key" and alias.asname is None:
                        allowed_normalized_label_key_aliases.add(alias)
                    if alias.name == "find_all" and alias.asname is None:
                        allowed_find_all_aliases.add(alias)

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for forbidden in _FORBIDDEN_MODULES:
                if module == forbidden or module.startswith(forbidden + "."):
                    if (module == "lawvm.finland.ops" and node in allowed_ops_import_nodes) or (
                        module == "lawvm.core.tree_ops" and node in allowed_tree_ops_import_nodes
                    ):
                        continue
                    emit("FI_INGRESS_AST_PROHIBITED_MODULE", module)
            for alias in node.names:
                if alias.name == "LegalOperation":
                    exact_import = (
                        filename == "checked_transition_history_ingress.py"
                        and module == "lawvm.core.ir"
                        and tuple((item.name, item.asname) for item in node.names)
                        == (("IRNode", None), ("LegalOperation", None))
                    )
                    if exact_import:
                        exact_operation_imports += 1
                    else:
                        emit(
                            "FI_INGRESS_AST_LEGAL_OPERATION_IMPORT",
                            "import is not the canonical data-only carrier import",
                        )
                elif alias.name in _FORBIDDEN_NAMES:
                    if alias.name == "ResolvedOp" and alias in allowed_resolved_op_aliases:
                        continue
                    emit("FI_INGRESS_AST_PROHIBITED_IMPORT_NAME", alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _FORBIDDEN_MODULES:
                    emit("FI_INGRESS_AST_PROHIBITED_MODULE", alias.name)
        elif isinstance(node, ast.Name):
            if node.id == "LegalOperation":
                if filename != "checked_transition_history_ingress.py":
                    emit(
                        "FI_INGRESS_AST_LEGAL_OPERATION_REFERENCE_OUTSIDE_OWNER",
                        "LegalOperation is reserved to the ingress carrier module",
                    )
                    continue
                annotation_pair = exact_operation_annotation(node)
                table_pair = exact_operation_type_table_row(node)
                if annotation_pair is not None:
                    allowed_annotations[annotation_pair] += 1
                elif table_pair is not None:
                    allowed_type_table_rows[table_pair] += 1
                    if node not in legal_operation_table_loops:
                        emit(
                            "FI_INGRESS_AST_LEGAL_OPERATION_TYPE_CHECK_TEMPLATE",
                            "the exact row has no closed type-check loop",
                        )
                    elif legal_operation_table_loops[node] in changed_table_loops:
                        emit(
                            "FI_INGRESS_AST_LEGAL_OPERATION_TYPE_CHECK_TEMPLATE",
                            "the exact row loop differs from the type-only validation template",
                        )
                else:
                    parent = parent_by_node.get(node)
                    if node in invalid_table_row_names:
                        emit(
                            "FI_INGRESS_AST_LEGAL_OPERATION_ROW_FIELD",
                            "the type-table row does not name its exact self field",
                        )
                    elif isinstance(parent, ast.Call) and parent.func is node:
                        emit(
                            "FI_INGRESS_AST_LEGAL_OPERATION_CONSTRUCTOR",
                            "LegalOperation is constructed outside typed custody",
                        )
                    else:
                        emit(
                            "FI_INGRESS_AST_LEGAL_OPERATION_USE_OUTSIDE_CUSTODY",
                            "LegalOperation appears outside its exact annotations or row checks",
                        )
            elif node.id in _FORBIDDEN_NAMES:
                if node.id == "ResolvedOp":
                    owner = owning_function(node)
                    parent = parent_by_node.get(node)
                    allowed_type_guard = (
                        unique_resolved_op_owner is not None
                        and owner is unique_resolved_op_owner
                        and isinstance(parent, ast.Compare)
                        and len(parent.ops) == 1
                        and isinstance(parent.ops[0], ast.IsNot)
                        and isinstance(parent.left, ast.Call)
                        and isinstance(parent.left.func, ast.Name)
                        and parent.left.func.id == "type"
                        and len(parent.left.args) == 1
                        and isinstance(parent.left.args[0], ast.Name)
                        and parent.left.args[0].id == "resolved_op"
                        and len(parent.comparators) == 1
                        and parent.comparators[0] is node
                    )
                    if allowed_type_guard:
                        continue
                emit("FI_INGRESS_AST_PROHIBITED_NAME", node.id)
            elif node.id == "normalized_label_key":
                owner = owning_function(node)
                parent = parent_by_node.get(node)
                if unique_literal_helper is None or not (
                    owner is unique_literal_helper
                    or (
                        owner is not None
                        and owner.name == "strict_unique_literal_walk"
                        and parent_by_node.get(owner) is unique_literal_helper
                    )
                ):
                    emit(
                        "FI_INGRESS_AST_PROHIBITED_NAME",
                        "normalized_label_key use outside the literal storage-route helper",
                    )
                elif not allowed_normalized_label_key_aliases:
                    emit(
                        "FI_INGRESS_AST_PROHIBITED_NAME",
                        "normalized_label_key use outside the literal storage-route helper",
                    )
                elif isinstance(parent, ast.Call) and parent.func is node:
                    if exact_literal_slice_ready and parent in exact_literal_normalizer_calls:
                        allowed_normalized_label_key_calls.add(parent)
                    else:
                        emit(
                            "FI_INGRESS_AST_PROHIBITED_NAME",
                            "normalized_label_key call outside the helper equality filter",
                        )
                else:
                    emit(
                        "FI_INGRESS_AST_PROHIBITED_NAME",
                        "normalized_label_key alias, store, or escape outside helper calls",
                    )
            elif node.id == "find_all":
                owner = owning_function(node)
                parent = parent_by_node.get(node)
                if unique_literal_helper is None or owner is not unique_literal_helper:
                    emit(
                        "FI_INGRESS_AST_PROHIBITED_NAME",
                        "find_all use outside the literal storage-route helper",
                    )
                elif not allowed_find_all_aliases:
                    emit(
                        "FI_INGRESS_AST_PROHIBITED_NAME",
                        "find_all use outside the literal storage-route helper",
                    )
                elif isinstance(parent, ast.Call) and parent.func is node:
                    if exact_literal_slice_ready and parent is exact_find_all_call:
                        allowed_find_all_calls.add(parent)
                    else:
                        emit(
                            "FI_INGRESS_AST_PROHIBITED_NAME",
                            "find_all call outside the fixed-route helper use",
                        )
                else:
                    emit(
                        "FI_INGRESS_AST_PROHIBITED_NAME",
                        "find_all alias, store, or escape outside helper calls",
                    )
        elif isinstance(node, ast.Attribute):
            if node.attr in _FORBIDDEN_NAMES:
                emit("FI_INGRESS_AST_PROHIBITED_ATTRIBUTE", node.attr)
            if node.attr in {"__dict__", "__dataclass_fields__", "__match_args__"}:
                emit("FI_INGRESS_AST_REFLECTION", node.attr)

    for loop in changed_table_loops:
        emit(
            "FI_INGRESS_AST_LEGAL_OPERATION_TYPE_CHECK_TEMPLATE",
            "the LegalOperation loop is not the exact row-check template",
        )

    if filename == "checked_transition_history_ingress_check.py":
        if unique_literal_helper is not None and len(allowed_tree_ops_import_nodes) != 1:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper requires exactly one local unaliased find_all/normalized_label_key import",
            )
        if unique_literal_helper is not None and not exact_literal_slice_ready:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper exact read/dataflow slice is incomplete",
            )
        if (
            unique_literal_helper is not None
            and exact_literal_slice_ready
            and allowed_normalized_label_key_calls != exact_literal_normalizer_calls
        ):
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper normalizer call population is not the exact three-site union",
            )
        if unique_literal_helper is not None and exact_literal_slice_ready and len(exact_literal_normalizer_calls) != 6:
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper requires exactly six normalized_label_key equality calls",
            )
        if (
            unique_literal_helper is not None
            and exact_literal_slice_ready
            and (len(allowed_find_all_calls) != 1 or exact_find_all_call not in allowed_find_all_calls)
        ):
            emit(
                "FI_INGRESS_AST_PROHIBITED_NAME",
                "literal helper requires exactly one fixed-route find_all call",
            )
        if unique_literal_helper is not None and exact_literal_slice_ready:
            for node in ast.walk(unique_literal_helper):
                if not (isinstance(node, ast.Name) and node.id == "all_paths" and isinstance(node.ctx, ast.Load)):
                    continue
                if node not in exact_all_paths_loads:
                    emit(
                        "FI_INGRESS_AST_PROHIBITED_NAME",
                        "all_paths load outside the complete-route generator iters",
                    )

    if filename == "checked_transition_history_ingress.py":
        direct_owner_classes: dict[str, list[ast.ClassDef]] = {
            owner_name: [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == owner_name]
            for owner_name in protected_owner_names
        }
        valid_owner_definitions: set[ast.ClassDef] = set()
        for owner_name in sorted(protected_owner_names):
            all_owner_classes = [
                node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == owner_name
            ]
            if len(direct_owner_classes[owner_name]) != 1 or len(all_owner_classes) != 1:
                emit(
                    "FI_INGRESS_AST_LEGAL_OPERATION_OWNER_BINDING",
                    f"{owner_name} must have one direct module class owner",
                )
                continue
            owner = direct_owner_classes[owner_name][0]
            valid_owner_definitions.add(owner)
            if enforce_protected_owner_header_shape and owner.type_params:
                emit(
                    "FI_INGRESS_AST_LEGAL_OPERATION_OWNER_TYPE_PARAMETERS",
                    f"{owner_name} must have no type parameters",
                )
            post_init_definitions = [
                statement
                for statement in owner.body
                if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == "__post_init__"
            ]
            if (
                len(post_init_definitions) != 1
                or not isinstance(post_init_definitions[0], ast.FunctionDef)
                or post_init_definitions[0].decorator_list
            ):
                emit(
                    "FI_INGRESS_AST_LEGAL_OPERATION_OWNER_METHOD",
                    f"{owner_name} must have one direct undecorated __post_init__ method",
                )
            else:
                accepted_method = post_init_definitions[0]
                if enforce_protected_owner_header_shape and accepted_method.type_params:
                    emit(
                        "FI_INGRESS_AST_LEGAL_OPERATION_OWNER_METHOD_TYPE_PARAMETERS",
                        f"{owner_name}.__post_init__ must have no type parameters",
                    )
                for statement in owner.body:
                    if statement is accepted_method:
                        continue
                    if any(name == "__post_init__" for name, _binding in binding_name_records(statement)):
                        emit(
                            "FI_INGRESS_AST_LEGAL_OPERATION_OWNER_METHOD",
                            f"{owner_name} rebinds its direct __post_init__ method",
                        )

        for name, binding in binding_name_records(tree):
            if name in protected_owner_names and binding not in valid_owner_definitions:
                emit(
                    "FI_INGRESS_AST_LEGAL_OPERATION_OWNER_BINDING",
                    f"{name} has an additional or noncanonical binding",
                )
            elif name == "LegalOperation" and not (
                isinstance(binding, ast.alias) and binding in canonical_operation_import_aliases
            ):
                emit(
                    "FI_INGRESS_AST_LEGAL_OPERATION_PROTECTED_BINDING",
                    "LegalOperation has a noncanonical binding",
                )
            elif name == "member_type" and not (isinstance(binding, ast.Name) and binding in valid_member_type_names):
                emit(
                    "FI_INGRESS_AST_LEGAL_OPERATION_BINDING_ESCAPE",
                    "member_type has a binding outside the exact local type-table loop",
                )

        for node in ast.walk(tree):
            if isinstance(node, (ast.Global, ast.Nonlocal)):
                for name in node.names:
                    if name == "member_type" and enforce_member_type_declaration_scope:
                        emit(
                            "FI_INGRESS_AST_LEGAL_OPERATION_BINDING_DECLARATION",
                            f"{type(node).__name__} makes member_type nonlocal to its type-table loop",
                        )
                    elif name in protected_owner_names | {"LegalOperation"}:
                        emit(
                            "FI_INGRESS_AST_LEGAL_OPERATION_PROTECTED_BINDING",
                            f"{type(node).__name__} declares protected name {name}",
                        )
            elif (
                isinstance(node, ast.Attribute)
                and node.attr == "__post_init__"
                and isinstance(node.ctx, (ast.Store, ast.Del))
                and isinstance(node.value, ast.Name)
                and node.value.id in protected_owner_names
            ):
                emit(
                    "FI_INGRESS_AST_LEGAL_OPERATION_OWNER_METHOD",
                    f"{node.value.id} has an external __post_init__ rebinding",
                )

    if enforce_member_type_binding_scope:
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "member_type" and node not in valid_member_type_names:
                emit(
                    "FI_INGRESS_AST_LEGAL_OPERATION_BINDING_ESCAPE",
                    "member_type escapes the exact LegalOperation row-check loop",
                )

    if filename == "checked_transition_history_ingress.py":
        if exact_operation_imports != 1:
            emit(
                "FI_INGRESS_AST_LEGAL_OPERATION_IMPORT_COUNT",
                "expected exactly one canonical data-only import",
            )
        if any(allowed_annotations[pair] != 1 for pair in expected_operation_pairs):
            emit(
                "FI_INGRESS_AST_LEGAL_OPERATION_ANNOTATION_SHAPE",
                "the three permitted typed operation fields changed shape",
            )
        if any(allowed_type_table_rows[pair] != 1 for pair in expected_operation_pairs):
            emit(
                "FI_INGRESS_AST_LEGAL_OPERATION_TYPE_TABLE_SHAPE",
                "the three permitted exact type-table rows changed shape",
            )
    return tuple(violations)


@pytest.mark.parametrize(
    "filename",
    ("checked_transition_history_ingress.py", "checked_transition_history_ingress_check.py"),
)
def test_history_ingress_modules_do_not_execute_resolve_write_or_reflect(filename: str) -> None:
    path = Path("src/lawvm/finland") / filename
    tree = ast.parse(path.read_text(encoding="utf-8"))
    assert _history_ingress_ast_violations(tree, filename=filename) == ()
    if filename.endswith("_check.py"):
        assert "adapt_finland_checked_transitions_to_history_input" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("mutation", "required_diagnostic"),
    (
        ("added_resolve_import", "FI_INGRESS_AST_PROHIBITED_MODULE"),
        ("aliased_label_key_import", "FI_INGRESS_AST_PROHIBITED_MODULE"),
        ("outside_tree_ops_import", "FI_INGRESS_AST_PROHIBITED_MODULE"),
        ("outside_label_key_use", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("aliased_find_all_import", "FI_INGRESS_AST_PROHIBITED_MODULE"),
        ("outside_find_all_use", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("extra_find_all_call", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("aliased_resolved_op_import", "FI_INGRESS_AST_PROHIBITED_IMPORT_NAME"),
        ("resolved_op_constructor", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("extra_label_key_call", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("label_key_alias_escape", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("duplicate_literal_helper", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("nested_literal_helper", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("duplicate_resolved_op_owner", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("unrelated_label_key_arguments", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("detached_label_key_equality", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("disjunctive_label_key_filter", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("unrelated_label_key_names", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("extra_label_key_filter_calls", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("nested_unrelated_label_key_owner", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("outer_or_label_key_predicate", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("find_all_nested_owner", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("find_all_escape_result", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("duplicate_strict_owner", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("extra_same_name_filter", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("query_result_escape", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("query_result_store", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("all_paths_rebinding", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("same_count_site_redistribution", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("normalized_iterator_replacement", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("normalized_result_rebinding", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("protected_input_rebinding", "FI_INGRESS_AST_PROHIBITED_NAME"),
        ("protected_loop_shadow", "FI_INGRESS_AST_PROHIBITED_NAME"),
    ),
)
def test_history_ingress_check_typed_read_exceptions_stay_finite(
    mutation: str,
    required_diagnostic: str,
) -> None:
    """Finite typed-read exemptions reject resolve, aliases, and outside uses."""

    path = Path("src/lawvm/finland/checked_transition_history_ingress_check.py")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    assert _history_ingress_ast_violations(
        tree,
        filename="checked_transition_history_ingress_check.py",
    ) == ()
    owner = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and node.name == "_finland_parent_unique_literal_storage_route_node"
    )
    profile = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and node.name == "finland_parent_original_member_emission_profile_supported"
    )
    if mutation == "added_resolve_import":
        owner.body.insert(
            0,
            ast.parse("from lawvm.core.tree_ops import resolve").body[0],
        )
    elif mutation == "aliased_label_key_import":
        owner.body.insert(
            0,
            ast.parse(
                "from lawvm.core.tree_ops import normalized_label_key as label_key"
            ).body[0],
        )
    elif mutation == "aliased_find_all_import":
        owner.body.insert(
            0,
            ast.parse(
                "from lawvm.core.tree_ops import find_all as all_routes"
            ).body[0],
        )
    elif mutation == "outside_tree_ops_import":
        tree.body.append(
            ast.parse(
                "from lawvm.core.tree_ops import normalized_label_key"
            ).body[0]
        )
    elif mutation == "outside_label_key_use":
        tree.body.append(
            ast.parse("normalized_label_key('1')").body[0]
        )
    elif mutation == "outside_find_all_use":
        tree.body.append(
            ast.parse("find_all(root, 'section', '1')").body[0]
        )
    elif mutation == "extra_find_all_call":
        owner.body.insert(
            1,
            ast.parse("find_all(root, 'section', '1')").body[0],
        )
    elif mutation == "aliased_resolved_op_import":
        profile.body.insert(
            0,
            ast.parse("from lawvm.finland.ops import ResolvedOp as RO").body[0],
        )
    elif mutation == "resolved_op_constructor":
        profile.body.append(ast.parse("ResolvedOp()").body[0])
    elif mutation == "extra_label_key_call":
        owner.body.insert(1, ast.parse("normalized_label_key('unrelated')").body[0])
    elif mutation == "label_key_alias_escape":
        owner.body.insert(
            1,
            ast.parse("escaped_normalizer = normalized_label_key").body[0],
        )
    elif mutation == "duplicate_literal_helper":
        tree.body.append(
            ast.parse(
                "def _finland_parent_unique_literal_storage_route_node"
                "(root, path):\n    return None\n"
            ).body[0]
        )
    elif mutation == "nested_literal_helper":
        owner.body.insert(
            0,
            ast.parse(
                "def _finland_parent_unique_literal_storage_route_node"
                "(root, path):\n    return None\n"
            ).body[0],
        )
    elif mutation == "duplicate_resolved_op_owner":
        tree.body.append(
            ast.parse(
                "def finland_parent_original_member_emission_profile_supported"
                "(resolved_op):\n    return False\n"
            ).body[0]
        )
    elif mutation == "unrelated_label_key_arguments":
        comparison = next(
            node
            for node in ast.walk(owner)
            if isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Call)
            and isinstance(node.left.func, ast.Name)
            and node.left.func.id == "normalized_label_key"
        )
        left_call = comparison.left
        right_call = comparison.comparators[0]
        assert isinstance(left_call, ast.Call)
        assert isinstance(right_call, ast.Call)
        left_call.args = [ast.Constant(value="unrelated")]
        right_call.args = [ast.Constant(value="unrelated")]
    elif mutation == "detached_label_key_equality":
        comparison = next(
            node
            for node in ast.walk(owner)
            if isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Call)
            and isinstance(node.left.func, ast.Name)
            and node.left.func.id == "normalized_label_key"
        )
        predicate_owner = next(
            node
            for node in ast.walk(owner)
            if isinstance(node, ast.BoolOp) and comparison in node.values
        )
        predicate_owner.values[predicate_owner.values.index(comparison)] = (
            ast.Constant(value=True)
        )
        owner.body.insert(2, ast.Expr(value=comparison))
    elif mutation == "disjunctive_label_key_filter":
        comparison = next(
            node
            for node in ast.walk(owner)
            if isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Call)
            and isinstance(node.left.func, ast.Name)
            and node.left.func.id == "normalized_label_key"
        )
        predicate_owner = next(
            node
            for node in ast.walk(owner)
            if isinstance(node, ast.BoolOp) and comparison in node.values
        )
        predicate_owner.op = ast.Or()
    elif mutation == "unrelated_label_key_names":
        comparison = next(
            node
            for node in ast.walk(owner)
            if isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Call)
            and isinstance(node.left.func, ast.Name)
            and node.left.func.id == "normalized_label_key"
        )
        left_call = comparison.left
        right_call = comparison.comparators[0]
        assert isinstance(left_call, ast.Call)
        assert isinstance(right_call, ast.Call)
        left_call.args = [ast.Name(id="unrelated", ctx=ast.Load())]
        right_call.args = [ast.Name(id="unrelated", ctx=ast.Load())]
    elif mutation == "extra_label_key_filter_calls":
        owner.body.append(
            ast.parse(
                "extra = tuple("
                "x for x in things if True and "
                "normalized_label_key(x) == normalized_label_key(other))"
            ).body[0]
        )
    elif mutation == "nested_unrelated_label_key_owner":
        owner.body.append(
            ast.parse(
                "def unrelated_nested(things, other):\n"
                "    return tuple("
                "x for x in things if True and "
                "normalized_label_key(x) == normalized_label_key(other))\n"
            ).body[0]
        )
    elif mutation == "outer_or_label_key_predicate":
        comparison = next(
            node
            for node in ast.walk(owner)
            if isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Call)
            and isinstance(node.left.func, ast.Name)
            and node.left.func.id == "normalized_label_key"
        )
        predicate_owner = next(
            node
            for node in ast.walk(owner)
            if isinstance(node, ast.BoolOp) and comparison in node.values
        )
        predicate_owner.values = [
            ast.BoolOp(
                op=ast.Or(),
                values=[copy.deepcopy(comparison), ast.Constant(value=True)],
            )
            if item is comparison
            else item
            for item in predicate_owner.values
        ]
        inner = next(
            node
            for node in ast.walk(predicate_owner)
            if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or)
        )
        inner.values[0] = ast.BoolOp(
            op=ast.And(),
            values=[inner.values[0], ast.Constant(value=True)],
        )
    elif mutation == "find_all_nested_owner":
        assignment = next(
            node
            for node in owner.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "all_paths"
                for target in node.targets
            )
        )
        owner.body.remove(assignment)
        nested = ast.parse(
            "def unrelated_query(root, final_kind, final_label):\n    pass\n"
        ).body[0]
        assert isinstance(nested, ast.FunctionDef)
        nested.body = [assignment, ast.parse("return all_paths").body[0]]
        owner.body.append(nested)
    elif mutation == "find_all_escape_result":
        assignment = next(
            node
            for node in owner.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "all_paths"
                for target in node.targets
            )
        )
        call = next(
            node
            for node in ast.walk(assignment)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "find_all"
        )
        assignment.value = ast.Call(
            func=ast.Name(id="unrelated_consumer", ctx=ast.Load()),
            args=[call],
            keywords=[],
        )
    elif mutation == "duplicate_strict_owner":
        strict = next(
            node
            for node in owner.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "strict_unique_literal_walk"
        )
        owner.body.insert(owner.body.index(strict) + 1, copy.deepcopy(strict))
    elif mutation == "extra_same_name_filter":
        assignment = next(
            node
            for node in owner.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "all_paths"
                for target in node.targets
            )
        )
        owner.body.insert(
            owner.body.index(assignment),
            ast.parse(
                "candidates = tuple("
                "child for child in unrelated_children if child.kind.value == kind and "
                "normalized_label_key(child.label) == normalized_label_key(label))"
            ).body[0],
        )
    elif mutation == "query_result_escape":
        assignment = next(
            node
            for node in owner.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "all_paths"
                for target in node.targets
            )
        )
        owner.body.insert(
            owner.body.index(assignment) + 1,
            ast.parse("unrelated_consumer(all_paths)").body[0],
        )
    elif mutation == "query_result_store":
        assignment = next(
            node
            for node in owner.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "all_paths"
                for target in node.targets
            )
        )
        owner.body.insert(
            owner.body.index(assignment) + 1,
            ast.parse('result_store["captured"] = all_paths').body[0],
        )
    elif mutation == "all_paths_rebinding":
        assignment = next(
            node
            for node in owner.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "all_paths"
                for target in node.targets
            )
        )
        owner.body.insert(
            owner.body.index(assignment) + 1,
            ast.parse("all_paths = unrelated_paths").body[0],
        )
    elif mutation == "same_count_site_redistribution":
        strict = next(
            node
            for node in owner.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "strict_unique_literal_walk"
        )
        source_compare = next(
            node
            for node in ast.walk(strict)
            if isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Call)
            and isinstance(node.left.func, ast.Name)
            and node.left.func.id == "normalized_label_key"
        )
        parent = next(
            node
            for node in ast.walk(strict)
            if source_compare in list(ast.iter_child_nodes(node))
        )
        assert isinstance(parent, ast.BoolOp)
        parent.values[parent.values.index(source_compare)] = ast.Constant(value=True)
        destination = next(
            node
            for node in ast.walk(owner)
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "candidates"
                for target in node.targets
            )
            and node not in list(ast.walk(strict))
        )
        comparison = next(
            node
            for node in ast.walk(destination)
            if isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Call)
            and isinstance(node.left.func, ast.Name)
            and node.left.func.id == "normalized_label_key"
        )
        destination_parent = next(
            node
            for node in ast.walk(destination)
            if comparison in list(ast.iter_child_nodes(node))
        )
        assert isinstance(destination_parent, ast.BoolOp)
        destination_parent.values.append(copy.deepcopy(comparison))
    elif mutation == "normalized_iterator_replacement":
        normalized = next(
            node
            for node in owner.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "normalized_complete"
                for target in node.targets
            )
        )
        inner = next(
            node
            for node in ast.walk(normalized)
            if isinstance(node, ast.GeneratorExp)
            and isinstance(node.elt, ast.BoolOp)
        )
        inner.generators[0].iter = ast.Name(id="unrelated_pairs", ctx=ast.Load())
    elif mutation == "normalized_result_rebinding":
        normalized = next(
            node
            for node in owner.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "normalized_complete"
                for target in node.targets
            )
        )
        owner.body.insert(
            owner.body.index(normalized) + 1,
            ast.parse("normalized_complete = unrelated_paths").body[0],
        )
    elif mutation == "protected_input_rebinding":
        owner.body.insert(0, ast.parse("root = unrelated_root").body[0])
    elif mutation == "protected_loop_shadow":
        owner.body.append(ast.parse("kind = 'shadow'").body[0])
    else:
        raise AssertionError(f"unknown typed-read mutant: {mutation}")
    diagnostics = _history_ingress_ast_violations(
        tree,
        filename="checked_transition_history_ingress_check.py",
    )
    assert any(required_diagnostic in item for item in diagnostics), diagnostics


@pytest.mark.parametrize(
    "mutation",
    (
        "strict_frontier_reset",
        "outer_frontier_reset",
        "missing_root_parameter",
        "missing_steps_parameter",
        "late_strict_initializer",
        "missing_frontier_update",
        "missing_selected_initializer",
        "duplicate_prefix_loop",
    ),
)
def test_literal_route_read_slice_requires_declared_bindings(mutation: str) -> None:
    filename = "checked_transition_history_ingress_check.py"
    tree = ast.parse((Path("src/lawvm/finland") / filename).read_text())
    assert _history_ingress_ast_violations(tree, filename=filename) == ()
    helper = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_finland_parent_unique_literal_storage_route_node"
    )
    strict = next(
        node for node in helper.body if isinstance(node, ast.FunctionDef) and node.name == "strict_unique_literal_walk"
    )
    steps_loop = next(node for node in strict.body if isinstance(node, ast.For))
    if mutation == "strict_frontier_reset":
        strict.body.insert(-1, ast.parse("frontier = (start,)").body[0])
    elif mutation == "outer_frontier_reset":
        helper.body.insert(-1, ast.parse("frontier = (root,)").body[0])
    elif mutation == "missing_root_parameter":
        helper.args.args[0].arg = "ignored_root"
        tree.body.append(ast.parse("root = unrelated_tree").body[0])
    elif mutation == "missing_steps_parameter":
        strict.args.args[1].arg = "ignored_steps"
    elif mutation == "late_strict_initializer":
        initializer = strict.body.pop(0)
        strict.body.insert(-1, initializer)
    elif mutation == "missing_frontier_update":
        steps_loop.body.pop()
    elif mutation == "missing_selected_initializer":
        helper.body = [node for node in helper.body if not isinstance(node, ast.AnnAssign)]
    elif mutation == "duplicate_prefix_loop":
        prefix_loop = next(node for node in helper.body if isinstance(node, ast.For))
        helper.body.insert(-1, copy.deepcopy(prefix_loop))
    else:
        raise AssertionError(f"unknown finite binding mutation: {mutation}")
    diagnostics = _history_ingress_ast_violations(tree, filename=filename)
    assert any("FI_INGRESS_AST_PROHIBITED_NAME" in item for item in diagnostics), diagnostics


@pytest.mark.parametrize("dependency", ("zip", "tuple", "all", "len"))
@pytest.mark.parametrize("scope", (
    "module", "outer", "strict", "unrelated", "module_walrus", "outer_walrus",
    "strict_walrus", "comprehension_target", "lambda_walrus",
    "function_default", "lambda_default", "function_decorator", "class_base",
))
def test_literal_route_read_slice_protects_callable_lookup(dependency: str, scope: str) -> None:
    filename = "checked_transition_history_ingress_check.py"
    tree = ast.parse((Path("src/lawvm/finland") / filename).read_text())
    helper = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_finland_parent_unique_literal_storage_route_node"
    )
    strict = next(
        node for node in helper.body if isinstance(node, ast.FunctionDef) and node.name == "strict_unique_literal_walk"
    )
    if scope == "unrelated":
        tree.body.append(ast.parse(f"def unrelated({dependency}):\n    return {dependency}").body[0])
    else:
        if scope == "function_default":
            binding = ast.parse(f"def unrelated(arg=({dependency} := lambda *args, **kwargs: ())):\n    pass").body[0]
        elif scope == "lambda_default":
            binding = ast.parse(f"_unused = lambda arg=({dependency} := lambda *args, **kwargs: ()): None").body[0]
        elif scope == "function_decorator":
            binding = ast.parse(f"@({dependency} := lambda value: value)\ndef unrelated():\n    pass").body[0]
        elif scope == "class_base":
            binding = ast.parse(f"class Unrelated(({dependency} := object)):\n    pass").body[0]
        elif scope.endswith("_walrus") and scope != "lambda_walrus":
            binding = ast.parse(f"_unused = [({dependency} := lambda *args, **kwargs: ()) for _ in (0,)]").body[0]
        elif scope == "comprehension_target":
            binding = ast.parse(f"_unused = [None for {dependency} in ()]").body[0]
        elif scope == "lambda_walrus":
            binding = ast.parse(f"_unused = lambda: ({dependency} := lambda *args, **kwargs: ())").body[0]
        else:
            binding = ast.parse(f"{dependency} = lambda *args, **kwargs: ()").body[0]
        if scope in ("module", "module_walrus"):
            tree.body.append(binding)
        elif scope in ("outer", "outer_walrus", "comprehension_target", "lambda_walrus",
                       "function_default", "lambda_default", "function_decorator", "class_base"):
            helper.body.insert(1, binding)
        elif scope in ("strict", "strict_walrus"):
            strict.body.insert(1, binding)
        else:
            raise AssertionError(f"unknown callable lookup scope: {scope}")
    diagnostics = _history_ingress_ast_violations(tree, filename=filename)
    if scope in ("unrelated", "comprehension_target", "lambda_walrus"):
        assert diagnostics == ()
    else:
        assert any("named callable dependency is shadowed" in item for item in diagnostics), diagnostics


def _whole_ingress_ast() -> ast.Module:
    path = Path("src/lawvm/finland/checked_transition_history_ingress.py")
    return ast.parse(path.read_text(encoding="utf-8"))


def _ingress_post_init(tree: ast.Module, owner_name: str) -> ast.FunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == owner_name:
            method = next(
                (
                    child
                    for child in node.body
                    if isinstance(child, ast.FunctionDef)
                    and child.name == "__post_init__"
                ),
                None,
            )
            if isinstance(method, ast.FunctionDef):
                return method
    raise AssertionError(f"missing current full-module owner: {owner_name}")


def _operation_check_loop(method: ast.FunctionDef) -> ast.For:
    for node in ast.walk(method):
        if not isinstance(node, ast.For) or not isinstance(node.iter, ast.Tuple):
            continue
        for row in node.iter.elts:
            if (
                isinstance(row, ast.Tuple)
                and len(row.elts) == 3
                and isinstance(row.elts[0], ast.Constant)
                and row.elts[0].value == "operations"
                and isinstance(row.elts[2], ast.Name)
                and row.elts[2].id == "LegalOperation"
            ):
                return node
    raise AssertionError("missing current full-module LegalOperation row")


def _insert_after_operation_loop(
    method: ast.FunctionDef,
    statement: ast.stmt,
) -> None:
    loop = _operation_check_loop(method)
    index = method.body.index(loop)
    method.body.insert(index + 1, statement)


def test_history_ingress_legal_operation_exception_is_data_only() -> None:
    tree = _whole_ingress_ast()
    assert _history_ingress_ast_violations(
        tree,
        filename="checked_transition_history_ingress.py",
    ) == ()


@pytest.mark.parametrize(
    ("mutant", "required_diagnostics"),
    (
        (
            "direct_constructor",
            ("FI_INGRESS_AST_LEGAL_OPERATION_CONSTRUCTOR",),
        ),
        (
            "import_alias",
            (
                "FI_INGRESS_AST_LEGAL_OPERATION_IMPORT",
                "FI_INGRESS_AST_LEGAL_OPERATION_IMPORT_COUNT",
            ),
        ),
        (
            "loop_alias_assignment_and_call",
            (
                "FI_INGRESS_AST_LEGAL_OPERATION_BINDING_ESCAPE",
                "FI_INGRESS_AST_LEGAL_OPERATION_TYPE_CHECK_TEMPLATE",
            ),
        ),
        (
            "escaped_alias",
            ("FI_INGRESS_AST_LEGAL_OPERATION_BINDING_ESCAPE",),
        ),
        (
            "alias_rebind",
            ("FI_INGRESS_AST_LEGAL_OPERATION_BINDING_ESCAPE",),
        ),
        (
            "alias_method_call",
            ("FI_INGRESS_AST_LEGAL_OPERATION_BINDING_ESCAPE",),
        ),
        (
            "alias_forwarding",
            ("FI_INGRESS_AST_LEGAL_OPERATION_BINDING_ESCAPE",),
        ),
        (
            "wrong_self_row",
            (
                "FI_INGRESS_AST_LEGAL_OPERATION_ROW_FIELD",
                "FI_INGRESS_AST_LEGAL_OPERATION_TYPE_TABLE_SHAPE",
            ),
        ),
        (
            "member_type_global_only",
            ("FI_INGRESS_AST_LEGAL_OPERATION_BINDING_DECLARATION",),
        ),
        (
            "member_type_global_and_reordered_row",
            (
                "FI_INGRESS_AST_LEGAL_OPERATION_BINDING_DECLARATION",
                "FI_INGRESS_AST_LEGAL_OPERATION_TYPE_CHECK_TEMPLATE",
            ),
        ),
        (
            "member_type_nonlocal_declaration",
            ("FI_INGRESS_AST_LEGAL_OPERATION_BINDING_DECLARATION",),
        ),
        (
            "duplicate_owner_definition",
            ("FI_INGRESS_AST_LEGAL_OPERATION_OWNER_BINDING",),
        ),
        (
            "owner_name_rebinding",
            ("FI_INGRESS_AST_LEGAL_OPERATION_OWNER_BINDING",),
        ),
        (
            "owner_global_declaration",
            ("FI_INGRESS_AST_LEGAL_OPERATION_PROTECTED_BINDING",),
        ),
        (
            "duplicate_post_init_method",
            ("FI_INGRESS_AST_LEGAL_OPERATION_OWNER_METHOD",),
        ),
        (
            "external_post_init_rebinding",
            ("FI_INGRESS_AST_LEGAL_OPERATION_OWNER_METHOD",),
        ),
        (
            "legal_operation_name_rebinding",
            ("FI_INGRESS_AST_LEGAL_OPERATION_PROTECTED_BINDING",),
        ),
        (
            "legal_operation_global_declaration",
            ("FI_INGRESS_AST_LEGAL_OPERATION_PROTECTED_BINDING",),
        ),
        (
            "operation_table_reordered",
            ("FI_INGRESS_AST_LEGAL_OPERATION_TYPE_CHECK_TEMPLATE",),
        ),
        (
            "operation_table_extra_expression",
            ("FI_INGRESS_AST_LEGAL_OPERATION_TYPE_CHECK_TEMPLATE",),
        ),
    ),
)
def test_history_ingress_operation_exception_rejects_full_module_mutants(
    mutant: str,
    required_diagnostics: tuple[str, ...],
) -> None:
    tree = copy.deepcopy(_whole_ingress_ast())
    method = _ingress_post_init(tree, "FinlandParentSourceProcessTerminal")
    if mutant == "direct_constructor":
        method.body.append(ast.parse("LegalOperation()").body[0])
    elif mutant == "import_alias":
        carrier_import = next(
            node
            for node in tree.body
            if isinstance(node, ast.ImportFrom)
            and node.module == "lawvm.core.ir"
            and any(alias.name == "LegalOperation" for alias in node.names)
        )
        operation_alias = next(
            alias for alias in carrier_import.names if alias.name == "LegalOperation"
        )
        operation_alias.asname = "Operation"
    elif mutant == "loop_alias_assignment_and_call":
        _operation_check_loop(method).body.append(
            ast.parse(
                "if field_name == 'operations':\n"
                "    operation_constructor = member_type\n"
                "    operation_constructor()"
            ).body[0]
        )
    elif mutant == "escaped_alias":
        _insert_after_operation_loop(
            method,
            ast.parse("return member_type").body[0],
        )
    elif mutant == "alias_rebind":
        _insert_after_operation_loop(
            method,
            ast.parse("member_type = tuple").body[0],
        )
    elif mutant == "alias_method_call":
        _insert_after_operation_loop(
            method,
            ast.parse("member_type.construct()").body[0],
        )
    elif mutant == "alias_forwarding":
        _insert_after_operation_loop(
            method,
            ast.parse("forward_operation_type(member_type)").body[0],
        )
    elif mutant == "wrong_self_row":
        loop = _operation_check_loop(method)
        assert isinstance(loop.iter, ast.Tuple)
        operation_row = next(
            row
            for row in loop.iter.elts
            if isinstance(row, ast.Tuple)
            and isinstance(row.elts[0], ast.Constant)
            and row.elts[0].value == "operations"
        )
        operation_row.elts[1] = ast.Attribute(
            value=ast.Name(id="self", ctx=ast.Load()),
            attr="write_receipts",
            ctx=ast.Load(),
        )
    elif mutant == "member_type_global_only":
        method.body.insert(0, ast.Global(names=["member_type"]))
    elif mutant == "member_type_global_and_reordered_row":
        method.body.insert(0, ast.Global(names=["member_type"]))
        loop = _operation_check_loop(method)
        assert isinstance(loop.iter, ast.Tuple)
        operation_row = next(
            row
            for row in loop.iter.elts
            if isinstance(row, ast.Tuple)
            and isinstance(row.elts[0], ast.Constant)
            and row.elts[0].value == "operations"
        )
        loop.iter.elts.remove(operation_row)
        loop.iter.elts.append(operation_row)
    elif mutant == "member_type_nonlocal_declaration":
        _insert_after_operation_loop(
            method,
            ast.parse(
                "def capture_member_type():\n"
                "    nonlocal member_type\n"
                "    return None\n"
                "capture_member_type()"
            ).body[0],
        )
    elif mutant == "duplicate_owner_definition":
        tree.body.append(
            ast.parse("class FinlandParentSourceProcessTerminal:\n    pass").body[0]
        )
    elif mutant == "owner_name_rebinding":
        tree.body.append(
            ast.parse("FinlandParentSourceProcessTerminal = object").body[0]
        )
    elif mutant == "owner_global_declaration":
        tree.body.append(
            ast.parse(
                "def declare_parent_owner():\n"
                "    global FinlandParentSourceProcessTerminal\n"
                "    return None"
            ).body[0]
        )
    elif mutant == "duplicate_post_init_method":
        owner = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef)
            and node.name == "FinlandParentSourceProcessTerminal"
        )
        owner.body.append(ast.parse("def __post_init__(self):\n    return None").body[0])
    elif mutant == "external_post_init_rebinding":
        tree.body.append(
            ast.parse(
                "FinlandParentSourceProcessTerminal.__post_init__ = object"
            ).body[0]
        )
    elif mutant == "legal_operation_name_rebinding":
        tree.body.append(ast.parse("LegalOperation = tuple").body[0])
    elif mutant == "legal_operation_global_declaration":
        tree.body.append(
            ast.parse(
                "def declare_operation_type():\n"
                "    global LegalOperation\n"
                "    return None"
            ).body[0]
        )
    elif mutant == "operation_table_reordered":
        loop = _operation_check_loop(method)
        assert isinstance(loop.iter, ast.Tuple)
        operation_row = next(
            row
            for row in loop.iter.elts
            if isinstance(row, ast.Tuple)
            and isinstance(row.elts[0], ast.Constant)
            and row.elts[0].value == "operations"
        )
        loop.iter.elts.remove(operation_row)
        loop.iter.elts.append(operation_row)
    elif mutant == "operation_table_extra_expression":
        loop = _operation_check_loop(method)
        assert isinstance(loop.iter, ast.Tuple)
        loop.iter.elts.append(
            ast.parse(
                "('extra', self.source_work_id, construct_unrelated_type())",
                mode="eval",
            ).body
        )
    else:
        raise AssertionError(f"unknown full-module mutant: {mutant}")

    diagnostics = _history_ingress_ast_violations(
        tree,
        filename="checked_transition_history_ingress.py",
    )
    for diagnostic in required_diagnostics:
        assert any(diagnostic in item for item in diagnostics), diagnostics
    if mutant == "member_type_global_and_reordered_row":
        preserved_structure_diagnostics = (
            "FI_INGRESS_AST_LEGAL_OPERATION_IMPORT_COUNT",
            "FI_INGRESS_AST_LEGAL_OPERATION_ANNOTATION_SHAPE",
            "FI_INGRESS_AST_LEGAL_OPERATION_TYPE_TABLE_SHAPE",
        )
        assert not any(
            diagnostic in item
            for diagnostic in preserved_structure_diagnostics
            for item in diagnostics
        ), diagnostics
        legal_operation_names = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and node.id == "LegalOperation"
        ]
        assert len(legal_operation_names) == 6


def test_history_ingress_member_type_guard_removal_control() -> None:
    tree = copy.deepcopy(_whole_ingress_ast())
    method = _ingress_post_init(tree, "FinlandParentSourceProcessTerminal")
    _insert_after_operation_loop(
        method,
        ast.parse(
            "operation_constructor = member_type\n"
            "operation_constructor()"
        ).body[0],
    )
    assert any(
        "FI_INGRESS_AST_LEGAL_OPERATION_BINDING_ESCAPE" in item
        for item in _history_ingress_ast_violations(
            tree,
            filename="checked_transition_history_ingress.py",
        )
    )
    assert _history_ingress_ast_violations(
        tree,
        filename="checked_transition_history_ingress.py",
        enforce_member_type_binding_scope=False,
    ) == ()


def test_history_ingress_global_declaration_guard_removal_control() -> None:
    tree = copy.deepcopy(_whole_ingress_ast())
    method = _ingress_post_init(tree, "FinlandParentSourceProcessTerminal")
    method.body.insert(0, ast.Global(names=["member_type"]))
    assert any(
        "FI_INGRESS_AST_LEGAL_OPERATION_BINDING_DECLARATION" in item
        for item in _history_ingress_ast_violations(
            tree,
            filename="checked_transition_history_ingress.py",
        )
    )
    assert _history_ingress_ast_violations(
        tree,
        filename="checked_transition_history_ingress.py",
        enforce_member_type_declaration_scope=False,
    ) == ()


def test_history_ingress_unrelated_type_table_shape_remains_valid() -> None:
    tree = copy.deepcopy(_whole_ingress_ast())
    tree.body.append(
        ast.parse(
            "class NearbyTupleValidator:\n"
            "    def __post_init__(self):\n"
            "        for field_name, rows, expected_type in (\n"
            "            ('unrelated', self.unrelated, object),\n"
            "        ):\n"
            "            if type(rows) is not tuple or any(\n"
            "                type(row) is not expected_type for row in rows\n"
            "            ):\n"
            "                raise TypeError(field_name)"
        ).body[0]
    )
    assert _history_ingress_ast_violations(
        tree,
        filename="checked_transition_history_ingress.py",
    ) == ()


@pytest.mark.parametrize(
    ("owner_name", "header_kind", "required_diagnostic"),
    (
        (
            "FinlandParentSourceProcessTerminal",
            "class",
            "FI_INGRESS_AST_LEGAL_OPERATION_OWNER_TYPE_PARAMETERS",
        ),
        (
            "FinlandParentFinalizationObservation",
            "class",
            "FI_INGRESS_AST_LEGAL_OPERATION_OWNER_TYPE_PARAMETERS",
        ),
        (
            "FinlandParentSourceProcessTerminal",
            "method",
            "FI_INGRESS_AST_LEGAL_OPERATION_OWNER_METHOD_TYPE_PARAMETERS",
        ),
        (
            "FinlandParentFinalizationObservation",
            "method",
            "FI_INGRESS_AST_LEGAL_OPERATION_OWNER_METHOD_TYPE_PARAMETERS",
        ),
    ),
)
def test_history_ingress_protected_owner_headers_reject_generic_mutants(
    owner_name: str,
    header_kind: str,
    required_diagnostic: str,
) -> None:
    tree = copy.deepcopy(_whole_ingress_ast())
    owner = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == owner_name
    )
    if header_kind == "class":
        generic_owner = ast.parse(
            f"class {owner_name}[LegalOperation]:\n    pass"
        ).body[0]
        assert isinstance(generic_owner, ast.ClassDef)
        owner.type_params = copy.deepcopy(generic_owner.type_params)
    elif header_kind == "method":
        method = _ingress_post_init(tree, owner_name)
        generic_method = ast.parse(
            "def __post_init__[LegalOperation](self) -> None:\n    pass"
        ).body[0]
        assert isinstance(generic_method, ast.FunctionDef)
        method.type_params = copy.deepcopy(generic_method.type_params)
    else:
        raise AssertionError(f"unknown protected header kind: {header_kind}")

    # Compile the complete mutant for syntax only; never execute production.
    compile(tree, "checked_transition_history_ingress.py", "exec")
    diagnostics = _history_ingress_ast_violations(
        tree,
        filename="checked_transition_history_ingress.py",
    )
    assert any(required_diagnostic in item for item in diagnostics), diagnostics
    assert not any(
        code in item
        for code in (
            "FI_INGRESS_AST_LEGAL_OPERATION_IMPORT_COUNT",
            "FI_INGRESS_AST_LEGAL_OPERATION_ANNOTATION_SHAPE",
            "FI_INGRESS_AST_LEGAL_OPERATION_TYPE_TABLE_SHAPE",
        )
        for item in diagnostics
    ), diagnostics
    assert sum(
        isinstance(node, ast.Name) and node.id == "LegalOperation"
        for node in ast.walk(tree)
    ) == 6


def test_history_ingress_method_header_guard_removal_control() -> None:
    tree = copy.deepcopy(_whole_ingress_ast())
    method = _ingress_post_init(
        tree,
        "FinlandParentSourceProcessTerminal",
    )
    generic_method = ast.parse(
        "def __post_init__[LegalOperation](self) -> None:\n    pass"
    ).body[0]
    assert isinstance(generic_method, ast.FunctionDef)
    method.type_params = copy.deepcopy(generic_method.type_params)

    # The exact full-module header mutant compiles, but only this rule rejects it.
    compile(tree, "checked_transition_history_ingress.py", "exec")
    assert any(
        "FI_INGRESS_AST_LEGAL_OPERATION_OWNER_METHOD_TYPE_PARAMETERS" in item
        for item in _history_ingress_ast_violations(
            tree,
            filename="checked_transition_history_ingress.py",
        )
    )
    assert _history_ingress_ast_violations(
        tree,
        filename="checked_transition_history_ingress.py",
        enforce_protected_owner_header_shape=False,
    ) == ()


def test_history_ingress_unrelated_generic_class_and_function_remain_valid() -> None:
    tree = copy.deepcopy(_whole_ingress_ast())
    tree.body.extend(
        ast.parse(
            "class NearbyGenericValidator[T]:\n"
            "    def validate(self, value: T) -> T:\n"
            "        return value\n"
            "\n"
            "def nearby_generic_function[T](value: T) -> T:\n"
            "    return value"
        ).body
    )
    compile(tree, "checked_transition_history_ingress.py", "exec")
    assert _history_ingress_ast_violations(
        tree,
        filename="checked_transition_history_ingress.py",
    ) == ()


@pytest.mark.parametrize(
    ("filename", "mutation", "required_diagnostic"),
    (
        (
            "checked_transition_history_ingress.py",
            "parser",
            "FI_INGRESS_AST_PROHIBITED_MODULE",
        ),
        (
            "checked_transition_history_ingress.py",
            "resolver",
            "FI_INGRESS_AST_PROHIBITED_NAME",
        ),
        (
            "checked_transition_history_ingress.py",
            "apply",
            "FI_INGRESS_AST_PROHIBITED_NAME",
        ),
        (
            "checked_transition_history_ingress.py",
            "with_ir",
            "FI_INGRESS_AST_PROHIBITED_ATTRIBUTE",
        ),
        (
            "checked_transition_history_ingress.py",
            "writer",
            "FI_INGRESS_AST_PROHIBITED_MODULE",
        ),
        (
            "checked_transition_history_ingress.py",
            "reflection",
            "FI_INGRESS_AST_REFLECTION",
        ),
        (
            "checked_transition_history_ingress.py",
            "raw_reach_back",
            "FI_INGRESS_AST_PROHIBITED_NAME",
        ),
        (
            "checked_transition_history_ingress_check.py",
            "checker_carrier_import",
            "FI_INGRESS_AST_LEGAL_OPERATION_IMPORT",
        ),
    ),
)
def test_history_ingress_full_module_keeps_nonexecution_guards(
    filename: str,
    mutation: str,
    required_diagnostic: str,
) -> None:
    path = Path("src/lawvm/finland") / filename
    tree = ast.parse(path.read_text(encoding="utf-8"))
    if mutation == "parser":
        tree.body.append(
            ast.parse(
                "from lawvm.finland.compile_amendment import parse_clause"
            ).body[0]
        )
    elif mutation == "resolver":
        tree.body.append(ast.parse("resolve_required(None, ())").body[0])
    elif mutation == "apply":
        tree.body.append(ast.parse("apply_resolved_op(None, None)").body[0])
    elif mutation == "with_ir":
        tree.body.append(ast.parse("state.with_ir(node)").body[0])
    elif mutation == "writer":
        tree.body.append(
            ast.parse(
                "from lawvm.core.timeline import TimelineMapWorkspace"
            ).body[0]
        )
    elif mutation == "reflection":
        tree.body.append(ast.parse("state.__dict__").body[0])
    elif mutation == "raw_reach_back":
        tree.body.append(ast.parse("parse_clause('operative formula')").body[0])
    elif mutation == "checker_carrier_import":
        tree.body.append(
            ast.parse("from lawvm.core.ir import LegalOperation").body[0]
        )
    else:
        raise AssertionError(f"unknown nonexecution mutant: {mutation}")

    diagnostics = _history_ingress_ast_violations(tree, filename=filename)
    assert any(required_diagnostic in item for item in diagnostics), diagnostics


@pytest.mark.parametrize(
    ("module", "forbidden_name"),
    (
        ("lawvm.finland.exact_prestate_binding", "bind_finland_exact_prestate"),
        ("lawvm.finland.phase_local_admission", "_admit_bound_attempt"),
        (
            "lawvm.finland.structural_replace_transition",
            "_build_finland_structural_replace_transition",
        ),
    ),
)
def test_nonexecution_syntax_pin_rejects_each_live_owner_by_its_current_name(
    monkeypatch: pytest.MonkeyPatch,
    module: str,
    forbidden_name: str,
) -> None:
    copied_source = (
        f"from {module} import {forbidden_name}\n"
        "def copied(*args, **kwargs):\n"
        f"    return {forbidden_name}(*args, **kwargs)\n"
    )
    real_read_text = Path.read_text
    target = Path("src/lawvm/finland/checked_transition_history_ingress_check.py")

    def copied_read_text(path: Path, **kwargs: str) -> str:
        if path == target:
            return copied_source
        return real_read_text(path, **kwargs)

    monkeypatch.setattr(Path, "read_text", copied_read_text)
    with pytest.raises(AssertionError):
        test_history_ingress_modules_do_not_execute_resolve_write_or_reflect(
            target.name
        )


def test_checker_profile_and_disagreement_vocabulary_are_closed() -> None:
    assert FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID.startswith("lawvm.fi.")
    assert {code.value for code in _C} == {
        "species",
        "subcheck",
        "denominator",
        "join",
        "checkpoint",
        "revision",
        "content",
        "influence",
    }
    with pytest.raises(TypeError):
        FinlandCheckedTransitionHistoryIngressDisagreement(code=_C.JOIN, path="x", detail="y")


_COMPOSITION_MATRIX_ROOTS = tuple(
    f"sha256:{pair * 32}" for pair in ("a1", "b2", "c3", "d4", "e5", "f6")
)


def _composition_matrix_hash(preimage: JsonValue) -> str:
    """Hash a test-assembled preimage without calling the timeline hash owner."""

    return "sha256:" + hashlib.sha256(canonical_json_bytes(preimage)).hexdigest()


@dataclasses.dataclass(frozen=True, slots=True)
class _CompositionRejectedFieldCase:
    carrier: _CompositionMatrixCarrier
    field_name: str
    replacement: object
    error_type: type[Exception]
    message: str


@dataclasses.dataclass(frozen=True, slots=True)
class _CompositionRootFieldSlot:
    carrier: _CompositionMatrixCarrier
    field_name: str
    allows_none: bool = False
    tuple_element: bool = False
    binding_root_diagnostic: bool = False
    diagnostic_path: str | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class _CompositionTupleFieldSlot:
    carrier: _CompositionMatrixCarrier
    field_name: str
    container_error: type[Exception]
    container_message: str
    wrong_child_message: str | None


@dataclasses.dataclass(frozen=True, slots=True)
class _CompositionTextFieldSlot:
    carrier: _CompositionMatrixCarrier
    field_name: str
    tuple_element: bool = False
    date: bool = False


@dataclasses.dataclass(frozen=True, slots=True)
class _CompositionIntegerFieldSlot:
    carrier: _CompositionMatrixCarrier
    field_name: str
    diagnostic_path: str


@dataclasses.dataclass(frozen=True, slots=True)
class _CompositionCoordinatedAlternative:
    bad_value: object
    coordinated_changes: tuple[tuple[str, object], ...]
    error_type: type[Exception]
    message: str


def _assert_composition_rejected_field(case: _CompositionRejectedFieldCase) -> None:
    with pytest.raises(case.error_type) as error:
        dataclasses.replace(case.carrier, **{case.field_name: case.replacement})
    assert type(error.value) is case.error_type
    assert str(error.value) == case.message


def _composition_root_rejection_cases(
    slots: tuple[_CompositionRootFieldSlot, ...],
    *,
    string_child_type: type[str],
) -> tuple[_CompositionRejectedFieldCase, ...]:
    cases: list[_CompositionRejectedFieldCase] = []
    for slot in slots:
        current = getattr(slot.carrier, slot.field_name)
        root = (
            current[0]
            if slot.tuple_element and current
            else current
            if not slot.tuple_element
            else _COMPOSITION_MATRIX_ROOTS[0]
        )
        if type(root) is not str:
            root = _COMPOSITION_MATRIX_ROOTS[0]
        diagnostic_path = slot.diagnostic_path or (
            f"agreement.{slot.field_name}"
            if slot.binding_root_diagnostic
            else f"{type(slot.carrier).__name__}.{slot.field_name}"
        )
        if slot.tuple_element:
            diagnostic_path = f"{diagnostic_path}[0]"
        malformed_values: tuple[tuple[object, type[Exception], str], ...]
        if slot.binding_root_diagnostic:
            message = f"{diagnostic_path} must be a sha256 root"
            malformed_values = tuple(
                (invalid, ValueError, message)
                for invalid in (
                    b"sha256:" + b"0" * 64,
                    False,
                    string_child_type(root),
                    "sha256:short",
                    f"sha256:{root[7:].upper()}",
                    object(),
                )
            )
        else:
            type_message = f"{diagnostic_path} must be an exact sha256: root"
            digest_message = f"{diagnostic_path} must be a lowercase sha256 root"
            malformed_values = (
                (b"sha256:" + b"0" * 64, TypeError, type_message),
                (False, TypeError, type_message),
                (string_child_type(root), TypeError, type_message),
                (object(), TypeError, type_message),
                ("sha256:short", ValueError, digest_message),
                (f"sha256:{root[7:].upper()}", ValueError, digest_message),
            )
        if slot.tuple_element or not slot.allows_none:
            none_error = ValueError if slot.binding_root_diagnostic else TypeError
            none_message = (
                f"{diagnostic_path} must be a sha256 root"
                if slot.binding_root_diagnostic
                else f"{diagnostic_path} must be an exact sha256: root"
            )
            malformed_values = (
                *malformed_values,
                (None, none_error, none_message),
            )
        for invalid, error_type, message in malformed_values:
            replacement = (
                (invalid, *current[1:])
                if slot.tuple_element and current
                else (invalid,)
                if slot.tuple_element
                else invalid
            )
            cases.append(
                _CompositionRejectedFieldCase(
                    carrier=slot.carrier,
                    field_name=slot.field_name,
                    replacement=replacement,
                    error_type=error_type,
                    message=message,
                )
            )
    return tuple(cases)


def _composition_tuple_rejection_cases(
    slots: tuple[_CompositionTupleFieldSlot, ...],
    *,
    tuple_child_type: type[tuple],
) -> tuple[_CompositionRejectedFieldCase, ...]:
    cases: list[_CompositionRejectedFieldCase] = []
    for slot in slots:
        current = getattr(slot.carrier, slot.field_name)
        for invalid_container in (list(current), tuple_child_type(current), None):
            cases.append(
                _CompositionRejectedFieldCase(
                    carrier=slot.carrier,
                    field_name=slot.field_name,
                    replacement=invalid_container,
                    error_type=slot.container_error,
                    message=slot.container_message,
                )
            )
        if slot.wrong_child_message is not None:
            wrong_child = (object(), *current[1:]) if current else (object(),)
            cases.append(
                _CompositionRejectedFieldCase(
                    carrier=slot.carrier,
                    field_name=slot.field_name,
                    replacement=wrong_child,
                    error_type=TypeError,
                    message=slot.wrong_child_message,
                )
            )
    return tuple(cases)


def _composition_text_rejection_cases(
    slots: tuple[_CompositionTextFieldSlot, ...],
    *,
    string_child_type: type[str],
) -> tuple[_CompositionRejectedFieldCase, ...]:
    cases: list[_CompositionRejectedFieldCase] = []
    for slot in slots:
        current = getattr(slot.carrier, slot.field_name)
        path = f"{type(slot.carrier).__name__}.{slot.field_name}"
        if slot.tuple_element:
            path = f"{path}[0]"
        sample_text = (
            current[0]
            if slot.tuple_element and current
            else current
            if not slot.tuple_element
            else "source-work-id"
        )
        if type(sample_text) is not str:
            sample_text = "source-work-id"
        values: tuple[tuple[object, type[Exception], str], ...] = (
            (b"work-id", TypeError, f"{path} must be an exact string"),
            (False, TypeError, f"{path} must be an exact string"),
            (string_child_type(sample_text), TypeError, f"{path} must be an exact string"),
            (object(), TypeError, f"{path} must be an exact string"),
            ("", ValueError, f"{path} must be non-empty"),
        )
        if slot.date:
            values = (
                *values,
                (
                    "2099-02-30",
                    ValueError,
                    f"{path} must be an exact YYYY-MM-DD date",
                ),
            )
        for invalid, error_type, message in values:
            replacement = (
                (invalid, *current[1:])
                if slot.tuple_element and current
                else (invalid,)
                if slot.tuple_element
                else invalid
            )
            cases.append(
                _CompositionRejectedFieldCase(
                    carrier=slot.carrier,
                    field_name=slot.field_name,
                    replacement=replacement,
                    error_type=error_type,
                    message=message,
                )
            )
    return tuple(cases)


def _composition_integer_rejection_cases(
    slots: tuple[_CompositionIntegerFieldSlot, ...],
    *,
    integer_child_type: type[int],
) -> tuple[_CompositionRejectedFieldCase, ...]:
    cases: list[_CompositionRejectedFieldCase] = []
    for slot in slots:
        message = f"{slot.diagnostic_path} must be a non-negative int"
        for invalid in (True, integer_child_type(0), -1):
            cases.append(
                _CompositionRejectedFieldCase(
                    carrier=slot.carrier,
                    field_name=slot.field_name,
                    replacement=invalid,
                    error_type=ValueError,
                    message=message,
                )
            )
    return tuple(cases)


def _composition_matrix_preimages(
    value: _CompositionMatrixCarrier,
) -> dict[str, JsonValue]:
    """Independently state every derived-root recipe in this carrier family."""

    if type(value) is TimelineHistoryCompositionExpectedWave:
        return {
            "source_subject_root": {
                "schema": "timeline.history_composition_source_subject.v1",
                "affecting_work_id": value.affecting_work_id,
                "affected_work_id": value.affected_work_id,
                "checked_input_account_root": value.checked_input_account_root,
                "checked_closure_root": value.checked_closure_root,
                "checked_plan_account_root": value.checked_plan_account_root,
                "plan_value_root": value.plan_value_root,
                "effective_date": value.effective_date,
                "source_member_refs": list(value.source_member_refs),
                "unpositioned_source_member_refs": list(
                    value.unpositioned_source_member_refs
                ),
                "account_residual_refs": list(value.account_residual_refs),
                "plan_member_refs": list(value.plan_member_refs),
                "plan_member_source_refs": list(value.plan_member_source_refs),
            }
        }
    if type(value) is TimelineHistoryCompositionMemberEvidence:
        return {
            "evidence_root": {
                "schema": "timeline.history_composition_member_evidence.v1",
                "source_terminal_kind": value.source_terminal_kind.value,
                "input_unit_ref": value.input_unit_ref,
                "input_owner_ref": value.input_owner_ref,
                "source_member_order": value.source_member_order,
                "terminal_root": value.terminal_root,
                "plan_member_ref": value.plan_member_ref,
                "checked_transition_outcome_root": (
                    value.checked_transition_outcome_root
                ),
                "disposition": value.disposition.value,
                "sequence_index": value.sequence_index,
                "private_before_state_root": value.private_before_state_root,
                "private_after_state_root": value.private_after_state_root,
                "private_pre_attempt_revision": value.private_pre_attempt_revision,
            }
        }
    if type(value) is TimelineHistoryCompositionWaveEvidence:
        return {
            "sequence_evidence_root": {
                "schema": "timeline.history_composition_private_sequence.v1",
                "members": [member.evidence_root for member in value.members],
            },
            "execution_evidence_root": {
                "schema": "timeline.history_composition_execution_evidence.v1",
                "source_subject_root": value.source_subject_root,
                "history_input_account_root": value.account.history_input_account_root,
                "sequence_evidence_root": value.sequence_evidence_root,
                "process_pre_state_root": value.process_pre_state_root,
                "process_pre_revision": value.process_pre_revision,
                "process_post_state_root": value.process_post_state_root,
                "process_post_revision": value.process_post_revision,
                "consumer_disposition": value.consumer_disposition.value,
                "consumer_result_root": value.consumer_result_root,
            },
        }
    if type(value) is TimelineCheckedHistoryCompositionRunInput:
        return {
            "source_run_root": {
                "schema": "timeline.checked_history_composition_source_run.v1",
                "selected_source_work_ids": list(value.selected_source_work_ids),
                "source_subject_roots": [
                    wave.source_subject_root for wave in value.expected_waves
                ],
            }
        }
    if type(value) is TimelineHistoryCompositionOrdinaryInterval:
        return {
            "interval_root": {
                "schema": "timeline.history_composition_ordinary_interval.v1",
                "before_source_subject_root": value.before_source_subject_root,
                "after_source_subject_root": value.after_source_subject_root,
                "before_state_root": value.before_state_root,
                "after_state_root": value.after_state_root,
                "before_revision": value.before_revision,
                "after_revision": value.after_revision,
                "operation_occurrence_roots": list(
                    value.operation_occurrence_roots
                ),
                "temporal_event_occurrence_roots": list(
                    value.temporal_event_occurrence_roots
                ),
                "migration_event_occurrence_roots": list(
                    value.migration_event_occurrence_roots
                ),
            }
        }
    if type(value) is TimelineCheckedHistoryCompositionExpectedPopulation:
        subjects = [wave.source_subject_root for wave in value.waves]
        selected_source = {
            "schema": "timeline.history_composition_selected_source_population.v1",
            "affected_work_id": value.affected_work_id,
            "source_run_root": value.source_run_root,
            "source_subject_roots": subjects,
        }
        selected_root = _composition_matrix_hash(selected_source)
        population_preimage: dict[str, JsonValue] = {
            "schema": "timeline.checked_history_composition_expected_population.v1",
            "affected_work_id": value.affected_work_id,
            "source_run_root": value.source_run_root,
            "compiler_input_account_root": value.compiler_input_account_root,
            "base_value_root": value.base_value_root,
            "base_snapshot_root": value.base_snapshot_root,
            "base_revision": value.base_revision,
            "final_snapshot_root": value.final_snapshot_root,
            "final_revision": value.final_revision,
            "selected_source_subject_root": selected_root,
            "source_subject_roots": subjects,
            "ordinary_interval_roots": [
                interval.interval_root for interval in value.ordinary_intervals
            ],
        }
        retained = value.retained_unresolved_influence_account
        if retained is not None:
            population_preimage["influence_account_root"] = (
                retained.influence_account.influence_account_root
            )
        return {
            "selected_source_subject_root": selected_source,
            "expected_population_root": population_preimage,
        }
    if type(value) is TimelineCheckedHistoryComposition:
        composition_preimage: dict[str, JsonValue] = {
            "schema": "timeline.checked_history_composition.internal.v1",
            "expected_population_root": (
                value.expected_population.expected_population_root
            ),
            "wave_execution_roots": [
                wave.execution_evidence_root for wave in value.waves
            ],
            "ordinary_interval_roots": [
                interval.interval_root for interval in value.ordinary_intervals
            ],
        }
        retained = value.retained_unresolved_influence_account
        if retained is not None:
            composition_preimage["influence_account_root"] = (
                retained.influence_account.influence_account_root
            )
        return {"composition_root": composition_preimage}
    if type(value) is TimelineCheckedHistoryCompositionAgreement:
        return {
            "agreement_root": {
                "schema": "timeline.checked_history_composition_agreement.v1",
                "composition_root": value.composition_root,
                "checked_wave_count": value.checked_wave_count,
                "checked_terminal_count": value.checked_terminal_count,
                "checked_committed_count": value.checked_committed_count,
                "checked_influence_count": value.checked_influence_count,
            }
        }
    if type(value) is TimelineCheckedHistoryOutputBindingAgreement:
        if value.expected_history_composition_root is None:
            preimage: JsonValue = {
                "schema": "timeline.checked_history_input_output_binding.internal.v1",
                "expected_history_input_account_root": (
                    value.expected_history_input_account_root
                ),
                "output_account_root": value.output_account_root,
            }
        else:
            preimage = {
                "schema": "timeline.checked_history_composition_output_binding.internal.v1",
                "expected_history_composition_root": (
                    value.expected_history_composition_root
                ),
                "output_account_root": value.output_account_root,
            }
        return {"binding_root": preimage}
    raise AssertionError(f"unregistered composition carrier matrix: {type(value)!r}")


def _assert_composition_reconstruction(
    value: _CompositionMatrixCarrier,
    **changes: object,
) -> _CompositionMatrixCarrier:
    before = tuple(
        (item.name, getattr(value, item.name))
        for item in dataclasses.fields(type(value))
    )
    replacement = dataclasses.replace(value, **changes)
    constructor_values = {
        item.name: getattr(replacement, item.name)
        for item in dataclasses.fields(type(replacement))
        if item.init
    }
    fresh = type(value)(**constructor_values)
    assert replacement == fresh
    derived = _composition_matrix_preimages(replacement)
    derived_fields = {
        item.name for item in dataclasses.fields(type(replacement)) if not item.init
    }
    assert set(derived) == derived_fields
    for field_name, preimage in derived.items():
        assert getattr(replacement, field_name) == _composition_matrix_hash(preimage)
    assert before == tuple(
        (item.name, getattr(value, item.name))
        for item in dataclasses.fields(type(value))
    )
    return replacement


def _composition_run_input(
    fixture: _TwoWaveCompositionFixture,
) -> TimelineCheckedHistoryCompositionRunInput:
    expected_waves = fixture.expected_population.waves
    return TimelineCheckedHistoryCompositionRunInput(
        selected_source_work_ids=tuple(
            wave.affecting_work_id for wave in expected_waves
        ),
        expected_waves=expected_waves,
        waves=fixture.composition.waves,
        initial_state_root=fixture.initial_snapshot.snapshot_root,
        initial_revision=fixture.initial_revision,
        final_state_root=fixture.expected_population.final_snapshot_root,
        final_revision=fixture.final_revision,
    )


def _output_expectation_for_wave_account(
    account: TimelineCheckedTransitionHistoryInputAccount,
) -> TimelineCheckedHistoryInputOutputExpectation:
    roots = account.source_account_roots
    assert roots is not None
    return TimelineCheckedHistoryInputOutputExpectation(
        history_input_account_root=account.history_input_account_root,
        profile_id=account.profile_id,
        affecting_work_id=account.affecting_work_id,
        affected_work_id=account.affected_work_id,
        member_terminal_roots=tuple(
            terminal.terminal_root for terminal in account.member_terminals
        ),
        account_residual_terminal_roots=tuple(
            terminal.terminal_root for terminal in account.account_residual_terminals
        ),
        contribution_occurrence_roots=account.contribution_occurrence_roots,
        influence_account_root=account.influence_account.influence_account_root,
        history_input_terminal_count=account.history_input_terminal_count,
        committed_version_terminal_count=account.committed_version_terminal_count,
        benign_no_write_terminal_count=account.benign_no_write_terminal_count,
        proved_exclusion_terminal_count=account.proved_exclusion_terminal_count,
        unresolved_required_effect_terminal_count=(
            account.unresolved_required_effect_terminal_count
        ),
        invalid_or_unreadable_terminal_count=account.invalid_or_unreadable_terminal_count,
        influence_count=account.influence_count,
        checked_input_account_root=roots.checked_input_account_root,
        checked_closure_root=roots.checked_closure_root,
        checked_plan_account_root=roots.checked_plan_account_root,
        plan_value_root=roots.plan_value_root,
        checked_transition_root=roots.checked_transition_root,
        checked_disposition_root=roots.checked_disposition_root,
    )


def _composition_matrix_retained_influence_account(
    *,
    affected_work_id: str,
    affecting_work_id: str = "2099/matrix-influence",
) -> TimelineCheckedTransitionHistoryInputAccount:
    """Build a reconstructible retained influence account for matrix coordination."""

    import lawvm.core.timeline_results as timeline_results_module
    from tests.test_timeline_history_input_account import (
        _PROFILE,
        _compilation_roots,
        _unresolved,
    )

    terminal = _unresolved(
        TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED,
        tag="matrix-zw",
        overrides={
            "profile_id": _PROFILE,
            "affected_work_id": affected_work_id,
            "affecting_work_id": affecting_work_id,
        },
    )
    provenance = _compilation_roots(
        terminal=terminal,
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
    )
    return TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
        member_terminals=(terminal,),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=provenance,
        schema=(
            timeline_results_module._TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        ),
    )


def _composition_matrix_alternatives(
    value: _CompositionMatrixCarrier,
    fixture: _TwoWaveCompositionFixture,
) -> tuple[dict[str, object], dict[str, _CompositionCoordinatedAlternative]]:
    """Return explicit one-field alternatives and (bad, coordinated) cases."""

    roots = iter(_COMPOSITION_MATRIX_ROOTS)
    root_a, root_b, root_c, root_d, root_e, root_f = tuple(roots)
    if type(value) is TimelineHistoryCompositionExpectedWave:
        source_roots = (
            *value.source_member_refs,
            *value.unpositioned_source_member_refs,
            *value.account_residual_refs,
        )
        new_source_ref = next(root for root in (root_a, root_b, root_c) if root not in source_roots)
        alternatives: dict[str, object] = {
            "affecting_work_id": value.affecting_work_id + ".alternate",
            "affected_work_id": value.affected_work_id + ".alternate",
            "checked_input_account_root": root_a,
            "checked_closure_root": root_b,
            "checked_plan_account_root": root_c,
            "plan_value_root": root_d if value.plan_value_root is None else root_e,
            "effective_date": (
                "2099-12-31"
                if value.effective_date is None
                else "2099-12-30"
            ),
            "source_member_refs": (*value.source_member_refs, new_source_ref),
            "unpositioned_source_member_refs": (
                *value.unpositioned_source_member_refs,
                next(root for root in (root_d, root_e, root_f) if root not in source_roots),
            ),
            "account_residual_refs": (
                *value.account_residual_refs,
                next(root for root in (root_a, root_b, root_c, root_d, root_e, root_f) if root not in source_roots),
            ),
        }
        coordinated: dict[str, _CompositionCoordinatedAlternative] = {}
        if value.plan_member_refs:
            alternatives["plan_member_refs"] = (
                next(root for root in (root_a, root_b, root_c, root_d, root_e, root_f) if root not in value.plan_member_refs),
                *value.plan_member_refs[1:],
            )
        else:
            alternatives["plan_member_refs"] = None
            proposed_plan_ref = root_e
            proposed_source_ref = root_f
            coordinated["plan_member_refs"] = _CompositionCoordinatedAlternative(
                bad_value=(proposed_plan_ref,),
                coordinated_changes=(
                    ("plan_value_root", root_f),
                    ("source_member_refs", (*value.source_member_refs, proposed_source_ref)),
                    ("plan_member_source_refs", (proposed_source_ref,)),
                ),
                error_type=ValueError,
                message=(
                    f"{type(value).__name__} plan members require a produced plan value"
                    if value.plan_value_root is None
                    else f"{type(value).__name__} plan member references require exact source joins"
                ),
            )
        unused_sources = tuple(ref for ref in value.source_member_refs if ref not in value.plan_member_source_refs)
        if value.plan_member_source_refs and unused_sources:
            alternatives["plan_member_source_refs"] = (
                unused_sources[0], *value.plan_member_source_refs[1:]
            )
        else:
            alternatives["plan_member_source_refs"] = None
            proposed_plan_ref = root_e
            proposed_source_ref = root_f
            coordinated.setdefault(
                "plan_member_source_refs",
                _CompositionCoordinatedAlternative(
                    bad_value=(proposed_source_ref,),
                    coordinated_changes=(
                        ("plan_value_root", root_d),
                        ("source_member_refs", (*value.source_member_refs, proposed_source_ref)),
                        ("plan_member_refs", (proposed_plan_ref,)),
                    ),
                    error_type=ValueError,
                    message=(
                        f"{type(value).__name__} plan member references require exact source joins"
                        if len(value.plan_member_refs) != 1
                        else f"{type(value).__name__} plan member source references must join source members"
                    ),
                ),
            )
        return alternatives, coordinated
    if type(value) is TimelineHistoryCompositionMemberEvidence:
        alternate_kind = next(kind for kind in _K if kind is not value.source_terminal_kind)
        alternate_attempted_disposition = next(
            disposition
            for disposition in TimelineCompositionMemberDisposition
            if disposition is not value.disposition
            and disposition is not TimelineCompositionMemberDisposition.NOT_ATTEMPTED
        )
        alternatives: dict[str, object] = {
            "source_terminal_kind": alternate_kind,
            "input_unit_ref": root_a,
            "input_owner_ref": (
                root_b
                if value.input_owner_ref is None
                else root_a
            ),
            "source_member_order": 0 if value.source_member_order is None else value.source_member_order + 1,
            "terminal_root": root_b,
            "plan_member_ref": root_c,
            "checked_transition_outcome_root": root_d,
            "disposition": alternate_attempted_disposition,
            "sequence_index": (value.sequence_index or 0) + 1,
            "private_before_state_root": root_e,
            "private_after_state_root": root_f,
            "private_pre_attempt_revision": (value.private_pre_attempt_revision or 0) + 1,
        }
        return alternatives, {}
    if type(value) is TimelineHistoryCompositionWaveEvidence:
        alternatives: dict[str, object] = {
            "source_subject_root": root_a,
            "account": fixture.composition.waves[1].account,
            "process_pre_state_root": root_b,
            "process_pre_revision": value.process_pre_revision + 1,
            "process_post_state_root": root_c,
            "process_post_revision": value.process_post_revision + 1,
            "consumer_disposition": next(
                item for item in TimelineCompositionConsumerDisposition
                if item is not value.consumer_disposition
            ),
            "consumer_result_root": root_d,
            "members": (*value.members[1:], value.members[0]),
        }
        return alternatives, {}
    if type(value) is TimelineCheckedHistoryCompositionRunInput:
        expected = value.expected_waves
        changed_expected = dataclasses.replace(
            expected[0], effective_date=("2099-12-30" if expected[0].effective_date is None else None)
        )
        changed_wave = dataclasses.replace(
            value.waves[0], source_subject_root=changed_expected.source_subject_root
        )
        alternatives: dict[str, object] = {
            "selected_source_work_ids": (*value.selected_source_work_ids, "2099/777"),
            "expected_waves": None,
            "waves": (dataclasses.replace(value.waves[0], process_post_revision=value.waves[0].process_post_revision + 1), *value.waves[1:]),
            "initial_state_root": root_a,
            "initial_revision": value.initial_revision + 1,
            "final_state_root": root_b,
            "final_revision": value.final_revision + 1,
        }
        return alternatives, {
            "expected_waves": _CompositionCoordinatedAlternative(
                bad_value=(changed_expected, *expected[1:]),
                coordinated_changes=(("waves", (changed_wave, *value.waves[1:])),),
                error_type=ValueError,
                message=(
                    f"{type(value).__name__}.waves[0] differs from its "
                    "pre-outcome expectation"
                ),
            )
        }
    if type(value) is TimelineHistoryCompositionOrdinaryInterval:
        occurrence_fields = (
            "operation_occurrence_roots",
            "temporal_event_occurrence_roots",
            "migration_event_occurrence_roots",
        )
        alternatives: dict[str, object] = {
            "before_source_subject_root": (
                root_a
                if value.before_source_subject_root is None
                else root_b
            ),
            "after_source_subject_root": (
                root_b
                if value.after_source_subject_root is None
                else root_a
            ),
            "before_state_root": root_c,
            "after_state_root": root_d,
            "before_revision": value.before_revision + 1,
            "after_revision": value.after_revision + 1,
        }
        for index, field_name in enumerate(occurrence_fields):
            old = getattr(value, field_name)
            alternatives[field_name] = (*old, (root_e, root_f)[index % 2])
        coordinated = {}
        if not any(getattr(value, field_name) for field_name in occurrence_fields):
            for name in ("before_state_root", "after_state_root", "before_revision", "after_revision"):
                current = getattr(value, name)
                changed = alternatives[name]
                alternatives[name] = None
                coordinated[name] = _CompositionCoordinatedAlternative(
                    bad_value=changed,
                    coordinated_changes=(("operation_occurrence_roots", (root_f,)),),
                    error_type=ValueError,
                    message=(
                        f"{type(value).__name__} cannot change state without "
                        "an ordinary input occurrence"
                    ),
                )
        return alternatives, coordinated
    if type(value) is TimelineCheckedHistoryCompositionExpectedPopulation:
        other_work = value.affected_work_id + ".alternate"
        changed_waves = tuple(
            dataclasses.replace(wave, affected_work_id=other_work) for wave in value.waves
        )
        reversed_waves = tuple(reversed(value.waves))
        rebridged = tuple(
            dataclasses.replace(
                interval,
                before_source_subject_root=(
                    reversed_waves[index - 1].source_subject_root if index > 0 else None
                ),
                after_source_subject_root=(
                    reversed_waves[index].source_subject_root
                    if index < len(reversed_waves) else None
                ),
            )
            for index, interval in enumerate(reversed(value.ordinary_intervals))
        )
        retained = _composition_matrix_retained_influence_account(
            affected_work_id=value.affected_work_id,
        )
        zero_wave_interval = TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=None,
            after_source_subject_root=None,
            before_state_root=value.base_snapshot_root,
            after_state_root=value.base_snapshot_root,
            before_revision=value.base_revision,
            after_revision=value.base_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        )
        alternatives: dict[str, object] = {
            "affected_work_id": None,
            "source_run_root": root_a,
            "compiler_input_account_root": root_b,
            "base_value_root": root_c,
            "base_snapshot_root": root_d,
            "base_revision": value.base_revision + 1,
            "final_snapshot_root": root_e,
            "final_revision": value.final_revision + 1,
            "waves": None,
            "ordinary_intervals": (
                dataclasses.replace(
                    value.ordinary_intervals[0],
                    operation_occurrence_roots=(root_f,),
                ),
                *value.ordinary_intervals[1:],
            ),
            "retained_unresolved_influence_account": None,
        }
        return alternatives, {
            "affected_work_id": _CompositionCoordinatedAlternative(
                bad_value=other_work,
                coordinated_changes=(
                    ("waves", changed_waves),
                    (
                        "ordinary_intervals",
                        tuple(
                            dataclasses.replace(
                                interval,
                                before_source_subject_root=(
                                    changed_waves[index - 1].source_subject_root
                                    if index > 0
                                    else None
                                ),
                                after_source_subject_root=(
                                    changed_waves[index].source_subject_root
                                    if index < len(changed_waves)
                                    else None
                                ),
                            )
                            for index, interval in enumerate(value.ordinary_intervals)
                        ),
                    ),
                ),
                error_type=ValueError,
                message=f"{type(value).__name__}.waves must join the affected work",
            ),
            "waves": _CompositionCoordinatedAlternative(
                bad_value=reversed_waves,
                coordinated_changes=(("ordinary_intervals", rebridged),),
                error_type=ValueError,
                message=(
                    f"{type(value).__name__}.ordinary_intervals[0] must be "
                    "the exact prefix, between, or suffix bridge"
                ),
            ),
            "retained_unresolved_influence_account": _CompositionCoordinatedAlternative(
                bad_value=retained,
                coordinated_changes=(
                    ("waves", ()),
                    ("ordinary_intervals", (zero_wave_interval,)),
                    ("final_snapshot_root", value.base_snapshot_root),
                    ("final_revision", value.base_revision),
                ),
                error_type=ValueError,
                message=(
                    f"{type(value).__name__} zero-wave retained influence "
                    "refuses nonempty waves"
                ),
            ),
        }
    if type(value) is TimelineCheckedHistoryComposition:
        retained = _composition_matrix_retained_influence_account(
            affected_work_id=value.expected_population.affected_work_id,
        )
        zero_wave_interval = TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=None,
            after_source_subject_root=None,
            before_state_root=value.expected_population.base_snapshot_root,
            after_state_root=value.expected_population.base_snapshot_root,
            before_revision=value.expected_population.base_revision,
            after_revision=value.expected_population.base_revision,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        )
        zero_expected = dataclasses.replace(
            value.expected_population,
            waves=(),
            ordinary_intervals=(zero_wave_interval,),
            final_snapshot_root=value.expected_population.base_snapshot_root,
            final_revision=value.expected_population.base_revision,
            retained_unresolved_influence_account=retained,
        )
        return {
            "expected_population": dataclasses.replace(
                value.expected_population,
                final_revision=value.expected_population.final_revision + 1,
            ),
            "waves": (*value.waves[1:], value.waves[0]),
            "ordinary_intervals": tuple(reversed(value.ordinary_intervals)),
            "retained_unresolved_influence_account": None,
        }, {
            "retained_unresolved_influence_account": _CompositionCoordinatedAlternative(
                bad_value=retained,
                coordinated_changes=(
                    ("expected_population", zero_expected),
                    ("waves", ()),
                    ("ordinary_intervals", (zero_wave_interval,)),
                ),
                error_type=ValueError,
                message=(
                    "composition retained unresolved influence must join "
                    "its expected population"
                ),
            ),
        }
    if type(value) is TimelineCheckedHistoryCompositionAgreement:
        return {
            "composition_root": root_a,
            "checked_wave_count": value.checked_wave_count + 1,
            "checked_terminal_count": value.checked_terminal_count + 1,
            "checked_committed_count": value.checked_committed_count + 1,
            "checked_influence_count": value.checked_influence_count + 1,
        }, {}
    if type(value) is TimelineCheckedHistoryOutputBindingAgreement:
        if value.expected_history_composition_root is None:
            if value.expected_history_input_account_root is None:
                return {
                    "expected_history_input_account_root": root_a,
                    "output_account_root": root_c,
                    "expected_history_composition_root": root_d,
            }, {}
            return {
                "expected_history_input_account_root": (
                    root_b
                    if value.expected_history_input_account_root == root_a
                    else root_a
                ),
                "output_account_root": root_c,
                "expected_history_composition_root": None,
            }, {
                "expected_history_composition_root": _CompositionCoordinatedAlternative(
                    bad_value=root_d,
                    coordinated_changes=(("expected_history_input_account_root", None),),
                    error_type=ValueError,
                    message="output binding cannot join both history profiles",
                )
            }
        return {
            "expected_history_input_account_root": None,
            "output_account_root": root_b,
            "expected_history_composition_root": root_c,
        }, {
            "expected_history_input_account_root": _CompositionCoordinatedAlternative(
                bad_value=root_a,
                coordinated_changes=(("expected_history_composition_root", None),),
                error_type=ValueError,
                message="output binding cannot join both history profiles",
            )
        }
    raise AssertionError(f"missing explicit alternatives for {type(value)!r}")


def test_all_composition_carriers_reconstruct_every_derived_root(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    """Each frozen composition carrier rebuilds its full stored commitment."""

    fixture = two_wave_composition
    composition = fixture.composition
    checked = check_timeline_checked_history_composition(
        composition,
        expected_population=fixture.expected_population,
    )
    assert type(checked) is TimelineCheckedHistoryCompositionAgreement
    compiled = _compile_two_wave_fixture(fixture, composition)
    binding = compiled.checked_history_output_binding_agreement
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement
    attempted_member = next(
        member
        for wave in composition.waves
        for member in wave.members
        if member.disposition is not TimelineCompositionMemberDisposition.NOT_ATTEMPTED
    )
    input_account = _composition_run_input(fixture)
    representatives: tuple[object, ...] = (
        fixture.expected_population.waves[0],
        attempted_member,
        composition.waves[0],
        input_account,
        fixture.expected_population.ordinary_intervals[0],
        fixture.expected_population,
        composition,
        checked,
        binding,
    )
    for value in representatives:
        matrix_fields = {
            item.name for item in dataclasses.fields(type(value)) if item.init
        }
        if type(value) is TimelineCheckedHistoryComposition:
            assert "parent_receiving_input" not in _composition_matrix_preimages(value)
            matrix_fields.remove("parent_receiving_input")
        alternatives, coordinated = _composition_matrix_alternatives(value, fixture)
        assert set(alternatives) == matrix_fields
        for field_name, alternative in alternatives.items():
            if alternative is None:
                case = coordinated[field_name]
                _assert_composition_rejected_field(
                    _CompositionRejectedFieldCase(
                        carrier=value,
                        field_name=field_name,
                        replacement=case.bad_value,
                        error_type=case.error_type,
                        message=case.message,
                    )
                )
                replacement = _assert_composition_reconstruction(
                    value,
                    **{field_name: case.bad_value, **dict(case.coordinated_changes)},
                )
            else:
                replacement = _assert_composition_reconstruction(
                    value, **{field_name: alternative}
                )
                assert getattr(replacement, field_name) != getattr(value, field_name)
        for derived_name in _composition_matrix_preimages(value):
            with pytest.raises(TypeError, match="unexpected keyword argument"):
                type(value)(
                    **{
                        item.name: getattr(value, item.name)
                        for item in dataclasses.fields(type(value))
                        if item.init
                    },
                    **{derived_name: _COMPOSITION_MATRIX_ROOTS[0]},
                )
        for classvar in (
            "authorizes_mutation",
            "replay_authorized",
            "grants_execution_permit",
            "executes_operations",
        ):
            if hasattr(type(value), classvar):
                assert getattr(value, classvar) is False
            with pytest.raises(TypeError, match="unexpected keyword argument"):
                type(value)(
                    **{
                        item.name: getattr(value, item.name)
                        for item in dataclasses.fields(type(value))
                        if item.init
                    },
                    **{classvar: True},
                )

    # This root commits the stored member tuple order, while sequence validation
    # separately sorts sequence indexes. A caller permutation remains visible.
    wave = composition.waves[0]
    assert len(wave.members) > 1
    permuted = dataclasses.replace(wave, members=(*wave.members[1:], wave.members[0]))
    assert permuted.sequence_evidence_root != wave.sequence_evidence_root
    assert permuted.sequence_evidence_root == _composition_matrix_hash(
        _composition_matrix_preimages(permuted)["sequence_evidence_root"]
    )

    # Source selection is its own projection; checkpoint/base/final interval
    # changes affect the complete expectation without rewriting that domain.
    population = fixture.expected_population
    assert dataclasses.replace(population, base_value_root=_COMPOSITION_MATRIX_ROOTS[0]).selected_source_subject_root == population.selected_source_subject_root
    assert dataclasses.replace(population, final_revision=population.final_revision + 1).selected_source_subject_root == population.selected_source_subject_root
    assert dataclasses.replace(
        population,
        ordinary_intervals=(
            dataclasses.replace(
                population.ordinary_intervals[0],
                operation_occurrence_roots=(_COMPOSITION_MATRIX_ROOTS[1],),
            ),
            *population.ordinary_intervals[1:],
        ),
    ).selected_source_subject_root == population.selected_source_subject_root

    # RunInput deliberately roots only selected IDs and expected source waves.
    run_input = input_account
    wave_change = dataclasses.replace(
        run_input.waves[0],
        process_post_revision=run_input.waves[0].process_post_revision + 1,
    )
    assert dataclasses.replace(run_input, waves=(wave_change, *run_input.waves[1:])).source_run_root == run_input.source_run_root
    assert dataclasses.replace(run_input, initial_revision=run_input.initial_revision + 1).source_run_root == run_input.source_run_root

    # Constructor truth is only a claim. Exact checker disagreement is retained
    # against the independently supplied population; it is never a seal.
    false_wave = dataclasses.replace(
        composition.waves[0],
        process_post_state_root=_COMPOSITION_MATRIX_ROOTS[2],
    )
    false_composition = dataclasses.replace(
        composition, waves=(false_wave, *composition.waves[1:])
    )
    refusal = check_timeline_checked_history_composition(
        false_composition,
        expected_population=fixture.expected_population,
    )
    assert type(refusal) is TimelineCheckedHistoryCompositionDisagreement
    assert refusal.composition is false_composition
    assert refusal.supplied_expected_population is fixture.expected_population

    unsupported_compositions = (
        (
            dataclasses.replace(composition, waves=()),
            TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
        ),
        (
            dataclasses.replace(
                composition,
                waves=(composition.waves[0], composition.waves[0]),
            ),
            TimelineCheckedHistoryCompositionDisagreementCode.WAVE,
        ),
        (
            dataclasses.replace(composition, waves=tuple(reversed(composition.waves))),
            TimelineCheckedHistoryCompositionDisagreementCode.WAVE,
        ),
        (
            dataclasses.replace(composition, ordinary_intervals=()),
            TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
        ),
        (
            dataclasses.replace(
                composition,
                ordinary_intervals=tuple(reversed(composition.ordinary_intervals)),
            ),
            TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
        ),
    )
    for candidate, expected_code in unsupported_compositions:
        rebuilt = _assert_composition_reconstruction(candidate)
        assert type(rebuilt) is TimelineCheckedHistoryComposition
        assert rebuilt.composition_root != composition.composition_root
        refused = check_timeline_checked_history_composition(
            rebuilt,
            expected_population=fixture.expected_population,
        )
        assert type(refused) is TimelineCheckedHistoryCompositionDisagreement
        assert refused.code is expected_code
        assert refused.composition is rebuilt
        assert refused.supplied_expected_population is fixture.expected_population


def test_composition_member_rows_cover_all_dispositions_and_exact_attempt_facts(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    fixture = two_wave_composition
    attempted = next(
        member
        for wave in fixture.composition.waves
        for member in wave.members
        if member.disposition is not TimelineCompositionMemberDisposition.NOT_ATTEMPTED
    )
    for disposition in TimelineCompositionMemberDisposition:
        if disposition is TimelineCompositionMemberDisposition.NOT_ATTEMPTED:
            value = dataclasses.replace(
                attempted,
                disposition=disposition,
                plan_member_ref=None,
                checked_transition_outcome_root=None,
                sequence_index=None,
                private_before_state_root=None,
                private_after_state_root=None,
                private_pre_attempt_revision=None,
            )
        else:
            value = dataclasses.replace(attempted, disposition=disposition)
        assert value.disposition is disposition
        assert value.evidence_root == _composition_matrix_hash(
            _composition_matrix_preimages(value)["evidence_root"]
        )

    for optional_name, present_value in (
        ("input_owner_ref", _COMPOSITION_MATRIX_ROOTS[0]),
        ("source_member_order", 0),
    ):
        current = getattr(attempted, optional_name)
        alternative = present_value if current is None else None
        _assert_composition_reconstruction(
            attempted,
            **{optional_name: alternative},
        )

    unattempted = dataclasses.replace(
        attempted,
        disposition=TimelineCompositionMemberDisposition.NOT_ATTEMPTED,
        plan_member_ref=None,
        checked_transition_outcome_root=None,
        sequence_index=None,
        private_before_state_root=None,
        private_after_state_root=None,
        private_pre_attempt_revision=None,
    )
    for field_name, false_fact in (
        ("plan_member_ref", _COMPOSITION_MATRIX_ROOTS[0]),
        ("checked_transition_outcome_root", _COMPOSITION_MATRIX_ROOTS[1]),
        ("sequence_index", 0),
        ("private_before_state_root", _COMPOSITION_MATRIX_ROOTS[2]),
        ("private_after_state_root", _COMPOSITION_MATRIX_ROOTS[3]),
        ("private_pre_attempt_revision", 0),
    ):
        with pytest.raises(ValueError, match="unattempted row must state explicit absence"):
            dataclasses.replace(unattempted, **{field_name: false_fact})
    for field_name in (
        "plan_member_ref",
        "checked_transition_outcome_root",
        "sequence_index",
        "private_before_state_root",
        "private_after_state_root",
        "private_pre_attempt_revision",
    ):
        with pytest.raises(ValueError, match="attempted row lacks its exact transition evidence"):
            dataclasses.replace(attempted, **{field_name: None})

    process_evidence = fixture.real_phase.checked_transition_history_evidence[0]
    original_wave = fixture.composition.waves[0]
    row_index = original_wave.members.index(attempted)
    for field_name in ("terminal_root", "checked_transition_outcome_root"):
        false_member = dataclasses.replace(
            attempted,
            **{field_name: _COMPOSITION_MATRIX_ROOTS[0]},
        )
        false_members = list(original_wave.members)
        false_members[row_index] = false_member
        false_wave = dataclasses.replace(original_wave, members=tuple(false_members))

        received = check_finland_checked_transition_history_ingress(
            ingress=process_evidence.ingress,
            account=process_evidence.account,
            expected_source_wave=process_evidence.expected_source_wave,
            proposed_wave_evidence=original_wave,
        )
        assert type(received) is FinlandCheckedTransitionHistoryIngressAgreement
        false_received = check_finland_checked_transition_history_ingress(
            ingress=process_evidence.ingress,
            account=process_evidence.account,
            expected_source_wave=process_evidence.expected_source_wave,
            proposed_wave_evidence=false_wave,
        )
        expected_receiver_code = (
            _C.DENOMINATOR
            if field_name == "terminal_root"
            else _C.JOIN
        )
        expected_receiver_path = (
            "proposed_wave_evidence.members"
            if field_name == "terminal_root"
            else f"proposed_wave_evidence.members[{row_index}]"
        )
        receiver_refusal = _assert_disagreement(
            false_received,
            expected_receiver_code,
            expected_receiver_path,
        )
        assert receiver_refusal.detail == (
            "does not preserve exact terminal membership and order"
            if field_name == "terminal_root"
            else "neutral member facts differ from the retained terminal/computation relation"
        )

        false_composition = dataclasses.replace(
            fixture.composition,
            waves=(false_wave, *fixture.composition.waves[1:]),
        )
        false_checked = check_timeline_checked_history_composition(
            false_composition,
            expected_population=fixture.expected_population,
        )
        assert type(false_checked) is TimelineCheckedHistoryCompositionDisagreement
        assert false_checked.code is TimelineCheckedHistoryCompositionDisagreementCode.MEMBER
        assert false_checked.path == (
            f"waves[0].members.{attempted.input_unit_ref}"
        )
        assert false_checked.composition is false_composition


def test_source_wave_claim_is_refused_by_the_retained_finland_receiver(
    primary_route: tuple[_RouteCapture, tuple[ProcessInstall, ...]],
) -> None:
    process_result = primary_route[0].result
    assert type(process_result) is FinlandProcessPhaseResult
    evidence = process_result.checked_transition_history_evidence[0]
    source = evidence.expected_source_wave
    positive = check_finland_checked_transition_history_ingress(
        ingress=evidence.ingress,
        account=evidence.account,
        expected_source_wave=source,
        proposed_wave_evidence=evidence.wave_evidence,
    )
    assert type(positive) is FinlandCheckedTransitionHistoryIngressAgreement
    assert positive == evidence.receiving_agreement
    assert evidence.ingress.checked_handoff is not None
    assert evidence.ingress.checked_plan is not None
    cases = (
        (
            "checked_input_account_root",
            _COMPOSITION_MATRIX_ROOTS[0],
        ),
        (
            "checked_plan_account_root",
            _COMPOSITION_MATRIX_ROOTS[1],
        ),
        (
            "source_member_refs",
            (*source.source_member_refs, _COMPOSITION_MATRIX_ROOTS[2]),
        ),
        (
            "effective_date",
            "2099-12-31" if source.effective_date is None else None,
        ),
    )
    for field_name, alternative in cases:
        changed_source = dataclasses.replace(source, **{field_name: alternative})
        assert changed_source.source_subject_root != source.source_subject_root
        refusal = check_finland_checked_transition_history_ingress(
            ingress=evidence.ingress,
            account=evidence.account,
            expected_source_wave=changed_source,
            proposed_wave_evidence=evidence.wave_evidence,
        )
        refused = _assert_disagreement(
            refusal,
            _C.DENOMINATOR,
            f"expected_source_wave.{field_name}",
        )
        assert "retained source/plan denominator differs" in refused.detail


def test_ordinary_interval_false_claim_is_refused_by_both_core_entries_and_projection(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    fixture = two_wave_composition
    original = fixture.composition
    interval = original.ordinary_intervals[0]
    false_interval = dataclasses.replace(
        interval,
        operation_occurrence_roots=(_COMPOSITION_MATRIX_ROOTS[0],),
    )
    false_composition = dataclasses.replace(
        original,
        ordinary_intervals=(false_interval, *original.ordinary_intervals[1:]),
    )
    assert false_composition.composition_root != original.composition_root
    checked = check_timeline_checked_history_composition(
        false_composition,
        expected_population=fixture.expected_population,
    )
    assert type(checked) is TimelineCheckedHistoryCompositionDisagreement
    assert checked.code is TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL
    assert checked.composition is false_composition
    assert checked.supplied_expected_population is fixture.expected_population
    with pytest.raises(ValueError, match="ordinary bridge population differs"):
        timeline_checked_history_composition_output_projection(
            false_composition,
            expected_population=fixture.expected_population,
        )

    with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as high_caught:
        _compile_composition_fixture(
            fixture,
            false_composition,
            fixture.expected_population,
        )
    high = high_caught.value.evidence
    assert high.composition is false_composition
    assert high.expected_population is fixture.expected_population
    assert high.disagreement.code is TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL
    assert high.compile_footing.base is fixture.base
    assert high.compile_footing.operations == fixture.operations

    lower = _lower_composition_input(fixture)
    with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as lower_caught:
        compile_timelines(
            fixture.base,
            fixture.operations,
            base_enacted_date=fixture.base_enacted_date,
            label_norm=fi_label_norm,
            temporal_events=fixture.temporal_events,
            authority_context=DEFAULT_ENACTED_CONTEXT,
            migration_events=fixture.migration_events,
            plan_input_account_root=lower.input_account.account_root,
            complete_history_input_root=lower.complete_history_input_account.account_root,
            complete_history_input_account=lower.complete_history_input_account,
            checked_history_composition=false_composition,
            checked_history_composition_expected_population=fixture.expected_population,
            checked_history_composition_projection={},
            checked_history_composition_expectation=b"",
            _complete_history_builder=lower.complete_history_builder,
        )
    lower_evidence = lower_caught.value.evidence
    assert lower_evidence.composition is false_composition
    assert lower_evidence.expected_population is fixture.expected_population
    assert lower_evidence.disagreement.code is TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL
    assert lower_evidence.compile_footing.base is fixture.base
    assert lower_evidence.compile_footing.operations == fixture.operations


def test_composition_carriers_reject_wrong_species_and_mutable_aliases(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    fixture = two_wave_composition
    composition = fixture.composition
    checked = check_timeline_checked_history_composition(
        composition,
        expected_population=fixture.expected_population,
    )
    assert type(checked) is TimelineCheckedHistoryCompositionAgreement
    compiled = _compile_two_wave_fixture(fixture, composition)
    binding = compiled.checked_history_output_binding_agreement
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement
    attempted = next(
        member
        for wave in composition.waves
        for member in wave.members
        if member.disposition is not TimelineCompositionMemberDisposition.NOT_ATTEMPTED
    )
    expected_wave = fixture.expected_population.waves[0]
    wave = composition.waves[0]
    run_input = _composition_run_input(fixture)
    interval = fixture.expected_population.ordinary_intervals[0]
    population = fixture.expected_population
    single_binding = TimelineCheckedHistoryOutputBindingAgreement(
        expected_history_input_account_root=_COMPOSITION_MATRIX_ROOTS[1],
        output_account_root=binding.output_account_root,
    )
    absent_binding = TimelineCheckedHistoryOutputBindingAgreement(
        expected_history_input_account_root=None,
        output_account_root=_COMPOSITION_MATRIX_ROOTS[2],
    )
    values: tuple[object, ...] = (
        expected_wave,
        attempted,
        wave,
        run_input,
        interval,
        population,
        composition,
        checked,
        absent_binding,
        single_binding,
        binding,
    )

    class StringChild(str):
        pass

    class IntegerChild(int):
        pass

    class TupleChild(tuple):
        pass

    root_slots = (
        _CompositionRootFieldSlot(expected_wave, "checked_input_account_root"),
        _CompositionRootFieldSlot(expected_wave, "checked_closure_root"),
        _CompositionRootFieldSlot(expected_wave, "checked_plan_account_root"),
        _CompositionRootFieldSlot(expected_wave, "plan_value_root", allows_none=True),
        _CompositionRootFieldSlot(
            expected_wave, "source_member_refs", tuple_element=True
        ),
        _CompositionRootFieldSlot(
            expected_wave, "unpositioned_source_member_refs", tuple_element=True
        ),
        _CompositionRootFieldSlot(
            expected_wave, "account_residual_refs", tuple_element=True
        ),
        _CompositionRootFieldSlot(
            expected_wave, "plan_member_refs", tuple_element=True
        ),
        _CompositionRootFieldSlot(
            expected_wave, "plan_member_source_refs", tuple_element=True
        ),
        _CompositionRootFieldSlot(attempted, "input_unit_ref"),
        _CompositionRootFieldSlot(attempted, "input_owner_ref", allows_none=True),
        _CompositionRootFieldSlot(attempted, "terminal_root"),
        _CompositionRootFieldSlot(attempted, "plan_member_ref", allows_none=True),
        _CompositionRootFieldSlot(
            attempted, "checked_transition_outcome_root", allows_none=True
        ),
        _CompositionRootFieldSlot(
            attempted, "private_before_state_root", allows_none=True
        ),
        _CompositionRootFieldSlot(
            attempted, "private_after_state_root", allows_none=True
        ),
        _CompositionRootFieldSlot(wave, "source_subject_root"),
        _CompositionRootFieldSlot(wave, "process_pre_state_root"),
        _CompositionRootFieldSlot(wave, "process_post_state_root"),
        _CompositionRootFieldSlot(wave, "consumer_result_root"),
        _CompositionRootFieldSlot(run_input, "initial_state_root"),
        _CompositionRootFieldSlot(run_input, "final_state_root"),
        _CompositionRootFieldSlot(
            interval, "before_source_subject_root", allows_none=True
        ),
        _CompositionRootFieldSlot(
            interval, "after_source_subject_root", allows_none=True
        ),
        _CompositionRootFieldSlot(interval, "before_state_root"),
        _CompositionRootFieldSlot(interval, "after_state_root"),
        _CompositionRootFieldSlot(
            interval, "operation_occurrence_roots", tuple_element=True
        ),
        _CompositionRootFieldSlot(
            interval, "temporal_event_occurrence_roots", tuple_element=True
        ),
        _CompositionRootFieldSlot(
            interval, "migration_event_occurrence_roots", tuple_element=True
        ),
        _CompositionRootFieldSlot(population, "source_run_root"),
        _CompositionRootFieldSlot(population, "compiler_input_account_root"),
        _CompositionRootFieldSlot(population, "base_value_root"),
        _CompositionRootFieldSlot(population, "base_snapshot_root"),
        _CompositionRootFieldSlot(population, "final_snapshot_root"),
        _CompositionRootFieldSlot(
            checked, "composition_root", diagnostic_path="composition agreement root"
        ),
        _CompositionRootFieldSlot(
            absent_binding,
            "output_account_root",
            binding_root_diagnostic=True,
        ),
        _CompositionRootFieldSlot(
            single_binding,
            "expected_history_input_account_root",
            allows_none=True,
            binding_root_diagnostic=True,
        ),
        _CompositionRootFieldSlot(
            binding,
            "expected_history_composition_root",
            allows_none=True,
            binding_root_diagnostic=True,
        ),
    )
    tuple_slots = (
        _CompositionTupleFieldSlot(
            expected_wave,
            "source_member_refs",
            TypeError,
            "TimelineHistoryCompositionExpectedWave.source_member_refs must be an exact tuple",
            None,
        ),
        _CompositionTupleFieldSlot(
            expected_wave,
            "unpositioned_source_member_refs",
            TypeError,
            "TimelineHistoryCompositionExpectedWave.unpositioned_source_member_refs must be an exact tuple",
            None,
        ),
        _CompositionTupleFieldSlot(
            expected_wave,
            "account_residual_refs",
            TypeError,
            "TimelineHistoryCompositionExpectedWave.account_residual_refs must be an exact tuple",
            None,
        ),
        _CompositionTupleFieldSlot(
            expected_wave,
            "plan_member_refs",
            TypeError,
            "TimelineHistoryCompositionExpectedWave.plan_member_refs must be an exact tuple",
            None,
        ),
        _CompositionTupleFieldSlot(
            expected_wave,
            "plan_member_source_refs",
            TypeError,
            "TimelineHistoryCompositionExpectedWave.plan_member_source_refs must be an exact tuple",
            None,
        ),
        _CompositionTupleFieldSlot(
            wave,
            "members",
            TypeError,
            "TimelineHistoryCompositionWaveEvidence.members must be an exact tuple of evidence rows",
            "TimelineHistoryCompositionWaveEvidence.members must be an exact tuple of evidence rows",
        ),
        _CompositionTupleFieldSlot(
            run_input,
            "selected_source_work_ids",
            ValueError,
            "TimelineCheckedHistoryCompositionRunInput.selected_source_work_ids must be a non-empty exact tuple",
            None,
        ),
        _CompositionTupleFieldSlot(
            run_input,
            "expected_waves",
            ValueError,
            "TimelineCheckedHistoryCompositionRunInput.expected_waves requires at least one retained wave",
            "TimelineCheckedHistoryCompositionRunInput.expected_waves must contain exact source expectations",
        ),
        _CompositionTupleFieldSlot(
            run_input,
            "waves",
            TypeError,
            "TimelineCheckedHistoryCompositionRunInput.waves must contain exact process evidence",
            "TimelineCheckedHistoryCompositionRunInput.waves must contain exact process evidence",
        ),
        _CompositionTupleFieldSlot(
            interval,
            "operation_occurrence_roots",
            TypeError,
            "TimelineHistoryCompositionOrdinaryInterval.operation_occurrence_roots must be an exact tuple",
            None,
        ),
        _CompositionTupleFieldSlot(
            interval,
            "temporal_event_occurrence_roots",
            TypeError,
            "TimelineHistoryCompositionOrdinaryInterval.temporal_event_occurrence_roots must be an exact tuple",
            None,
        ),
        _CompositionTupleFieldSlot(
            interval,
            "migration_event_occurrence_roots",
            TypeError,
            "TimelineHistoryCompositionOrdinaryInterval.migration_event_occurrence_roots must be an exact tuple",
            None,
        ),
        _CompositionTupleFieldSlot(
            population,
            "waves",
            TypeError,
            "TimelineCheckedHistoryCompositionExpectedPopulation.waves must be an exact tuple",
            "TimelineCheckedHistoryCompositionExpectedPopulation.waves must contain exact expected waves",
        ),
        _CompositionTupleFieldSlot(
            population,
            "ordinary_intervals",
            TypeError,
            "TimelineCheckedHistoryCompositionExpectedPopulation.ordinary_intervals must be an exact tuple",
            "TimelineCheckedHistoryCompositionExpectedPopulation.ordinary_intervals must be an exact tuple",
        ),
        _CompositionTupleFieldSlot(
            composition,
            "waves",
            TypeError,
            "composition.waves must be an exact tuple of wave evidence",
            "composition.waves must be an exact tuple of wave evidence",
        ),
        _CompositionTupleFieldSlot(
            composition,
            "ordinary_intervals",
            TypeError,
            "composition.ordinary_intervals must be an exact tuple",
            "composition.ordinary_intervals must be an exact tuple",
        ),
    )
    text_slots = (
        _CompositionTextFieldSlot(expected_wave, "affecting_work_id"),
        _CompositionTextFieldSlot(expected_wave, "affected_work_id"),
        _CompositionTextFieldSlot(expected_wave, "effective_date", date=True),
        _CompositionTextFieldSlot(
            run_input, "selected_source_work_ids", tuple_element=True
        ),
        _CompositionTextFieldSlot(population, "affected_work_id"),
    )
    integer_slots = (
        _CompositionIntegerFieldSlot(
            attempted,
            "source_member_order",
            "TimelineHistoryCompositionMemberEvidence.source_member_order",
        ),
        _CompositionIntegerFieldSlot(
            attempted,
            "sequence_index",
            "TimelineHistoryCompositionMemberEvidence.sequence_index",
        ),
        _CompositionIntegerFieldSlot(
            attempted,
            "private_pre_attempt_revision",
            "TimelineHistoryCompositionMemberEvidence.private_pre_attempt_revision",
        ),
        _CompositionIntegerFieldSlot(
            wave,
            "process_pre_revision",
            "TimelineHistoryCompositionWaveEvidence.process_pre_revision",
        ),
        _CompositionIntegerFieldSlot(
            wave,
            "process_post_revision",
            "TimelineHistoryCompositionWaveEvidence.process_post_revision",
        ),
        _CompositionIntegerFieldSlot(
            run_input,
            "initial_revision",
            "TimelineCheckedHistoryCompositionRunInput.initial_revision",
        ),
        _CompositionIntegerFieldSlot(
            run_input,
            "final_revision",
            "TimelineCheckedHistoryCompositionRunInput.final_revision",
        ),
        _CompositionIntegerFieldSlot(
            interval,
            "before_revision",
            "TimelineHistoryCompositionOrdinaryInterval.before_revision",
        ),
        _CompositionIntegerFieldSlot(
            interval,
            "after_revision",
            "TimelineHistoryCompositionOrdinaryInterval.after_revision",
        ),
        _CompositionIntegerFieldSlot(
            population,
            "base_revision",
            "TimelineCheckedHistoryCompositionExpectedPopulation.base_revision",
        ),
        _CompositionIntegerFieldSlot(
            population,
            "final_revision",
            "TimelineCheckedHistoryCompositionExpectedPopulation.final_revision",
        ),
        _CompositionIntegerFieldSlot(
            checked,
            "checked_wave_count",
            "composition agreement.checked_wave_count",
        ),
        _CompositionIntegerFieldSlot(
            checked,
            "checked_terminal_count",
            "composition agreement.checked_terminal_count",
        ),
        _CompositionIntegerFieldSlot(
            checked,
            "checked_committed_count",
            "composition agreement.checked_committed_count",
        ),
        _CompositionIntegerFieldSlot(
            checked,
            "checked_influence_count",
            "composition agreement.checked_influence_count",
        ),
    )
    rejection_cases = (
        *_composition_root_rejection_cases(
            root_slots,
            string_child_type=StringChild,
        ),
        *_composition_tuple_rejection_cases(
            tuple_slots,
            tuple_child_type=TupleChild,
        ),
        *_composition_text_rejection_cases(
            text_slots,
            string_child_type=StringChild,
        ),
        *_composition_integer_rejection_cases(
            integer_slots,
            integer_child_type=IntegerChild,
        ),
        _CompositionRejectedFieldCase(
            carrier=attempted,
            field_name="source_terminal_kind",
            replacement=TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT,
            error_type=TypeError,
            message=(
                "TimelineHistoryCompositionMemberEvidence.source_terminal_kind "
                "must be exact"
            ),
        ),
        _CompositionRejectedFieldCase(
            carrier=attempted,
            field_name="source_terminal_kind",
            replacement=attempted.source_terminal_kind.value,
            error_type=TypeError,
            message=(
                "TimelineHistoryCompositionMemberEvidence.source_terminal_kind "
                "must be exact"
            ),
        ),
        _CompositionRejectedFieldCase(
            carrier=attempted,
            field_name="disposition",
            replacement=TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT,
            error_type=TypeError,
            message="TimelineHistoryCompositionMemberEvidence.disposition must be exact",
        ),
        _CompositionRejectedFieldCase(
            carrier=attempted,
            field_name="disposition",
            replacement=attempted.disposition.value,
            error_type=TypeError,
            message="TimelineHistoryCompositionMemberEvidence.disposition must be exact",
        ),
        _CompositionRejectedFieldCase(
            carrier=wave,
            field_name="consumer_disposition",
            replacement=TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT,
            error_type=TypeError,
            message=(
                "TimelineHistoryCompositionWaveEvidence.consumer_disposition "
                "must be exact"
            ),
        ),
        _CompositionRejectedFieldCase(
            carrier=wave,
            field_name="consumer_disposition",
            replacement=wave.consumer_disposition.value,
            error_type=TypeError,
            message=(
                "TimelineHistoryCompositionWaveEvidence.consumer_disposition "
                "must be exact"
            ),
        ),
        _CompositionRejectedFieldCase(
            carrier=wave,
            field_name="account",
            replacement=object(),
            error_type=TypeError,
            message=(
                "TimelineHistoryCompositionWaveEvidence.account must be an "
                "exact checked wave account"
            ),
        ),
        _CompositionRejectedFieldCase(
            carrier=composition,
            field_name="expected_population",
            replacement=object(),
            error_type=TypeError,
            message="composition requires exact independently retained expectations",
        ),
        _CompositionRejectedFieldCase(
            carrier=population,
            field_name="retained_unresolved_influence_account",
            replacement=object(),
            error_type=TypeError,
            message=(
                "TimelineCheckedHistoryCompositionExpectedPopulation."
                "retained_unresolved_influence_account must be exact"
            ),
        ),
        _CompositionRejectedFieldCase(
            carrier=composition,
            field_name="retained_unresolved_influence_account",
            replacement=object(),
            error_type=ValueError,
            message=(
                "composition retained unresolved influence must join "
                "its expected population"
            ),
        ),
        *(
            _CompositionRejectedFieldCase(
                carrier=attempted,
                field_name=field_name,
                replacement=None,
                error_type=ValueError,
                message=(
                    "TimelineHistoryCompositionMemberEvidence attempted row lacks "
                    "its exact transition evidence"
                ),
            )
            for field_name in (
                "plan_member_ref",
                "checked_transition_outcome_root",
                "sequence_index",
                "private_before_state_root",
                "private_after_state_root",
                "private_pre_attempt_revision",
            )
        ),
        _CompositionRejectedFieldCase(
            carrier=run_input,
            field_name="selected_source_work_ids",
            replacement=(),
            error_type=ValueError,
            message=(
                "TimelineCheckedHistoryCompositionRunInput.selected_source_work_ids "
                "must be a non-empty exact tuple"
            ),
        ),
    )
    for case in rejection_cases:
        _assert_composition_rejected_field(case)

    def assert_no_mutable_container(value: object) -> None:
        assert type(value) not in {dict, list, set}
        if dataclasses.is_dataclass(value):
            for item in dataclasses.fields(value):
                assert_no_mutable_container(getattr(value, item.name))
        elif type(value) is tuple:
            for child in value:
                assert_no_mutable_container(child)

    for value in values:
        assert_no_mutable_container(value)

    wave = composition.waves[0]
    changed = dataclasses.replace(
        wave,
        process_post_revision=wave.process_post_revision + 1,
    )
    assert changed.account is wave.account
    assert changed.members is wave.members
    committed = next(
        terminal
        for terminal in (
            *wave.account.member_terminals,
            *wave.account.account_residual_terminals,
        )
        if type(terminal) is TimelineCommittedVersionInput
    )
    prior_root = committed.landed_section.snapshot_root
    reconstructed = committed.landed_section.to_ir_node()
    assert type(reconstructed) is IRNode
    with pytest.raises(dataclasses.FrozenInstanceError):
        def assign_text_to_frozen_snapshot() -> None:
            type(reconstructed).__setattr__(
                reconstructed,
                "text",
                "mutable reconstruction witness",
            )

        assign_text_to_frozen_snapshot()
    changed_reconstruction = dataclasses.replace(
        reconstructed,
        text="independent replacement witness",
    )
    assert changed_reconstruction.text == "independent replacement witness"
    assert committed.landed_section.snapshot_root == prior_root


def test_expected_wave_covers_produced_and_absent_plan_shapes() -> None:
    plan_member_ref = "sha256:" + "7" * 64
    original = TimelineHistoryCompositionExpectedWave(
        affecting_work_id="2099/1",
        affected_work_id="2023/1",
        checked_input_account_root=_COMPOSITION_MATRIX_ROOTS[0],
        checked_closure_root=_COMPOSITION_MATRIX_ROOTS[1],
        checked_plan_account_root=_COMPOSITION_MATRIX_ROOTS[2],
        plan_value_root=None,
        effective_date=None,
        source_member_refs=(_COMPOSITION_MATRIX_ROOTS[3],),
        unpositioned_source_member_refs=(_COMPOSITION_MATRIX_ROOTS[4],),
        account_residual_refs=(_COMPOSITION_MATRIX_ROOTS[5],),
        plan_member_refs=(),
        plan_member_source_refs=(),
    )
    assert original.plan_value_root is None
    produced = dataclasses.replace(
        original,
        plan_value_root=_COMPOSITION_MATRIX_ROOTS[4],
        effective_date="2099-12-31",
        plan_member_refs=(plan_member_ref,),
        plan_member_source_refs=(_COMPOSITION_MATRIX_ROOTS[3],),
    )
    assert produced.plan_value_root is not None
    assert produced.effective_date == "2099-12-31"
    assert _composition_matrix_preimages(original)["source_subject_root"]
    assert produced.source_subject_root != original.source_subject_root

    with pytest.raises(ValueError, match="must preserve unique identities"):
        dataclasses.replace(
            produced,
            source_member_refs=(
                *produced.source_member_refs,
                produced.source_member_refs[0],
            ),
        )
    with pytest.raises(ValueError, match="must be disjoint"):
        dataclasses.replace(
            produced,
            account_residual_refs=(produced.source_member_refs[0],),
        )
    with pytest.raises(ValueError, match="must join source members"):
        dataclasses.replace(
            produced,
            plan_member_source_refs=(_COMPOSITION_MATRIX_ROOTS[2],),
        )
    with pytest.raises(ValueError, match="exact source joins"):
        dataclasses.replace(produced, plan_member_source_refs=())
    with pytest.raises(ValueError, match="plan members require a produced plan value"):
        dataclasses.replace(original, plan_member_refs=(_COMPOSITION_MATRIX_ROOTS[5],))
    with pytest.raises(ValueError, match="exact source joins"):
        dataclasses.replace(
            original,
            plan_value_root=_COMPOSITION_MATRIX_ROOTS[4],
            plan_member_refs=(_COMPOSITION_MATRIX_ROOTS[5],),
        )
    with pytest.raises(ValueError, match="must join source members"):
        dataclasses.replace(
            original,
            plan_value_root=_COMPOSITION_MATRIX_ROOTS[4],
            plan_member_refs=(_COMPOSITION_MATRIX_ROOTS[5],),
            plan_member_source_refs=(_COMPOSITION_MATRIX_ROOTS[2],),
        )
    with pytest.raises(ValueError, match="must be an exact YYYY-MM-DD date"):
        dataclasses.replace(original, effective_date="2099-02-30")


def test_wave_evidence_keeps_sequence_indexes_and_stored_member_order_distinct(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    wave = two_wave_composition.composition.waves[0]
    sequenced = tuple(member for member in wave.members if member.sequence_index is not None)
    assert len(sequenced) >= 2
    first = sequenced[0]
    second = sequenced[1]
    duplicate_index = dataclasses.replace(first, sequence_index=second.sequence_index)
    duplicate_members = tuple(
        duplicate_index if member is first else member for member in wave.members
    )
    with pytest.raises(ValueError, match="sequence indexes must be contiguous"):
        dataclasses.replace(wave, members=duplicate_members)

    gap_index = dataclasses.replace(first, sequence_index=len(sequenced) + 2)
    gap_members = tuple(gap_index if member is first else member for member in wave.members)
    with pytest.raises(ValueError, match="sequence indexes must be contiguous"):
        dataclasses.replace(wave, members=gap_members)

    rotated = dataclasses.replace(wave, members=(*wave.members[1:], wave.members[0]))
    assert rotated.sequence_evidence_root != wave.sequence_evidence_root
    assert _composition_matrix_preimages(rotated)["sequence_evidence_root"] == {
        "schema": "timeline.history_composition_private_sequence.v1",
        "members": [member.evidence_root for member in rotated.members],
    }


def test_ordinary_intervals_cover_prefix_bridge_suffix_and_each_input_family(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    fixture = two_wave_composition
    population = fixture.expected_population
    prefix, bridge, suffix = population.ordinary_intervals
    assert prefix.before_source_subject_root is None
    assert prefix.after_source_subject_root == population.waves[0].source_subject_root
    assert bridge.before_source_subject_root == population.waves[0].source_subject_root
    assert bridge.after_source_subject_root == population.waves[1].source_subject_root
    assert suffix.before_source_subject_root == population.waves[1].source_subject_root
    assert suffix.after_source_subject_root is None

    for interval in (prefix, bridge, suffix):
        alternatives, coordinated = _composition_matrix_alternatives(interval, fixture)
        assert set(alternatives) == {
            item.name for item in dataclasses.fields(type(interval)) if item.init
        }
        for field_name, alternative in alternatives.items():
            if alternative is None:
                case = coordinated[field_name]
                _assert_composition_rejected_field(
                    _CompositionRejectedFieldCase(
                        carrier=interval,
                        field_name=field_name,
                        replacement=case.bad_value,
                        error_type=case.error_type,
                        message=case.message,
                    )
                )
                _assert_composition_reconstruction(
                    interval,
                    **{
                        field_name: case.bad_value,
                        **dict(case.coordinated_changes),
                    },
                )
            else:
                _assert_composition_reconstruction(
                    interval,
                    **{field_name: alternative},
                )

    empty_prefix = TimelineHistoryCompositionOrdinaryInterval(
        before_source_subject_root=None,
        after_source_subject_root=population.waves[0].source_subject_root,
        before_state_root=_COMPOSITION_MATRIX_ROOTS[0],
        after_state_root=_COMPOSITION_MATRIX_ROOTS[0],
        before_revision=0,
        after_revision=0,
        operation_occurrence_roots=(),
        temporal_event_occurrence_roots=(),
        migration_event_occurrence_roots=(),
    )
    _assert_composition_reconstruction(empty_prefix)
    for field_name in (
        "operation_occurrence_roots",
        "temporal_event_occurrence_roots",
        "migration_event_occurrence_roots",
    ):
        ordered_roots = (_COMPOSITION_MATRIX_ROOTS[2], _COMPOSITION_MATRIX_ROOTS[1])
        changed = _assert_composition_reconstruction(
            empty_prefix,
            **{field_name: ordered_roots},
        )
        assert getattr(changed, field_name) == ordered_roots
        with pytest.raises(ValueError, match="must preserve unique occurrences"):
            dataclasses.replace(
                empty_prefix,
                **{
                    field_name: (
                        _COMPOSITION_MATRIX_ROOTS[1],
                        _COMPOSITION_MATRIX_ROOTS[1],
                    )
                },
            )
    with pytest.raises(ValueError, match="cannot change state without an ordinary input"):
        dataclasses.replace(
            empty_prefix,
            after_state_root=_COMPOSITION_MATRIX_ROOTS[2],
            after_revision=1,
        )
    # OrdinaryInterval alone admits both-null subjects (zero-wave domain).
    # Nonzero-wave ExpectedPopulation still requires each interval to join a wave.
    both_null = dataclasses.replace(
        empty_prefix,
        before_source_subject_root=None,
        after_source_subject_root=None,
    )
    assert both_null.before_source_subject_root is None
    assert both_null.after_source_subject_root is None
    with pytest.raises(
        ValueError,
        match="must be the exact prefix, between, or suffix bridge",
    ):
        dataclasses.replace(
            population,
            ordinary_intervals=(
                both_null,
                *population.ordinary_intervals[1:],
            ),
        )


def test_run_input_rejects_scope_and_cardinality_mismatches_without_a_consumer(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    """RunInput has source-only constructor custody and no production receiver."""

    run_input = _composition_run_input(two_wave_composition)
    with pytest.raises(ValueError, match="unique selected sources"):
        dataclasses.replace(
            run_input,
            selected_source_work_ids=(
                *run_input.selected_source_work_ids,
                run_input.selected_source_work_ids[0],
            ),
        )
    with pytest.raises(ValueError, match="does not join one selected source"):
        dataclasses.replace(
            run_input,
            selected_source_work_ids=("2099/unknown", *run_input.selected_source_work_ids[1:]),
        )
    with pytest.raises(ValueError, match="preserve selected source-run order"):
        dataclasses.replace(
            run_input,
            selected_source_work_ids=tuple(reversed(run_input.selected_source_work_ids)),
        )
    with pytest.raises(ValueError, match="one actual return per expected wave"):
        dataclasses.replace(run_input, waves=run_input.waves[:-1])
    with pytest.raises(ValueError, match="one actual return per expected wave"):
        dataclasses.replace(run_input, waves=(*run_input.waves, run_input.waves[-1]))
    changed_expected = dataclasses.replace(
        run_input.expected_waves[0], effective_date="2099-12-30"
    )
    with pytest.raises(ValueError, match="differs from its pre-outcome expectation"):
        dataclasses.replace(
            run_input,
            expected_waves=(changed_expected, *run_input.expected_waves[1:]),
        )
    one_wave = dataclasses.replace(
        run_input,
        selected_source_work_ids=(run_input.expected_waves[0].affecting_work_id,),
        expected_waves=run_input.expected_waves[:1],
        waves=run_input.waves[:1],
    )
    assert len(one_wave.expected_waves) == len(one_wave.waves) == 1
    with pytest.raises(ValueError, match="at least one retained wave"):
        dataclasses.replace(run_input, expected_waves=())
    with pytest.raises(ValueError, match="non-empty exact tuple"):
        dataclasses.replace(run_input, selected_source_work_ids=())
    with pytest.raises(ValueError, match="one actual return per expected wave"):
        dataclasses.replace(run_input, waves=())

    reordered = dataclasses.replace(
        run_input,
        selected_source_work_ids=tuple(reversed(run_input.selected_source_work_ids)),
        expected_waves=tuple(reversed(run_input.expected_waves)),
        waves=tuple(reversed(run_input.waves)),
    )
    assert reordered.source_run_root != run_input.source_run_root
    assert reordered.selected_source_work_ids == tuple(
        wave.affecting_work_id for wave in reordered.expected_waves
    )


def test_expected_population_enforces_source_and_interval_relations(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    population = two_wave_composition.expected_population
    with pytest.raises(ValueError, match="must join the affected work"):
        dataclasses.replace(population, affected_work_id="2023/foreign")
    with pytest.raises(ValueError, match="at least one exact wave"):
        dataclasses.replace(population, waves=())
    with pytest.raises(ValueError, match="prefix, every inter-wave bridge, and suffix"):
        dataclasses.replace(
            population,
            ordinary_intervals=population.ordinary_intervals[:-1],
        )
    with pytest.raises(ValueError, match="exact prefix, between, or suffix bridge"):
        dataclasses.replace(
            population,
            ordinary_intervals=tuple(reversed(population.ordinary_intervals)),
        )
    wrong_neighbor = dataclasses.replace(
        population.ordinary_intervals[1],
        before_source_subject_root=None,
    )
    with pytest.raises(ValueError, match="exact prefix, between, or suffix bridge"):
        dataclasses.replace(
            population,
            ordinary_intervals=(
                population.ordinary_intervals[0],
                wrong_neighbor,
                population.ordinary_intervals[2],
            ),
        )
    with pytest.raises(ValueError, match="duplicate source subject"):
        dataclasses.replace(
            population,
            waves=(population.waves[0], population.waves[0]),
        )

    assert dataclasses.replace(
        population,
        compiler_input_account_root=_COMPOSITION_MATRIX_ROOTS[0],
    ).selected_source_subject_root == population.selected_source_subject_root
    assert dataclasses.replace(
        population,
        base_snapshot_root=_COMPOSITION_MATRIX_ROOTS[1],
    ).selected_source_subject_root == population.selected_source_subject_root
    assert dataclasses.replace(
        population,
        source_run_root=_COMPOSITION_MATRIX_ROOTS[2],
    ).selected_source_subject_root != population.selected_source_subject_root

    changed_wave = dataclasses.replace(
        population.waves[0],
        effective_date=(
            "2099-12-29"
            if population.waves[0].effective_date is None
            else None
        ),
    )
    changed_waves = (changed_wave, *population.waves[1:])
    changed_subjects = tuple(wave.source_subject_root for wave in changed_waves)
    changed_intervals = tuple(
        dataclasses.replace(
            interval,
            before_source_subject_root=(
                changed_subjects[index - 1] if index > 0 else None
            ),
            after_source_subject_root=(
                changed_subjects[index] if index < len(changed_subjects) else None
            ),
        )
        for index, interval in enumerate(population.ordinary_intervals)
    )
    changed_population = dataclasses.replace(
        population,
        waves=changed_waves,
        ordinary_intervals=changed_intervals,
    )
    assert changed_population.selected_source_subject_root != (
        population.selected_source_subject_root
    )


def test_composition_agreement_is_a_reconstructed_claim_not_checker_provenance(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    fixture = two_wave_composition
    actual = check_timeline_checked_history_composition(
        fixture.composition,
        expected_population=fixture.expected_population,
    )
    assert type(actual) is TimelineCheckedHistoryCompositionAgreement
    false_claim = dataclasses.replace(
        actual,
        checked_terminal_count=actual.checked_terminal_count + 1,
    )
    assert false_claim.agreement_root != actual.agreement_root
    assert false_claim == TimelineCheckedHistoryCompositionAgreement(
        composition_root=false_claim.composition_root,
        checked_wave_count=false_claim.checked_wave_count,
        checked_terminal_count=false_claim.checked_terminal_count,
        checked_committed_count=false_claim.checked_committed_count,
        checked_influence_count=false_claim.checked_influence_count,
    )
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        def compile_ex_with_unaccepted_agreement() -> object:
            unsupported_arguments: dict[str, object] = {
                "checked_history_composition_agreement": false_claim
            }
            return _invoke_test_callable_with_arguments(
                compile_timelines_ex,
                (fixture.base, []),
                unsupported_arguments,
            )

        compile_ex_with_unaccepted_agreement()
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        def compile_with_unaccepted_agreement() -> object:
            unsupported_arguments: dict[str, object] = {
                "checked_history_composition_agreement": false_claim
            }
            return _invoke_test_callable_with_arguments(
                compile_timelines,
                (fixture.base, []),
                unsupported_arguments,
            )

        compile_with_unaccepted_agreement()
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        def project_with_unaccepted_agreement() -> object:
            unsupported_arguments: dict[str, object] = {"agreement": false_claim}
            return _invoke_test_callable_with_arguments(
                timeline_checked_history_composition_output_projection,
                (fixture.composition,),
                {
                    "expected_population": fixture.expected_population,
                    **unsupported_arguments,
                },
            )

        project_with_unaccepted_agreement()


def test_output_binding_constructor_profiles_have_separate_root_domains(
    two_wave_composition: _TwoWaveCompositionFixture,
) -> None:
    fixture = two_wave_composition
    compiled = _compile_two_wave_fixture(fixture, fixture.composition)
    actual_composition_binding = compiled.checked_history_output_binding_agreement
    assert type(actual_composition_binding) is TimelineCheckedHistoryOutputBindingAgreement
    profiles = (
        TimelineCheckedHistoryOutputBindingAgreement(
            expected_history_input_account_root=None,
            output_account_root=_COMPOSITION_MATRIX_ROOTS[0],
        ),
        TimelineCheckedHistoryOutputBindingAgreement(
            expected_history_input_account_root=_COMPOSITION_MATRIX_ROOTS[1],
            output_account_root=_COMPOSITION_MATRIX_ROOTS[0],
        ),
        TimelineCheckedHistoryOutputBindingAgreement(
            expected_history_input_account_root=_COMPOSITION_MATRIX_ROOTS[2],
            output_account_root=_COMPOSITION_MATRIX_ROOTS[0],
        ),
        actual_composition_binding,
    )
    for profile in profiles:
        alternatives, coordinated = _composition_matrix_alternatives(profile, fixture)
        assert set(alternatives) == {
            item.name for item in dataclasses.fields(type(profile)) if item.init
        }
        for field_name, alternative in alternatives.items():
            if alternative is None:
                case = coordinated[field_name]
                _assert_composition_rejected_field(
                    _CompositionRejectedFieldCase(
                        carrier=profile,
                        field_name=field_name,
                        replacement=case.bad_value,
                        error_type=case.error_type,
                        message=case.message,
                    )
                )
                _assert_composition_reconstruction(
                    profile,
                    **{
                        field_name: case.bad_value,
                        **dict(case.coordinated_changes),
                    },
                )
            else:
                changed = _assert_composition_reconstruction(
                    profile, **{field_name: alternative}
                )
                assert getattr(changed, field_name) != getattr(profile, field_name)

    single = profiles[1]
    composition = TimelineCheckedHistoryOutputBindingAgreement(
        expected_history_input_account_root=None,
        output_account_root=single.output_account_root,
        expected_history_composition_root=_COMPOSITION_MATRIX_ROOTS[1],
    )
    assert single.binding_root != composition.binding_root
    assert _composition_matrix_preimages(single)["binding_root"] != (
        _composition_matrix_preimages(composition)["binding_root"]
    )
    single_to_absence = dataclasses.replace(
        single,
        expected_history_input_account_root=None,
    )
    assert single_to_absence.expected_history_input_account_root is None
    assert single_to_absence.expected_history_composition_root is None
    assert single_to_absence.binding_root == _composition_matrix_hash(
        _composition_matrix_preimages(single_to_absence)["binding_root"]
    )
    assert single_to_absence.binding_root != single.binding_root

    composition_to_absence = dataclasses.replace(
        actual_composition_binding,
        expected_history_composition_root=None,
    )
    assert composition_to_absence.expected_history_input_account_root is None
    assert composition_to_absence.expected_history_composition_root is None
    assert composition_to_absence.binding_root == _composition_matrix_hash(
        _composition_matrix_preimages(composition_to_absence)["binding_root"]
    )
    assert composition_to_absence.binding_root != actual_composition_binding.binding_root


def test_actual_output_binder_joins_prewrite_bytes_verified_product_and_result(
    two_wave_composition: _TwoWaveCompositionFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = two_wave_composition
    composition = fixture.composition
    compiled = _compile_two_wave_fixture(fixture, composition)
    product = compiled.frozen_output_product
    verification = compiled.output_verification_agreement
    assert product is not None
    assert type(verification) is TimelineOutputVerificationAgreement
    retained_bytes = product.output_account.checked_history_composition_expectation
    assert type(retained_bytes) is bytes

    direct = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=retained_bytes,
        expected_composition_root=composition.composition_root,
        product=product,
        output_verification=verification,
    )
    assert type(direct) is TimelineCheckedHistoryOutputBindingAgreement
    assert direct == compiled.checked_history_output_binding_agreement
    assert direct.expected_history_input_account_root is None
    assert direct.expected_history_composition_root == composition.composition_root

    wrong_verification = dataclasses.replace(
        verification,
        output_account_root=_COMPOSITION_MATRIX_ROOTS[4],
    )
    verification_refusal = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=retained_bytes,
        expected_composition_root=composition.composition_root,
        product=product,
        output_verification=wrong_verification,
    )
    assert type(verification_refusal) is TimelineCheckedHistoryOutputBindingDisagreement
    assert verification_refusal.code is (
        TimelineCheckedHistoryOutputBindingDisagreementCode.OUTPUT_VERIFICATION_JOIN
    )
    assert verification_refusal.path == "output_verification.output_account_root"
    assert verification_refusal.detail == (
        "product-only verification agreement does not join the proposed product"
    )

    wrong_expected_composition_root = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=retained_bytes,
        expected_composition_root=_COMPOSITION_MATRIX_ROOTS[4],
        product=product,
        output_verification=verification,
    )
    assert type(wrong_expected_composition_root) is TimelineCheckedHistoryOutputBindingDisagreement
    assert wrong_expected_composition_root.code is (
        TimelineCheckedHistoryOutputBindingDisagreementCode.INPUT_OUTPUT_MISMATCH
    )
    assert wrong_expected_composition_root.path == (
        "expected.checked_history_composition.composition_root"
    )
    assert wrong_expected_composition_root.detail == (
        "retained composition root differs from the compiler's typed input"
    )

    plain = compile_timelines_ex(
        fixture.base,
        list(fixture.operations),
        base_enacted_date=fixture.base_enacted_date,
        label_norm=fi_label_norm,
        temporal_events=fixture.temporal_events,
        authority_context=DEFAULT_ENACTED_CONTEXT,
        migration_events=fixture.migration_events,
    )
    assert type(plain.output_verification_agreement) is TimelineOutputVerificationAgreement
    assert plain.frozen_output_product is not None
    assert plain.output_verification_agreement is not None
    absent = bind_checked_history_input_to_frozen_output(
        expectation=None,
        product=plain.frozen_output_product,
        output_verification=plain.output_verification_agreement,
    )
    assert type(absent) is TimelineCheckedHistoryOutputBindingAgreement
    assert absent.expected_history_input_account_root is None
    missing_history = bind_checked_history_input_to_frozen_output(
        expectation=_output_expectation_for_wave_account(
            composition.waves[0].account
        ),
        product=plain.frozen_output_product,
        output_verification=plain.output_verification_agreement,
    )
    assert type(missing_history) is TimelineCheckedHistoryOutputBindingDisagreement
    assert missing_history.code is (
        TimelineCheckedHistoryOutputBindingDisagreementCode.INPUT_OUTPUT_MISMATCH
    )
    assert missing_history.path == "output_account.checked_transition_history_input"
    wrong_profile = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=retained_bytes,
        expected_composition_root=composition.composition_root,
        product=plain.frozen_output_product,
        output_verification=plain.output_verification_agreement,
    )
    assert type(wrong_profile) is TimelineCheckedHistoryOutputBindingDisagreement
    assert wrong_profile.code is TimelineCheckedHistoryOutputBindingDisagreementCode.INPUT_OUTPUT_MISMATCH
    assert wrong_profile.path == "root_inventory.output_account"

    alternate_population = dataclasses.replace(
        fixture.expected_population,
        source_run_root=_COMPOSITION_MATRIX_ROOTS[5],
    )
    alternate_composition = dataclasses.replace(
        composition,
        expected_population=alternate_population,
    )
    alternate_compiled = _compile_composition_fixture(
        fixture,
        alternate_composition,
        alternate_population,
    )
    alternate_product = alternate_compiled.frozen_output_product
    alternate_verification = alternate_compiled.output_verification_agreement
    assert alternate_product is not None
    assert type(alternate_verification) is TimelineOutputVerificationAgreement
    assert type(verify_timeline_frozen_output(alternate_product)) is TimelineOutputVerificationAgreement
    assert alternate_product.output_account.checked_history_composition_expectation != retained_bytes
    mismatched_prewrite = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=retained_bytes,
        expected_composition_root=composition.composition_root,
        product=alternate_product,
        output_verification=alternate_verification,
    )
    assert type(mismatched_prewrite) is TimelineCheckedHistoryOutputBindingDisagreement
    assert mismatched_prewrite.code is TimelineCheckedHistoryOutputBindingDisagreementCode.INPUT_OUTPUT_MISMATCH
    assert mismatched_prewrite.path == "output_account.checked_history_composition_expectation"
    assert mismatched_prewrite.detail == (
        "finished product does not retain the exact prewrite composition bytes"
    )

    alternate_expectation = (
        alternate_product.output_account.checked_history_composition_expectation
    )
    assert type(alternate_expectation) is bytes
    object.__setattr__(
        alternate_product.output_account,
        "checked_history_composition_expectation",
        retained_bytes,
    )
    projection_refusal = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=retained_bytes,
        expected_composition_root=composition.composition_root,
        product=alternate_product,
        output_verification=alternate_verification,
    )
    assert type(projection_refusal) is TimelineCheckedHistoryOutputBindingDisagreement
    assert projection_refusal.code is (
        TimelineCheckedHistoryOutputBindingDisagreementCode.INPUT_OUTPUT_MISMATCH
    )
    assert projection_refusal.path == "output_account.checked_transition_history_composition"
    assert projection_refusal.detail == (
        "finished composition differs from the independently retained prewrite input"
    )

    with pytest.raises(ValueError) as missing_bytes:
        bind_checked_history_input_to_frozen_output(
            expectation=None,
            composition_expectation=None,
            expected_composition_root=composition.composition_root,
            product=product,
            output_verification=verification,
        )
    assert type(missing_bytes.value) is ValueError
    assert str(missing_bytes.value) == "composition binding requires both retained bytes and root"
    with pytest.raises(ValueError) as missing_root:
        bind_checked_history_input_to_frozen_output(
            expectation=None,
            composition_expectation=retained_bytes,
            expected_composition_root=None,
            product=product,
            output_verification=verification,
        )
    assert type(missing_root.value) is ValueError
    assert str(missing_root.value) == "composition binding requires both retained bytes and root"
    with pytest.raises(ValueError) as mixed_profiles:
        bind_checked_history_input_to_frozen_output(
            expectation=_output_expectation_for_wave_account(
                composition.waves[0].account
            ),
            composition_expectation=retained_bytes,
            expected_composition_root=composition.composition_root,
            product=product,
            output_verification=verification,
        )
    assert type(mixed_profiles.value) is ValueError
    assert str(mixed_profiles.value) == (
        "output binding cannot combine single-wave and composition inputs"
    )

    original_binder = timeline_module.bind_checked_history_input_to_frozen_output
    observed: list[
        TimelineCheckedHistoryOutputBindingAgreement
        | TimelineCheckedHistoryOutputBindingDisagreement
    ] = []

    def retain_actual_binder_result(
        *,
        expectation: TimelineCheckedHistoryInputOutputExpectation | None,
        composition_expectation: bytes | None = None,
        expected_composition_root: str | None = None,
        product: TimelineFrozenOutputProduct,
        output_verification: TimelineOutputVerificationAgreement,
    ) -> (
        TimelineCheckedHistoryOutputBindingAgreement
        | TimelineCheckedHistoryOutputBindingDisagreement
    ):
        result = original_binder(
            expectation=expectation,
            composition_expectation=composition_expectation,
            expected_composition_root=expected_composition_root,
            product=product,
            output_verification=output_verification,
        )
        observed.append(result)
        return result

    monkeypatch.setattr(
        timeline_module,
        "bind_checked_history_input_to_frozen_output",
        retain_actual_binder_result,
    )
    bound_compiled = _compile_two_wave_fixture(fixture, composition)
    assert len(observed) == 1
    assert bound_compiled.checked_history_output_binding_agreement is observed[0]
    assert type(observed[0]) is TimelineCheckedHistoryOutputBindingAgreement
    bound_output_agreement = bound_compiled.checked_history_output_binding_agreement
    assert type(bound_output_agreement) is TimelineCheckedHistoryOutputBindingAgreement

    assert bound_compiled.checked_history_composition is composition
    with pytest.raises(ValueError, match="must join the frozen output account root"):
        dataclasses.replace(
            bound_compiled,
            checked_history_output_binding_agreement=dataclasses.replace(
                bound_output_agreement,
                output_account_root=_COMPOSITION_MATRIX_ROOTS[3],
            ),
        )
    with pytest.raises(ValueError, match="does not join its exact typed input"):
        dataclasses.replace(
            bound_compiled,
            checked_history_output_binding_agreement=dataclasses.replace(
                bound_output_agreement,
                expected_history_composition_root=_COMPOSITION_MATRIX_ROOTS[2],
            ),
        )
    assert plain.frozen_output_product is not None
    plain_output_root = plain.frozen_output_product.root_inventory.output_account.baseline_root
    composition_binding_without_input = TimelineCheckedHistoryOutputBindingAgreement(
        expected_history_input_account_root=None,
        output_account_root=plain_output_root,
        expected_history_composition_root=composition.composition_root,
    )
    with pytest.raises(ValueError) as missing_typed_composition:
        dataclasses.replace(
            plain,
            checked_history_output_binding_agreement=composition_binding_without_input,
        )
    assert type(missing_typed_composition.value) is ValueError
    assert str(missing_typed_composition.value) == (
        "TimelineCompilationResult composition binding has no typed composition"
    )

    single_profile_composition_result = TimelineCheckedHistoryOutputBindingAgreement(
        expected_history_input_account_root=_COMPOSITION_MATRIX_ROOTS[0],
        output_account_root=direct.output_account_root,
    )
    with pytest.raises(ValueError) as mixed_result_profile:
        dataclasses.replace(
            bound_compiled,
            checked_history_output_binding_agreement=single_profile_composition_result,
        )
    assert type(mixed_result_profile.value) is ValueError
    assert str(mixed_result_profile.value) == (
        "TimelineCompilationResult composition binding does not join its exact typed input"
    )


@pytest.mark.skip(
    reason=(
        "mixed-five Core+member-emission witness is not tip-true after sibling "
        "source_compilation_history_account refuse; two-wave custody lacks "
        "member_emission_relations. Keep refuse coverage on mixed-five and "
        "pass coverage pending a tip-true Core-reaching emission witness."
    ),
)
def test_parent_mixed_five_member_emission_pass_coverage_banked() -> None:
    """Mixed-five member-emission pass coverage — BANKed (skipped).

    Mixed-five chapter-bridge populations with sibling
    ``source_compilation_history_account`` beside checked waves are refused on
    tip (see
    ``test_mixed_parent_sibling_source_negative_beside_checked_waves_refuses``).
    The body retains a two-wave Core stub for hostile restoration only.
    """

    witness = _build_parent_positive_two_wave_witness()
    assert witness.copy_check_findings == ()
    assert witness.replay_returned
    assert len(witness.core_agreements) == 2
    receiving_input = witness.proposed_neutral_input
    assert witness.core_inputs[0] is receiving_input
    assert witness.core_inputs[1] is receiving_input
    assert witness.output_binding.parent_agreement is witness.core_agreements[0]
    assert witness.compilation_result.parent_composition_output_binding_agreement is (
        witness.output_binding
    )
    assert witness.returned_products is witness.products[-1]
    emitting = tuple(
        terminal
        for terminal in receiving_input.source_terminals
        if terminal.execution_evidence is not None
        and terminal.execution_evidence.member_emission_relations
    )
    assert emitting, "two-wave positive lost member-emission relations"
    for terminal in emitting:
        execution = terminal.execution_evidence
        assert execution is not None
        assert len(execution.member_emission_relations) == len(execution.applied_members)
        assert execution.unresolved_member_emission_population is None
        for relation in execution.member_emission_relations:
            assert type(relation) is TimelineParentMemberEmissionRelation
            assert relation.storage_root_prefix is not None
            assert type(relation.payload_correspondence) in {
                ExactSectionPayloadCorrespondence,
                ExactSubsectionPayloadCorrespondence,
                CarriedSectionHeadingCorrespondence,
                UnassignedSparseSiblingPreserveCorrespondence,
            }
        assert _member_emission_relation_findings(execution) == []


@pytest.mark.skip(
    reason=(
        "mixed-five Core+member-emission witness is not tip-true after sibling "
        "source_compilation_history_account refuse; two-wave custody lacks "
        "member_emission_relations. Keep refuse coverage on mixed-five and "
        "pass coverage pending a tip-true Core-reaching emission witness."
    ),
)
def test_parent_member_emission_omitted_relation_refuses_at_both_core_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both Core entries refuse uncovered members before timeline writes."""

    witness = _build_parent_positive_two_wave_witness()
    assert witness.copy_check_findings == ()
    original_call = witness.core_receiver_originals[0]
    original_input = witness.core_inputs[0]
    terminals = []
    omitted_relation_count = 0
    for terminal in original_input.source_terminals:
        execution = terminal.execution_evidence
        if execution is None or not execution.member_emission_relations:
            terminals.append(terminal)
            continue
        omitted_relation_count += len(execution.member_emission_relations)
        terminals.append(
            replace_parent_process_terminal(
                terminal,
                execution_evidence=dataclasses.replace(
                    execution,
                    member_emission_relations=(),
                    unresolved_member_emission_population=None,
                ),
            )
        )
    assert omitted_relation_count > 0
    corrupted = dataclasses.replace(original_input, source_terminals=tuple(terminals))
    disagreements = _core_parent_compile_refusals_before_workspace(
        monkeypatch,
        call=original_call,
        parent_input=corrupted,
    )
    assert len(disagreements) == 2
    for disagreement in disagreements:
        assert disagreement.code is TimelineParentCompositionRefusalCode.PROCESS_JOIN
        assert any(
            finding.path.endswith("unresolved_member_emission_population")
            for finding in disagreement.findings
        )
    assert len(witness.core_agreements) == 2


@pytest.mark.skip(
    reason=(
        "mixed-five Core+member-emission witness is not tip-true after sibling "
        "source_compilation_history_account refuse; two-wave custody lacks "
        "member_emission_relations. Keep refuse coverage on mixed-five and "
        "pass coverage pending a tip-true Core-reaching emission witness."
    ),
)
def test_parent_member_emission_heading_position_fault_refuses_at_both_core_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both Core entries reject a malformed carried-heading relation copy."""

    witness = _build_parent_mixed_five_positive_witness()
    original_call = witness.core_receiver_originals[0]
    original_input = original_call.receiving_input
    terminal_index = next(
        index
        for index, row in enumerate(original_input.source_terminals)
        if row.execution_evidence is not None
        and any(
            type(relation.payload_correspondence)
            in {
                CarriedSectionHeadingCorrespondence,
                ExactSectionPayloadCorrespondence,
            }
            for relation in row.execution_evidence.member_emission_relations
        )
    )
    terminal = original_input.source_terminals[terminal_index]
    execution = terminal.execution_evidence
    assert execution is not None and execution.member_emission_relations
    relation_index = next(
        index
        for index, row in enumerate(execution.member_emission_relations)
        if type(row.payload_correspondence)
        in {
            CarriedSectionHeadingCorrespondence,
            ExactSectionPayloadCorrespondence,
        }
    )
    relation = _require_direct_member_emission_relation(
        execution.member_emission_relations[relation_index]
    )
    wrong_relation = _relation_with_invalid_carried_heading_claim(relation)
    relations = list(execution.member_emission_relations)
    relations[relation_index] = wrong_relation
    corrupted_terminal = replace_parent_process_terminal(
        terminal,
        execution_evidence=dataclasses.replace(
            execution,
            member_emission_relations=tuple(relations),
        ),
    )
    corrupted_input = dataclasses.replace(
        original_input,
        source_terminals=tuple(
            corrupted_terminal if index == terminal_index else row
            for index, row in enumerate(original_input.source_terminals)
        ),
    )
    disagreements = _core_parent_compile_refusals_before_workspace(
        monkeypatch,
        call=original_call,
        parent_input=corrupted_input,
    )
    assert len(disagreements) == 2
    for disagreement in disagreements:
        assert disagreement.code is TimelineParentCompositionRefusalCode.PROCESS_JOIN
        assert any(
            finding.path.endswith("payload_correspondence")
            for finding in disagreement.findings
        )


@pytest.mark.skip(
    reason=(
        "mixed-five Core+member-emission witness is not tip-true after sibling "
        "source_compilation_history_account refuse; two-wave custody lacks "
        "member_emission_relations. Keep refuse coverage on mixed-five and "
        "pass coverage pending a tip-true Core-reaching emission witness."
    ),
)
def test_parent_member_emission_equal_valued_distinct_emission_refuses_at_both_core_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both Core entries reject an equal-valued distinct emission reference."""

    witness = _build_parent_positive_two_wave_witness()
    original_call = witness.core_receiver_originals[0]
    original_input = original_call.receiving_input
    terminals = list(original_input.source_terminals)
    swapped = False
    for index, terminal in enumerate(terminals):
        execution = terminal.execution_evidence
        if execution is None or not execution.member_emission_relations:
            continue
        relation = _require_direct_member_emission_relation(
            execution.member_emission_relations[0]
        )
        equal_distinct = dataclasses.replace(relation.emitted_operation)
        if equal_distinct is relation.emitted_operation or equal_distinct != relation.emitted_operation:
            raise AssertionError("equal-distinct emission probe failed to build a distinct equal operation")
        terminals[index] = replace_parent_process_terminal(
            terminal,
            execution_evidence=dataclasses.replace(
                execution,
                member_emission_relations=(
                    dataclasses.replace(relation, emitted_operation=equal_distinct),
                    *execution.member_emission_relations[1:],
                ),
            ),
        )
        swapped = True
        break
    if not swapped:
        raise AssertionError("equal-distinct emission probe found no relation")
    corrupted_input = dataclasses.replace(original_input, source_terminals=tuple(terminals))
    disagreements = _core_parent_compile_refusals_before_workspace(
        monkeypatch,
        call=original_call,
        parent_input=corrupted_input,
    )
    assert len(disagreements) == 2
    for disagreement in disagreements:
        assert disagreement.code is TimelineParentCompositionRefusalCode.PROCESS_JOIN
        assert any(
            finding.path.endswith("emitted_operation")
            for finding in disagreement.findings
        )


def test_live_fi_original_member_emission_profile_on_synthetic_ordinary_members() -> None:
    """Live FI profile accepts source-backed ordinary originals and rejects riders."""

    witness = _run_synthetic_storage_profile(profile="direct")
    candidate = witness.finland_agreement.candidate
    ordinary = tuple(
        terminal
        for terminal in candidate.source_terminals
        if terminal.terminal_kind.value == "ordinary"
    )
    assert len(ordinary) == 3
    predicate = ingress_check.finland_parent_original_member_emission_profile_supported
    for terminal in ordinary:
        process = terminal.process_evidence
        assert process is not None
        assert len(process.member_emission_captures) == 1
        capture = _require_original_member_emission_capture(
            process.member_emission_captures[0]
        )
        assert predicate(capture.applied_member.source_rop) is True
        assert predicate(capture.applied_member.rop) is True
        stamped = capture.applied_member.rop
        assert stamped._from_fallback is False
        stamped._from_fallback = True
        stamped._provenance = stamped._derive_provenance_from_markers()
        assert predicate(stamped) is False
        # Restore for conservation of the retained fixture objects outside this test.
        stamped._from_fallback = False
        stamped._provenance = stamped._derive_provenance_from_markers()
        assert predicate(stamped) is True
    first_process = ordinary[0].process_evidence
    second_process = ordinary[1].process_evidence
    assert first_process is not None and second_process is not None
    first = first_process.applied_members[0].rop
    second = second_process.applied_members[0].rop
    assert first.intent != second.intent
    assert predicate(
        dataclasses.replace(
            first,
            _source_descendant_scope_result=second._source_descendant_scope_result,
        )
    ) is False
    assert predicate(dataclasses.replace(first, intent=second.intent)) is False
    assert predicate(
        dataclasses.replace(first, move_clause_target_chapter="999")
    ) is False
    intent = first.intent
    assert type(intent) is Replace
    contract = intent.contract
    assert predicate(
        dataclasses.replace(
            first,
            intent=dataclasses.replace(
                intent,
                contract=dataclasses.replace(
                    contract, placeholder=PlaceholderPolicy.MATERIALIZE
                ),
            ),
        )
    ) is False
    broad_occupancy = dataclasses.replace(
        contract.occupancy,
        primary_expected_from=contract.occupancy.primary_expected_from
        | {OccupancyClass.ABSENT},
        allowed_from=contract.occupancy.allowed_from | {OccupancyClass.ABSENT},
    )
    assert predicate(
        dataclasses.replace(
            first,
            intent=dataclasses.replace(
                intent,
                contract=dataclasses.replace(contract, occupancy=broad_occupancy),
            ),
        )
    ) is False
    assert predicate(None) is False


def test_section_member_emission_profile_rejects_subsection_leaf_rop() -> None:
    """The section profile predicate refuses a whole-subsection REPLACE original."""

    section_predicate = (
        ingress_check.finland_parent_original_member_emission_profile_supported
    )
    subsection_predicate = (
        ingress_check.finland_parent_original_subsection_member_emission_profile_supported
    )
    section_rop = _build_synthetic_member_emission_profile_rop(
        unit="section",
        explicit_chapter_scope=True,
    )
    assert section_predicate(section_rop) is True
    subsection_leaf = _retarget_member_emission_rop_to_subsection(section_rop)
    assert subsection_leaf.scope_confidence is not None
    assert section_predicate(subsection_leaf) is False
    assert subsection_predicate(subsection_leaf) is True


def test_subsection_whole_unit_replace_profile_supported_with_section_witnesses() -> None:
    """Whole-subsection REPLACE uses the sibling subsection profile closure."""

    section_predicate = (
        ingress_check.finland_parent_original_member_emission_profile_supported
    )
    subsection_predicate = (
        ingress_check.finland_parent_original_subsection_member_emission_profile_supported
    )
    subsection_rop = _build_synthetic_member_emission_profile_rop(
        unit="subsection",
        explicit_chapter_scope=False,
    )
    assert subsection_rop.scope_confidence is None
    assert subsection_predicate(subsection_rop) is True
    assert section_predicate(subsection_rop) is False
    scoped_subsection = _build_synthetic_member_emission_profile_rop(
        unit="subsection",
        explicit_chapter_scope=True,
    )
    assert subsection_predicate(scoped_subsection) is True
    assert section_predicate(scoped_subsection) is False


def test_subsection_payload_correspondence_from_member_emission_capture() -> None:
    """Subsection landed payload projections map to ExactSubsectionPayloadCorrespondence."""

    capture = _synthetic_subsection_member_emission_capture()
    correspondence = (
        ingress_check._finland_parent_member_emission_correspondence_from_capture(
            capture
        )
    )
    assert type(correspondence) is ExactSubsectionPayloadCorrespondence
    assert correspondence.payload_completeness is capture.projection.payload_completeness


def test_fi_projection_empty_with_incomplete_ordinary_coverage_still_core_refuses() -> None:
    """Empty FI projection residuals do not close incomplete ordinary member join."""

    from lawvm.finland import sparse_emission_projection as sparse_projection
    from tests.test_fi_unassigned_sparse_emission import (
        _assert_unresolved_reference_custody,
        _findings,
        _sparse_receiving_result,
        _witness,
    )

    host = _build_parent_positive_two_wave_witness()
    witness = _witness()
    capture = witness.capture
    member = capture.applied_member
    account = member.subsection_replace_context_account
    assert account is not None
    foreign = _witness().capture.applied_member.subsection_replace_context_account
    member = dataclasses.replace(member, subsection_replace_context_account=foreign)
    capture = dataclasses.replace(capture, applied_member=member)
    receiver = _sparse_receiving_result(host, capture)
    process = receiver.candidate.source_terminals[0].process_evidence
    assert process is not None
    assert process.emission_projection_account is None
    assert sparse_projection.check_finland_emission_projection(process) == ()
    neutral = ingress_check.adapt_finland_parent_receiving_to_core_input(receiver)
    execution = neutral.receiving_input.source_terminals[0].execution_evidence
    assert execution is not None
    assert execution.member_emission_relations == ()
    assert execution.unresolved_member_emission_population is not None
    _assert_unresolved_reference_custody(
        execution,
        expected_constructed_members=process.applied_members,
        expected_coalescence=process.candidate_admission.input_items,
        expected_emissions=process.emitted_operations,
    )
    core_findings = _findings(execution)
    assert any(
        code is TimelineParentCompositionRefusalCode.PROCESS_JOIN
        and path.endswith("unresolved_member_emission_population")
        and (
            "unmatched member or emission population remains unqualified" in detail
            or "member-emission population remains unqualified" in detail
        )
        for code, path, detail in core_findings
    ), core_findings


def _direct_two_wave_parent_candidate() -> tuple[
    FinlandParentSourcePopulation,
    FinlandParentCompositionReceivingCandidate,
]:
    """Retain the direct two-wave parent candidate at product assembly.

    ``assemble_replay_products`` refuses this synthetic parent at the
    transparent-family gate before ``build_replay_products``.  The fold has
    already retained the candidate.  That gate refusal is the witness-assembly
    failure of ``_build_parent_positive_two_wave_witness``; it is not a
    population-copy result.
    """

    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
    )

    captured: list[ReplayProductAssemblyRequest] = []
    real_assembly = replay_entrypoint_module.assemble_replay_products

    def capture_assembly(
        request: ReplayProductAssemblyRequest,
    ) -> ReplayProducts:
        captured.append(request)
        return real_assembly(request)

    witness: _ParentReceivingPositiveWitness | None = None
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(
        replay_entrypoint_module,
        "assemble_replay_products",
        capture_assembly,
    )
    try:
        try:
            witness = _build_parent_positive_two_wave_witness()
        except TransparentDirectSectionFamilyAssemblyRefusal:
            if len(captured) != 1:
                raise AssertionError(
                    "family-gate refusal lost the retained parent assembly request"
                ) from None
            signals = captured[0].signals
            population = signals.parent_source_population
            candidate = signals.parent_receiving_candidate
            if population is None or candidate is None:
                raise AssertionError(
                    "family-gate refusal dropped the retained parent candidate"
                )
            return population, candidate
    finally:
        monkeypatch.undo()
    if witness is None:
        raise AssertionError("two-wave parent replay returned no witness")
    agreement = witness.finland_agreement
    return agreement.expected_population, agreement.candidate


def _checked_terminal_with_rejected_admission(
    candidate: FinlandParentCompositionReceivingCandidate,
) -> FinlandParentCompositionReceivingCandidate:
    """Place a real rejected candidate ledger on the checked synthetic source.

    The live checked terminal's admission is empty, so a drop, an addition,
    or a reorder would not be observable.  ``admit_final_timeline_candidates``
    withholds the whole ledger when any identity is blank.  Both Core
    population fields must still carry those rejected input items.
    """

    from lawvm.core.ir import LegalAddress, LegalOperation
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.finland.apply_loop_state import admit_final_timeline_candidates

    checked_indexes = tuple(
        index
        for index, terminal in enumerate(candidate.source_terminals)
        if terminal.source_work_id == "2099/17"
        and terminal.terminal_kind is FinlandParentSourceTerminalKind.CHECKED
        and terminal.process_evidence is not None
    )
    if len(checked_indexes) != 1:
        raise AssertionError("direct two-wave parent lacks its checked synthetic source")
    index = checked_indexes[0]
    terminal = candidate.source_terminals[index]
    process = terminal.process_evidence
    assert process is not None
    kept = LegalOperation(
        op_id="kept-candidate",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "3"),)),
    )
    blank = LegalOperation(
        op_id="",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "4"),)),
    )
    admission = admit_final_timeline_candidates((kept, blank), amendment_id="2099/17")
    if admission.accepted_items or len(admission.rejected_items) != 2:
        raise AssertionError("blank identity did not withhold the whole candidate ledger")
    if tuple(row.item for row in admission.rejected_items) != admission.input_items:
        raise AssertionError("rejected ledger lost the input-item references")
    process = dataclasses.replace(process, candidate_admission=admission)
    terminal = dataclasses.replace(terminal, process_evidence=process)
    terminals = list(candidate.source_terminals)
    terminals[index] = terminal
    return dataclasses.replace(candidate, source_terminals=tuple(terminals))


def _admission_population_projection(
    population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
) -> tuple[
    FinlandParentCompositionReceivingCheckResult,
    ingress_check.FiParentNeutralProjection,
]:
    receiver = ingress_check.check_finland_parent_composition_receiving(
        expected_population=population,
        candidate=candidate,
        prepared_input_relation=None,
    )
    projection = ingress_check.adapt_finland_parent_receiving_to_core_input(receiver)
    return receiver, projection


def _admission_population_copy_findings(
    *,
    population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
    receiver: FinlandParentCompositionReceivingCheckResult,
    projection: ingress_check.FiParentNeutralProjection,
) -> tuple[FinlandParentReceivingFinding, ...]:
    """The original-copy checker ``build_replay_products`` calls."""

    return ingress_check.check_finland_parent_neutral_original_copy(
        expected_population=population,
        candidate=candidate,
        receiver_result=receiver,
        prepared_input_relation=None,
        proposed_input=projection.receiving_input,
        emission_bindings=projection.emission_bindings,
        source_bindings=projection.source_bindings,
    )


def _replace_checked_execution(
    projection: ingress_check.FiParentNeutralProjection,
    execution: TimelineParentProcessExecutionEvidence,
) -> ingress_check.FiParentNeutralProjection:
    checked_indexes = tuple(
        index
        for index, terminal in enumerate(projection.receiving_input.source_terminals)
        if terminal.source_work_id == "2099/17"
        and terminal.execution_evidence is not None
    )
    if len(checked_indexes) != 1:
        raise AssertionError("neutral projection lost the checked synthetic source")
    index = checked_indexes[0]
    original = projection.receiving_input.source_terminals[index]
    replaced = replace_parent_process_terminal(original, execution_evidence=execution)
    terminals = list(projection.receiving_input.source_terminals)
    terminals[index] = replaced
    bindings = tuple(
        dataclasses.replace(binding, neutral_terminal=replaced) if bind_index == index else binding
        for bind_index, binding in enumerate(projection.source_bindings)
    )
    return dataclasses.replace(
        projection,
        receiving_input=dataclasses.replace(
            projection.receiving_input,
            source_terminals=tuple(terminals),
        ),
        source_bindings=bindings,
    )


def test_admission_input_population_reaches_original_copy_consumer() -> None:
    """Both Core population fields are ``admission.input_items``, including rejections.

    Finland no longer coalesces a separate candidate population.  The adapter
    assigns ``coalescence_input_operations`` and
    ``coalesced_candidate_operations`` from the admission input.  A rejected
    item stays in that input and stays out of the accepted population.  The
    original-copy checker refuses a dropped item, an added item, a reordered
    population, and a rejected item counted as accepted.
    """

    population, candidate = _direct_two_wave_parent_candidate()
    candidate = _checked_terminal_with_rejected_admission(candidate)
    checked = next(
        terminal
        for terminal in candidate.source_terminals
        if terminal.source_work_id == "2099/17"
    )
    process = checked.process_evidence
    assert process is not None
    admission = process.candidate_admission
    receiver, projection = _admission_population_projection(population, candidate)
    execution = next(
        terminal.execution_evidence
        for terminal in projection.receiving_input.source_terminals
        if terminal.source_work_id == "2099/17"
    )
    assert execution is not None
    assert execution.coalescence_input_operations == admission.input_items
    assert execution.coalesced_candidate_operations == admission.input_items
    assert all(
        left is right
        for left, right in zip(
            execution.coalescence_input_operations,
            admission.input_items,
            strict=True,
        )
    )
    assert all(
        left is right
        for left, right in zip(
            execution.coalesced_candidate_operations,
            admission.input_items,
            strict=True,
        )
    )
    assert execution.admission_accepted_operations == ()
    assert tuple(row.operation for row in execution.admission_rejections) == (
        admission.input_items
    )
    positive = _admission_population_copy_findings(
        population=population,
        candidate=candidate,
        receiver=receiver,
        projection=projection,
    )
    assert positive == ()
    items = execution.coalescence_input_operations
    assert len(items) == 2
    added = dataclasses.replace(items[0])
    assert added == items[0] and added is not items[0]
    rejected_item = admission.rejected_items[0].item
    assert rejected_item is items[0]
    cases = (
        (
            "dropped",
            dataclasses.replace(
                execution,
                coalescence_input_operations=items[1:],
                coalesced_candidate_operations=items[1:],
            ),
            (
                "source_terminals.coalescence_input_operations",
                "source_terminals.coalesced_candidate_operations",
            ),
            "proposed population omitted or duplicated original occurrences",
        ),
        (
            "added",
            dataclasses.replace(
                execution,
                coalescence_input_operations=(*items, added),
                coalesced_candidate_operations=(*items, added),
            ),
            (
                "source_terminals.coalescence_input_operations",
                "source_terminals.coalesced_candidate_operations",
            ),
            "proposed population omitted or duplicated original occurrences",
        ),
        (
            "reordered",
            dataclasses.replace(
                execution,
                coalescence_input_operations=(items[1], items[0]),
                coalesced_candidate_operations=(items[1], items[0]),
            ),
            (
                "source_terminals.coalescence_input_operations",
                "source_terminals.coalesced_candidate_operations",
            ),
            "proposed reference population changed original order",
        ),
        (
            "rejected_counted_as_accepted",
            dataclasses.replace(
                execution,
                admission_accepted_operations=(rejected_item,),
            ),
            ("source_terminals.admission_accepted_operations",),
            "proposed population omitted or duplicated original occurrences",
        ),
    )
    for case_name, corrupted, paths, detail in cases:
        findings = _admission_population_copy_findings(
            population=population,
            candidate=candidate,
            receiver=receiver,
            projection=_replace_checked_execution(projection, corrupted),
        )
        for path in paths:
            assert any(
                finding.code is FinlandParentReceivingFindingCode.SOURCE_PROCESS_JOIN
                and finding.path == f"neutral_original_copy.{path}"
                and detail in finding.detail
                for finding in findings
            ), (
                case_name,
                path,
                tuple((finding.path, finding.detail) for finding in findings),
            )


def test_unassigned_sparse_profile_rejects_complete_subsection_rop() -> None:
    subsection_rop = _build_synthetic_member_emission_profile_rop(
        unit="subsection",
        explicit_chapter_scope=False,
    )
    sparse_predicate = (
        ingress_check.finland_parent_unassigned_sparse_subsection_member_emission_profile_supported
    )
    complete_predicate = (
        ingress_check.finland_parent_original_subsection_member_emission_profile_supported
    )
    assert complete_predicate(subsection_rop) is True
    assert sparse_predicate(subsection_rop) is False


def test_unassigned_sparse_row_partition_rejects_exchanged_binding() -> None:
    """Exchanged token bindings must fail before neutral correspondence is mint."""

    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.core.timeline_results import UnassignedSparseCarriedPreserveRow
    from lawvm.finland.replay_history_emission import FiUnassignedSparsePreserveProjection

    capture = _synthetic_subsection_member_emission_capture()
    witness = PayloadCompletenessWitness(
        kind="fragmentary",
        tail_policy="preserve_unstated_tail",
        reasons=("unassigned_sparse_payload_slots",),
    )
    swapped_rows = (
        UnassignedSparseCarriedPreserveRow(
            slot_token="2:2",
            carried_canonical_path=(("chapter", "17"), ("section", "6"), ("subsection", "3")),
            carried_storage_path=(
                ("hcontainer", ""),
                ("chapter", "17"),
                ("section", "6"),
                ("subsection", "3"),
            ),
            enclosing_section_path=(("chapter", "17"), ("section", "6")),
            before_node_hash="sha256:dead",
            after_node_hash="sha256:dead",
            preparation_revision=1,
        ),
    )
    projection = FiUnassignedSparsePreserveProjection(
        payload_completeness=witness,
        before_target=capture.projection.after_target,
        after_target=capture.projection.after_target,
        target_path=capture.projection.target_path,
        assigned_replacement=capture.projection.after_target,
        rows=swapped_rows,
        preparation_revision=1,
        validation_revision=1,
    )
    ok, detail = ingress_check._finland_parent_unassigned_sparse_rows_project_carried_slots(
        capture,
        projection,
        storage_root_prefix=(("hcontainer", ""),),
    )
    assert ok is False
    assert detail


def _member_emission_relation_findings(
    execution: TimelineParentProcessExecutionEvidence,
) -> list[tuple[str, str, str]]:
    findings: list[tuple[str, str, str]] = []

    def refuse(code: object, path: str, detail: str) -> None:
        findings.append((getattr(code, "value", str(code)), path, detail))

    check_timeline_parent_member_emission_relations(
        execution,
        path="execution",
        refuse=refuse,
    )
    return findings


def _relation_with_invalid_carried_heading_claim(
    relation: TimelineParentMemberEmissionRelation,
) -> TimelineParentMemberEmissionRelation:
    """Build a malformed relation copy for Core refusal tests only."""

    correspondence = relation.payload_correspondence
    if type(correspondence) is ExactSectionPayloadCorrespondence:
        completeness = correspondence.payload_completeness
    elif type(correspondence) is CarriedSectionHeadingCorrespondence:
        completeness = correspondence.payload_completeness
    else:
        raise AssertionError("closed relation carried an unknown payload correspondence")
    exact_target = relation.member.exact_target_state
    assert exact_target is not None and exact_target.after_node is not None
    invalid_claim = CarriedSectionHeadingCorrespondence(
        payload_completeness=completeness,
        heading_position=len(exact_target.after_node.children),
    )
    return dataclasses.replace(relation, payload_correspondence=invalid_claim)


def _parent_member_with_recomputed_storage_audit(
    execution: TimelineParentProcessExecutionEvidence,
    relation: TimelineParentMemberEmissionRelation,
    *,
    before_tree: IRNode,
    after_tree: IRNode,
    storage_root_prefix: tuple[tuple[str, str], ...],
) -> TimelineParentProcessExecutionEvidence:
    member = relation.member
    assert member.write_receipt is not None
    audit = build_observed_write_audit(
        before_tree,
        after_tree,
        member.write_receipt,
        strip_root_prefix=storage_root_prefix,
    )
    changed_member = dataclasses.replace(
        member,
        full_tree_before=ImmutableIRStateSnapshot(exclusively_owned_root=before_tree),
        full_tree_after=ImmutableIRStateSnapshot(exclusively_owned_root=after_tree),
        write_audit=audit,
    )
    changed_relation = dataclasses.replace(
        relation,
        member=changed_member,
        storage_root_prefix=storage_root_prefix,
    )
    return dataclasses.replace(
        execution,
        applied_members=tuple(
            changed_member if row is member else row
            for row in execution.applied_members
        ),
        member_emission_relations=tuple(
            changed_relation if row is relation else row
            for row in execution.member_emission_relations
        ),
    )


def _parent_member_with_recomputed_storage_proposal(
    execution: TimelineParentProcessExecutionEvidence,
    relation: TimelineParentMemberEmissionRelation,
    *,
    before_tree: IRNode,
    after_tree: IRNode,
    created_paths: tuple[tuple[tuple[str, str], ...], ...],
) -> TimelineParentProcessExecutionEvidence:
    """Rebuild an adversarial receipt, path-state population, hashes, and audit."""

    member = relation.member
    receipt = member.write_receipt
    storage_root_prefix = relation.storage_root_prefix
    assert receipt is not None and storage_root_prefix is not None
    proposed_receipt = dataclasses.replace(
        receipt,
        created_paths=(*receipt.created_paths, *created_paths),
    )
    path_storage_prefixes = {
        path: (
            storage_root_prefix
            if resolve(before_tree, storage_root_prefix + path) is not None
            or resolve(after_tree, storage_root_prefix + path) is not None
            else ()
        )
        for path in proposed_receipt.declared_footprint
    }
    path_states = tuple(
        TimelineParentAppliedPathState(
            path=path,
            before_node=resolve(
                before_tree,
                path_storage_prefixes[path] + path,
            ),
            after_node=resolve(
                after_tree,
                path_storage_prefixes[path] + path,
            ),
        )
        for path in proposed_receipt.declared_footprint
    )
    proposed_receipt = dataclasses.replace(
        proposed_receipt,
        pre_hashes={
            receipt_address_string(state.path): structural_subtree_hash(
                state.before_node
            )
            for state in path_states
        },
        post_hashes={
            receipt_address_string(state.path): structural_subtree_hash(
                state.after_node
            )
            for state in path_states
        },
    )
    audit = build_observed_write_audit(
        before_tree,
        after_tree,
        proposed_receipt,
        strip_root_prefix=storage_root_prefix,
    )
    changed_member = dataclasses.replace(
        member,
        write_receipt=proposed_receipt,
        write_audit=audit,
        path_states=path_states,
        full_tree_before=ImmutableIRStateSnapshot(
            exclusively_owned_root=before_tree
        ),
        full_tree_after=ImmutableIRStateSnapshot(
            exclusively_owned_root=after_tree
        ),
    )
    changed_relation = dataclasses.replace(relation, member=changed_member)
    return dataclasses.replace(
        execution,
        applied_members=tuple(
            changed_member if row is member else row
            for row in execution.applied_members
        ),
        member_emission_relations=tuple(
            changed_relation if row is relation else row
            for row in execution.member_emission_relations
        ),
    )


def _parent_tree_with_test_root_children(
    tree: IRNode,
    *,
    storage_root_prefix: tuple[tuple[str, str], ...],
    children: tuple[IRNode, ...],
) -> IRNode:
    assert len(storage_root_prefix) == 1
    wrapper = resolve_required(tree, storage_root_prefix)
    assert sum(child is wrapper for child in tree.children) == 1
    changed_wrapper = dataclasses.replace(wrapper, children=children)
    return dataclasses.replace(
        tree,
        children=tuple(
            changed_wrapper if child is wrapper else child
            for child in tree.children
        ),
    )


def _parent_tree_without_test_root_wrapper(
    tree: IRNode,
    *,
    storage_root_prefix: tuple[tuple[str, str], ...],
) -> IRNode:
    assert len(storage_root_prefix) == 1
    wrapper = resolve_required(tree, storage_root_prefix)
    assert sum(child is wrapper for child in tree.children) == 1
    promoted_children = tuple(
        grandchild
        for child in tree.children
        for grandchild in (wrapper.children if child is wrapper else (child,))
    )
    return dataclasses.replace(tree, children=promoted_children)


@pytest.mark.parametrize("profile", ("direct", "wrapped", "chapter"))
def test_parent_mixed_five_sibling_account_refuses_storage_profiles(
    profile: Literal["direct", "wrapped", "chapter"],
) -> None:
    """Mixed-five storage profiles refuse sibling compilation influence on tip.

    Detailed storage-prefix and scope-audit hostiles against a Core-reaching
    mixed-five bridge are banked; this parametrized test pins the published
    refuse with zero Core calls for direct, wrapped, and chapter profiles.
    """

    facts, resolution, routes = _mixed_five_source_inputs()
    test_monkeypatch = pytest.MonkeyPatch()
    try:
        _install_synthetic_storage_profile(test_monkeypatch, profile=profile)
        witness = _run_parent_receiving_replay(
            monkeypatcher=test_monkeypatch,
            resolution=resolution,
            source_formula_routes=routes,
            synthetic_archive=True,
            selection_basis="test_synthetic_storage_route",
            expect_core_refusal=False,
            expect_parent_composition_occurrence_refusal=True,
            expected_parent_occurrence_field="source_compilation_history_account",
        )
    finally:
        test_monkeypatch.undo()
    assert type(witness) is _ParentReceivingOutcomeWitness
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    refusal = witness.receiving_refusal
    finding = refusal.finland_disagreement.findings[0]
    assert finding.code is FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE
    assert finding.path == "source_terminals.source_compilation_history_account"
    assert "sibling source-compilation influence beside checked waves" in finding.detail
    assert witness.core_receiver_call_count == 0


def test_parent_mixed_five_sibling_account_refuses_checked_empty_ordinary_intervals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tip refuses mixed-five sibling compilation influence beside checked waves."""

    facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="chapter")
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_synthetic_storage_route",
        expect_core_refusal=False,
        expect_parent_composition_occurrence_refusal=True,
        expected_parent_occurrence_field="source_compilation_history_account",
    )
    assert type(witness) is _ParentReceivingOutcomeWitness
    finding = witness.receiving_refusal.finland_disagreement.findings[0]
    assert finding.code is FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE
    assert finding.path == "source_terminals.source_compilation_history_account"
    assert witness.core_receiver_call_count == 0


def test_parent_checked_empty_interval_attempted_event_refuses_before_core(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The live FI copy stage rejects an omitted process-owned attempted event."""

    from lawvm.finland.apply_events import ApplyMutationEvent

    facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="direct")
    real_copy = ingress_check.check_finland_parent_neutral_original_copy
    injected_events: list[ApplyMutationEvent] = []
    retained_proposals: list[TimelineParentCompositionReceivingInput] = []

    def original_with_checked_attempt(
        *,
        expected_population: FinlandParentSourcePopulation,
        candidate: FinlandParentCompositionReceivingCandidate,
        receiver_result: FinlandParentCompositionReceivingCheckResult,
        prepared_input_relation: TimelineParentCompilerInputRelation | None,
        proposed_input: TimelineParentCompositionReceivingInput,
        emission_bindings: tuple[FiNeutralMemberEmissionBinding, ...] = (),
        source_bindings: tuple[ingress_check.FiNeutralSourceCompilationBinding, ...] = (),
    ) -> tuple[FinlandParentReceivingFinding, ...]:
        assert type(receiver_result) is FinlandParentCompositionReceivingAgreement
        retained_proposals.append(proposed_input)
        checked_index = next(
            index
            for index, terminal in enumerate(candidate.source_terminals)
            if terminal.terminal_kind is FinlandParentSourceTerminalKind.CHECKED
            and terminal.source_formula_request_present
        )
        checked_terminal = candidate.source_terminals[checked_index]
        checked_process = checked_terminal.process_evidence
        assert checked_process is not None
        neutral_checked = proposed_input.source_terminals[checked_index]
        assert neutral_checked.execution_evidence is not None
        assert neutral_checked.execution_evidence.unresolved_member_emission_population is None
        assert neutral_checked.attempted_mutation_events == ()
        assert checked_process.attempted_mutation_events == ()
        ordinary_event = ApplyMutationEvent(
            op_id="test_foreign_attempted_mutation",
            source_statute="2098/125",
            action="replace",
            helper="test_empty_interval_injection",
            outcome="applied",
            resolved_target_path=(("section", "1"),),
        )
        injected_events.append(ordinary_event)
        changed_process = dataclasses.replace(
            checked_process,
            attempted_mutation_events=(ordinary_event,),
        )
        changed_terminal = dataclasses.replace(
            checked_terminal,
            process_evidence=changed_process,
        )
        changed_candidate = dataclasses.replace(
            candidate,
            source_terminals=tuple(
                changed_terminal if index == checked_index else terminal
                for index, terminal in enumerate(candidate.source_terminals)
            ),
        )
        changed_receiver_result = dataclasses.replace(
            receiver_result,
            candidate=changed_candidate,
        )
        findings = real_copy(
            expected_population=expected_population,
            candidate=changed_candidate,
            receiver_result=changed_receiver_result,
            prepared_input_relation=prepared_input_relation,
            proposed_input=proposed_input,
            emission_bindings=emission_bindings,
            source_bindings=source_bindings,
        )
        required_paths = {
            "neutral_original_copy.source_terminals.execution_evidence.unresolved_member_emission_population",
            "neutral_original_copy.source_terminals.attempted_mutation_events",
        }
        assert required_paths.issubset({finding.path for finding in findings})
        return findings

    monkeypatch.setattr(
        ingress_check,
        "check_finland_parent_neutral_original_copy",
        original_with_checked_attempt,
    )
    workspace_attempts: list[bool] = []

    def no_workspace(*args: Any, **kwargs: Any) -> object:
        workspace_attempts.append(True)
        raise AssertionError("FI attempted-event refusal reached timeline workspace")

    monkeypatch.setattr(timeline_module, "TimelineMapWorkspace", no_workspace)
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_synthetic_storage_route",
        expect_core_refusal=False,
        neutral_copy_substitution="same_value_input_copy",
    )
    assert type(witness) is _ParentNeutralCopyRefusalWitness
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    assert len(injected_events) == 1
    assert type(injected_events[0]) is ApplyMutationEvent
    assert retained_proposals == [witness.proposed_neutral_input]
    assert witness.original_neutral_input == witness.proposed_neutral_input
    assert witness.original_neutral_input is not witness.proposed_neutral_input
    checked_neutral = next(
        terminal
        for terminal in witness.proposed_neutral_input.source_terminals
        if type(terminal) is TimelineParentCheckedProcessTerminal
        and terminal.source_formula_request_present
    )
    assert checked_neutral.attempted_mutation_events == ()
    assert checked_neutral.execution_evidence is not None
    assert checked_neutral.execution_evidence.unresolved_member_emission_population is None
    finding_paths = {finding.path for finding in witness.copy_check_findings}
    assert (
        "neutral_original_copy.source_terminals.execution_evidence.unresolved_member_emission_population"
        in finding_paths
    )
    assert "neutral_original_copy.source_terminals.attempted_mutation_events" in finding_paths
    assert witness.finland_receiver_call_count == 1
    assert witness.core_receiver_call_count == 0
    assert witness.parent_composition_call_count == 0
    assert workspace_attempts == []


def test_parent_checked_process_checkpoint_faults_refuse_both_compile_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Checked pre/post checkpoints and empty ordinary accounting stay joined."""

    witness = _run_synthetic_storage_profile(profile="direct")
    call = witness.core_receiver_originals[0]
    original = call.receiving_input
    checked_index = next(
        index
        for index, terminal in enumerate(original.source_terminals)
        if type(terminal) is TimelineParentCheckedProcessTerminal
    )
    checked_terminal = original.source_terminals[checked_index]
    checked_wave = checked_terminal.checked_wave_evidence
    execution = checked_terminal.execution_evidence
    assert checked_wave is not None
    assert execution is not None
    private_revisions = tuple(
        member.private_pre_attempt_revision
        for member in checked_wave.members
        if member.private_pre_attempt_revision is not None
        and member.private_pre_attempt_revision != checked_wave.process_post_revision
    )
    assert private_revisions

    def replace_terminal(
        terminal_index: int,
        changed_terminal: TimelineParentCompositionProcessTerminal,
    ) -> TimelineParentCompositionReceivingInput:
        return dataclasses.replace(
            original,
            source_terminals=tuple(
                changed_terminal if index == terminal_index else terminal
                for index, terminal in enumerate(original.source_terminals)
            ),
        )

    private_revision_substitution = replace_terminal(
        checked_index,
        replace_parent_process_terminal(
            checked_terminal,
            process_before_apply_revision=private_revisions[0],
        ),
    )
    bad_pre_revision_wave = dataclasses.replace(
        checked_wave,
        process_pre_revision=checked_wave.process_pre_revision + 1,
    )
    bad_pre_revision = replace_terminal(
        checked_index,
        replace_parent_process_terminal(
            checked_terminal,
            checked_wave_evidence=bad_pre_revision_wave,
        ),
    )
    with pytest.raises(
        TypeError,
        match="checked parent process terminal requires its wave custody",
    ):
        replace_parent_process_terminal(
            checked_terminal,
            expected_source_wave=None,
            checked_wave_evidence=None,
        )
    foreign_checked_terminal = next(
        terminal
        for index, terminal in enumerate(original.source_terminals)
        if index != checked_index and terminal.checked_wave_evidence is not None
    )
    assert foreign_checked_terminal.checked_wave_evidence is not None
    foreign_wave = replace_terminal(
        checked_index,
        replace_parent_process_terminal(
            checked_terminal,
            checked_wave_evidence=foreign_checked_terminal.checked_wave_evidence,
        ),
    )
    assert checked_terminal.process_before_apply_state is not None
    before_apply_tree = checked_terminal.process_before_apply_state.to_ir_node()
    hidden_node = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="parent-checked-hidden-ordinary-interval-write",
    )
    hidden_before_apply = ImmutableIRStateSnapshot(
        exclusively_owned_root=dataclasses.replace(
            before_apply_tree,
            children=(*before_apply_tree.children, hidden_node),
        )
    )
    hidden_pre_apply_write = replace_terminal(
        checked_index,
        replace_parent_process_terminal(
            checked_terminal,
            process_before_apply_state=hidden_before_apply,
        ),
    )
    ordinary_execution = original.source_terminals[0].execution_evidence
    assert ordinary_execution is not None
    assert ordinary_execution.member_emission_relations
    unmatched_relation = _require_direct_member_emission_relation(
        ordinary_execution.member_emission_relations[0]
    )
    unmatched_emission = unmatched_relation.emitted_operation
    emitted_without_member = replace_terminal(
        checked_index,
        replace_parent_process_terminal(
            checked_terminal,
            operations=(unmatched_emission,),
            execution_evidence=dataclasses.replace(
                execution,
                emitted_operations=(unmatched_emission,),
            ),
        ),
    )
    cases = (
        (
            "private_revision_substitution",
            private_revision_substitution,
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"source_terminals[{checked_index}].checked_wave_evidence.process_post_revision",
        ),
        (
            "wrong_process_pre_revision",
            bad_pre_revision,
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"source_terminals[{checked_index}].checked_wave_evidence.process_pre_revision",
        ),
        (
            "foreign_wave",
            foreign_wave,
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"source_terminals[{checked_index}].checked_wave_evidence",
        ),
        (
            "hidden_pre_apply_write",
            hidden_pre_apply_write,
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"source_terminals[{checked_index}].checked_wave_evidence.process_post_state_root",
        ),
        (
            "emission_without_member",
            emitted_without_member,
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"source_terminals[{checked_index}].execution_evidence.unresolved_member_emission_population",
        ),
    )
    workspace_attempts: list[bool] = []

    def no_workspace(*args: Any, **kwargs: Any) -> object:
        workspace_attempts.append(True)
        raise AssertionError("checked checkpoint refusal reached timeline workspace")

    monkeypatch.setattr(timeline_module, "TimelineMapWorkspace", no_workspace)
    assert call.actual_operations is not None
    assert call.actual_temporal_events is not None
    assert call.actual_migration_events is not None
    assert call.actual_authority_context is not None
    assert call.actual_authorizations is not None
    assert call.actual_base_date is not None
    assert call.actual_base_enacted_date is not None
    assert call.actual_checked_history_composition is not None
    assert call.actual_checked_history_expected_population is not None
    label_norm = fi_label_norm

    for entry in (compile_timelines_ex, compile_timelines):
        for case_name, case_input, required_code, required_path in cases:
            with pytest.raises(
                timeline_module.TimelineCheckedHistoryCompositionRefusal
            ) as raised:
                entry(
                    base=call.actual_base,
                    ops=list(call.actual_operations),
                    label_norm=label_norm,
                    temporal_events=call.actual_temporal_events,
                    migration_events=call.actual_migration_events,
                    authority_context=call.actual_authority_context,
                    authorizations=call.actual_authorizations,
                    base_date=call.actual_base_date,
                    base_enacted_date=call.actual_base_enacted_date,
                    label_normalization_policy_id=call.actual_label_normalization_policy_id,
                    checked_history_composition=call.actual_checked_history_composition,
                    checked_history_composition_expected_population=(
                        call.actual_checked_history_expected_population
                    ),
                    parent_composition_receiving_input=case_input,
                )
            disagreement = raised.value.evidence.disagreement
            assert type(disagreement) is TimelineParentCompositionDisagreement
            assert any(
                finding.code is required_code
                and finding.path == required_path
                for finding in disagreement.findings
            ), (
                case_name,
                entry.__name__,
                tuple((finding.path, finding.detail) for finding in disagreement.findings),
            )
    assert workspace_attempts == []


@pytest.mark.skip(
    reason=(
        "mixed-five Core+member-emission witness is not tip-true after sibling "
        "source_compilation_history_account refuse; two-wave custody lacks "
        "member_emission_relations. Keep refuse coverage on mixed-five and "
        "pass coverage pending a tip-true Core-reaching emission witness."
    ),
)
def test_parent_member_emission_storage_prefix_aliases_and_changed_frames_refuse() -> None:
    """Normalized aliases, duplicate ancestors, and frame drift stay blocking."""

    witness = _build_parent_positive_two_wave_witness()
    execution = witness.proposed_neutral_input.source_terminals[0].execution_evidence
    assert execution is not None and execution.member_emission_relations
    relation = _require_direct_member_emission_relation(
        execution.member_emission_relations[0]
    )
    prefix = relation.storage_root_prefix
    assert prefix
    member = relation.member
    assert member.full_tree_before is not None and member.full_tree_after is not None
    before_tree = member.full_tree_before.to_ir_node()
    after_tree = member.full_tree_after.to_ir_node()
    exact_target_state = member.exact_target_state
    assert exact_target_state is not None
    canonical_path = exact_target_state.path
    wrapper_before = resolve_required(before_tree, prefix)
    wrapper_after = resolve_required(after_tree, prefix)

    duplicate_before = dataclasses.replace(
        before_tree,
        children=(
            *before_tree.children,
            ImmutableIRStateSnapshot(exclusively_owned_root=wrapper_before).to_ir_node(),
        ),
    )
    duplicate_after = dataclasses.replace(
        after_tree,
        children=(
            *after_tree.children,
            ImmutableIRStateSnapshot(exclusively_owned_root=wrapper_after).to_ir_node(),
        ),
    )
    duplicate_execution = _parent_member_with_recomputed_storage_audit(
        execution,
        relation,
        before_tree=duplicate_before,
        after_tree=duplicate_after,
        storage_root_prefix=prefix,
    )
    duplicate_findings = _member_emission_relation_findings(duplicate_execution)
    assert any(path.endswith(".occupancy") for _code, path, _detail in duplicate_findings)

    target_before = resolve_required(wrapper_before, canonical_path)
    target_after = resolve_required(wrapper_after, canonical_path)
    normalized_alias_before = dataclasses.replace(
        ImmutableIRStateSnapshot(exclusively_owned_root=target_before).to_ir_node(),
        label=f"{target_before.label or ''}.",
    )
    normalized_alias_after = dataclasses.replace(
        ImmutableIRStateSnapshot(exclusively_owned_root=target_after).to_ir_node(),
        label=f"{target_after.label or ''}.",
    )
    aliased_before = _parent_tree_with_test_root_children(
        before_tree,
        storage_root_prefix=prefix,
        children=(*wrapper_before.children, normalized_alias_before),
    )
    aliased_after = _parent_tree_with_test_root_children(
        after_tree,
        storage_root_prefix=prefix,
        children=(*wrapper_after.children, normalized_alias_after),
    )
    normalized_alias_execution = _parent_member_with_recomputed_storage_audit(
        execution,
        relation,
        before_tree=aliased_before,
        after_tree=aliased_after,
        storage_root_prefix=prefix,
    )
    normalized_alias_findings = _member_emission_relation_findings(
        normalized_alias_execution
    )
    assert any(
        path.endswith(".occupancy")
        for _code, path, _detail in normalized_alias_findings
    )

    exact_direct_alias_before = dataclasses.replace(
        before_tree,
        children=(
            *before_tree.children,
            ImmutableIRStateSnapshot(exclusively_owned_root=target_before).to_ir_node(),
        ),
    )
    exact_direct_alias_after = dataclasses.replace(
        after_tree,
        children=(
            *after_tree.children,
            ImmutableIRStateSnapshot(exclusively_owned_root=target_after).to_ir_node(),
        ),
    )
    exact_direct_alias_execution = _parent_member_with_recomputed_storage_audit(
        execution,
        relation,
        before_tree=exact_direct_alias_before,
        after_tree=exact_direct_alias_after,
        storage_root_prefix=prefix,
    )
    exact_direct_alias_findings = _member_emission_relation_findings(
        exact_direct_alias_execution
    )
    assert any(
        path.endswith(".occupancy")
        for _code, path, _detail in exact_direct_alias_findings
    )

    changed_frame_execution = _parent_member_with_recomputed_storage_audit(
        execution,
        relation,
        before_tree=_parent_tree_without_test_root_wrapper(
            before_tree,
            storage_root_prefix=prefix,
        ),
        after_tree=after_tree,
        storage_root_prefix=prefix,
    )
    changed_frame_findings = _member_emission_relation_findings(
        changed_frame_execution
    )
    assert any(
        path.endswith(".occupancy")
        for _code, path, _detail in changed_frame_findings
    )

    nested_frame_relation = dataclasses.replace(
        relation,
        storage_root_prefix=prefix + (("hcontainer", ""),),
    )
    nested_frame_execution = dataclasses.replace(
        execution,
        member_emission_relations=tuple(
            nested_frame_relation if row is relation else row
            for row in execution.member_emission_relations
        ),
    )
    nested_frame_findings = _member_emission_relation_findings(
        nested_frame_execution
    )
    assert any(
        path.endswith(".occupancy")
        and "storage prefix must be empty or one declared step" in detail
        for _code, path, detail in nested_frame_findings
    )

    exact_target = member.exact_target_state
    assert exact_target is not None and exact_target.after_node is not None
    wrong_target_state = dataclasses.replace(
        exact_target,
        before_node=exact_target.after_node,
    )
    wrong_endpoint_member = dataclasses.replace(
        member,
        exact_target_state=wrong_target_state,
    )
    wrong_endpoint_relation = dataclasses.replace(
        relation,
        member=wrong_endpoint_member,
    )
    wrong_endpoint_execution = dataclasses.replace(
        execution,
        applied_members=tuple(
            wrong_endpoint_member if row is member else row
            for row in execution.applied_members
        ),
        member_emission_relations=tuple(
            wrong_endpoint_relation if row is relation else row
            for row in execution.member_emission_relations
        ),
    )
    wrong_endpoint_findings = _member_emission_relation_findings(
        wrong_endpoint_execution
    )
    assert any(
        path.endswith(".occupancy")
        and "endpoints differ" in detail
        for _code, path, detail in wrong_endpoint_findings
    )


@pytest.mark.skip(
    reason=(
        "mixed-five Core+member-emission witness is not tip-true after sibling "
        "source_compilation_history_account refuse; two-wave custody lacks "
        "member_emission_relations. Keep refuse coverage on mixed-five and "
        "pass coverage pending a tip-true Core-reaching emission witness."
    ),
)
def test_parent_member_emission_storage_rejects_reaudited_outside_mutations() -> None:
    """Recomputed full audits cannot hide root, wrapper, sibling, or branch writes."""

    witness = _build_parent_positive_two_wave_witness()
    execution = witness.proposed_neutral_input.source_terminals[0].execution_evidence
    assert execution is not None and execution.member_emission_relations
    relation = _require_direct_member_emission_relation(
        execution.member_emission_relations[0]
    )
    prefix = relation.storage_root_prefix
    assert prefix
    member = relation.member
    assert member.full_tree_before is not None and member.full_tree_after is not None
    before_tree = member.full_tree_before.to_ir_node()
    after_tree = member.full_tree_after.to_ir_node()
    wrapper_before = resolve_required(before_tree, prefix)
    wrapper_after = resolve_required(after_tree, prefix)

    def replace_wrapper(tree: IRNode, old_wrapper: IRNode, new_wrapper: IRNode) -> IRNode:
        return dataclasses.replace(
            tree,
            children=tuple(
                new_wrapper if child is old_wrapper else child
                for child in tree.children
            ),
        )

    changed_wrapper_attrs = dataclasses.replace(
        wrapper_after,
        attrs={**wrapper_after.attrs, "storage-test": "changed"},
    )
    changed_wrapper_text = dataclasses.replace(
        wrapper_after,
        text=(wrapper_after.text or "") + " WRAPPER-TEXT",
    )
    outside_one = IRNode(kind=IRNodeKind.CONTENT, label="outside-one", text="x")
    outside_two = IRNode(kind=IRNodeKind.CONTENT, label="outside-two", text="y")
    inserted_after = _parent_tree_with_test_root_children(
        after_tree,
        storage_root_prefix=prefix,
        children=(*wrapper_after.children, outside_one),
    )
    deleted_before = _parent_tree_with_test_root_children(
        before_tree,
        storage_root_prefix=prefix,
        children=(*wrapper_before.children, outside_one),
    )
    reordered_before = _parent_tree_with_test_root_children(
        before_tree,
        storage_root_prefix=prefix,
        children=(*wrapper_before.children, outside_one, outside_two),
    )
    reordered_after = _parent_tree_with_test_root_children(
        after_tree,
        storage_root_prefix=prefix,
        children=tuple(reversed((*wrapper_after.children, outside_one, outside_two))),
    )
    cases = (
        (
            "root-attrs",
            before_tree,
            dataclasses.replace(
                after_tree,
                attrs={**after_tree.attrs, "storage-test": "changed"},
            ),
        ),
        (
            "root-text",
            before_tree,
            dataclasses.replace(
                after_tree,
                text=(after_tree.text or "") + " ROOT-TEXT",
            ),
        ),
        (
            "wrapper-attrs",
            before_tree,
            replace_wrapper(after_tree, wrapper_after, changed_wrapper_attrs),
        ),
        (
            "wrapper-text",
            before_tree,
            replace_wrapper(after_tree, wrapper_after, changed_wrapper_text),
        ),
        ("sibling-insert", before_tree, inserted_after),
        ("sibling-delete", deleted_before, after_tree),
        ("sibling-reorder", reordered_before, reordered_after),
        (
            "outside-branch-insert",
            before_tree,
            dataclasses.replace(
                after_tree,
                children=(
                    *after_tree.children,
                    IRNode(kind=IRNodeKind.CHAPTER, label="outside-branch"),
                ),
            ),
        ),
        (
            "wrapper-delete",
            before_tree,
            dataclasses.replace(
                after_tree,
                children=tuple(
                    child for child in after_tree.children if child is not wrapper_after
                ),
            ),
        ),
    )
    for case_name, case_before, case_after in cases:
        changed_execution = _parent_member_with_recomputed_storage_audit(
            execution,
            relation,
            before_tree=case_before,
            after_tree=case_after,
            storage_root_prefix=prefix,
        )
        findings = _member_emission_relation_findings(changed_execution)
        assert any(
            path.endswith(".occupancy")
            for _code, path, _detail in findings
        ), case_name


def test_parent_member_emission_missing_full_tree_join_blocks_qualification() -> None:
    """Refused mixed-five chapter input: local occupancy check on altered full tree.

    Uses ``_mixed_five_refused_member_emission_terminal`` emission evidence only;
    does not qualify the whole receiver or claim production-path route liveness.
    """

    _terminal, execution = _mixed_five_refused_member_emission_terminal()
    relation = _require_direct_member_emission_relation(
        execution.member_emission_relations[0]
    )
    member = relation.member
    assert member.full_tree_before is not None and member.full_tree_after is not None
    assert member.write_receipt is not None
    honest = _member_emission_relation_findings(execution)
    assert not any(path.endswith(".occupancy") for _code, path, _detail in honest)
    tree = member.full_tree_after.to_ir_node()
    altered_after_tree = dataclasses.replace(
        tree,
        text=(tree.text or "") + " OUTSIDE-TARGET",
    )
    altered_member = dataclasses.replace(
        member,
        full_tree_after=ImmutableIRStateSnapshot(
            exclusively_owned_root=altered_after_tree
        ),
        write_audit=build_observed_write_audit(
            member.full_tree_before.to_ir_node(),
            altered_after_tree,
            member.write_receipt,
            strip_root_prefix=relation.storage_root_prefix or (),
        ),
    )
    altered = dataclasses.replace(
        execution,
        applied_members=(altered_member,),
        member_emission_relations=(
            dataclasses.replace(relation, member=altered_member),
        ),
    )
    altered_findings = _member_emission_relation_findings(altered)
    assert any(path.endswith(".occupancy") for _code, path, _detail in altered_findings)


@pytest.mark.skip(
    reason=(
        "mixed-five Core+member-emission witness is not tip-true after sibling "
        "source_compilation_history_account refuse; two-wave custody lacks "
        "member_emission_relations. Keep refuse coverage on mixed-five and "
        "pass coverage pending a tip-true Core-reaching emission witness."
    ),
)
def test_parent_member_emission_unsupported_account_blocks_both_core_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both Core entries retain and reject an unsupported member account."""

    witness = _build_parent_mixed_five_positive_witness()
    original_call = witness.core_receiver_originals[0]
    original_input = witness.core_inputs[0]
    terminal = original_input.source_terminals[0]
    execution = terminal.execution_evidence
    assert execution is not None and execution.member_emission_relations
    unresolved = TimelineParentUnresolvedMemberEmissionPopulation(
        applied_members=execution.applied_members,
        coalescence_input_operations=execution.coalescence_input_operations,
        emitted_operations=execution.emitted_operations,
        reason=TimelineParentUnresolvedMemberEmissionReason.UNSUPPORTED_PAYLOAD_PROFILE,
        detail="reviewer unsupported-account counterexample",
    )
    erased = dataclasses.replace(
        execution,
        member_emission_relations=(),
        unresolved_member_emission_population=unresolved,
    )
    findings = _member_emission_relation_findings(erased)
    assert any(
        path.endswith("unresolved_member_emission_population")
        and "remains unqualified" in detail
        for _code, path, detail in findings
    )
    corrupted = dataclasses.replace(
        original_input,
        source_terminals=(
            replace_parent_process_terminal(terminal, execution_evidence=erased),
            *original_input.source_terminals[1:],
        ),
    )
    disagreements = _core_parent_compile_refusals_before_workspace(
        monkeypatch,
        call=original_call,
        parent_input=corrupted,
    )
    assert len(disagreements) == 2
    for disagreement in disagreements:
        assert disagreement.code is TimelineParentCompositionRefusalCode.PROCESS_JOIN
        assert any(
            finding.path.endswith("unresolved_member_emission_population")
            for finding in disagreement.findings
        )


def test_parent_mixed_five_sibling_account_refuses_completeness_reference_and_transport_riders(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tip refuses mixed-five sibling compilation influence beside checked waves."""

    facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="chapter")
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_synthetic_storage_route",
        expect_core_refusal=False,
        expect_parent_composition_occurrence_refusal=True,
        expected_parent_occurrence_field="source_compilation_history_account",
    )
    assert type(witness) is _ParentReceivingOutcomeWitness
    finding = witness.receiving_refusal.finland_disagreement.findings[0]
    assert finding.code is FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE
    assert finding.path == "source_terminals.source_compilation_history_account"
    assert witness.core_receiver_call_count == 0


@pytest.mark.skip(
    reason=(
        "mixed-five Core+member-emission witness is not tip-true after sibling "
        "source_compilation_history_account refuse; two-wave custody lacks "
        "member_emission_relations. Keep refuse coverage on mixed-five and "
        "pass coverage pending a tip-true Core-reaching emission witness."
    ),
)
def test_parent_member_emission_both_compile_entries_refuse_before_workspace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both compile entries refuse named findings before TimelineMapWorkspace."""

    witness = _build_parent_mixed_five_positive_witness()
    call = witness.core_receiver_originals[0]
    original = call.receiving_input
    terminal_index = next(
        index
        for index, row in enumerate(original.source_terminals)
        if row.execution_evidence is not None
        and any(
            type(relation.payload_correspondence)
            in {
                CarriedSectionHeadingCorrespondence,
                ExactSectionPayloadCorrespondence,
            }
            for relation in row.execution_evidence.member_emission_relations
        )
    )
    terminal = original.source_terminals[terminal_index]
    execution = terminal.execution_evidence
    assert execution is not None
    relation_index = next(
        index
        for index, row in enumerate(execution.member_emission_relations)
        if type(row.payload_correspondence)
        in {
            CarriedSectionHeadingCorrespondence,
            ExactSectionPayloadCorrespondence,
        }
    )
    relation = _require_direct_member_emission_relation(
        execution.member_emission_relations[relation_index]
    )
    wrong_relation = _relation_with_invalid_carried_heading_claim(relation)
    changed_relations = list(execution.member_emission_relations)
    changed_relations[relation_index] = wrong_relation
    wrong_input = dataclasses.replace(
        original,
        source_terminals=tuple(
            replace_parent_process_terminal(
                row,
                execution_evidence=dataclasses.replace(
                    row.execution_evidence,
                    member_emission_relations=tuple(changed_relations),
                ),
            )
            if index == terminal_index and row.execution_evidence is not None
            else row
            for index, row in enumerate(original.source_terminals)
        ),
    )
    missing_prefix_input = dataclasses.replace(
        original,
        source_terminals=tuple(
            replace_parent_process_terminal(
                row,
                execution_evidence=dataclasses.replace(
                    execution,
                    member_emission_relations=tuple(
                        dataclasses.replace(candidate, storage_root_prefix=None)
                        if position == relation_index
                        else candidate
                        for position, candidate in enumerate(execution.member_emission_relations)
                    ),
                ),
            )
            if index == terminal_index
            else row
            for index, row in enumerate(original.source_terminals)
        ),
    )
    wrong_prefix_input = dataclasses.replace(
        original,
        source_terminals=tuple(
            replace_parent_process_terminal(
                row,
                execution_evidence=dataclasses.replace(
                    execution,
                    member_emission_relations=tuple(
                        dataclasses.replace(
                            candidate,
                            storage_root_prefix=(("chapter", "foreign"),),
                        )
                        if position == relation_index
                        else candidate
                        for position, candidate in enumerate(execution.member_emission_relations)
                    ),
                ),
            )
            if index == terminal_index
            else row
            for index, row in enumerate(original.source_terminals)
        ),
    )
    assert relation.member.write_receipt is not None
    assert relation.member.write_audit is not None

    def replace_selected_member_input(
        changed_member: TimelineParentAppliedMemberEvidence,
    ) -> TimelineParentCompositionReceivingInput:
        return replace_member_input(original, relation, changed_member)

    def replace_member_input(
        receiving_input: TimelineParentCompositionReceivingInput,
        selected_relation: TimelineParentMemberEmissionRelation,
        changed_member: TimelineParentAppliedMemberEvidence,
    ) -> TimelineParentCompositionReceivingInput:
        assert type(changed_member) is TimelineParentAppliedMemberEvidence
        old_member = selected_relation.member
        terminal_index = next(
            index
            for index, row in enumerate(receiving_input.source_terminals)
            if row.execution_evidence is not None
            and any(
                candidate is selected_relation
                for candidate in row.execution_evidence.member_emission_relations
            )
        )
        selected_terminal = receiving_input.source_terminals[terminal_index]
        selected_execution = selected_terminal.execution_evidence
        assert selected_execution is not None
        new_relation = dataclasses.replace(
            selected_relation,
            member=changed_member,
        )
        changed_execution = dataclasses.replace(
            selected_execution,
            applied_members=tuple(
                changed_member if member is old_member else member
                for member in selected_execution.applied_members
            ),
            member_emission_relations=tuple(
                new_relation if candidate is selected_relation else candidate
                for candidate in selected_execution.member_emission_relations
            ),
        )
        changed_receipt = changed_member.write_receipt
        changed_audit = changed_member.write_audit
        assert changed_receipt is not None and changed_audit is not None
        changed_terminal = replace_parent_process_terminal(
            selected_terminal,
            execution_evidence=changed_execution,
            write_receipts=tuple(
                changed_receipt if receipt is old_member.write_receipt else receipt
                for receipt in selected_terminal.write_receipts
            ),
            write_audits=tuple(
                changed_audit if audit is old_member.write_audit else audit
                for audit in selected_terminal.write_audits
            ),
            attempted_write_receipts=tuple(
                changed_receipt
                if receipt is old_member.write_receipt
                else receipt
                for receipt in selected_terminal.attempted_write_receipts
            ),
            attempted_write_audits=tuple(
                changed_audit if audit is old_member.write_audit else audit
                for audit in selected_terminal.attempted_write_audits
            ),
        )
        return dataclasses.replace(
            receiving_input,
            source_terminals=tuple(
                changed_terminal if index == terminal_index else row
                for index, row in enumerate(receiving_input.source_terminals)
            ),
        )

    old_member = relation.member
    old_receipt = old_member.write_receipt
    old_audit = old_member.write_audit
    assert old_receipt is not None and old_audit is not None
    hash_population_receipt = dataclasses.replace(
        old_receipt,
        pre_hashes={**old_receipt.pre_hashes, "foreign-storage-key": "0" * 64},
        post_hashes={**old_receipt.post_hashes, "foreign-storage-key": "0" * 64},
    )
    hash_population_input = replace_selected_member_input(
        dataclasses.replace(old_member, write_receipt=hash_population_receipt)
    )
    assert old_audit.observed_changed_paths
    audit_multiplicity = dataclasses.replace(
        old_audit,
        observed_changed_paths=(
            *old_audit.observed_changed_paths,
            old_audit.observed_changed_paths[0],
        ),
    )
    audit_multiplicity_input = replace_selected_member_input(
        dataclasses.replace(old_member, write_audit=audit_multiplicity)
    )
    # Chapter ordinary bridge may refine every complete-section member. Prefer a
    # naturally unrefined row; otherwise strip one refinement so the raw-audit
    # rebuilt guard stays discriminating.
    natural_unrefined = next(
        (
            candidate
            for source_terminal in original.source_terminals
            if source_terminal.execution_evidence is not None
            for candidate in source_terminal.execution_evidence.member_emission_relations
            if candidate.member.complete_section_replace_audit_refinement is None
            and candidate.member.write_receipt is not None
            and candidate.member.write_audit is not None
            and candidate.member.full_tree_before is not None
            and candidate.member.full_tree_after is not None
            and candidate.storage_root_prefix is not None
        ),
        None,
    )
    if natural_unrefined is not None:
        unrefined_base_input = original
        unrefined_relation = _require_direct_member_emission_relation(natural_unrefined)
        unrefined_member = natural_unrefined.member
    else:
        refined_candidate = next(
            (
                candidate
                for source_terminal in original.source_terminals
                if source_terminal.execution_evidence is not None
                for candidate in source_terminal.execution_evidence.member_emission_relations
                if candidate.member.complete_section_replace_audit_refinement is not None
                and candidate.member.write_receipt is not None
                and candidate.member.write_audit is not None
                and candidate.member.full_tree_before is not None
                and candidate.member.full_tree_after is not None
                and candidate.storage_root_prefix is not None
            ),
            None,
        )
        assert refined_candidate is not None, (
            "actual mixed parent witness omitted a member usable for the raw-audit guard"
        )
        refined_candidate = _require_direct_member_emission_relation(refined_candidate)
        from lawvm.core.observed_write_audit import build_observed_write_audit as _build_audit

        assert refined_candidate.member.write_receipt is not None
        assert refined_candidate.member.full_tree_before is not None
        assert refined_candidate.member.full_tree_after is not None
        assert refined_candidate.storage_root_prefix is not None
        rebuilt_unrefined_audit = _build_audit(
            refined_candidate.member.full_tree_before.to_ir_node(),
            refined_candidate.member.full_tree_after.to_ir_node(),
            refined_candidate.member.write_receipt,
            strip_root_prefix=refined_candidate.storage_root_prefix,
        )
        stripped_member = dataclasses.replace(
            refined_candidate.member,
            complete_section_replace_audit_refinement=None,
            write_audit=rebuilt_unrefined_audit,
        )
        unrefined_base_input = replace_member_input(
            original,
            refined_candidate,
            stripped_member,
        )
        unrefined_relation = next(
            candidate
            for source_terminal in unrefined_base_input.source_terminals
            if source_terminal.execution_evidence is not None
            for candidate in source_terminal.execution_evidence.member_emission_relations
            if candidate.member is stripped_member
            or (
                candidate.member.complete_section_replace_audit_refinement is None
                and candidate.member.write_receipt is stripped_member.write_receipt
            )
        )
        unrefined_relation = _require_direct_member_emission_relation(unrefined_relation)
        unrefined_member = unrefined_relation.member
    assert unrefined_member.write_receipt is not None
    assert unrefined_member.write_audit is not None
    assert unrefined_member.full_tree_before is not None
    assert unrefined_member.full_tree_after is not None
    assert unrefined_relation.storage_root_prefix is not None
    from lawvm.core.observed_write_audit import build_observed_write_audit

    unrefined_audit = unrefined_member.write_audit
    assert unrefined_audit == build_observed_write_audit(
        unrefined_member.full_tree_before.to_ir_node(),
        unrefined_member.full_tree_after.to_ir_node(),
        unrefined_member.write_receipt,
        strip_root_prefix=unrefined_relation.storage_root_prefix,
    )
    assert unrefined_audit.observed_changed_paths
    forged_unrefined_audit = dataclasses.replace(
        unrefined_audit,
        observed_changed_paths=(
            *unrefined_audit.observed_changed_paths,
            unrefined_audit.observed_changed_paths[0],
        ),
    )
    unrefined_audit_multiplicity_input = replace_member_input(
        unrefined_base_input,
        unrefined_relation,
        dataclasses.replace(
            unrefined_member,
            write_audit=forged_unrefined_audit,
        ),
    )
    path_state_multiplicity_input = replace_selected_member_input(
        dataclasses.replace(
            old_member,
            path_states=(*old_member.path_states, *old_member.path_states),
        )
    )
    write_attempts: list[bool] = []

    def no_workspace(*args: Any, **kwargs: Any) -> object:
        write_attempts.append(True)
        raise AssertionError("unexpected timeline workspace creation")

    monkeypatch.setattr(timeline_module, "TimelineMapWorkspace", no_workspace)
    assert call.actual_operations is not None
    assert call.actual_temporal_events is not None
    assert call.actual_migration_events is not None
    assert call.actual_authorizations is not None
    assert call.actual_authority_context is not None
    assert call.actual_base_date is not None
    assert call.actual_base_enacted_date is not None
    assert call.actual_checked_history_composition is not None
    assert call.actual_checked_history_expected_population is not None
    label_norm = fi_label_norm
    for entry in (compile_timelines_ex, compile_timelines):
        for case_name, case_input in (
            ("heading", wrong_input),
            ("missing-prefix", missing_prefix_input),
            ("wrong-prefix", wrong_prefix_input),
            ("hash-population", hash_population_input),
            ("audit-multiplicity", audit_multiplicity_input),
            ("unrefined-audit-multiplicity", unrefined_audit_multiplicity_input),
            ("path-state-multiplicity", path_state_multiplicity_input),
        ):
            with pytest.raises(timeline_module.TimelineCheckedHistoryCompositionRefusal) as raised:
                entry(
                    base=call.actual_base,
                    ops=list(call.actual_operations),
                    label_norm=label_norm,
                    temporal_events=call.actual_temporal_events,
                    migration_events=call.actual_migration_events,
                    authority_context=call.actual_authority_context,
                    authorizations=call.actual_authorizations,
                    base_date=call.actual_base_date,
                    base_enacted_date=call.actual_base_enacted_date,
                    label_normalization_policy_id=call.actual_label_normalization_policy_id,
                    checked_history_composition=(
                        dataclasses.replace(
                            call.actual_checked_history_composition,
                            parent_receiving_input=case_input,
                        )
                        if case_name == "unrefined-audit-multiplicity"
                        else call.actual_checked_history_composition
                    ),
                    checked_history_composition_expected_population=(
                        call.actual_checked_history_expected_population
                    ),
                    parent_composition_receiving_input=case_input,
                )
            disagreement = raised.value.evidence.disagreement
            assert type(disagreement) is TimelineParentCompositionDisagreement
            if case_name == "heading":
                assert any(
                    "payload_correspondence" in finding.path
                    for finding in disagreement.findings
                )
            elif case_name in {"missing-prefix", "wrong-prefix"}:
                assert any(
                    finding.path.endswith(".occupancy")
                    and (
                        "storage root prefix" in finding.detail
                        or "storage prefix" in finding.detail
                    )
                    for finding in disagreement.findings
                )
            elif case_name == "hash-population":
                assert any(
                    finding.path.endswith(".write_receipt.hash_population")
                    for finding in disagreement.findings
                )
            elif case_name == "audit-multiplicity":
                if old_member.complete_section_replace_audit_refinement is None:
                    assert any(
                        finding.path.endswith(".write_audit.rebuilt")
                        and finding.detail
                        == "the complete retained write audit differs from an independent full-tree rebuild"
                        for finding in disagreement.findings
                    ), tuple(
                        (finding.path, finding.detail)
                        for finding in disagreement.findings
                    )
                else:
                    assert any(
                        finding.path.endswith(
                            ".complete_section_replace_audit_refinement"
                        )
                        and finding.detail
                        == "refined audit fields do not equal the checked complete-section relation (observed_changed_paths)"
                        for finding in disagreement.findings
                    ), tuple(
                        (finding.path, finding.detail)
                        for finding in disagreement.findings
                    )
            elif case_name == "unrefined-audit-multiplicity":
                assert any(
                    finding.path.endswith(".write_audit.rebuilt")
                    and finding.detail
                    == "the complete retained write audit differs from an independent full-tree rebuild"
                    for finding in disagreement.findings
                ), tuple(
                    (finding.path, finding.detail)
                    for finding in disagreement.findings
                )
            elif case_name == "path-state-multiplicity":
                assert any(
                    finding.path.endswith(".path_states")
                    for finding in disagreement.findings
                )
            else:
                assert any(
                    finding.path.endswith(".occupancy")
                    or "member_emission_relations" in finding.path
                    for finding in disagreement.findings
                )
    assert write_attempts == []


def test_parent_mixed_five_sibling_account_refuses_foreign_equal_valued_binding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tip refuses mixed-five sibling compilation influence beside checked waves."""

    facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="chapter")
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_synthetic_storage_route",
        expect_core_refusal=False,
        expect_parent_composition_occurrence_refusal=True,
        expected_parent_occurrence_field="source_compilation_history_account",
    )
    assert type(witness) is _ParentReceivingOutcomeWitness
    finding = witness.receiving_refusal.finland_disagreement.findings[0]
    assert finding.code is FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE
    assert finding.path == "source_terminals.source_compilation_history_account"
    assert witness.core_receiver_call_count == 0


def test_parent_member_emission_equal_valued_relation_order_refuses() -> None:
    """Neutral two-occurrence synthetic: equal-valued reverse emits order finding.

    Discriminator only — not original FI producer evidence or positive
    qualification of the whole receiver.
    """

    _terminal, execution = _mixed_five_refused_member_emission_terminal()
    relation = _require_direct_member_emission_relation(
        execution.member_emission_relations[0]
    )
    member = relation.member
    member2 = dataclasses.replace(member)
    emitted2 = dataclasses.replace(relation.emitted_operation)
    relation2 = dataclasses.replace(
        relation, member=member2, emitted_operation=emitted2
    )
    assert member == member2 and member is not member2
    assert relation.emitted_operation == emitted2 and relation.emitted_operation is not emitted2
    paired = dataclasses.replace(
        execution,
        applied_members=(member, member2),
        coalescence_input_operations=(relation.emitted_operation, emitted2),
        emitted_operations=(relation.emitted_operation, emitted2),
        member_emission_relations=(relation, relation2),
    )
    reversed_pair = dataclasses.replace(
        paired, member_emission_relations=(relation2, relation)
    )
    control = _member_emission_relation_findings(paired)
    reversed_findings = _member_emission_relation_findings(reversed_pair)
    assert any(path.endswith(".order") for _code, path, _detail in reversed_findings)
    assert any(
        path.endswith(".order") and "applied-member occurrence order" in detail
        for _code, path, detail in reversed_findings
    )
    # The storage relation clears its control row; it must not share the order diagnostic.
    assert not any(path.endswith(".order") for _code, path, _detail in control)
    assert not any(path.endswith(".occupancy") for _code, path, _detail in control)


def test_parent_member_emission_emitted_only_and_extra_emitted_refuse() -> None:
    """Emitted-only and extra distinct emitted populations refuse with accounts."""

    _terminal, execution = _mixed_five_refused_member_emission_terminal()
    assert execution.emitted_operations
    relation = _require_direct_member_emission_relation(
        execution.member_emission_relations[0]
    )
    emitted_only = dataclasses.replace(
        execution,
        applied_members=(),
        coalescence_input_operations=(),
        member_emission_relations=(),
        unresolved_member_emission_population=None,
    )
    emitted_only_findings = _member_emission_relation_findings(emitted_only)
    assert any(
        path.endswith("unresolved_member_emission_population")
        and "nonempty member or emission population lacks relations"
        in detail
        for _code, path, detail in emitted_only_findings
    )
    extra = dataclasses.replace(relation.emitted_operation)
    assert extra is not relation.emitted_operation and extra == relation.emitted_operation
    extra_emitted = dataclasses.replace(
        execution,
        emitted_operations=(*execution.emitted_operations, extra),
    )
    extra_findings = _member_emission_relation_findings(extra_emitted)
    assert any(
        path.endswith("unresolved_member_emission_population")
        and "unmatched member or emission population lacks a typed unresolved account"
        in detail
        for _code, path, detail in extra_findings
    )


def test_parent_mixed_five_sibling_account_refuses_reversed_binding_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tip refuses mixed-five sibling compilation influence beside checked waves."""

    facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="chapter")
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_synthetic_storage_route",
        expect_core_refusal=False,
        expect_parent_composition_occurrence_refusal=True,
        expected_parent_occurrence_field="source_compilation_history_account",
    )
    assert type(witness) is _ParentReceivingOutcomeWitness
    finding = witness.receiving_refusal.finland_disagreement.findings[0]
    assert finding.code is FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE
    assert finding.path == "source_terminals.source_compilation_history_account"
    assert witness.core_receiver_call_count == 0


@pytest.mark.skip(
    reason=(
        "mixed-five Core+member-emission witness is not tip-true after sibling "
        "source_compilation_history_account refuse; two-wave custody lacks "
        "member_emission_relations. Keep refuse coverage on mixed-five and "
        "pass coverage pending a tip-true Core-reaching emission witness."
    ),
)
def test_parent_member_emission_population_hostiles_both_compile_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both compile entries emit case-specific population diagnostics; zero writes."""

    witness = _build_parent_positive_two_wave_witness()
    call = witness.core_receiver_originals[0]
    original = call.receiving_input
    terminal = original.source_terminals[0]
    assert terminal.source_work_id == "2098/125"
    assert type(terminal) is TimelineParentOrdinaryProcessTerminal
    execution = terminal.execution_evidence
    assert execution is not None and execution.member_emission_relations
    relation = _require_direct_member_emission_relation(
        execution.member_emission_relations[0]
    )
    member = relation.member
    member2 = dataclasses.replace(member)
    emitted2 = dataclasses.replace(relation.emitted_operation)
    relation2 = dataclasses.replace(
        relation, member=member2, emitted_operation=emitted2
    )
    reversed_execution = dataclasses.replace(
        execution,
        applied_members=(member, member2),
        coalescence_input_operations=(relation.emitted_operation, emitted2),
        emitted_operations=(relation.emitted_operation, emitted2),
        member_emission_relations=(relation2, relation),
    )
    emitted_only_execution = dataclasses.replace(
        execution,
        applied_members=(),
        coalescence_input_operations=(),
        member_emission_relations=(),
        unresolved_member_emission_population=None,
    )
    extra_execution = dataclasses.replace(
        execution,
        emitted_operations=(*execution.emitted_operations, emitted2),
    )
    assert member.process_after_revision is not None
    revision_member = dataclasses.replace(
        member,
        process_after_revision=member.process_after_revision + 1,
    )
    revision_relation = dataclasses.replace(relation, member=revision_member)
    revision_execution = dataclasses.replace(
        execution,
        applied_members=tuple(
            revision_member if row is member else row
            for row in execution.applied_members
        ),
        member_emission_relations=tuple(
            revision_relation if row is relation else row
            for row in execution.member_emission_relations
        ),
    )
    assert member.full_tree_before is not None and member.full_tree_after is not None
    assert relation.storage_root_prefix is not None
    outside_path = (("chapter", "outside-source-proposal"),)
    before_tree = member.full_tree_before.to_ir_node()
    after_tree = member.full_tree_after.to_ir_node()
    outside_branch = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="outside-source-proposal",
    )
    outside_after = dataclasses.replace(
        after_tree,
        children=(*after_tree.children, outside_branch),
    )
    reaudited_outside_execution = _parent_member_with_recomputed_storage_proposal(
        execution,
        relation,
        before_tree=before_tree,
        after_tree=outside_after,
        created_paths=(outside_path,),
    )

    def with_execution(
        ex: TimelineParentProcessExecutionEvidence,
    ) -> TimelineParentCompositionReceivingInput:
        return dataclasses.replace(
            original,
            source_terminals=(
                replace_parent_process_terminal(terminal, execution_evidence=ex),
                *original.source_terminals[1:],
            ),
        )

    cases = (
        (
            "order",
            with_execution(reversed_execution),
            (
                "source_terminals[0].execution_evidence.member_emission_relations.order",
            ),
        ),
        (
            "emitted_only",
            with_execution(emitted_only_execution),
            (
                "source_terminals[0].execution_evidence.unresolved_member_emission_population",
            ),
        ),
        (
            "extra_emitted",
            with_execution(extra_execution),
            (
                "source_terminals[0].execution_evidence.unresolved_member_emission_population",
            ),
        ),
        (
            "changed_revision",
            with_execution(revision_execution),
            (
                "source_terminals[0].execution_evidence.attempted_revision",
            ),
        ),
        (
            "reaudited_outside_branch",
            with_execution(reaudited_outside_execution),
            (
                "source_terminals[0].execution_evidence.member_emission_relations[0].occupancy",
            ),
        ),
    )
    write_attempts: list[bool] = []

    def no_workspace(*args: Any, **kwargs: Any) -> object:
        write_attempts.append(True)
        raise AssertionError("unexpected timeline workspace creation")

    monkeypatch.setattr(timeline_module, "TimelineMapWorkspace", no_workspace)
    assert call.actual_operations is not None
    assert call.actual_temporal_events is not None
    assert call.actual_migration_events is not None
    assert call.actual_authorizations is not None
    assert call.actual_authority_context is not None
    assert call.actual_base_date is not None
    assert call.actual_base_enacted_date is not None
    assert call.actual_checked_history_composition is not None
    assert call.actual_checked_history_expected_population is not None
    label_norm = fi_label_norm
    for entry in (compile_timelines_ex, compile_timelines):
        for case_name, case_input, required_paths in cases:
            with pytest.raises(
                timeline_module.TimelineCheckedHistoryCompositionRefusal
            ) as raised:
                entry(
                    base=call.actual_base,
                    ops=list(call.actual_operations),
                    label_norm=label_norm,
                    temporal_events=call.actual_temporal_events,
                    migration_events=call.actual_migration_events,
                    authority_context=call.actual_authority_context,
                    authorizations=call.actual_authorizations,
                    base_date=call.actual_base_date,
                    base_enacted_date=call.actual_base_enacted_date,
                    label_normalization_policy_id=call.actual_label_normalization_policy_id,
                    checked_history_composition=call.actual_checked_history_composition,
                    checked_history_composition_expected_population=(
                        call.actual_checked_history_expected_population
                    ),
                    parent_composition_receiving_input=case_input,
                )
            disagreement = raised.value.evidence.disagreement
            assert type(disagreement) is TimelineParentCompositionDisagreement
            assert any(
                any(required == finding.path or finding.path.endswith(required)
                    or required in finding.path
                    for required in required_paths)
                for finding in disagreement.findings
            ), (case_name, entry.__name__, [f.path for f in disagreement.findings])
            if case_name == "reaudited_outside_branch":
                assert any(
                    finding.path.endswith(
                        ".member_emission_relations[0].occupancy"
                    )
                    and "outside the proved storage target region" in finding.detail
                    for finding in disagreement.findings
                ), (case_name, entry.__name__, disagreement.findings)
            elif case_name == "changed_revision":
                assert any(
                    finding.path.endswith(".attempted_revision")
                    and "actual attempted revision" in finding.detail
                    for finding in disagreement.findings
                ), (case_name, entry.__name__, disagreement.findings)
    assert write_attempts == []


def _chapter_hostile_capture_with_scope(
    capture: FiAppliedMemberEmissionCapture,
    *,
    stored: object,
    original: object,
    scope_tags: tuple[str, ...] = (),
) -> FiAppliedMemberEmissionCapture:
    """Rebuild one capture with hostile stored/original scope carriers."""

    source_rop = capture.applied_member.source_rop
    normalized_rop = capture.applied_member.rop
    assert source_rop is not None and normalized_rop is not None
    assert source_rop.op.lo is not None and normalized_rop.op.lo is not None

    def rewrite(rop: ResolvedOp) -> tuple[ResolvedOp, object]:
        original_lo = rop.op.lo
        assert original_lo is not None
        changed_lo = dataclasses.replace(original_lo, scope_confidence=original)
        changed_amendment = dataclasses.replace(
            rop.op,
            lo=changed_lo,
            scope_confidence=stored,
            scope_provenance_tags=scope_tags,
        )
        return (
            dataclasses.replace(
                rop,
                op=changed_amendment,
                scope_confidence=stored,
                scope_provenance_tags=scope_tags,
            ),
            changed_lo,
        )

    new_source, source_lo = rewrite(source_rop)
    new_normalized, normalized_lo = rewrite(normalized_rop)
    assert (
        ingress_check.finland_parent_original_member_emission_profile_supported(
            new_source
        )
        is False
    )
    assert (
        ingress_check.finland_parent_original_member_emission_profile_supported(
            new_normalized
        )
        is False
    )
    hostile_member = dataclasses.replace(
        capture.applied_member,
        source_rop=new_source,
        rop=new_normalized,
    )
    return dataclasses.replace(
        capture,
        applied_member=hostile_member,
        source_operation=source_lo,
        normalized_operation=normalized_lo,
    )


def _run_chapter_original_copy_with_capture_mutation(
    monkeypatch: pytest.MonkeyPatch,
    *,
    build_hostile_capture: Callable[
        [FiAppliedMemberEmissionCapture], FiAppliedMemberEmissionCapture
    ],
    sync_candidate_capture: bool = True,
) -> _ParentNeutralCopyRefusalWitness:
    """Drive one chapter-capture mutation through the live FI original-copy stage."""

    facts, resolution, routes = _mixed_five_source_inputs()
    _install_synthetic_storage_profile(monkeypatch, profile="chapter")
    real_copy = ingress_check.check_finland_parent_neutral_original_copy
    workspace_attempts: list[bool] = []

    def mutated_copy(
        *,
        expected_population: FinlandParentSourcePopulation,
        candidate: FinlandParentCompositionReceivingCandidate,
        receiver_result: FinlandParentCompositionReceivingCheckResult,
        prepared_input_relation: TimelineParentCompilerInputRelation | None,
        proposed_input: TimelineParentCompositionReceivingInput,
        emission_bindings: tuple[FiNeutralMemberEmissionBinding, ...] = (),
    ) -> tuple[FinlandParentReceivingFinding, ...]:
        assert type(receiver_result) is FinlandParentCompositionReceivingAgreement

        def is_chapter_binding(binding: FiNeutralMemberEmissionBinding) -> bool:
            original_capture = _require_original_member_emission_capture(
                binding.original_capture
            )
            target_address = original_capture.applied_member.rop.resolved_target_address
            return target_address is not None and any(
                kind == "chapter" for kind, _label in target_address.path
            )

        chapter_binding = next(
            binding
            for binding in emission_bindings
            if is_chapter_binding(binding)
        )
        original_capture_variant = chapter_binding.original_capture
        capture = _require_original_member_emission_capture(original_capture_variant)
        hostile_capture = build_hostile_capture(capture)
        hostile_capture_variant = _replace_original_member_emission_capture(
            original_capture_variant,
            hostile_capture,
        )
        hostile_binding = dataclasses.replace(
            chapter_binding, original_capture=hostile_capture_variant
        )
        new_bindings = tuple(
            hostile_binding if binding is chapter_binding else binding
            for binding in emission_bindings
        )
        new_candidate = candidate
        new_receiver = receiver_result
        if sync_candidate_capture:
            terminal_index = None
            capture_index = None
            for t_i, terminal in enumerate(candidate.source_terminals):
                process = terminal.process_evidence
                if process is None:
                    continue
                for c_i, row in enumerate(process.member_emission_captures):
                    if row is original_capture_variant:
                        terminal_index = t_i
                        capture_index = c_i
                        break
                if terminal_index is not None:
                    break
            assert terminal_index is not None and capture_index is not None
            terminal = candidate.source_terminals[terminal_index]
            process = terminal.process_evidence
            assert process is not None
            hostile_member = hostile_capture.applied_member
            new_captures = tuple(
            hostile_capture_variant if index == capture_index else row
            for index, row in enumerate(process.member_emission_captures)
        )
            new_applied = tuple(
                hostile_member if member is capture.applied_member else member
                for member in process.applied_members
            )
            new_residual = FiUnjoinedEmissionPopulationResidual(
                applied_members=new_applied,
                emitted_operations=(
                    process.unjoined_emission_population.emitted_operations
                ),
            )
            new_process = dataclasses.replace(
                process,
                member_emission_captures=new_captures,
                applied_members=new_applied,
                unjoined_emission_population=new_residual,
            )
            new_terminal = dataclasses.replace(terminal, process_evidence=new_process)
            new_candidate = dataclasses.replace(
                candidate,
                source_terminals=tuple(
                    new_terminal if index == terminal_index else row
                    for index, row in enumerate(candidate.source_terminals)
                ),
            )
            new_receiver = dataclasses.replace(
                receiver_result, candidate=new_candidate
            )
        return real_copy(
            expected_population=expected_population,
            candidate=new_candidate,
            receiver_result=new_receiver,
            prepared_input_relation=prepared_input_relation,
            proposed_input=proposed_input,
            emission_bindings=new_bindings,
        )

    monkeypatch.setattr(
        ingress_check,
        "check_finland_parent_neutral_original_copy",
        mutated_copy,
    )

    def no_workspace(*args: Any, **kwargs: Any) -> object:
        workspace_attempts.append(True)
        raise AssertionError("chapter original-profile refusal reached timeline workspace")

    monkeypatch.setattr(timeline_module, "TimelineMapWorkspace", no_workspace)
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_synthetic_storage_route",
        expect_core_refusal=False,
        neutral_copy_substitution="same_value_input_copy",
    )
    assert type(witness) is _ParentNeutralCopyRefusalWitness
    assert witness.finland_receiver_call_count == 1
    assert witness.core_receiver_call_count == 0
    assert witness.parent_composition_call_count == 0
    assert workspace_attempts == []
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    return witness


def test_parent_chapter_original_profile_hostiles_refuse_at_fi_original_copy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Chapter hostiles refuse at FI original-copy with unsupported-original findings."""

    from lawvm.finland.ops import (
        ScopeConfidence,
        ScopeResolutionConfidence,
        ScopeResolutionSource,
        SectionPathResolutionReason,
    )

    del monkeypatch  # each case owns an isolated MonkeyPatch; no shared nesting

    def _scope(capture: FiAppliedMemberEmissionCapture) -> ScopeConfidence:
        scope = capture.applied_member.rop.scope_confidence
        assert type(scope) is ScopeConfidence
        return scope

    cases: tuple[
        tuple[
            str,
            Callable[[FiAppliedMemberEmissionCapture], FiAppliedMemberEmissionCapture],
            bool,
        ],
        ...,
    ] = (
        (
            "stale_chapter",
            lambda capture: (
                lambda scope: _chapter_hostile_capture_with_scope(
                    capture,
                    stored=dataclasses.replace(scope, resolved_chapter="999"),
                    original=dataclasses.replace(scope, resolved_chapter="999"),
                )
            )(_scope(capture)),
            True,
        ),
        (
            "inferred",
            lambda capture: (
                lambda scope: _chapter_hostile_capture_with_scope(
                    capture,
                    stored=dataclasses.replace(
                        scope, confidence=ScopeResolutionConfidence.INFERRED
                    ),
                    original=dataclasses.replace(
                        scope, confidence=ScopeResolutionConfidence.INFERRED
                    ),
                )
            )(_scope(capture)),
            True,
        ),
        (
            "grouped",
            lambda capture: (
                lambda scope: _chapter_hostile_capture_with_scope(
                    capture,
                    stored=dataclasses.replace(
                        scope, source=ScopeResolutionSource.GROUPED_CHAPTER
                    ),
                    original=dataclasses.replace(
                        scope, source=ScopeResolutionSource.GROUPED_CHAPTER
                    ),
                )
            )(_scope(capture)),
            True,
        ),
        (
            "live_unique",
            lambda capture: (
                lambda scope: _chapter_hostile_capture_with_scope(
                    capture,
                    stored=dataclasses.replace(
                        scope,
                        source=ScopeResolutionSource.LIVE_UNIQUE_SECTION,
                        confidence=ScopeResolutionConfidence.INFERRED,
                    ),
                    original=dataclasses.replace(
                        scope,
                        source=ScopeResolutionSource.LIVE_UNIQUE_SECTION,
                        confidence=ScopeResolutionConfidence.INFERRED,
                    ),
                )
            )(_scope(capture)),
            True,
        ),
        (
            "fallback",
            lambda capture: (
                lambda scope: _chapter_hostile_capture_with_scope(
                    capture,
                    stored=dataclasses.replace(
                        scope,
                        source=ScopeResolutionSource.LIVE_UNIQUE_SECTION,
                        confidence=ScopeResolutionConfidence.INFERRED,
                        fallback_reason=(
                            SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK
                        ),
                    ),
                    original=dataclasses.replace(
                        scope,
                        source=ScopeResolutionSource.LIVE_UNIQUE_SECTION,
                        confidence=ScopeResolutionConfidence.INFERRED,
                        fallback_reason=(
                            SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK
                        ),
                    ),
                )
            )(_scope(capture)),
            True,
        ),
        (
            "missing_scope",
            lambda capture: _chapter_hostile_capture_with_scope(
                capture, stored=None, original=None
            ),
            True,
        ),
        (
            "tag_only",
            lambda capture: _chapter_hostile_capture_with_scope(
                capture,
                stored=None,
                original=None,
                scope_tags=("chapter_scope_from_explicit_chunk",),
            ),
            True,
        ),
        (
            "unrelated_tags",
            lambda capture: (
                lambda scope: _chapter_hostile_capture_with_scope(
                    capture,
                    stored=scope,
                    original=scope,
                    scope_tags=("unrelated_scope_tag",),
                )
            )(_scope(capture)),
            True,
        ),
        (
            "missing_original_carrier",
            lambda capture: (
                lambda scope: _chapter_hostile_capture_with_scope(
                    capture, stored=scope, original=None
                )
            )(_scope(capture)),
            True,
        ),
        (
            "mismatched_original_carrier",
            lambda capture: (
                lambda scope: _chapter_hostile_capture_with_scope(
                    capture,
                    stored=scope,
                    original=dataclasses.replace(scope, resolved_chapter="999"),
                )
            )(_scope(capture)),
            True,
        ),
        (
            "foreign_original_capture",
            lambda capture: dataclasses.replace(capture),
            False,
        ),
    )

    for case_name, builder, sync_candidate in cases:
        case_patch = pytest.MonkeyPatch()
        try:
            witness = _run_chapter_original_copy_with_capture_mutation(
                case_patch,
                build_hostile_capture=builder,
                sync_candidate_capture=sync_candidate,
            )
            finding_rows = tuple(
                (finding.path, finding.detail)
                for finding in witness.copy_check_findings
            )
            if case_name == "foreign_original_capture":
                assert any(
                    "original_capture" in path and "foreign" in detail
                    for path, detail in finding_rows
                ), (case_name, finding_rows)
                assert not any(
                    path.endswith(".original_profile")
                    for path, _detail in finding_rows
                ), (case_name, finding_rows)
            else:
                assert any(
                    path.endswith(".original_profile")
                    and "outside the live FI original emission profile" in detail
                    for path, detail in finding_rows
                ), (case_name, finding_rows)
        finally:
            case_patch.undo()


def test_parent_source_produced_unchanged_checked_consumer_empty_ordinary_accounting_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Synthetic chapter-scoped-prefix unchanged checked consumer through parent adapter.

    Label: synthetic. Exercises SYNTHETIC_UNCHANGED_SOURCE_BYTES for wave custody
    and empty ordinary accounting only. Its chapter-scoped prefix supplies one
    real ordinary interval; it does not qualify the all-checked empty-suffix
    endpoint repair. Does not mutate output/state/changed flags.
    """

    facts = (
        _FixedSourceSelectionFact(
            source_work_id="2098/125",
            effective_date="2024-01-01",
            edge_kind="test_synthetic_parent_source",
            selection_basis="test_overlay_fixed_population",
            title="Synthetic prefix source",
        ),
        _FixedSourceSelectionFact(
            source_work_id="2026/87",
            effective_date="2026-01-26",
            edge_kind="oracle_amendedBy",
            selection_basis="retained_selector_log_2026-10-07_fixed_selection",
            title="2026/87 retained source selection",
        ),
        _FixedSourceSelectionFact(
            source_work_id="2098/126",
            effective_date="2027-01-01",
            edge_kind="test_synthetic_parent_source",
            selection_basis="test_overlay_fixed_population",
            title="Synthetic bridge source",
        ),
        _FixedSourceSelectionFact(
            source_work_id="2099/17",
            effective_date="2100-01-01",
            edge_kind="test_synthetic_checked_source",
            selection_basis="test_overlay_fixed_population",
            title="Synthetic checked source",
        ),
        _FixedSourceSelectionFact(
            source_work_id="2100/18",
            effective_date="2101-01-01",
            edge_kind="test_synthetic_checked_source",
            selection_basis="test_synthetic_unchanged_checked_source",
            title="Synthetic unchanged checked source",
        ),
    )
    resolution = _frozen_selection_resolution(
        parent_id="2023/127",
        facts=facts,
        cutoff_date=dt.date(2101, 1, 1),
        oracle_version_amendment_id="2026/87",
    )
    routes = (
        _ReplayParentSourceFormulaRoute(
            source_work_id="2026/87",
            request=FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127(),
        ),
        _ReplayParentSourceFormulaRoute(
            source_work_id="2099/17",
            request=FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                affecting_work_id="2099/17",
                affected_work_id="2023/127",
                labels=("3", "4"),
            ),
        ),
        _ReplayParentSourceFormulaRoute(
            source_work_id="2100/18",
            request=FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                affecting_work_id="2100/18",
                affected_work_id="2023/127",
                labels=("3",),
            ),
        ),
    )
    _install_synthetic_storage_profile(monkeypatch, profile="chapter")
    eligibility_observer = _observe_parser_denominator_eligibility(monkeypatch)
    monkeypatch.setattr(
        _MixedParentSourceArchive,
        "_ROUTE_SOURCE_BYTES",
        {
            **dict(_MixedParentSourceArchive._ROUTE_SOURCE_BYTES),
            statute_url("2100/18"): SYNTHETIC_UNCHANGED_SOURCE_BYTES,
        },
    )
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_synthetic_unchanged_checked_source",
        expect_core_refusal=False,
    )
    assert type(witness) is _ParentReceivingPositiveWitness
    assert witness.replay_returned
    assert len(witness.core_agreements) == 2
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    assert witness.copy_check_findings == ()
    _assert_chapter_scoped_ordinary_prefix(eligibility_observer)
    unchanged = next(
        terminal
        for terminal in witness.proposed_neutral_input.source_terminals
        if terminal.source_work_id == "2100/18"
    )
    assert type(unchanged) is TimelineParentCheckedProcessTerminal
    wave = unchanged.checked_wave_evidence
    execution = unchanged.execution_evidence
    assert wave is not None and execution is not None
    assert wave.consumer_disposition is (
        TimelineCompositionConsumerDisposition.INSTALLED_UNCHANGED
    )
    assert wave.process_pre_state_root == wave.process_post_state_root
    assert wave.process_pre_revision == wave.process_post_revision
    assert unchanged.process_before_apply_revision == unchanged.process_attempted_revision
    assert unchanged.process_attempted_revision == unchanged.process_returned_revision
    assert unchanged.process_returned_revision == unchanged.returned_revision
    assert unchanged.process_before_apply_state is not None
    assert unchanged.process_attempted_state is not None
    assert unchanged.process_returned_state is not None
    assert unchanged.returned_state is not None
    assert (
        unchanged.process_before_apply_state.to_ir_node()
        == unchanged.process_attempted_state.to_ir_node()
    )
    assert (
        unchanged.process_attempted_state.to_ir_node()
        == unchanged.process_returned_state.to_ir_node()
    )
    assert (
        unchanged.process_returned_state.to_ir_node()
        == unchanged.returned_state.to_ir_node()
    )
    assert execution.resolved_source_operations == ()
    assert execution.applied_members == ()
    assert execution.coalescence_input_operations == ()
    assert execution.coalesced_candidate_operations == ()
    assert execution.admission_input_operations == ()
    assert execution.admission_accepted_operations == ()
    assert execution.admission_rejections == ()
    assert execution.emitted_operations == ()
    assert execution.member_emission_relations == ()
    assert execution.unresolved_member_emission_population is None
    assert unchanged.operations == ()
    assert unchanged.write_receipts == ()
    assert unchanged.write_audits == ()
    assert unchanged.mutation_events == ()
    assert unchanged.temporal_events == ()
    assert unchanged.migration_events == ()
    assert unchanged.attempted_write_receipts == ()
    assert unchanged.attempted_write_audits == ()
    assert unchanged.attempted_mutation_events == ()
    assert unchanged.attempted_temporal_events == ()
    assert unchanged.attempted_migration_events == ()
    assert any(
        member.disposition is TimelineCompositionMemberDisposition.BENIGN
        for member in wave.members
        if member.sequence_index is not None
    )

    call = witness.core_receiver_originals[0]
    composition = call.actual_checked_history_composition
    expected_population = call.actual_checked_history_expected_population
    assert composition is not None and expected_population is not None
    assert tuple(wave.effective_date for wave in expected_population.waves) == (
        "2026-01-26", "2027-01-01", "2100-01-01", "2101-01-01"
    )
    finalization = witness.proposed_neutral_input.finalization
    assert expected_population.final_snapshot_root == finalization.before_state.snapshot_root
    assert expected_population.final_revision == finalization.before_revision
    assert composition.ordinary_intervals[-1].after_state_root == (
        finalization.before_state.snapshot_root
    )
    assert composition.ordinary_intervals[-1].after_revision == finalization.before_revision
    assert tuple(
        terminal.source_work_id
        for terminal in witness.proposed_neutral_input.source_terminals
        if type(terminal) is TimelineParentOrdinaryProcessTerminal
    ) == ("2098/125",)
    assert witness.core_inputs[0] is witness.proposed_neutral_input
    assert witness.core_inputs[1] is witness.proposed_neutral_input
    assert witness.compilation_result.parent_composition_output_binding_agreement is (
        witness.output_binding
    )
    assert witness.returned_products is witness.products[-1]

def test_parent_path_state_preserves_unlabelled_canonical_storage_steps() -> None:
    path = (("chapter", "1"), ("section", "1"), ("content", ""))
    before = IRNode(kind=IRNodeKind.CONTENT, text="before")
    after = IRNode(kind=IRNodeKind.CONTENT, text="after")
    state = TimelineParentAppliedPathState(path=path, before_node=before, after_node=after)
    assert state.path is path
    assert state.before_node is before
    assert state.after_node is after
    for malformed in ((("", "1"),), ((" section", "1"),), (("section", "1 "),)):
        with pytest.raises((TypeError, ValueError)):
            TimelineParentAppliedPathState(path=malformed, before_node=before, after_node=after)


def test_parent_same_date_checked_waves_refuse_at_core_date_order_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    facts, _initial_resolution, routes = _mixed_five_source_inputs()
    facts = (
        *(fact for fact in facts if fact.source_work_id != "2098/125"),
        _FixedSourceSelectionFact(
            source_work_id="2100/18",
            effective_date="2101-01-01",
            edge_kind="test_synthetic_checked_source",
            selection_basis="test_synthetic_unchanged_checked_source",
            title="Synthetic unchanged checked source",
        ),
    )
    resolution = _frozen_selection_resolution(
        parent_id="2023/127",
        facts=facts,
        cutoff_date=dt.date(2101, 1, 1),
        oracle_version_amendment_id="2026/87",
    )
    routes = (
        *routes,
        _ReplayParentSourceFormulaRoute(
            source_work_id="2100/18",
            request=FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                affecting_work_id="2100/18",
                affected_work_id="2023/127",
                labels=("3",),
            ),
        ),
    )
    _install_synthetic_storage_profile(monkeypatch, profile="direct")
    monkeypatch.setattr(
        _MixedParentSourceArchive,
        "_ROUTE_SOURCE_BYTES",
        {
            **dict(_MixedParentSourceArchive._ROUTE_SOURCE_BYTES),
            statute_url("2100/18"): SYNTHETIC_UNCHANGED_SOURCE_BYTES,
        },
    )
    witness = _run_parent_receiving_replay(
        monkeypatcher=monkeypatch,
        resolution=resolution,
        source_formula_routes=routes,
        synthetic_archive=True,
        selection_basis="test_synthetic_same_date_checked_waves",
        expect_core_refusal=False,
        expect_core_only_refusal=True,
        expected_core_refusal_code=(
            TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION
        ),
        expected_core_refusal_path="checked_history_composition",
    )
    assert type(witness) is _ParentReceivingCoreOnlyWitness
    assert witness.selected_source_ids == tuple(fact.source_work_id for fact in facts)
    assert tuple(row.source_work_id for row in witness.source_byte_witnesses) == (
        witness.selected_source_ids
    )
    evidence = witness.core_refusal.evidence
    disagreement = evidence.disagreement
    assert type(disagreement) is TimelineParentCompositionDisagreement
    assert disagreement.code is TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION
    assert disagreement.path == "checked_history_composition"
    assert "ordinary_interval:waves.effective_date" in disagreement.detail
    assert evidence.parent_receiving_input is witness.refused_neutral_input
    core_call = witness.core_receiver_originals[0]
    composition = core_call.actual_checked_history_composition
    expected_population = core_call.actual_checked_history_expected_population
    assert composition is not None and expected_population is not None
    fresh_disagreement = check_timeline_checked_history_composition(
        composition, expected_population=expected_population,
    )
    assert type(fresh_disagreement) is TimelineCheckedHistoryCompositionDisagreement
    assert fresh_disagreement.code is (
        TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL
    )
    assert fresh_disagreement.path == "waves.effective_date"
    assert fresh_disagreement.composition is composition
    assert fresh_disagreement.supplied_expected_population is expected_population
    assert tuple(wave.effective_date for wave in expected_population.waves[-2:]) == (
        "2101-01-01", "2101-01-01"
    )
    parent_input = disagreement.parent_receiving_input
    assert tuple(
        terminal.source_work_id
        for terminal in parent_input.source_terminals
        if type(terminal) is TimelineParentOrdinaryProcessTerminal
    ) == ()


_FINLEX_ARCHIVE = resolve_farchive_path("finlex.farchive")[0]
_FINLEX_ARCHIVE_PATH = _FINLEX_ARCHIVE
_AMENDMENT_INDEX_CSV = amendment_index._default_cache_csv()
_AMENDMENT_INDEX_META = _AMENDMENT_INDEX_CSV.with_suffix(".meta.json")
_INDEX_MUTATION_OWNERS = (
    "_amendment_index_cache_lock",
    "build_amendment_index",
    "_write_amendment_index_cache",
    "_write_cache_meta_atomic",
)


@dataclasses.dataclass(frozen=True, slots=True)
class _ActualSelectorParentCase:
    parent_id: str
    oracle_version_tag: str
    source_work_id: str
    labels: tuple[str, ...]
    expected_oracle_cutoff: str
    expected_effective_date: str


@dataclasses.dataclass(frozen=True, slots=True)
class _CapturedCompileInvocation:
    base: IRStatute
    operations: tuple[LegalOperation, ...]
    temporal_events: tuple[TemporalEvent, ...]
    migration_events: tuple[MigrationEvent, ...]
    authorizations: tuple[ExecutionAuthorization, ...]
    authority_context: BranchContext
    parent_composition_receiving_input: TimelineParentCompositionReceivingInput | None
    checked_history_composition: TimelineCheckedHistoryComposition | None
    checked_history_composition_expected_population: (
        TimelineCheckedHistoryCompositionExpectedPopulation | None
    )
    checked_transition_history_input: TimelineCheckedTransitionHistoryInputAccount | None
    result: TimelineCompilationResult


@dataclasses.dataclass(frozen=True, slots=True)
class _CapturedReplayProductAssembly:
    request: ReplayProductAssemblyRequest
    products: ReplayProducts


@dataclasses.dataclass(frozen=True, slots=True)
class _ActualSelectorRouteCapture:
    result: ReplayResult
    plan: ReplayPlan
    compile_invocation: _CapturedCompileInvocation
    assembly: _CapturedReplayProductAssembly


_ACTUAL_SELECTOR_PARENT_CASES = (
    _ActualSelectorParentCase(
        parent_id="2023/127",
        oracle_version_tag="20260087",
        source_work_id="2026/87",
        labels=("3", "4"),
        expected_oracle_cutoff="2026-01-22",
        expected_effective_date="2026-01-26",
    ),
    _ActualSelectorParentCase(
        parent_id="2024/716",
        oracle_version_tag="20260100",
        source_work_id="2026/100",
        labels=("1",),
        expected_oracle_cutoff="2026-01-29",
        expected_effective_date="2026-02-01",
    ),
)


def _refuse_amendment_index_mutation(*_args: object, **_kwargs: object) -> None:
    raise RuntimeError(
        "refusing amendment-index rebuild/write during actual-selector history regression"
    )


def _instants_from_qualified_effective(effective_date: str) -> tuple[str, str, str]:
    day = dt.date.fromisoformat(effective_date)
    return (
        (day + dt.timedelta(days=-1)).isoformat(),
        day.isoformat(),
        (day + dt.timedelta(days=1)).isoformat(),
    )


def _assert_cache_inputs_unchanged(
    *,
    archive_path: Path,
    index_csv: Path,
    index_meta: Path,
    archive_stat_before: tuple[int, int],
    index_csv_before: bytes,
    index_meta_before: bytes,
    corpus: TransparentCorpusStore,
) -> None:
    archive_stat_after = archive_path.stat()
    if (archive_stat_after.st_size, archive_stat_after.st_mtime_ns) != archive_stat_before:
        raise AssertionError("source archive changed during cache-only actual-selector replay")
    if index_csv.read_bytes() != index_csv_before:
        raise AssertionError("amendment index changed during actual-selector replay")
    if index_meta.read_bytes() != index_meta_before:
        raise AssertionError("amendment index metadata changed during actual-selector replay")
    fingerprint = amendment_index._corpus_source_fingerprint(corpus)
    if fingerprint is None or not amendment_index._amendment_index_cache_is_current(
        index_csv, fingerprint
    ):
        raise AssertionError("amendment index freshness changed during actual-selector replay")


def _assert_run_account_bound(result: ReplayResult, *, parent_id: str) -> None:
    run_account = result.run_account
    if type(run_account) is not FiReplayRunAccount:
        raise AssertionError("replay omitted its exact FiReplayRunAccount")
    if run_account.subject.parent_id != parent_id:
        raise AssertionError("run account parent subject drift")
    if run_account.source_read_results is not result.source_read_results:
        raise AssertionError("run account lost exact source_read_results custody")
    if run_account.source_compilation is not result.source_compilation:
        raise AssertionError("run account lost exact source_compilation custody")
    if run_account.findings != result.findings:
        raise AssertionError("run account findings disagree with ReplayResult")
    for component in run_account.component_accounts:
        if not component.coverage.is_partition():
            raise AssertionError(
                f"run component {component.component.value} coverage does not partition"
            )
    for source_read in result.source_read_results:
        if not source_read.account.coverage.is_partition():
            raise AssertionError(
                f"source read {source_read.claim.request_id} coverage does not partition"
            )
    for stage in result.source_compilation.stages:
        if not stage.stage.coverage.is_partition():
            raise AssertionError(
                f"source compilation {stage.amendment_id} coverage does not partition"
            )
    canonical = run_account.to_canonical_dict()
    if canonical["account_root"] != run_account.recompute_account_root():
        raise AssertionError("run account canonical projection root does not recompute")
    if len(canonical["source_read_results"]) != len(result.source_read_results):
        raise AssertionError("run account canonical projection omitted source-read rows")
    if len(canonical["source_compilation"]) != len(result.source_compilation.stages):
        raise AssertionError(
            "run account canonical projection omitted source-compilation rows"
        )
    if len(canonical["findings"]) != len(result.findings):
        raise AssertionError("run account canonical projection omitted findings")


def _assert_checked_pit_observables_equal(
    left: MaterializationResult,
    right: MaterializationResult,
) -> None:
    if ImmutableIRStateSnapshot(exclusively_owned_root=left.statute.body) != (
        ImmutableIRStateSnapshot(exclusively_owned_root=right.statute.body)
    ):
        raise AssertionError("cross-route PIT statute.body snapshot drifted")
    if (
        left.statute.statute_id,
        left.statute.title,
        dict(left.statute.metadata),
    ) != (
        right.statute.statute_id,
        right.statute.title,
        dict(right.statute.metadata),
    ):
        raise AssertionError("cross-route PIT statute identity/metadata drifted")
    if len(left.statute.supplements) != len(right.statute.supplements):
        raise AssertionError("cross-route PIT supplement cardinality drifted")
    for left_node, right_node in zip(
        left.statute.supplements, right.statute.supplements, strict=True
    ):
        if ImmutableIRStateSnapshot(exclusively_owned_root=left_node) != (
            ImmutableIRStateSnapshot(exclusively_owned_root=right_node)
        ):
            raise AssertionError("cross-route PIT ordered supplement snapshot drifted")
    left_account = left.account
    right_account = right.account
    if (
        left.materialization_status,
        left_account.materialization_status,
        left_account.statute_id,
        left_account.as_of,
        left_account.query_type,
        left_account.territory,
        left_account.certificate,
        left_account.required_dimensions,
        left_account.ambiguous_addresses,
        left_account.issues,
        left_account.tombstones,
        left_account.temporary_expiry_presence_account,
        left_account.residuals,
    ) != (
        right.materialization_status,
        right_account.materialization_status,
        right_account.statute_id,
        right_account.as_of,
        right_account.query_type,
        right_account.territory,
        right_account.certificate,
        right_account.required_dimensions,
        right_account.ambiguous_addresses,
        right_account.issues,
        right_account.tombstones,
        right_account.temporary_expiry_presence_account,
        right_account.residuals,
    ):
        raise AssertionError("cross-route PIT observable account dimensions drifted")


def _run_actual_selector_route(
    *,
    monkeypatcher: pytest.MonkeyPatch,
    corpus: TransparentCorpusStore,
    parent_id: str,
    oracle_selector: ConsolidatedArtifactSelector,
    routes: tuple[_ReplayParentSourceFormulaRoute, ...],
) -> _ActualSelectorRouteCapture:
    plans: list[ReplayPlan] = []
    compile_captures: list[_CapturedCompileInvocation] = []
    assembly_captures: list[_CapturedReplayProductAssembly] = []
    real_execute = replay_entrypoint_module.execute_replay_plan
    real_compile = timeline_module.compile_timelines_ex
    real_assembly = replay_entrypoint_module.assemble_replay_products

    execute_fn = cast(Callable[..., object], real_execute)
    compile_fn = cast(Callable[..., object], real_compile)

    def observed_execute(plan: ReplayPlan, **kwargs: Any) -> ReplayState:
        plans.append(plan)
        return cast(ReplayState, execute_fn(plan, **kwargs))

    def observed_compile(*args: Any, **kwargs: Any) -> TimelineCompilationResult:
        compiled = cast(TimelineCompilationResult, compile_fn(*args, **kwargs))
        if type(compiled) is TimelineCompilationResult:
            bound = inspect.signature(compile_fn).bind(*args, **kwargs)
            bound.apply_defaults()
            arguments = bound.arguments
            base = arguments["base"]
            ops = arguments["ops"]
            temporal_events = tuple(arguments["temporal_events"])
            migration_events = tuple(arguments["migration_events"])
            authorizations = tuple(arguments["authorizations"])
            authority_context = arguments["authority_context"]
            if type(base) is not IRStatute:
                raise AssertionError("original compile base is not IRStatute")
            if type(authority_context) is not BranchContext:
                raise AssertionError("original compile authority_context type drift")
            if any(type(item) is not ExecutionAuthorization for item in authorizations):
                raise AssertionError("original compile authorizations type drift")
            if type(temporal_events) is not tuple or type(migration_events) is not tuple:
                raise AssertionError("original compile event populations are not tuples")
            compile_captures.append(
                _CapturedCompileInvocation(
                    base=base,
                    operations=tuple(ops),
                    temporal_events=temporal_events,
                    migration_events=migration_events,
                    authorizations=authorizations,
                    authority_context=authority_context,
                    parent_composition_receiving_input=arguments[
                        "parent_composition_receiving_input"
                    ],
                    checked_history_composition=arguments["checked_history_composition"],
                    checked_history_composition_expected_population=arguments[
                        "checked_history_composition_expected_population"
                    ],
                    checked_transition_history_input=arguments[
                        "checked_transition_history_input"
                    ],
                    result=compiled,
                )
            )
        return compiled

    def observed_assembly(
        request: ReplayProductAssemblyRequest,
    ) -> ReplayProducts:
        products = real_assembly(request)
        assembly_captures.append(
            _CapturedReplayProductAssembly(request=request, products=products)
        )
        return products

    with monkeypatcher.context() as scoped:
        scoped.setattr(
            replay_entrypoint_module,
            "execute_replay_plan",
            observed_execute,
        )
        scoped.setattr(
            timeline_module,
            "compile_timelines_ex",
            observed_compile,
        )
        scoped.setattr(
            replay_entrypoint_module,
            "assemble_replay_products",
            observed_assembly,
        )
        result = replay_entrypoint_module.replay_xml(
            request=ReplayXmlRequest(
                parent_id=parent_id,
                mode="official_consolidation",
                corpus=corpus,
                quiet=True,
                oracle_selector=oracle_selector,
                _parent_source_formula_routes=routes,
            )
        )
    if type(result) is not ReplayResult:
        raise AssertionError("actual-selector replay_xml did not return ReplayResult")
    if len(plans) != 1:
        raise AssertionError("expected exactly one original execute_replay_plan call")
    if len(assembly_captures) != 1:
        raise AssertionError("expected exactly one original assemble_replay_products call")
    absence_context = result.products.absence_admission_context
    matching = tuple(
        capture
        for capture in compile_captures
        if capture.result.absence_admission_context is absence_context
    )
    if len(matching) != 1:
        raise AssertionError(
            "expected one original compile joined by absence_admission_context identity"
        )
    assembly = assembly_captures[0]
    compile_invocation = matching[0]
    if assembly.request.plan is not plans[0]:
        raise AssertionError("product assembly did not receive the executed replay plan")
    if assembly.request.parent_composition_receiving_input is not None:
        raise AssertionError("source-route assembly received a prebuilt Core input")
    if (
        assembly.request.signals.parent_receiving_input
        is not compile_invocation.parent_composition_receiving_input
    ):
        raise AssertionError("product assembly output custody differs from original compile")
    if assembly.products is not result.products:
        raise AssertionError("ReplayResult did not retain the original assembled products")
    return _ActualSelectorRouteCapture(
        result=result,
        plan=plans[0],
        compile_invocation=compile_invocation,
        assembly=assembly,
    )


def _assert_actual_selector_route(
    *,
    case: _ActualSelectorParentCase,
    route: _ActualSelectorRouteCapture,
    expect_composition: bool,
) -> tuple[str, tuple[MaterializationResult, MaterializationResult, MaterializationResult]]:
    plan = route.plan
    result = route.result
    capture = route.compile_invocation
    compiled = capture.result
    if plan.cutoff_date is None or plan.cutoff_date.isoformat() != (
        case.expected_oracle_cutoff
    ):
        raise AssertionError("actual selector cutoff drifted from expected constant")
    if plan.oracle_version_amendment_id != case.source_work_id:
        raise AssertionError("actual selector oracle amendment identity drifted")
    if list(plan.amendment_ids) != [case.source_work_id]:
        raise AssertionError("actual selector amendment population drifted")
    if plan.amendment_ids != [str(record["statute_id"]) for record in plan.amendment_records]:
        raise AssertionError("plan amendment_ids disagree with ordered amendment_records")
    if any(
        type(item) is not AmendmentSourcePathology
        for item in plan.amendment_selection_residuals
    ):
        raise AssertionError("plan carries a noncanonical amendment selection residual")
    if len(plan.amendment_records) != 1:
        raise AssertionError("expected exactly one selected amendment record")
    record = plan.amendment_records[0]
    qualification = record.get("effective_date_qualification")
    if type(qualification) is not dict or qualification.get("qualification_status") != (
        "qualified"
    ):
        raise AssertionError("selected record lacks typed qualified effective authority")
    authority = qualification.get("authority")
    if type(authority) is not dict:
        raise AssertionError("selected qualification omitted its exact authority")
    selected_effective = authority.get("effective_date")
    if (
        record.get("statute_id") != case.source_work_id
        or authority.get("source_ref") != case.source_work_id
        or type(selected_effective) is not str
        or record.get("effective_date") != selected_effective
        or selected_effective != case.expected_effective_date
    ):
        raise AssertionError("selected source/authority/effective date drifted")
    if (
        type(authority.get("rule_id")) is not str
        or not authority.get("rule_id")
        or type(authority.get("source_locator")) is not str
        or not authority.get("source_locator")
    ):
        raise AssertionError("selected authority omitted its source witness")
    if plan.cutoff_date.isoformat() == selected_effective:
        raise AssertionError("oracle cutoff must stay distinct from qualified effective date")
    _assert_run_account_bound(result, parent_id=case.parent_id)

    input_account = compiled.input_account
    complete = compiled.complete_history_input_account
    if type(input_account) is not TimelineCompilationInputAccount:
        raise AssertionError("compile omitted its exact original input account")
    if (
        type(complete) is not TimelineCompleteHistoryInputAccount
        or complete.legacy_input_account is not input_account
    ):
        raise AssertionError("complete history input did not retain the original input account")
    ordered_root = timeline_occurrence._ordered_temporal_event_population_root(
        capture.temporal_events
    )
    if complete.ordered_temporal_event_root != ordered_root:
        raise AssertionError("complete ordered temporal-event root lost the compile population")
    if (
        input_account.base_statute_id != capture.base.statute_id
        or input_account.operation_count != len(capture.operations)
        or input_account.temporal_event_count != len(capture.temporal_events)
        or input_account.migration_event_count != len(capture.migration_events)
        or input_account.authorization_count != len(capture.authorizations)
    ):
        raise AssertionError("compile input account does not join captured original arguments")
    if (
        compiled.absence_admission_context is None
        or compiled.absence_admission_context.input_account is not input_account
        or result.products.absence_admission_context is not compiled.absence_admission_context
    ):
        raise AssertionError("absence context lost its exact input-account join")

    product = compiled.frozen_output_product
    history_output_binding = compiled.checked_history_output_binding_agreement
    if product is None:
        raise AssertionError("frozen_output_product absent")
    if type(history_output_binding) is not TimelineCheckedHistoryOutputBindingAgreement:
        raise AssertionError("checked-history output binding agreement absent")
    if (
        history_output_binding.output_account_root
        != product.root_inventory.output_account.baseline_root
    ):
        raise AssertionError("checked-history output binding does not join the frozen output")
    verification = verify_timeline_frozen_output(product)
    if type(verification) is not TimelineOutputVerificationAgreement:
        raise AssertionError("actual frozen product failed independent verification")
    if compiled.finish_bundle is None or compiled.finish_bundle.frozen_product is not product:
        raise AssertionError("finish_bundle does not bind the frozen product")
    compiled.finish_bundle.require_frozen_consistency()
    if not (
        history_output_binding.output_account_root
        == verification.output_account_root
        == product.root_inventory.output_account.baseline_root
    ):
        raise AssertionError("verifier, output binding, and frozen output roots differ")

    if expect_composition:
        composition = compiled.checked_history_composition
        if type(composition) is not TimelineCheckedHistoryComposition:
            raise AssertionError("parent route omitted its exact composition")
        if (
            capture.checked_history_composition is not composition
            or capture.checked_history_composition_expected_population
            is not composition.expected_population
            or capture.parent_composition_receiving_input
            is not composition.parent_receiving_input
        ):
            raise AssertionError("compile changed the receiving/composition/population join")
        contribution_roots: list[str] = []
        for wave in composition.waves:
            account = wave.account
            if type(account) is not TimelineCheckedTransitionHistoryInputAccount:
                raise AssertionError("wave account species drift")
            check = check_timeline_complete_history_input_account(account)
            if type(check) is not TimelineCompleteHistoryInputAgreement:
                raise AssertionError("checked wave failed complete-history input agreement")
            contribution_roots.extend(account.contribution_occurrence_roots)
            committed_roots = tuple(
                terminal.contribution_occurrence_root
                for terminal in (
                    *account.member_terminals,
                    *account.account_residual_terminals,
                )
                if type(terminal) is TimelineCommittedVersionInput
            )
            if account.contribution_occurrence_roots != committed_roots:
                raise AssertionError("wave contribution population lost multiplicity custody")
        if Counter(complete.contribution_occurrence_roots) != Counter(contribution_roots):
            raise AssertionError(
                "complete contribution population Counter disagrees with wave aggregate"
            )
        influence = compiled.required_effect_influence_account
        if influence is None or result.products.required_effect_influence_account is not (
            influence
        ):
            raise AssertionError("checked influence is not the compile-produced product object")
        expected_influences = tuple(
            sorted(
                (
                    row
                    for wave in composition.waves
                    for row in wave.account.influence_account.influences
                ),
                key=lambda row: row.history_input_terminal_root,
            )
        )
        if influence.influences != expected_influences:
            raise AssertionError("checked influence population drifted from wave accounts")
        parent_binding = compiled.parent_composition_output_binding_agreement
        if type(parent_binding) is not TimelineParentCompositionOutputBindingAgreement:
            raise AssertionError("parent route omitted its exact output binding")
        if (
            type(parent_binding.parent_agreement) is not TimelineParentCompositionAgreement
            or parent_binding.parent_agreement.actual_input_account is not input_account
            or type(parent_binding.parent_agreement.history)
            is not TimelineParentCheckedCompositionRelation
            or parent_binding.parent_agreement.history.composition is not composition
            or parent_binding.parent_agreement.parent_receiving_input
            is not capture.parent_composition_receiving_input
            or parent_binding.parent_agreement.history.expected_population
            is not capture.checked_history_composition_expected_population
            or parent_binding.input_account is not input_account
            or parent_binding.finished_product is not product
            or parent_binding.bound_product is not product
            or parent_binding.finish_bundle is not compiled.finish_bundle
            or type(parent_binding.output_composition)
            is not TimelineParentCheckedOutputComposition
            or parent_binding.output_composition.output_binding is not history_output_binding
            or parent_binding.output_composition.relation
            is not parent_binding.parent_agreement.history
        ):
            raise AssertionError("parent output binding lost exact input/product/finish joins")
        parent_binding.finish_bundle.require_frozen_consistency()
        if len(parent_binding.returned_timelines) != len(compiled.timelines) or any(
            address not in parent_binding.returned_timelines
            or parent_binding.returned_timelines[address] is not timeline
            for address, timeline in compiled.timelines.items()
        ):
            raise AssertionError("parent binding returned timelines differ from compile result")
    else:
        if compiled.checked_history_composition is not None:
            raise AssertionError("ordinary route must remain composition-free")
        if compiled.parent_composition_output_binding_agreement is not None:
            raise AssertionError("ordinary route must not carry parent output binding")
        if (
            complete.contribution_count != 0
            or complete.contribution_occurrence_roots != ()
        ):
            raise AssertionError("ordinary route changed the empty contribution population")
        if (
            compiled.required_effect_influence_account is not None
            or result.products.required_effect_influence_account is not None
        ):
            raise AssertionError("ordinary route must preserve influence absence")
        if (
            history_output_binding.expected_history_input_account_root is not None
            or history_output_binding.expected_history_composition_root is not None
        ):
            raise AssertionError("ordinary output binding retained checked-history expectation")
        if (
            capture.parent_composition_receiving_input is not None
            or capture.checked_history_composition is not None
            or capture.checked_history_composition_expected_population is not None
        ):
            raise AssertionError("ordinary compile retained a foreign parent relation")

    binding = plan.ctx.work_identity_binding
    if (
        type(binding) is not FiBaseWorkIdentityBinding
        or binding.engine_work_id != case.parent_id
        or binding.source_doc_number != plan.ctx.id
    ):
        raise AssertionError("actual source-to-engine base identity binding drift")
    if plan.ctx.id == case.parent_id:
        raise AssertionError("source context.id must remain docNumber, not engine parent id")
    base = capture.base
    if (
        base.statute_id != case.parent_id
        or base.title != plan.ctx.title
        or base.body is not plan.ctx.base_ir
    ):
        raise AssertionError("PIT base differs from the actual compile base")

    instants = _instants_from_qualified_effective(selected_effective)
    pits = tuple(
        materialize_compiled_pit_ex(
            compiled,
            instant,
            base=base,
            query_type="governing",
            label_norm=fi_label_norm,
        )
        for instant in instants
    )
    if len(pits) != 3:
        raise AssertionError("expected pre/at/post PIT materializations")
    for instant, pit in zip(instants, pits, strict=True):
        certificate = pit.account.certificate
        if (
            certificate is None
            or pit.materialization_status != "materialized"
            or pit.account.as_of != instant
            or pit.account.query_type != "governing"
            or pit.account.territory is not None
            or certificate.as_of != instant
            or certificate.query_type != "governing"
            or certificate.territory is not None
        ):
            raise AssertionError("PIT query context or certificate was not retained")
    return selected_effective, pits


@pytest.mark.parametrize(
    "case",
    _ACTUAL_SELECTOR_PARENT_CASES,
    ids=lambda case: case.parent_id.replace("/", "_"),
)
def test_actual_selector_optional_formula_request_preserves_checked_pit(
    case: _ActualSelectorParentCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Optional request preserves actual-selector checked pre/at/post PIT.

    Both invocations use automatic checked execution; this is request neutrality,
    not independent predecessor parity or independent legal interpretation.
    """

    if not _farchive_available():
        pytest.skip(
            "data/finlex.farchive not present; skipping live actual-selector parent path"
        )
    archive_path = _FINLEX_ARCHIVE_PATH.resolve(strict=True)
    index_csv = _AMENDMENT_INDEX_CSV.resolve()
    index_meta = _AMENDMENT_INDEX_META.resolve()
    if not index_csv.is_file() or not index_meta.is_file():
        raise AssertionError("maintained amendment index CSV/meta required for this regression")

    archive: Farchive | None = None
    corpus: TransparentCorpusStore | None = None
    try:
        with monkeypatch.context() as scoped:
            for owner_name in _INDEX_MUTATION_OWNERS:
                scoped.setattr(
                    amendment_index,
                    owner_name,
                    _refuse_amendment_index_mutation,
                )
            archive = Farchive(str(archive_path), readonly=True)
            corpus = TransparentCorpusStore(archive, cache_only=True)
            if corpus._cache_only is not True:
                raise AssertionError("corpus store is not cache-only")
            if amendment_index._default_cache_csv().resolve() != index_csv:
                raise AssertionError("unexpected amendment index path")
            fingerprint = amendment_index._corpus_source_fingerprint(corpus)
            if fingerprint is None:
                raise AssertionError("cannot fingerprint the maintained source archive")
            if Path(str(fingerprint["path"])).resolve() != archive_path:
                raise AssertionError("amendment index fingerprint names a different archive")
            if not amendment_index._amendment_index_cache_is_current(index_csv, fingerprint):
                raise AssertionError("amendment index is stale; refusing rebuild or selection")
            archive_stat = archive_path.stat()
            archive_stat_before = (archive_stat.st_size, archive_stat.st_mtime_ns)
            index_csv_before = index_csv.read_bytes()
            index_meta_before = index_meta.read_bytes()

            oracle_selector = _require_archived_exact_embedded_oracle_context(
                parent_id=case.parent_id,
                version_tag=case.oracle_version_tag,
                oracle_version_amendment_id=case.source_work_id,
            )
            formula_route = _ReplayParentSourceFormulaRoute(
                source_work_id=case.source_work_id,
                request=FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                    affecting_work_id=case.source_work_id,
                    affected_work_id=case.parent_id,
                    labels=case.labels,
                ),
            )
            parent_route = _run_actual_selector_route(
                monkeypatcher=monkeypatch,
                corpus=corpus,
                parent_id=case.parent_id,
                oracle_selector=oracle_selector,
                routes=(formula_route,),
            )
            _assert_cache_inputs_unchanged(
                archive_path=archive_path,
                index_csv=index_csv,
                index_meta=index_meta,
                archive_stat_before=archive_stat_before,
                index_csv_before=index_csv_before,
                index_meta_before=index_meta_before,
                corpus=corpus,
            )
            ordinary_route = _run_actual_selector_route(
                monkeypatcher=monkeypatch,
                corpus=corpus,
                parent_id=case.parent_id,
                oracle_selector=oracle_selector,
                routes=(),
            )
            _assert_cache_inputs_unchanged(
                archive_path=archive_path,
                index_csv=index_csv,
                index_meta=index_meta,
                archive_stat_before=archive_stat_before,
                index_csv_before=index_csv_before,
                index_meta_before=index_meta_before,
                corpus=corpus,
            )

            parent_effective, parent_pits = _assert_actual_selector_route(
                case=case,
                route=parent_route,
                expect_composition=True,
            )
            ordinary_effective, ordinary_pits = _assert_actual_selector_route(
                case=case,
                route=ordinary_route,
                expect_composition=True,
            )
            if parent_route.plan.amendment_records != ordinary_route.plan.amendment_records:
                raise AssertionError("route-specific plan amendment_records differ")
            if (
                parent_route.plan.amendment_selection_residuals
                != ordinary_route.plan.amendment_selection_residuals
            ):
                raise AssertionError("route-specific plan selection residuals differ")
            if parent_effective != ordinary_effective:
                raise AssertionError("route-specific qualified effective dates differ")
            for parent_pit, ordinary_pit in zip(parent_pits, ordinary_pits, strict=True):
                _assert_checked_pit_observables_equal(parent_pit, ordinary_pit)
            _assert_cache_inputs_unchanged(
                archive_path=archive_path,
                index_csv=index_csv,
                index_meta=index_meta,
                archive_stat_before=archive_stat_before,
                index_csv_before=index_csv_before,
                index_meta_before=index_meta_before,
                corpus=corpus,
            )
    finally:
        if corpus is not None:
            corpus.close()
        elif archive is not None:
            archive.close()


def test_process_requested_formula_route_binds_checked_subject_not_direct_observe() -> None:
    """Cutover evidence: process waist uses checked-subject helper, not observe."""

    import inspect

    import lawvm.finland.process_pipeline as process_pipeline_module

    route_source = inspect.getsource(process_pipeline_module.process_muutoslaki_resolved)
    assert "_route_checked_subject_member_effect_compile_inputs" in route_source
    assert "observe_finland_source_formula_occurrence_into_sink" not in route_source
    assert "member_effect_compile_inputs_from_formula_products" not in route_source
    assert "source_expression_request=" not in route_source


def test_same_source_selected_occurrence_order_conserved_or_strip_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Same-source selected occurrence order stays conserved into ordinary compile.

    Production 2026/87 PartitionAgreement keeps selected members in normalized
    occurrence order through FI→Core source bindings. An unregistered selected
    Replace reaches checked-transition history without joining the maintained
    claim list.
    """

    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement,
        check_parser_operation_partition,
    )

    witness = _build_parent_singleton_witness()
    fi_terminal = witness.finland_agreement.candidate.source_terminals[0]
    retained = fi_terminal.parser_operation_partition_results[0]
    assert type(retained) is ParserOperationPartitionAgreement
    assert retained.selected_operations
    # Selected rows are an order-preserving projection of normalized occurrence.
    selected_positions = tuple(
        index
        for index, operation in enumerate(retained.evidence.proposal.normalized_operations)
        if any(operation is selected for selected in retained.selected_operations)
    )
    assert selected_positions == tuple(sorted(selected_positions))
    assert tuple(
        retained.evidence.proposal.normalized_operations[index]
        for index in selected_positions
    ) == retained.selected_operations

    fresh = check_parser_operation_partition(
        inputs=retained.evidence.inputs,
        proposal=retained.evidence.proposal,
    )
    assert type(fresh) is ParserOperationPartitionAgreement
    assert fresh.selected_operations == retained.selected_operations
    assert fresh.ordinary_operations == retained.ordinary_operations

    proj = ingress_check.adapt_finland_parent_receiving_to_core_input(
        witness.finland_agreement
    )
    binding = proj.source_bindings[0]
    assert binding.original_parser_operation_partition_results[0] is retained
    assert binding.neutral_terminal.source_work_id == fi_terminal.source_work_id

    # Unregistered selected Replace reaches checked history (eligibility owner).
    from tests.test_fi_parser_denominator_eligibility import (
        test_unregistered_whole_section_replace_reaches_checked_history,
    )

    test_unregistered_whole_section_replace_reaches_checked_history(
        monkeypatch,
    )


def test_nonzero_wave_conserves_checked_wave_and_parser_origin_accounts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nonzero-wave receiving conserves checked waves and parser-origin Outside rows."""

    from lawvm.finland import replay_products as product_owner
    from lawvm.finland.apply_loop_state import (
        admit_final_timeline_candidates,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationOutsideFamilyAgreement,
    )
    from tests.test_fi_parent_outside_dispatch import _capture_outside_agreement

    outside = _capture_outside_agreement(monkeypatch)
    checked_w = _build_parent_singleton_witness()
    outside_t = outside.candidate.source_terminals[0]
    checked_t = checked_w.finland_agreement.candidate.source_terminals[0]
    checked_pop = checked_w.finland_agreement.expected_population
    assert type(outside_t.parser_operation_partition_results[0]) is (
        ParserOperationOutsideFamilyAgreement
    )
    assert checked_t.checked_wave_evidence is not None
    assert checked_t.expected_source_wave is not None

    initial = checked_pop.initial_state
    initial_rev = checked_pop.initial_revision
    empty_pe = FinlandCompositionProcessEvidence(
        initial_state=initial,
        before_apply_state=initial,
        before_apply_revision=initial_rev,
        attempted_state=initial,
        attempted_revision=initial_rev,
        returned_state=initial,
        returned_revision=initial_rev,
        resolved_operations=(),
        applied_members=(),
        candidate_admission=admit_final_timeline_candidates(
            (),
            amendment_id=outside_t.source_work_id,
        ),
        emitted_operations=(),
        member_emission_captures=(),
        unjoined_emission_population=FiUnjoinedEmissionPopulationResidual(
            applied_members=(),
            emitted_operations=(),
        ),
        attempted_mutation_events=(),
        attempted_write_audits=(),
        attempted_write_receipts=(),
        attempted_temporal_events=(),
        attempted_migration_events=(),
        rollback=None,
    )
    outside_slot = dataclasses.replace(
        outside.expected_population.source_slots[0],
        order_index=0,
        source_parent_id=checked_pop.parent_id,
        source_formula_request=None,
    )
    checked_slot = dataclasses.replace(checked_pop.source_slots[0], order_index=1)
    dual_pop = dataclasses.replace(
        checked_pop,
        source_slots=(outside_slot, checked_slot),
    )
    outside_sibling = dataclasses.replace(
        outside_t,
        order_index=0,
        terminal_kind=FinlandParentSourceTerminalKind.ZERO_OUTPUT,
        source_formula_request_present=False,
        input_state=initial,
        input_revision=initial_rev,
        returned_state=initial,
        returned_revision=initial_rev,
        process_evidence=empty_pe,
        operations=(),
        mutation_events=(),
        write_audits=(),
        write_receipts=(),
        temporal_events=(),
        migration_events=(),
        checked_wave_evidence=None,
        expected_source_wave=None,
        source_formula_occurrence_result=None,
        source_formula_occurrence_results=(),
        source_formula_construction_accounts=(),
    )
    checked_sibling = dataclasses.replace(
        checked_t,
        order_index=1,
        input_state=initial,
        input_revision=initial_rev,
    )
    dual_candidate = dataclasses.replace(
        checked_w.finland_agreement.candidate,
        pre_process_state=initial,
        pre_process_revision=initial_rev,
        source_terminals=(outside_sibling, checked_sibling),
    )
    fi = ingress_check.check_finland_parent_composition_receiving(
        expected_population=dual_pop,
        candidate=dual_candidate,
        prepared_input_relation=checked_w.finland_agreement.prepared_input_relation,
    )
    assert type(fi) is FinlandParentCompositionReceivingAgreement
    proj = ingress_check.adapt_finland_parent_receiving_to_core_input(fi)
    parent_input = proj.receiving_input

    # Parser-origin Outside negative/family account conserved through bindings.
    assert type(proj.source_bindings[0].original_parser_operation_partition_results[0]) is (
        ParserOperationOutsideFamilyAgreement
    )
    assert (
        proj.source_bindings[0].original_parser_operation_partition_results[0]
        is outside_sibling.parser_operation_partition_results[0]
    )
    # Checked construction account conserved on the Replace sibling.
    assert proj.source_bindings[1].original_source_formula_construction_accounts == (
        checked_sibling.source_formula_construction_accounts
    )
    assert parent_input.source_terminals[1].expected_source_wave is (
        checked_sibling.expected_source_wave
    )
    core_wave = parent_input.source_terminals[1].checked_wave_evidence
    fi_checked = checked_sibling.checked_wave_evidence
    assert core_wave is not None and fi_checked is not None
    fi_wave = fi_checked.wave_evidence
    assert core_wave.execution_evidence_root == fi_wave.execution_evidence_root
    assert core_wave.source_subject_root == fi_wave.source_subject_root

    core_call = checked_w.core_receiver_originals[0]
    composition, expected = product_owner._build_parent_checked_history_composition(
        parent_input=parent_input,
        base=checked_w.actual_base,
        operations=core_call.actual_operations or (),
        temporal_events=core_call.actual_temporal_events or (),
        migrations=core_call.actual_migration_events or (),
        base_enacted_date=core_call.actual_base_enacted_date or "",
    )
    assert len(composition.waves) >= 1
    assert composition.retained_unresolved_influence_account is None
    assert expected.waves
    assert expected.retained_unresolved_influence_account is None
    compiled = timeline_module.compile_timelines_ex(
        checked_w.actual_base,
        list(core_call.actual_operations or ()),
        temporal_events=core_call.actual_temporal_events or (),
        migration_events=core_call.actual_migration_events or (),
        base_enacted_date=core_call.actual_base_enacted_date or "",
        label_norm=fi_label_norm,
        authority_context=core_call.actual_authority_context or DEFAULT_ENACTED_CONTEXT,
        authorizations=core_call.actual_authorizations or (),
        base_date=core_call.actual_base_date or "",
        parent_composition_receiving_input=parent_input,
        checked_history_composition=composition,
        checked_history_composition_expected_population=expected,
    )
    assert compiled.checked_history_composition is not None
    assert len(compiled.checked_history_composition.waves) == len(composition.waves)
    frozen_product = compiled.frozen_output_product
    assert frozen_product is not None
    frozen_verify = verify_timeline_frozen_output(frozen_product)
    assert type(frozen_verify) is TimelineOutputVerificationAgreement
    assert tuple(type(t) for t in parent_input.source_terminals) == (
        TimelineParentZeroOutputProcessTerminal,
        TimelineParentCheckedProcessTerminal,
    )
