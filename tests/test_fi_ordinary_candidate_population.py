"""Falsifiers for the FI A3a ordinary candidate-population scaffold."""

from dataclasses import dataclass, replace
import hashlib
import json
from typing import Any, cast

import pytest

from lawvm.core.clause_ast import ClauseAST, RefAmend, ScopedBlock, VerbGroup
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import SourceAnchor
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.filter_result import FilterResult, PendingItem
from lawvm.core.stage_result import (
    CoverageCertificate,
    EvidenceBundle,
    Residual,
    StageResult,
)
from lawvm.core.source_witness import DigestWitness
from lawvm.core.promotion_chain_carriers.hashing import (
    canonical_json_bytes,
    content_address,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.promotion_chain_carriers.transition_account import (
    ResolverBindingAccountRecord,
    capture_resolver_binding_account_record,
)
from lawvm.core.resolver_binding import RUNG_SCOPED_FIND, ResolverBinding, binding_id_for
from lawvm.finland.johtolause.api import ClauseParseResult
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.finland.apply_policy import FiSectionResolverAttempt
from lawvm.finland.ordinary_apply_subject_crosswalk import (
    FiOrdinaryApplySubjectCrosswalk,
    FiOrdinaryApplyResolverAttemptProjection,
    FiOrdinaryApplySubjectCrosswalkCode,
    FiOrdinaryApplySubjectCrosswalkRejection,
    build_fi_ordinary_apply_subject_crosswalk,
    project_fi_ordinary_apply_resolved_operation,
)
from lawvm.finland.ops import SectionPathResolution
from lawvm.finland.promotion_occupancy import _resolver_legal_path_equivalence
from lawvm.finland.source_history_qualification import (
    FiHistoricalSourceResidual,
    FiHistoricalSourceResidualCode,
    build_fi_2026_87_source_history_population,
)
from lawvm.finland.ordinary_candidate_population import (
    FI_ORDINARY_CANDIDATE_FORBIDDEN_SHORTCUTS,
    FI_ORDINARY_UNBOUND_RESOLVER_RULE_ID,
    build_fi_2026_87_ordinary_candidate_dossier,
    _build_fi_2026_87_ordinary_candidate_dossier_production,
)
from lawvm.finland.source_group_binding import bind_fi_source_groups_to_canonical_stage

_AMENDMENT_ID = "2026/87"
_AFFECTED_ID = "2023/127"
_CLAUSE = "typed source group with two members"
_SOURCE_BYTES = _CLAUSE.encode("utf-8")
_SOURCE_ARTIFACT_HASH = "sha256:" + hashlib.sha256(_SOURCE_BYTES).hexdigest()


def _address(label: str) -> LegalAddress:
    return LegalAddress(path=(("section", label),))


def _ref(label: str, span: tuple[int, int]) -> RefAmend:
    witness = ParseWitness(rule_id="fi.test.section_ref", source_span=span)
    return RefAmend(
        action=StructuralAction.REPLACE,
        target=_address(label),
        source_tokens=span,
        witness_rule_id=witness.rule_id,
        parse_witness=witness,
    )


def _parse() -> ClauseParseResult:
    return ClauseParseResult(
        clause_ast=ClauseAST(
            source_text=_CLAUSE,
            verb_groups=(
                VerbGroup(
                    verb=StructuralAction.REPLACE,
                    nodes=(_ref("3", (0, 2)), _ref("4", (2, 4))),
                ),
            ),
        )
    )


def _resolved(label: str, span: tuple[int, int], op_id: str) -> ResolvedOp:
    witness = ParseWitness(rule_id="fi.test.section_ref", source_span=span)
    source = OperationSource(
        statute_id=_AMENDMENT_ID,
        enacted="2026-01-22",
        effective="2026-01-26",
        raw_text=_CLAUSE,
    )
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        text=f"replacement section {label}",
    )
    legal = LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_address(label),
        payload=cast(Any, payload),
        source=source,
        witness_rule_id=witness.rule_id,
        parse_witness=witness,
    )
    amendment_op = AmendmentOp(
        op_id=op_id,
        op_type=OpType.REPLACE,
        source_statute=_AMENDMENT_ID,
        lo=legal,
    )
    resolved = ResolvedOp(
        op=amendment_op,
        muutos_ir=payload,
        cross_ir=None,
        amend_sub_ir=None,
        target_norm=label,
        target_unit_kind="section",
        op_id=op_id,
        _op_type_seed=OpType.REPLACE,
        _op_source_override=source,
        _target_address_override=_address(label),
        _source_statute_override=_AMENDMENT_ID,
    )
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
        Replace,
    )

    resolved.intent = Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(_address(label)),
        payload=cast(Any, payload),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )
    from lawvm.finland.scope import source_names_descendant_scope_below_section

    resolved._source_descendant_scope_result = (
        source_names_descendant_scope_below_section(source, _address(label))
    )
    from lawvm.finland.op_provenance import Parsed

    resolved._provenance = Parsed(grammar_rule_id=witness.rule_id)
    return resolved


def _with_anchor(rop: ResolvedOp) -> ResolvedOp:
    anchor = SourceAnchor(
        source_artifact_id=_AMENDMENT_ID,
        byte_offset=0,
        byte_len=len(_SOURCE_BYTES),
        quote_hash="sha256:" + hashlib.sha256(_SOURCE_BYTES).hexdigest(),
    )
    operation = rop.op.lo
    assert isinstance(operation, LegalOperation)
    assert operation.source is not None
    source = replace(operation.source, source_anchor=anchor)
    legal = replace(operation, source=source)
    shell = replace(rop.op, lo=legal)
    return replace(rop, op=shell, _op_source_override=source)


def _with_group_id(rop: ResolvedOp, group_id: str) -> ResolvedOp:
    operation = rop.op.lo
    assert isinstance(operation, LegalOperation)
    return replace(rop, op=replace(rop.op, lo=replace(operation, group_id=group_id)))


def _population(rops: tuple[ResolvedOp, ...]):
    operations = tuple(
        cast(LegalOperation, rop.op.lo)
        for rop in rops
    )
    population = build_fi_2026_87_source_history_population(
        affecting_bytes=_SOURCE_BYTES,
        affected_bytes=b"2023/127 enacted statute",
        operations=operations,
        affecting_locator="finlex://sd/2026/87/fin/main.xml",
        affected_locator="finlex://sd/2023/127/fin/main.xml",
        affecting_fetched_at="2026-08-12T00:00:00Z",
        affected_fetched_at="2026-08-12T00:00:00Z",
    )
    # The ordinary-candidate positive fixture models the fully-qualified A2
    # carrier.  The builder's default currentness/correction observations are
    # deliberately retained by A2, and A3 now stops on every such residual;
    # strip them here only to keep this synthetic witness on the qualified
    # branch.  Dedicated tests below reintroduce a nonblocking residual.
    return replace(
        population,
        bundles=tuple(replace(bundle, residuals=()) for bundle in population.bundles),
        residuals=(),
    )


