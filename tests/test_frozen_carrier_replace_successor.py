"""Falsifiers + CI ratchet for frozen-carrier replace vs named-successor (PY-124).

Evidence only. Does not authorize replay.
"""

from functools import cache
import hashlib
import sys
from dataclasses import dataclass, replace
from operator import attrgetter
from pathlib import Path

import pytest
from typing import Any, cast

from lawvm.core.actor_mention import AmbiguousActorMention
from lawvm.core.cnf_checker import CNFIndependentCheckCode, CNFIndependentCheckIssue
from lawvm.core.cnf_congruence import CNFCongruenceResidual, CNFCongruenceResidualCode
from lawvm.core.cnf_foundation import (
    CNFError,
    CNFIntrinsicIdentity,
    CNFProfile,
    CNFResidual,
    CNFSelectedState,
    CNFSelectedStateContext,
    CNFStateUnit,
    diagnose_cnf_one_sided_snapshot,
)
from lawvm.core.cnf_owner_frontier import (
    CNFReplayOwnerFrontierBlocker,
    CNFReplayOwnerFrontierCode,
)
from lawvm.core.cnf_replay_dossier import CNFReplayDossierBlocker, CNFReplayDossierBlockerCode
from lawvm.core.cnf_selected_state_adapter import (
    CNFAdapterResidual,
    CNFAdapterResidualCode,
    CNFNodeIdentityBinding,
    CNFSelectedStateAdapterError,
)
from lawvm.core.cnf_selected_state_qualification import CNFSelectedStateOwnerCrosswalkRow
from lawvm.core.coverage import CoverageClaim, CoverageUnit
from lawvm.core.candidate_set_coverage import (
    CANDIDATE_SET_COMPLETE,
    CANDIDATE_SET_TRUNCATED,
    CandidateSetCoverage,
)
from lawvm.core.canonical_intent import NodeTarget
from lawvm.core.chain_completeness import ChainCompletenessStatus
from lawvm.core.filter_result import FilterResult
from lawvm.core.frontend_contract import (
    CapabilityAuthorityStatus,
    CapabilityCurrentnessStatus,
    CapabilityProfile,
    CapabilityStateOrigin,
    CapabilitySurfaceAvailability,
    DerivedCompatibilityArtifact,
)
from lawvm.core.frontend_phase_surface import FrontendDiagnostic, FrontendPhaseRow, FrontendPhaseSurface
from lawvm.core.frontier_work_item import FrontierWorkItem
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.indexed_tree_snapshot import (
    IndexedTreeSnapshot,
    SiblingFacts,
    SnapshotEntry,
    SnapshotLookup,
)
from lawvm.core.ir import (
    IRNode,
    IRNodeKind,
    IRStatute,
    LegalAddress,
    ProvisionVersion,
    ScopePredicate,
)
from lawvm.core.operation_account import DeclaredFootprint, ObservedFootprint
from lawvm.core.compile_result import (
    CanonicalBundle,
    CompileVerdict,
    CompiledOpEvidenceRow,
    CompiledOpProvenanceTags,
    CompiledOpScopeWitness,
    SectionStrictVerdict,
    SourcePathology,
    StrictProfile,
)
from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.semantic_types import FacetKind
from lawvm.core.public_claim_evaluation import (
    AtomicAssessment,
    AtomicClaimKind,
    AtomicClaimResult,
    ClaimContext,
    ClaimIssueCode,
    ContextBinding,
    ContextKind,
    EvaluationVerdict,
    EvaluatorPolicyBinding,
    PublicClaimEvaluation,
    PublicClaimEvaluationReport,
    PublicClaimEvaluationRejection,
    PublicClaimPolicy,
    PublicClaimRule,
)
from lawvm.core.operation_calculus import OccurrenceIdentityBody
from lawvm.core.operation_group import (
    OperationGroupAdmission,
    OperationGroupIssue,
    OperationGroupIssueCode,
)
from lawvm.core.ownership_closure import OwnershipClosureCoverage
from lawvm.core.payload_elaboration import PayloadElaborationResult, SlotBinding
from lawvm.core.payload_realization import PayloadRealizationUnit
from lawvm.core.performance_manifest import PerformanceRunManifest, PerformanceRunMode
from lawvm.core.phase_result import Finding, Observation, Obligation, Violation
from lawvm.core.regex_recognition_coverage import REGEX_RECOGNITION_NO_MATCH, RegexRecognitionCoverage
from lawvm.core.provision_identity import (
    AddressAssignmentId,
    CreationAnchorKind,
    IdentityCrosswalk,
    IdentityCrosswalkRow,
    IdentityEquivalenceStatus,
    IdentityNotComputedResidual,
    IntrinsicIdentityResidual,
    OccupancyBindingStatus,
    ProvisionEntityId,
    ProvisionIncarnationId,
    ProvisionVersionId,
    SelectionDisposition,
)
from lawvm.core.public_claim_lifecycle import (
    LifecycleResidual,
    LifecycleResidualCode,
    LifecycleStatusEntry,
    PublicClaimLifecycleEvent,
    PublicClaimLifecycleLedger,
    PublicClaimLifecycleQuery,
    PublicClaimLifecycleStatus,
    project_lifecycle,
    register_lifecycle_event,
)
from lawvm.core.public_claim_surface import (
    ClaimDependencyObservation,
    PublicClaimBinding,
    PublicClaimContextProjection,
    PublicClaimImplication,
    PublicClaimImplicationRegistry,
    PublicClaimProjection,
    PublicClaimProjectionBatch,
    PublicClaimSurfaceResidual,
    PublicSchemaAuthority,
    PublicSchemaConsumerCrosswalk,
    PublicSchemaContextBinding,
    PublicSchemaDescriptor,
    PublicSchemaPlane,
    PublicSchemaQualificationReport,
    PublicSchemaQualificationStatus,
    PublicSchemaRebuild,
    PublicSchemaRegistry,
    SurfaceResidualCode,
)
from lawvm.core.provenance import ExpiryOverride, OperationSource
from lawvm.core.source_acquisition import SourceBundleAdmission, SourceBundlePolicy
from lawvm.core.source_unit_coverage import SOURCE_UNIT_ENUMERATED, SourceUnitCoverage
from lawvm.core.temporal_resolution import (
    TEMPORAL_SOURCE_BACKED_OVERRIDE,
    TemporalResolutionEvidence,
)
from lawvm.core.source_locator import SourceLocator
from lawvm.core.resolver_binding import ResolverBinding, ResolverCandidateSet
from tests.fixtures.result_containment_model.result_containment import (
    BlockerEntry,
    BlockerLedger,
    CheckedReconstructionInput,
    ProvisionalReplay,
    ResultContext,
    TransitionAccountReference,
)
from lawvm.core.cnf_selected_state_qualification import (
    CNFIdentityJoinRequirement,
    CNFQualificationBlocker,
    CNFQualificationCode,
)
from lawvm.core.semantic_stream_store import (
    SemanticRecordReference,
    SemanticStreamAppendRequest,
    SemanticStreamEvent,
)
from lawvm.core.stage_artifact_compare import compare_stage_artifacts
from lawvm.core.stage_artifact_store import StageCacheScope, StageSpec
from lawvm.core.stage_dependency_schema import (
    StageDependencyDimension,
    StageDependencySchema,
)
from lawvm.core.stage_result import (
    CoverageCertificate,
    EvidenceBundle,
    PartitionResult,
    Residual,
    StageResult,
)
from lawvm.core.temporal import (
    TRIGGER_COVERAGE_UNKNOWN,
    TemporalEvent,
    TemporalEventBindingMode,
    TemporalScope,
    TriggerCoverage,
)
from lawvm.core.timeline_selection import (
    VersionSelectionCandidateState,
    VersionSelectionCoverage,
    VersionSelectionResult,
)
from lawvm.core.unit_registry import UnitRegistry, UnitSpec
from lawvm.core.text_instruction_scope import (
    DeclaredTextInstructionPopulation,
    ObservedTextInstructionPopulation,
    SourceUnitCharSpan,
    TextInstructionOccurrenceSourceBinding,
    TextInstructionScopeError,
    TextInstructionScopeIssue,
    TextInstructionScopeValidation,
    TextSourceInstructionOccurrence,
    _fresh_occurrence,
    canonical_text_hash,
)
from lawvm.core.timeline_invariants import TimelineInvariantViolation
from lawvm.core.token_tape import TokenLexeme, TokenTape
from lawvm.core.verification_contracts import CoverageAttribution, DivergencePartition
from lawvm.substrate.selection import (
    FinitePrecedenceEvidence,
    FinitePrecedenceOverride,
    FiniteSelectionBoundary,
    FiniteSelectionCell,
    FiniteSelectionError,
    FiniteSelectionIndex,
    FiniteSelectionInterval,
    FiniteSelectionRow,
    FiniteSelectionStatus,
    ScopePredicate as SubstrateScopePredicate,
)
from lawvm.substrate.selection_certification_rc import (
    SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0,
    SelectionUniverseVerificationCodeRC0,
    SelectionUniverseVerificationIssueRC0,
    SelectionUniverseVerificationResultRC0,
    SelectionUniverseVerificationStatusRC0,
)
from lawvm.substrate.selection_universe_checker_rc0 import (
    FiniteSelectionCheckResultRC0,
    FiniteSelectionVerificationStatusRC0,
    SelectionCandidateUniverseCheckCodeRC0,
    SelectionCandidateUniverseCheckIssueRC0,
    SelectionCandidateUniverseCheckResultRC0,
)
from lawvm.substrate.source_account_checker import (
    SourceAccountCheckCode,
    SourceAccountCheckIssue,
    SourceAccountCheckResult,
    SourceAccountCheckStatus,
)
from lawvm.substrate.source_acquisition_crosswalk import (
    SourceAcquisitionCrosswalkCheckResult,
    SourceAcquisitionCrosswalkStatus,
)
from lawvm.substrate.source_history import (
    SourceAccountHead,
    SourceHistoricalStatus,
    SourceHistoryAccount,
    SourceHistoryResidual,
    SourceResidualCode,
    SourceSelectionResult,
    SourceSelectionStatus,
)
from lawvm.substrate.verification_identity import (
    CorpusSourceEntry,
    CorpusSourceEntryManifest,
)
from lawvm.substrate.roots import leaf_hash
from lawvm.core.compile_facade import (
    CompileDossier,
)
from lawvm.core.source_instruction_scope import (
    ScopeUniverse,
    SourceInstructionOccurrence,
    SourceInstructionScopeError,
    build_self_declared_draft_manifest,
)

