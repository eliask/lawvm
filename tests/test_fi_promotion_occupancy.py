"""Per-invocation and guard-liveness pins for FI pre-apply occupancy assessments."""

from dataclasses import replace as dc_replace
import time
from typing import Any, cast

import pytest

from lawvm.core.canonical_intent import (
    ExecutionContract,
    Insert,
    InsertOrder,
    IntentKind,
    NodeTarget,
    OccupancyPolicy,
    Relabel,
    Replace,
    Repeal,
)
from lawvm.core.filter_result import FilterResult
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.occupancy import (
    InvalidOccupancyTransition,
    OccupancyAction,
    OccupancyClass,
    OccupancyTransition,
)
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.write_receipt import receipt_address_string
from lawvm.core.phase_result import Finding
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.provenance import MigrationEvent
from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim
from lawvm.core.promotion_chain_carriers.candidate_set import CandidateRecord
from lawvm.core.promotion_chain_carriers.commitments import (
    PinnedStateCheckpointV2,
    SemanticRegistrySnapshot,
    StableCaptureBoundary,
    TransitionContextDescriptorV2,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
    applicability_extent_commitment,
    elaborated_payload_commitment,
)
from lawvm.core.promotion_chain_carriers.hashing import (
    SCHEMA_PINNED_STATE_CHECKPOINT_V2,
    SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT,
    SCHEMA_TRANSITION_CONTEXT_V2,
    canonical_json_hash,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    SCHEMA_IR_STATE_SNAPSHOT,
    ImmutableIRStateSnapshot,
)
from lawvm.core.promotion_chain_carriers.transition_account import (
    ClosedOperationSubjectRecord,
    ResolverBindingAccountRecord,
    capture_finding_account_projection,
)
from lawvm.core.promotion_chain_carriers.transition_account_validation import (
    AccountLocalLandedEvidence,
    AccountLocalMutationBoundaryEvidence,
    AccountLocalResolverEvidence,
    AccountLocalSubjectPopulation,
    TransitionAccountPreflightResult,
    TransitionAccountPreflightRejectionCode,
    TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0,
    TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0,
    TransitionAccountValidationResultRC0,
    TransitionAccountValidationStatusRC0,
    TransitionSelectionCoordinates,
)
from lawvm.finland import promotion_apply_batch as promotion_apply_batch_module
from lawvm.finland import promotion_shadow_batch as promotion_shadow_batch_module
from lawvm.core.promotion_chain_carriers.types import (
    EffectiveTimeScope,
    PayloadMaterialityKind,
    ProofCheckStatus,
)
from lawvm.core.resolver_binding import ResolverBinding, binding_id_for
from lawvm.core.provenance_graph import ArtifactRef
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.stage_result import CoverageCertificate
from lawvm.finland import promotion_occupancy as promotion_occupancy_module
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    FiPreApplyOccupancyExpectationMismatch,
    apply_resolved_op_with_audit,
    run_fi_promotion_shadow_batch,
)
from lawvm.finland.apply_policy import (
    FiTemporalOccupancyExceptionKind,
    evaluate_fi_occupancy_policy,
)
from lawvm.finland.apply_replay_authorization import (
    WRITE_RECEIPT_VIOLATION_FINDING_CODE,
)
from lawvm.finland.execution_subject_adapter import extract_closed_executable_operation
from lawvm.finland.execution_subject_reconcile import (
    ActionReconciliationError,
    ActionReconciliationRejectionCode,
    FiClaimActionFamily,
)
from lawvm.finland.op_provenance import Parsed
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.ops import AmendmentOp, FailedOp, OpType, ResolvedOp
from lawvm.finland.promotion_occupancy import (
    FI_PROMOTION_RESOLVER_LEGAL_PATH_EQUIVALENCE_RULE_ID,
    FiPreApplyOccupancyAssessment,
    FiPreApplyOccupancyAssessed,
    FiPreApplyOccupancyAssessmentReason,
    FiPreApplyOccupancyAssessmentStatus,
    FiPreApplyOccupancyNotApplicable,
    FiPreApplyOccupancyNotApplicableReason,
    FiPreApplyOccupancyUnresolved,
    FiPreApplyOccupancyUnresolvedReason,
    FiPromotionPreApplyOccupancyInput,
    FiPromotionApplySequencer,
    FiPriorNoopExpectedEffect,
    FiRepealTargetAbsentIdempotentProposition,
    FiResolverLegalPathEquivalenceWitness,
    assess_fi_promotion_preapply_occupancy as _assess_occupancy,
    assess_fi_promotion_preapply_occupancy_at_apply_boundary,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiIdempotentNoWriteObserved,
    FiLandedPathState,
    FiMigrationEventRecord,
    FiMigrationWitnessRecord,
    FiMigrationWitnessDisposition,
    FiOccurrenceProjectionResidual,
    FiOccurrenceProjectionSource,
    FiPromotionApplyExceptionPhase,
    FiPromotionApplyOccurrence,
    FiPromotionApplyTerminalResidual,
    FiPromotionApplyTerminalStatus,
    observe_fi_idempotent_no_write,
)
from lawvm.finland.fi_fi_attribution import build_fi_fi_replay_evidence
from lawvm.finland.promotion_apply_batch import (
    FI_TRANSITION_ACCOUNT_SINGLETON_AUTHORIZED_NOOP_PROFILE_RC0,
    FiAuthorizedNoOpQualificationStatus,
    FiAuthorizedNoOpTransitionAccountQualificationRC0,
    FiPromotionApplyBatchClosed,
    FiPromotionApplyBatchIncomplete,
    FiPromotionApplyBatchRejected,
    FiPromotionBatchAtomicStatus,
    FiPromotionBatchIncompleteReason,
    FiPromotionBatchRejectionCode,
    FiTransitionAccountPreflightChecked,
    finalize_fi_promotion_apply_batch,
    finalize_fi_promotion_transition_preflight,
    validate_fi_promotion_transition_account_rc0,
)
from lawvm.finland.promotion_shadow_batch import (
    FiPromotionShadowApplyBinding,
    FiPromotionShadowDisposition,
    FiPromotionShadowExecuted,
    FiPromotionShadowRejected,
    FiPromotionShadowRejectionCode,
    FiPromotionShadowRequest,
    validate_fi_promotion_shadow_candidate,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.substrate.canonical_json import nfc
from lawvm.substrate.selection import SCHEMA_SELECTION_PROFILE, SelectionProfile

def _address(label: str) -> LegalAddress:
    return LegalAddress(path=(("section", label),))


def _base_rop(
    *,
    op_type: OpType,
    action: StructuralAction,
    payload: IRNode | None,
    op_id: str = "op:fi:occupancy:1",
    target_label: str = "1",
    target_address: LegalAddress | None = None,
) -> ResolvedOp:
    target = target_address or _address(target_label)
    target_label = target.path[-1][1]
    lo = LegalOperation(
        op_id=op_id,
        sequence=0,
        action=action,
        target=target,
        payload=payload,
        source=OperationSource(
            statute_id="1234/2020",
            enacted="2020-01-01",
            effective="2020-02-01",
        ),
        parse_witness=ParseWitness(
            rule_id="fi.section_ref",
            source_span=(0, 1),
        ),
    )
    op = AmendmentOp(
        op_id=op_id,
        op_type=op_type,
        target_unit_kind="section",
        source_statute="1234/2020",
    )
    op.lo = lo
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm=target_label,
        target_chapter=None,
        target_address=target,
    )
    rop._provenance = Parsed(grammar_rule_id="R1")
    return rop


def _replace_rop(
    *,
    text: str = "new",
    op_id: str = "op:fi:occupancy:1",
    target_label: str = "1",
    target_address: LegalAddress | None = None,
) -> ResolvedOp:
    target = target_address or _address(target_label)
    target_label = target.path[-1][1]
    payload = IRNode(kind=IRNodeKind.SECTION, label=target_label, text=text)
    rop = _base_rop(
        op_type=OpType.REPLACE,
        action=StructuralAction.REPLACE,
        payload=payload,
        op_id=op_id,
        target_label=target_label,
        target_address=target,
    )
    rop.intent = cast(
        "Any",
        Replace(
            kind=IntentKind.REPLACE,
            target=NodeTarget(target),
            payload=cast("Any", payload),
            contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
        ),
    )
    return rop


def _insert_rop() -> ResolvedOp:
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    rop = _base_rop(
        op_type=OpType.INSERT,
        action=StructuralAction.INSERT,
        payload=payload,
    )
    rop.intent = cast(
        "Any",
        Insert(
            kind=IntentKind.INSERT,
            target=NodeTarget(_address("1")),
            payload=cast("Any", payload),
            contract=ExecutionContract(
                occupancy=OccupancyPolicy.fresh_insert(),
                insert_order=InsertOrder.SORTED_FAMILY,
            ),
        ),
    )
    return rop


def _repeal_rop() -> ResolvedOp:
    rop = _base_rop(
        op_type=OpType.REPEAL,
        action=StructuralAction.REPEAL,
        payload=None,
    )
    rop.intent = cast(
        "Any",
        Repeal(
            kind=IntentKind.REPEAL,
            target=NodeTarget(_address("1")),
            contract=ExecutionContract(
                occupancy=OccupancyPolicy.repeal_to_tombstone(),
            ),
        ),
    )
    return rop


def _subsection_repeal_rop() -> ResolvedOp:
    target = LegalAddress(
        path=(("section", "1"), ("subsection", "1")),
    )
    rop = _base_rop(
        op_type=OpType.REPEAL,
        action=StructuralAction.REPEAL,
        payload=None,
        op_id="op:fi:occupancy:subsection-repeal",
        target_label="1",
        target_address=target,
    )
    rop.intent = cast(
        "Any",
        Repeal(
            kind=IntentKind.REPEAL,
            target=NodeTarget(target),
            contract=ExecutionContract(
                occupancy=OccupancyPolicy.repeal_to_tombstone(),
            ),
        ),
    )
    return rop


def _relabel_rop() -> ResolvedOp:
    rop = _base_rop(
        op_type=OpType.RENUMBER,
        action=StructuralAction.RENUMBER,
        payload=None,
    )
    destination = _address("2")
    rop._destination_address_override = destination
    rop.intent = cast(
        "Any",
        Relabel(
            kind=IntentKind.RELABEL,
            source=NodeTarget(_address("1")),
            destination=NodeTarget(destination),
            contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
        ),
    )
    return rop


def _state(
    *,
    occupancy: OccupancyClass,
    body_wrapper_label: str | None = None,
) -> ReplayState:
    children: tuple[IRNode, ...] = ()
    if occupancy is not OccupancyClass.ABSENT:
        attrs = {"lawvm_repeal_placeholder": "1"} if occupancy is OccupancyClass.TOMBSTONE else {}
        children = (
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                text="old",
                attrs=attrs,
            ),
        )
    if body_wrapper_label is not None:
        children = (
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                label=body_wrapper_label,
                children=children,
            ),
        )
    return ReplayState(IRNode(kind=IRNodeKind.BODY, children=children))


def _promotion_input(
    rop,
    family: FiClaimActionFamily,
    *,
    resolver_target_path: tuple[tuple[str, str], ...] | None = None,
) -> FiPromotionPreApplyOccupancyInput:
    closed = extract_closed_executable_operation(rop)
    target_path = cast(
        "tuple[tuple[str, str], ...]",
        tuple(tuple(pair) for pair in closed["resolved_target"]["address"]["path"]),
    )

    materiality = PayloadMaterialityKind(
        closed["elaboration_bundle"]["payload_materiality_kind"]
    )
    target_label = target_path[-1][1]
    claim = CandidateClaim(
        source_witness_set_id=canonical_json_hash({"fixture": "source"}),
        candidate_set_hash=canonical_json_hash({"fixture": "candidates"}),
        candidate=CandidateRecord(
            candidate_id="candidate:fi:occupancy:1",
            action_family=family.value,
            target_address=target_path,
            target_region=(f"section:{target_label}",),
            payload_materiality_kind=materiality,
            payload_materiality_commitment=elaborated_payload_commitment(closed["elaboration_bundle"]),
            effective_time_scope=EffectiveTimeScope(valid_from="2020-02-01"),
            extent_commitment=applicability_extent_commitment(closed["applicability"]),
            branch_id="actual",
            authority_regime="enacted",
            jurisdiction="fi",
        ),
        parser_lineage_id="parser:fi:test",
        elaborator_lineage_id="elaborator:fi:test",
        lowerer_lineage_id="lowerer:fi:test",
    )
    binding_target_path = resolver_target_path or target_path
    target_text = f"{target_label} §"
    binding_id = binding_id_for(
        op_label=target_text,
        target_text=target_text,
        rung_id="scoped_find",
        target_path=binding_target_path,
    )
    member = ExecutionSubjectMember(
        member_ordinal=0,
        candidate_claim=claim,
        resolver_binding_id=binding_id,
        closed_executable_operation=closed,
    )
    binding = ResolverBinding(
        binding_id=binding_id,
        op_label=target_text,
        target_text=target_text,
        target_path=binding_target_path,
        binding_status="resolved",
        policy_id="fi.default.v1",
        rung_id="scoped_find",
    )
    return FiPromotionPreApplyOccupancyInput(
        member=member,
        resolver_record=ResolverBindingAccountRecord(
            member_ordinal=0,
            subject_leaf_hash=member.member_leaf_hash,
            binding=binding,
        ),
        sequencer=FiPromotionApplySequencer(
            ExecutionSubjectDescriptor(kind=SubjectKind.SINGLE, members=(member,))
        ),
    )


def assess_fi_promotion_preapply_occupancy(
    state: ReplayState,
    rop: ResolvedOp,
    promotion_input: FiPromotionPreApplyOccupancyInput,
):
    """Drive the evidence-only assessor through its apply-boundary token in tests."""

    token = promotion_input.sequencer._claim_at_apply_boundary(
        promotion_input.member
    )
    return _assess_occupancy(
        state, rop, promotion_input, _sequence_token=token
    )


def test_apply_sequencer_mints_actual_invocation_order_and_rejects_duplicates() -> None:
    rop = _replace_rop()
    first = _promotion_input(rop, FiClaimActionFamily.REPLACE).member
    second = ExecutionSubjectMember(
        member_ordinal=1,
        candidate_claim=first.candidate_claim,
        resolver_binding_id=first.resolver_binding_id,
        closed_executable_operation=extract_closed_executable_operation(rop),
    )
    subject = ExecutionSubjectDescriptor(
        kind=SubjectKind.ATOMIC_GROUP,
        members=(first, second),
        atomic_group_id="test:fi:apply-order",
    )
    sequencer = FiPromotionApplySequencer(subject)
    assert sequencer._claim_at_apply_boundary(second).apply_sequence_ordinal == 0
    first_token = sequencer._claim_at_apply_boundary(first)
    assert first_token.apply_sequence_ordinal == 1
    forged = dc_replace(first_token, apply_sequence_ordinal=99)
    with pytest.raises(ValueError, match="not the active sequencer claim"):
        sequencer._validate_active_claim(first, forged)
    sequencer._validate_active_claim(first, first_token)
    with pytest.raises(ValueError, match="already claimed"):
        sequencer._claim_at_apply_boundary(second)


def test_apply_sequencer_rejects_forged_rollback_without_reusing_ordinal() -> None:
    rop = _replace_rop()
    promotion_input = _promotion_input(rop, FiClaimActionFamily.REPLACE)
    sequencer = promotion_input.sequencer
    member = promotion_input.member
    real_token = sequencer._claim_at_apply_boundary(member)
    forged_token = dc_replace(real_token)

    with pytest.raises(ValueError, match="latest un-emitted"):
        sequencer._rollback_failed_assessment(forged_token)

    sequencer._validate_active_claim(member, real_token)
    sequencer._rollback_failed_assessment(real_token)
    reclaimed = sequencer._claim_at_apply_boundary(member)
    assert reclaimed.apply_sequence_ordinal == 0
    assert reclaimed is not real_token


def test_apply_boundary_assessment_owner_closes_and_rolls_back_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    completed_input = _promotion_input(rop, FiClaimActionFamily.REPLACE)

    completed = assess_fi_promotion_preapply_occupancy_at_apply_boundary(
        state,
        rop,
        completed_input,
    )

    assert completed.apply_sequence_ordinal == 0
    with pytest.raises(ValueError, match="already claimed"):
        assess_fi_promotion_preapply_occupancy_at_apply_boundary(
            state,
            rop,
            completed_input,
        )

    retry_input = _promotion_input(rop, FiClaimActionFamily.REPLACE)
    real_assessor = promotion_occupancy_module.assess_fi_promotion_preapply_occupancy

    def fail_before_emission(*_args: Any, **_kwargs: Any):
        raise RuntimeError("synthetic pre-emission failure")

    monkeypatch.setattr(
        promotion_occupancy_module,
        "assess_fi_promotion_preapply_occupancy",
        fail_before_emission,
    )
    with pytest.raises(RuntimeError, match="pre-emission"):
        assess_fi_promotion_preapply_occupancy_at_apply_boundary(
            state,
            rop,
            retry_input,
        )
    monkeypatch.setattr(
        promotion_occupancy_module,
        "assess_fi_promotion_preapply_occupancy",
        real_assessor,
    )

    retried = assess_fi_promotion_preapply_occupancy_at_apply_boundary(
        state,
        rop,
        retry_input,
    )
    assert retried.apply_sequence_ordinal == 0


def test_apply_boundary_reclaims_ordinal_when_assessment_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    promotion_input = _promotion_input(rop, FiClaimActionFamily.REPLACE)

    def fail_assessment(*_args: Any, **_kwargs: Any) -> FiClaimActionFamily:
        raise TypeError("synthetic assessor defect")

    monkeypatch.setattr(
        "lawvm.finland.promotion_occupancy.reconcile_action_family",
        fail_assessment,
    )
    with pytest.raises(TypeError, match="synthetic assessor defect"):
        apply_resolved_op_with_audit(
            ApplyResolvedOpRequest(
                state=state,
                ctx=StatuteContext(
                    id="100/2010",
                    title="Synthetic",
                    base_ir=state.ir,
                    base_xml_bytes=b"<akn/>",
                ),
                rop=rop,
                amendment_id="1234/2020",
                replay_mode="official_consolidation",
                migration_ledger=MigrationLedger(),
                promotion_preapply_occupancy_input=promotion_input,
            ),
            ApplyResolvedOpSinks(
                findings_out=[],
                failed_ops_out=[],
                mutation_events_out=[],
                promotion_preapply_occupancy_assessments_out=[],
                promotion_apply_occurrences_out=[],
            ),
        )
    token = promotion_input.sequencer._claim_at_apply_boundary(
        promotion_input.member
    )
    assert token.apply_sequence_ordinal == 0


def test_replace_live_section_emits_compatible_preapply_assessment() -> None:
    rop = _replace_rop()
    result = assess_fi_promotion_preapply_occupancy(
        _state(occupancy=OccupancyClass.SUBSTANTIVE),
        rop,
        _promotion_input(rop, FiClaimActionFamily.REPLACE),
    )
    assert type(result) is FiPreApplyOccupancyAssessed
    assert result.assessment_status is FiPreApplyOccupancyAssessmentStatus.COMPATIBLE
    assert result.observed_before is OccupancyClass.SUBSTANTIVE
    assert result.predicted_transition is not None
    assert result.phase == "pre_apply_prediction"
    assert result.authorizes_mutation is False


def test_resolver_body_wrapper_path_is_equivalent_to_plain_legal_address() -> None:
    rop = _replace_rop()
    structural_path = (("hcontainer", ""), ("section", "1"))
    result = assess_fi_promotion_preapply_occupancy(
        _state(
            occupancy=OccupancyClass.SUBSTANTIVE,
            body_wrapper_label="",
        ),
        rop,
        _promotion_input(
            rop,
            FiClaimActionFamily.REPLACE,
            resolver_target_path=structural_path,
        ),
    )
    assert type(result) is FiPreApplyOccupancyAssessed
    assert result.target_path == structural_path
    assert result.target_equivalence.resolver_target_path == structural_path
    assert result.target_equivalence.legal_target_path == (("section", "1"),)
    assert result.target_equivalence.normalized_resolver_path == (
        ("section", "1"),
    )
    assert result.target_equivalence.normalization_applied
    assert (
        result.target_equivalence.rule_id
        == FI_PROMOTION_RESOLVER_LEGAL_PATH_EQUIVALENCE_RULE_ID
    )
    assert result.observed_before is OccupancyClass.SUBSTANTIVE


def test_equivalence_witness_reports_normalization_for_identical_wrapped_paths() -> None:
    wrapped = (("hcontainer", ""), ("section", "1"))
    witness = FiResolverLegalPathEquivalenceWitness(
        resolver_target_path=wrapped,
        legal_target_path=wrapped,
    )
    assert witness.normalization_applied
    assert witness.normalized_resolver_path == (("section", "1"),)
    assert witness.normalized_legal_path == (("section", "1"),)


@pytest.mark.parametrize(
    "structural_path",
    [
        (("hcontainer", "named"), ("section", "1")),
        (("chapter", "2"), ("section", "1")),
    ],
)
def test_resolver_path_equivalence_does_not_strip_named_or_legal_scope(
    structural_path: tuple[tuple[str, str], ...],
) -> None:
    rop = _replace_rop()
    result = assess_fi_promotion_preapply_occupancy(
        _state(occupancy=OccupancyClass.SUBSTANTIVE),
        rop,
        _promotion_input(
            rop,
            FiClaimActionFamily.REPLACE,
            resolver_target_path=structural_path,
        ),
    )
    assert type(result) is FiPreApplyOccupancyUnresolved
    assert (
        result.reason
        is FiPreApplyOccupancyUnresolvedReason.RESOLVER_TARGET_DIVERGENT
    )
    assert (
        FI_PROMOTION_RESOLVER_LEGAL_PATH_EQUIVALENCE_RULE_ID
        in result.diagnostic
    )


def test_replace_absent_section_emits_incompatible_assessment_not_silence() -> None:
    rop = _replace_rop()
    result = assess_fi_promotion_preapply_occupancy(
        _state(occupancy=OccupancyClass.ABSENT),
        rop,
        _promotion_input(rop, FiClaimActionFamily.REPLACE),
    )
    assert type(result) is FiPreApplyOccupancyAssessed
    assert (
        result.assessment_status
        is FiPreApplyOccupancyAssessmentStatus.PREDICTED_INCOMPATIBLE
    )
    assert result.predicted_transition is None


def test_base_frame_replace_exception_is_unresolved_not_false_incompatible() -> None:
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="new"),),
    )
    rop = _base_rop(
        op_type=OpType.REPLACE,
        action=StructuralAction.REPLACE,
        payload=payload,
    )
    rop.intent = cast(
        "Any",
        Replace(
            kind=IntentKind.REPLACE,
            target=NodeTarget(_address("1")),
            payload=cast("Any", payload),
            contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
        ),
    )
    result = assess_fi_promotion_preapply_occupancy(
        _state(occupancy=OccupancyClass.ABSENT),
        rop,
        _promotion_input(rop, FiClaimActionFamily.REPLACE),
    )
    assert type(result) is FiPreApplyOccupancyUnresolved
    assert (
        result.reason
        is FiPreApplyOccupancyUnresolvedReason.NAMED_POLICY_EXCEPTION_UNRESOLVED
    )
    assert "replace_installs_base_frame_section" in result.diagnostic

    evaluation = evaluate_fi_occupancy_policy(
        _state(occupancy=OccupancyClass.ABSENT),
        rop,
        rop.intent,
        (("section", "1"),),
        require_exception_closure=True,
    )
    with pytest.raises(ValueError, match="absent occupancy"):
        dc_replace(evaluation, observed=OccupancyClass.SUBSTANTIVE)
    with pytest.raises(ValueError, match="non-empty"):
        dc_replace(evaluation, evaluated_path=())


def test_insert_tombstone_is_unresolved_when_table_and_typed_contract_diverge() -> None:
    rop = _insert_rop()
    result = assess_fi_promotion_preapply_occupancy(
        _state(occupancy=OccupancyClass.TOMBSTONE),
        rop,
        _promotion_input(rop, FiClaimActionFamily.INSERT),
    )
    assert type(result) is FiPreApplyOccupancyUnresolved
    assert result.reason is FiPreApplyOccupancyUnresolvedReason.OCCUPANCY_CONTRACT_DIVERGENT


def test_bounded_insert_without_history_preserves_known_window_evidence() -> None:
    rop = _insert_rop()
    rop._op_source_override = OperationSource(
        statute_id="1234/2020",
        enacted="2020-01-01",
        effective="2020-02-01",
        expires="2020-06-01",
    )
    result = assess_fi_promotion_preapply_occupancy(
        _state(occupancy=OccupancyClass.SUBSTANTIVE),
        rop,
        _promotion_input(rop, FiClaimActionFamily.INSERT),
    )
    assert type(result) is FiPreApplyOccupancyUnresolved
    assert result.incoming_effective == "2020-02-01"
    assert result.incoming_expires == "2020-06-01"
    assert result.policy_rule_id == "temporal_insert_history_unavailable"
    assert result.observed is OccupancyClass.SUBSTANTIVE
    assert result.evaluated_path == (("section", "1"),)
    with pytest.raises(ValueError, match="effective < expires"):
        dc_replace(result, incoming_expires="2020-01-01")

    evaluation = evaluate_fi_occupancy_policy(
        _state(occupancy=OccupancyClass.SUBSTANTIVE),
        rop,
        rop.intent,
        (("section", "1"),),
        replay_history_ops=None,
        require_exception_closure=True,
    )
    with pytest.raises(ValueError, match="effective < expires"):
        dc_replace(evaluation, incoming_expires="2020-01-01")
    with pytest.raises(ValueError, match="canonical ISO date"):
        dc_replace(evaluation, incoming_effective="20200201")


def test_temporal_exception_carrier_retains_variant_and_decisive_expiry() -> None:
    rop = _insert_rop()
    rop._op_source_override = OperationSource(
        statute_id="1234/2020",
        effective="2020-06-01",
        expires="2020-12-01",
    )
    occupant = LegalOperation(
        op_id="occupant",
        sequence=0,
        action=StructuralAction.INSERT,
        target=_address("1"),
        source=OperationSource(
            statute_id="12/2019",
            effective="2020-01-01",
            expires="2020-06-01",
        ),
    )
    evaluation = evaluate_fi_occupancy_policy(
        _state(occupancy=OccupancyClass.SUBSTANTIVE),
        rop,
        rop.intent,
        (("section", "1"),),
        replay_history_ops=(occupant,),
        require_exception_closure=True,
    )
    assert evaluation.temporal_exception_kind is (
        FiTemporalOccupancyExceptionKind.SERIAL_REENACTMENT
    )
    assert evaluation.occupant_expires == "2020-06-01"
    with pytest.raises(ValueError, match="serial-reenactment evidence"):
        dc_replace(evaluation, occupant_expires="")
    with pytest.raises(ValueError, match="canonical ISO date"):
        dc_replace(evaluation, occupant_expires="20200601")
    with pytest.raises(ValueError, match="serial-reenactment evidence"):
        dc_replace(evaluation, occupant_expires="2020-06-02")
    with pytest.raises(ValueError, match="bounded-overlay evidence"):
        dc_replace(
            evaluation,
            temporal_exception_kind=FiTemporalOccupancyExceptionKind.BOUNDED_OVERLAY,
        )


def test_unresolved_carrier_rejects_crossed_reason_rule_and_evidence() -> None:
    rop = _insert_rop()
    rop._op_source_override = OperationSource(
        statute_id="1234/2020",
        enacted="2020-01-01",
        effective="2020-02-01",
        expires="2020-06-01",
    )
    temporal = assess_fi_promotion_preapply_occupancy(
        _state(occupancy=OccupancyClass.SUBSTANTIVE),
        rop,
        _promotion_input(rop, FiClaimActionFamily.INSERT),
    )
    assert type(temporal) is FiPreApplyOccupancyUnresolved
    with pytest.raises(ValueError, match="incoherent rule"):
        dc_replace(temporal, policy_rule_id="invented_rule")
    with pytest.raises(ValueError, match="contract-divergent evidence"):
        dc_replace(
            temporal,
            reason=FiPreApplyOccupancyUnresolvedReason.OCCUPANCY_CONTRACT_DIVERGENT,
        )

    pre_policy = dc_replace(
        temporal,
        reason=FiPreApplyOccupancyUnresolvedReason.RESOLVER_NOT_RESOLVED,
        policy_rule_id="not_evaluated",
        observed=None,
        evaluated_path=None,
        incoming_effective="",
        incoming_expires="",
    )
    with pytest.raises(ValueError, match="explicitly not evaluated"):
        dc_replace(pre_policy, observed=OccupancyClass.ABSENT)
    with pytest.raises(ValueError, match="explicitly not evaluated"):
        dc_replace(pre_policy, policy_rule_id="replace_installs_base_frame_section")


def test_relabel_has_explicit_not_applicable_migration_disposition() -> None:
    rop = _relabel_rop()
    result = assess_fi_promotion_preapply_occupancy(
        _state(occupancy=OccupancyClass.SUBSTANTIVE),
        rop,
        _promotion_input(rop, FiClaimActionFamily.RELABEL),
    )
    assert type(result) is FiPreApplyOccupancyNotApplicable
    assert (
        result.reason
        is FiPreApplyOccupancyNotApplicableReason.RELABEL_OWNED_BY_MIGRATION
    )


def test_checked_and_not_applicable_carriers_reject_incoherent_semantics() -> None:
    rop = _replace_rop()
    checked = assess_fi_promotion_preapply_occupancy(
        _state(occupancy=OccupancyClass.SUBSTANTIVE),
        rop,
        _promotion_input(rop, FiClaimActionFamily.REPLACE),
    )
    assert type(checked) is FiPreApplyOccupancyAssessed
    with pytest.raises(ValueError, match="transition result"):
        dc_replace(
            checked,
            predicted_transition=OccupancyTransition(
                from_state=OccupancyClass.SUBSTANTIVE,
                to_state=OccupancyClass.TOMBSTONE,
                action=OccupancyAction.REPLACE,
            ),
        )
    with pytest.raises(ValueError, match="actually invalid"):
        dc_replace(
            checked,
            predicted_transition=None,
            assessment_status=(
                FiPreApplyOccupancyAssessmentStatus.PREDICTED_INCOMPATIBLE
            ),
            reason=(
                FiPreApplyOccupancyAssessmentReason.PREDICTED_TRANSITION_INCOMPATIBLE
            ),
        )

    relabel = _relabel_rop()
    not_applicable = assess_fi_promotion_preapply_occupancy(
        _state(occupancy=OccupancyClass.SUBSTANTIVE),
        relabel,
        _promotion_input(relabel, FiClaimActionFamily.RELABEL),
    )
    assert type(not_applicable) is FiPreApplyOccupancyNotApplicable
    with pytest.raises(ValueError, match="requires fi.relabel"):
        dc_replace(not_applicable, action_family=FiClaimActionFamily.REPLACE)


def test_resolver_envelope_mismatch_is_typed_unresolved() -> None:
    rop = _replace_rop()
    promotion_input = _promotion_input(rop, FiClaimActionFamily.REPLACE)
    mismatched = FiPromotionPreApplyOccupancyInput(
        member=promotion_input.member,
        resolver_record=ResolverBindingAccountRecord(
            member_ordinal=0,
            subject_leaf_hash=canonical_json_hash({"fixture": "different-member"}),
            binding=promotion_input.resolver_record.binding,
        ),
        sequencer=promotion_input.sequencer,
    )
    result = assess_fi_promotion_preapply_occupancy(
        _state(occupancy=OccupancyClass.SUBSTANTIVE), rop, mismatched
    )
    assert type(result) is FiPreApplyOccupancyUnresolved
    assert result.reason is FiPreApplyOccupancyUnresolvedReason.RESOLVER_ENVELOPE_MISMATCH


def test_reconciliation_diagnostic_is_nfc_normalized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rop = _replace_rop()

    def reject(*_args: Any, **_kwargs: Any) -> FiClaimActionFamily:
        raise ActionReconciliationError(
            ActionReconciliationRejectionCode.ACTION_INTENT_TUPLE_UNKNOWN,
            "decomposed A\u030a source",
        )

    monkeypatch.setattr(
        "lawvm.finland.promotion_occupancy.reconcile_action_family", reject
    )
    result = assess_fi_promotion_preapply_occupancy(
        _state(occupancy=OccupancyClass.SUBSTANTIVE),
        rop,
        _promotion_input(rop, FiClaimActionFamily.REPLACE),
    )
    assert type(result) is FiPreApplyOccupancyUnresolved
    assert result.diagnostic == nfc(result.diagnostic)


def test_full_apply_boundary_logs_one_assessment_before_successful_apply() -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    assessments = []
    occurrences: list[FiPromotionApplyOccurrence] = []
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=StatuteContext(
                id="100/2010",
                title="Synthetic",
                base_ir=state.ir,
                base_xml_bytes=b"<akn/>",
            ),
            rop=rop,
            amendment_id="1234/2020",
            replay_mode="official_consolidation",
            force_apply_pass=False,
            migration_ledger=MigrationLedger(),
            promotion_preapply_occupancy_input=_promotion_input(
                rop, FiClaimActionFamily.REPLACE
            ),
        ),
        ApplyResolvedOpSinks(
            findings_out=[],
            failed_ops_out=[],
            mutation_events_out=[],
            promotion_preapply_occupancy_assessments_out=assessments,
            promotion_apply_occurrences_out=occurrences,
        ),
    )
    assert result.disposition == "APPLIED"
    assert len(assessments) == 1
    assert len(occurrences) == 1
    assert occurrences[0].terminal_status is FiPromotionApplyTerminalStatus.APPLIED
    assert occurrences[0].assessment is assessments[0]
    assert occurrences[0].execution_subject_root == (
        assessments[0].execution_subject_root
    )
    assert occurrences[0].state_identity_changed is True
    assert occurrences[0].landed_write_evidence is not None


def test_fi_fi_evidence_joins_exact_landed_receipt_when_sink_omits_it() -> None:
    _subject, _population, _resolver_evidence, occurrence = _single_batch_inputs()
    assert occurrence.terminal_status is FiPromotionApplyTerminalStatus.APPLIED
    landed = occurrence.landed_write_evidence
    assert landed is not None
    operation = occurrence.operation_frame.legal_operation

    evidence = build_fi_fi_replay_evidence(
        (operation,),
        (),
        promotion_apply_occurrences=(occurrence,),
    )

    projected = evidence.operation_occurrences[0]
    assert projected.operation_id == operation.op_id
    assert projected.terminal_status == "applied"
    assert projected.receipt_rule_ids == landed.receipt.named_rule_ids()
    assert projected.target_paths == tuple(
        dict.fromkeys(
            sorted(
                (
                    tuple(operation.target.path),
                    *(
                        tuple(path)
                        for path in (
                            landed.receipt.bound_target_path,
                            landed.receipt.landed_primary_path,
                            *landed.receipt.declared_footprint(),
                        )
                        if path
                    ),
                )
            )
        )
    )


def test_fi_fi_evidence_rejects_conflicting_landed_promotion_receipt() -> None:
    _subject, _population, _resolver_evidence, occurrence = _single_batch_inputs()
    landed = occurrence.landed_write_evidence
    assert landed is not None
    operation = occurrence.operation_frame.legal_operation
    conflicting = dc_replace(
        landed.receipt,
        helper="synthetic-conflicting-receipt",
    )

    with pytest.raises(ValueError, match="conflicts with the exact landed"):
        build_fi_fi_replay_evidence(
            (operation,),
            (conflicting,),
            promotion_apply_occurrences=(occurrence,),
        )


def test_full_apply_boundary_preserves_preapply_assessment_when_apply_soft_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    assessments = []
    occurrences: list[FiPromotionApplyOccurrence] = []

    def fail_apply(*_args: Any, **_kwargs: Any) -> ReplayState:
        raise RuntimeError("synthetic apply refusal")

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._apply_op_with_attempt_recorder",
        fail_apply,
    )
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=StatuteContext(
                id="100/2010",
                title="Synthetic",
                base_ir=state.ir,
                base_xml_bytes=b"<akn/>",
            ),
            rop=rop,
            amendment_id="1234/2020",
            replay_mode="official_consolidation",
            migration_ledger=MigrationLedger(),
            promotion_preapply_occupancy_input=_promotion_input(
                rop, FiClaimActionFamily.REPLACE
            ),
        ),
        ApplyResolvedOpSinks(
            findings_out=[],
            failed_ops_out=[],
            mutation_events_out=[],
            promotion_preapply_occupancy_assessments_out=assessments,
            promotion_apply_occurrences_out=occurrences,
        ),
    )
    assert result.disposition == "APPLY_FAILED"
    assert len(assessments) == 1
    assert len(occurrences) == 1
    assert occurrences[0].terminal_status is (
        FiPromotionApplyTerminalStatus.APPLY_FAILED
    )
    assert occurrences[0].state_identity_changed is False
    assert occurrences[0].landed_write_evidence is None


def test_full_apply_boundary_records_terminal_exception_before_reraising(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    assessments = []
    occurrences: list[FiPromotionApplyOccurrence] = []

    def fail_loud(*_args: Any, **_kwargs: Any) -> ReplayState:
        raise TypeError("synthetic programming defect")

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._apply_op_with_attempt_recorder",
        fail_loud,
    )
    with pytest.raises(TypeError, match="synthetic programming defect"):
        apply_resolved_op_with_audit(
            ApplyResolvedOpRequest(
                state=state,
                ctx=StatuteContext(
                    id="100/2010",
                    title="Synthetic",
                    base_ir=state.ir,
                    base_xml_bytes=b"<akn/>",
                ),
                rop=rop,
                amendment_id="1234/2020",
                replay_mode="official_consolidation",
                migration_ledger=MigrationLedger(),
                promotion_preapply_occupancy_input=_promotion_input(
                    rop,
                    FiClaimActionFamily.REPLACE,
                ),
            ),
            ApplyResolvedOpSinks(
                findings_out=[],
                failed_ops_out=[],
                mutation_events_out=[],
                promotion_preapply_occupancy_assessments_out=assessments,
                promotion_apply_occurrences_out=occurrences,
            ),
        )
    assert len(assessments) == 1
    assert assessments[0].apply_sequence_ordinal == 0
    assert len(occurrences) == 1
    occurrence = occurrences[0]
    assert occurrence.terminal_status is FiPromotionApplyTerminalStatus.APPLY_EXCEPTION
    assert occurrence.apply_sequence_ordinal == 0
    assert occurrence.after_state is None
    assert occurrence.apply_audit is None
    assert occurrence.state_identity_changed is None
    assert occurrence.landed_write_evidence is None
    assert occurrence.exception_type == "builtins.TypeError"
    assert occurrence.exception_diagnostic == "synthetic programming defect"


def test_post_write_defect_preserves_landed_state_and_exact_pair(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    occurrences: list[FiPromotionApplyOccurrence] = []

    def reject_post_write(*_args: Any, **_kwargs: Any) -> None:
        raise TypeError("synthetic post-write defect")

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._enforce_per_op_apply_authority",
        reject_post_write,
    )
    with pytest.raises(TypeError, match="synthetic post-write defect"):
        apply_resolved_op_with_audit(
            ApplyResolvedOpRequest(
                state=state,
                ctx=StatuteContext(
                    id="100/2010",
                    title="Synthetic",
                    base_ir=state.ir,
                    base_xml_bytes=b"<akn/>",
                ),
                rop=rop,
                amendment_id="1234/2020",
                replay_mode="official_consolidation",
                migration_ledger=MigrationLedger(),
                promotion_preapply_occupancy_input=_promotion_input(
                    rop, FiClaimActionFamily.REPLACE
                ),
            ),
            ApplyResolvedOpSinks(
                findings_out=[],
                failed_ops_out=[],
                mutation_events_out=[],
                promotion_preapply_occupancy_assessments_out=[],
                promotion_apply_occurrences_out=occurrences,
            ),
        )
    assert len(occurrences) == 1
    occurrence = occurrences[0]
    assert occurrence.terminal_status is FiPromotionApplyTerminalStatus.APPLY_EXCEPTION
    assert occurrence.exception_phase is FiPromotionApplyExceptionPhase.POST_WRITE_AUDIT
    assert occurrence.after_state is not None
    assert occurrence.state_identity_changed is True
    assert occurrence.landed_write_evidence is not None
    assert any(finding.blocking for finding in occurrence.findings)


def test_witnessed_migration_is_detached_without_losing_terminal_occurrence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    occurrences: list[FiPromotionApplyOccurrence] = []
    ledger = MigrationLedger()

    def apply_with_migration(
        current: ReplayState, *_args: Any, **kwargs: Any
    ) -> ReplayState:
        current_ledger = kwargs["migration_ledger"]
        assert type(current_ledger) is MigrationLedger
        current_ledger.record_renumber(
            _address("1"),
            _address("2"),
            source_statute="1234/2020",
            witness={"reason": "synthetic", "rule_id": "fi.test.migration"},
        )
        return current.with_ir(
            IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),),
            )
        )

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._apply_op_with_attempt_recorder",
        apply_with_migration,
    )
    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._enforce_per_op_apply_authority",
        lambda *_args, **_kwargs: None,
    )
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=StatuteContext(
                id="100/2010",
                title="Synthetic",
                base_ir=state.ir,
                base_xml_bytes=b"<akn/>",
            ),
            rop=rop,
            amendment_id="1234/2020",
            replay_mode="official_consolidation",
            migration_ledger=ledger,
            promotion_preapply_occupancy_input=_promotion_input(
                rop, FiClaimActionFamily.REPLACE
            ),
        ),
        ApplyResolvedOpSinks(
            findings_out=[],
            failed_ops_out=[],
            mutation_events_out=[],
            promotion_preapply_occupancy_assessments_out=[],
            promotion_apply_occurrences_out=occurrences,
        ),
    )
    assert result.disposition == "APPLIED"
    assert len(occurrences) == 1
    migration = occurrences[0].migration_events[0]
    assert migration.witness.disposition is (
        FiMigrationWitnessDisposition.CANONICAL_STRING_MAP
    )
    assert migration.witness.string_map_entries == (
        ("reason", "synthetic"),
        ("rule_id", "fi.test.migration"),
    )


def test_rich_occurrence_projection_failure_emits_minimal_terminal_residual(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    occurrences: list[FiPromotionApplyOccurrence] = []
    residuals: list[FiPromotionApplyTerminalResidual] = []

    def reject_occurrence(*_args: Any, **_kwargs: Any) -> None:
        raise ValueError("synthetic occurrence envelope defect")

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op.FiPromotionApplyOccurrence",
        reject_occurrence,
    )
    with pytest.raises(ValueError, match="synthetic occurrence envelope defect"):
        apply_resolved_op_with_audit(
            ApplyResolvedOpRequest(
                state=state,
                ctx=StatuteContext(
                    id="100/2010",
                    title="Synthetic",
                    base_ir=state.ir,
                    base_xml_bytes=b"<akn/>",
                ),
                rop=rop,
                amendment_id="1234/2020",
                replay_mode="official_consolidation",
                migration_ledger=MigrationLedger(),
                promotion_preapply_occupancy_input=_promotion_input(
                    rop, FiClaimActionFamily.REPLACE
                ),
            ),
            ApplyResolvedOpSinks(
                findings_out=[],
                failed_ops_out=[],
                mutation_events_out=[],
                promotion_preapply_occupancy_assessments_out=[],
                promotion_apply_occurrences_out=occurrences,
                promotion_apply_terminal_residuals_out=residuals,
            ),
        )
    assert occurrences == []
    assert len(residuals) == 1
    assert residuals[0].failure_phase is (
        FiPromotionApplyExceptionPhase.OCCURRENCE_CAPTURE
    )
    assert residuals[0].exception_diagnostic == "synthetic occurrence envelope defect"
    assert residuals[0].original_terminal_phase is None


def test_preapply_operation_capture_failure_emits_terminal_residual(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    occurrences: list[FiPromotionApplyOccurrence] = []
    residuals: list[FiPromotionApplyTerminalResidual] = []

    def reject_capture(*_args: Any, **_kwargs: Any) -> None:
        raise ValueError("synthetic pre-apply capture defect")

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._capture_promotion_operation_frame",
        reject_capture,
    )
    with pytest.raises(ValueError, match="synthetic pre-apply capture defect"):
        apply_resolved_op_with_audit(
            ApplyResolvedOpRequest(
                state=state,
                ctx=StatuteContext(
                    id="100/2010",
                    title="Synthetic",
                    base_ir=state.ir,
                    base_xml_bytes=b"<akn/>",
                ),
                rop=rop,
                amendment_id="1234/2020",
                replay_mode="official_consolidation",
                migration_ledger=MigrationLedger(),
                promotion_preapply_occupancy_input=_promotion_input(
                    rop, FiClaimActionFamily.REPLACE
                ),
            ),
            ApplyResolvedOpSinks(
                findings_out=[],
                failed_ops_out=[],
                mutation_events_out=[],
                promotion_preapply_occupancy_assessments_out=[],
                promotion_apply_occurrences_out=occurrences,
                promotion_apply_terminal_residuals_out=residuals,
            ),
        )
    assert occurrences == []
    assert len(residuals) == 1
    residual = residuals[0]
    assert residual.failure_phase is FiPromotionApplyExceptionPhase.OCCURRENCE_CAPTURE
    assert residual.original_terminal_phase is FiPromotionApplyExceptionPhase.PRE_RETURN
    assert residual.original_exception_diagnostic == "synthetic pre-apply capture defect"


def test_terminal_residual_preserves_original_and_projection_exceptions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    residuals: list[FiPromotionApplyTerminalResidual] = []

    def reject_post_write(*_args: Any, **_kwargs: Any) -> None:
        raise TypeError("original post-write defect")

    def reject_occurrence(*_args: Any, **_kwargs: Any) -> None:
        raise ValueError("secondary occurrence projection defect")

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._enforce_per_op_apply_authority",
        reject_post_write,
    )
    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op.FiPromotionApplyOccurrence",
        reject_occurrence,
    )
    with pytest.raises(TypeError, match="original post-write defect"):
        apply_resolved_op_with_audit(
            ApplyResolvedOpRequest(
                state=state,
                ctx=StatuteContext(
                    id="100/2010",
                    title="Synthetic",
                    base_ir=state.ir,
                    base_xml_bytes=b"<akn/>",
                ),
                rop=rop,
                amendment_id="1234/2020",
                replay_mode="official_consolidation",
                migration_ledger=MigrationLedger(),
                promotion_preapply_occupancy_input=_promotion_input(
                    rop, FiClaimActionFamily.REPLACE
                ),
            ),
            ApplyResolvedOpSinks(
                findings_out=[],
                failed_ops_out=[],
                mutation_events_out=[],
                promotion_preapply_occupancy_assessments_out=[],
                promotion_apply_occurrences_out=[],
                promotion_apply_terminal_residuals_out=residuals,
            ),
        )
    assert len(residuals) == 1
    residual = residuals[0]
    assert residual.failure_phase is FiPromotionApplyExceptionPhase.OCCURRENCE_CAPTURE
    assert residual.exception_type == "builtins.ValueError"
    assert residual.exception_diagnostic == "secondary occurrence projection defect"
    assert residual.original_terminal_phase is (
        FiPromotionApplyExceptionPhase.POST_WRITE_AUDIT
    )
    assert residual.original_exception_type == "builtins.TypeError"
    assert residual.original_exception_diagnostic == "original post-write defect"


def _single_batch_inputs(
    *,
    state: ReplayState | None = None,
    rop: ResolvedOp | None = None,
    family: FiClaimActionFamily = FiClaimActionFamily.REPLACE,
    resolver_target_path: tuple[tuple[str, str], ...] | None = None,
) -> tuple[
    ExecutionSubjectDescriptor,
    AccountLocalSubjectPopulation,
    AccountLocalResolverEvidence,
    FiPromotionApplyOccurrence,
]:
    before = state or _state(occupancy=OccupancyClass.SUBSTANTIVE)
    resolved = rop or _replace_rop()
    promotion_input = _promotion_input(
        resolved,
        family,
        resolver_target_path=resolver_target_path,
    )
    subject = ExecutionSubjectDescriptor(
        kind=SubjectKind.SINGLE,
        members=(promotion_input.member,),
    )
    occurrences: list[FiPromotionApplyOccurrence] = []
    apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=before,
            ctx=StatuteContext(
                id="100/2010",
                title="Synthetic",
                base_ir=before.ir,
                base_xml_bytes=b"<akn/>",
            ),
            rop=resolved,
            amendment_id="1234/2020",
            replay_mode="official_consolidation",
            migration_ledger=MigrationLedger(),
            promotion_preapply_occupancy_input=promotion_input,
        ),
        ApplyResolvedOpSinks(
            findings_out=[],
            failed_ops_out=[],
            mutation_events_out=[],
            promotion_preapply_occupancy_assessments_out=[],
            promotion_apply_occurrences_out=occurrences,
        ),
    )
    member = subject.members[0]
    population_record = ClosedOperationSubjectRecord(
        member_ordinal=member.member_ordinal,
        member_leaf_hash=member.member_leaf_hash,
        candidate_claim_id=member.candidate_claim.candidate_claim_id,
        candidate_id=member.candidate_claim.candidate_id(),
        op_id_trace=member.operation_id(),
        resolver_binding_id=member.resolver_binding_id,
    )
    population = AccountLocalSubjectPopulation(
        dispositions=FilterResult(accepted_items=(population_record,)),
        pending_residual_mirrors=(),
        coverage=CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=1,
            owned=1,
        ),
    )
    resolver_evidence = AccountLocalResolverEvidence(
        resolver_bindings=(promotion_input.resolver_record,)
    )
    return subject, population, resolver_evidence, occurrences[0]


def _single_shadow_request(
    *,
    state: ReplayState | None = None,
    rop: ResolvedOp | None = None,
    family: FiClaimActionFamily = FiClaimActionFamily.REPLACE,
) -> FiPromotionShadowRequest:
    before = state or _state(occupancy=OccupancyClass.SUBSTANTIVE)
    resolved = rop or _replace_rop()
    promotion_input = _promotion_input(resolved, family)
    subject = ExecutionSubjectDescriptor(
        kind=SubjectKind.SINGLE,
        members=(promotion_input.member,),
    )
    member = subject.members[0]
    population = AccountLocalSubjectPopulation(
        dispositions=FilterResult(
            accepted_items=(
                ClosedOperationSubjectRecord(
                    member_ordinal=member.member_ordinal,
                    member_leaf_hash=member.member_leaf_hash,
                    candidate_claim_id=member.candidate_claim.candidate_claim_id,
                    candidate_id=member.candidate_claim.candidate_id(),
                    op_id_trace=member.operation_id(),
                    resolver_binding_id=member.resolver_binding_id,
                ),
            )
        ),
        pending_residual_mirrors=(),
        coverage=CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=1,
            owned=1,
        ),
    )
    return FiPromotionShadowRequest(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=AccountLocalResolverEvidence(
            resolver_bindings=(promotion_input.resolver_record,)
        ),
        ordered_bindings=(
            FiPromotionShadowApplyBinding(
                member=member,
                resolver_record=promotion_input.resolver_record,
                resolved_op=resolved,
            ),
        ),
        starting_state=before,
        context=StatuteContext(
            id="100/2010",
            title="Synthetic",
            base_ir=before.ir,
            base_xml_bytes=b"<akn/>",
        ),
        amendment_id="1234/2020",
        replay_mode="official_consolidation",
    )


def _atomic_shadow_request(
    *,
    first_resolved_op: ResolvedOp | None = None,
    first_family: FiClaimActionFamily = FiClaimActionFamily.REPLACE,
    first_target_label: str = "1",
    first_target_address: LegalAddress | None = None,
    first_executable_payload_label: str | None = None,
    second_target_label: str = "2",
    second_live_label: str | None = None,
    second_resolver_target_label: str | None = None,
    second_resolver_target_path: tuple[tuple[str, str], ...] | None = None,
    second_target_address: LegalAddress | None = None,
) -> FiPromotionShadowRequest:
    second_address = second_target_address or _address(second_target_label)
    second_target_label = second_address.path[-1][1]
    before = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="old one"),
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label=second_live_label or second_target_label,
                    text="old two",
                ),
            ),
        )
    )
    first_rop = first_resolved_op or _replace_rop(
        text="new one",
        op_id="op:fi:atomic-shadow:1",
        target_label=first_target_label,
        target_address=first_target_address or _address(first_target_label),
    )
    if first_executable_payload_label is not None:
        first_rop = dc_replace(
            first_rop,
            muutos_ir=IRNode(
                kind=IRNodeKind.SECTION,
                label=first_executable_payload_label,
                text="executable payload with divergent storage key",
            ),
        )
    second_rop = _replace_rop(
        text="new two",
        op_id="op:fi:atomic-shadow:2",
        target_label=second_target_label,
        target_address=second_address,
    )
    first_base = _promotion_input(first_rop, first_family)
    second_base = _promotion_input(
        second_rop,
        FiClaimActionFamily.REPLACE,
        resolver_target_path=(
            second_resolver_target_path
            or (
                _address(second_resolver_target_label).path
                if second_resolver_target_label is not None
                else None
            )
        ),
    )
    first_member = first_base.member
    second_member = ExecutionSubjectMember(
        member_ordinal=1,
        candidate_claim=second_base.member.candidate_claim,
        resolver_binding_id=second_base.member.resolver_binding_id,
        closed_executable_operation=extract_closed_executable_operation(second_rop),
    )
    subject = ExecutionSubjectDescriptor(
        kind=SubjectKind.ATOMIC_GROUP,
        members=(first_member, second_member),
        atomic_group_id="test:fi:disjoint-shadow-falsifier",
    )
    first_resolver = ResolverBindingAccountRecord(
        member_ordinal=0,
        subject_leaf_hash=first_member.member_leaf_hash,
        binding=first_base.resolver_record.binding,
    )
    second_resolver = ResolverBindingAccountRecord(
        member_ordinal=1,
        subject_leaf_hash=second_member.member_leaf_hash,
        binding=second_base.resolver_record.binding,
    )
    population_records = tuple(
        ClosedOperationSubjectRecord(
            member_ordinal=member.member_ordinal,
            member_leaf_hash=member.member_leaf_hash,
            candidate_claim_id=member.candidate_claim.candidate_claim_id,
            candidate_id=member.candidate_claim.candidate_id(),
            op_id_trace=member.operation_id(),
            resolver_binding_id=member.resolver_binding_id,
        )
        for member in subject.members
    )
    return FiPromotionShadowRequest(
        execution_subject=subject,
        occurrence_population=AccountLocalSubjectPopulation(
            dispositions=FilterResult(accepted_items=population_records),
            pending_residual_mirrors=(),
            coverage=CoverageCertificate(
                unit="account_local_execution_subject_members",
                total=2,
                owned=2,
            ),
        ),
        resolver_evidence=AccountLocalResolverEvidence(
            resolver_bindings=(first_resolver, second_resolver)
        ),
        ordered_bindings=(
            FiPromotionShadowApplyBinding(
                member=first_member,
                resolver_record=first_resolver,
                resolved_op=first_rop,
            ),
            FiPromotionShadowApplyBinding(
                member=second_member,
                resolver_record=second_resolver,
                resolved_op=second_rop,
            ),
        ),
        starting_state=before,
        context=StatuteContext(
            id="100/2010",
            title="Synthetic atomic shadow",
            base_ir=before.ir,
            base_xml_bytes=b"<akn/>",
        ),
        amendment_id="1234/2020",
        replay_mode="official_consolidation",
    )


def _expected_shadow_occupancy(
    request: FiPromotionShadowRequest,
) -> FiPreApplyOccupancyAssessment:
    binding = request.ordered_bindings[0]
    return assess_fi_promotion_preapply_occupancy_at_apply_boundary(
        request.starting_state,
        binding.resolved_op,
        FiPromotionPreApplyOccupancyInput(
            member=binding.member,
            resolver_record=binding.resolver_record,
            sequencer=FiPromotionApplySequencer(request.execution_subject),
        ),
    )


def test_shadow_batch_returns_unpublished_complete_candidate() -> None:
    request = _single_shadow_request()
    original_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=request.starting_state.ir
    ).snapshot_root

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowExecuted
    assert (
        result.disposition
        is FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
    )
    assert type(result.batch_result) is FiPromotionApplyBatchClosed
    assert result.candidate_snapshot is result.batch_result.batch_after
    assert result.candidate_snapshot.snapshot_root != original_root
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=request.starting_state.ir
    ).snapshot_root == original_root
    assert len(result.artifacts.occurrences) == 1
    assert len(result.artifacts.apply_results) == 1
    assert len(result.artifacts.write_receipts) == 1
    assert len(result.artifacts.write_audits) == 1
    apply_result = result.artifacts.apply_results[0]
    assert apply_result.state.revision == request.starting_state.revision + 1
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=apply_result.state.ir
    ) == result.candidate_snapshot
    assert apply_result.audit.op_id == (
        request.ordered_bindings[0].resolved_op.op_id
    )
    assert apply_result.landed_evidence == (
        result.artifacts.occurrences[0].landed_write_evidence
    )
    assert result.artifacts.assessments == tuple(
        occurrence.assessment for occurrence in result.artifacts.occurrences
    )
    assert result.artifacts.mutation_events == tuple(
        event
        for occurrence in result.artifacts.occurrences
        for event in occurrence.mutation_events
    )
    assert result.artifacts.emitted_migration_records == tuple(
        event
        for occurrence in result.artifacts.occurrences
        for event in occurrence.migration_events
    )
    assert result.artifacts.findings == tuple(
        finding
        for occurrence in result.artifacts.occurrences
        for finding in occurrence.findings
    )
    assert result.authorizes_mutation is False
    assert result.publishes_state is False
    assert result.proves_atomic_commit is False


def test_shadow_batch_accounts_whole_section_repeal_candidate() -> None:
    request = _single_shadow_request(
        rop=_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowExecuted
    assert (
        result.disposition
        is FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
    )
    assert type(result.batch_result) is FiPromotionApplyBatchClosed
    assert result.candidate_snapshot is result.batch_result.batch_after
    repealed = result.candidate_snapshot.to_ir_node().children[0]
    assert repealed.kind is IRNodeKind.SECTION
    assert repealed.label == "1"
    assert repealed.attrs.get("lawvm_repeal_placeholder") == "1"
    assert (
        result.batch_result.ordered_occurrences[0].terminal_status
        is FiPromotionApplyTerminalStatus.APPLIED
    )
    assert len(result.artifacts.write_receipts) == 1
    assert len(result.artifacts.write_audits) == 1
    assert len(result.batch_result.mutation_boundary_proofs) == 1
    context, selection = _fi_transition_context(result.batch_result.batch_before)
    validation = validate_fi_promotion_transition_account_rc0(
        execution_subject=request.execution_subject,
        transition_context=context,
        selection=selection,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        closed_batch=result.batch_result,
        validation_profile_id=TRANSITION_ACCOUNT_VALIDATION_PROFILE_RC0,
    )
    assert type(validation) is TransitionAccountValidationResultRC0
    assert (
        validation.validation_status
        is TransitionAccountValidationStatusRC0.VERIFIED
    )
    assert validation.account is not None
    assert (
        validation.account.transition_account_root
        == validation.account.recompute_root()
    )
    assert validation.authorizes_mutation is False


def test_shadow_batch_production_path_accounts_idempotent_repeal_noop() -> None:
    request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    before_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=request.starting_state.ir
    ).snapshot_root

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowExecuted
    assert (
        result.disposition
        is FiPromotionShadowDisposition.ACCOUNTED_NOT_CANDIDATE
    )
    assert result.candidate_snapshot is None
    assert type(result.batch_result) is FiPromotionApplyBatchClosed
    occurrence = result.batch_result.ordered_occurrences[0]
    assert (
        occurrence.terminal_status
        is FiPromotionApplyTerminalStatus.NO_APPLY_PASS
    )
    assert occurrence.after_state is not None
    assert occurrence.after_state.snapshot_root == before_root
    assert result.batch_result.batch_after.snapshot_root == before_root
    assert result.artifacts.write_receipts == ()
    assert result.artifacts.write_audits == ()
    observation = occurrence.idempotent_no_write_observation
    assert type(observation) is FiIdempotentNoWriteObserved
    assert observation.authorizes_mutation is False
    assert observation.member_ordinal == 0
    assert observation.subject_leaf_hash == occurrence.subject_leaf_hash
    assert observation.subject_operation_commitment == (
        occurrence.operation_frame.closed_executable_operation_hash
    )
    assert observation.legal_operation_projection_hash == (
        occurrence.operation_frame.legal_operation_projection_hash
    )
    assert observation.resolver_binding_account_leaf_hash == (
        occurrence.resolver_binding_account_leaf_hash
    )
    proposition = occurrence.prior_noop_proposition
    assert type(proposition) is FiRepealTargetAbsentIdempotentProposition
    assert proposition.authorizes_mutation is False
    assert proposition.proves_preapply_mint_provenance is False
    assert proposition.expected_effect is FiPriorNoopExpectedEffect.ZERO_WRITE
    assert proposition.execution_subject_root == occurrence.execution_subject_root
    assert proposition.member_ordinal == occurrence.member_ordinal
    assert proposition.apply_sequence_ordinal == occurrence.apply_sequence_ordinal
    assert proposition.subject_leaf_hash == occurrence.subject_leaf_hash
    assert proposition.subject_operation_commitment == (
        occurrence.operation_frame.closed_executable_operation_hash
    )
    assert proposition.legal_operation_projection_hash == (
        occurrence.operation_frame.legal_operation_projection_hash
    )
    assert proposition.resolver_binding_account_leaf_hash == (
        occurrence.resolver_binding_account_leaf_hash
    )
    assert proposition.before_state_root == before_root
    assert proposition.expected_after_state_root == before_root
    assert proposition.raw_target_path == observation.target_path
    assert proposition.normalized_target_path == observation.target_path
    assert proposition.raw_parent_path == observation.parent_path
    assert proposition.normalized_parent_path == observation.parent_path
    assert proposition.recompute_root() == proposition.proposition_root
    assert observation.prior_noop_proposition_root == proposition.proposition_root
    assert observation.action is StructuralAction.REPEAL
    assert observation.failure_class.value == "target_absent"
    assert observation.noop_code == "idempotent_repeal_parent_section_absent"
    assert observation.target_path == (
        ("section", "1"),
        ("subsection", "1"),
    )
    assert observation.parent_path == (("section", "1"),)
    assert observation.before_state_root == observation.after_state_root
    assert result.batch_result.idempotent_no_write_observations == (
        observation,
    )
    assert len(result.batch_result.mutation_boundary_proofs) == 1
    boundary_record = result.batch_result.mutation_boundary_proofs[0]
    assert boundary_record.member_ordinal == observation.member_ordinal
    assert boundary_record.subject_leaf_hash == observation.subject_leaf_hash
    assert boundary_record.proof.operation_id == (
        occurrence.operation_frame.legal_operation.op_id
    )
    assert boundary_record.proof.changed_paths == ()
    assert len(occurrence.mutation_events) == 1
    assert occurrence.mutation_events[0].reason_code == observation.noop_code
    assert occurrence.mutation_events[0].parent_path == observation.parent_path

    assert tuple(
        finding.detail.get("reason_code")
        for finding in occurrence.findings
        if finding.kind == "APPLY.OP_SKIPPED_WITNESSED"
    ) == ("idempotent_repeal_parent_section_absent",)
    event = occurrence.mutation_events[0]
    event_tampers = (
        dc_replace(event, source_statute="9999/2099"),
        dc_replace(event, intrinsic_operation_id="foreign-intrinsic-operation"),
        dc_replace(event, operation_parse_witness=None),
    )
    for tampered_event in event_tampers:
        tampered_batch = finalize_fi_promotion_apply_batch(
            execution_subject=request.execution_subject,
            occurrence_population=request.occurrence_population,
            resolver_evidence=request.resolver_evidence,
            expected_batch_before=occurrence.before_state,
            occurrences=(
                dc_replace(
                    occurrence,
                    mutation_events=(tampered_event,),
                ),
            ),
            terminal_residuals=(),
        )
        assert type(tampered_batch) is FiPromotionApplyBatchRejected
        assert tampered_batch.code is (
            FiPromotionBatchRejectionCode
            .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION
        )

    context, selection = _fi_transition_context(result.batch_result.batch_before)
    preflight = finalize_fi_promotion_transition_preflight(
        execution_subject=request.execution_subject,
        transition_context=context,
        selection=selection,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        closed_batch=result.batch_result,
    )
    assert type(preflight) is FiTransitionAccountPreflightChecked
    assert preflight.authorizes_mutation is False
    validation = validate_fi_promotion_transition_account_rc0(
        execution_subject=request.execution_subject,
        transition_context=context,
        selection=selection,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        closed_batch=result.batch_result,
        validation_profile_id=(
            FI_TRANSITION_ACCOUNT_SINGLETON_AUTHORIZED_NOOP_PROFILE_RC0
        ),
    )
    assert (
        type(validation)
        is FiAuthorizedNoOpTransitionAccountQualificationRC0
    )
    assert (
        validation.qualification_status
        is FiAuthorizedNoOpQualificationStatus.VERIFIED
    )
    assert (
        validation.preflight.core_checks.before_state_root
        == validation.preflight.core_checks.after_state_root
    )
    assert result.batch_result.write_receipts == ()
    assert result.batch_result.write_audits == ()
    assert result.batch_result.occupancy_proofs == ()
    assert len(result.batch_result.mutation_boundary_proofs) == 1
    assert len(validation.preflight.authorized_noops) == 1
    authorized_noop = validation.preflight.authorized_noops[0]
    assert authorized_noop.member_ordinal == observation.member_ordinal
    assert authorized_noop.subject_leaf_hash == observation.subject_leaf_hash
    assert authorized_noop.noop.code == observation.noop_code
    assert authorized_noop.authorization_rule_id == proposition.rule_id
    assert authorized_noop.resolver_binding_id == (
        request.execution_subject.members[0].resolver_binding_id
    )
    assert authorized_noop.mutation_boundary_proof_id == (
        boundary_record.proof.proof_id
    )
    assert authorized_noop.occupancy_reason_code == (
        result.batch_result.ordered_occurrences[0].assessment.reason.value
    )
    assert validation.account == preflight.core_checks.provisional_account_value()
    assert (
        validation.account.transition_account_root
        == validation.account.recompute_root()
    )
    assert validation.authorizes_mutation is False
    assert validation.proves_adapter_reconstruction is True
    assert validation.proves_independent_reconstruction is False
    eventless_occurrence = dc_replace(occurrence, mutation_events=())
    with pytest.raises(
        ValueError,
        match="classification proof lanes disagree",
    ):
        dc_replace(
            validation.preflight,
            noop_occurrences=(eventless_occurrence,),
        )
    malformed_event = dc_replace(
        event,
        used_fallback_tags=["bad"],
    )
    malformed_event_occurrence = dc_replace(
        occurrence,
        mutation_events=(malformed_event,),
    )
    with pytest.raises(
        ValueError,
        match="production grammar",
    ):
        dc_replace(
            validation.preflight,
            noop_occurrences=(malformed_event_occurrence,),
        )
    resolver_record = request.resolver_evidence.resolver_bindings[0]
    with pytest.raises(
        ValueError,
        match="ordered execution-subject denominator",
    ):
        dc_replace(
            validation.preflight,
            resolver_evidence=AccountLocalResolverEvidence(
                resolver_bindings=(resolver_record, resolver_record),
            ),
        )

    class AlwaysEqualProfile:
        def __eq__(self, _other: object) -> bool:
            return True

    hostile_profile = validate_fi_promotion_transition_account_rc0(
        execution_subject=request.execution_subject,
        transition_context=context,
        selection=selection,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        closed_batch=result.batch_result,
        validation_profile_id=AlwaysEqualProfile(),  # ty: ignore[invalid-argument-type]
    )
    assert type(hostile_profile) is TransitionAccountPreflightResult
    assert hostile_profile.rejection.code is (
        TransitionAccountPreflightRejectionCode.INPUT_SHAPE_INVALID
    )
    assert hostile_profile.rejection.carrier_path == "validation_profile_id"
    foreign_operation_commitment = canonical_json_hash(
        {"foreign": "closed-operation"}
    )
    foreign_projection_hash = canonical_json_hash(
        {"foreign": "legal-operation-projection"}
    )
    foreign_resolver_leaf = canonical_json_hash(
        {"foreign": "resolver-account"}
    )
    foreign_target = (("section", "9"), ("subsection", "2"))
    foreign_proposition = dc_replace(
        proposition,
        subject_operation_commitment=foreign_operation_commitment,
        legal_operation_projection_hash=foreign_projection_hash,
        resolver_binding_account_leaf_hash=foreign_resolver_leaf,
        raw_target_path=foreign_target,
        normalized_target_path=foreign_target,
        raw_parent_path=foreign_target[:-1],
        normalized_parent_path=foreign_target[:-1],
    )
    foreign_observation = dc_replace(
        observation,
        subject_operation_commitment=foreign_operation_commitment,
        legal_operation_projection_hash=foreign_projection_hash,
        resolver_binding_account_leaf_hash=foreign_resolver_leaf,
        prior_noop_proposition_root=foreign_proposition.proposition_root,
        target_path=foreign_target,
        parent_path=foreign_target[:-1],
    )
    foreign_assessment = dc_replace(occurrence.assessment)
    object.__setattr__(
        foreign_assessment,
        "resolver_binding_account_leaf_hash",
        foreign_resolver_leaf,
    )
    object.__setattr__(
        foreign_assessment,
        "prior_noop_proposition",
        foreign_proposition,
    )
    foreign_occurrence = dc_replace(occurrence)
    object.__setattr__(foreign_occurrence, "assessment", foreign_assessment)
    object.__setattr__(
        foreign_occurrence,
        "resolver_binding_account_leaf_hash",
        foreign_resolver_leaf,
    )
    object.__setattr__(
        foreign_occurrence,
        "idempotent_no_write_observation",
        foreign_observation,
    )
    with pytest.raises(
        ValueError,
        match="classification proof lanes disagree",
    ):
        dc_replace(
            validation.preflight,
            noop_occurrences=(foreign_occurrence,),
        )


def test_fi_fi_evidence_promotes_apply_bound_no_write_observation() -> None:
    """The live apply occurrence must feed D5 without receipt inference."""

    from lawvm.finland.fi_fi_attribution import build_fi_fi_replay_evidence

    request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    result = run_fi_promotion_shadow_batch(request)
    assert type(result) is FiPromotionShadowExecuted
    assert type(result.batch_result) is FiPromotionApplyBatchClosed
    occurrence = result.batch_result.ordered_occurrences[0]
    operation = occurrence.operation_frame.legal_operation

    evidence = build_fi_fi_replay_evidence(
        (operation,),
        (),
        promotion_apply_occurrences=(occurrence,),
    )

    assert len(evidence.idempotent_repeat_proofs) == 1
    proof = evidence.idempotent_repeat_proofs[0]
    observation = occurrence.idempotent_no_write_observation
    assert observation is not None
    assert (
        proof.operation_occurrence_id
        == evidence.operation_occurrences[0].operation_occurrence_id
    )
    assert proof.repeat_operation_id == operation.op_id
    assert proof.target_path == observation.target_path
    assert (
        proof.before_state_root
        == proof.after_state_root
        == observation.before_state_root
    )
    assert proof.noop_code == observation.noop_code


def test_apply_batch_rejects_prior_noop_proposition_omission() -> None:
    request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    shadow = run_fi_promotion_shadow_batch(request)
    assert type(shadow) is FiPromotionShadowExecuted
    assert type(shadow.batch_result) is FiPromotionApplyBatchClosed
    occurrence = shadow.batch_result.ordered_occurrences[0]
    assessment = occurrence.assessment
    assert type(assessment) is FiPreApplyOccupancyNotApplicable
    assert assessment.prior_noop_proposition is not None
    omitted = dc_replace(
        occurrence,
        assessment=dc_replace(
            assessment,
            prior_noop_proposition=None,
        ),
        idempotent_no_write_observation=None,
    )
    assert omitted.prior_noop_proposition is None

    result = finalize_fi_promotion_apply_batch(
        execution_subject=request.execution_subject,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(omitted,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode
        .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION
    )
    assert result.carrier_path.endswith(".prior_noop_proposition")


def test_occurrence_rejects_mismatched_prior_noop_proposition_insertion() -> None:
    absent_request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    absent_shadow = run_fi_promotion_shadow_batch(absent_request)
    assert type(absent_shadow) is FiPromotionShadowExecuted
    assert type(absent_shadow.batch_result) is FiPromotionApplyBatchClosed
    prior = absent_shadow.batch_result.ordered_occurrences[
        0
    ].prior_noop_proposition
    assert type(prior) is FiRepealTargetAbsentIdempotentProposition

    _, _, _, present_occurrence = _single_batch_inputs(
        state=_state(occupancy=OccupancyClass.SUBSTANTIVE),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    assessment = present_occurrence.assessment
    assert type(assessment) is FiPreApplyOccupancyNotApplicable
    assert assessment.prior_noop_proposition is None
    inserted_assessment = dc_replace(
        assessment,
        prior_noop_proposition=prior,
    )
    with pytest.raises(
        ValueError,
        match="occurrence pre-apply frame",
    ):
        dc_replace(
            present_occurrence,
            assessment=inserted_assessment,
        )


def test_prior_noop_proposition_rejects_wrong_typed_cell_and_paths() -> None:
    request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    shadow = run_fi_promotion_shadow_batch(request)
    assert type(shadow) is FiPromotionShadowExecuted
    assert type(shadow.batch_result) is FiPromotionApplyBatchClosed
    proposition = shadow.batch_result.ordered_occurrences[
        0
    ].prior_noop_proposition
    assert type(proposition) is FiRepealTargetAbsentIdempotentProposition

    with pytest.raises(ValueError, match="θ cell"):
        dc_replace(proposition, noop_code="self_relabel_noop")
    with pytest.raises(ValueError, match="paths"):
        dc_replace(
            proposition,
            raw_parent_path=(("section", "2"),),
        )
    with pytest.raises(ValueError, match="paths"):
        dc_replace(
            proposition,
            normalized_target_path=(
                ("section", "2"),
                ("subsection", "1"),
            ),
        )
    with pytest.raises(ValueError, match="ZERO_WRITE"):
        dc_replace(
            proposition,
            expected_effect=cast("Any", "zero_write"),
        )
    with pytest.raises(TypeError, match="init=False"):
        dc_replace(
            proposition,
            rule_id="fi.totalization.some_other_policy.v1",
        )


@pytest.mark.parametrize(
    ("changes", "error_match"),
    (
        (
            {
                "subject_operation_commitment": canonical_json_hash(
                    {"wrong": "op"}
                )
            },
            "occurrence pre-apply frame",
        ),
        (
            {
                "legal_operation_projection_hash": canonical_json_hash(
                    {"wrong": "legal-op"}
                )
            },
            "occurrence pre-apply frame",
        ),
        (
            {
                "before_state_root": canonical_json_hash(
                    {"wrong": "checkpoint"}
                ),
                "expected_after_state_root": canonical_json_hash(
                    {"wrong": "checkpoint"}
                ),
            },
            "occurrence pre-apply frame",
        ),
        (
            {"member_ordinal": 1},
            "prior no-op proposition disagrees",
        ),
        (
            {"apply_sequence_ordinal": 1},
            "prior no-op proposition disagrees",
        ),
        (
            {
                "resolver_binding_account_leaf_hash": canonical_json_hash(
                    {"wrong": "resolver"}
                )
            },
            "prior no-op proposition disagrees",
        ),
    ),
)
def test_prior_noop_proposition_rejects_wrong_member_frame(
    changes: dict[str, object],
    error_match: str,
) -> None:
    request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    shadow = run_fi_promotion_shadow_batch(request)
    assert type(shadow) is FiPromotionShadowExecuted
    assert type(shadow.batch_result) is FiPromotionApplyBatchClosed
    occurrence = shadow.batch_result.ordered_occurrences[0]
    assessment = occurrence.assessment
    assert type(assessment) is FiPreApplyOccupancyNotApplicable
    proposition = assessment.prior_noop_proposition
    assert type(proposition) is FiRepealTargetAbsentIdempotentProposition
    changed = dc_replace(proposition, **changes)

    if changed.member_ordinal != assessment.member_ordinal or (
        changed.apply_sequence_ordinal
        != assessment.apply_sequence_ordinal
    ) or (
        changed.resolver_binding_account_leaf_hash
        != assessment.resolver_binding_account_leaf_hash
    ):
        with pytest.raises(ValueError, match=error_match):
            dc_replace(
                assessment,
                prior_noop_proposition=changed,
            )
        return
    changed_assessment = dc_replace(
        assessment,
        prior_noop_proposition=changed,
    )
    with pytest.raises(ValueError, match=error_match):
        dc_replace(
            occurrence,
            assessment=changed_assessment,
            idempotent_no_write_observation=None,
        )


def test_apply_batch_rejects_stale_prior_noop_proposition_root() -> None:
    request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    shadow = run_fi_promotion_shadow_batch(request)
    assert type(shadow) is FiPromotionShadowExecuted
    assert type(shadow.batch_result) is FiPromotionApplyBatchClosed
    occurrence = shadow.batch_result.ordered_occurrences[0]
    proposition = occurrence.prior_noop_proposition
    assert type(proposition) is FiRepealTargetAbsentIdempotentProposition
    object.__setattr__(
        proposition,
        "proposition_root",
        occurrence.execution_subject_root,
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=request.execution_subject,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is FiPromotionBatchRejectionCode.TERMINAL_IDENTITY_STALE
    assert result.carrier_path == "occurrences[0]"


def test_prior_noop_proposition_is_unavailable_when_parent_is_present() -> None:
    rop = _subsection_repeal_rop()
    promotion_input = _promotion_input(
        rop,
        FiClaimActionFamily.REPEAL,
    )
    assessment = assess_fi_promotion_preapply_occupancy_at_apply_boundary(
        _state(occupancy=OccupancyClass.SUBSTANTIVE),
        rop,
        promotion_input,
    )

    assert type(assessment) is FiPreApplyOccupancyNotApplicable
    assert assessment.prior_noop_proposition is None


def test_prior_noop_proposition_does_not_mint_for_present_wrapped_parent() -> None:
    resolver_path = (
        ("hcontainer", ""),
        ("section", "1"),
        ("subsection", "1"),
    )
    subject, population, resolver_evidence, occurrence = _single_batch_inputs(
        state=_state(
            occupancy=OccupancyClass.SUBSTANTIVE,
            body_wrapper_label="",
        ),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
        resolver_target_path=resolver_path,
    )

    assert occurrence.prior_noop_proposition is None
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )

    # The mutation event claims an idempotent target-absent repeal, but the
    # exact live subject/before-state frame cannot reproduce the required
    # prior proposition for this wrapped-parent shape.  The batch must remain
    # fail-closed rather than manufacture a no-write closure.
    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION
    )
    assert result.carrier_path == "terminals[0].prior_noop_proposition"


def test_prior_noop_proposition_accepts_absent_parent_under_body_wrapper() -> None:
    resolver_path = (
        ("hcontainer", ""),
        ("section", "1"),
        ("subsection", "1"),
    )
    subject, population, resolver_evidence, occurrence = _single_batch_inputs(
        state=_state(
            occupancy=OccupancyClass.ABSENT,
            body_wrapper_label="",
        ),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
        resolver_target_path=resolver_path,
    )

    proposition = occurrence.prior_noop_proposition
    assert type(proposition) is FiRepealTargetAbsentIdempotentProposition
    assert proposition.raw_parent_path == resolver_path[:-1]
    assert proposition.normalized_parent_path == (("section", "1"),)
    assert type(
        occurrence.idempotent_no_write_observation
    ) is FiIdempotentNoWriteObserved
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchClosed
    assert len(result.idempotent_no_write_observations) == 1


@pytest.mark.parametrize(
    ("event_changes",),
    (
        ({"reason_code": "self_relabel_noop"},),
        ({"action": "renumber"},),
        ({"helper": "governed_skip"},),
        ({"resolved_target_path": (("section", "2"), ("subsection", "1"))},),
        ({"parent_path": (("section", "2"),)},),
    ),
)
def test_apply_batch_rejects_tampered_idempotent_no_write_event(
    event_changes: dict[str, object],
) -> None:
    request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    shadow = run_fi_promotion_shadow_batch(request)
    assert type(shadow) is FiPromotionShadowExecuted
    assert type(shadow.batch_result) is FiPromotionApplyBatchClosed
    occurrence = shadow.batch_result.ordered_occurrences[0]
    event = dc_replace(occurrence.mutation_events[0], **event_changes)
    tampered = dc_replace(occurrence, mutation_events=(event,))

    result = finalize_fi_promotion_apply_batch(
        execution_subject=request.execution_subject,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(tampered,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode
        .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION
    )


def test_idempotent_no_write_observation_rejects_wrong_frame_fields() -> None:
    request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    shadow = run_fi_promotion_shadow_batch(request)
    assert type(shadow) is FiPromotionShadowExecuted
    assert type(shadow.batch_result) is FiPromotionApplyBatchClosed
    occurrence = shadow.batch_result.ordered_occurrences[0]
    observation = occurrence.idempotent_no_write_observation
    assert type(observation) is FiIdempotentNoWriteObserved

    with pytest.raises(ValueError, match="exact"):
        dc_replace(observation, action=StructuralAction.RENUMBER)
    with pytest.raises(ValueError, match="unchanged roots"):
        dc_replace(
            observation,
            after_state_root=occurrence.execution_subject_root,
        )
    with pytest.raises(ValueError, match="occurrence frame"):
        dc_replace(
            occurrence,
            idempotent_no_write_observation=dc_replace(
                observation,
                member_ordinal=1,
            ),
        )
    with pytest.raises(ValueError, match="occurrence frame"):
        dc_replace(
            occurrence,
            idempotent_no_write_observation=dc_replace(
                observation,
                resolver_binding_account_leaf_hash=(
                    occurrence.execution_subject_root
                ),
            ),
        )


def test_apply_batch_rejects_removed_idempotent_no_write_observation() -> None:
    request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    shadow = run_fi_promotion_shadow_batch(request)
    assert type(shadow) is FiPromotionShadowExecuted
    assert type(shadow.batch_result) is FiPromotionApplyBatchClosed
    occurrence = shadow.batch_result.ordered_occurrences[0]
    tampered = dc_replace(
        occurrence,
        idempotent_no_write_observation=None,
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=request.execution_subject,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(tampered,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode
        .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION
    )


def test_apply_batch_rejects_no_write_forged_away_from_live_resolver() -> None:
    live_resolver_path = (("section", "2"), ("subsection", "1"))
    subject, population, resolver_evidence, occurrence = _single_batch_inputs(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
        resolver_target_path=live_resolver_path,
    )
    assert type(occurrence.assessment) is FiPreApplyOccupancyUnresolved
    forged_target_path = (("section", "1"), ("subsection", "1"))
    forged_assessment = FiPreApplyOccupancyNotApplicable(
        member_ordinal=occurrence.member_ordinal,
        apply_sequence_ordinal=occurrence.apply_sequence_ordinal,
        execution_subject_root=occurrence.execution_subject_root,
        subject_leaf_hash=occurrence.subject_leaf_hash,
        resolver_binding_account_leaf_hash=(
            occurrence.resolver_binding_account_leaf_hash
        ),
        action_family=FiClaimActionFamily.REPEAL,
        reason=(
            FiPreApplyOccupancyNotApplicableReason
            .TARGET_OUTSIDE_SECTION_SLOT_MODEL
        ),
        target_equivalence=FiResolverLegalPathEquivalenceWitness(
            resolver_target_path=forged_target_path,
            legal_target_path=forged_target_path,
        ),
    )
    forged = dc_replace(occurrence, assessment=forged_assessment)
    assert forged.after_state is not None
    assert type(forged.state_identity_changed) is bool
    observation = observe_fi_idempotent_no_write(
        member_ordinal=forged.member_ordinal,
        subject_leaf_hash=forged.subject_leaf_hash,
        resolver_binding_account_leaf_hash=(
            forged.resolver_binding_account_leaf_hash
        ),
        assessment=forged.assessment,
        resolved_op=forged.resolved_op,
        operation_frame=forged.operation_frame,
        terminal_status=forged.terminal_status,
        before_state=forged.before_state,
        after_state=forged.after_state,
        state_identity_changed=forged.state_identity_changed,
        landed_write_evidence=forged.landed_write_evidence,
        failed_records=forged.failed_records,
        mutation_events=forged.mutation_events,
        migration_events=forged.migration_events,
    )
    assert observation is None

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=forged.before_state,
        occurrences=(forged,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode
        .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION
    )
    assert result.carrier_path.endswith(".prior_noop_proposition")


def test_apply_batch_rejects_no_write_forged_raw_legal_path() -> None:
    request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    shadow = run_fi_promotion_shadow_batch(request)
    assert type(shadow) is FiPromotionShadowExecuted
    assert type(shadow.batch_result) is FiPromotionApplyBatchClosed
    occurrence = shadow.batch_result.ordered_occurrences[0]
    assessment = occurrence.assessment
    assert type(assessment) is FiPreApplyOccupancyNotApplicable
    equivalence = assessment.target_equivalence
    assert equivalence is not None
    forged_assessment = dc_replace(
        assessment,
        target_equivalence=FiResolverLegalPathEquivalenceWitness(
            resolver_target_path=equivalence.resolver_target_path,
            legal_target_path=(
                ("hcontainer", ""),
                *equivalence.legal_target_path,
            ),
        ),
    )
    forged = dc_replace(occurrence, assessment=forged_assessment)
    assert forged.after_state is not None
    assert type(forged.state_identity_changed) is bool
    observation = observe_fi_idempotent_no_write(
        member_ordinal=forged.member_ordinal,
        subject_leaf_hash=forged.subject_leaf_hash,
        resolver_binding_account_leaf_hash=(
            forged.resolver_binding_account_leaf_hash
        ),
        assessment=forged.assessment,
        resolved_op=forged.resolved_op,
        operation_frame=forged.operation_frame,
        terminal_status=forged.terminal_status,
        before_state=forged.before_state,
        after_state=forged.after_state,
        state_identity_changed=forged.state_identity_changed,
        landed_write_evidence=forged.landed_write_evidence,
        failed_records=forged.failed_records,
        mutation_events=forged.mutation_events,
        migration_events=forged.migration_events,
    )
    assert type(observation) is FiIdempotentNoWriteObserved
    forged = dc_replace(
        forged,
        idempotent_no_write_observation=observation,
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=request.execution_subject,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        expected_batch_before=forged.before_state,
        occurrences=(forged,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode
        .IDEMPOTENT_NO_WRITE_EVIDENCE_CONTRADICTION
    )
    assert result.carrier_path.endswith(
        ".assessment.target_equivalence"
    )


def test_apply_batch_rejects_touched_idempotent_no_write_event() -> None:
    request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT),
        rop=_subsection_repeal_rop(),
        family=FiClaimActionFamily.REPEAL,
    )
    shadow = run_fi_promotion_shadow_batch(request)
    assert type(shadow) is FiPromotionShadowExecuted
    assert type(shadow.batch_result) is FiPromotionApplyBatchClosed
    occurrence = shadow.batch_result.ordered_occurrences[0]
    event = occurrence.mutation_events[0]
    assert event.resolved_target_path is not None
    tampered = dc_replace(
        occurrence,
        mutation_events=(
            dc_replace(event, created_paths=(event.resolved_target_path,)),
        ),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=request.execution_subject,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(tampered,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.MUTATION_EVENT_EVIDENCE_CONTRADICTION
    )


def test_shadow_batch_accounts_single_relabel_migration_without_candidate() -> None:
    request = _single_shadow_request(
        rop=_relabel_rop(),
        family=FiClaimActionFamily.RELABEL,
    )
    caller_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=request.starting_state.ir
    ).snapshot_root

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowExecuted
    assert (
        result.disposition
        is FiPromotionShadowDisposition.ACCOUNTED_NOT_CANDIDATE
    )
    assert result.candidate_snapshot is None
    assert type(result.batch_result) is FiPromotionApplyBatchClosed
    assert result.batch_result.batch_before.snapshot_root == caller_root
    assert result.batch_result.batch_after.snapshot_root != caller_root
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=request.starting_state.ir
    ).snapshot_root == caller_root
    occurrence = result.batch_result.ordered_occurrences[0]
    assert (
        occurrence.terminal_status
        is FiPromotionApplyTerminalStatus.APPLIED
    )
    assert len(result.artifacts.write_receipts) == 1
    assert len(result.artifacts.write_audits) == 1
    assert len(result.artifacts.apply_results) == 1
    assert result.artifacts.apply_results[0].migration_events
    assert len(occurrence.migration_events) == 1
    assert occurrence.migration_events == result.artifacts.emitted_migration_records
    migration = occurrence.migration_events[0]
    assert migration.kind == "renumber"
    assert migration.from_address == _address("1")
    assert migration.to_address == _address("2")

    context, selection = _fi_transition_context(result.batch_result.batch_before)
    preflight = finalize_fi_promotion_transition_preflight(
        execution_subject=request.execution_subject,
        transition_context=context,
        selection=selection,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        closed_batch=result.batch_result,
    )
    assert type(preflight) is TransitionAccountPreflightResult
    assert preflight.rejection.code is (
        TransitionAccountPreflightRejectionCode
        .MIGRATION_ACCOUNT_SOURCE_WITNESS_UNAVAILABLE
    )
    assert preflight.authorizes_mutation is False
    assert not hasattr(preflight, "account")


def test_shadow_batch_accounts_occupied_relabel_destination_as_violation() -> None:
    before = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="source section survives",
                ),
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="2",
                    text="occupied destination survives",
                ),
            ),
        )
    )
    request = _single_shadow_request(
        state=before,
        rop=_relabel_rop(),
        family=FiClaimActionFamily.RELABEL,
    )
    caller_snapshot = ImmutableIRStateSnapshot(
        exclusively_owned_root=request.starting_state.ir
    )

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowExecuted
    assert (
        result.disposition
        is FiPromotionShadowDisposition.ACCOUNTED_NOT_CANDIDATE
    )
    assert result.candidate_snapshot is None
    assert type(result.batch_result) is FiPromotionApplyBatchClosed
    batch = result.batch_result
    assert batch.batch_before.snapshot_root == caller_snapshot.snapshot_root
    assert batch.batch_after.snapshot_root == caller_snapshot.snapshot_root
    assert request.starting_state.ir == before.ir
    assert tuple((node.label, node.text) for node in before.ir.children) == (
        ("1", "source section survives"),
        ("2", "occupied destination survives"),
    )
    assert batch.write_receipts == result.artifacts.write_receipts == ()
    assert batch.write_audits == result.artifacts.write_audits == ()
    assert result.artifacts.emitted_migration_records == ()
    assert batch.coverage == CoverageCertificate(
        unit="account_local_execution_subject_members",
        total=1,
        owned=0,
        violation=1,
    )

    occurrence = batch.ordered_occurrences[0]
    assert occurrence.terminal_status is FiPromotionApplyTerminalStatus.APPLY_FAILED
    assert occurrence.state_identity_changed is False
    assert occurrence.landed_write_evidence is None
    assert occurrence.migration_events == ()
    assert len(occurrence.failed_records) == 1
    assert occurrence.failed_records[0].reason_code == "required_renumber_no_write"
    assert len(occurrence.mutation_events) == 1
    event = occurrence.mutation_events[0]
    assert event.helper == "_apply_intent_relabel"
    assert event.outcome == "skipped"
    assert event.resolved_target_path == (("section", "1"),)
    assert event.declared_allowances == ()
    assert (
        event.created_paths
        == event.replaced_paths
        == event.removed_paths
        == event.consumed_paths
        == event.renumbered_paths
        == event.placeholder_created_paths
        == event.placeholder_consumed_paths
        == ()
    )
    assert event.used_fallback_tags == (
        "APPLY.RELABEL_SKIPPED",
        "destination_exists",
    )
    assert event.reason_code == "destination_exists"
    assert event.failure_reason == "destination section 2 already exists"
    assert len(occurrence.findings) == 1
    finding = occurrence.findings[0]
    assert finding.kind == "APPLY.OP_SKIPPED_WITNESSED"
    assert finding.detail["reason_code"] == "destination_exists"
    assert finding.detail["clause_text"] == (
        "relabel source=1 reason_tag=destination_exists"
    )

    context, selection = _fi_transition_context(batch.batch_before)
    preflight = finalize_fi_promotion_transition_preflight(
        execution_subject=request.execution_subject,
        transition_context=context,
        selection=selection,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        closed_batch=batch,
    )
    assert type(preflight) is TransitionAccountPreflightResult
    assert preflight.rejection.code is (
        TransitionAccountPreflightRejectionCode.COVERAGE_POPULATION_MISMATCH
    )
    assert preflight.rejection.carrier_path == "coverage"
    assert preflight.authorizes_mutation is False
    assert not hasattr(preflight, "account")


def test_shadow_batch_rejects_atomic_relabel_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _atomic_shadow_request(
        first_resolved_op=_relabel_rop(),
        first_family=FiClaimActionFamily.RELABEL,
    )
    applied = False

    def should_not_apply(*args: Any, **kwargs: Any) -> None:
        nonlocal applied
        applied = True
        raise AssertionError("atomic relabel reached the shadow apply seam")

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        should_not_apply,
    )

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowRejected
    assert (
        result.code
        is FiPromotionShadowRejectionCode.OPERATION_RECONCILIATION_FAILED
    )
    assert applied is False


def test_shadow_batch_withholds_candidate_for_landed_subsection_repeal() -> None:
    before = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="old subsection",
                        ),
                    ),
                ),
            ),
        )
    )
    result = run_fi_promotion_shadow_batch(
        _single_shadow_request(
            state=before,
            rop=_subsection_repeal_rop(),
            family=FiClaimActionFamily.REPEAL,
        )
    )

    assert type(result) is FiPromotionShadowExecuted
    assert (
        result.disposition
        is FiPromotionShadowDisposition.ACCOUNTED_NOT_CANDIDATE
    )
    assert result.candidate_snapshot is None
    assert type(result.batch_result) is FiPromotionApplyBatchClosed
    assert (
        result.batch_result.ordered_occurrences[0].terminal_status
        is FiPromotionApplyTerminalStatus.APPLIED
    )


def test_shadow_batch_rechecks_single_member_pre_run_occupancy_before_write() -> None:
    request = _single_shadow_request()
    expected = _expected_shadow_occupancy(request)

    result = run_fi_promotion_shadow_batch(
        dc_replace(request, expected_preapply_occupancy=expected)
    )

    assert type(result) is FiPromotionShadowExecuted
    assert (
        result.disposition
        is FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
    )
    assert result.artifacts.assessments == (expected,)
    assert result.artifacts.assessments[0] is not expected
    assert len(result.artifacts.write_receipts) == 1
    assert len(result.artifacts.write_audits) == 1


def test_shadow_batch_occupancy_mismatch_stops_before_any_write_evidence() -> None:
    occupied_request = _single_shadow_request()
    expected = _expected_shadow_occupancy(occupied_request)
    absent_request = _single_shadow_request(
        state=_state(occupancy=OccupancyClass.ABSENT)
    )

    result = run_fi_promotion_shadow_batch(
        dc_replace(
            absent_request,
            expected_preapply_occupancy=expected,
        )
    )

    assert type(result) is FiPromotionShadowExecuted
    assert result.disposition is FiPromotionShadowDisposition.EXECUTION_INTERRUPTED
    assert result.candidate_snapshot is None
    assert len(result.artifacts.assessments) == 1
    assert result.artifacts.assessments[0] != expected
    assert result.artifacts.write_receipts == ()
    assert result.artifacts.write_audits == ()
    assert len(result.execution_failures) == 1
    assert result.execution_failures[0].exception_type == (
        f"{FiPreApplyOccupancyExpectationMismatch.__module__}."
        f"{FiPreApplyOccupancyExpectationMismatch.__qualname__}"
    )


def test_shadow_batch_withholds_candidate_for_post_occurrence_migration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _single_shadow_request()

    def apply_then_append_migration(*args: Any, **kwargs: Any):
        result = apply_resolved_op_with_audit(*args, **kwargs)
        apply_request = args[0]
        ledger = apply_request.migration_ledger
        assert type(ledger) is MigrationLedger
        ledger.record_renumber(
            LegalAddress(path=(("section", "1"),)),
            LegalAddress(
                path=(("section", "1"), ("subsection", "1")),
            ),
            effective="2020-02-01",
            source_statute="1234/2020",
            witness={"rule_id": "test.post_occurrence"},
        )
        return result

    monkeypatch.setattr(
        "lawvm.finland.promotion_shadow_batch.apply_resolved_op_with_audit",
        apply_then_append_migration,
    )

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowExecuted
    assert result.disposition is FiPromotionShadowDisposition.ACCOUNTED_NOT_CANDIDATE
    assert result.candidate_snapshot is None
    assert type(result.batch_result) is FiPromotionApplyBatchClosed
    assert result.batch_result.ordered_occurrences[0].migration_events == ()
    assert len(result.artifacts.emitted_migration_records) == 1


@pytest.mark.parametrize("lane", ["assessments", "mutation_events", "findings"])
def test_shadow_candidate_rejects_aggregate_occurrence_partition_tamper(
    lane: str,
) -> None:
    result = run_fi_promotion_shadow_batch(_single_shadow_request())
    assert type(result) is FiPromotionShadowExecuted
    assert result.candidate_snapshot is not None
    if lane == "assessments":
        artifacts = dc_replace(result.artifacts, assessments=())
    elif lane == "mutation_events":
        assert result.artifacts.mutation_events
        artifacts = dc_replace(result.artifacts, mutation_events=())
    else:
        assert result.artifacts.findings
        artifacts = dc_replace(
            result.artifacts,
            findings=(
                *result.artifacts.findings,
                result.artifacts.findings[0],
            ),
        )
    tampered = dc_replace(result, artifacts=artifacts)

    with pytest.raises(
        ValueError,
        match="aggregate evidence does not exactly partition by occurrence",
    ):
        validate_fi_promotion_shadow_candidate(tampered)


def test_shadow_candidate_rejects_canonical_apply_terminal_tamper() -> None:
    result = run_fi_promotion_shadow_batch(_single_shadow_request())
    assert type(result) is FiPromotionShadowExecuted
    assert len(result.artifacts.apply_results) == 1
    terminal = result.artifacts.apply_results[0]
    tampered_terminal = dc_replace(
        terminal,
        audit=dc_replace(terminal.audit, op_id="tampered-terminal-op"),
    )
    tampered = dc_replace(
        result,
        artifacts=dc_replace(
            result.artifacts,
            apply_results=(tampered_terminal,),
        ),
    )

    with pytest.raises(
        ValueError,
        match="canonical apply terminal differs from its occurrence",
    ):
        validate_fi_promotion_shadow_candidate(tampered)


def test_shadow_candidate_accounts_malformed_terminal_revision() -> None:
    result = run_fi_promotion_shadow_batch(_single_shadow_request())
    assert type(result) is FiPromotionShadowExecuted
    terminal = result.artifacts.apply_results[0]
    malformed_state = dc_replace(
        terminal.state,
        revision="not-an-int",
    )
    malformed = dc_replace(
        result,
        artifacts=dc_replace(
            result.artifacts,
            apply_results=(
                dc_replace(terminal, state=malformed_state),
            ),
        ),
    )

    with pytest.raises(
        ValueError,
        match="canonical apply terminal could not be revalidated",
    ):
        validate_fi_promotion_shadow_candidate(malformed)


def test_shadow_batch_rejects_bad_population_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _single_shadow_request()
    applied = False

    def should_not_apply(*_args: Any, **_kwargs: Any) -> None:
        nonlocal applied
        applied = True

    monkeypatch.setattr(
        "lawvm.finland.promotion_shadow_batch.apply_resolved_op_with_audit",
        should_not_apply,
    )
    bad_population = dc_replace(
        request.occurrence_population,
        coverage=CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=2,
            owned=1,
            residual=1,
        ),
    )
    result = run_fi_promotion_shadow_batch(
        dc_replace(request, occurrence_population=bad_population)
    )

    assert type(result) is FiPromotionShadowRejected
    assert result.code is FiPromotionShadowRejectionCode.PREFLIGHT_ACCOUNTING_REJECTED
    assert result.batch_rejection is not None
    assert applied is False


def test_shadow_batch_rejects_request_amendment_identity_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _single_shadow_request()
    applied = False

    def should_not_apply(*_args: Any, **_kwargs: Any) -> None:
        nonlocal applied
        applied = True

    monkeypatch.setattr(
        "lawvm.finland.promotion_shadow_batch.apply_resolved_op_with_audit",
        should_not_apply,
    )

    result = run_fi_promotion_shadow_batch(
        dc_replace(request, amendment_id="4321/2020")
    )

    assert type(result) is FiPromotionShadowRejected
    assert (
        result.code
        is FiPromotionShadowRejectionCode.AMENDMENT_IDENTITY_MISMATCH
    )
    assert applied is False


def test_shadow_batch_totalizes_malformed_source_carrier_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _single_shadow_request()
    applied = False

    def should_not_apply(*_args: Any, **_kwargs: Any) -> None:
        nonlocal applied
        applied = True

    monkeypatch.setattr(
        "lawvm.finland.promotion_shadow_batch.apply_resolved_op_with_audit",
        should_not_apply,
    )
    binding = request.ordered_bindings[0]
    malformed = dc_replace(binding.resolved_op)
    object.__setattr__(malformed, "_op_source_override", object())

    result = run_fi_promotion_shadow_batch(
        dc_replace(
            request,
            ordered_bindings=(
                dc_replace(binding, resolved_op=malformed),
            ),
        )
    )

    assert type(result) is FiPromotionShadowRejected
    assert (
        result.code
        is FiPromotionShadowRejectionCode.AMENDMENT_IDENTITY_MISMATCH
    )
    assert applied is False


def test_shadow_batch_closes_disjoint_atomic_group_without_claiming_commit() -> None:
    request = _atomic_shadow_request()
    original_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=request.starting_state.ir
    ).snapshot_root

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowExecuted
    assert (
        result.disposition
        is FiPromotionShadowDisposition.RESOLVED_OP_CANDIDATE_COMPLETE
    )
    assert type(result.batch_result) is FiPromotionApplyBatchClosed
    assert len(result.batch_result.ordered_occurrences) == 2
    assert len(result.batch_result.write_receipts) == 2
    assert len(result.batch_result.mutation_boundary_proofs) == 2
    assert (
        result.batch_result.atomic_status
        is FiPromotionBatchAtomicStatus.ALL_MEMBERS_SEQUENTIALLY_ACCOUNTED
    )
    assert result.batch_result.proves_atomic_commit is False
    assert result.proves_atomic_commit is False
    assert result.candidate_snapshot is result.batch_result.batch_after
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=request.starting_state.ir
    ).snapshot_root == original_root

    context, selection = _fi_transition_context(
        result.batch_result.batch_before
    )
    validation = validate_fi_promotion_transition_account_rc0(
        execution_subject=request.execution_subject,
        transition_context=context,
        selection=selection,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        closed_batch=result.batch_result,
        validation_profile_id=(
            TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0
        ),
    )
    assert type(validation) is TransitionAccountValidationResultRC0
    assert (
        validation.validation_status
        is TransitionAccountValidationStatusRC0.VERIFIED
    )
    assert validation.validation_profile_id == (
        TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0
    )
    assert validation.account is not None
    assert (
        validation.account.execution_subject_root
        == request.execution_subject.execution_subject_root
    )
    assert (
        validation.account.transition_account_root
        == validation.account.recompute_root()
    )
    assert (
        validation.validation_result_root
        == validation.recompute_validation_result_root()
    )
    assert validation.authorizes_mutation is False
    assert result.batch_result.proves_atomic_commit is False


def test_ordered_multi_profile_rejects_singleton_without_profile_fallback() -> None:
    request = _single_shadow_request()
    shadow = run_fi_promotion_shadow_batch(request)
    assert type(shadow) is FiPromotionShadowExecuted
    assert type(shadow.batch_result) is FiPromotionApplyBatchClosed
    context, selection = _fi_transition_context(shadow.batch_result.batch_before)

    validation = validate_fi_promotion_transition_account_rc0(
        execution_subject=request.execution_subject,
        transition_context=context,
        selection=selection,
        occurrence_population=request.occurrence_population,
        resolver_evidence=request.resolver_evidence,
        closed_batch=shadow.batch_result,
        validation_profile_id=(
            TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0
        ),
    )

    assert type(validation) is TransitionAccountValidationResultRC0
    assert (
        validation.validation_status
        is TransitionAccountValidationStatusRC0.UNSUPPORTED
    )
    assert validation.account is None
    assert validation.validation_profile_id == (
        TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0
    )
    assert validation.issues[0].carrier_path == "execution_subject.kind"


def test_ordered_multi_wrapper_stops_before_core_validation_on_fi_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    atomic_request = _atomic_shadow_request()
    shadow = run_fi_promotion_shadow_batch(atomic_request)
    assert type(shadow) is FiPromotionShadowExecuted
    assert type(shadow.batch_result) is FiPromotionApplyBatchClosed
    unrelated_subject = _single_shadow_request().execution_subject
    context, selection = _fi_transition_context(shadow.batch_result.batch_before)
    core_called = False

    def should_not_validate(**_kwargs: object) -> None:
        nonlocal core_called
        core_called = True

    monkeypatch.setattr(
        promotion_apply_batch_module,
        "validate_transition_account_rc0",
        should_not_validate,
    )
    result = validate_fi_promotion_transition_account_rc0(
        execution_subject=unrelated_subject,
        transition_context=context,
        selection=selection,
        occurrence_population=atomic_request.occurrence_population,
        resolver_evidence=atomic_request.resolver_evidence,
        closed_batch=shadow.batch_result,
        validation_profile_id=(
            TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0
        ),
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.SUBJECT_ROOT_STALE
    )
    assert core_called is False


def test_ordered_multi_wrapper_rejects_cross_pass_verified_account_drift(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_request = _atomic_shadow_request()
    first_shadow = run_fi_promotion_shadow_batch(first_request)
    assert type(first_shadow) is FiPromotionShadowExecuted
    assert type(first_shadow.batch_result) is FiPromotionApplyBatchClosed
    first_context, first_selection = _fi_transition_context(
        first_shadow.batch_result.batch_before
    )

    other_request = _atomic_shadow_request(second_target_label="3")
    other_shadow = run_fi_promotion_shadow_batch(other_request)
    assert type(other_shadow) is FiPromotionShadowExecuted
    assert type(other_shadow.batch_result) is FiPromotionApplyBatchClosed
    other_context, other_selection = _fi_transition_context(
        other_shadow.batch_result.batch_before
    )
    other_validation = validate_fi_promotion_transition_account_rc0(
        execution_subject=other_request.execution_subject,
        transition_context=other_context,
        selection=other_selection,
        occurrence_population=other_request.occurrence_population,
        resolver_evidence=other_request.resolver_evidence,
        closed_batch=other_shadow.batch_result,
        validation_profile_id=(
            TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0
        ),
    )
    assert type(other_validation) is TransitionAccountValidationResultRC0
    assert (
        other_validation.validation_status
        is TransitionAccountValidationStatusRC0.VERIFIED
    )

    monkeypatch.setattr(
        promotion_apply_batch_module,
        "validate_transition_account_rc0",
        lambda **_kwargs: other_validation,
    )
    result = validate_fi_promotion_transition_account_rc0(
        execution_subject=first_request.execution_subject,
        transition_context=first_context,
        selection=first_selection,
        occurrence_population=first_request.occurrence_population,
        resolver_evidence=first_request.resolver_evidence,
        closed_batch=first_shadow.batch_result,
        validation_profile_id=(
            TRANSITION_ACCOUNT_VALIDATION_ORDERED_MULTI_MEMBER_ALL_WRITE_PROFILE_RC0
        ),
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT
    )
    assert result.rejection.carrier_path == "transition_account"


def test_shadow_batch_rejects_overlapping_atomic_targets_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _atomic_shadow_request(second_target_label="1")
    applied = False

    def should_not_apply(*args: Any, **kwargs: Any) -> None:
        nonlocal applied
        applied = True
        raise AssertionError("overlapping atomic targets reached apply")

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        should_not_apply,
    )

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowRejected
    assert (
        result.code
        is FiPromotionShadowRejectionCode.ATOMIC_TARGET_DISJOINTNESS_UNPROVEN
    )
    assert applied is False
    with pytest.raises(ValueError, match="scoped only to one member"):
        dc_replace(
            request,
            expected_preapply_occupancy=_expected_shadow_occupancy(request),
        )


def test_shadow_batch_rejects_decoy_disjoint_resolver_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _atomic_shadow_request(
        second_target_label="1",
        second_resolver_target_label="2",
    )
    applied = False

    def should_not_apply(*args: Any, **kwargs: Any) -> None:
        nonlocal applied
        applied = True
        raise AssertionError("decoy atomic resolver reached apply")

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        should_not_apply,
    )

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowRejected
    assert (
        result.code
        is FiPromotionShadowRejectionCode.ATOMIC_TARGET_DISJOINTNESS_UNPROVEN
    )
    assert applied is False


def test_shadow_batch_rejects_wrapped_resolver_alias_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _atomic_shadow_request(
        second_target_label="1",
        second_resolver_target_path=(
            ("hcontainer", ""),
            ("section", "1"),
        ),
    )
    applied = False

    def should_not_apply(*args: Any, **kwargs: Any) -> None:
        nonlocal applied
        applied = True
        raise AssertionError("wrapped/plain atomic alias reached apply")

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        should_not_apply,
    )

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowRejected
    assert (
        result.code
        is FiPromotionShadowRejectionCode.ATOMIC_TARGET_DISJOINTNESS_UNPROVEN
    )
    assert applied is False


def test_shadow_batch_rejects_live_fi_section_label_alias_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _atomic_shadow_request(
        first_target_label="1 §",
    )
    applied = False

    def should_not_apply(*args: Any, **kwargs: Any) -> None:
        nonlocal applied
        applied = True
        raise AssertionError("live FI section-label alias reached apply")

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        should_not_apply,
    )

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowRejected
    assert (
        result.code
        is FiPromotionShadowRejectionCode.ATOMIC_TARGET_DISJOINTNESS_UNPROVEN
    )
    assert applied is False


def test_shadow_batch_rejects_executable_payload_key_decoy_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _atomic_shadow_request(first_executable_payload_label="2")
    applied = False

    def should_not_apply(*args: Any, **kwargs: Any) -> None:
        nonlocal applied
        applied = True
        raise AssertionError("payload-key atomic conflict reached apply")

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        should_not_apply,
    )

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowRejected
    assert (
        result.code
        is FiPromotionShadowRejectionCode.ATOMIC_TARGET_DISJOINTNESS_UNPROVEN
    )
    assert applied is False


def test_shadow_batch_rejects_recovery_capable_scoped_member_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _atomic_shadow_request(
        first_target_address=LegalAddress(
            path=(("chapter", "1"), ("section", "1"))
        )
    )
    applied = False

    def should_not_apply(*args: Any, **kwargs: Any) -> None:
        nonlocal applied
        applied = True
        raise AssertionError("recovery-capable atomic member reached apply")

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        should_not_apply,
    )

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowRejected
    assert (
        result.code
        is FiPromotionShadowRejectionCode.ATOMIC_TARGET_DISJOINTNESS_UNPROVEN
    )
    assert applied is False


def test_shadow_batch_rejects_migration_rebasable_group_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = dc_replace(
        _atomic_shadow_request(),
        migration_history_seed=(
            MigrationEvent(
                event_id="migration:test:atomic-shadow-reroute",
                kind="renumber",
                from_address=_address("1"),
                to_address=_address("2"),
                effective="2019-01-01",
                source_statute="9/2019",
                witness={"rule_id": "test.atomic-shadow-reroute"},
            ),
        ),
    )
    applied = False

    def should_not_apply(*args: Any, **kwargs: Any) -> None:
        nonlocal applied
        applied = True
        raise AssertionError("migration-rebasable atomic group reached apply")

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        should_not_apply,
    )

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowRejected
    assert (
        result.code
        is FiPromotionShadowRejectionCode.ATOMIC_TARGET_DISJOINTNESS_UNPROVEN
    )
    assert applied is False


def test_shadow_batch_rejects_atomic_path_hint_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = dc_replace(
        _atomic_shadow_request(),
        path_hint=(("section", "1"),),
    )
    applied = False

    def should_not_apply(*args: Any, **kwargs: Any) -> None:
        nonlocal applied
        applied = True
        raise AssertionError("hint-reroutable atomic group reached apply")

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        should_not_apply,
    )

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowRejected
    assert (
        result.code
        is FiPromotionShadowRejectionCode.ATOMIC_TARGET_DISJOINTNESS_UNPROVEN
    )
    assert applied is False


def test_shadow_batch_rejects_placeholder_shadow_fallback_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _atomic_shadow_request()
    reroutable_state = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    attrs={"lawvm_repeal_placeholder": "1"},
                ),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="old two"),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="9",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="1",
                            text="substantive duplicate",
                        ),
                    ),
                ),
            ),
        )
    )
    request = dc_replace(
        request,
        starting_state=reroutable_state,
        context=dc_replace(request.context, base_ir=reroutable_state.ir),
    )
    applied = False

    def should_not_apply(*args: Any, **kwargs: Any) -> None:
        nonlocal applied
        applied = True
        raise AssertionError("placeholder-shadow fallback reached atomic apply")

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        should_not_apply,
    )

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowRejected
    assert (
        result.code
        is FiPromotionShadowRejectionCode.ATOMIC_TARGET_DISJOINTNESS_UNPROVEN
    )
    assert applied is False


def test_atomic_boundary_disjointness_gate_is_bounded_at_driver_limit() -> None:
    boundaries: list[TreePath] = [
        (("section", f"{index:06d}"),)
        for index in range(100_000, 0, -1)
    ]

    started = time.perf_counter()
    overlaps = promotion_shadow_batch_module._atomic_boundaries_overlap(
        boundaries
    )
    elapsed = time.perf_counter() - started

    assert overlaps is False
    assert elapsed < 3.0
    boundaries.append(
        (("section", "050000"), ("subsection", "1"))
    )
    assert promotion_shadow_batch_module._atomic_boundaries_overlap(boundaries)


def test_shadow_batch_conserves_partial_atomic_execution_without_candidate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _atomic_shadow_request()
    original_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=request.starting_state.ir
    ).snapshot_root
    real_apply = promotion_shadow_batch_module.apply_resolved_op_with_audit

    def interrupt_before_second(request, sinks):
        promotion_input = request.promotion_preapply_occupancy_input
        assert promotion_input is not None
        if promotion_input.member.member_ordinal == 1:
            raise RuntimeError("synthetic second atomic member interruption")
        return real_apply(request, sinks)

    monkeypatch.setattr(
        promotion_shadow_batch_module,
        "apply_resolved_op_with_audit",
        interrupt_before_second,
    )

    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowExecuted
    assert (
        result.disposition
        is FiPromotionShadowDisposition.EXECUTION_INTERRUPTED
    )
    assert type(result.batch_result) is FiPromotionApplyBatchIncomplete
    assert result.batch_result.missing_member_ordinals == (1,)
    assert len(result.artifacts.occurrences) == 1
    assert len(result.artifacts.write_receipts) == 1
    assert len(result.execution_failures) == 1
    assert result.execution_failures[0].member_ordinal == 1
    assert result.candidate_snapshot is None
    assert ImmutableIRStateSnapshot(
        exclusively_owned_root=request.starting_state.ir
    ).snapshot_root == original_root


def test_shadow_batch_accounts_apply_exception_and_withholds_candidate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _single_shadow_request()

    def apply_then_interrupt(*args: Any, **kwargs: Any) -> None:
        apply_resolved_op_with_audit(*args, **kwargs)
        raise RuntimeError("synthetic shadow apply failure")

    monkeypatch.setattr(
        "lawvm.finland.promotion_shadow_batch.apply_resolved_op_with_audit",
        apply_then_interrupt,
    )
    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowExecuted
    assert result.disposition is FiPromotionShadowDisposition.EXECUTION_INTERRUPTED
    assert result.candidate_snapshot is None
    assert len(result.execution_failures) == 1
    assert result.execution_failures[0].diagnostic == "synthetic shadow apply failure"
    assert len(result.artifacts.occurrences) == 1
    assert (
        result.artifacts.occurrences[0].terminal_status
        is FiPromotionApplyTerminalStatus.APPLIED
    )
    assert type(result.batch_result) is FiPromotionApplyBatchClosed


def test_shadow_batch_preserves_partial_sink_evidence_before_occurrence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _single_shadow_request()
    failed = FailedOp(
        amendment_id="1234/2020",
        description="partial failure",
        action_type=OpType.REPLACE,
        reason="raised before occurrence capture",
        target_section="1",
        target_unit_kind="section",
        reason_code="synthetic_partial_sink",
    )
    witness = {"rule_id": "test.partial"}

    def append_partial_sinks_then_raise(
        apply_request: ApplyResolvedOpRequest,
        sinks: ApplyResolvedOpSinks,
    ) -> None:
        assert sinks.failed_ops_out is not None
        assert apply_request.migration_ledger is not None
        sinks.failed_ops_out.append(failed)
        apply_request.migration_ledger.record_renumber(
            LegalAddress(path=(("section", "1"),)),
            LegalAddress(path=(("section", "2"),)),
            effective="2020-02-01",
            source_statute="1234/2020",
            witness=witness,
        )
        raise RuntimeError("partial sink interruption")

    monkeypatch.setattr(
        "lawvm.finland.promotion_shadow_batch.apply_resolved_op_with_audit",
        append_partial_sinks_then_raise,
    )
    result = run_fi_promotion_shadow_batch(request)
    failed.description = "tampered"
    witness["rule_id"] = "tampered"

    assert type(result) is FiPromotionShadowExecuted
    assert result.disposition is FiPromotionShadowDisposition.EXECUTION_INTERRUPTED
    assert result.artifacts.aggregate_failed_records[0].description == "partial failure"
    assert (
        result.artifacts.emitted_migration_records[0].witness.string_map_entries
        == (("rule_id", "test.partial"),)
    )
    assert result.artifacts.projection_residuals == ()


def test_shadow_batch_rejects_operation_projection_mismatch_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _single_shadow_request()
    divergent = _replace_rop(text="different", op_id="op:fi:occupancy:other")
    binding = dc_replace(request.ordered_bindings[0], resolved_op=divergent)
    applied = False

    def should_not_apply(*_args: Any, **_kwargs: Any) -> None:
        nonlocal applied
        applied = True

    monkeypatch.setattr(
        "lawvm.finland.promotion_shadow_batch.apply_resolved_op_with_audit",
        should_not_apply,
    )

    result = run_fi_promotion_shadow_batch(
        dc_replace(request, ordered_bindings=(binding,))
    )

    assert type(result) is FiPromotionShadowRejected
    assert (
        result.code
        is FiPromotionShadowRejectionCode.OPERATION_RECONCILIATION_FAILED
    )
    assert applied is False


def test_shadow_batch_blocking_apply_finding_withholds_candidate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _single_shadow_request()

    def append_blocking_finding(*_args: Any, **kwargs: Any) -> None:
        kwargs["findings_out"].append(
            Finding(
                kind=WRITE_RECEIPT_VIOLATION_FINDING_CODE,
                role="violation",
                stage="apply",
                blocking=True,
                source_statute="1234/2020",
                detail={"message": "synthetic blocking shadow finding"},
            )
        )

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._enforce_per_op_apply_authority",
        append_blocking_finding,
    )
    result = run_fi_promotion_shadow_batch(request)

    assert type(result) is FiPromotionShadowExecuted
    assert result.disposition is FiPromotionShadowDisposition.ACCOUNTED_NOT_CANDIDATE
    assert result.candidate_snapshot is None
    assert type(result.batch_result) is FiPromotionApplyBatchClosed
    assert any(finding.blocking for finding in result.artifacts.findings)


def test_shadow_batch_detaches_migration_seed_witness() -> None:
    request = _single_shadow_request()
    witness = {"rule_id": "test.seed"}
    seed = MigrationEvent(
        event_id="migration:test:seed",
        kind="renumber",
        from_address=LegalAddress(path=(("section", "9"),)),
        to_address=LegalAddress(path=(("section", "10"),)),
        effective="2019-01-01",
        source_statute="9/2019",
        witness=witness,
    )
    result = run_fi_promotion_shadow_batch(
        dc_replace(request, migration_history_seed=(seed,))
    )
    witness["rule_id"] = "tampered"

    assert type(result) is FiPromotionShadowExecuted
    assert result.environment.migration_history_seed[0].witness.string_map_entries == (
        ("rule_id", "test.seed"),
    )
    assert result.environment.proves_full_runner_equivalence is False


def _fi_transition_context(
    before: ImmutableIRStateSnapshot,
) -> tuple[TransitionContextDescriptorV2, TransitionSelectionCoordinates]:
    def ref(artifact_type: str, artifact_id: str, digit: str) -> ArtifactRef:
        return ArtifactRef(
            artifact_type=artifact_type,
            artifact_id=artifact_id,
            content_hash="sha256:" + digit * 64,
        )

    boundary = StableCaptureBoundary()
    account_ref = ref("account_version", "fi:test:account", "1")
    scope_ref = ref("scope_query", "lawvm.scope.all.v1", "2")
    checkpoint = PinnedStateCheckpointV2(
        before_state=before,
        state_namespace_id="fi:test:state:actual",
        head_generation=0,
        work_id="fi:act:test",
        branch_id="actual",
        account_version_ref=account_ref,
        scope_query_ref=scope_ref,
        capture_boundary=boundary,
        as_of="2020-01-01",
    )
    runner_ref = ref("deterministic_runner", "lawvm.apply.v2", "3")
    apply_ref = ref("apply_code", "lawvm.apply.code.v2", "4")
    schema_refs = (
        ref("schema", SCHEMA_TRANSITION_CONTEXT_V2, "5"),
        ref("schema", SCHEMA_IR_STATE_SNAPSHOT, "6"),
        ref("schema", SCHEMA_PINNED_STATE_CHECKPOINT_V2, "7"),
        ref("schema", SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT, "8"),
        ref("schema", SCHEMA_SELECTION_PROFILE, "9"),
    )
    policy_ref = ref("policy", "fi.strict.v2", "a")
    checker_ref = ref("checker", "lawvm.transition-account-checker.v1", "b")
    registry = SemanticRegistrySnapshot(
        refs=(
            runner_ref,
            apply_ref,
            *schema_refs,
            policy_ref,
            checker_ref,
            account_ref,
            scope_ref,
        ),
        capture_boundary=boundary,
    )
    context = TransitionContextDescriptorV2(
        checkpoint=checkpoint,
        deterministic_runner_ref=runner_ref,
        apply_code_ref=apply_ref,
        schema_refs=schema_refs,
        policy_ref=policy_ref,
        checker_ref=checker_ref,
        semantic_registry=registry,
        capture_boundary=boundary,
        temporal_selection_profile=SelectionProfile(
            profile_id="lawvm.selection.in_force.v1",
            effect_date_axis="effective",
            account_axis="in_force",
            branch_axis="main",
            scope_policy="explicit_then_confidence",
            contingency_policy="block_unknown",
            retroactivity_policy="honour_relates_back",
            ultra_activity_policy="none",
        ),
    )
    return context, TransitionSelectionCoordinates(
        work_id=checkpoint.work_id,
        branch_id=checkpoint.branch_id,
        as_of=checkpoint.as_of,
        account_version_ref=checkpoint.account_version_ref,
        scope_query_ref=checkpoint.scope_query_ref,
    )


def _closed_transition_preflight_inputs():
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    batch = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )
    assert type(batch) is FiPromotionApplyBatchClosed
    context, selection = _fi_transition_context(batch.batch_before)
    return subject, population, resolver_evidence, occurrence, batch, context, selection


def test_transition_preflight_advances_only_to_process_local_checked() -> None:
    subject, population, resolver_evidence, _, batch, context, selection = (
        _closed_transition_preflight_inputs()
    )

    result = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=batch,
    )

    assert type(result) is FiTransitionAccountPreflightChecked
    assert not hasattr(result, "proves_context_profile_compatibility")
    assert result.authorizes_mutation is False
    assert result.proves_adapter_reconstruction is True
    assert result.emits_transition_account is False
    assert not hasattr(result, "account")
    assert not hasattr(result, "account_root")
    assert not hasattr(result, "is_valid")
    assert len(batch.occupancy_proofs) == 1
    occupancy = batch.occupancy_proofs[0]
    assert occupancy.member_ordinal == subject.members[0].member_ordinal
    assert occupancy.subject_leaf_hash == subject.members[0].member_leaf_hash
    assert occupancy.disposition is ProofCheckStatus.CLEAN
    assert occupancy.validated_transition is not None
    assert len(batch.accepted_items) == 1
    accepted = batch.accepted_items[0]
    assert accepted.member_ordinal == subject.members[0].member_ordinal
    assert accepted.subject_leaf_hash == subject.members[0].member_leaf_hash
    assert len(batch.mutation_boundary_proofs) == 1
    boundary_proof = batch.mutation_boundary_proofs[0]
    assert boundary_proof.member_ordinal == subject.members[0].member_ordinal
    assert boundary_proof.subject_leaf_hash == subject.members[0].member_leaf_hash
    assert boundary_proof.proof.boundary_proof_status == "proved"
    expected_findings = sorted(
        (
            capture_finding_account_projection(finding)
            for finding in batch.ordered_occurrences[0].findings
        ),
        key=lambda projection: projection.finding_leaf_hash,
    )
    assert batch.findings == tuple(
        projection.finding for projection in expected_findings
    )


def test_apply_batch_rejects_duplicate_occurrence_finding_leaf() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    assert occurrence.findings
    duplicated = dc_replace(
        occurrence,
        findings=(
            *occurrence.findings,
            occurrence.findings[0],
        ),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(duplicated,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is FiPromotionBatchRejectionCode.FINDING_ACCOUNT_CONTRADICTION


def test_transition_preflight_occupancy_guard_is_live_on_real_fi_path() -> None:
    subject, population, resolver_evidence, _, batch, context, selection = (
        _closed_transition_preflight_inputs()
    )
    assessment = batch.ordered_occurrences[0].assessment
    assert type(assessment) is FiPreApplyOccupancyAssessed
    contradictory_assessment = dc_replace(
        assessment,
        action_family=FiClaimActionFamily.INSERT,
        observed_before=OccupancyClass.ABSENT,
        intended_action=OccupancyAction.INSERT,
        predicted_transition=OccupancyTransition(
            from_state=OccupancyClass.ABSENT,
            to_state=OccupancyClass.SUBSTANTIVE,
            action=OccupancyAction.INSERT,
        ),
    )
    contradictory_occurrence = dc_replace(
        batch.ordered_occurrences[0],
        assessment=contradictory_assessment,
    )
    contradictory_batch = dc_replace(
        batch,
        ordered_occurrences=(contradictory_occurrence,),
    )

    result = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=contradictory_batch,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.OCCUPANCY_PROOF_SHAPE_INVALID
    )
    assert contradictory_assessment.action_family is FiClaimActionFamily.INSERT


def test_transition_preflight_blocking_finding_guard_is_live_on_real_fi_path() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    blocking = Finding(
        kind="APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP",
        role="violation",
        stage="apply",
        source_statute="1234/2020",
        blocking=True,
        detail={"marker": "production-path-block"},
    )
    occurrence_with_block = dc_replace(
        occurrence,
        findings=(*occurrence.findings, blocking),
    )
    batch = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence_with_block,),
        terminal_residuals=(),
    )
    assert type(batch) is FiPromotionApplyBatchClosed
    context, selection = _fi_transition_context(batch.batch_before)

    result = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=batch,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.FINDING_BLOCKING_PRESENT
    )
    assert result.rejection.actual_commitment == blocking.kind


def test_transition_preflight_rejects_tampered_retained_accepted_item_without_repair() -> None:
    subject, population, resolver_evidence, _, batch, context, selection = (
        _closed_transition_preflight_inputs()
    )
    accepted = dc_replace(batch.accepted_items[0])
    stale_leaf = "sha256:" + "0" * 64
    object.__setattr__(
        accepted,
        "accepted_account_item_leaf_hash",
        stale_leaf,
    )
    tampered_batch = dc_replace(batch, accepted_items=(accepted,))

    result = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=tampered_batch,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.EXECUTION_SUBJECT_ADAPTER_RECONSTRUCTION_UNPROVEN
    )
    assert accepted.accepted_account_item_leaf_hash == stale_leaf


def test_transition_preflight_rejects_tampered_retained_coverage_without_repair() -> None:
    subject, population, resolver_evidence, _, batch, context, selection = (
        _closed_transition_preflight_inputs()
    )
    tampered_coverage = CoverageCertificate(
        unit=batch.coverage.unit,
        total=batch.coverage.total,
        owned=0,
        benign=batch.coverage.total,
        residual=0,
        violation=0,
        totality_claimed=True,
    )
    tampered_batch = dc_replace(batch, coverage=tampered_coverage)

    result = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=tampered_batch,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.EXECUTION_SUBJECT_ADAPTER_RECONSTRUCTION_UNPROVEN
    )
    assert tampered_batch.coverage == tampered_coverage


@pytest.mark.parametrize("lane_name", ("write_receipts", "write_audits"))
def test_transition_preflight_rejects_tampered_retained_write_lane_without_repair(
    lane_name: str,
) -> None:
    subject, population, resolver_evidence, _, batch, context, selection = (
        _closed_transition_preflight_inputs()
    )
    tampered_batch = dc_replace(batch, **{lane_name: ()})

    result = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=tampered_batch,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.EXECUTION_SUBJECT_ADAPTER_RECONSTRUCTION_UNPROVEN
    )
    assert getattr(tampered_batch, lane_name) == ()


def test_transition_preflight_rejects_tampered_retained_boundary_proof_without_repair() -> None:
    subject, population, resolver_evidence, _, batch, context, selection = (
        _closed_transition_preflight_inputs()
    )
    tampered_batch = dc_replace(batch, mutation_boundary_proofs=())

    result = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=tampered_batch,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.EXECUTION_SUBJECT_ADAPTER_RECONSTRUCTION_UNPROVEN
    )
    assert tampered_batch.mutation_boundary_proofs == ()


def test_transition_preflight_rejects_tampered_retained_finding_lane_without_repair() -> None:
    subject, population, resolver_evidence, _, batch, context, selection = (
        _closed_transition_preflight_inputs()
    )
    assert batch.findings
    tampered_batch = dc_replace(batch, findings=())

    result = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=tampered_batch,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.EXECUTION_SUBJECT_ADAPTER_RECONSTRUCTION_UNPROVEN
    )
    assert tampered_batch.findings == ()


def test_transition_preflight_rejects_live_operation_changed_after_batch_close() -> None:
    subject, population, resolver_evidence, occurrence, batch, context, selection = (
        _closed_transition_preflight_inputs()
    )
    operation = occurrence.resolved_op.op.lo
    assert operation is not None and operation.payload is not None
    occurrence.resolved_op.op.lo = dc_replace(
        operation,
        payload=dc_replace(operation.payload, text="changed after close"),
    )

    result = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=batch,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.EXECUTION_SUBJECT_ADAPTER_RECONSTRUCTION_UNPROVEN
    )


def test_transition_preflight_rejects_alternate_batch_transition() -> None:
    subject, population, resolver_evidence, _, batch, context, selection = (
        _closed_transition_preflight_inputs()
    )
    frame = batch.mutation_boundary_evidence.frames[0]
    forged = dc_replace(
        batch,
        batch_after=batch.batch_before,
        landed_evidence=AccountLocalLandedEvidence(frames=()),
        mutation_boundary_evidence=AccountLocalMutationBoundaryEvidence(
            frames=(dc_replace(frame, after_state=batch.batch_before),)
        ),
    )

    result = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=forged,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.EXECUTION_SUBJECT_ADAPTER_RECONSTRUCTION_UNPROVEN
    )