def _production_population(rops: tuple[ResolvedOp, ...]):
    operations = tuple(cast(LegalOperation, rop.op.lo) for rop in rops)
    return build_fi_2026_87_source_history_population(
        affecting_bytes=_SOURCE_BYTES,
        affected_bytes=b"2023/127 enacted statute",
        operations=operations,
        affecting_locator="finlex://sd/2026/87/fin/main.xml",
        affected_locator="finlex://sd/2023/127/fin/main.xml",
        affecting_fetched_at="2026-08-12T00:00:00Z",
        affected_fetched_at="2026-08-12T00:00:00Z",
    )


def _payload_finding(target_norm: str) -> Finding:
    return Finding(
        kind="ELAB.PAYLOAD_COMPLETENESS",
        role="observation",
        stage="_elaborate_group",
        detail={
            "kind": "ELAB.PAYLOAD_COMPLETENESS",
            "stage": "group_payload_normalization",
            "detail": {
                "payload_completeness_kind": "complete",
                "reasons": ("no_sparse_or_fragmentary_signals",),
                "tail_policy": "replace_if_target_scope_requires",
            },
            "source_statute": _AMENDMENT_ID,
            "target_unit_kind": "section",
            "target_norm": target_norm,
            "target_chapter": "",
        },
        source_statute=_AMENDMENT_ID,
        blocking=False,
    )


def _stage(*rops: ResolvedOp) -> StageResult[list[ResolvedOp]]:
    return StageResult(
        value=list(rops),
        coverage=CoverageCertificate(
            unit="candidate_ops",
            total=len(rops),
            owned=len(rops),
        ),
    )


def _build(
    *, reordered: bool = False, op_ids: tuple[str, str] = ("op_0", "op_1")
):
    op_3 = _with_anchor(_resolved("3", (0, 2), op_ids[0]))
    op_4 = _with_anchor(_resolved("4", (2, 4), op_ids[1]))
    population = _population((op_3, op_4))
    assert population.valid
    stages = (_stage(op_4, op_3) if reordered else _stage(op_3, op_4),)
    return build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        stages,
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )


def test_two_member_dossier_is_complete_evidence_only_and_non_atomic() -> None:
    dossier = _build()

    assert dossier.valid
    assert len(dossier.source_members) == 2
    assert len(dossier.canonical_members) == 2
    assert len(dossier.members) == 2
    assert dossier.outer_coverage.is_partition()
    assert dossier.outer_coverage.total == 4
    assert dossier.outer_coverage.owned == 4
    assert dossier.outer_coverage.residual == 0
    assert dossier.outer_missing_unit_count == 0
    assert len(dossier.outer_lanes.accepted_items) == 4
    assert not dossier.outer_lanes.rejected_items
    assert dossier.outer_population_root == dossier.recompute_outer_population_root()
    assert all(
        member.outer_population_root == dossier.outer_population_root
        for member in dossier.members
    )
    assert dossier.group_context is not None
    assert dossier.group_context.execution_status == "source_group_atomicity_unproved"
    assert all(member.execution_subject.kind.value == "single" for member in dossier.members)
    assert all(member.resolver_binding_status == "unbound" for member in dossier.members)
    assert all(
        member.selected_claim.source_witness_set_id == dossier.source_population.population_id
        for member in dossier.members
    )
    assert all(
        member.resolver_binding_rule_id == FI_ORDINARY_UNBOUND_RESOLVER_RULE_ID
        for member in dossier.members
    )
    assert not dossier.authorizes_mutation
    assert not dossier.replay_authorized
    assert not dossier.grants_execution_permit
    assert not dossier.proves_legal_interpretation_exhaustiveness
    assert "ATOMIC_GROUP" not in str(dossier.to_canonical_dict())


def _crosswalk_fixture(
    dossier: Any,
    *,
    member_index: int = 0,
) -> FiOrdinaryApplySubjectCrosswalk:
    member = dossier.members[member_index]
    label = member.source_member.target_address[-1][1]
    rop = _with_anchor(
        _resolved(
            label,
            member.source_member.source_span,
            member.canonical_member.operation_id,
        )
    )
    path = (('section', label),)
    binding = ResolverBinding(
        binding_id=binding_id_for(
            op_label=label,
            target_text=label,
            rung_id=RUNG_SCOPED_FIND,
            target_path=path,
        ),
        op_label=label,
        target_text=label,
        target_path=path,
        binding_status="resolved",
        policy_id="fi.test.a5.crosswalk.v1",
        rung_id=RUNG_SCOPED_FIND,
        candidate_count=1,
    )
    apply_member = ExecutionSubjectMember(
        member_ordinal=member.execution_subject.members[0].member_ordinal,
        candidate_claim=member.selected_claim,
        resolver_binding_id=binding.binding_id,
        closed_executable_operation=json.loads(
            canonical_json_bytes(
                member.execution_subject.members[0].closed_executable_operation
            ).decode("utf-8")
        ),
    )
    apply_subject = ExecutionSubjectDescriptor(
        kind=SubjectKind.SINGLE,
        members=(apply_member,),
    )
    resolver_record = capture_resolver_binding_account_record(
        ResolverBindingAccountRecord(
            member_ordinal=apply_member.member_ordinal,
            subject_leaf_hash=apply_member.member_leaf_hash,
            binding=binding,
        )
    )
    attempt = FiSectionResolverAttempt(
        resolution=SectionPathResolution(path=path, rung_id=RUNG_SCOPED_FIND),
        binding=binding,
    )
    equivalence = _resolver_legal_path_equivalence(path, path)
    assert equivalence is not None
    before_state = ImmutableIRStateSnapshot(
        exclusively_owned_root=IRNode(kind=IRNodeKind.BODY, text="ordinary-before")
    )
    result = build_fi_ordinary_apply_subject_crosswalk(
        dossier=dossier,
        ordinary_member=member,
        resolved_op=project_fi_ordinary_apply_resolved_operation(rop),
        apply_subject=apply_subject,
        resolver_record=resolver_record,
        resolver_attempt_projection=(
            FiOrdinaryApplyResolverAttemptProjection.from_attempt(attempt)
        ),
        target_equivalence=equivalence,
        before_state=before_state,
    )
    assert type(result) is FiOrdinaryApplySubjectCrosswalk
    return result


def test_a5_crosswalk_preserves_a3_root_and_recomputes_apply_root() -> None:
    dossier = _build()
    crosswalk = _crosswalk_fixture(dossier)

    assert crosswalk.dossier.dossier_id == dossier.dossier_id
    assert crosswalk.dossier.outer_population_root == dossier.outer_population_root
    assert crosswalk.a3_unbound_subject_root == crosswalk.a3_subject.execution_subject_root
    assert crosswalk.a3_unbound_subject_leaf_hash == crosswalk.a3_member.member_leaf_hash
    assert crosswalk.apply_subject_root == crosswalk.apply_subject.recompute_root()
    assert crosswalk.apply_subject_leaf_hash == crosswalk.apply_member.recompute_leaf_hash()
    assert crosswalk.apply_subject_root != crosswalk.a3_unbound_subject_root
    assert crosswalk.apply_subject_leaf_hash != crosswalk.a3_unbound_subject_leaf_hash
    assert crosswalk.resolver_binding_account_leaf_hash == (
        crosswalk.resolver_record.recompute_leaf_hash()
    )
    assert crosswalk.crosswalk_root == crosswalk.recompute_root()
    assert not crosswalk.authorizes_mutation
    assert not crosswalk.replay_authorized
    assert crosswalk.to_canonical_dict()["crosswalk_root"] == crosswalk.crosswalk_root


@pytest.mark.parametrize(
    "tamper",
    ("claim", "resolver", "attempt", "target"),
)
def test_a5_crosswalk_rejects_detached_or_swapped_live_facts(tamper: str) -> None:
    dossier = _build()
    crosswalk = _crosswalk_fixture(dossier)
    member = dossier.members[0]
    kwargs = {
        "dossier": dossier,
        "ordinary_member": member,
        "resolved_op": crosswalk.resolved_op,
        "apply_subject": crosswalk.apply_subject,
        "resolver_record": crosswalk.resolver_record,
        "resolver_attempt_projection": crosswalk.resolver_attempt_projection,
        "target_equivalence": crosswalk.target_equivalence,
        "before_state": crosswalk.before_state,
    }
    if tamper == "claim":
        other = dossier.members[1].selected_claim
        apply_member = ExecutionSubjectMember(
            member_ordinal=0,
            candidate_claim=other,
            resolver_binding_id=crosswalk.resolver_record.binding.binding_id,
            closed_executable_operation=json.loads(
                canonical_json_bytes(
                    dossier.members[1]
                    .execution_subject.members[0]
                    .closed_executable_operation
                ).decode("utf-8")
            ),
        )
        kwargs["apply_subject"] = ExecutionSubjectDescriptor(
            kind=SubjectKind.SINGLE,
            members=(apply_member,),
        )
    elif tamper == "resolver":
        other_path = (("section", "other"),)
        other_binding = ResolverBinding(
            binding_id=binding_id_for(
                op_label="other",
                target_text="other",
                rung_id=RUNG_SCOPED_FIND,
                target_path=other_path,
            ),
            op_label="other",
            target_text="other",
            target_path=other_path,
            binding_status="resolved",
            policy_id="fi.test.a5.crosswalk.v1",
            rung_id=RUNG_SCOPED_FIND,
            candidate_count=1,
        )
        kwargs["resolver_record"] = ResolverBindingAccountRecord(
            member_ordinal=0,
            subject_leaf_hash=crosswalk.apply_member.member_leaf_hash,
            binding=other_binding,
        )
    elif tamper == "attempt":
        kwargs["resolver_attempt_projection"] = (
            FiOrdinaryApplyResolverAttemptProjection.from_attempt(
                FiSectionResolverAttempt(
                    resolution=SectionPathResolution(
                        path=(("section", "other"),),
                        rung_id=RUNG_SCOPED_FIND,
                    ),
                    binding=crosswalk.resolver_record.binding,
                )
            )
        )
    else:
        other_equivalence = _resolver_legal_path_equivalence(
            (("section", "other"),),
            (("section", "other"),),
        )
        assert other_equivalence is not None
        kwargs["target_equivalence"] = other_equivalence
    result = build_fi_ordinary_apply_subject_crosswalk(**kwargs)
    assert type(result) is FiOrdinaryApplySubjectCrosswalkRejection
    assert result.code in {
        FiOrdinaryApplySubjectCrosswalkCode.APPLY_SUBJECT_MISMATCH,
        FiOrdinaryApplySubjectCrosswalkCode.RESOLVER_ENVELOPE_MISMATCH,
        FiOrdinaryApplySubjectCrosswalkCode.RESOLVER_ATTEMPT_INVALID,
        FiOrdinaryApplySubjectCrosswalkCode.TARGET_EQUIVALENCE_MISMATCH,
        FiOrdinaryApplySubjectCrosswalkCode.RESOLVED_OPERATION_MISMATCH,
        FiOrdinaryApplySubjectCrosswalkCode.INPUT_SHAPE_INVALID,
    }
    assert set(FI_ORDINARY_CANDIDATE_FORBIDDEN_SHORTCUTS) >= {
        "canonical_list_position",
        "execution_authorization",
    }


def test_a3b_production_policy_requires_exact_payload_finding_pair() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _production_population((op_3, op_4))
    stage = replace(
        _stage(op_3, op_4),
        findings=(_payload_finding("3"), _payload_finding("4")),
    )

    positive = _build_fi_2026_87_ordinary_candidate_dossier_production(
        _parse(),
        (stage,),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )
    assert positive.valid

    extra_detail = dict(_payload_finding("3").detail)
    extra_detail["unexpected_producer_field"] = "must not be admitted"
    extra_field = replace(_payload_finding("3"), detail=extra_detail)

    for findings in (
        (_payload_finding("3"),),
        (_payload_finding("3"), _payload_finding("3")),
        (),
        (extra_field, _payload_finding("4")),
    ):
        dossier = _build_fi_2026_87_ordinary_candidate_dossier_production(
            _parse(),
            (replace(stage, findings=findings),),
            source_population=population,
            source_artifact_hash=_SOURCE_ARTIFACT_HASH,
        )
        assert not dossier.valid
        assert any(
            residual.code == "FI_ORDINARY_A3B_STAGE_FINDING_SET_MISMATCH"
            for residual in dossier.residuals
        )