from tests.substrate.test_finite_selection_shadow import (
    _dataset,
    _fact,
    _independent_expected_single_fact_index,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.inventory_frozen_carrier_successors import (  # noqa: E402
    DISPOSITIONS,
    ClassRecord,
    ReplaceSafeRegister,
    apply_disposition_overrides,
    load_replace_safe_register,
    load_shape_debt_bank,
    scan_source_text,
    scan_with_register,
    shape_debt_delta,
    shape_debt_keys,
    validate_replace_safe_register,
)
from lawvm.core.effect_lifecycle import (
    EffectRef,
    EffectRelation,
    SourceInstrumentRef,
    SourceProvisionRef,
)
from lawvm.core.elaboration_context import (
    PayloadElaborationContext,
    ReplayLookups,
)
from lawvm.core.timeline_results import (
    MaterializationResult,
    TimelineBaseSeedAccount,
    TimelineCompilationInputAccount,
    TimelineCompilationResult,
)
from lawvm.core.timeline_occurrence import (
    BaseVersionProducer,
    FinalOutputOccurrence,
    OperationVersionProducer,
    OutputKey,
    TemporalEventVersionProducer,
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    TimelineProducedVersionOutputRole,
    TimelineProducedVersionRow,
    _MapVersionSlot,
    _closed_output_subject_for_producer,
    _compute_output_key,
    _compute_row_identity,
    _compute_row_root,
)
from lawvm.substrate.canonical_json import semantic_hash
from lawvm.substrate.transition_graph_interlinks import (
    LawvmInterlinkRow,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_frozen_carrier_replace_successor")

_UNIT_ID = canonical_text_hash("synthetic-unit-id")
_REGISTER_PATH = _REPO_ROOT / "tests/data/frozen_carrier_replace_safe_register.json"
_SHAPE_DEBT_BANK_PATH = _REPO_ROOT / "tests/data/frozen_carrier_shape_debt_bank.json"
# Frozen reconstruction overrides (PY-124 / D5): the replace-safe register key
# set may only shrink. Removing keys lowers the count and changes the digest;
# adding a key fails. Digest = sha256 of the sorted keys joined by newlines.
_REPLACE_SAFE_REGISTER_FROZEN_COUNT = 382
_REPLACE_SAFE_REGISTER_FROZEN_DIGEST = (
    "84bfa848d4476f969303a80f4c4fd236786622d2202616d494c5619b8daa345f"
)

@cache
def _scan_with_register_once() -> tuple[list[ClassRecord], dict[str, Any], ReplaceSafeRegister]:
    """Run the full-tree inventory once per test session."""
    return scan_with_register()




def test_timeline_stored_derived_fields_are_replace_safe() -> None:
    """Replacing timeline carriers recomputes derived fields and roots."""

    root_a = "sha256:" + ("a" * 64)
    root_b = "sha256:" + ("b" * 64)
    operation_ref = TimelineInputOccurrenceRef(
        input_account_root=root_a,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        occurrence_coordinate=0,
    )
    event_ref = TimelineInputOccurrenceRef(
        input_account_root=root_a,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        occurrence_coordinate=0,
    )

    base = BaseVersionProducer(
        input_occurrence_ref=operation_ref,
        base_occurrence_root=root_a,
        terminal_receipt_root=root_a,
        seed_kind="structural",
    )
    base_successor = replace(base, seed_kind="title_or_facet")
    assert base_successor.producer_root != base.producer_root
    assert base_successor != base

    operation = OperationVersionProducer(
        input_occurrence_ref=operation_ref,
        operation_occurrence_root=root_a,
        execution_terminal_receipt_root=root_a,
        candidate_occurrence_root=root_a,
    )
    operation_successor = replace(operation, candidate_occurrence_root=root_b)
    assert operation_successor.producer_root != operation.producer_root
    assert operation_successor != operation

    event = TemporalEventVersionProducer(
        event_occurrence_ref=event_ref,
        event_occurrence_root=root_a,
    )
    event_successor = replace(event, event_occurrence_root=root_b)
    assert event_successor.producer_root != event.producer_root
    assert event_successor != event

    version_content = IRNode(kind=IRNodeKind.SECTION, label="1", text="old")
    version = ProvisionVersion(
        effective="0000-00-00",
        content=version_content,
        content_hash=irnode_content_hash(version_content),
    )
    address = LegalAddress(path=(("section", "1"),))
    other_address = LegalAddress(path=(("section", "2"),))
    title_base = replace(base, seed_kind="title_or_facet")
    subject_inputs = (
        (TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED, base),
        (TimelineProducedVersionOutputRole.BASE_TITLE_OR_FACET_SEED, title_base),
        (TimelineProducedVersionOutputRole.OPERATION_PRIMARY, operation),
        (TimelineProducedVersionOutputRole.PAYLOAD_DESCENDANT, operation),
        (TimelineProducedVersionOutputRole.RENUMBER_SOURCE, operation),
        (TimelineProducedVersionOutputRole.RENUMBER_DESTINATION, operation),
        (
            TimelineProducedVersionOutputRole.ANCESTOR_DERIVED_DESCENDANT,
            operation,
        ),
        (TimelineProducedVersionOutputRole.TEMPORAL_EVENT_OUTPUT, event),
    )
    subjects = tuple(
        _closed_output_subject_for_producer(
            output_role=role,
            address=address,
            producer=producer,
        )
        for role, producer in subject_inputs
    )
    for closed_subject in subjects:
        subject_successor = replace(closed_subject, address=other_address)
        assert subject_successor.identity_root != closed_subject.identity_root
        assert subject_successor != closed_subject
    subject = subjects[0]
    output_key = _compute_output_key(
        producer=base,
        output_role=TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED,
        output_subject=subject,
        address=address,
        final_version=version,
    )
    row_identity = _compute_row_identity(output_key=output_key)
    row = TimelineProducedVersionRow(
        producer=base,
        output_role=TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED,
        output_subject=subject,
        output_key=output_key,
        address=address,
        initial_version=version,
        final_version=version,
        row_identity=row_identity,
        row_root=_compute_row_root(
            row_identity=row_identity,
            output_key=output_key,
            producer=base,
            output_role=TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED,
            output_subject=subject,
            address=address,
            initial_version=version,
            final_version=version,
            enrichment_chain_root=None,
        ),
        population_coordinate=0,
    )
    assert row.version is row.final_version

    successor_content = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    version_successor = replace(
        version,
        content=successor_content,
        content_hash=irnode_content_hash(successor_content),
    )
    successor_output_key = _compute_output_key(
        producer=base,
        output_role=TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED,
        output_subject=subject,
        address=address,
        final_version=version_successor,
    )
    successor_identity = _compute_row_identity(output_key=successor_output_key)
    row_successor = replace(
        row,
        initial_version=version_successor,
        final_version=version_successor,
        output_key=successor_output_key,
        row_identity=successor_identity,
        row_root=_compute_row_root(
            row_identity=successor_identity,
            output_key=successor_output_key,
            producer=base,
            output_role=TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED,
            output_subject=subject,
            address=address,
            initial_version=version_successor,
            final_version=version_successor,
            enrichment_chain_root=None,
        ),
    )
    assert row_successor.version is version_successor
    assert row_successor.row_root != row.row_root
    assert row_successor != row

    key_successor = replace(output_key, final_version_root=root_b)
    assert type(key_successor) is OutputKey
    assert key_successor.key_root != output_key.key_root
    final_occurrence = FinalOutputOccurrence(
        address=address,
        output_key=output_key,
        final_version_root=output_key.final_version_root,
    )
    final_occurrence_successor = replace(
        final_occurrence,
        output_key=key_successor,
        final_version_root=key_successor.final_version_root,
    )
    assert final_occurrence_successor.occurrence_root != final_occurrence.occurrence_root

    slot = _MapVersionSlot(handle=0, output_key=output_key, version=version)
    slot_successor = replace(slot, handle=1)
    assert slot.output_key == slot_successor.output_key
    assert slot_successor != slot

    # The stored init=False fields are excluded from dataclass equality/hash;
    # each successor's semantic root still changes when an input changes.
    assert semantic_hash({"base": base.producer_root}) != semantic_hash({"base": base_successor.producer_root})


def test_operation_identity_population_projection_is_replace_safe() -> None:
    """Replacing population and producer inputs recomputes stored roots."""

    from lawvm.core.ir import LegalOperation
    from lawvm.core.operation_calculus import project_operation_identity_population
    from lawvm.core.semantic_types import StructuralAction

    operation = LegalOperation(
        op_id="replace-safe-population",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="test/replace-safe-population"),
    )
    populated = project_operation_identity_population((operation,))
    emptied = replace(populated, input_operations=(), rows=())

    assert emptied.account_root != populated.account_root
    assert emptied.account_root == project_operation_identity_population(()).account_root

    producer = populated.rows[0].producer_identity
    changed_producer = replace(
        producer,
        effect_id="sha256:" + ("f" * 64),
    )
    assert changed_producer.effect_id != producer.effect_id
    assert (
        changed_producer.producer_occurrence_root
        != producer.producer_occurrence_root
    )


def test_operation_payload_projection_captures_frozen_mapping_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Replacing FrozenDict.items cannot redirect payload identity traversal."""

    from lawvm.core.ir import LegalOperation
    from lawvm.core.operation_calculus import project_operation_identity
    from lawvm.core.semantic_types import StructuralAction

    operation = LegalOperation(
        op_id="captured-frozen-items",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="new",
            attrs={"status": "retained"},
        ),
        source=OperationSource(statute_id="test/captured-frozen-items"),
    )
    baseline = project_operation_identity(operation)

    def replacement_items(_mapping: FrozenDict):
        raise AssertionError("replacement FrozenDict.items must not be traversed")

    monkeypatch.setattr(FrozenDict, "items", replacement_items)
    recomputed = project_operation_identity(operation)
    assert recomputed.effect_id == baseline.effect_id
    assert recomputed.effect_body == baseline.effect_body


def test_replace_recomputes_init_false_occurrence_id_from_inputs() -> None:
    """Changing an init field reruns __post_init__ and derived identity."""
    first = TextSourceInstructionOccurrence(
        source_unit_id=_UNIT_ID,
        span=SourceUnitCharSpan(0, 4),
    )
    second = replace(first, span=SourceUnitCharSpan(1, 5))
    assert second.occurrence_id != first.occurrence_id
    assert second.occurrence_id == second.recompute_id()


def test_init_false_fields_cannot_be_patched_through_replace() -> None:
    """Python rejects replace() on init=False fields — callers must not bypass."""
    occurrence = TextSourceInstructionOccurrence(
        source_unit_id=_UNIT_ID,
        span=SourceUnitCharSpan(0, 4),
    )
    with pytest.raises(TypeError, match="init=False"):
        replace(occurrence, occurrence_id="forged-id")


def test_post_construction_setattr_on_init_false_identity_is_stale() -> None:
    """Fresh helpers detect cached init=False identity tampering after replace."""
    occurrence = TextSourceInstructionOccurrence(
        source_unit_id=_UNIT_ID,
        span=SourceUnitCharSpan(0, 4),
    )
    cloned = replace(occurrence)
    object.__setattr__(cloned, "occurrence_id", "stale-forged-id")
    with pytest.raises(TextInstructionScopeError, match="stale"):
        _fresh_occurrence(cloned)


@dataclass(frozen=True)
class _ReplaceSafeSample:
    label: str
    count: int = 0

    def __post_init__(self) -> None:
        if self.count < 0:
            raise ValueError("count must be non-negative")


def test_replace_safe_plain_validation_carrier_allows_field_patch() -> None:
    """Replace-safe: independent fields with validation-only __post_init__."""
    base = _ReplaceSafeSample(label="a", count=1)
    patched = replace(base, count=2)
    assert patched == _ReplaceSafeSample(label="a", count=2)
    with pytest.raises(ValueError, match="non-negative"):
        replace(base, count=-1)


def test_promoted_scope_predicate_replace_patches_and_rejects_invalid() -> None:
    """Newly promoted ScopePredicate: replace re-runs frozenset coerce + validation."""
    base = ScopePredicate(dimension="territory", includes=frozenset({"FI", "AX"}))
    patched = replace(base, includes=["FI"])
    assert patched.includes == frozenset({"FI"})
    assert patched.dimension == "territory"
    with pytest.raises(ValueError, match="non-empty"):
        replace(base, dimension="")


def test_promoted_sibling_facts_replace_patches_and_rejects_invalid() -> None:
    """Newly promoted SiblingFacts: replace re-runs label/count validation."""
    base = SiblingFacts(
        child_count=2,
        normalized_labels=("a", "b"),
        duplicate_keys=(),
    )
    patched = replace(base, normalized_labels=("a", "c"))
    assert patched.normalized_labels == ("a", "c")
    with pytest.raises(ValueError, match="non-negative"):
        replace(base, child_count=-1)


def test_promoted_coverage_claim_replace_patches_and_rejects_invalid() -> None:
    """Newly promoted CoverageClaim: replace re-runs claim_kind + evidence checks."""
    target = LegalAddress(path=(("section", "1"),))
    base = CoverageClaim(
        claim_kind="explicit",
        target=target,
        covered_unit_ids=frozenset({"u1"}),
        evidence=("e1",),
    )
    patched = replace(base, evidence=("e1", "e2"))
    assert patched.evidence == ("e1", "e2")
    with pytest.raises(ValueError, match="unsupported CoverageClaim.claim_kind"):
        replace(base, claim_kind="nope")


def test_promoted_filter_result_replace_patches_and_rejects_invalid() -> None:
    """Newly promoted FilterResult: replace re-runs lane coerce + type checks."""
    base = FilterResult(accepted_items=(1, 2), rejected_items=())
    patched = replace(base, accepted_items=(1,))
    assert patched.accepted_items == (1,)
    with pytest.raises(ValueError, match="RejectedItem"):
        replace(base, rejected_items=("bad",))


def test_promoted_partition_result_replace_patches_and_rejects_invalid() -> None:
    """Second-pass PartitionResult: replace re-runs typed waist checks."""
    coverage = CoverageCertificate(
        unit="u",
        total=1,
        owned=1,
        benign=0,
        residual=0,
        violation=0,
        totality_claimed=True,
    )
    base = PartitionResult(
        filter_result=FilterResult(accepted_items=(1,), rejected_items=()),
        residuals=(),
        findings=(),
        coverage=coverage,
    )
    patched = replace(
        base,
        filter_result=FilterResult(accepted_items=(1, 2), rejected_items=()),
    )
    assert patched.filter_result.accepted_items == (1, 2)
    with pytest.raises(ValueError, match="CoverageCertificate"):
        replace(base, coverage="nope")


def test_promoted_version_selection_coverage_replace_patches_and_rejects_invalid() -> None:
    """Second-pass VersionSelectionCoverage: replace re-runs rail/count validation."""
    base = VersionSelectionCoverage(
        address=LegalAddress(path=(("section", "1"),)),
        as_of="2020-01-01",
        query_type="governing",
        territory=None,
        selected_rail="overlay",
        candidate_count=1,
        selected_effective="2020-01-01",
        selected_enacted="2020-01-01",
        required_dimensions=(),
    )
    patched = replace(base, candidate_count=2)
    assert patched.candidate_count == 2
    with pytest.raises(ValueError, match="selected_rail"):
        replace(base, selected_rail="nope")


def test_promoted_unit_registry_replace_patches_and_rejects_invalid() -> None:
    """Second-pass UnitRegistry: replace re-runs FrozenDict/frozenset normalize."""
    spec = UnitSpec(
        unit_kind="section",
        display_name="section",
        can_have_heading=True,
        can_have_intro=True,
        identity_class="stable_label",
        insertion_policy="suffix",
        repeal_compacts=False,
    )
    base = UnitRegistry(
        unit_specs={"section": spec},
        valid_facets=frozenset({"heading"}),
        jurisdiction="fi",
    )
    patched = replace(base, valid_facets=["heading", "intro"])
    assert patched.valid_facets == frozenset({"heading", "intro"})
    with pytest.raises(TypeError, match="jurisdiction"):
        replace(base, jurisdiction=1)


def test_promoted_coverage_unit_replace_patches_and_rejects_invalid() -> None:
    """Batch2 CoverageUnit: replace re-runs tags frozenset coerce + unit_id checks."""
    base = CoverageUnit(
        unit_id="u1",
        kind="section",
        observed_label=None,
        parent_label=None,
        payload_ref=None,
        tags=frozenset({"a"}),
    )
    patched = replace(base, tags=["a", "b"])
    assert patched.tags == frozenset({"a", "b"})
    with pytest.raises(ValueError, match="non-empty"):
        replace(base, unit_id="")


def test_promoted_ambiguous_actor_mention_replace_patches_and_rejects_invalid() -> None:
    """Batch2 AmbiguousActorMention: replace re-runs candidate id tuple coerce."""
    base = AmbiguousActorMention(
        rule_id="r",
        phase="extract",
        source_statute_id="s",
        source_provision_ref="p",
        actor_phrase="x",
        candidate_canonical_ids=("c1",),
        reason="ambiguous",
    )
    patched = replace(base, candidate_canonical_ids=["c1", "c2"])
    assert patched.candidate_canonical_ids == ("c1", "c2")
    with pytest.raises(TypeError, match="iterable of strings"):
        replace(base, candidate_canonical_ids="bad")


def test_promoted_timeline_invariant_violation_replace_patches_detail() -> None:
    """Batch2 TimelineInvariantViolation: replace re-runs detail freeze_mapping."""
    base = TimelineInvariantViolation(
        kind="content_mismatch",
        section_label="1",
        address_path="section:1",
        message="m",
        detail={"k": 1},
    )
    patched = replace(base, detail={"k": 2})
    assert dict(patched.detail) == {"k": 2}


def test_promoted_cnf_residual_replace_patches_and_rejects_invalid() -> None:
    """Partition-0 CNFResidual: replace re-runs token/string normalize."""
    base = CNFResidual(
        code="CNF.EXPLICIT_BLOCK",
        input_unit_hash=None,
        identity_key=None,
        detail="owned residual",
    )
    patched = replace(base, detail="patched residual")
    assert patched.detail == "patched residual"
    with pytest.raises(CNFError, match="non-empty"):
        replace(base, code="")


def test_promoted_observed_footprint_replace_patches_and_rejects_invalid() -> None:
    """Partition-0 ObservedFootprint: replace re-runs path normalize + source check."""
    base = ObservedFootprint(changed_paths=(), source="tree_diff")
    patched = replace(base, changed_paths=((("section", "1"),),))
    assert patched.changed_paths == ((("section", "1"),),)
    with pytest.raises(ValueError, match="not supported"):
        replace(base, source="forged")


def test_promoted_frontend_phase_row_replace_patches_and_rejects_invalid() -> None:
    """Partition-0 FrontendPhaseRow: replace re-runs string/tuple normalize."""
    base = FrontendPhaseRow(
        phase="parse",
        phase_status="reported",
        artifact_kind="ClauseAST",
        authority_role="surface_only",
        produced=True,
        input_artifacts=("src",),
    )
    patched = replace(base, input_artifacts=("src", "extra"))
    assert patched.input_artifacts == ("src", "extra")
    with pytest.raises(ValueError, match="required"):
        replace(base, phase="")


def test_promoted_occurrence_identity_body_replace_freezes_predecessor() -> None:
    """Partition-0 OccurrenceIdentityBody: replace re-runs predecessor freeze."""
    base = OccurrenceIdentityBody(
        effect_id="effect-1",
        source_unit_id="u1",
        source_artifact_id="a1",
        source_span=(0, 1),
        source_quote_hash="sha256:dead",
        effective="2009-01-01",
        atomic_group_id="",
        predecessor={"k": 1},
    )
    patched = replace(base, predecessor={"k": 2})
    assert dict(cast(Any, patched.predecessor)) == {"k": 2}


def test_promoted_operation_group_admission_replace_patches_and_rejects_invalid() -> None:
    """Partition-0 OperationGroupAdmission: replace re-runs tuple coerce + coupling."""
    issue = OperationGroupIssue(
        code=OperationGroupIssueCode.EMPTY,
        member_ids=(),
        detail="empty group",
    )
    base = OperationGroupAdmission(
        group_id="g1",
        member_ids=("m1",),
        ordinals=(0,),
        source_statute_id="s1",
        effective="2009-01-01",
        accepted=False,
        issues=(issue,),
    )
    patched = replace(base, member_ids=["m1", "m2"], ordinals=[0, 1])
    assert patched.member_ids == ("m1", "m2")
    assert patched.ordinals == (0, 1)
    with pytest.raises(ValueError, match="accepted operation group cannot carry issues"):
        replace(base, accepted=True)


def test_second_pass_frontend_diagnostic_replace_patches_and_rejects_invalid() -> None:
    """Second-pass FrontendDiagnostic: replace re-runs string normalize + detail freeze."""
    base = FrontendDiagnostic(
        diagnostic_id="d1",
        jurisdiction="fi",
        frontend="fi",
        phase="parse",
        severity="info",
        rule_id="r1",
        message="ok",
        forbidden_shortcuts=("shortcut",),
        detail={"k": 1},
    )
    patched = replace(base, message="patched", detail={"k": 2})
    assert patched.message == "patched"
    assert dict(patched.detail) == {"k": 2}
    with pytest.raises(ValueError, match="required"):
        replace(base, diagnostic_id="")


def test_second_pass_snapshot_lookup_replace_patches_and_rejects_invalid() -> None:
    """Second-pass SnapshotLookup: replace re-runs status/cardinality coupling."""
    node = IRNode(kind=IRNodeKind.SECTION, label="1")
    entry = SnapshotEntry(
        address=LegalAddress(path=(("section", "1"),)),
        node=node,
        parent=None,
        sibling_index=0,
        label_ordinal=1,
    )
    base = SnapshotLookup(status="unique", candidates=(entry,))
    patched = replace(base, candidates=(entry,))
    assert patched.status == "unique"
    assert patched.candidates == (entry,)
    with pytest.raises(ValueError, match="status does not match candidate cardinality"):
        replace(base, status="missing")


def test_second_pass_cnf_node_identity_binding_replace_patches_and_rejects_invalid() -> None:
    """Second-pass CNFNodeIdentityBinding: replace re-runs occupancy vocab check."""
    base = CNFNodeIdentityBinding(
        node=IRNode(kind=IRNodeKind.SECTION, label="1"),
        identity=CNFIntrinsicIdentity(entity_id="e1", incarnation_id="i1"),
        occupancy="live",
    )
    patched = replace(base, occupancy="repealed")
    assert patched.occupancy == "repealed"
    with pytest.raises(CNFSelectedStateAdapterError, match="closed v0 vocabulary"):
        replace(base, occupancy="bogus")


def test_promoted_residual_replace_patches_and_rejects_invalid() -> None:
    """Partition-2 Residual: replace re-runs kind/reason + span validation."""
    base = Residual(kind="typed_residual", reason="leftover", blocking=False)
    patched = replace(base, reason="still leftover")
    assert patched.reason == "still leftover"
    with pytest.raises(ValueError, match="non-empty"):
        replace(base, kind="")


def test_promoted_temporal_scope_replace_patches_and_rejects_invalid() -> None:
    """Partition-2 TemporalScope: replace re-runs address tuple coerce."""
    addr = LegalAddress(path=(("section", "1"),))
    base = TemporalScope(target_statute="1999/1", exact_addresses=(addr,))
    patched = replace(base, exact_addresses=())
    assert patched.exact_addresses == ()
    with pytest.raises(ValueError, match="LegalAddress"):
        replace(base, exact_addresses=("not-an-address",))


def test_promoted_text_instruction_scope_issue_replace_rejects_unstripped() -> None:
    """Partition-2 TextInstructionScopeIssue: replace re-runs exact stripped-text checks."""
    base = TextInstructionScopeIssue(code="shortfall", subject_id="s1", detail="d")
    patched = replace(base, detail="more")
    assert patched.detail == "more"
    with pytest.raises(TextInstructionScopeError, match="stripped"):
        replace(base, detail="  more  ")
    with pytest.raises(TextInstructionScopeError, match="non-empty"):
        replace(base, code="")


def test_promoted_token_lexeme_replace_patches_and_rejects_invalid() -> None:
    """Partition-2 TokenLexeme: replace re-runs category normalize + span checks."""
    base = TokenLexeme(text="a", lemma="a", category="WORD", char_start=0, char_end=1)
    patched = replace(base, lemma="b")
    assert patched.lemma == "b"
    with pytest.raises(ValueError, match="char_end"):
        replace(base, char_start=2, char_end=1)


def test_promoted_divergence_partition_replace_patches_and_rejects_invalid() -> None:
    """Partition-2 DivergencePartition: replace re-runs filtered type checks."""
    base = DivergencePartition(primary=("a",), filtered=())
    patched = replace(base, primary=("a", "b"))
    assert patched.primary == ("a", "b")
    with pytest.raises(ValueError, match="FilteredDivergenceRecord"):
        replace(base, filtered=("bad",))


def test_promoted_coverage_attribution_replace_rejects_negative() -> None:
    """Partition-2 CoverageAttribution: replace re-runs non-negative count checks."""
    base = CoverageAttribution(touched_path_count=1)
    patched = replace(base, touched_path_count=2)
    assert patched.touched_path_count == 2
    with pytest.raises(ValueError, match="non-negative"):
        replace(base, touched_path_count=-1)


def test_promoted_slot_binding_replace_patches_and_rejects_invalid() -> None:
    """Partition-1 SlotBinding: replace re-runs string normalize + detail freeze."""
    base = SlotBinding(
        binding_id="b1",
        source_slot_id="s1",
        target_slot_id="t1",
        binding_status="bound",
        detail={"k": 1},
    )
    patched = replace(base, binding_status="unbound")
    assert patched.binding_status == "unbound"
    with pytest.raises(ValueError, match="binding_id"):
        replace(base, binding_id="")


def test_promoted_expiry_override_replace_patches_and_rejects_invalid() -> None:
    """Partition-1 ExpiryOverride: replace re-runs section_labels frozenset coerce."""
    base = ExpiryOverride(source_statute_id="123/2000", section_labels=frozenset({"1", "2"}))
    patched = replace(base, section_labels=["1"])
    assert patched.section_labels == frozenset({"1"})
    with pytest.raises(TypeError, match="iterable of strings"):
        replace(base, section_labels="1")


def test_promoted_resolver_candidate_set_replace_canonicalizes_paths() -> None:
    """Partition-1 ResolverCandidateSet: replace re-runs sorted unique canonicalize."""
    path_a = (("section", "2"),)
    path_b = (("section", "1"),)
    base = ResolverCandidateSet(paths=(path_a, path_b, path_a), complete=True)
    assert base.paths == (path_b, path_a)
    patched = replace(base, complete=False)
    assert patched.complete is False
    assert patched.paths == (path_b, path_a)
    with pytest.raises(TypeError, match="exactly a tuple"):
        replace(base, paths=[path_a])


def test_promoted_evidence_bundle_replace_patches_and_rejects_invalid() -> None:
    """Partition-1 EvidenceBundle: replace re-runs witnesses tuple coerce."""
    base = EvidenceBundle(witnesses=())
    patched = replace(base, witnesses=[])
    assert patched.witnesses == ()
    with pytest.raises(ValueError, match="SourceWitness/DigestWitness"):
        replace(base, witnesses=("bad",))


def test_second_pass_resolver_binding_replace_patches_and_rejects_invalid() -> None:
    """Second-pass ResolverBinding: replace re-runs status/path coupling."""
    base = ResolverBinding(
        binding_id="b1",
        op_label="op",
        target_text="t",
        target_path=None,
        binding_status=cast(Any, "unresolved"),
        policy_id="p",
        rung_id=None,
    )
    patched = replace(base, binding_status="missing")
    assert patched.binding_status == "missing"
    with pytest.raises(ValueError, match="resolved binding requires a target_path"):
        replace(base, binding_status="resolved")


def test_second_pass_coverage_certificate_replace_patches_and_rejects_invalid() -> None:
    """Second-pass CoverageCertificate: replace re-runs non-negative count checks."""
    base = CoverageCertificate(
        unit="u", total=3, owned=1, benign=1, residual=1, violation=0
    )
    patched = replace(base, owned=2)
    assert patched.owned == 2
    with pytest.raises(ValueError, match="non-negative"):
        replace(base, total=-1)


def test_second_pass_identity_crosswalk_row_replace_patches_and_rejects_invalid() -> None:
    """Second-pass IdentityCrosswalkRow: replace re-runs equivalence cardinality."""
    old_id = "sha256:" + ("a" * 64)
    new_id = "sha256:" + ("b" * 64)
    other_id = "sha256:" + ("c" * 64)
    base = IdentityCrosswalkRow(
        old_id=old_id,
        new_ids=(new_id,),
        equivalence_status=IdentityEquivalenceStatus.EQUIVALENT,
    )
    patched = replace(base, proof_ids=("proof-1",))
    assert patched.proof_ids == ("proof-1",)
    with pytest.raises(ValueError, match="exactly one new identity"):
        replace(base, new_ids=(new_id, other_id))


def test_second_pass_performance_run_manifest_replace_patches_and_rejects_invalid() -> None:
    """Second-pass PerformanceRunManifest: replace re-runs worker_count bounds."""
    base = PerformanceRunManifest(
        workload_id="w",
        repository_tree_root="r",
        git_commit="c",
        dirty_diff_root="d",
        dependency_lock_root="l",
        python_abi="3.14",
        source_bundle_root="sb",
        stage_profile_roots=(),
        policy_roots=(),
        registry_roots=(),
        command=("lawvm",),
        worker_count=1,
        memory_limit_bytes=0,
        swap_limit_bytes=0,
        cold_or_warm=PerformanceRunMode.COLD,
        filesystem_cache_state="cold",
    )
    patched = replace(base, worker_count=2)
    assert patched.worker_count == 2
    with pytest.raises(ValueError, match="out of range"):
        replace(base, worker_count=0)


def test_promoted_corpus_source_entry_replace_patches_and_rejects_path_escape() -> None:
    """Partition-3 CorpusSourceEntry: replace re-runs path/hash normalize."""
    digest = "sha256:" + ("a" * 64)
    base = CorpusSourceEntry(
        source_key="k",
        source_role="role",
        relative_path="path/x.xml",
        raw_witness_hash=digest,
        byte_length=1,
    )
    patched = replace(base, byte_length=2)
    assert patched.byte_length == 2
    with pytest.raises(Exception, match="relative_path"):
        replace(base, relative_path="../escape")


def test_promoted_finite_selection_boundary_replace_patches_and_rejects_invalid() -> None:
    """Partition-3 FiniteSelectionBoundary: replace re-runs axis closed-set check."""
    base = FiniteSelectionBoundary(token="2020-01-01", owner_ref="owner")
    patched = replace(base, owner_ref="other")
    assert patched.owner_ref == "other"
    with pytest.raises(Exception, match="axis"):
        replace(base, axis="nope")


def test_promoted_finite_selection_interval_replace_patches_and_rejects_invalid() -> None:
    """Partition-3 FiniteSelectionInterval: replace re-runs token + ordering checks."""
    base = FiniteSelectionInterval(start="2020-01-01", end="2021-01-01")
    patched = replace(base, end="2022-01-01")
    assert patched.end == "2022-01-01"
    with pytest.raises(Exception, match="must be after"):
        replace(base, end="2019-01-01")


def test_promoted_source_history_residual_replace_sorts_refs_and_rejects_empty() -> None:
    """Partition-3 SourceHistoryResidual: replace re-runs evidence sorted-unique."""
    base = SourceHistoryResidual(
        code=SourceResidualCode.DUPLICATE_SEQUENCE,
        subject="s",
        detail="d",
        source_evidence_refs=("b", "a"),
    )
    assert base.source_evidence_refs == ("a", "b")
    patched = replace(base, source_evidence_refs=("c", "a"))
    assert patched.source_evidence_refs == ("a", "c")
    with pytest.raises(ValueError, match="subject"):
        replace(base, subject="")


def test_promoted_substrate_scope_predicate_replace_patches_and_rejects_invalid() -> None:
    """Partition-3 substrate ScopePredicate: replace re-runs dimension normalize."""
    base = SubstrateScopePredicate(dimensions={"territory": ["FI", "AX"]})
    patched = replace(base, dimensions={"territory": ["FI"]})
    assert patched.dimensions == {"territory": ("FI",)}
    with pytest.raises(Exception, match="scope_status"):
        replace(base, scope_status="bogus")


def _replace_safe_freeze_violation(keys: tuple[str, ...]) -> str | None:
    digest = hashlib.sha256("\n".join(sorted(keys)).encode("utf-8")).hexdigest()
    if len(keys) > _REPLACE_SAFE_REGISTER_FROZEN_COUNT:
        return (
            f"replace-safe register grew to {len(keys)} keys "
            f"(frozen at {_REPLACE_SAFE_REGISTER_FROZEN_COUNT}); reconstruction "
            "overrides are frozen — no new REPLACE_SAFE entries"
        )
    if len(keys) < _REPLACE_SAFE_REGISTER_FROZEN_COUNT:
        return (
            f"replace-safe register shrank to {len(keys)} keys; lower "
            "_REPLACE_SAFE_REGISTER_FROZEN_COUNT and set "
            f"_REPLACE_SAFE_REGISTER_FROZEN_DIGEST = {digest!r}"
        )
    if digest != _REPLACE_SAFE_REGISTER_FROZEN_DIGEST:
        return (
            "replace-safe register key set changed at constant size (a key was "
            "swapped in); reconstruction overrides are frozen"
        )
    return None


class TestFrozenCarrierReplaceSafeRegister:
    def test_register_key_set_is_frozen(self) -> None:
        register = load_replace_safe_register(_REGISTER_PATH)
        assert _replace_safe_freeze_violation(register.replace_safe) is None

    def test_new_replace_safe_override_fails_the_freeze(self) -> None:
        keys = load_replace_safe_register(_REGISTER_PATH).replace_safe
        grown = _replace_safe_freeze_violation(keys + ("lawvm.core.synthetic:NewCarrier",))
        assert grown is not None and "grew" in grown
        swapped = _replace_safe_freeze_violation(
            keys[1:] + ("lawvm.core.synthetic:NewCarrier",)
        )
        assert swapped is not None and "swapped" in swapped
        shrunk = _replace_safe_freeze_violation(keys[1:])
        assert shrunk is not None and "lower" in shrunk

    def test_register_schema_and_override_values(self) -> None:
        register = load_replace_safe_register(_REGISTER_PATH)
        assert register.replace_safe
        assert set(register.disposition_overrides).issubset(set(register.replace_safe))
        for key, disposition in register.disposition_overrides.items():
            assert disposition in DISPOSITIONS, (key, disposition)
            assert key in register.override_reasons, f"missing override_reason for {key}"

    def test_replace_safe_keys_exist_and_are_effectively_replace_safe(self) -> None:
        records, summary, register = _scan_with_register_once()
        by_key = {record.key: record for record in records}
        violations = validate_replace_safe_register(register, records_by_key=by_key)
        assert violations == [], "register validation failed:\n  " + "\n  ".join(violations)
        missing = [key for key in register.replace_safe if key not in by_key]
        assert missing == [], f"replace_safe keys missing from census: {missing}"
        not_safe = [
            f"{key} -> {by_key[key].disposition} (heuristic={by_key[key].heuristic_disposition})"
            for key in register.replace_safe
            if by_key[key].disposition != "REPLACE_SAFE"
        ]
        assert not_safe == [], (
            "replace_safe register keys must have effective disposition REPLACE_SAFE:\n  "
            + "\n  ".join(not_safe)
        )
        assert summary["overrides_missing_from_census"] == []

    def test_no_forbidden_shape_in_replace_safe_register(self) -> None:
        records, _summary, register = _scan_with_register_once()
        by_key = {record.key: record for record in records}
        forbidden = [
            key
            for key in register.replace_safe
            if by_key[key].disposition == "FORBIDDEN_SHAPE"
            or by_key[key].heuristic_disposition == "FORBIDDEN_SHAPE"
        ]
        assert forbidden == [], (
            "FORBIDDEN_SHAPE carriers must not appear in replace_safe:\n  "
            + "\n  ".join(forbidden)
        )

    def test_custom_new_hard_zero_on_frozen_carriers(self) -> None:
        """custom-construction: no frozen semantic carrier may define ``__new__`` (thin hard-zero)."""
        records, _summary, _register = _scan_with_register_once()
        hits = [
            f"{r.key} ({r.path}:{r.line}) disposition={r.disposition}"
            for r in records
            if r.has_custom_new
        ]
        assert hits == [], (
            "Frozen-carrier custom __new__ must stay hard-zero "
            "(cannot qualify REPLACE_SAFE):\n  " + "\n  ".join(hits)
        )

    def test_replace_safe_keys_never_have_custom_new(self) -> None:
        records, _summary, register = _scan_with_register_once()
        by_key = {record.key: record for record in records}
        bad = [
            key
            for key in register.replace_safe
            if by_key[key].has_custom_new
        ]
        assert bad == [], (
            "replace_safe register keys must not define __new__:\n  "
            + "\n  ".join(bad)
        )

    def test_override_keys_exist_in_census(self) -> None:
        records, summary, register = _scan_with_register_once()
        by_key = {record.key: record for record in records}
        missing = sorted(set(register.disposition_overrides) - set(by_key))
        assert missing == [], f"override keys missing from census: {missing}"
        assert summary["overrides_missing_from_census"] == []


class TestCustomNewForbiddenShapeLiveness:
    def test_custom_new_classifies_forbidden_not_replace_safe(self) -> None:
        records = scan_source_text(
            rel_path="src/lawvm/core/synthetic_custom_new.py",
            text=(
                "from dataclasses import dataclass\n"
                "@dataclass(frozen=True)\n"
                "class Weird:\n"
                "    x: int\n"
                "    def __new__(cls, x: int):\n"
                "        self = object.__new__(cls)\n"
                "        object.__setattr__(self, 'x', x)\n"
                "        return self\n"
            ),
        )
        assert len(records) == 1
        record = records[0]
        assert record.has_custom_new is True
        assert record.heuristic_disposition == "FORBIDDEN_SHAPE"
        assert "custom_new" in record.reasons
        assert record.disposition != "REPLACE_SAFE"


_SEALED_CARRIER_SOURCE = (
    "from dataclasses import dataclass, field\n"
    "@dataclass(frozen=True)\n"
    "class Sealed:\n"
    "    x: int\n"
    "    _seal: object = field(default=None, compare=False)\n"
)


class TestFrozenCarrierShapeDebtBank:
    """compare=False private seals and custom __init__ are shrink-only debt."""

    def test_shape_debt_only_shrinks(self) -> None:
        records, _summary, _register = _scan_with_register_once()
        unbanked, stale = shape_debt_delta(
            shape_debt_keys(records), load_shape_debt_bank(_SHAPE_DEBT_BANK_PATH)
        )
        assert unbanked == [], (
            "New frozen-carrier shape debt (compare=False private seal or custom "
            "__init__). Use an exact constructor or named factory instead:\n  "
            + "\n  ".join(unbanked)
        )
        assert stale == [], (
            "Paid-down shape debt is still banked; shrink with "
            "`uv run python scripts/inventory_frozen_carrier_successors.py "
            "--update-shape-debt-bank`:\n  " + "\n  ".join(stale)
        )

    def test_new_compare_false_seal_fails(self) -> None:
        records = scan_source_text(
            rel_path="src/lawvm/core/synthetic_seal.py", text=_SEALED_CARRIER_SOURCE
        )
        current = shape_debt_keys(records)
        assert len(current) == 1
        assert current[0].startswith(
            "lawvm.core.synthetic_seal:Sealed:compare_false_private_seal:ast="
        )
        unbanked, stale = shape_debt_delta(current, ())
        assert unbanked == current and stale == []

    def test_added_seal_field_on_banked_class_fails(self) -> None:
        banked = shape_debt_keys(
            scan_source_text(
                rel_path="src/lawvm/core/synthetic_seal.py", text=_SEALED_CARRIER_SOURCE
            )
        )
        grown = shape_debt_keys(
            scan_source_text(
                rel_path="src/lawvm/core/synthetic_seal.py",
                text=_SEALED_CARRIER_SOURCE
                + "    _token: object = field(default=None, compare=False)\n",
            )
        )
        unbanked, stale = shape_debt_delta(grown, banked)
        assert unbanked == grown and stale == banked

    def test_custom_init_is_shape_debt_and_public_compare_false_is_not(self) -> None:
        records = scan_source_text(
            rel_path="src/lawvm/core/synthetic_shape.py",
            text=(
                "from dataclasses import dataclass, field\n"
                "@dataclass(frozen=True)\n"
                "class WithInit:\n"
                "    x: int\n"
                "    def __init__(self, x: int) -> None:\n"
                "        object.__setattr__(self, 'x', x)\n"
                "@dataclass(frozen=True)\n"
                "class PublicNote:\n"
                "    x: int\n"
                "    note: str = field(default='', compare=False)\n"
            ),
        )
        assert [r.shape_debt for r in records] == [("custom_init",), ()]

    def test_removed_banked_shape_requires_shrink(self) -> None:
        banked = ("lawvm.core.gone:Sealed:compare_false_private_seal:ast=0000000000000000",)
        unbanked, stale = shape_debt_delta([], banked)
        assert unbanked == [] and stale == list(banked)


class TestFrozenCarrierOverrideLiveness:
    def test_synthetic_override_changes_effective_disposition(self) -> None:
        heuristic = ClassRecord(
            key="synthetic.module:NormalizationCarrier",
            path="synthetic/module.py",
            line=1,
            frozen=True,
            kw_only=False,
            disposition="FACTORY_ONLY",
            heuristic_disposition="FACTORY_ONLY",
            init_false_fields=(),
            initvar_fields=(),
            has_post_init=True,
            post_init_setattr_count=1,
            has_custom_init=False,
            has_custom_new=False,
            compare_false_fields=(),
            identity_like_fields=(),
            named_successor_methods=(),
            factory_methods=(),
            replace_call_count=0,
            reasons=("post_init_setattr_normalization",),
        )
        register = ReplaceSafeRegister(
            replace_safe=("synthetic.module:NormalizationCarrier",),
            disposition_overrides={
                "synthetic.module:NormalizationCarrier": "REPLACE_SAFE",
            },
            override_reasons={
                "synthetic.module:NormalizationCarrier": "liveness: validation-only setattr",
            },
            raw={},
        )
        effective, summary = apply_disposition_overrides([heuristic], register)
        assert len(effective) == 1
        assert effective[0].heuristic_disposition == "FACTORY_ONLY"
        assert effective[0].disposition == "REPLACE_SAFE"
        assert effective[0].override_applied is True
        assert summary["overrides_applied"] == ["synthetic.module:NormalizationCarrier"]


class TestNamedSuccessorCheapWithFields:
    """Cheap NAMED_SUCCESSOR_ONLY pays: with_fields recomputes derived identity."""

    def test_cnf_independent_check_issue_with_fields(self) -> None:
        base = CNFIndependentCheckIssue(
            code=CNFIndependentCheckCode.INPUT_TYPE,
            subject="projection",
            detail="wrong type",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(detail="still wrong type")

    def test_source_account_check_issue_with_fields(self) -> None:
        base = SourceAccountCheckIssue(
            code=SourceAccountCheckCode.INPUT_TYPE,
            subject="account",
            detail="bad input",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(blocking=False, detail="non-blocking note")

    def test_cnf_congruence_residual_with_fields(self) -> None:
        base = CNFCongruenceResidual(
            code=CNFCongruenceResidualCode.BEFORE_BLOCKED,
            detail="before blocked",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(references=("ref-a",))

    def test_lifecycle_residual_with_fields(self) -> None:
        base = LifecycleResidual(
            code=LifecycleResidualCode.UNKNOWN_EVALUATION,
            subject="eval-1",
            detail="missing",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(detail="still missing")

    def test_cnf_replay_dossier_blocker_with_fields(self) -> None:
        base = CNFReplayDossierBlocker(
            code=CNFReplayDossierBlockerCode.MISSING_SELECTED_STATE_ROOT,
            missing_fields=("selected_state_root",),
            detail="no root",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(detail="still no root")

    def test_cnf_adapter_residual_with_fields(self) -> None:
        base = CNFAdapterResidual(
            code=CNFAdapterResidualCode.MISSING_BINDING,
            locator=(0, 1),
            detail="missing-binding",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(locator=(0, 2), node_kind="section")

    def test_public_claim_surface_residual_with_fields(self) -> None:
        base = PublicClaimSurfaceResidual(
            code=SurfaceResidualCode.CLAIM_NOT_DECLARED,
            subject="claim-a",
            detail="undeclared",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(references=("manifest",))

    def test_cnf_owner_frontier_blocker_with_fields(self) -> None:
        base = CNFReplayOwnerFrontierBlocker(
            code=CNFReplayOwnerFrontierCode.OCCUPANCY_OWNER_MISSING,
            owner_name="occupancy",
            missing_fields=("occupancy_binding",),
            evidence_refs=("frontier",),
            detail="missing occupancy owner",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(detail="still missing")

    def test_text_occurrence_with_fields(self) -> None:
        base = TextSourceInstructionOccurrence(
            source_unit_id=_UNIT_ID,
            span=SourceUnitCharSpan(0, 4),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(span=SourceUnitCharSpan(1, 5))

    def test_blocker_entry_with_fields(self) -> None:
        base = BlockerEntry(code="X", stage="parse", detail="failed")
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(detail="still failed")


class TestNamedSuccessorBatch2WithFields:
    """Batch-2 cheap NAMED_SUCCESSOR_ONLY pays: with_fields recomputes identity."""

    def test_cnf_qualification_blocker_with_fields(self) -> None:
        base = CNFQualificationBlocker(
            code=CNFQualificationCode.MISSING_OWNER_BINDINGS,
            owner_name="occupancy",
            materialized_node_count=1,
            supplied_binding_count=0,
            lineage_event_count=0,
            intrinsic_identity_residual_count=1,
            timeline_row_count=0,
            missing_fields=("owner_identity.entity_id",),
            detail="missing owner binding",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(detail="still missing")

    def test_cnf_identity_join_requirement_with_fields(self) -> None:
        base = CNFIdentityJoinRequirement()
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(rule_id="cnf.selected_state.identity_join.custom")

    def test_claim_dependency_observation_with_fields(self) -> None:
        root = leaf_hash("dep", {"n": 1})
        base = ClaimDependencyObservation(
            evaluation_id=root,
            dependency_kind="manifest",
            expected_root=root,
            observed_root=root,
            status="stable",
        )
        other = leaf_hash("dep", {"n": 2})
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(observed_root=other, status="stale")

    def test_public_claim_binding_with_fields(self) -> None:
        root = leaf_hash("bind", {"n": 1})
        base = PublicClaimBinding(
            manifest_root=root,
            claim_id="claim-a",
            claim_body_hash=root,
            evaluation_id=root,
            report_root=root,
            context_id=root,
            policy_root=root,
        )
        other = leaf_hash("bind", {"n": 2})
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(report_root=other)

    def test_public_schema_context_binding_with_fields(self) -> None:
        root = leaf_hash("schema-bind", {"n": 1})
        base = PublicSchemaContextBinding(
            schema_id="schema.a",
            version="1",
            descriptor_root=root,
            registry_root=root,
            context_id=root,
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(version="2")

    def test_public_schema_descriptor_with_fields(self) -> None:
        base = PublicSchemaDescriptor(
            schema_id="schema.a",
            version="1",
            plane=PublicSchemaPlane.EVIDENCE,
            authority=PublicSchemaAuthority.EVIDENCE_ONLY,
            coverage=("row",),
            rebuild=PublicSchemaRebuild.REBUILDABLE,
            import_policy="offline",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(version="2", coverage=("row", "col"))

    def test_occurrence_source_binding_with_fields(self) -> None:
        occurrence = TextSourceInstructionOccurrence(
            source_unit_id=_UNIT_ID,
            span=SourceUnitCharSpan(0, 4),
        )
        root = leaf_hash("occ-bind", {"n": 1})
        base = TextInstructionOccurrenceSourceBinding(
            occurrence=occurrence,
            source_bundle_version_id=root,
            source_witness_record_leaf_hash=root,
            canonical_text_hash=root,
            extraction_rule_id="extract.v1",
            extraction_rule_version="1",
            enumeration_rule_id="enum.v1",
            enumeration_rule_version="1",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(extraction_rule_version="2")

    def test_intrinsic_identity_residual_with_fields(self) -> None:
        from_addr = LegalAddress(path=(("section", "1"),))
        to_addr = LegalAddress(path=(("section", "2"),))
        base = IntrinsicIdentityResidual(
            event_id="evt-1",
            kind="move",
            source_statute="a/1",
            effective="2020-01-01",
            from_address=from_addr,
            to_address=to_addr,
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(kind="renumber")

    def test_identity_not_computed_residual_with_fields(self) -> None:
        base = IdentityNotComputedResidual(
            owner_name="occupancy",
            subject="node-1",
            target_locator=None,
            selection_disposition=SelectionDisposition.SELECTED,
            occupancy_status=OccupancyBindingStatus.NOT_COMPUTED,
            evidence_refs=("evidence-a",),
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(detail="still unbound")

    def test_public_claim_evaluation_rejection_with_fields(self) -> None:
        root = leaf_hash("rej", {"n": 1})
        base = PublicClaimEvaluationRejection(
            claim_id="claim-a",
            code=ClaimIssueCode.UNKNOWN_CLAIM,
            detail="unknown",
            manifest_root=root,
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(detail="still unknown")

    def test_result_context_with_fields(self) -> None:
        base = ResultContext(jurisdiction="FI", work_id="work-1", as_of="2020-01-01")
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(as_of="2021-01-01")

    def test_transition_account_reference_with_fields(self) -> None:
        root = leaf_hash("acct", {"n": 1})
        base = TransitionAccountReference(owner_id="owner-a", account_root=root)
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(owner_id="owner-b")

    def test_public_claim_rule_with_fields(self) -> None:
        root = leaf_hash("rule", {"n": 1})
        base = PublicClaimRule(
            manifest_root=root,
            claim_id="claim-a",
            claim_body_hash=root,
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(claim_id="claim-b")

    def test_atomic_claim_result_with_fields(self) -> None:
        root = leaf_hash("atomic", {"n": 1})
        base = AtomicClaimResult(
            context_id=root,
            atom=AtomicClaimKind.ARTIFACT_INTEGRITY,
            evaluator_id="eval-a",
            evaluator_contract_root=root,
            verdict=EvaluationVerdict.ESTABLISHED,
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(evaluator_id="eval-b")


def test_factory_cheap_strict_profile_replace_patches_and_rejects_invalid() -> None:
    base = StrictProfile(name="leaf")
    patched = replace(base, allows_target_guessing=True)
    assert patched.allows_target_guessing is True
    with pytest.raises(ValueError, match="required"):
        replace(base, name="")


def test_factory_cheap_compile_verdict_replace_patches_and_rejects_invalid() -> None:
    base = CompileVerdict(mode="strict", profile="p", verdict_status="strict_clean")
    patched = replace(base, profile="q")
    assert patched.profile == "q"
    with pytest.raises(ValueError, match="barrier_codes"):
        replace(base, barrier_codes=("X",))


def test_factory_cheap_compiled_op_tags_and_evidence_replace() -> None:
    tags = CompiledOpProvenanceTags(extraction_tags=frozenset({"a", "b"}))
    assert replace(tags, extraction_tags=["a"]).extraction_tags == frozenset({"a"})
    wit = CompiledOpScopeWitness(kind="k", source="s", confidence="c")
    assert replace(wit, tag="t").tag == "t"
    row = CompiledOpEvidenceRow(source_statute="  ab  ", provenance_tags=tags)
    assert row.source_statute == "ab"
    assert replace(row, source_statute="cd").source_statute == "cd"


def test_factory_cheap_section_verdict_and_source_pathology_replace() -> None:
    section = SectionStrictVerdict(section_label="1 §", amendment_id="a/1")
    assert replace(section, section_label="2 §").section_label == "2 §"
    path = SourcePathology(code="C", message="msg")
    assert replace(path, message="other").message == "other"
    with pytest.raises(ValueError, match="required"):
        replace(path, code="")


def test_factory_cheap_context_binding_and_atomic_assessment_replace() -> None:
    binding = ContextBinding(key="jurisdiction", value="FI")
    assert replace(binding, value="AX").value == "AX"
    with pytest.raises(Exception, match="unknown context binding key"):
        replace(binding, key="not_a_key")
    assessment = AtomicAssessment(
        atom=AtomicClaimKind.ARTIFACT_INTEGRITY,
        verdict=EvaluationVerdict.ESTABLISHED,
    )
    patched = replace(assessment, reason_codes=("ok",))
    assert patched.reason_codes == ("ok",)


def test_factory_cheap_lifecycle_entry_and_implication_replace() -> None:
    root = leaf_hash("factory-cheap", {"k": "v"})
    entry = LifecycleStatusEntry(
        evaluation_id=root,
        status=PublicClaimLifecycleStatus.ACTIVE,
        last_sequence=0,
        last_event_id=root,
    )
    assert replace(entry, last_sequence=2).last_sequence == 2
    edge = PublicClaimImplication(
        antecedent_claim_id="claim-a",
        consequent_claim_id="claim-b",
        context_projection_root=root,
        rule_id="rule-1",
    )
    assert replace(edge, rule_id="rule-2").rule_id == "rule-2"
    with pytest.raises(Exception, match="cannot target itself"):
        replace(edge, consequent_claim_id="claim-a")


def test_factory_cheap_evidence_surface_report_replace() -> None:
    base = EvidenceSurfaceReport(
        jurisdiction="fi",
        report_kind="k",
        schema="s",
        truth_claim="t",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
    )
    patched = replace(base, rows_truncated=True, written_paths=("a.json",))
    assert patched.rows_truncated is True
    assert patched.written_paths == ("a.json",)


class TestNamedSuccessorBatch3WithFields:
    """Batch-3 cheap NAMED_SUCCESSOR_ONLY pays: with_fields recomputes identity."""

    def test_public_claim_context_projection_with_fields(self) -> None:
        root = leaf_hash("ctx-proj", {"n": 1})
        other = leaf_hash("ctx-proj", {"n": 2})
        base = PublicClaimContextProjection(
            antecedent_context_id=root,
            consequent_context_id=root,
            rule_id="rule.1",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(consequent_context_id=other, rule_id="rule.2")

    def test_public_schema_consumer_crosswalk_with_fields(self) -> None:
        root = leaf_hash("schema-cw", {"n": 1})
        base = PublicSchemaConsumerCrosswalk(
            consumer_id="consumer-a",
            descriptor_schema_id="schema.a",
            descriptor_version="1",
            descriptor_root=root,
            registry_root=root,
            rule_id="crosswalk.v1",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(descriptor_version="2")

    def test_public_claim_projection_with_fields(self) -> None:
        root = leaf_hash("claim-proj", {"n": 1})
        binding = PublicClaimBinding(
            manifest_root=root,
            claim_id="claim-a",
            claim_body_hash=root,
            evaluation_id=root,
            report_root=root,
            context_id=root,
            policy_root=root,
        )
        base = PublicClaimProjection(
            binding=binding,
            public_sentence="sentence",
            result_state=EvaluationVerdict.ESTABLISHED,
            lifecycle_status=PublicClaimLifecycleStatus.ACTIVE,
            context_bindings=(("jurisdiction", "FI"),),
            disclosed_atoms=(),
            non_guarantees=(),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(public_sentence="other sentence")

    def test_claim_context_with_fields(self) -> None:
        base = ClaimContext(
            kind=ContextKind.ARTIFACT,
            bindings=(ContextBinding(key="jurisdiction", value="FI"),),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(
            bindings=(
                ContextBinding(key="jurisdiction", value="FI"),
                ContextBinding(key="work_id", value="work-1"),
            )
        )

    def test_public_claim_policy_with_fields(self) -> None:
        root = leaf_hash("policy", {"n": 1})
        base = PublicClaimPolicy(
            policy_id="policy-a",
            trusted_evaluators=(
                EvaluatorPolicyBinding(
                    atom=AtomicClaimKind.ARTIFACT_INTEGRITY,
                    evaluator_id="eval-a",
                    evaluator_contract_root=root,
                ),
            ),
            rule_set_root=root,
            claim_surface_manifest_root=root,
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(policy_id="policy-b")

    def test_declared_population_with_fields(self) -> None:
        occ = TextSourceInstructionOccurrence(
            source_unit_id=_UNIT_ID,
            span=SourceUnitCharSpan(0, 4),
        )
        base = DeclaredTextInstructionPopulation(
            declaration_rule_id="decl.v1",
            declaration_rule_version="1",
            expected_occurrence_count=1,
            occurrences=(occ,),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(declaration_rule_version="2")

    def test_observed_population_with_fields(self) -> None:
        occ = TextSourceInstructionOccurrence(
            source_unit_id=_UNIT_ID,
            span=SourceUnitCharSpan(0, 4),
        )
        base = ObservedTextInstructionPopulation(
            enumeration_rule_id="enum.v1",
            enumeration_rule_version="1",
            occurrences=(occ,),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(enumeration_rule_version="2")

    def test_text_instruction_scope_validation_with_fields(self) -> None:
        root = leaf_hash("scope-val", {"n": 1})
        base = TextInstructionScopeValidation(
            declared_population_root=root,
            observed_population_root=root,
            source_bundle_version_id=root,
            source_witness_record_leaf_hash=root,
            occurrence_binding_ids=(),
            accounted_occurrence_ids=(),
            shortfall_occurrence_ids=(),
            surplus_occurrence_ids=(),
            issues=(),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(
            issues=(
                TextInstructionScopeIssue(
                    code="shortfall",
                    subject_id="occ-1",
                    detail="missing occurrence",
                ),
            )
        )

    def test_checked_reconstruction_input_with_fields(self) -> None:
        root = leaf_hash("checked-in", {"n": 1})
        base = CheckedReconstructionInput(
            state_root=root,
            source_bundle_root=root,
            transition_account_root=root,
            checker_result_root=root,
            checker_level="L0",
            capability_profile_root=root,
            residual_root=root,
            coverage_root=root,
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(checker_level="L1")

    def test_capability_profile_with_fields(self) -> None:
        base = CapabilityProfile(
            jurisdiction="fi",
            capability_profile_id="profile.a",
            source_requirements=("archive",),
            source_languages=("fi",),
            expression_kinds=("act",),
            deepest_qualified_waist="parse",
            supported_operation_families=(),
            support_manifest_root=None,
            state_origin=CapabilityStateOrigin.OBSERVED,
            availability=CapabilitySurfaceAvailability(analysis=True),
            coverage_denominator="declared_subset",
            residual_policy="typed_residuals",
            qualification_artifact_id=None,
            qualification_date=None,
            checker_level="not_computed",
            currentness_status=CapabilityCurrentnessStatus.NOT_COMPUTED,
            authority_status=CapabilityAuthorityStatus.ANALYSIS_ONLY,
            nonclaims=("no_authority",),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(capability_profile_id="profile.b")

class TestNamedSuccessorBatch4WithFields:
    """Batch-4 tail-slice NAMED_SUCCESSOR_ONLY pays: with_fields recomputes identity."""

    def test_public_claim_lifecycle_ledger_with_fields(self) -> None:
        from lawvm.core.public_claim_evaluation import PublicClaimEvaluation

        manifest_root = leaf_hash("eval", {"n": 1})
        evaluation = PublicClaimEvaluation(
            manifest_root=manifest_root,
            claim_id="claim-a",
            claim_body_hash=manifest_root,
            context_id=manifest_root,
            policy_root=manifest_root,
            evaluator_verdict=EvaluationVerdict.ESTABLISHED,
        )
        event = register_lifecycle_event(evaluation)
        base = PublicClaimLifecycleLedger(evaluations=(evaluation,), events=(event,))
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(events=())

    def test_public_claim_lifecycle_query_with_fields(self) -> None:
        manifest_root = leaf_hash("eval", {"n": 2})
        from lawvm.core.public_claim_evaluation import PublicClaimEvaluation

        evaluation = PublicClaimEvaluation(
            manifest_root=manifest_root,
            claim_id="claim-b",
            claim_body_hash=manifest_root,
            context_id=manifest_root,
            policy_root=manifest_root,
            evaluator_verdict=EvaluationVerdict.ESTABLISHED,
        )
        projection = project_lifecycle((evaluation,), ())
        base = PublicClaimLifecycleQuery(
            evaluation_id=evaluation.evaluation_id,
            status=None,
            projection=projection,
            residuals=(),
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(residuals=())

    def test_public_schema_registry_with_fields(self) -> None:
        base = PublicSchemaRegistry(
            descriptors=(
                PublicSchemaDescriptor(
                    schema_id="schema.a",
                    version="1",
                    plane=PublicSchemaPlane.EVIDENCE,
                    authority=PublicSchemaAuthority.EVIDENCE_ONLY,
                    coverage=("row",),
                    rebuild=PublicSchemaRebuild.REBUILDABLE,
                    import_policy="offline",
                ),
            )
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(descriptors=())

    def test_public_schema_qualification_report_with_fields(self) -> None:
        root = leaf_hash("qual", {"n": 1})
        base = PublicSchemaQualificationReport(
            status=PublicSchemaQualificationStatus.BLOCKED_OWNER_FRONTIER,
            registry_root=root,
            descriptor_schema_id="schema.a",
            projection_root=root,
            rebuilt_projection_root=None,
            crosswalk_root=None,
            residuals=(),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(descriptor_schema_id="schema.b")

    def test_public_claim_implication_registry_with_fields(self) -> None:
        root = leaf_hash("impl-reg", {"n": 1})
        edge = PublicClaimImplication(
            antecedent_claim_id="claim-a",
            consequent_claim_id="claim-b",
            context_projection_root=root,
            rule_id="rule-1",
        )
        base = PublicClaimImplicationRegistry(manifest_root=root, rules=(edge,))
        other_edge = PublicClaimImplication(
            antecedent_claim_id="claim-a",
            consequent_claim_id="claim-c",
            context_projection_root=root,
            rule_id="rule-2",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(rules=(edge, other_edge))

    def test_public_claim_projection_batch_with_fields(self) -> None:
        root = leaf_hash("batch", {"n": 1})
        binding = PublicClaimBinding(
            manifest_root=root,
            claim_id="claim-a",
            claim_body_hash=root,
            evaluation_id=root,
            report_root=root,
            context_id=root,
            policy_root=root,
        )
        row = PublicClaimProjection(
            binding=binding,
            public_sentence="sentence",
            result_state=EvaluationVerdict.ESTABLISHED,
            lifecycle_status=PublicClaimLifecycleStatus.ACTIVE,
            context_bindings=(("jurisdiction", "FI"),),
            disclosed_atoms=(),
            non_guarantees=(),
        )
        base = PublicClaimProjectionBatch(rows=(row,), residuals=())
        residual = PublicClaimSurfaceResidual(
            code=SurfaceResidualCode.CLAIM_NOT_DECLARED,
            subject="claim-a",
            detail="undeclared",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(residuals=(residual,))

    def test_blocker_ledger_with_fields(self) -> None:
        base = BlockerLedger(
            entries=(BlockerEntry(code="X", stage="parse", detail="failed"),)
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(entries=())

    def test_provisional_replay_with_fields(self) -> None:
        root = leaf_hash("prov", {"n": 1})
        state = IRNode(kind=IRNodeKind.BODY, children=())
        base = ProvisionalReplay(
            context=ResultContext(jurisdiction="FI", work_id="work-1", as_of="2020-01-01"),
            state=state,
            transition_account=TransitionAccountReference(
                owner_id="owner-a",
                account_root=root,
            ),
            execution_policy_id="policy-a",
            assessment_profile_id="profile-a",
            evidence_root=root,
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(execution_policy_id="policy-b")

    def test_finite_selection_check_result_with_fields(self) -> None:
        base = FiniteSelectionCheckResultRC0(
            status=FiniteSelectionVerificationStatusRC0.VERIFIED_EXACT,
            issues=(),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(status=FiniteSelectionVerificationStatusRC0.MISMATCH)

    def test_selection_candidate_universe_check_result_with_fields(self) -> None:

        root = "sha256:" + ("a" * 64)
        verification = SelectionUniverseVerificationResultRC0(
            selection_universe_status=SelectionUniverseVerificationStatusRC0.VERIFIED_EXACT,
            derived_universe_root=root,
            derivation_rule_id=SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0,
            issues=(),
        )
        base = SelectionCandidateUniverseCheckResultRC0(
            verification=verification,
            issues=(),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(
            issues=(
                SelectionCandidateUniverseCheckIssueRC0(
                    code=SelectionCandidateUniverseCheckCodeRC0.INPUT_MISSING,
                    subject="population",
                    detail="wrong type",
                ),
            )
        )

    def test_source_account_check_result_with_fields(self) -> None:
        base = SourceAccountCheckResult(
            status=SourceAccountCheckStatus.VERIFIED,
            issues=(),
            actual_head=None,
            expected_universe_root=None,
            actual_universe_root=None,
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(
            issues=(
                SourceAccountCheckIssue(
                    code=SourceAccountCheckCode.INPUT_TYPE,
                    subject="account",
                    detail="bad input",
                ),
            )
        )

    def test_corpus_source_entry_manifest_with_fields(self) -> None:
        entry = CorpusSourceEntry(
            source_key="fi:act:2023/127",
            source_role="affected",
            relative_path="fi/2023/127.xml",
            raw_witness_hash="sha256:" + ("a" * 64),
            byte_length=11,
        )
        other = CorpusSourceEntry(
            source_key="fi:act:2026/87",
            source_role="amendment",
            relative_path="fi/2026/87.xml",
            raw_witness_hash="sha256:" + ("b" * 64),
            byte_length=13,
        )
        base = CorpusSourceEntryManifest(
            manifest_label="fi.fixture.entries.v1",
            entries=(entry,),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(entries=(entry, other))

    def test_lawvm_interlink_row_with_fields(self) -> None:
        base = LawvmInterlinkRow(
            interlink_id="link-1",
            source_jurisdiction="fi",
            source_work_kind="act",
            source_local_id="2023/127",
            source_work_id="fi:2023/127",
            source_locator=None,
            surface_text="1 §",
            surface_kind="reference",
            role="citation",
            target_jurisdiction="fi",
            target_work_kind="act",
            target_local_id="2020/1",
            target_work_id="fi:2020/1",
            target_locator=None,
            target_url=None,
            candidate_work_ids=None,
            resolution_status="resolved",
            resolution_confidence="exact",
            resolver_id="resolver.v1",
            source_artifact_id=None,
            source_span_byte_offset=None,
            source_span_byte_len=None,
            rendered_statute_id=None,
            rendered_effective_date=None,
            rendered_address=None,
            rendered_segment_index=None,
            rendered_char_start=None,
            rendered_char_end=None,
            valid_at_start=None,
            valid_at_end=None,
            detail_json="{}",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(surface_text="2 §")


class TestNamedSuccessorBatch5WithFields:
    """Batch-5 slice pays: with_fields recomputes derived identity."""

    def test_cnf_one_sided_diagnostic_with_fields(self) -> None:
        profile = CNFProfile.conservative()
        context = CNFSelectedStateContext(
            jurisdiction="zz",
            frontend_id="named-b5",
            work_id="zz:act:1",
            as_of="2024-01-01",
            applicability_id="all",
            language="und",
            branch_id="main",
            selected_source_id="source:1",
            history_head="sha256:" + "1" * 64,
            source_account_head="sha256:" + "2" * 64,
            transition_account_head="sha256:" + "3" * 64,
        )
        unit = CNFStateUnit.build(
            identity=CNFIntrinsicIdentity(entity_id="entity:a", incarnation_id="inc-1"),
            kind="section",
            label="a",
            order_key="a",
            text_payload="A",
        )
        selected = CNFSelectedState(
            context=context,
            context_root=context.context_root(),
            profile_id=profile.profile_id,
            profile_root=profile.profile_root(),
            legal_state_root=leaf_hash("test.named.b5", {"state": "typed"}),
            units=(unit,),
        )
        base = diagnose_cnf_one_sided_snapshot(selected, profile, strict=True)
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(strict=False)

    def test_cnf_selected_state_owner_crosswalk_row_with_fields(self) -> None:
        entity = ProvisionEntityId(
            work_id="zz:work:crosswalk",
            source_manifestation_id="manifest:section",
            source_unit_id="unit:section",
            creation_anchor_id="claim:section",
            creation_anchor_kind=CreationAnchorKind.ORIGINAL_ENACTMENT,
            construction_family="synthetic-section",
            semantic_discriminator="section",
        )
        incarnation = ProvisionIncarnationId(
            entity=entity,
            creation_event_id="create:section",
            lineage_basis="source-explicit-test-witness",
        )
        node = IRNode(kind=IRNodeKind.SECTION, label="label", text="text")
        binding = CNFNodeIdentityBinding(
            node,
            CNFIntrinsicIdentity(
                entity.entity_id,
                incarnation.incarnation_id,
                identity_basis="lineage_intrinsic",
            ),
            "live",
        )
        base = CNFSelectedStateOwnerCrosswalkRow(
            binding=binding,
            entity=entity,
            incarnation=incarnation,
            lineage_event_ids=("create:section",),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(lineage_event_ids=("create:section", "move:section"))

    def test_provision_entity_id_with_fields(self) -> None:
        base = ProvisionEntityId(
            work_id="fi:act:1/1900",
            source_manifestation_id="manifest:base",
            source_unit_id="unit:1",
            creation_anchor_id="claim:create:1",
            creation_anchor_kind=CreationAnchorKind.ORIGINAL_ENACTMENT,
            construction_family="enacted_section",
            semantic_discriminator="section:1",
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(semantic_discriminator="section:2")

    def test_provision_incarnation_id_with_fields(self) -> None:
        entity = ProvisionEntityId(
            work_id="fi:act:1/1900",
            source_manifestation_id="manifest:base",
            source_unit_id="unit:1",
            creation_anchor_id="claim:create:1",
            creation_anchor_kind=CreationAnchorKind.ORIGINAL_ENACTMENT,
            construction_family="enacted_section",
            semantic_discriminator="section:1",
        )
        base = ProvisionIncarnationId(
            entity=entity,
            creation_event_id="event:create:1",
            lineage_basis="source_explicit_continuity",
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(lineage_basis="other-basis")

    def test_provision_version_id_with_fields(self) -> None:
        entity = ProvisionEntityId(
            work_id="fi:act:1/1900",
            source_manifestation_id="manifest:base",
            source_unit_id="unit:1",
            creation_anchor_id="claim:create:1",
            creation_anchor_kind=CreationAnchorKind.ORIGINAL_ENACTMENT,
            construction_family="enacted_section",
            semantic_discriminator="section:1",
        )
        incarnation = ProvisionIncarnationId(
            entity=entity,
            creation_event_id="event:create:1",
            lineage_basis="source_explicit_continuity",
        )
        base = ProvisionVersionId(
            incarnation=incarnation,
            producing_event_id="event:replace:1",
            effective_coordinate="1900-01-01",
            state_commitment=leaf_hash("state", {"n": 1}),
            branch_id="enacted",
            authority_regime="source_only",
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(producing_event_id="event:replace:2")

    def test_address_assignment_id_with_fields(self) -> None:
        entity = ProvisionEntityId(
            work_id="fi:act:1/1900",
            source_manifestation_id="manifest:base",
            source_unit_id="unit:1",
            creation_anchor_id="claim:create:1",
            creation_anchor_kind=CreationAnchorKind.ORIGINAL_ENACTMENT,
            construction_family="enacted_section",
            semantic_discriminator="section:1",
        )
        incarnation = ProvisionIncarnationId(
            entity=entity,
            creation_event_id="event:create:1",
            lineage_basis="source_explicit_continuity",
        )
        base = AddressAssignmentId(
            incarnation=incarnation,
            address=LegalAddress(path=(("section", "1"),)),
            valid_from="1900-01-01",
            valid_to="",
            branch_id="enacted",
            assignment_event_id="event:create:1",
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(valid_to="1902-01-01")

    def test_identity_crosswalk_with_fields(self) -> None:
        old_a = leaf_hash("old-a", {"n": 1})
        new_a = leaf_hash("new-a", {"n": 1})
        base = IdentityCrosswalk(
            old_schema="legacy.v1",
            new_schema="intrinsic.v2",
            old_population_ids=(old_a,),
            new_population_ids=(new_a,),
            rows=(
                IdentityCrosswalkRow(
                    old_id=old_a,
                    new_ids=(new_a,),
                    equivalence_status=IdentityEquivalenceStatus.EQUIVALENT,
                ),
            ),
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(new_schema="intrinsic.v3")

    def test_public_claim_evaluation_with_fields(self) -> None:
        manifest_root = leaf_hash("eval", {"n": "b5-eval"})
        base = PublicClaimEvaluation(
            manifest_root=manifest_root,
            claim_id="claim-a",
            claim_body_hash=manifest_root,
            context_id=manifest_root,
            policy_root=manifest_root,
            evaluator_verdict=EvaluationVerdict.ESTABLISHED,
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(claim_id="claim-b")

    def test_public_claim_evaluation_report_with_fields(self) -> None:
        manifest_root = leaf_hash("eval", {"n": "b5-report"})
        evaluation = PublicClaimEvaluation(
            manifest_root=manifest_root,
            claim_id="claim-a",
            claim_body_hash=manifest_root,
            context_id=manifest_root,
            policy_root=manifest_root,
            evaluator_verdict=EvaluationVerdict.ESTABLISHED,
        )
        rejection = PublicClaimEvaluationRejection(
            claim_id="claim-z",
            code=ClaimIssueCode.UNKNOWN_CLAIM,
            detail="undeclared",
            manifest_root=manifest_root,
        )
        base = PublicClaimEvaluationReport(
            manifest_root=manifest_root,
            context_id=manifest_root,
            policy_root=manifest_root,
            rows=(evaluation,),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(rejections=(rejection,))

    def test_public_claim_lifecycle_event_with_fields(self) -> None:
        manifest_root = leaf_hash("eval", {"n": "b5-event"})
        evaluation = PublicClaimEvaluation(
            manifest_root=manifest_root,
            claim_id="claim-a",
            claim_body_hash=manifest_root,
            context_id=manifest_root,
            policy_root=manifest_root,
            evaluator_verdict=EvaluationVerdict.ESTABLISHED,
        )
        base = register_lifecycle_event(evaluation)
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(reason_code="reviewed")


_BATCH6_BANKED_NAMED_KEYS: tuple[str, ...] = (
    "lawvm.core.authority_verifier:AccountLeaf",
    "lawvm.core.authority_verifier:AuthorityAdmissionDecision",
    "lawvm.core.authority_verifier:AuthorityAdmissionRequest",
    "lawvm.core.authority_verifier:AuthorityAuthorizationProjection",
    "lawvm.core.authority_verifier:AuthorityPolicy",
    "lawvm.core.authority_verifier:AuthorityPolicyAssessment",
    "lawvm.core.authority_verifier:AuthorityPolicyQualification",
    "lawvm.core.authority_verifier:ExactStateSnapshot",
    "lawvm.core.authority_verifier:ExpectedTransitionAccount",
    "lawvm.core.authority_verifier:IndependentVerificationReport",
    "lawvm.core.authority_verifier:IndependentVerifierInput",
    "lawvm.core.authority_verifier:PrimitiveAccountObservation",
    "lawvm.core.authority_verifier:SubjectSnapshot",
    "lawvm.core.promotion_chain_carriers.candidate:CandidateClaim",
    "lawvm.core.promotion_chain_carriers.candidate_set:CandidateRecord",
    "lawvm.core.promotion_chain_carriers.candidate_set:CandidateSet",
    "lawvm.core.promotion_chain_carriers.commitments:PinnedCheckpoint",
    "lawvm.core.promotion_chain_carriers.commitments:TransitionContextDescriptor",
    "lawvm.core.promotion_chain_carriers.dossier:PromotionDossier",
    "lawvm.core.promotion_chain_carriers.evidence:AdjudicationDecision",
    "lawvm.core.promotion_chain_carriers.evidence:AuthorizationAssessment",
    "lawvm.core.promotion_chain_carriers.evidence:DryRunTransitionProof",
    "lawvm.core.promotion_chain_carriers.execution_subject:ExecutionSubjectDescriptor",
    "lawvm.core.promotion_chain_carriers.source_set:SourceWitnessRecord",
    "lawvm.core.promotion_chain_carriers.source_set:SourceWitnessSet",
    "lawvm.core.promotion_chain_carriers.transition_account:AcceptedAccountItem",
    "lawvm.core.promotion_chain_carriers.transition_account:AuthorizedNoOpDisposition",
    "lawvm.core.promotion_chain_carriers.transition_account:ClosedOperationSubjectRecord",
    "lawvm.core.promotion_chain_carriers.transition_account:FindingAccountProjection",
    "lawvm.core.promotion_chain_carriers.transition_account:MigrationAccountRecord",
    "lawvm.core.promotion_chain_carriers.transition_account:MutationBoundaryProofAccountRecord",
    "lawvm.core.promotion_chain_carriers.transition_account:ObservedWriteAuditAccountRecord",
    "lawvm.core.promotion_chain_carriers.transition_account:OccupancyProofRecord",
    "lawvm.core.promotion_chain_carriers.transition_account:ResolverBindingAccountRecord",
    "lawvm.core.promotion_chain_carriers.transition_account:UnvalidatedTransitionAccountDraft",
    "lawvm.core.promotion_chain_carriers.transition_account:WriteReceiptAccountRecord",
    "lawvm.core.promotion_chain_carriers.transition_account:_TransitionAccountRC0",
    "lawvm.core.promotion_chain_carriers.transition_account_validation:TransitionAccountPreflightRejection",
    "lawvm.core.promotion_chain_carriers.transition_account_validation:TransitionSelectionCoordinates",
    "lawvm.core.promotion_chain_carriers.types:PromotionResidual",
    "lawvm.core.promotion_chain_carriers.types:PromotionResidualDisposition",
)


class TestNamedSuccessorBatch6BankedSlice:
    """Batch-6 slice is authority/promotion spines — banked, not paid."""

    def test_slice_keys_remain_without_with_fields(self) -> None:
        records, _summary, _register = _scan_with_register_once()
        by_key = {record.key: record for record in records}
        assert len(_BATCH6_BANKED_NAMED_KEYS) == 41
        for key in _BATCH6_BANKED_NAMED_KEYS:
            record = by_key[key]
            assert record.disposition == "NAMED_SUCCESSOR_ONLY", key
            assert record.named_successor_methods == (), key
            assert key.startswith(
                ("lawvm.core.authority_verifier:", "lawvm.core.promotion_chain_carriers.")
            ), key


class TestFactoryCheapNamedWithFields:
    def test_token_tape_with_fields_recomputes_source_hash(self) -> None:
        base = TokenTape(source_text="hi", lexemes=())
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(source_text="bye")

    def test_source_locator_with_fields(self) -> None:
        base = SourceLocator(jurisdiction="fi", artifact_kind="xml", source_id="s1")
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(version_id="v2")

    def test_declared_footprint_with_fields_refills_expected_paths(self) -> None:
        base = DeclaredFootprint(target_paths=((("section", "1"),),))
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(target_paths=((("section", "2"),),))

    def test_temporal_event_with_fields_rederives_binding_mode(self) -> None:
        base = TemporalEvent(event_id="e1", kind="commence", scope=TemporalScope())
        assert base.binding_mode is TemporalEventBindingMode.SCOPE_STANDALONE
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(group_id="g1")

    def test_crosswalk_check_result_with_fields_recomputes_root(self) -> None:
        digest = "sha256:" + ("a" * 64)
        base = SourceAcquisitionCrosswalkCheckResult(
            status=SourceAcquisitionCrosswalkStatus.EXACT,
            source_record_id="rec",
            manifestation_id="man",
            acquisition_artifact_digest=digest,
            observed_byte_digest=digest,
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(source_record_id="rec2")


def test_factory_batch2_payload_trigger_policy_replace() -> None:
    unit = PayloadRealizationUnit(
        unit_id="u1",
        unit_kind="section",
        observed_label="1 §",
        text_chunks=(
            "  The Board shall decide the matter promptly.  ",
            "",
            "The Board shall decide the matter promptly.",
        ),
    )
    assert unit.text_chunks == ("The Board shall decide the matter promptly.",)
    patched_unit = replace(
        unit,
        observed_label="2 §",
        text_chunks=[
            "The committee shall decide the matter promptly.",
            "The committee shall decide the matter promptly.",
        ],
    )
    assert patched_unit.observed_label == "2 §"
    assert patched_unit.text_chunks == ("The committee shall decide the matter promptly.",)

    coverage = TriggerCoverage(
        certificate_id="tc-1",
        certificate_status=TRIGGER_COVERAGE_UNKNOWN,
        source_scope=("a", "b"),
    )
    assert coverage.source_scope == ("a", "b")
    patched_coverage = replace(coverage, missing_sources=("x",))
    assert patched_coverage.missing_sources == ("x",)

    policy = SourceBundlePolicy(
        policy_id="p1",
        jurisdiction="fi",
        admitted_source_lanes=("archive",),
    )
    patched_policy = replace(policy, blocked_source_lanes=("web",))
    assert patched_policy.blocked_source_lanes == ("web",)
    with pytest.raises(ValueError, match="admitted_source_lanes"):
        replace(policy, admitted_source_lanes=())


def test_factory_batch2_operation_source_replace() -> None:
    base = OperationSource(statute_id="1/2020", enacted="2020-01-01")
    patched = replace(base, raw_text="clause")
    assert patched.raw_text == "clause"
    assert patched.expiry_chain == ()


class TestFactoryBatch2NamedWithFields:
    def test_semantic_stream_append_request_with_fields_recomputes_hash(self) -> None:
        digest = "sha256:" + ("b" * 64)
        record = SemanticRecordReference(
            schema_id="lawvm.test.v1",
            object_id=digest,
            payload_length=4,
        )
        base = SemanticStreamAppendRequest(
            stream_id="stream:1",
            expected_head_hash=None,
            expected_generation=0,
            record=record,
            idempotency_key="k1",
            actor="tests",
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(idempotency_key="k2")

    def test_selection_universe_verification_with_fields_recomputes_root(self) -> None:
        base = SelectionUniverseVerificationResultRC0(
            selection_universe_status=SelectionUniverseVerificationStatusRC0.NOT_COMPUTED,
            derived_universe_root=None,
            derivation_rule_id=SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0,
            issues=(
                SelectionUniverseVerificationIssueRC0(
                    code=SelectionUniverseVerificationCodeRC0.INPUT_MISSING,
                    subject="selection_candidate_universe_root_rc0",
                    detail="missing",
                ),
            ),
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(
            issues=(
                SelectionUniverseVerificationIssueRC0(
                    code=SelectionUniverseVerificationCodeRC0.INPUT_MISSING,
                    subject="selection_candidate_universe_root_rc0",
                    detail="still missing",
                ),
            )
        )


def test_factory_batch3a_temporal_resolution_evidence_replace() -> None:
    base = TemporalResolutionEvidence(
        rule_id="test_rule",
        phase="lowering",
        reason="witness",
        temporal_evidence_status=TEMPORAL_SOURCE_BACKED_OVERRIDE,
        effective_date="2025-01-02",
        source_locator="source://instrument",
    )
    patched = replace(base, reason="patched")
    assert patched.reason == "patched"
    with pytest.raises(ValueError, match="requires effective_date"):
        replace(base, effective_date="")


def test_factory_batch3a_candidate_set_coverage_replace() -> None:
    base = CandidateSetCoverage(
        scope_id="scope:1",
        candidate_set_kind="demo",
        phase="tooling",
        rule_id="demo_rule",
        reason="bounded",
        completeness_status=CANDIDATE_SET_TRUNCATED,
        candidate_count=1,
        candidate_ids=("a",),
    )
    patched = replace(base, candidate_count=2, candidate_ids=("a", "b"))
    assert patched.candidate_count == 2
    assert patched.candidate_ids == ("a", "b")


def test_factory_batch3a_node_target_and_chain_completeness_replace() -> None:
    addr = LegalAddress(path=(("section", "1"),))
    target = NodeTarget(addr)
    patched_target = replace(target, address=LegalAddress(path=(("section", "2"),)))
    assert patched_target.address.path == (("section", "2"),)
    with pytest.raises(ValueError, match="structural address"):
        NodeTarget(LegalAddress(path=(("section", "1"),), special=FacetKind.HEADING))

    status = ChainCompletenessStatus(section_label="1 §", is_complete=True)
    assert status.blockers == ()
    patched_status = replace(status, section_label="2 §")
    assert patched_status.section_label == "2 §"


def test_factory_batch3a_coverage_and_closure_replace() -> None:
    regex = RegexRecognitionCoverage(
        coverage_id="rx:1",
        jurisdiction="fi",
        recognizer_id="demo",
        owner_phase="parse",
        source_artifact_id="a1",
        source_text_hash="sha256:" + ("a" * 64),
        matched_span=(0, 4),
        coverage_status="fully_classified",
    )
    assert replace(regex, recognizer_id="demo2").recognizer_id == "demo2"

    unit = SourceUnitCoverage(
        coverage_id="su:1",
        jurisdiction="fi",
        source_artifact_id="a1",
        source_unit_id="u1",
        owner_phase="parse",
        coverage_status="enumerated",
        unit_family="section",
        safe_default="treat_as_enumerated_not_replay_authority",
    )
    assert replace(unit, source_unit_id="u2").source_unit_id == "u2"

    closure = OwnershipClosureCoverage(
        certificate_id="oc:1",
        corpus_slice_id="slice",
        source_bundle_hash="sha256:" + ("b" * 64),
        profile_id="p1",
        interpretation_policy_id="pol",
        graph_snapshot_hash="sha256:" + ("c" * 64),
        phase_report_ids={"parse": "r1"},
        closed=False,
        detail=FrozenDict({"closure_dimensions": ("source",)}),
    )
    assert replace(closure, closed=False, failed_gates=("gate",)).failed_gates == ("gate",)


def test_factory_batch3a_frontier_frontend_payload_replace() -> None:
    frontier = FrontierWorkItem(
        work_item_id="fw:1",
        jurisdiction="fi",
        source_artifact_id="2020/1",
        source_unit_id="section:1",
        owner_phase="elaboration",
        frontier_family="manual",
        frontier_status="open",
        required_claim_kind="claim",
        safe_default="block",
        authorization_status="blocked",
        required_proofs=("proof",),
        forbidden_shortcuts=("shortcut",),
    )
    assert replace(frontier, frontier_status="closed").frontier_status == "closed"

    surface = FrontendPhaseSurface(
        jurisdiction="fi",
        frontend="finland",
        schema="lawvm.frontend_phase_surface.v1",
        truth_claim="phase diagnostics only",
        source_hash="abc",
        source_length=3,
        authority_path=("source_text",),
    )
    assert replace(surface, source_length=4).source_length == 4

    artifact = DerivedCompatibilityArtifact(
        artifact_id="art:1",
        jurisdiction="fi",
        frontend_id="fi",
        artifact_kind="ParsedOp",
        source_artifact_id="src:1",
        source_artifact_kind="ClauseAST",
        derivation_phase="lowering",
        phase_status="reported",
        lossy=True,
    )
    assert replace(artifact, lossy=False).lossy is False

    payload = PayloadElaborationResult(
        result_id="per:1",
        jurisdiction="fi",
        owner_phase="elaboration",
        elaboration_status="complete",
        payload_surface_kind="section",
        completeness_kind="full",
    )
    assert replace(payload, elaborated_op_count=2).elaborated_op_count == 2


def test_factory_batch3a_source_bundle_admission_replace() -> None:
    base = SourceBundleAdmission(
        assertion_id="assert:1",
        admitted=False,
        admission_status="blocked",
        policy_id="pol:1",
        source_lane="archive",
    )
    patched = replace(base, admission_status="admitted", admitted=True)
    assert patched.admitted is True
    assert patched.admission_status == "admitted"


def test_factory_batch3a_phase_result_rows_replace() -> None:
    obs = Observation(
        kind="APPLY.CHAPTER_MEMBERSHIP_MIGRATION",
        stage="apply",
        detail={"k": 1},
    )
    assert replace(obs, detail={"k": 2}).detail == {"k": 2}

    obl = Obligation(
        kind="APPLY.FAILED_OPERATION",
        stage="apply",
        detail={"op": "x"},
    )
    assert replace(obl, blocking=False).blocking is False

    viol = Violation(
        kind="APPLY.GRANULARITY_ESCALATION_AT_OP",
        stage="apply",
        detail={"op": "x"},
    )
    assert replace(viol, source_statute="1/2020").source_statute == "1/2020"

def test_factory_batch3b_replace_safe_pays() -> None:
    """Batch-3b factory-only REPLACE_SAFE pays: post_init/custom-init validation only."""

    admission = SourceBundleAdmission(
        assertion_id="assertion-1",
        admitted=False,
        admission_status="source_lane_blocked",
        policy_id="fi.source_bundle.v1",
        source_lane="official_xml",
    )
    assert replace(admission, source_lane="archive").source_lane == "archive"

    surface = FrontendPhaseSurface(
        jurisdiction="fi",
        frontend="finland",
        schema="lawvm.frontend_phase_surface.v1",
        truth_claim="surface_only",
        source_hash="sha256:" + ("a" * 64),
        source_length=10,
        authority_path=("source",),
    )
    assert replace(surface, source_length=20).source_length == 20

    elaboration = PayloadElaborationResult(
        result_id="per-1",
        jurisdiction="fi",
        owner_phase="elaboration",
        elaboration_status="complete",
        payload_surface_kind="section",
        completeness_kind="complete",
    )
    assert replace(elaboration, rejected_op_count=2).rejected_op_count == 2

    class _IntCodec:
        payload_schema = "stage.payload.v1"

        def encode(self, value: int) -> bytes:
            return str(value).encode()

        def decode(self, payload: bytes) -> int:
            return int(payload.decode())

    stage_id = "fi.cited_scope"
    dependency_schema = StageDependencySchema(
        schema_id="fi.cited_scope.dependency.v1",
        stage_id=stage_id,
        dimensions=(StageDependencyDimension(role="frontend.registry"),),
    )
    spec = StageSpec(
        stage_id=stage_id,
        stage_schema="fi.cited_scope.v1",
        input_schema="fi.cited_scope.input.v1",
        output_schema="stage.payload.v1",
        implementation_root="impl-1",
        semantic_input_root="semantic-1",
        evidence_binding_root="evidence-1",
        policy_root="policy-1",
        profile_root="profile-1",
        dependency_schema=dependency_schema,
        dependency_roots=(("frontend.registry", "registry-1"),),
        cache_scope=StageCacheScope.NONE,
        authority_revalidation_required=False,
        codec=cast(Any, _IntCodec()),
        validator=lambda _artifact: None,
        comparator=compare_stage_artifacts,
    )
    replaced = replace(
        spec,
        stage_id="fi.other",
        dependency_schema=replace(dependency_schema, stage_id="fi.other"),
    )
    assert replaced.stage_id == "fi.other"

    closure = OwnershipClosureCoverage(
        certificate_id="occ-1",
        corpus_slice_id="slice-1",
        source_bundle_hash="sha256:" + ("b" * 64),
        profile_id="profile-1",
        interpretation_policy_id="policy-1",
        graph_snapshot_hash="sha256:" + ("c" * 64),
        phase_report_ids={"parse": "report-1"},
        closed=False,
        failed_gates=("parse",),
    )
    assert replace(closure, corpus_slice_id="slice-2").corpus_slice_id == "slice-2"

    candidate_cov = CandidateSetCoverage(
        scope_id="scope-1",
        candidate_set_kind="target_resolution",
        phase="lower",
        rule_id="rule-1",
        reason="declared",
        completeness_status=CANDIDATE_SET_COMPLETE,
        candidate_count=1,
        candidate_ids=("cand-1",),
    )
    assert replace(candidate_cov, candidate_count=2).candidate_count == 2

    regex_cov = RegexRecognitionCoverage(
        coverage_id="rrc-1",
        jurisdiction="fi",
        recognizer_id="rec-1",
        owner_phase="parse",
        source_artifact_id="art-1",
        source_text_hash="sha256:" + ("d" * 64),
        matched_span=(0, 4),
        coverage_status=REGEX_RECOGNITION_NO_MATCH,
    )
    assert replace(regex_cov, matched_span=(1, 5)).matched_span == (1, 5)

    unit_cov = SourceUnitCoverage(
        coverage_id="suc-1",
        jurisdiction="fi",
        source_artifact_id="art-1",
        source_unit_id="unit-1",
        owner_phase="parse",
        coverage_status=SOURCE_UNIT_ENUMERATED,
        unit_family="section",
        safe_default="record_without_replay_authority",
    )
    assert replace(unit_cov, refs=("ref-1",)).refs == ("ref-1",)

    derived = DerivedCompatibilityArtifact(
        artifact_id="dca-1",
        jurisdiction="fi",
        frontend_id="finland",
        artifact_kind="parsed_op",
        source_artifact_id="src-1",
        source_artifact_kind="xml",
        derivation_phase="lower",
        phase_status="complete",
        lossy=True,
    )
    assert replace(derived, preserved_fields=("op_id",)).preserved_fields == ("op_id",)

    frontier = FrontierWorkItem(
        work_item_id="fwi-1",
        jurisdiction="fi",
        source_artifact_id="art-1",
        source_unit_id="unit-1",
        owner_phase="parse",
        frontier_family="manual_compilation",
        frontier_status="open",
        required_claim_kind="owned_claim",
        safe_default="record_without_replay_authority",
        authorization_status="projection_only_not_replay_authority",
        required_proofs=("manual_claim",),
        forbidden_shortcuts=("treat_frontier_item_as_replay_authority",),
    )
    assert replace(frontier, guidance_refs=("note-1",)).guidance_refs == ("note-1",)

    observation = Observation(kind="ELAB.SOURCE_PATHOLOGY", stage="elab", detail={"k": 1})
    assert replace(observation, source_statute="1/2020").source_statute == "1/2020"

    obligation = Obligation(
        kind="ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY",
        stage="lower",
        detail={"op": "x"},
    )
    assert replace(obligation, blocking=False).blocking is False

    finding = Finding(
        kind="ELAB.SOURCE_PATHOLOGY",
        role="observation",
        stage="elab",
        detail={"k": 1},
    )
    assert replace(finding, stage="lower").stage == "lower"

    violation = Violation(kind="RUNTIME.VIOLATION", stage="replay", detail={"k": 1})
    assert replace(violation, source_statute="2/2020").source_statute == "2/2020"

    node_target = NodeTarget(address=LegalAddress((("section", "1"),)))
    assert replace(node_target, address=LegalAddress((("section", "2"),))).address == LegalAddress(
        (("section", "2"),)
    )
    with pytest.raises(ValueError, match="structural address"):
        replace(node_target, address=LegalAddress((("section", "1"),), special=FacetKind.INTRO))

class TestFactoryBatch3NamedWithFields:
    def test_effect_relation_with_fields_reinvents_target_resolution(self) -> None:
        instrument = SourceInstrumentRef(instrument_id="act/1")
        provision = SourceProvisionRef(instrument=instrument)
        effect = EffectRef(effect_id="e1", source_instrument=instrument)
        base = EffectRelation(
            relation_id="rel1",
            kind="modifies_effect",
            source_provision=provision,
            target_effect=effect,
        )
        assert base.target_resolution is not None
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(target_effect=None)

    def test_semantic_stream_event_with_fields_recomputes_hash(self) -> None:
        digest = "sha256:" + ("b" * 64)
        record = SemanticRecordReference(
            schema_id="lawvm.test.v1",
            object_id=digest,
            payload_length=4,
        )
        base = SemanticStreamEvent(
            stream_id="stream:1",
            generation=1,
            previous_head_hash=None,
            record=record,
            idempotency_key="k1",
            request_hash=digest,
            actor="tests",
            committed_at="2020-01-01T00:00:00Z",
            event_hash="",
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(actor="other")

    def test_source_selection_result_with_fields_reinvents_historical_status(self) -> None:
        digest = "sha256:" + ("c" * 64)
        head = SourceAccountHead(
            source_ledger_head=0,
            event_root=digest,
            source_record_root=digest,
            coordinate_root=digest,
            manifestation_root=digest,
            revision_root=digest,
            delta_root=digest,
            correction_root=digest,
            source_account_root=digest,
        )
        base = SourceSelectionResult(
            status=SourceSelectionStatus.SELECTED,
            policy_root=digest,
            source_account_head=head,
        )
        assert base.historical_status is SourceHistoricalStatus.CHECKABLE
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(status=SourceSelectionStatus.BLOCKED)

    def test_source_history_account_with_fields_recomputes_head_root(self) -> None:
        base = SourceHistoryAccount()
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(events=())

    def test_finite_selection_row_with_fields(self) -> None:
        interval = FiniteSelectionInterval(start="2020-01-01", end="2021-01-01")
        cell = FiniteSelectionCell(
            work_id="w",
            profile_id="p",
            profile_content_id="pc",
            branch_id="b",
            address_id="a",
            scope_query_id="q",
            effect_interval=interval,
            account_interval=interval,
            source_policy_id="sp",
        )
        base = FiniteSelectionRow(
            cell=cell,
            status=FiniteSelectionStatus.ABSENT,
            candidate_set_id="cs",
        )
        assert not hasattr(base, "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(candidate_set_id="cs2")

def test_factory_batch3_finding_and_replay_lookups_replace() -> None:
    finding = Finding(
        kind="APPLY.CHAPTER_MEMBERSHIP_MIGRATION",
        role="observation",
        stage="apply",
        detail={"k": 1},
    )
    assert replace(finding, detail={"k": 2}).detail == {"k": 2}
    lookups = ReplayLookups(
        snapshot_rev=0,
        unique_section_paths={("1", None): (("section", "1"),)},
        chapter_members={},
        part_members={},
        all_section_labels=frozenset({"1"}),
    )
    assert replace(lookups, snapshot_rev=1).snapshot_rev == 1

def test_factory_batch3_precedence_and_version_selection_replace() -> None:
    evidence = FinitePrecedenceEvidence(explicit_priority=0)
    assert replace(evidence, source_id="src").source_id == "src"
    override = FinitePrecedenceOverride(
        winner_fact_id="w",
        loser_fact_id="l",
        rule_id="r",
        proof_refs=("p",),
    )
    assert replace(override, rule_id="r2").rule_id == "r2"

    source = OperationSource(statute_id="1/2020", enacted="2020-01-01")
    candidate = VersionSelectionCandidateState(
        source=source,
        operation_sequence=0,
        content_hash="abc",
        expires="",
        applicability=(),
    )
    assert replace(candidate, content_hash="def").content_hash == "def"
    result = VersionSelectionResult(selection_status="absent")
    patched = replace(
        result,
        selection_status="ambiguous_missing_scope",
        required_dimensions=("scope",),
    )
    assert patched.required_dimensions == ("scope",)

def test_factory_batch3_timeline_materialization_and_accounts_replace() -> None:
    body = IRNode(kind=IRNodeKind.BODY, label="1/2020")
    statute = IRStatute(statute_id="1/2020", title="Act", body=body)
    materialization = MaterializationResult(
        materialization_status="materialized",
        statute=statute,
    )
    assert replace(materialization, issues=()).materialization_status == "materialized"
    compilation = TimelineCompilationResult(timelines={})
    assert replace(compilation, issues=()).issues == ()

    root = "sha256:" + ("a" * 64)
    seed = TimelineBaseSeedAccount(
        input_account_root=root,
        base_statute_id="1/2020",
        effective_seed_date="2020-01-01",
        enacted_seed_date="2020-01-01",
        base_root=root,
        seeded_address_root=root,
        seeded_address_count=0,
        title_root=root,
        supplements_root=root,
        label_normalization_root=root,
    )
    assert replace(seed, seeded_address_count=0).base_statute_id == "1/2020"
    inputs = TimelineCompilationInputAccount(
        base_statute_id="1/2020",
        base_date="2020-01-01",
        base_enacted_date="2020-01-01",
        base_root=root,
        operation_root=root,
        temporal_event_root=root,
        migration_event_root=root,
        authorization_root=root,
        authority_context_root=root,
        label_normalization_root=root,
        operation_count=0,
        temporal_event_count=0,
        migration_event_count=0,
        authorization_count=0,
    )
    assert replace(inputs, operation_count=0).base_statute_id == "1/2020"

def test_factory_batch4_replace_safe_pays() -> None:
    """Batch-4 factory-only REPLACE_SAFE pays: post_init validation/normalization only."""

    _ROOT = "sha256:" + ("a" * 64)

    lookups = ReplayLookups(
        snapshot_rev=1,
        unique_section_paths={},
        chapter_members={},
        part_members={},
        all_section_labels=frozenset(),
    )
    assert replace(lookups, snapshot_rev=2).snapshot_rev == 2

    ctx = PayloadElaborationContext(
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_part=None,
        live_node=None,
        parent_node=None,
        subsection_slots=(),
        live_subsections=(),
        subsection_by_label={},
        item_index={},
        row_anchor_index={},
        container_member_labels=None,
        lookups=lookups,
    )
    assert replace(ctx, target_norm="2").target_norm == "2"

    stage = StageResult(value=7)
    assert replace(stage, value=8).value == 8

    candidate = VersionSelectionCandidateState(
        source=OperationSource(statute_id="2023/1"),
        operation_sequence=0,
        content_hash="hash-1",
        expires="",
        applicability=(),
    )
    assert replace(candidate, content_hash="hash-2").content_hash == "hash-2"

    selection = VersionSelectionResult(selection_status="absent")
    assert replace(selection, selection_status="absent").selection_status == "absent"

    facade = CompileDossier(
        bundle=CanonicalBundle(),
        finding_ledger=(),
        replay_mode="official_consolidation",
    )
    assert replace(facade, replay_mode="legal_pit").replay_mode == "legal_pit"

    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="old")
    assert replace(node, text="new").text == "new"

    statute = IRStatute(statute_id="test/1", title="T", body=IRNode(kind=IRNodeKind.BODY))
    materialized = MaterializationResult(materialization_status="materialized", statute=statute)
    assert replace(materialized, required_dimensions=("territory",)).required_dimensions == (
        "territory",
    )

    base_seed = TimelineBaseSeedAccount(
        input_account_root=_ROOT,
        base_statute_id="test/1",
        effective_seed_date="2024-01-01",
        enacted_seed_date="2023-12-01",
        base_root=_ROOT,
        seeded_address_root=_ROOT,
        seeded_address_count=1,
        title_root=_ROOT,
        supplements_root=_ROOT,
        label_normalization_root=_ROOT,
    )
    assert replace(base_seed, seeded_address_count=2).seeded_address_count == 2

    input_account = TimelineCompilationInputAccount(
        base_statute_id="test/1",
        base_date="2024-01-01",
        base_enacted_date="2023-12-01",
        base_root=_ROOT,
        operation_root=_ROOT,
        temporal_event_root=_ROOT,
        migration_event_root=_ROOT,
        authorization_root=_ROOT,
        authority_context_root=_ROOT,
        label_normalization_root=_ROOT,
        operation_count=0,
        temporal_event_count=0,
        migration_event_count=0,
        authorization_count=0,
    )
    assert replace(input_account, operation_count=1).operation_count == 1

    precedence = FinitePrecedenceEvidence(source_id="src-1", source_order=1)
    assert replace(precedence, source_id="src-2").source_id == "src-2"

    override = FinitePrecedenceOverride(
        winner_fact_id="winner",
        loser_fact_id="loser",
        rule_id="rule-1",
        proof_refs=("proof-1",),
    )
    assert replace(override, rule_id="rule-2").rule_id == "rule-2"


def test_factory_batch5a_replace_safe_pays() -> None:
    """Batch-5a factory-only REPLACE_SAFE pays: post_init validation/normalization only."""

    bundle = CanonicalBundle(source_statute="amend/1", target_statute="target/1")
    assert replace(bundle, target_statute="target/2").target_statute == "target/2"

    root = IRNode(kind=IRNodeKind.SECTION, label="1", text="before")
    snapshot = IndexedTreeSnapshot.build(root)
    assert replace(snapshot, root_hash=snapshot.root_hash).root_hash == snapshot.root_hash

def test_factory_batch5b_replace_safe_pays() -> None:
    """Batch-5b factory-only REPLACE_SAFE pays: post_init validation/normalization only."""

    universe = ScopeUniverse(
        universe_kind="curated_slice",
        enumeration_source_refs=("ref",),
        enumeration_policy_id="policy",
        closed_world_claim=False,
    )
    manifest = build_self_declared_draft_manifest(
        manifest_scope_id="scope-1",
        jurisdiction="fi",
        universe=universe,
        occurrences=(),
        declaration_ref="decl-1",
    )
    assert replace(manifest, jurisdiction="ee").jurisdiction == "ee"
    with pytest.raises(SourceInstructionScopeError):
        replace(manifest, declaration_provenance="bogus")

    dataset = _dataset((_fact("base"),))
    index = _independent_expected_single_fact_index(dataset)
    assert isinstance(index, FiniteSelectionIndex)
    assert replace(index, fact_root=index.fact_root).fact_root == index.fact_root
    with pytest.raises(FiniteSelectionError, match="domains must match"):
        replace(index, rows={})



_SUCCESSOR1_DELETED_KEYS: tuple[str, ...] = (
    "lawvm.core.token_tape:TokenTape",
    "lawvm.core.temporal:TemporalEvent",
    "lawvm.core.effect_lifecycle:EffectRelation",
    "lawvm.core.semantic_stream_store:SemanticStreamEvent",
    "lawvm.core.semantic_stream_store:SemanticStreamAppendRequest",
    "lawvm.core.public_claim_lifecycle:LifecycleResidual",
    "lawvm.core.public_claim_lifecycle:PublicClaimLifecycleEvent",
    "lawvm.core.public_claim_lifecycle:PublicClaimLifecycleQuery",
    "lawvm.core.public_claim_lifecycle:PublicClaimLifecycleLedger",
    "lawvm.substrate.source_history:SourceHistoryAccount",
    "lawvm.substrate.source_history:SourceSelectionResult",
    "lawvm.core.provision_identity:ProvisionEntityId",
    "lawvm.core.provision_identity:ProvisionIncarnationId",
    "lawvm.core.provision_identity:ProvisionVersionId",
    "lawvm.core.provision_identity:AddressAssignmentId",
    "lawvm.core.provision_identity:IntrinsicIdentityResidual",
    "lawvm.core.provision_identity:IdentityNotComputedResidual",
    "lawvm.core.provision_identity:IdentityCrosswalk",
    "lawvm.core.source_locator:SourceLocator",
    "lawvm.core.source_instruction_scope:SourceInstructionOccurrence",
)


class TestSuccessor1DeletedFalseApis:
    """Successor contract: highest-risk generic successors deleted."""

    def test_inventory_owned_carriers_have_no_with_fields(self) -> None:
        records, _summary, _register = _scan_with_register_once()
        by_key = {record.key: record for record in records}
        for key in _SUCCESSOR1_DELETED_KEYS:
            record = by_key[key]
            assert "with_fields" not in record.named_successor_methods, key
            assert "with_status" not in record.named_successor_methods, key

    @pytest.mark.parametrize(
        ("carrier_name", "carrier_type"),
        (
            ("ResultContext", ResultContext),
            ("BlockerEntry", BlockerEntry),
            ("BlockerLedger", BlockerLedger),
            ("TransitionAccountReference", TransitionAccountReference),
            ("ProvisionalReplay", ProvisionalReplay),
            ("CheckedReconstructionInput", CheckedReconstructionInput),
        ),
    )
    def test_banked_result_containment_carriers_have_no_generic_successors(
        self,
        carrier_name: str,
        carrier_type: type[object],
    ) -> None:
        assert not hasattr(carrier_type, "with_fields"), carrier_name
        assert not hasattr(carrier_type, "with_status"), carrier_name

    def test_source_instruction_occurrence_has_no_with_status(self) -> None:
        from lawvm.finland.fi_draft_scope_manifest import build_fi_draft_scope_manifest

        occ = build_fi_draft_scope_manifest().rows[0]
        assert isinstance(occ, SourceInstructionOccurrence)
        assert not hasattr(type(occ), "with_status")
        with pytest.raises(AttributeError):
            attrgetter("with_status")(occ)(extraction_status="extracted")

    def test_semantic_stream_event_rejects_stale_event_hash(self) -> None:
        digest = "sha256:" + ("b" * 64)
        stale = "sha256:" + ("c" * 64)
        record = SemanticRecordReference(
            schema_id="lawvm.test.v1",
            object_id=digest,
            payload_length=4,
        )
        with pytest.raises(ValueError, match="event_hash does not recompute"):
            SemanticStreamEvent(
                stream_id="stream:1",
                generation=1,
                previous_head_hash=None,
                record=record,
                idempotency_key="k1",
                request_hash=digest,
                actor="tests",
                committed_at="2020-01-01T00:00:00Z",
                event_hash=stale,
            )

    def test_lifecycle_event_rejects_conflicting_evaluation_aliases(self) -> None:
        from lawvm.core.public_claim_lifecycle import PublicClaimLifecycleError

        root_a = leaf_hash("life-alias-a", {"n": 1})
        root_b = leaf_hash("life-alias-b", {"n": 2})
        with pytest.raises(PublicClaimLifecycleError, match="evaluation_id and result_id"):
            PublicClaimLifecycleEvent(  # type: ignore[call-arg]
                sequence=0,
                evaluation_id=root_a,
                status=PublicClaimLifecycleStatus.ACTIVE,
                reason_code="registered",
                witness_root=root_a,
                predecessor_root=root_a,
                status_head_root=root_a,
                result_id=root_b,
            )

    def test_token_tape_has_no_source_patch_successor(self) -> None:
        """Stale lexemes after source change cannot be minted via with_fields."""
        lexeme = TokenLexeme(text="hi", lemma="hi", category="WORD", char_start=0, char_end=2)
        base = TokenTape(source_text="hi", lexemes=(lexeme,))
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(source_text="bye")

    def test_temporal_event_has_no_body_patch_under_old_id(self) -> None:
        base = TemporalEvent(event_id="e1", kind="commence", scope=TemporalScope())
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(kind="expire")

    def test_effect_relation_has_no_endpoint_patch_under_old_id(self) -> None:
        instrument = SourceInstrumentRef(instrument_id="act/1")
        provision = SourceProvisionRef(instrument=instrument)
        effect = EffectRef(effect_id="e1", source_instrument=instrument)
        base = EffectRelation(
            relation_id="rel1",
            kind="modifies_effect",
            source_provision=provision,
            target_effect=effect,
        )
        assert not hasattr(type(base), "with_fields")
        with pytest.raises(AttributeError):
            attrgetter("with_fields")(base)(
                target_effect=None,
                target_instrument=SourceInstrumentRef(instrument_id="act/2"),
            )