def test_transition_preflight_detects_operation_change_across_core_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subject, population, resolver_evidence, occurrence, batch, context, selection = (
        _closed_transition_preflight_inputs()
    )
    original = promotion_apply_batch_module.preflight_transition_account_inputs

    def mutate_after_core(**kwargs):
        result = original(**kwargs)
        operation = occurrence.resolved_op.op.lo
        assert operation is not None and operation.payload is not None
        occurrence.resolved_op.op.lo = dc_replace(
            operation,
            payload=dc_replace(operation.payload, text="mixed era"),
        )
        return result

    monkeypatch.setattr(
        promotion_apply_batch_module,
        "preflight_transition_account_inputs",
        mutate_after_core,
    )
    result = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=batch,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert (
        result.rejection.code
        is TransitionAccountPreflightRejectionCode.MIXED_ERA_INPUT
    )


def test_apply_batch_finalizer_closes_real_production_occurrence() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )
    assert type(result) is FiPromotionApplyBatchClosed
    assert result.batch_after is occurrence.after_state
    assert len(result.write_receipts) == 1
    assert len(result.write_audits) == 1
    assert len(result.landed_evidence.frames) == 1
    assert len(result.mutation_boundary_evidence.frames) == 1
    landed_frame = result.landed_evidence.frames[0]
    boundary_frame = result.mutation_boundary_evidence.frames[0]
    assert landed_frame.receipt == result.write_receipts[0]
    assert landed_frame.audit == result.write_audits[0]
    assert landed_frame.before_state == occurrence.before_state
    assert landed_frame.after_state == occurrence.after_state
    assert boundary_frame.member_ordinal == occurrence.member_ordinal
    assert boundary_frame.subject_leaf_hash == occurrence.subject_leaf_hash
    assert boundary_frame.before_state == occurrence.before_state
    assert boundary_frame.after_state == occurrence.after_state
    assert boundary_frame.proves_mutation_boundary is False
    assert (
        occurrence.operation_frame.before_state_root
        == occurrence.before_state.snapshot_root
    )
    assert result.landed_evidence.authorizes_mutation is False
    assert result.landed_evidence.proves_mutation_boundary is False
    assert result.coverage.is_partition()
    assert result.coverage.owned == 1
    assert result.authorizes_mutation is False
    assert result.proves_occupancy_transition is False
    assert result.proves_atomic_commit is False


def test_apply_batch_rejects_occupancy_state_prediction_changed_after_capture() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    assessment = occurrence.assessment
    assert type(assessment) is FiPreApplyOccupancyAssessed
    contradictory = dc_replace(
        assessment,
        observed_before=OccupancyClass.ABSENT,
        predicted_transition=None,
        assessment_status=(
            FiPreApplyOccupancyAssessmentStatus.PREDICTED_INCOMPATIBLE
        ),
        reason=(
            FiPreApplyOccupancyAssessmentReason.PREDICTED_TRANSITION_INCOMPATIBLE
        ),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(dc_replace(occurrence, assessment=contradictory),),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.OCCUPANCY_ASSESSMENT_CONTRADICTION
    )


def test_apply_batch_rejects_occupancy_target_outside_captured_resolver() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    assessment = occurrence.assessment
    assert type(assessment) is FiPreApplyOccupancyAssessed
    other_path = (("section", "2"),)
    contradictory = dc_replace(
        assessment,
        target_path=other_path,
        target_equivalence=FiResolverLegalPathEquivalenceWitness(
            resolver_target_path=other_path,
            legal_target_path=other_path,
        ),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(dc_replace(occurrence, assessment=contradictory),),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.OCCUPANCY_ASSESSMENT_CONTRADICTION
    )


def test_apply_batch_rejects_forged_resolver_legal_target_equivalence() -> None:
    _, _, _, clean_occurrence = _single_batch_inputs()
    clean_assessment = clean_occurrence.assessment
    assert type(clean_assessment) is FiPreApplyOccupancyAssessed
    other_path = (("section", "2"),)
    subject, population, resolver_evidence, occurrence = _single_batch_inputs(
        resolver_target_path=other_path
    )
    forged = dc_replace(
        clean_assessment,
        member_ordinal=occurrence.member_ordinal,
        apply_sequence_ordinal=occurrence.apply_sequence_ordinal,
        execution_subject_root=occurrence.execution_subject_root,
        subject_leaf_hash=occurrence.subject_leaf_hash,
        resolver_binding_account_leaf_hash=(
            occurrence.resolver_binding_account_leaf_hash
        ),
        target_path=other_path,
        target_equivalence=FiResolverLegalPathEquivalenceWitness(
            resolver_target_path=other_path,
            legal_target_path=other_path,
        ),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(dc_replace(occurrence, assessment=forged),),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.OCCUPANCY_ASSESSMENT_CONTRADICTION
    )


def test_apply_batch_rejects_intent_contract_changed_after_capture() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    intent = occurrence.resolved_op.intent
    assert type(intent) is Replace
    occurrence.resolved_op.intent = cast(
        "Any",
        dc_replace(
            intent,
            contract=ExecutionContract(
                occupancy=OccupancyPolicy(
                    primary_expected_from=frozenset(),
                    allowed_from=frozenset({OccupancyClass.SUBSTANTIVE}),
                    result=OccupancyClass.SUBSTANTIVE,
                ),
            ),
        ),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.OCCUPANCY_ASSESSMENT_CONTRADICTION
    )


def test_apply_batch_does_not_treat_policy_exception_as_invalid_transition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()

    def raise_from_policy(*args, **kwargs):
        raise InvalidOccupancyTransition("policy owner defect")

    monkeypatch.setattr(
        promotion_apply_batch_module,
        "evaluate_fi_occupancy_policy",
        raise_from_policy,
    )
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.OCCUPANCY_ASSESSMENT_CONTRADICTION
    )


def test_apply_batch_reconstructs_real_predicted_incompatible_assessment() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs(
        state=_state(occupancy=OccupancyClass.ABSENT)
    )
    assessment = occurrence.assessment
    assert type(assessment) is FiPreApplyOccupancyAssessed
    assert assessment.assessment_status is (
        FiPreApplyOccupancyAssessmentStatus.PREDICTED_INCOMPATIBLE
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchClosed
    assert result.coverage.violation == 1
    assert result.proves_occupancy_transition is False


@pytest.mark.parametrize(
    ("state", "rop", "family", "expected_occupancy"),
    (
        (
            _state(occupancy=OccupancyClass.SUBSTANTIVE),
            _repeal_rop(),
            FiClaimActionFamily.REPEAL,
            OccupancyClass.TOMBSTONE,
        ),
    ),
)
def test_apply_batch_reconstructs_landed_occupancy_for_applied_families(
    state: ReplayState,
    rop: ResolvedOp,
    family: FiClaimActionFamily,
    expected_occupancy: OccupancyClass,
) -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs(
        state=state,
        rop=rop,
        family=family,
    )
    assessment = occurrence.assessment
    assert type(assessment) is FiPreApplyOccupancyAssessed
    assert assessment.predicted_transition is not None
    assert assessment.predicted_transition.to_state is expected_occupancy
    assert occurrence.terminal_status is FiPromotionApplyTerminalStatus.APPLIED

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchClosed
    assert result.proves_occupancy_transition is False


@pytest.mark.parametrize(
    "wrong_target",
    (
        IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            attrs={"lawvm_repeal_placeholder": "1"},
        ),
        IRNode(kind=IRNodeKind.SECTION, label="2", text="matching sibling"),
    ),
)
def test_apply_batch_rejects_landed_target_occupancy_contradiction(
    wrong_target: IRNode,
) -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    evidence = occurrence.landed_write_evidence
    assert evidence is not None
    before_tree = evidence.full_tree_before
    after_tree = evidence.full_tree_after
    assert before_tree is not None
    assert after_tree is not None
    assert wrong_target.label is not None
    forged_after = ImmutableIRStateSnapshot(
        exclusively_owned_root=IRNode(
            kind=IRNodeKind.BODY,
            children=(wrong_target,),
        )
    )
    target_path = (("section", wrong_target.label),)
    before_node = next(
        (
            child
            for child in before_tree.children
            if child.kind is IRNodeKind.SECTION
            and child.label == wrong_target.label
        ),
        None,
    )
    receipt = dc_replace(
        evidence.receipt,
        bound_target_path=target_path,
        landed_primary_path=target_path,
        replaced_paths=(target_path,),
        pre_hashes={
            receipt_address_string(target_path): (
                "" if before_node is None else structural_subtree_hash(before_node)
            )
        },
        post_hashes={
            receipt_address_string(target_path): structural_subtree_hash(wrong_target)
        },
    )
    forged_evidence = dc_replace(
        evidence,
        receipt=receipt,
        audit=build_observed_write_audit(
            before_tree,
            forged_after.to_ir_node(),
            receipt,
        ),
        path_states=(
            FiLandedPathState(
                path=target_path,
                before_node=before_node,
                after_node=wrong_target,
            ),
        ),
        exact_target_state=None,
        full_tree_after=forged_after.to_ir_node(),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(
            dc_replace(
                occurrence,
                after_state=forged_after,
                landed_write_evidence=forged_evidence,
            ),
        ),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.OCCUPANCY_ASSESSMENT_CONTRADICTION
    )
    assert result.carrier_path == "terminals[0].after_state"