def test_a3b_production_policy_requires_each_a2_nonclaim_owner() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _production_population((op_3, op_4))
    stage = replace(
        _stage(op_3, op_4),
        findings=(_payload_finding("3"), _payload_finding("4")),
    )

    variants = (
        replace(population, residuals=()),
        replace(
            population,
            bundles=tuple(
                replace(bundle, residuals=()) for bundle in population.bundles
            ),
        ),
        replace(
            population,
            residuals=(),
            bundles=tuple(
                replace(bundle, residuals=()) for bundle in population.bundles
            ),
        ),
    )
    for variant in variants:
        dossier = _build_fi_2026_87_ordinary_candidate_dossier_production(
            _parse(),
            (stage,),
            source_population=variant,
            source_artifact_hash=_SOURCE_ARTIFACT_HASH,
        )
        assert not dossier.valid
        assert any(
            residual.code == "FI_ORDINARY_A3B_SOURCE_NONCLAIM_SET_MISMATCH"
            for residual in dossier.residuals
        )


def test_canonical_stage_order_does_not_change_dossier_identity() -> None:
    assert _build().dossier_id == _build(reordered=True).dossier_id


def test_candidate_member_rows_cannot_be_swapped_between_source_members() -> None:
    dossier = _build()

    swapped = replace(dossier, members=(dossier.members[1], dossier.members[0]))

    assert not swapped.valid


def test_subject_and_occurrence_links_are_checked_at_member_construction() -> None:
    dossier = _build()
    first, second = dossier.members

    with pytest.raises(ValueError, match="execution subject"):
        replace(first, execution_subject=second.execution_subject)
    with pytest.raises(ValueError, match="occurrence/effect"):
        replace(first, occurrence_id=second.occurrence_id, effect_id=second.effect_id)
    with pytest.raises(ValueError, match="outer root"):
        replace(first, outer_population_root="sha256:" + "0" * 64)


def test_population_unit_and_candidate_ids_bind_the_current_outer_root() -> None:
    dossier = _build()
    first = dossier.members[0]
    unit = dossier.outer_lanes.accepted_items[0]

    with pytest.raises(ValueError, match="unit_id must bind"):
        replace(unit, unit_id="sha256:" + "a" * 64)
    with pytest.raises(ValueError, match="candidate record identity"):
        replace(first, outer_population_root="sha256:" + "b" * 64)


def test_pending_outer_lane_cannot_make_a_dossier_valid() -> None:
    dossier = _build()
    pending = PendingItem(
        item=dossier.outer_lanes.accepted_items[0],
        reason="deferred test lane",
        reason_code="FI_TEST_PENDING",
        condition="later_instrument",
    )
    tampered = replace(
        dossier,
        outer_lanes=FilterResult(
            accepted_items=dossier.outer_lanes.accepted_items,
            pending_items=(pending,),
        ),
    )

    assert not tampered.valid
    assert tampered.outer_lanes.pending_items


def test_multiple_canonical_stages_are_retained_as_rejected_units() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (_stage(op_3), _stage(op_4)),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.outer_coverage.total == 4
    assert dossier.outer_missing_unit_count == 0
    assert len(dossier.outer_lanes.rejected_items) == 4
    assert len(
        [
            item
            for item in dossier.outer_lanes.rejected_items
            if item.item.unit_kind == "canonical_member"
        ]
    ) == 2
    assert dossier.members == ()


def test_multiple_canonical_stages_retain_each_stage_diagnostic() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    second_stage = StageResult(
        value=[op_4],
        residuals=(
            Residual(
                kind="FI_TEST_SECOND_STAGE_RESIDUAL",
                reason="second stage retained source text",
                text="second stage offending clause",
                blocking=False,
            ),
        ),
        findings=(
            Finding(
                kind="PARSE.DUPLICATE_TARGET_OP",
                role="observation",
                stage="fi.test.second",
                detail={"message": "second stage finding"},
                blocking=False,
            ),
        ),
        coverage=CoverageCertificate(
            unit="candidate_ops",
            total=1,
            owned=1,
        ),
    )

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (_stage(op_3), second_stage),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.outer_population_root == dossier.recompute_outer_population_root()
    assert any("second stage offending clause" in item.detail for item in dossier.residuals)
    assert any("second stage finding" in item.detail for item in dossier.residuals)


def test_non_stage_canonical_tuple_member_is_retained_as_a_residual() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        cast(Any, (object(),)),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert any(
        item.code == "FI_ORDINARY_CANONICAL_STAGE_MALFORMED"
        for item in dossier.residuals
    )


def test_rejected_producer_operation_id_does_not_change_outer_identity() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    foreign_a = _with_anchor(_resolved("5", (4, 6), "op_foreign"))
    foreign_b = _with_anchor(_resolved("5", (4, 6), "producer-renamed"))
    population = _population((op_3, op_4))

    first = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (_stage(op_3, foreign_a),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )
    second = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (_stage(op_3, foreign_b),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert first.outer_population_root == second.outer_population_root
    assert first.dossier_id == second.dossier_id


def test_multiple_source_groups_are_retained_as_rejected_units() -> None:
    parsed = _parse()
    group = parsed.clause_ast.verb_groups[0]
    parsed = replace(
        parsed,
        clause_ast=replace(
            parsed.clause_ast,
            verb_groups=(group, group),
        ),
    )
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        parsed,
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.outer_coverage.total == 6
    assert dossier.outer_missing_unit_count == 0
    assert len(
        [
            item
            for item in dossier.outer_lanes.rejected_items
            if item.item.unit_kind == "source_member"
        ]
    ) == 4
    assert len(
        [
            item
            for item in dossier.outer_lanes.rejected_items
            if item.item.unit_kind == "canonical_member"
        ]
    ) == 2


def test_address_root_and_ordinal_mismatch_cannot_collapse_to_path_only() -> None:
    parsed = _parse()
    group = parsed.clause_ast.verb_groups[0]
    rooted_target = LegalAddress(path=(('section', '3'),), root="supplements")
    ordinal_target = LegalAddress(path=(('section', '4'),), ordinals=((0, 2),))
    parsed = replace(
        parsed,
        clause_ast=replace(
            parsed.clause_ast,
            verb_groups=(
                replace(
                    group,
                    nodes=(
                        replace(group.nodes[0], target=rooted_target),
                        replace(group.nodes[1], target=ordinal_target),
                    ),
                ),
            ),
        ),
    )
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        parsed,
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.members == ()
    assert any(
        item.code == "FI_ORDINARY_CANONICAL_MEMBER_MISSING"
        for item in dossier.residuals
    )


def test_non_refamend_source_member_is_a_typed_rejection_not_a_crash() -> None:
    parsed = _parse()
    group = parsed.clause_ast.verb_groups[0]
    wrapped = ScopedBlock(scope=_address("chapter-1"), children=(group.nodes[0],))
    parsed = replace(
        parsed,
        clause_ast=replace(
            parsed.clause_ast,
            verb_groups=(replace(group, nodes=(wrapped, group.nodes[1])),),
        ),
    )
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        parsed,
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.members == ()
    assert len(
        [
            item
            for item in dossier.outer_lanes.rejected_items
            if item.item.unit_kind == "source_member"
        ]
    ) == 2


def test_governing_group_action_mismatch_is_blocking() -> None:
    parsed = _parse()
    group = parsed.clause_ast.verb_groups[0]
    parsed = replace(
        parsed,
        clause_ast=replace(
            parsed.clause_ast,
            verb_groups=(replace(group, verb=StructuralAction.INSERT),),
        ),
    )
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        parsed,
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert any(
        item.code == "FI_ORDINARY_SOURCE_ACTION_MISMATCH"
        for item in dossier.residuals
    )
    assert dossier.members == ()


def test_exception_source_member_cannot_mint_an_ordinary_candidate() -> None:
    parsed = _parse()
    group = parsed.clause_ast.verb_groups[0]
    parsed = replace(
        parsed,
        clause_ast=replace(
            parsed.clause_ast,
            verb_groups=(
                replace(
                    group,
                    nodes=(
                        replace(group.nodes[0], is_exception=True),
                        group.nodes[1],
                    ),
                ),
            ),
        ),
    )
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        parsed,
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.members == ()
    assert any(
        item.code == "FI_ORDINARY_SOURCE_EXCEPTION_MEMBER"
        for item in dossier.residuals
    )
    assert len(dossier.outer_lanes.rejected_items) == 2
    assert dossier.dossier_id != _build().dossier_id


def test_witnessless_source_member_is_retained_as_a_rejected_outer_unit() -> None:
    parsed = _parse()
    group = parsed.clause_ast.verb_groups[0]
    parsed = replace(
        parsed,
        clause_ast=replace(
            parsed.clause_ast,
            verb_groups=(
                replace(
                    group,
                    nodes=(
                        replace(
                            group.nodes[0],
                            parse_witness=None,
                            source_tokens=None,
                            witness_rule_id=None,
                        ),
                        group.nodes[1],
                    ),
                ),
            ),
        ),
    )
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        parsed,
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.members == ()
    assert dossier.outer_missing_unit_count == 0
    assert any(
        item.item.unit_kind == "source_member"
        and item.reason_code == "FI_ORDINARY_SOURCE_OBSERVATION_REJECTED"
        for item in dossier.outer_lanes.rejected_items
    )


def test_upstream_stage_unowned_unit_is_carried_into_outer_missing_count() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    stage = StageResult(
        value=[op_3, op_4],
        coverage=CoverageCertificate(
            unit="candidate_ops",
            total=3,
            owned=2,
            residual=1,
        ),
    )

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (stage,),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.outer_coverage.total == 5
    assert dossier.outer_coverage.owned == 4
    assert dossier.outer_coverage.residual == 1
    assert dossier.outer_missing_unit_count == 1
    assert dossier.members == ()


def test_nonblocking_upstream_stage_residual_is_still_a_population_stop() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    stage = StageResult(
        value=[op_3, op_4],
        residuals=(
            Residual(
                kind="FI_TEST_NONBLOCKING_STAGE_RESIDUAL",
                reason="producer retained a nonblocking diagnostic",
                blocking=False,
            ),
        ),
        coverage=CoverageCertificate(
            unit="candidate_ops",
            total=2,
            owned=2,
        ),
    )

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (stage,),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.members == ()
    assert any(
        item.code == "FI_ORDINARY_CANONICAL_STAGE_RESIDUAL"
        and "producer retained" in item.detail
        for item in dossier.residuals
    )


def test_observed_but_unowned_stage_value_is_not_double_counted() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    stage = StageResult(
        value=[op_3, op_4],
        residuals=(
            Residual(
                kind="FI_TEST_OBSERVED_UNOWNED",
                reason="one observed value was not upstream-owned",
                blocking=True,
            ),
        ),
        coverage=CoverageCertificate(
            unit="candidate_ops",
            total=2,
            owned=1,
            residual=1,
        ),
    )

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (stage,),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.outer_coverage.total == 4
    assert dossier.outer_coverage.owned == 4
    assert dossier.outer_missing_unit_count == 0
    assert dossier.members == ()


def test_nonblocking_upstream_stage_finding_is_not_dropped() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    stage = StageResult(
        value=[op_3, op_4],
        findings=(
            Finding(
                kind="PARSE.DUPLICATE_TARGET_OP",
                role="observation",
                stage="fi.test",
                detail={"message": "producer retained a nonblocking finding"},
                blocking=False,
            ),
        ),
        coverage=CoverageCertificate(
            unit="candidate_ops",
            total=2,
            owned=2,
        ),
    )

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (stage,),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.members == ()
    assert any(
        item.code == "FI_ORDINARY_CANONICAL_STAGE_FINDING"
        and "producer retained" in item.detail
        for item in dossier.residuals
    )


def test_foreign_stage_coverage_unit_cannot_certify_canonical_operations() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    stage = replace(
        _stage(op_3, op_4),
        coverage=CoverageCertificate(
            unit="tokens",
            total=2,
            owned=2,
        ),
    )

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (stage,),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.members == ()
    assert any(
        item.code == "FI_ORDINARY_CANONICAL_STAGE_UNIT_MISMATCH"
        for item in dossier.residuals
    )


def test_canonical_stage_residual_payload_changes_the_outer_account() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    def build_with_text(text: str):
        return build_fi_2026_87_ordinary_candidate_dossier(
            _parse(),
            (
                StageResult(
                    value=[op_3, op_4],
                    residuals=(
                        Residual(
                            kind="FI_TEST_RESIDUAL",
                            reason="same reason",
                            source_unit_id="op_0",
                            char_start=0,
                            char_end=len(text),
                            text=text,
                            blocking=False,
                        ),
                    ),
                    coverage=CoverageCertificate(
                        unit="candidate_ops",
                        total=2,
                        owned=2,
                    ),
                ),
            ),
            source_population=population,
            source_artifact_hash=_SOURCE_ARTIFACT_HASH,
        )

    first = build_with_text("first stage text")
    second = build_with_text("different stage text")

    assert not first.valid and not second.valid
    assert first.dossier_id != second.dossier_id
    assert first.outer_population_root != second.outer_population_root
    assert any("first stage text" in item.detail for item in first.residuals)
    assert any("different stage text" in item.detail for item in second.residuals)


def test_canonical_stage_evidence_is_carried_into_the_dossier() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    witness = DigestWitness(digest_algorithm="sha256", digest="a" * 64)
    stage = StageResult(
        value=[op_3, op_4],
        evidence=EvidenceBundle(witnesses=(witness,)),
        coverage=CoverageCertificate(
            unit="candidate_ops",
            total=2,
            owned=2,
        ),
    )

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (stage,),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert dossier.valid
    assert dossier.canonical_evidence.witnesses == (witness,)
    evidence = dossier.to_canonical_dict()["canonical_evidence"]
    assert evidence == [
        {
            "kind": "digest",
            "digest_algorithm": "sha256",
            "digest": "a" * 64,
        }
    ]


def test_nonblocking_parser_finding_is_not_dropped() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    parsed = replace(
        _parse(),
        findings=(
            Finding(
                kind="PARSE.DUPLICATE_TARGET_OP",
                role="observation",
                stage="fi.test",
                detail={"message": "parser retained a nonblocking finding"},
                blocking=False,
            ),
        ),
    )

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        parsed,
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.members == ()
    assert any(
        item.code == "FI_ORDINARY_SOURCE_PARSE_FINDING"
        and "parser retained" in item.detail
        for item in dossier.residuals
    )


def test_parse_residual_payload_changes_the_dossier_and_outer_root() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    first = build_fi_2026_87_ordinary_candidate_dossier(
        replace(_parse(), residuals=[{"kind": "A", "text": "first offending clause"}]),
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )
    second = build_fi_2026_87_ordinary_candidate_dossier(
        replace(_parse(), residuals=[{"kind": "B", "text": "different offending clause"}]),
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not first.valid and not second.valid
    assert first.dossier_id != second.dossier_id
    assert first.outer_population_root != second.outer_population_root
    assert any("first offending clause" in item.detail for item in first.residuals)
    assert any("different offending clause" in item.detail for item in second.residuals)


def test_nonblocking_source_population_residual_is_not_dropped() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    dirty = replace(
        population,
        residuals=(
            FiHistoricalSourceResidual(
                code=FiHistoricalSourceResidualCode.CURRENTNESS_NOT_COMPUTED,
                subject="2026/87",
                detail="source currentness remains an observation",
                blocking=False,
            ),
        ),
    )

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (_stage(op_3, op_4),),
        source_population=dirty,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.members == ()
    assert any(
        item.code == "FI_ORDINARY_SOURCE_POPULATION_RESIDUAL"
        and "currentness remains" in item.detail
        for item in dossier.residuals
    )


def test_nonblocking_source_bundle_residual_is_not_dropped() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    bundle = population.bundles[0]
    dirty_bundle = replace(
        bundle,
        residuals=(
            FiHistoricalSourceResidual(
                code=FiHistoricalSourceResidualCode.CORRECTION_NOT_COMPUTED,
                subject="2026/87",
                detail="bundle correction remains an observation",
                blocking=False,
            ),
        ),
    )
    dirty = replace(
        population,
        bundles=(dirty_bundle, population.bundles[1]),
    )

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (_stage(op_3, op_4),),
        source_population=dirty,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.members == ()
    assert any(
        item.code == "FI_ORDINARY_SOURCE_BUNDLE_RESIDUAL"
        and "bundle correction remains" in item.detail
        for item in dossier.residuals
    )


def test_canonical_group_marker_cannot_be_reinterpreted_as_two_singletons() -> None:
    op_3 = _with_group_id(_with_anchor(_resolved("3", (0, 2), "op_0")), "atomic-looking")
    op_4 = _with_group_id(_with_anchor(_resolved("4", (2, 4), "op_1")), "atomic-looking")
    population = _population(
        (
            _with_anchor(_resolved("3", (0, 2), "op_0")),
            _with_anchor(_resolved("4", (2, 4), "op_1")),
        )
    )

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert any(
        item.code == "FI_ORDINARY_CANONICAL_GROUP_MARKER_PRESENT"
        for item in dossier.residuals
    )
    assert dossier.members == ()


def test_parser_source_order_mismatch_is_residual_not_a_new_identity() -> None:
    parsed = _parse()
    group = parsed.clause_ast.verb_groups[0]
    reversed_parse = replace(
        parsed,
        clause_ast=replace(
            parsed.clause_ast,
            verb_groups=(replace(group, nodes=tuple(reversed(group.nodes))),),
        ),
    )
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        reversed_parse,
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert any(
        item.code == "FI_ORDINARY_SOURCE_MEMBER_ORDER_MISMATCH"
        for item in dossier.residuals
    )
    assert dossier.members == ()


def test_legacy_parser_lane_cannot_mint_grammar_owned_candidates() -> None:
    parsed = replace(_parse(), parser_lane="legacy_reference_fallback")
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        parsed,
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.members == ()
    assert any(
        item.code == "FI_ORDINARY_SOURCE_PARSER_LANE_UNQUALIFIED"
        for item in dossier.residuals
    )


def test_new_owner_reproduces_legacy_group_membership_without_consuming_it() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )
    legacy = bind_fi_source_groups_to_canonical_stage(
        _parse(),
        (_stage(op_3, op_4),),
        amendment_id=_AMENDMENT_ID,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert dossier.valid
    assert not legacy.residuals
    assert len(legacy.value) == 1
    assert legacy.value[0].execution_status.value == "source_group_atomicity_unproved"
    assert dossier.outer_lanes.rejected_items == ()
    assert dossier.outer_population_root == dossier.recompute_outer_population_root()
    assert not dossier.authorizes_mutation
    assert {
        (item.action, item.target_address, item.source_span)
        for item in dossier.source_members
    } == {
        (
            item.source_member.action.value,
            item.source_member.target.path,
            item.source_member.source_span,
        )
        for item in legacy.value[0].members
    }


def test_producer_display_operation_ids_are_compatibility_evidence_only() -> None:
    original = _build()
    renamed = _build(op_ids=("producer-a", "producer-b"))

    assert original.dossier_id == renamed.dossier_id
    assert original.to_canonical_dict()["canonical_member_compatibility"] != renamed.to_canonical_dict()["canonical_member_compatibility"]


def test_display_operation_evidence_must_remain_bound_to_the_subject() -> None:
    dossier = _build()
    member = dossier.members[0]
    forged_canonical = replace(
        member.canonical_member,
        operation_id="forged-display-id",
    )

    with pytest.raises(ValueError, match="operation_id"):
        replace(member, canonical_member=forged_canonical)


@pytest.mark.parametrize(
    ("field", "value"),
    (("rule_id", "fi.attacker.rule"), ("source_span", (10, 12))),
)
def test_parser_witness_rule_and_span_are_crosswalk_bound(
    field: str,
    value: Any,
) -> None:
    dossier = _build()
    member = dossier.members[0]
    forged_canonical = replace(member.canonical_member, **{field: value})

    with pytest.raises(ValueError, match="candidate record identity|canonical member"):
        replace(member, canonical_member=forged_canonical)


def test_parser_witness_hash_is_crosswalk_bound() -> None:
    dossier = _build()
    member = dossier.members[0]
    canonical = member.canonical_member
    forged_parse_witness_hash = "sha256:" + "f" * 64
    forged_member_id = content_address(
        "fi_ordinary_canonical_member",
        {
            "source_member_id": canonical.source_member_id,
            "intrinsic_operation_id": canonical.intrinsic_operation_id,
            "occurrence_id": canonical.occurrence_id,
            "effect_id": canonical.effect_id,
            "execution_identity_digest": canonical.execution_identity_digest,
            "semantic_projection_hash": canonical.semantic_projection_hash,
            "anchor_digest": canonical.anchor_digest,
            "parse_witness_hash": forged_parse_witness_hash,
        },
    )
    forged_canonical = replace(
        canonical,
        member_id=forged_member_id,
        parse_witness_hash=forged_parse_witness_hash,
    )

    with pytest.raises(ValueError, match="candidate record identity|canonical member"):
        replace(member, canonical_member=forged_canonical)


def test_execution_subject_intrinsic_identity_tamper_is_rejected() -> None:
    dossier = _build()
    member = dossier.members[0]
    subject_member = member.execution_subject.members[0]
    # Clone through the explicit detached projection boundary.  The live member
    # carrier is a deep-frozen Mapping and is not a mutable wire payload.
    closed = json.loads(
        json.dumps(subject_member.to_canonical_dict()["closed_executable_operation"])
    )
    identity = dict(cast(dict[str, Any], closed["operation_identity"]))
    identity["intrinsic_operation_id"] = "fi-op:v1:attacker-supplied"
    closed["operation_identity"] = identity
    forged_subject_member = replace(
        subject_member,
        closed_executable_operation=closed,
    )
    forged_subject = replace(
        member.execution_subject,
        members=(forged_subject_member,),
    )

    with pytest.raises(ValueError, match="execution subject identity"):
        replace(member, execution_subject=forged_subject)


def test_dossier_candidate_rows_must_refer_to_the_dossier_owned_leaf() -> None:
    dossier = _build()
    rebuilt_source = replace(dossier.source_members[0])
    tampered = replace(
        dossier,
        source_members=(rebuilt_source, dossier.source_members[1]),
    )

    assert rebuilt_source == dossier.source_members[0]
    assert rebuilt_source is not dossier.source_members[0]
    assert not tampered.valid


def test_source_member_rejects_list_shaped_semantic_address() -> None:
    dossier = _build()

    with pytest.raises(TypeError, match="target_address"):
        replace(
            dossier.source_members[0],
            target_address=[["section", "3"]],
        )


def test_outer_lanes_reject_duck_typed_population_units() -> None:
    dossier = _build()

    @dataclass(frozen=True)
    class FakeUnit:
        unit_id: str
        unit_kind: str
        subject_id: str

        def to_canonical_dict(self) -> dict[str, Any]:
            return {
                "schema": "lawvm.fi.ordinary_population_unit.v1",
                "unit_id": self.unit_id,
                "unit_kind": self.unit_kind,
                "subject_id": self.subject_id,
            }

    fake_units = tuple(
        FakeUnit(item.unit_id, item.unit_kind, item.subject_id)
        for item in dossier.outer_lanes.accepted_items
    )
    lanes = FilterResult(accepted_items=fake_units)

    with pytest.raises(TypeError, match="FiOrdinaryPopulationUnit"):
        replace(dossier, outer_lanes=lanes)


def test_population_unit_kind_binds_observation_domain() -> None:
    dossier = _build()
    canonical_unit = next(
        item
        for item in dossier.outer_lanes.accepted_items
        if item.unit_kind == "canonical_member"
    )
    source_observation = next(
        item.observation
        for item in dossier.outer_lanes.accepted_items
        if item.unit_kind == "source_member"
    )

    with pytest.raises(ValueError, match="observation domain"):
        replace(
            canonical_unit,
            subject_id=source_observation.observation_id,
            observation=source_observation,
        )


def test_outer_lane_permutation_does_not_change_dossier_identity() -> None:
    dossier = _build()
    permuted_lanes = replace(
        dossier.outer_lanes,
        accepted_items=tuple(reversed(dossier.outer_lanes.accepted_items)),
    )
    permuted = replace(dossier, outer_lanes=permuted_lanes)

    assert permuted.valid
    assert permuted.outer_population_root == dossier.outer_population_root
    assert permuted.dossier_id == dossier.dossier_id


def test_canonical_member_permutation_does_not_change_dossier_identity() -> None:
    dossier = _build()
    permuted = replace(
        dossier,
        canonical_members=tuple(reversed(dossier.canonical_members)),
    )

    assert permuted.valid
    assert permuted.outer_population_root == dossier.outer_population_root
    assert permuted.dossier_id == dossier.dossier_id


def test_accepted_observation_descriptor_is_recomputed_from_its_owner() -> None:
    dossier = _build()
    source_unit = next(
        item
        for item in dossier.outer_lanes.accepted_items
        if item.unit_kind == "source_member"
    )
    observation_body = source_unit.observation._identity_body()
    observation_body["action"] = "forged"
    forged_observation = replace(
        source_unit.observation,
        observation_id=content_address(
            source_unit.observation.identity_domain,
            observation_body,
        ),
        action="forged",
    )
    forged_unit = replace(
        source_unit,
        unit_id=content_address(
            "fi_ordinary_population_unit",
            {
                "unit_kind": source_unit.unit_kind,
                "subject_id": forged_observation.observation_id,
            },
        ),
        subject_id=forged_observation.observation_id,
        observation=forged_observation,
    )
    accepted = tuple(
        forged_unit if item is source_unit else item
        for item in dossier.outer_lanes.accepted_items
    )
    tampered = replace(
        dossier,
        outer_lanes=replace(dossier.outer_lanes, accepted_items=accepted),
    )

    assert not tampered.valid


def test_group_context_rejects_duck_typed_context() -> None:
    dossier = _build()

    @dataclass(frozen=True)
    class FakeGroup:
        group_id: str
        member_ids: tuple[str, ...]
        execution_status: str

    fake_group = FakeGroup(
        dossier.group_context.group_id if dossier.group_context is not None else "fake",
        dossier.group_context.member_ids if dossier.group_context is not None else (),
        "source_group_atomicity_unproved",
    )

    with pytest.raises(TypeError, match="FiOrdinaryGroupContext"):
        replace(dossier, group_context=fake_group)


@pytest.mark.parametrize("mutation", ("missing", "duplicate", "foreign"))
def test_outer_population_mutations_are_blocking(mutation: str) -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    assert population.valid
    if mutation == "missing":
        stage = _stage(op_3)
    elif mutation == "duplicate":
        stage = _stage(op_3, op_3)
    else:
        foreign = _with_anchor(_resolved("5", (4, 6), "op_foreign"))
        stage = _stage(op_3, foreign)

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (stage,),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )
    assert not dossier.valid
    assert dossier.residuals
    assert any(item.blocking for item in dossier.residuals)
    assert dossier.members == ()
    assert dossier.outer_lanes.rejected_items
    assert all(
        rejected.item.observation.to_canonical_dict()["observation_id"]
        == rejected.item.subject_id
        for rejected in dossier.outer_lanes.rejected_items
    )
    canonical_rejected = tuple(
        rejected
        for rejected in dossier.outer_lanes.rejected_items
        if rejected.item.unit_kind == "canonical_member"
    )
    if canonical_rejected:
        assert any(
            rejected.item.observation.action == "replace"
            and rejected.item.observation.target_address
            and rejected.item.observation.parse_witness_hash is not None
            for rejected in canonical_rejected
        )


def test_surplus_typed_source_members_remain_accounted_and_do_not_mint_candidates() -> None:
    parsed = _parse()
    group = parsed.clause_ast.verb_groups[0]
    parsed = replace(
        parsed,
        clause_ast=replace(
            parsed.clause_ast,
            verb_groups=(replace(group, nodes=(*group.nodes, _ref("5", (4, 6)))),),
        ),
    )
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        parsed,
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert len(dossier.source_members) == 3
    assert len(dossier.canonical_members) == 2
    assert dossier.outer_coverage.total == 5
    assert dossier.outer_coverage.owned == 4
    assert dossier.outer_coverage.residual == 1
    assert dossier.outer_missing_unit_count == 0
    assert len(dossier.outer_lanes.accepted_items) == 4
    assert len(dossier.outer_lanes.rejected_items) == 1
    assert dossier.members == ()


def test_invalid_a2_population_cannot_be_used_as_a_singleton_shortcut() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    invalid = replace(population, bundles=())

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (_stage(op_3, op_4),),
        source_population=invalid,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )
    assert not dossier.valid
    assert any(
        item.code == "FI_ORDINARY_SOURCE_POPULATION_UNQUALIFIED"
        for item in dossier.residuals
    )
    assert dossier.members == ()


def test_dossier_validity_rechecks_a2_occurrence_effect_pairs() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    forged_occurrence = replace(
        population.occurrences[0],
        effect_id="sha256:" + "f" * 64,
    )
    forged_population = replace(
        population,
        occurrences=(forged_occurrence, population.occurrences[1]),
    )

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (_stage(op_3, op_4),),
        source_population=forged_population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert forged_population.valid
    assert not dossier.valid
    assert dossier.members == ()


def test_foreign_source_artifact_cannot_bind_the_outer_dossier() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (_stage(op_3, op_4),),
        source_population=population,
        source_artifact_hash="sha256:" + "f" * 64,
    )

    assert not dossier.valid
    assert dossier.members == ()
    assert any(
        item.code == "FI_ORDINARY_SOURCE_ARTIFACT_MISMATCH"
        for item in dossier.residuals
    )


def test_fixed_witness_rejects_a_mutually_fabricated_5_6_member_set() -> None:
    base = _parse()
    parsed = replace(
        base,
        clause_ast=replace(
            base.clause_ast,
            verb_groups=(
                replace(
                    base.clause_ast.verb_groups[0],
                    nodes=(_ref("5", (0, 2)), _ref("6", (2, 4))),
                ),
            ),
        ),
    )
    op_5 = _with_anchor(_resolved("5", (0, 2), "op_0"))
    op_6 = _with_anchor(_resolved("6", (2, 4), "op_1"))
    population = _population((op_5, op_6))

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        parsed,
        (_stage(op_5, op_6),),
        source_population=population,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert not dossier.valid
    assert dossier.members == ()
    assert any(
        item.code == "FI_ORDINARY_SOURCE_WITNESS_SEMANTICS_MISMATCH"
        for item in dossier.residuals
    )


