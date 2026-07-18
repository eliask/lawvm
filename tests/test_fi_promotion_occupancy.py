"""Per-invocation and guard-liveness pins for FI pre-apply occupancy assessments."""

from __future__ import annotations

from dataclasses import replace as dc_replace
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
)
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.occupancy import (
    OccupancyAction,
    OccupancyClass,
    OccupancyTransition,
)
from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectMember,
    applicability_extent_commitment,
    elaborated_payload_commitment,
)
from lawvm.core.promotion_chain_carriers.hashing import canonical_json_hash
from lawvm.core.promotion_chain_carriers.transition_account import (
    ResolverBindingAccountRecord,
)
from lawvm.core.promotion_chain_carriers.types import (
    EffectiveTimeScope,
    PayloadMaterialityKind,
)
from lawvm.core.resolver_binding import ResolverBinding, binding_id_for
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    apply_resolved_op_with_audit,
)
from lawvm.finland.apply_policy import (
    FiTemporalOccupancyExceptionKind,
    evaluate_fi_occupancy_policy,
)
from lawvm.finland.execution_subject_adapter import extract_closed_executable_operation
from lawvm.finland.execution_subject_reconcile import (
    ActionReconciliationError,
    ActionReconciliationRejectionCode,
    FiClaimActionFamily,
)
from lawvm.finland.op_provenance import Parsed
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.finland.promotion_occupancy import (
    FiPreApplyOccupancyAssessed,
    FiPreApplyOccupancyAssessmentReason,
    FiPreApplyOccupancyAssessmentStatus,
    FiPreApplyOccupancyNotApplicable,
    FiPreApplyOccupancyNotApplicableReason,
    FiPreApplyOccupancyUnresolved,
    FiPreApplyOccupancyUnresolvedReason,
    FiPromotionPreApplyOccupancyInput,
    assess_fi_promotion_preapply_occupancy,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.substrate.canonical_json import nfc


def _address(label: str) -> LegalAddress:
    return LegalAddress(path=(("section", label),))


def _base_rop(
    *, op_type: OpType, action: StructuralAction, payload: IRNode | None
) -> ResolvedOp:
    target = _address("1")
    lo = LegalOperation(
        op_id="op:fi:occupancy:1",
        sequence=0,
        action=action,
        target=target,
        payload=payload,
    )
    op = AmendmentOp(
        op_id="op:fi:occupancy:1",
        op_type=op_type,
        target_unit_kind="section",
        source_statute="1234/2020",
    )
    op.lo = lo
    rop = ResolvedOp(
        op=op,
        muutos_ir=payload,
        cross_ir=None,
        amend_sub_ir=None,
        target_norm="1",
        target_unit_kind="section",
        op_id="op:fi:occupancy:1",
    )
    rop._op_type_seed = op_type
    rop._target_address_override = target
    rop._op_source_override = OperationSource(
        statute_id="1234/2020", enacted="2020-01-01", effective="2020-02-01"
    )
    rop._source_statute_override = "1234/2020"
    rop._provenance = Parsed(grammar_rule_id="R1")
    return rop


def _replace_rop() -> ResolvedOp:
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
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


def _state(*, occupancy: OccupancyClass) -> ReplayState:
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
    return ReplayState(IRNode(kind=IRNodeKind.BODY, children=children))


def _promotion_input(
    rop, family: FiClaimActionFamily
) -> FiPromotionPreApplyOccupancyInput:
    closed = cast("dict[str, Any]", extract_closed_executable_operation(rop))
    target_path = cast(
        "tuple[tuple[str, str], ...]",
        tuple(tuple(pair) for pair in closed["resolved_target"]["address"]["path"]),
    )
    materiality = PayloadMaterialityKind(
        closed["elaboration_bundle"]["payload_materiality_kind"]
    )
    claim = CandidateClaim(
        source_witness_set_id=canonical_json_hash({"fixture": "source"}),
        candidate_set_hash=canonical_json_hash({"fixture": "candidates"}),
        candidate_id="candidate:fi:occupancy:1",
        action_family=family.value,
        target_address=target_path,
        target_region=("section:1",),
        payload_materiality_kind=materiality,
        payload_materiality_commitment=elaborated_payload_commitment(
            closed["elaboration_bundle"]
        ),
        effective_time_scope=EffectiveTimeScope(valid_from="2020-02-01"),
        extent_commitment=applicability_extent_commitment(closed["applicability"]),
        branch_id="actual",
        authority_regime="enacted",
        jurisdiction="fi",
        parser_lineage_id="parser:fi:test",
        elaborator_lineage_id="elaborator:fi:test",
        lowerer_lineage_id="lowerer:fi:test",
    )
    binding_id = binding_id_for(
        op_label="1 §",
        target_text="1 §",
        rung_id="scoped_find",
        target_path=target_path,
    )
    member = ExecutionSubjectMember(
        member_ordinal=0,
        candidate_claim=claim,
        resolver_binding_id=binding_id,
        closed_executable_operation=closed,
    )
    binding = ResolverBinding(
        binding_id=binding_id,
        op_label="1 §",
        target_text="1 §",
        target_path=target_path,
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
    )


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
            promotion_preapply_occupancy_input=_promotion_input(
                rop, FiClaimActionFamily.REPLACE
            ),
        ),
        ApplyResolvedOpSinks(
            promotion_preapply_occupancy_assessments_out=assessments
        ),
    )
    assert result.disposition == "APPLIED"
    assert len(assessments) == 1


def test_full_apply_boundary_preserves_preapply_assessment_when_apply_soft_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(occupancy=OccupancyClass.SUBSTANTIVE)
    rop = _replace_rop()
    assessments = []

    def fail_apply(*_args: Any, **_kwargs: Any) -> ReplayState:
        raise RuntimeError("synthetic apply refusal")

    monkeypatch.setattr("lawvm.finland.apply_resolved_op.apply_op", fail_apply)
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
            promotion_preapply_occupancy_input=_promotion_input(
                rop, FiClaimActionFamily.REPLACE
            ),
        ),
        ApplyResolvedOpSinks(
            promotion_preapply_occupancy_assessments_out=assessments
        ),
    )
    assert result.disposition == "APPLY_FAILED"
    assert len(assessments) == 1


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

    monkeypatch.setattr("lawvm.finland.apply_resolved_op.apply_op", should_not_apply)
    with pytest.raises(ValueError, match="requires an exact list"):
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

    monkeypatch.setattr("lawvm.finland.apply_resolved_op.apply_op", should_not_apply)
    with pytest.raises(ValueError, match="requires an exact list"):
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
            ApplyResolvedOpSinks(
                promotion_preapply_occupancy_assessments_out=cast(
                    "Any", DroppingList()
                )
            ),
        )
    assert applied is False