def test_apply_batch_marks_changed_state_without_mutation_event_incomplete() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    assert occurrence.mutation_events
    without_events = dc_replace(occurrence, mutation_events=())

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(without_events,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchIncomplete
    assert (
        FiPromotionBatchIncompleteReason.MUTATION_EVENT_EVIDENCE_MISSING
        in result.reasons
    )
    assert result.coverage.owned == 0
    assert result.coverage.residual == 1


def test_apply_batch_accepts_unchanged_terminal_without_mutation_event() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    assert occurrence.apply_audit is not None
    unchanged = dc_replace(
        occurrence,
        terminal_status=FiPromotionApplyTerminalStatus.NO_APPLY_PASS,
        after_state=occurrence.before_state,
        apply_audit=dc_replace(
            occurrence.apply_audit,
            disposition=FiPromotionApplyTerminalStatus.NO_APPLY_PASS,
        ),
        state_identity_changed=False,
        landed_write_evidence=None,
        mutation_events=(),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=unchanged.before_state,
        occurrences=(unchanged,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchClosed
    assert unchanged.idempotent_no_write_observation is None
    assert result.idempotent_no_write_observations == ()
    context, selection = _fi_transition_context(result.batch_before)
    preflight = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=result,
    )
    assert type(preflight) is TransitionAccountPreflightResult
    assert preflight.rejection.code is (
        TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_CLASSIFICATION_UNAVAILABLE
    )
    assert preflight.rejection.carrier_path.endswith(".terminal_status")
    assert preflight.authorizes_mutation is False


def test_apply_batch_marks_touched_event_without_receipt_incomplete() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    assert occurrence.apply_audit is not None
    unchanged = dc_replace(
        occurrence,
        terminal_status=FiPromotionApplyTerminalStatus.NO_APPLY_PASS,
        after_state=occurrence.before_state,
        apply_audit=dc_replace(
            occurrence.apply_audit,
            disposition=FiPromotionApplyTerminalStatus.NO_APPLY_PASS,
        ),
        state_identity_changed=False,
        landed_write_evidence=None,
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=unchanged.before_state,
        occurrences=(unchanged,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchIncomplete
    assert (
        FiPromotionBatchIncompleteReason.MUTATION_EVENT_RECEIPT_PARITY_UNPROVEN
        in result.reasons
    )
    assert result.coverage.residual == 1


def test_apply_batch_rejects_foreign_operation_mutation_event() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    event = occurrence.mutation_events[0]
    foreign = dc_replace(event, op_id="op:fi:foreign")
    tampered = dc_replace(occurrence, mutation_events=(foreign,))

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(tampered,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.MUTATION_EVENT_EVIDENCE_CONTRADICTION
    )


def test_apply_batch_rejects_skipped_mutation_event_with_touched_paths() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    event = dc_replace(occurrence.mutation_events[0], outcome="skipped")
    assert isinstance(event, MutationEvent)
    tampered = dc_replace(occurrence, mutation_events=(event,))

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(tampered,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.MUTATION_EVENT_EVIDENCE_CONTRADICTION
    )


def _without_mutation_event_touches(
    event: MutationEvent,
    *,
    outcome: str,
) -> MutationEvent:
    return dc_replace(
        event,
        outcome=outcome,
        resolved_target_path=None,
        parent_path=None,
        declared_allowances=(),
        consumed_paths=(),
        created_paths=(),
        removed_paths=(),
        replaced_paths=(),
        renumbered_paths=(),
        placeholder_created_paths=(),
        placeholder_consumed_paths=(),
    )


def test_apply_batch_rejects_changed_state_with_empty_applied_event() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    empty_event = _without_mutation_event_touches(
        occurrence.mutation_events[0],
        outcome="applied",
    )
    tampered = dc_replace(occurrence, mutation_events=(empty_event,))

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(tampered,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.MUTATION_EVENT_EVIDENCE_CONTRADICTION
    )


def test_apply_batch_marks_changed_state_with_empty_failed_event_incomplete() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    empty_failed = _without_mutation_event_touches(
        occurrence.mutation_events[0],
        outcome="failed",
    )
    tampered = dc_replace(occurrence, mutation_events=(empty_failed,))

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(tampered,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchIncomplete
    assert result.coverage.residual == 1
    assert (
        FiPromotionBatchIncompleteReason.MUTATION_EVENT_EVIDENCE_MISSING
        in result.reasons
    )


def test_apply_batch_missing_event_does_not_downgrade_failed_occurrence() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    assert occurrence.apply_audit is not None
    failed = dc_replace(
        occurrence,
        terminal_status=FiPromotionApplyTerminalStatus.APPLY_FAILED,
        apply_audit=dc_replace(
            occurrence.apply_audit,
            disposition=FiPromotionApplyTerminalStatus.APPLY_FAILED,
        ),
        mutation_events=(),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(failed,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchIncomplete
    assert result.coverage.violation == 1
    assert result.coverage.residual == 0


def test_apply_batch_rejects_string_backed_mutation_event_path() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    malformed = dc_replace(
        occurrence.mutation_events[0],
        replaced_paths=cast("Any", (("ab",),)),
    )
    tampered = dc_replace(occurrence, mutation_events=(malformed,))

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(tampered,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.MUTATION_EVENT_EVIDENCE_CONTRADICTION
    )


def test_apply_batch_preserves_multiple_mutation_events_in_order() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    first = occurrence.mutation_events[0]
    second = dc_replace(first, helper=f"{first.helper}.second")
    with_two = dc_replace(occurrence, mutation_events=(first, second))

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(with_two,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchClosed
    assert result.ordered_occurrences[0].mutation_events == (first, second)


def _migration_record(
    event_id: str,
    from_label: str,
    to_label: str,
    *,
    source_statute: str = "1234/2020",
    witness: FiMigrationWitnessRecord | None = None,
) -> FiMigrationEventRecord:
    return FiMigrationEventRecord(
        event_id=event_id,
        kind="renumber",
        from_address=_address(from_label),
        to_address=_address(to_label),
        effective="2020-01-01",
        source_statute=source_statute,
        witness=(
            witness
            if witness is not None
            else FiMigrationWitnessRecord(FiMigrationWitnessDisposition.ABSENT)
        ),
    )


def test_apply_batch_preserves_unique_migration_events_in_order() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    section_path = (("section", "1"),)
    first = dc_replace(
        _migration_record("migration:first", "1", "2"),
        from_address=LegalAddress(path=section_path),
        to_address=LegalAddress(
            path=section_path + (("subsection", "1"),),
        ),
    )
    second = dc_replace(
        _migration_record("migration:second", "2", "3"),
        from_address=first.to_address,
        to_address=LegalAddress(
            path=section_path + (("subsection", "2"),),
        ),
    )
    with_migrations = dc_replace(
        occurrence,
        migration_events=(first, second),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(with_migrations,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchClosed
    assert result.ordered_occurrences[0].migration_events == (first, second)


def test_transition_preflight_blocks_nonempty_fi_migration_account_without_source_leaf() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    section_path = (("section", "1"),)
    migration = dc_replace(
        _migration_record("migration:preflight-block", "1", "2"),
        from_address=LegalAddress(path=section_path),
        to_address=LegalAddress(
            path=section_path + (("subsection", "1"),),
        ),
    )
    batch = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(dc_replace(occurrence, migration_events=(migration,)),),
        terminal_residuals=(),
    )
    assert type(batch) is FiPromotionApplyBatchClosed
    context, selection = _fi_transition_context(batch.batch_before)

    result = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=batch,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.MIGRATION_ACCOUNT_SOURCE_WITNESS_UNAVAILABLE
    )
    assert result.rejection.carrier_path.endswith(".migration_events[0]")
    assert result.authorizes_mutation is False
    assert not hasattr(result, "account")


@pytest.mark.parametrize(
    "malformed_lane",
    (
        [],
        type(
            "FalseyMigrationTuple",
            (tuple,),
            {"__bool__": lambda self: False},
        )((_migration_record("migration:falsey", "1", "2"),)),
    ),
    ids=("empty-list", "falsey-nonempty-tuple-subclass"),
)
def test_transition_preflight_rejects_nonexact_fi_migration_lane(
    malformed_lane: object,
) -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    batch = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )
    assert type(batch) is FiPromotionApplyBatchClosed
    object.__setattr__(
        batch.ordered_occurrences[0],
        "migration_events",
        malformed_lane,
    )
    context, selection = _fi_transition_context(batch.batch_before)

    result = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        closed_batch=batch,
    )

    assert type(result) is TransitionAccountPreflightResult
    assert result.rejection.code is (
        TransitionAccountPreflightRejectionCode.EXECUTION_SUBJECT_ADAPTER_RECONSTRUCTION_UNPROVEN
    )
    assert result.rejection.carrier_path == "closed_batch"
    assert result.authorizes_mutation is False


def test_apply_batch_rejects_duplicate_migration_event_id() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    first = _migration_record("migration:duplicate", "1", "2")
    second = _migration_record("migration:duplicate", "2", "3")

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(
            dc_replace(occurrence, migration_events=(first, second)),
        ),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.MIGRATION_EVENT_EVIDENCE_CONTRADICTION
    )


def test_apply_batch_rejects_foreign_migration_source() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    assert occurrence.apply_audit is not None
    foreign = _migration_record(
        "migration:foreign",
        "1",
        "2",
        source_statute="999/2020",
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(
            dc_replace(
                occurrence,
                apply_audit=dc_replace(
                    occurrence.apply_audit,
                    source_statute="999/2020",
                ),
                migration_events=(foreign,),
            ),
        ),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.MIGRATION_EVENT_EVIDENCE_CONTRADICTION
    )


def test_apply_batch_keeps_unrepresentable_migration_witness_incomplete() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    migration = _migration_record(
        "migration:open-witness",
        "1",
        "2",
        witness=FiMigrationWitnessRecord(
            FiMigrationWitnessDisposition.UNREPRESENTABLE_TYPED_RESIDUAL,
            residual_type="lawvm.test.OpenWitness",
        ),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(dc_replace(occurrence, migration_events=(migration,)),),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchIncomplete
    assert (
        FiPromotionBatchIncompleteReason.MIGRATION_EVENT_EVIDENCE_UNPROVEN
        in result.reasons
    )
    assert result.coverage.residual == 1


def test_apply_batch_keeps_exception_migration_without_audit_incomplete() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    migration = _migration_record("migration:exception", "1", "2")
    exceptional = dc_replace(
        occurrence,
        terminal_status=FiPromotionApplyTerminalStatus.APPLY_EXCEPTION,
        apply_audit=None,
        migration_events=(migration,),
        exception_phase=FiPromotionApplyExceptionPhase.POST_WRITE_AUDIT,
        exception_type="builtins.RuntimeError",
        exception_diagnostic="synthetic post-write exception",
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(exceptional,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchIncomplete
    assert (
        FiPromotionBatchIncompleteReason.MIGRATION_EVENT_EVIDENCE_UNPROVEN
        in result.reasons
    )
    assert result.coverage.violation == 1
    assert result.coverage.residual == 0


def test_apply_batch_keeps_unrelated_migration_receipt_paths_incomplete() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    migration = _migration_record("migration:unrelated", "8", "9")

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(dc_replace(occurrence, migration_events=(migration,)),),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchIncomplete
    assert (
        FiPromotionBatchIncompleteReason.MIGRATION_EVENT_EVIDENCE_UNPROVEN
        in result.reasons
    )
    assert result.coverage.residual == 1


@pytest.mark.parametrize(
    "to_address",
    [
        LegalAddress(
            path=(("section", "1"), ("subsection", "1")),
            root="supplements",
        ),
        LegalAddress(
            path=(("section", "1"), ("subsection", "1")),
            ordinals=((1, 1),),
        ),
        LegalAddress(
            path=(("section", "1"), ("subsection", "1")),
            special=FacetKind.HEADING,
        ),
    ],
    ids=["compartment-root", "duplicate-label-ordinal", "facet"],
)
def test_apply_batch_does_not_erase_migration_address_discriminators(
    to_address: LegalAddress,
) -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    migration = dc_replace(
        _migration_record("migration:address-discriminator", "1", "2"),
        to_address=to_address,
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(dc_replace(occurrence, migration_events=(migration,)),),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchIncomplete
    assert (
        FiPromotionBatchIncompleteReason.MIGRATION_EVENT_EVIDENCE_UNPROVEN
        in result.reasons
    )


def test_apply_batch_keeps_migration_without_receipt_incomplete() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    assert occurrence.apply_audit is not None
    migration = dc_replace(
        _migration_record("migration:no-receipt", "1", "2"),
        to_address=LegalAddress(
            path=(("section", "1"), ("subsection", "1")),
        ),
    )
    unchanged = dc_replace(
        occurrence,
        terminal_status=FiPromotionApplyTerminalStatus.NO_APPLY_PASS,
        after_state=occurrence.before_state,
        apply_audit=dc_replace(
            occurrence.apply_audit,
            disposition=FiPromotionApplyTerminalStatus.NO_APPLY_PASS,
        ),
        state_identity_changed=False,
        landed_write_evidence=None,
        mutation_events=(),
        migration_events=(migration,),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=unchanged.before_state,
        occurrences=(unchanged,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchIncomplete
    assert (
        FiPromotionBatchIncompleteReason.MIGRATION_EVENT_EVIDENCE_UNPROVEN
        in result.reasons
    )
    assert result.coverage.residual == 1


@pytest.mark.parametrize(
    "source",
    [
        FiOccurrenceProjectionSource.MUTATION_EVENT,
        FiOccurrenceProjectionSource.MIGRATION_EVENT,
    ],
)
def test_apply_batch_blocks_lost_event_projection(
    source: FiOccurrenceProjectionSource,
) -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    residual = FiOccurrenceProjectionResidual(
        source=source,
        source_index=0,
        runtime_type="builtins.object",
        diagnostic="synthetic event projection failure",
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(
            dc_replace(occurrence, projection_residuals=(residual,)),
        ),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchIncomplete
    assert (
        FiPromotionBatchIncompleteReason.EVENT_PROJECTION_RESIDUAL_PRESENT
        in result.reasons
    )
    assert result.coverage.residual == 1


def test_apply_batch_marks_unrelated_event_receipt_paths_incomplete() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    event = dc_replace(
        occurrence.mutation_events[0],
        replaced_paths=((("section", "999"),),),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(dc_replace(occurrence, mutation_events=(event,)),),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchIncomplete
    assert (
        FiPromotionBatchIncompleteReason.MUTATION_EVENT_RECEIPT_PARITY_UNPROVEN
        in result.reasons
    )
    assert result.coverage.owned == 0
    assert result.coverage.residual == 1


def test_apply_batch_does_not_treat_root_event_path_as_wildcard() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    event = dc_replace(
        occurrence.mutation_events[0],
        replaced_paths=((),),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(dc_replace(occurrence, mutation_events=(event,)),),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchIncomplete
    assert (
        FiPromotionBatchIncompleteReason.MUTATION_EVENT_RECEIPT_PARITY_UNPROVEN
        in result.reasons
    )


def test_apply_batch_does_not_qualify_a_violating_receipt_audit() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    evidence = occurrence.landed_write_evidence
    assert evidence is not None
    unrelated_path = (("section", "999"),)
    receipt = dc_replace(
        evidence.receipt,
        replaced_paths=(unrelated_path,),
        pre_hashes={receipt_address_string(unrelated_path): ""},
        post_hashes={receipt_address_string(unrelated_path): ""},
    )
    before_tree = evidence.full_tree_before
    after_tree = evidence.full_tree_after
    assert before_tree is not None
    assert after_tree is not None
    audit = build_observed_write_audit(
        before_tree,
        after_tree,
        receipt,
    )
    assert audit.audit_status == "violation"
    event = dc_replace(
        occurrence.mutation_events[0],
        replaced_paths=(unrelated_path,),
    )
    tampered = dc_replace(
        occurrence,
        mutation_events=(event,),
        landed_write_evidence=dc_replace(
            evidence,
            receipt=receipt,
            audit=audit,
            path_states=(
                FiLandedPathState(
                    path=unrelated_path,
                    before_node=None,
                    after_node=None,
                ),
            ),
        ),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(tampered,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchIncomplete
    assert (
        FiPromotionBatchIncompleteReason.MUTATION_EVENT_RECEIPT_PARITY_UNPROVEN
        in result.reasons
    )


def test_apply_batch_accepts_event_descendant_of_receipt_path() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    event = dc_replace(
        occurrence.mutation_events[0],
        replaced_paths=(
            (("section", "1"), ("subsection", "1")),
        ),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(dc_replace(occurrence, mutation_events=(event,)),),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchClosed


def test_apply_batch_finalizer_reports_exact_missing_denominator() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(),
        terminal_residuals=(),
    )
    assert type(result) is FiPromotionApplyBatchIncomplete
    assert result.missing_member_ordinals == (0,)
    assert result.missing_sequence_ordinals == (0,)
    assert result.coverage.residual == 1


def test_apply_batch_finalizer_rejects_wrong_pinned_batch_before() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    wrong_before = ImmutableIRStateSnapshot(
        exclusively_owned_root=_state(occupancy=OccupancyClass.ABSENT).ir
    )
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=wrong_before,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )
    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is FiPromotionBatchRejectionCode.BATCH_BEFORE_MISMATCH


def test_apply_batch_finalizer_reconstructs_audit_instead_of_trusting_pair() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    assert occurrence.landed_write_evidence is not None
    tampered_audit = dc_replace(
        occurrence.landed_write_evidence.audit,
        audit_status="violation",
        undeclared_paths=((('section', '2'),),),
    )
    tampered = dc_replace(
        occurrence,
        landed_write_evidence=dc_replace(
            occurrence.landed_write_evidence,
            audit=tampered_audit,
        ),
    )
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(tampered,),
        terminal_residuals=(),
    )
    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is (
        FiPromotionBatchRejectionCode.LANDED_EVIDENCE_CONTRADICTION
    )


def test_apply_batch_finalizer_rejects_terminal_subject_root_mismatch() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    tampered = dc_replace(
        occurrence,
        execution_subject_root=canonical_json_hash({"wrong": "subject"}),
        assessment=dc_replace(
            occurrence.assessment,
            execution_subject_root=canonical_json_hash({"wrong": "subject"}),
        ),
    )
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(tampered,),
        terminal_residuals=(),
    )
    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is FiPromotionBatchRejectionCode.TERMINAL_SUBJECT_BINDING_MISMATCH


def test_apply_batch_finalizer_rejects_typed_operation_payload_mismatch() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    legal_operation = occurrence.resolved_op.op.lo
    assert legal_operation is not None
    assert legal_operation.payload is not None
    tampered_operation = dc_replace(
        legal_operation,
        payload=dc_replace(legal_operation.payload, text="other payload"),
    )
    tampered_legacy_op = dc_replace(occurrence.resolved_op.op, lo=tampered_operation)
    tampered = dc_replace(
        occurrence,
        resolved_op=dc_replace(occurrence.resolved_op, op=tampered_legacy_op),
    )

    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(tampered,),
        terminal_residuals=(),
    )

    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is FiPromotionBatchRejectionCode.TERMINAL_SUBJECT_BINDING_MISMATCH


def test_apply_batch_operation_frame_survives_live_alias_mutation() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    first = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )
    assert type(first) is FiPromotionApplyBatchClosed
    frame = occurrence.operation_frame
    legal_operation = occurrence.resolved_op.op.lo
    assert legal_operation is not None
    assert legal_operation.payload is not None
    tampered_operation = dc_replace(
        legal_operation,
        payload=dc_replace(legal_operation.payload, text="mutated after close"),
    )

    occurrence.resolved_op.op.lo = tampered_operation

    assert frame.legal_operation.payload is not None
    assert frame.legal_operation.payload.text != "mutated after close"
    second = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )
    assert type(second) is FiPromotionApplyBatchRejected
    assert second.code is FiPromotionBatchRejectionCode.TERMINAL_SUBJECT_BINDING_MISMATCH


def test_apply_batch_finalizer_rejects_malformed_lane_without_dereference() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=cast("tuple[FiPromotionApplyOccurrence, ...]", (object(),)),
        terminal_residuals=(),
    )
    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is FiPromotionBatchRejectionCode.INPUT_SHAPE_INVALID


def test_apply_batch_finalizer_rechecks_occurrence_assessment_resolver_join() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    object.__setattr__(
        occurrence,
        "resolver_binding_account_leaf_hash",
        canonical_json_hash({"tampered": "resolver"}),
    )
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )
    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is FiPromotionBatchRejectionCode.TERMINAL_IDENTITY_STALE


@pytest.mark.parametrize("field_name", ["apply_audit", "landed_write_evidence"])
def test_apply_batch_finalizer_rejects_tampered_terminal_matrix_without_raising(
    field_name: str,
) -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    object.__setattr__(occurrence, field_name, object())
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )
    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is FiPromotionBatchRejectionCode.TERMINAL_IDENTITY_STALE


def test_apply_batch_finalizer_rejects_bool_member_ordinal_alias() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    object.__setattr__(occurrence, "member_ordinal", True)
    object.__setattr__(occurrence.assessment, "member_ordinal", True)
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )
    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is FiPromotionBatchRejectionCode.TERMINAL_IDENTITY_STALE


def test_apply_batch_finalizer_rejects_nested_landed_audit_tamper() -> None:
    subject, population, resolver_evidence, occurrence = _single_batch_inputs()
    assert occurrence.landed_write_evidence is not None
    object.__setattr__(occurrence.landed_write_evidence, "audit", object())
    result = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=resolver_evidence,
        expected_batch_before=occurrence.before_state,
        occurrences=(occurrence,),
        terminal_residuals=(),
    )
    assert type(result) is FiPromotionApplyBatchRejected
    assert result.code is FiPromotionBatchRejectionCode.TERMINAL_IDENTITY_STALE


def test_apply_batch_finalizer_keeps_member_and_actual_apply_order_independent() -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop_zero = _replace_rop(text="second landed", op_id="op:fi:order:0")
    rop_one = _replace_rop(text="first landed", op_id="op:fi:order:1")
    base_zero = _promotion_input(rop_zero, FiClaimActionFamily.REPLACE)
    base_one = _promotion_input(rop_one, FiClaimActionFamily.REPLACE)
    member_zero = base_zero.member
    member_one = ExecutionSubjectMember(
        member_ordinal=1,
        candidate_claim=base_one.member.candidate_claim,
        resolver_binding_id=base_one.member.resolver_binding_id,
        closed_executable_operation=extract_closed_executable_operation(rop_one),
    )
    subject = ExecutionSubjectDescriptor(
        kind=SubjectKind.ATOMIC_GROUP,
        members=(member_zero, member_one),
        atomic_group_id="test:fi:reordered-apply",
    )
    sequencer = FiPromotionApplySequencer(subject)
    resolver_zero = ResolverBindingAccountRecord(
        member_ordinal=0,
        subject_leaf_hash=member_zero.member_leaf_hash,
        binding=base_zero.resolver_record.binding,
    )
    resolver_one = ResolverBindingAccountRecord(
        member_ordinal=1,
        subject_leaf_hash=member_one.member_leaf_hash,
        binding=base_one.resolver_record.binding,
    )
    promotion_zero = FiPromotionPreApplyOccupancyInput(
        member=member_zero,
        resolver_record=resolver_zero,
        sequencer=sequencer,
    )
    promotion_one = FiPromotionPreApplyOccupancyInput(
        member=member_one,
        resolver_record=resolver_one,
        sequencer=sequencer,
    )
    occurrences: list[FiPromotionApplyOccurrence] = []
    for rop, promotion_input in (
        (rop_one, promotion_one),
        (rop_zero, promotion_zero),
    ):
        result = apply_resolved_op_with_audit(
            ApplyResolvedOpRequest(
                state=state,
                ctx=StatuteContext(
                    id="100/2010",
                    title="Synthetic",
                    base_ir=state.ir,
                    base_xml_bytes=b"<akn/>",
                ),
                rop=rop,
                amendment_id="1234/2020",
                replay_mode="official_consolidation",
                migration_ledger=MigrationLedger(),
                promotion_preapply_occupancy_input=promotion_input,
            ),
            ApplyResolvedOpSinks(
                findings_out=[],
                failed_ops_out=[],
                mutation_events_out=[],
                promotion_preapply_occupancy_assessments_out=[],
                promotion_apply_occurrences_out=occurrences,
            ),
        )
        state = result.state
    population_records = tuple(
        ClosedOperationSubjectRecord(
            member_ordinal=member.member_ordinal,
            member_leaf_hash=member.member_leaf_hash,
            candidate_claim_id=member.candidate_claim.candidate_claim_id,
            candidate_id=member.candidate_claim.candidate_id(),
            op_id_trace=member.operation_id(),
            resolver_binding_id=member.resolver_binding_id,
        )
        for member in subject.members
    )
    population = AccountLocalSubjectPopulation(
        dispositions=FilterResult(accepted_items=population_records),
        pending_residual_mirrors=(),
        coverage=CoverageCertificate(
            unit="account_local_execution_subject_members",
            total=2,
            owned=2,
        ),
    )
    batch = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=AccountLocalResolverEvidence(
            resolver_bindings=(resolver_zero, resolver_one)
        ),
        expected_batch_before=occurrences[0].before_state,
        occurrences=tuple(occurrences),
        terminal_residuals=(),
    )
    assert type(batch) is FiPromotionApplyBatchClosed
    assert tuple(item.member_ordinal for item in batch.ordered_occurrences) == (1, 0)
    assert tuple(item.apply_sequence_ordinal for item in batch.ordered_occurrences) == (
        0,
        1,
    )
    assert batch.atomic_status is (
        FiPromotionBatchAtomicStatus.ALL_MEMBERS_SEQUENTIALLY_ACCOUNTED
    )
    expected_finding_projections = sorted(
        (
            capture_finding_account_projection(finding)
            for occurrence in batch.ordered_occurrences
            for finding in occurrence.findings
        ),
        key=lambda projection: projection.finding_leaf_hash,
    )
    assert batch.findings == tuple(
        projection.finding for projection in expected_finding_projections
    )
    assert batch.proves_atomic_commit is False
    assert tuple(
        (frame.apply_sequence_ordinal, frame.member_ordinal)
        for frame in batch.mutation_boundary_evidence.frames
    ) == ((0, 1), (1, 0))
    assert tuple(
        (record.apply_sequence_ordinal, record.member_ordinal)
        for record in batch.mutation_boundary_proofs
    ) == ((0, 1), (1, 0))
    assert tuple(proof.member_ordinal for proof in batch.occupancy_proofs) == (0, 1)
    context, selection = _fi_transition_context(batch.batch_before)
    all_write_preflight = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=AccountLocalResolverEvidence(
            resolver_bindings=(resolver_zero, resolver_one)
        ),
        closed_batch=batch,
    )
    assert type(all_write_preflight) is FiTransitionAccountPreflightChecked
    assert not hasattr(
        all_write_preflight,
        "proves_context_profile_compatibility",
    )
    assert all_write_preflight.emits_transition_account is False

    assert occurrences[1].apply_audit is not None
    write_then_unclassified_noop = (
        occurrences[0],
        dc_replace(
            occurrences[1],
            terminal_status=FiPromotionApplyTerminalStatus.NO_APPLY_PASS,
            after_state=occurrences[1].before_state,
            apply_audit=dc_replace(
                occurrences[1].apply_audit,
                disposition=FiPromotionApplyTerminalStatus.NO_APPLY_PASS,
            ),
            state_identity_changed=False,
            landed_write_evidence=None,
            mutation_events=(),
        ),
    )
    heterogeneous_batch = finalize_fi_promotion_apply_batch(
        execution_subject=subject,
        occurrence_population=population,
        resolver_evidence=AccountLocalResolverEvidence(
            resolver_bindings=(resolver_zero, resolver_one)
        ),
        expected_batch_before=write_then_unclassified_noop[0].before_state,
        occurrences=write_then_unclassified_noop,
        terminal_residuals=(),
    )
    assert type(heterogeneous_batch) is FiPromotionApplyBatchClosed
    assert tuple(
        (frame.apply_sequence_ordinal, frame.member_ordinal)
        for frame in heterogeneous_batch.mutation_boundary_evidence.frames
    ) == ((0, 1), (1, 0))
    assert tuple(
        record.member_ordinal for record in heterogeneous_batch.write_receipts
    ) == (1,)
    context, selection = _fi_transition_context(heterogeneous_batch.batch_before)
    preflight = finalize_fi_promotion_transition_preflight(
        execution_subject=subject,
        transition_context=context,
        selection=selection,
        occurrence_population=population,
        resolver_evidence=AccountLocalResolverEvidence(
            resolver_bindings=(resolver_zero, resolver_one)
        ),
        closed_batch=heterogeneous_batch,
    )
    assert type(preflight) is TransitionAccountPreflightResult
    assert preflight.rejection.code is (
        TransitionAccountPreflightRejectionCode.AUTHORIZED_NOOP_CLASSIFICATION_UNAVAILABLE
    )
    assert (
        preflight.rejection.carrier_path
        == "closed_batch.ordered_occurrences[1].terminal_status"
    )
    assert preflight.authorizes_mutation is False
    assert not hasattr(preflight, "account")


def test_landed_then_failed_occurrence_keeps_pair_and_blocking_finding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    assessments = []
    occurrences: list[FiPromotionApplyOccurrence] = []
    failed_ops: list[FailedOp] = []

    def land_and_fail(current: ReplayState, *_args: Any, **kwargs: Any) -> ReplayState:
        kwargs["failed_ops_out"].append(
            FailedOp(
                amendment_id="1234/2020",
                description="  synthetic landed failure  ",
                action_type=OpType.REPLACE,
                reason="failed after write",
                target_section="1",
                target_unit_kind="section",
                reason_code="synthetic_landed_failure",
            )
        )
        return current.with_ir(
            IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="landed"),),
            )
        )

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._apply_op_with_attempt_recorder",
        land_and_fail,
    )
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=StatuteContext(
                id="100/2010",
                title="Synthetic",
                base_ir=state.ir,
                base_xml_bytes=b"<akn/>",
            ),
            rop=rop,
            amendment_id="1234/2020",
            replay_mode="official_consolidation",
            migration_ledger=MigrationLedger(),
            promotion_preapply_occupancy_input=_promotion_input(
                rop, FiClaimActionFamily.REPLACE
            ),
        ),
        ApplyResolvedOpSinks(
            findings_out=[],
            failed_ops_out=failed_ops,
            mutation_events_out=[],
            promotion_preapply_occupancy_assessments_out=assessments,
            promotion_apply_occurrences_out=occurrences,
        ),
    )
    assert result.disposition == "APPLY_FAILED"
    assert len(occurrences) == 1
    occurrence = occurrences[0]
    assert occurrence.terminal_status is FiPromotionApplyTerminalStatus.APPLY_FAILED
    assert occurrence.state_identity_changed is True
    assert occurrence.landed_write_evidence is not None
    assert len(occurrence.failed_records) == 1
    assert occurrence.failed_records[0].reason_code == "synthetic_landed_failure"
    assert occurrence.failed_records[0].description == "  synthetic landed failure  "
    assert occurrence.projection_residuals == ()
    assert any(finding.blocking for finding in occurrence.findings)


def test_promotion_input_without_required_sink_fails_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    applied = False

    def should_not_apply(*_args: Any, **_kwargs: Any) -> ReplayState:
        nonlocal applied
        applied = True
        return state

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._apply_op_with_attempt_recorder",
        should_not_apply,
    )
    with pytest.raises(ValueError, match="requires exact occurrence-local list"):
        apply_resolved_op_with_audit(
            ApplyResolvedOpRequest(
                state=state,
                ctx=StatuteContext(
                    id="100/2010",
                    title="Synthetic",
                    base_ir=state.ir,
                    base_xml_bytes=b"<akn/>",
                ),
                rop=rop,
                amendment_id="1234/2020",
                replay_mode="official_consolidation",
                promotion_preapply_occupancy_input=_promotion_input(
                    rop, FiClaimActionFamily.REPLACE
                ),
            ),
            ApplyResolvedOpSinks(),
        )
    assert applied is False


def test_dropping_list_subclass_is_rejected_before_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class DroppingList(list):
        def append(self, _value: object) -> None:
            return

    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    applied = False

    def should_not_apply(*_args: Any, **_kwargs: Any) -> ReplayState:
        nonlocal applied
        applied = True
        return state

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._apply_op_with_attempt_recorder",
        should_not_apply,
    )
    with pytest.raises(ValueError, match="requires exact occurrence-local list"):
        apply_resolved_op_with_audit(
            ApplyResolvedOpRequest(
                state=state,
                ctx=StatuteContext(
                    id="100/2010",
                    title="Synthetic",
                    base_ir=state.ir,
                    base_xml_bytes=b"<akn/>",
                ),
                rop=rop,
                amendment_id="1234/2020",
                replay_mode="official_consolidation",
                migration_ledger=MigrationLedger(),
                promotion_preapply_occupancy_input=_promotion_input(
                    rop, FiClaimActionFamily.REPLACE
                ),
            ),
            ApplyResolvedOpSinks(
                findings_out=[],
                failed_ops_out=[],
                mutation_events_out=[],
                promotion_apply_occurrences_out=[],
                promotion_preapply_occupancy_assessments_out=cast(
                    "Any", DroppingList()
                )
            ),
        )
    assert applied is False


def test_factored_nested_claim_action_is_reconciled_at_actual_fi_receiver(monkeypatch: pytest.MonkeyPatch) -> None:
    """Coherently resealed candidate/member/resolver still disagrees with live op."""
    import lawvm.finland.promotion_occupancy as owner

    rop = _replace_rop()
    original = _promotion_input(rop, FiClaimActionFamily.REPLACE)
    claim = dc_replace(
        original.member.candidate_claim,
        candidate=dc_replace(original.member.candidate_claim.candidate, action_family=FiClaimActionFamily.REPEAL.value),
    )
    member = dc_replace(
        original.member, candidate_claim=claim, closed_executable_operation=original.member._parsed_operation()
    )
    resolver = dc_replace(original.resolver_record, subject_leaf_hash=member.member_leaf_hash)

    def invocation() -> FiPromotionPreApplyOccupancyInput:
        return FiPromotionPreApplyOccupancyInput(
            member=member,
            resolver_record=resolver,
            sequencer=FiPromotionApplySequencer(ExecutionSubjectDescriptor(kind=SubjectKind.SINGLE, members=(member,))),
        )

    rejected = assess_fi_promotion_preapply_occupancy(_state(occupancy=OccupancyClass.SUBSTANTIVE), rop, invocation())
    assert type(rejected) is FiPreApplyOccupancyUnresolved
    assert rejected.reason is FiPreApplyOccupancyUnresolvedReason.ACTION_RECONCILIATION_FAILED
    monkeypatch.setattr(owner, "reconcile_action_family", lambda *args, **kwargs: FiClaimActionFamily.REPLACE)
    unchecked = assess_fi_promotion_preapply_occupancy(_state(occupancy=OccupancyClass.SUBSTANTIVE), rop, invocation())
    assert type(unchecked) is FiPreApplyOccupancyAssessed
    assert unchecked.action_family is FiClaimActionFamily.REPLACE