def test_scoped_2022_profile_cannot_be_relabelled_as_the_unscoped_witness() -> None:
    op_3 = _with_anchor(_resolved("3", (0, 2), "op_0"))
    op_4 = _with_anchor(_resolved("4", (2, 4), "op_1"))
    population = _population((op_3, op_4))
    relabelled = replace(
        population,
        profile_rule_id="fi.source_history.historical_bundle.2022_526_2021_978.v1",
        affecting_work_id="2022/526",
        affected_work_id="2021/978",
    )

    dossier = build_fi_2026_87_ordinary_candidate_dossier(
        _parse(),
        (_stage(op_3, op_4),),
        source_population=relabelled,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )
    assert not dossier.valid
    assert any(
        item.code == "FI_ORDINARY_SOURCE_POPULATION_PROFILE_MISMATCH"
        for item in dossier.residuals
    )


def test_dossier_validity_rechecks_the_exact_source_profile_rule() -> None:
    dossier = _build()
    relabelled_population = replace(
        dossier.source_population,
        profile_rule_id="fi.source_history.other_profile.v1",
    )
    tampered = replace(dossier, source_population=relabelled_population)

    assert not tampered.valid


def test_actual_candidate_construction_and_receiving_use_shared_record_without_flat_predecessor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Synthetic source setup through the real FI candidate owner/receiver."""
    import lawvm.core.promotion_chain_carriers.candidate as claim_owner
    from lawvm.finland.ordinary_candidate_population import FiOrdinaryCandidateMember

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("claim reached the deleted independent materiality encoder/normalizer")

    assert not hasattr(claim_owner.CandidateClaim, "_operation_materiality_body")
    for name in ("operation_materiality_body", "_normalize_address"):
        assert not hasattr(claim_owner, name)
        monkeypatch.setattr(claim_owner, name, forbidden, raising=False)
    dossier = _build()
    assert dossier.valid
    for member in dossier.members:
        record = member.candidate_set.candidates.accepted_items[0]
        assert member.selected_claim.candidate is record
        FiOrdinaryCandidateMember.__post_init__(member)
        assert member.member_id == member.recompute_member_id()
        assert member.selected_claim.operation_materiality_commitment() == record.operation_materiality_commitment
