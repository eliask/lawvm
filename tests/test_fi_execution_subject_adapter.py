"""Round-trip + fail-closed pins for the FI execution-subject adapter (step 3.2b-i).

`extract_closed_executable_operation(rop)` projects one fully-elaborated `ResolvedOp`
into the closed mapping the FROZEN neutral `ExecutionSubjectDescriptor` binds. These
tests prove (a) a plain-node Replace projection is ACCEPTED by the neutral carrier
end-to-end (so the adapter's grammar matches the frozen v1 contract), and (b) the
adapter FAILS CLOSED with EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT when a required
runner read is absent — an incomplete op yields no subject, never a degraded one.
"""

from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.canonical_intent import (
    ExecutionContract,
    IntentKind,
    NodeTarget,
    OccupancyPolicy,
    Replace,
)
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.promotion_chain_carriers import (
    CandidateClaim,
    EffectiveTimeScope,
    ExecutionSubjectMember,
    ExecutionSubjectRejectionCode,
    PayloadMaterialityKind,
    UnrepresentableSubjectError,
    applicability_extent_commitment,
    canonical_json_hash,
    elaborated_payload_commitment,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.execution_subject_adapter import (
    extract_closed_executable_operation,
    project_closed_elaboration_bundle,
)
from lawvm.finland.op_provenance import Parsed
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.finland.payload_normalize import (
    SubsectionSlotAssignmentResult,
    SubsectionSlotMap,
)

_UNPROJECTED = ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT


def _replace_rop(*, with_intent=True, with_lo=True, with_source=True, with_provenance=True):
    address = LegalAddress(path=(("section", "1"),))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new text")
    lo = (
        LegalOperation(
            op_id="op:fi:1",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=address,
            payload=payload,
        )
        if with_lo
        else None
    )
    op = AmendmentOp(
        op_id="op:fi:1",
        op_type=OpType.REPLACE,
        target_section="1",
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
        op_id="op:fi:1",
    )
    if with_intent:
        rop.intent = Replace(
            kind=IntentKind.REPLACE,
            target=NodeTarget(address),
            payload=cast("Any", payload),
            contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
        )
    rop._target_address_override = address
    if with_source:
        rop._op_source_override = OperationSource(
            statute_id="1234/2020", enacted="2020-01-01", effective="2020-02-01"
        )
        rop._source_statute_override = "1234/2020"
    rop._provenance = Parsed(grammar_rule_id="R1") if with_provenance else None
    return rop, address, payload


def _claim_for(closed) -> CandidateClaim:
    return CandidateClaim(
        source_witness_set_id=canonical_json_hash({"f": "sws"}),
        candidate_set_hash=canonical_json_hash({"f": "cs"}),
        candidate_id="candidate:fi:1",
        action_family="replace",
        target_address=(("section", "1"),),
        target_region=("section:1",),
        payload_materiality_kind=PayloadMaterialityKind.PAYLOAD,
        payload_materiality_commitment=elaborated_payload_commitment(closed["elaboration_bundle"]),
        effective_time_scope=EffectiveTimeScope(valid_from="2026-01-01"),
        extent_commitment=applicability_extent_commitment(closed["applicability"]),
        branch_id="actual",
        authority_regime="enacted",
        jurisdiction="fi",
        parser_lineage_id="parser:fi:v1",
        elaborator_lineage_id="elaborator:fi:v1",
        lowerer_lineage_id="lowerer:fi:v1",
        expected_migration_paths=("section:1",),
    )


# --------------------------------------------------------------------------- round-trip


def test_plain_replace_projection_accepted_by_carrier():
    rop, _address, _payload = _replace_rop()
    closed = extract_closed_executable_operation(rop)
    # The projection is accepted end-to-end by the FROZEN neutral carrier.
    member = ExecutionSubjectMember(
        member_ordinal=0,
        candidate_claim=_claim_for(closed),
        resolver_binding_id="rb:" + "a" * 24,
        closed_executable_operation=closed,
    )
    assert member.member_leaf_hash.startswith("sha256:")


def _d(value: object) -> dict[str, Any]:
    return cast("dict[str, Any]", value)


def test_projection_shape_and_key_fields():
    rop, _address, _payload = _replace_rop()
    closed = extract_closed_executable_operation(rop)
    assert _d(closed["projection_schema"])["adapter_id"] == "fi.execution_subject_adapter"
    assert _d(closed["operation_identity"])["op_id"] == "op:fi:1"
    # The EFFECTIVE resolved action (OpType), not the lossy lo.action compat shell.
    assert _d(closed["execution_action"])["action"] == "REPLACE"
    routing = _d(closed["routing_intent"])
    assert routing["kind"] == "Replace"
    assert routing["target_family"] == "node"
    assert routing["target_leaf_kind"] == "section"
    assert _d(_d(closed["resolved_target"])["address"])["path"] == [["section", "1"]]
    assert _d(closed["elaboration_bundle"])["payload_materiality_kind"] == "payload"
    assert _d(closed["execution_provenance"])["variant"] == "parsed"


def test_deterministic_projection():
    rop_a, _, _ = _replace_rop()
    rop_b, _, _ = _replace_rop()
    assert extract_closed_executable_operation(rop_a) == extract_closed_executable_operation(rop_b)


def test_candidate_elaboration_projection_accepts_exact_empty_slot_assignment():
    rop, _, payload = _replace_rop()
    rop.slot_assignment = SubsectionSlotAssignmentResult(
        subsec_map=SubsectionSlotMap(),
        sparse_slot_bindings=(),
        used_subs=(),
        unassigned_payload_slots=(),
    )
    bundle = project_closed_elaboration_bundle(rop)
    assert _d(bundle)["primary_ir"] == payload.to_jsonable_dict()
    assert _d(bundle)["selected_slot_ir"] is None
    assert _d(bundle)["sparse_slot_bindings"] == []


def test_candidate_elaboration_projection_rejects_live_slot_binding():
    rop, _, payload = _replace_rop()
    slot_map = SubsectionSlotMap()
    slot_map.bind_stable_op_id(rop.op_id, payload)
    rop.slot_assignment = SubsectionSlotAssignmentResult(
        subsec_map=slot_map,
        sparse_slot_bindings=(),
        used_subs=(),
        unassigned_payload_slots=(),
    )
    with pytest.raises(UnrepresentableSubjectError) as exc:
        project_closed_elaboration_bundle(rop)
    assert exc.value.code is _UNPROJECTED


# ----------------------------------------------------------------- fail-closed guards


def test_absent_intent_fails_closed():
    rop, _, _ = _replace_rop(with_intent=False)
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_absent_legal_operation_fails_closed():
    rop, _, _ = _replace_rop(with_lo=False)
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_absent_source_statute_fails_closed():
    rop, _, _ = _replace_rop(with_source=False)
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_none_provenance_projects_absence_variant_not_blocked():
    # sol MED 6: None is the LEGITIMATE no-recovery stamp; project {"variant":"none"},
    # do not block and do not fabricate Parsed.
    rop, _, _ = _replace_rop(with_provenance=False)
    closed = extract_closed_executable_operation(rop)
    assert _d(closed["execution_provenance"])["variant"] == "none"
    # And the projection is still accepted end-to-end by the frozen carrier.
    member = ExecutionSubjectMember(
        member_ordinal=0,
        candidate_claim=_claim_for(closed),
        resolver_binding_id="rb:" + "a" * 24,
        closed_executable_operation=closed,
    )
    assert member.member_leaf_hash.startswith("sha256:")


# ------------------------------------------- v0 read-set: fail closed on unprojectable ops


def test_nonempty_raw_text_fails_closed():
    # sol HIGH 1: raw source text drives apply lanes v0 does not project as typed results.
    rop, _, _ = _replace_rop()
    rop._op_source_override = OperationSource(
        statute_id="1234/2020", raw_text="muutetaan 1 § joka samalla siirretään ..."
    )
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_is_temporary_rider_fails_closed():
    # sol HIGH 3: a populated tree/timeline rider blocks (default-valued != inert).
    rop, _, _ = _replace_rop()
    rop.is_temporary = True
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_target_version_statute_id_rider_fails_closed():
    rop, _, _ = _replace_rop()
    rop.target_version_statute_id = "1234/2019"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_move_clause_rider_fails_closed():
    rop, _, _ = _replace_rop()
    rop.move_clause_target_unit_kind = "chapter"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_manifest_covers_every_resolved_op_field():
    # sol HIGH 3: an EXHAUSTIVE disposition manifest — a new ResolvedOp runner read cannot
    # be added without a disposition (else this ratchet fails and the field is invisible).
    import dataclasses as dc

    from lawvm.finland.execution_subject_adapter import _RESOLVED_OP_DISPOSITIONS
    from lawvm.finland.ops import ResolvedOp

    assert {f.name for f in dc.fields(ResolvedOp)} == set(_RESOLVED_OP_DISPOSITIONS)


def test_target_norm_mismatch_fails_closed():
    # sol HIGH 3: target_norm re-routes replay grouping independently of the address.
    rop, _, _ = _replace_rop()
    rop.target_norm = "999"  # address stays section:1
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_source_title_override_fails_closed():
    # sol HIGH 3: _source_title_override changes repeal placeholder tree text, unprojected.
    rop, _, _ = _replace_rop()
    rop._source_title_override = "Laki jostakin"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_nondefault_source_metadata_fails_closed():
    # sol HIGH 3: non-default OperationSource metadata survives into emitted timeline ops.
    rop, _, _ = _replace_rop()
    rop._op_source_override = OperationSource(statute_id="1234/2020", corrected_by="corr/1")
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_inner_op_type_mismatch_fails_closed():
    # sol HIGH 2 residual: the subsection heading side-effect branches on op.op_type, not
    # the resolved action. A disagreeing inner op_type must block.
    rop, _, _ = _replace_rop()
    rop.op.op_type = OpType.INSERT  # resolved_action_type stays REPLACE
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_inner_body_chapter_move_from_fails_closed():
    # sol HIGH 3: apply reads rop.op.body_chapter_move_from (the nested owner).
    rop, _, _ = _replace_rop()
    rop.op.body_chapter_move_from = "3"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_lo_move_destination_decoy_fails_closed():
    # sol HIGH 5 residual: a non-null lo.move_destination is an unvalidated relocation decoy.
    rop, _, _ = _replace_rop()
    object.__setattr__(rop.op.lo, "move_destination", LegalAddress(path=(("chapter", "3"),)))
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_payloadless_replace_fails_closed():
    # sol MED 7: Replace/Insert MUST carry payload; a payloadless Replace is FI-impossible.
    rop, _, _ = _replace_rop()
    rop.muutos_ir = None  # Replace intent but no payload
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_statute_id_divergence_fails_closed():
    # sol pass-3 §3: OperationSource.statute_id must equal the projected resolved_source_statute.
    rop, _, _ = _replace_rop()
    rop._op_source_override = OperationSource(statute_id="9999/2020")  # resolved override is 1234/2020
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_nested_lo_target_divergence_fails_closed():
    # sol pass-3 §2: the landed-write boundary reads lo.target; a divergent nested target blocks.
    rop, _, _ = _replace_rop()
    object.__setattr__(rop.op.lo, "target", LegalAddress(path=(("section", "2"),)))
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_nested_lo_action_divergence_fails_closed():
    rop, _, _ = _replace_rop()
    object.__setattr__(rop.op.lo, "action", StructuralAction.REPEAL)  # maps to REPEAL != REPLACE
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_nested_lo_op_id_divergence_fails_closed():
    rop, _, _ = _replace_rop()
    object.__setattr__(rop.op.lo, "op_id", "op:fi:OTHER")
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_empty_statute_id_divergence_fails_closed():
    # sol pass-4: an EMPTY OperationSource.statute_id is emitted as the empty timeline
    # source identity, so it must still equal the projected resolved_source_statute.
    rop, _, _ = _replace_rop()
    rop._op_source_override = OperationSource(statute_id="")  # resolved override is "1234/2020"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_absent_op_source_with_nonempty_resolved_statute_fails_closed():
    # sol pass-5 HIGH: source PRESENCE is timeline-selecting. With resolved_op_source
    # None, snapshot emission falls back to amendment-level source metadata (source_title
    # + group dates), whereas a default-valued concrete source with the same resolved
    # statute preserves its own empty title — the two project identically but emit a
    # DIFFERENT ProvisionVersion.source. v0 must fail closed on the absent-source case
    # even when the resolved source statute is nonempty (distinct from the empty-statute
    # block, which trips on the source-slice statute owner).
    rop, _, _ = _replace_rop()
    rop._op_source_override = None  # resolved_source_statute override stays "1234/2020"
    assert rop.resolved_source_statute == "1234/2020"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_missing_structural_unit_target_norm_fails_closed():
    # sol pass-4: when the address lacks the target_unit_kind structural step, the old
    # resolved_target_label fallback made the target_norm check vacuous. A subsection-only
    # address with target_unit_kind="section" must block (no fallback).
    address = LegalAddress(path=(("subsection", "1"),))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="x")
    lo = LegalOperation(
        op_id="op:fi:1", sequence=0, action=StructuralAction.REPLACE, target=address, payload=payload
    )
    op = AmendmentOp(
        op_id="op:fi:1", op_type=OpType.REPLACE, target_unit_kind="section", source_statute="1234/2020"
    )
    op.lo = lo
    rop = ResolvedOp(
        op=op, muutos_ir=payload, cross_ir=None, amend_sub_ir=None,
        target_norm="5", target_unit_kind="section", op_id="op:fi:1",
    )
    rop.intent = Replace(
        kind=IntentKind.REPLACE, target=NodeTarget(address), payload=cast("Any", payload),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )
    rop._target_address_override = address
    rop._op_source_override = OperationSource(statute_id="1234/2020")
    rop._source_statute_override = "1234/2020"
    rop._provenance = Parsed(grammar_rule_id="R1")
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED
