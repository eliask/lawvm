from collections import Counter
from dataclasses import replace as dc_replace
from typing import Any, cast

import pytest

from lawvm.core.canonical_intent import (
    CoverageMode,
    ExecutionContract,
    IntentKind,
    Move,
    NodeTarget,
    OccupancyPolicy,
    Relabel,
    Replace,
)
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.core.resolver_binding import (
    RUNG_SCOPED_FIND,
    ResolverBinding,
    binding_id_for,
)
from lawvm.finland.apply_resolved_op import (
    APPLY_RESOLVED_OP_AUDIT_KIND,
    FI_APPLY_RESOLVED_OP_RULE_ID,
    FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID,
    ApplyResolvedOpResult,
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    _part_container_scope_rebind_prefix,
    _prepare_ordinary_apply_crosswalk_at_boundary,
    apply_resolved_op_with_audit,
)
from lawvm.finland.apply_policy import FiSectionResolverAttempt
from lawvm.finland.apply_typed_dispatch import (
    FI_SECTION_RESOLVER_BINDING_PATH_MISMATCH_CODE,
    _apply_intent_section_level,
)
from lawvm.finland.ordinary_apply_subject_crosswalk import (
    FiOrdinaryApplySubjectCrosswalkCode,
)
from lawvm.finland.ops import (
    OpType,
    AmendmentOp,
    ResolvedOp,
    SectionPathResolution,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
    get_replay_profile,
)
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.payload_normalize import (
    SubsectionSlotAssignmentResult,
    SubsectionSlotMap,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.target_kind import TargetKind
from lawvm.finland.target_selector_facades import fi_section_target
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.provenance import MigrationEvent
from lawvm.core.temporal import (
    TemporalEvent,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.core.semantic_types import StructuralAction

def _state() -> ReplayState:
    return ReplayState(IRNode(kind=IRNodeKind.BODY))


def test_apply_resolved_op_result_is_keyword_only_and_slotted() -> None:
    result = ApplyResolvedOpResult(
        state=cast(Any, object()),
        disposition=cast(Any, object()),
        audit=cast(Any, object()),
        landed_evidence=None,
        migration_events=(),
    )

    assert not hasattr(result, "__dict__")
    assert not hasattr(type(result), "__match_args__")
    with pytest.raises(TypeError):
        cast(Any, ApplyResolvedOpResult)(
            cast(Any, object()), cast(Any, object()), cast(Any, object()), None, ()
        )


def _ctx(state: ReplayState) -> StatuteContext:
    return StatuteContext(
        id="100/2010",
        title="Synthetic",
        base_ir=state.ir,
        base_xml_bytes=b"<akn/>",
    )


def _rop(
    *,
    op_type: str = "REPLACE",
    muutos_ir: IRNode | None = None,
    target_label: str = "1",
) -> ResolvedOp:
    op = AmendmentOp(
        op_id=f"{op_type.lower()}_1",
        op_type=cast(Any, op_type),
        **fi_section_target(target_label),
    )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=muutos_ir,
        cross_ir=None,
        target_unit_kind="section",
        target_norm=target_label,
        target_chapter=None,
    )


def _request(state: ReplayState, rop: ResolvedOp) -> ApplyResolvedOpRequest:
    return ApplyResolvedOpRequest(
        state=state,
        ctx=_ctx(state),
        rop=rop,
        amendment_id="12/2015",
        replay_mode="official_consolidation",
    )


def test_apply_request_rejects_unbound_direct_resolved_op() -> None:
    op = AmendmentOp(
        op_id="direct-unbound",
        op_type=OpType.REPLACE,
        **fi_section_target("1"),
    )
    rop = ResolvedOp(
        op=op,
        muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1"),
        cross_ir=None,
        amend_sub_ir=None,
        target_norm="1",
        target_unit_kind="section",
        op_id=op.op_id,
        _op_type_seed=OpType.REPLACE,
    )

    with pytest.raises(ValueError, match="FI_APPLY_REQUEST_TARGET_UNBOUND"):
        _request(_state(), rop)


def _empty_slot_assignment() -> SubsectionSlotAssignmentResult:
    return SubsectionSlotAssignmentResult(
        subsec_map=SubsectionSlotMap(),
        sparse_slot_bindings=(),
        used_subs=(),
        unassigned_payload_slots=(),
    )


def test_mixed_dossier_and_caller_crosswalk_is_typed_and_not_silent() -> None:
    """An unsupported extra crosswalk cannot disappear beside the dossier."""

    state = _state()
    request = dc_replace(
        _request(state, _rop()),
        ordinary_candidate_dossier=cast(Any, object()),
        ordinary_apply_subject_crosswalk=cast(Any, object()),
    )
    rejections: list[Any] = []
    sinks = ApplyResolvedOpSinks(
        ordinary_apply_subject_crosswalk_rejections_out=rejections,
    )

    prepared, attempt = _prepare_ordinary_apply_crosswalk_at_boundary(
        request, sinks
    )

    assert attempt is None
    assert prepared.ordinary_candidate_dossier is None
    assert prepared.ordinary_apply_subject_crosswalk is None
    assert prepared.promotion_preapply_occupancy_input is None
    assert len(rejections) == 1
    assert rejections[0].code is FiOrdinaryApplySubjectCrosswalkCode.INPUT_SHAPE_INVALID
    assert "cannot accompany" in rejections[0].detail


def test_part_container_scope_rebind_requires_typed_heading_scope_and_exact_prefix() -> None:
    """A part-prefixed facet is recoverable only with the source-backed scope witness."""

    target_path = (("chapter", "5"), ("section", "94"))
    op = AmendmentOp(
        op_id="replace_94_heading",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="94",
        target_chapter="5",
        target_special="otsikko",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_live_unique_section",
            source=ScopeResolutionSource.LIVE_UNIQUE_SECTION,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="5",
        ),
        lo=LegalOperation(
            op_id="replace_94_heading",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=target_path, special=FacetKind.HEADING),
        ),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="94",
        target_chapter="5",
    )
    observed = (("part", "2"), *target_path, ("heading", ""))

    assert (
        _part_container_scope_rebind_prefix(
            rop,
            target_path=target_path,
            observed_paths=(observed,),
        )
        == (("part", "2"), *target_path)
    )
    # Ordinary descendants use the same typed wrapper proof; the distinction
    # is the source-backed container frame, not the payload facet.
    item_op = AmendmentOp(
        op_id="replace_94_body",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="94",
        target_chapter="5",
        scope_confidence=op.scope_confidence,
        lo=LegalOperation(
            op_id="replace_94_body",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=target_path),
        ),
    )
    item_rop = ResolvedOp.from_amendment_op(
        item_op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="94",
        target_chapter="5",
    )
    body_observed = ("part", "2"), *target_path, ("content", "")
    assert (
        _part_container_scope_rebind_prefix(
            item_rop,
            target_path=target_path,
            observed_paths=(body_observed,),
        ) == (("part", "2"), *target_path)
    )
    # Even a heading witness cannot authorize two competing part prefixes.
    mismatched = (("part", "3"), *target_path, ("heading", ""))
    assert (
        _part_container_scope_rebind_prefix(
            rop,
            target_path=target_path,
            observed_paths=(observed, mismatched),
        )
        is None
    )
    assert FI_TIMELINE_PART_CONTAINER_REBIND_RULE_ID == "fi.timeline.part_container_scope_rebind.v1"


def test_required_renumber_no_write_is_apply_failed_not_no_apply_pass() -> None:
    state = _state()
    rop = _rop(op_type="RENUMBER")
    source = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "2"),))
    rop._target_address_override = source
    rop._destination_address_override = destination
    rop._op_source_override = OperationSource(
        statute_id="12/2015",
        effective="2015-01-01",
    )
    rop._source_statute_override = "12/2015"
    rop.intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(source),
        destination=NodeTarget(destination),
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.same_slot_replace(),
            coverage=CoverageMode.EXACT,
        ),
    )
    failures = []
    result = apply_resolved_op_with_audit(
        _request(state, rop),
        ApplyResolvedOpSinks(
            lo_ops_out=[],
            failed_ops_out=failures,
            source_pathologies_out=[],
            mutation_events_out=[],
            findings_out=[],
            observed_touch_results_out=[],
        ),
    )

    assert result.state is state
    assert result.disposition == "APPLY_FAILED"
    assert [failure.reason_code for failure in failures] == [
        "required_renumber_no_write"
    ]


def test_same_slot_renumber_fails_before_mutation_or_migration() -> None:
    state = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.CONTENT, text="unchanged"),
                    ),
                ),
            ),
        )
    )
    rop = _rop(op_type="RENUMBER")
    address = LegalAddress(path=(("section", "1"),))
    rop._target_address_override = address
    rop._destination_address_override = address
    rop._op_source_override = OperationSource(
        statute_id="12/2015",
        effective="2015-01-01",
    )
    rop._source_statute_override = "12/2015"
    rop.intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(address),
        destination=NodeTarget(address),
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.same_slot_replace(),
            coverage=CoverageMode.EXACT,
        ),
    )
    failures = []
    mutation_events = []
    receipts = []
    migration_ledger = MigrationLedger()

    result = apply_resolved_op_with_audit(
        dc_replace(
            _request(state, rop),
            migration_ledger=migration_ledger,
        ),
        ApplyResolvedOpSinks(
            lo_ops_out=[],
            failed_ops_out=failures,
            mutation_events_out=mutation_events,
            findings_out=[],
            observed_touch_results_out=[],
            write_receipts_out=receipts,
        ),
    )

    assert result.state is state
    assert result.disposition == "APPLY_FAILED"
    assert [failure.reason_code for failure in failures] == [
        "required_renumber_no_write"
    ]
    assert not receipts
    assert not migration_ledger.events
    assert [
        (event.outcome, event.reason_code)
        for event in mutation_events
    ] == [("failed", "required_renumber_no_write")]


def test_typed_move_through_body_wrapper_emits_exact_receipt_and_migration() -> None:
    source = LegalAddress(
        path=(("chapter", "1"), ("section", "1")),
    )
    destination = LegalAddress(
        path=(("chapter", "2"), ("section", "1")),
    )
    state = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.HCONTAINER,
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="1",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SECTION,
                                    label="1",
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.CONTENT,
                                            text="moved",
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        IRNode(kind=IRNodeKind.CHAPTER, label="2"),
                    ),
                ),
            ),
        )
    )
    rop = _rop(op_type="RENUMBER")
    rop.op.move_clause_target_unit_kind = "chapter"
    rop._target_address_override = source
    rop._destination_address_override = destination
    rop._op_source_override = OperationSource(
        statute_id="12/2015",
        effective="2015-01-01",
    )
    rop._source_statute_override = "12/2015"
    rop.intent = Move(
        kind=IntentKind.MOVE,
        source=NodeTarget(source),
        destination_parent=LegalAddress(path=(("chapter", "2"),)),
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.same_slot_replace(),
            coverage=CoverageMode.EXACT,
        ),
    )
    migration_ledger = MigrationLedger()
    sinks = ApplyResolvedOpSinks(
        lo_ops_out=[],
        failed_ops_out=[],
        mutation_events_out=[],
        findings_out=[],
        observed_touch_results_out=[],
    )

    result = apply_resolved_op_with_audit(
        dc_replace(
            _request(state, rop),
            migration_ledger=migration_ledger,
        ),
        sinks,
    )

    assert result.disposition == "APPLIED"
    assert result.state.find_section("1", "1") is None
    assert result.state.find_section("1", "2") is not None
    assert len(sinks.write_receipts_out) == 1
    receipt = sinks.write_receipts_out[0]
    assert receipt.bound_target_path == source.path
    assert receipt.landed_primary_path == destination.path
    assert receipt.renumbered_paths == ((source.path, destination.path),)
    assert receipt.migration_rule_ids == ("move_reparent",)
    assert len(sinks.write_audits_out) == 1
    assert sinks.write_audits_out[0].audit_status == "violation"
    assert sinks.write_audits_out[0].matched_rule_ids == ()
    assert sinks.write_audits_out[0].undeclared_paths
    assert sinks.write_audits_out[0].unobserved_declared_paths
    assert [
        (
            event.kind,
            event.from_address,
            event.to_address,
            event.source_statute,
        )
        for event in migration_ledger.events
    ] == [("move", source, destination, "12/2015")]


def _slot_equivalence_rop(kind: str, *, exact_empty: bool) -> ResolvedOp:
    source = OperationSource(
        statute_id="1234/2020",
        enacted="2020-01-01",
        effective="2020-02-01",
    )
    if kind == "section_replace":
        address = LegalAddress(path=(("section", "1"),))
        payload = IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="new"),),
        )
        lo = LegalOperation(
            op_id="op:fi:1",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=address,
            payload=payload,
            source=source,
        )
        op = AmendmentOp(
            op_id=lo.op_id,
            op_type=OpType.REPLACE,
            target_section="1",
            target_unit_kind="section",
            source_statute=source.statute_id,
            lo=lo,
        )
        rop = ResolvedOp(
            op=op,
            muutos_ir=payload,
            cross_ir=None,
            amend_sub_ir=None,
            target_norm="1",
            target_unit_kind="section",
            op_id=lo.op_id,
        )
        rop.intent = Replace(
            kind=IntentKind.REPLACE,
            target=NodeTarget(address),
            payload=cast("Any", payload),
            contract=ExecutionContract(
                occupancy=OccupancyPolicy.same_slot_replace()
            ),
        )
        rop._target_address_override = address
        rop._op_source_override = source
        rop._source_statute_override = source.statute_id
        rop.slot_assignment = _empty_slot_assignment() if exact_empty else None
        return rop

    address = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    lo = LegalOperation(
        op_id="op:sub:1",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=address,
        source=source,
    )
    op = AmendmentOp(
        op_id=lo.op_id,
        op_type=OpType.REPEAL,
        target_section="1",
        target_paragraph=1,
        target_unit_kind="section",
        source_statute=source.statute_id,
        lo=lo,
    )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_address=address,
        slot_assignment=_empty_slot_assignment() if exact_empty else None,
    )


@pytest.mark.parametrize("kind", ["section_replace", "subsection_repeal"])
def test_exact_empty_slot_assignment_is_apply_product_equivalent_to_absence(
    kind: str,
) -> None:
    def run(exact_empty: bool):
        if kind == "section_replace":
            initial = IRNode(
                kind=IRNodeKind.BODY,
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="1",
                        children=(IRNode(kind=IRNodeKind.CONTENT, text="old"),),
                    ),
                ),
            )
        else:
            initial = IRNode(
                kind=IRNodeKind.BODY,
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="1",
                        children=(
                            IRNode(
                                kind=IRNodeKind.SUBSECTION,
                                label="1",
                                children=(
                                    IRNode(kind=IRNodeKind.CONTENT, text="old"),
                                ),
                            ),
                            IRNode(kind=IRNodeKind.SUBSECTION, label="2"),
                        ),
                    ),
                ),
            )
        state = ReplayState(ir=initial)
        ledger = MigrationLedger()
        sinks = ApplyResolvedOpSinks(
            lo_ops_out=[],
            failed_ops_out=[],
            source_pathologies_out=[],
            mutation_events_out=[],
            findings_out=[],
            observed_touch_results_out=[],
        )
        result = apply_resolved_op_with_audit(
            ApplyResolvedOpRequest(
                state=state,
                ctx=_ctx(state),
                rop=_slot_equivalence_rop(kind, exact_empty=exact_empty),
                amendment_id="1234/2020",
                replay_mode="official_consolidation",
                migration_ledger=ledger,
            ),
            sinks,
        )
        return result, sinks, ledger.events

    absent_result, absent_sinks, absent_migrations = run(False)
    empty_result, empty_sinks, empty_migrations = run(True)
    assert absent_result.disposition == "APPLIED"
    assert absent_sinks.write_receipts_out
    assert absent_sinks.write_audits_out
    assert absent_sinks.mutation_events_out
    assert empty_result.state.ir == absent_result.state.ir
    assert empty_result.disposition == absent_result.disposition
    assert empty_result.audit == absent_result.audit
    assert empty_sinks == absent_sinks
    assert empty_migrations == absent_migrations


def test_apply_resolved_op_audit_records_no_apply_pass() -> None:
    state = _state()
    result = apply_resolved_op_with_audit(
        _request(state, _rop(muutos_ir=None)),
        ApplyResolvedOpSinks(),
    )

    assert result.state is state
    assert result.disposition == "NO_APPLY_PASS"
    assert result.audit.disposition == "NO_APPLY_PASS"
    assert result.audit.op_id == "replace_1"


def test_structurally_identical_copy_on_write_is_no_apply_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state()

    def fake_apply_op(current_state: ReplayState, *_args: Any, **_kwargs: Any) -> ReplayState:
        # Exercise the real copy-on-write shape: a helper can allocate a fresh
        # root while leaving legal state unchanged.
        return current_state.with_ir(
            IRNode(kind=current_state.ir.kind, children=current_state.ir.children)
        )

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._apply_op_with_attempt_recorder",
        fake_apply_op,
    )

    result = apply_resolved_op_with_audit(
        _request(state, _rop(muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1"))),
        ApplyResolvedOpSinks(),
    )

    assert result.state.ir == state.ir
    assert result.state.ir is not state.ir
    assert result.disposition == "NO_APPLY_PASS"
    assert result.audit.disposition == "NO_APPLY_PASS"


def test_apply_resolved_op_audit_records_successful_apply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state()
    new_ir = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1"),))

    def fake_apply_op(current_state: ReplayState, *_args: Any, **_kwargs: Any) -> ReplayState:
        return current_state.with_ir(new_ir)

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._apply_op_with_attempt_recorder",
        fake_apply_op,
    )

    result = apply_resolved_op_with_audit(
        _request(state, _rop(muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1"))),
        ApplyResolvedOpSinks(),
    )

    assert result.state.ir is new_ir
    assert result.disposition == "APPLIED"
    assert result.audit.disposition == "APPLIED"


def test_section_apply_rejects_binding_path_mismatch_before_mutation() -> None:
    """A stale resolver envelope cannot steer a section write to its binding path."""

    target_path = (("section", "1"),)
    forged_binding_path = (("section", "2"),)
    state = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="old-1"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="old-2"),
            ),
        )
    )
    rop = _rop(
        muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1", text="new-1")
    )
    ctx_label = "[12/2015] replace_1"
    binding = ResolverBinding(
        binding_id=binding_id_for(
            op_label=ctx_label,
            target_text="1",
            rung_id=RUNG_SCOPED_FIND,
            target_path=forged_binding_path,
        ),
        op_label=ctx_label,
        target_text="1",
        target_path=forged_binding_path,
        binding_status="resolved",
        policy_id="fi.section_ladder.v0",
        rung_id=RUNG_SCOPED_FIND,
        candidate_count=2,
    )
    attempt = FiSectionResolverAttempt(
        resolution=SectionPathResolution(
            path=target_path,
            rung_id=RUNG_SCOPED_FIND,
            global_candidate_count=2,
        ),
        binding=binding,
    )
    failures: list[Any] = []
    mutation_events: list[Any] = []

    result = _apply_intent_section_level(
        state,
        rop,
        rop.description(),
        _ctx(state),
        get_replay_profile("official_consolidation"),
        ctx_label,
        rop.muutos_ir,
        section_attempt=attempt,
        failed_ops_out=failures,
        mutation_events_out=mutation_events,
        source_pathologies_out=[],
        findings_out=[],
    )

    assert result is state
    assert failures and failures[-1].reason_code == (
        FI_SECTION_RESOLVER_BINDING_PATH_MISMATCH_CODE
    )
    assert mutation_events and mutation_events[-1].reason_code == (
        FI_SECTION_RESOLVER_BINDING_PATH_MISMATCH_CODE
    )


def test_apply_resolved_op_audit_records_failed_apply_from_failed_sink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state()
    failed_ops: list[Any] = []

    def fake_apply_op(current_state: ReplayState, *_args: Any, **kwargs: Any) -> ReplayState:
        kwargs["failed_ops_out"].append(object())
        return current_state

    monkeypatch.setattr(
        "lawvm.finland.apply_resolved_op._apply_op_with_attempt_recorder",
        fake_apply_op,
    )

    result = apply_resolved_op_with_audit(
        _request(state, _rop(muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1"))),
        ApplyResolvedOpSinks(failed_ops_out=failed_ops),
    )

    assert failed_ops
    assert result.state is state
    assert result.disposition == "APPLY_FAILED"
    assert result.audit.disposition == "APPLY_FAILED"


def test_undeclared_touch_emits_blocking_finding_with_strict_profile_none() -> None:
    """Bug [6] bite-proof: an apply whose landed write touches a tree path its
    declared mutation events do NOT explain emits the blocking
    REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET finding EVEN WITH strict_profile=None.

    Before the fix, surfacing this finding was gated on a non-None strict profile,
    so a replay with strict_profile=None silently authorized a write that landed
    outside its declared target. After the fix the finding always fires, so the
    per-replay assessment's no_blocking_apply_finding conjunct trips for any caller.
    """
    from lawvm.finland.apply_replay_authorization import assess_apply_outcome_consistency

    state = _state()
    # Landed write touches section 1, but NO mutation event is declared for it.
    new_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
    )

    def fake_apply_op(current_state: ReplayState, *_args: Any, **_kwargs: Any) -> ReplayState:
        return current_state.with_ir(new_ir)

    import lawvm.finland.apply_resolved_op as _mod

    findings: list[Any] = []
    mutation_events: list[Any] = []
    sinks = ApplyResolvedOpSinks(
        findings_out=findings,
        mutation_events_out=mutation_events,
    )
    # strict_profile is None — the previously-bypassed firewall arm.
    request = ApplyResolvedOpRequest(
        state=state,
        ctx=_ctx(state),
        rop=_rop(muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1")),
        amendment_id="12/2015",
        replay_mode="official_consolidation",
        strict_profile=None,
    )

    import pytest as _pytest

    with _pytest.MonkeyPatch.context() as mp:
        mp.setattr(_mod, "_apply_op_with_attempt_recorder", fake_apply_op)
        result = _mod.apply_resolved_op_with_audit(request, sinks)

    assert result.disposition == "APPLIED"
    boundary_findings = [
        f
        for f in findings
        if f.kind == "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET" and f.blocking
    ]
    assert boundary_findings, "undeclared touch must emit a blocking finding even with strict_profile=None"

    # The firewall now BITES: the boundary finding makes the replay INCONSISTENT.
    consistency = assess_apply_outcome_consistency(write_receipts=[], findings=findings)
    assert consistency.no_blocking_apply_finding is False
    assert consistency.consistent is False


def test_soft_failed_op_that_landed_a_mutation_unauthorizes_replay() -> None:
    """Bug [8] bite-proof: a soft-failed (APPLY_FAILED) op that still landed a tree
    mutation emits the blocking boundary finding, so the per-replay aggregate
    un-authorizes the replay (the aggregate never inspects disposition directly).
    """
    from lawvm.finland.apply_replay_authorization import assess_apply_outcome_consistency

    state = _state()
    new_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
    )

    def fake_apply_op(current_state: ReplayState, *_args: Any, **kwargs: Any) -> ReplayState:
        # Soft-fail: record a failed op AND land a tree mutation.
        kwargs["failed_ops_out"].append(object())
        return current_state.with_ir(new_ir)

    import lawvm.finland.apply_resolved_op as _mod

    findings: list[Any] = []
    failed_ops: list[Any] = []
    mutation_events: list[Any] = []
    sinks = ApplyResolvedOpSinks(
        findings_out=findings,
        failed_ops_out=failed_ops,
        mutation_events_out=mutation_events,
    )
    request = ApplyResolvedOpRequest(
        state=state,
        ctx=_ctx(state),
        rop=_rop(muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1")),
        amendment_id="12/2015",
        replay_mode="official_consolidation",
    )

    import pytest as _pytest

    with _pytest.MonkeyPatch.context() as mp:
        mp.setattr(_mod, "_apply_op_with_attempt_recorder", fake_apply_op)
        result = _mod.apply_resolved_op_with_audit(request, sinks)

    assert failed_ops
    assert result.disposition == "APPLY_FAILED"
    blocking = [
        f
        for f in findings
        if f.kind == "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET" and f.blocking
    ]
    assert blocking, "a soft-failed op that landed a mutation must emit a blocking finding"

    consistency = assess_apply_outcome_consistency(write_receipts=[], findings=findings)
    assert consistency.no_blocking_apply_finding is False
    assert consistency.consistent is False


# ---------------------------------------------------------------------------
# Per-op apply-authority gates (audit lane L1: LS-01, LS-03, EV-05/FW-01, EV-04)
# ---------------------------------------------------------------------------


def _strict_profile() -> Any:
    from lawvm.core.compile_result import StrictProfile

    return StrictProfile(name="l1_per_op_gate_strict")


def _run_unscoped_tail_section_insert(
    *,
    strict: bool,
) -> tuple[Any, ApplyResolvedOpSinks]:
    """Drive the real apply/event/receipt seam for a chapter-tail INSERT."""

    existing = IRNode(
        kind=IRNodeKind.SECTION,
        label="59",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="existing"),),
    )
    state = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.HCONTAINER,
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="11",
                            children=(existing,),
                        ),
                    ),
                ),
            ),
        )
    )
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="59a",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="inserted"),),
    )
    sinks = ApplyResolvedOpSinks(
        failed_ops_out=[],
        source_pathologies_out=[],
        mutation_events_out=[],
        findings_out=[],
        observed_touch_results_out=[],
    )
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=_ctx(state),
            rop=_rop(
                op_type="INSERT",
                muutos_ir=payload,
                target_label="59a",
            ),
            amendment_id="12/2015",
            replay_mode="official_consolidation",
            strict_profile=_strict_profile() if strict else None,
        ),
        sinks,
    )
    return result, sinks


def test_unscoped_tail_insert_receipt_uses_exact_apply_event_landing() -> None:
    """A clean typed event refines the root/container diff to its exact insert."""

    from lawvm.core.recovery_kind import RecoveryKind

    result, sinks = _run_unscoped_tail_section_insert(strict=False)

    target = (("chapter", "11"), ("section", "59a"))
    assert result.disposition == "APPLIED"
    assert result.state.find_section("59a", "11") is not None
    assert len(sinks.write_receipts_out) == 1
    receipt = sinks.write_receipts_out[0]
    assert receipt.bound_target_path == target
    assert receipt.landed_primary_path == target
    assert receipt.created_paths == (target,)
    assert receipt.recovery_rule_ids == (
        RecoveryKind
        .SECTION_INSERT_UNSCOPED_CHAPTER_EVENT_LANDING
        .value,
    )
    assert len(sinks.write_audits_out) == 1
    assert sinks.write_audits_out[0].audit_status == "clean"


@pytest.mark.parametrize("legal_first", (True, False))
def test_unscoped_family_insert_keeps_the_named_wrapper(legal_first: bool) -> None:
    legal = IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"name": "statuteProvisionsWrapper"},
        children=(IRNode(kind=IRNodeKind.SECTION, label="3"),),
    )
    conclusions = IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"name": "conclusions"},
    )
    wrappers = (legal, conclusions) if legal_first else (conclusions, legal)
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=wrappers))
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="3a",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="inserted"),),
    )
    sinks = ApplyResolvedOpSinks(
        failed_ops_out=[],
        source_pathologies_out=[],
        mutation_events_out=[],
        findings_out=[],
    )
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=_ctx(state),
            rop=_rop(op_type="INSERT", muutos_ir=payload, target_label="3a"),
            amendment_id="12/2015",
            replay_mode="official_consolidation",
        ),
        sinks,
    )
    assert result.disposition == "APPLIED"
    written = result.state.ir.children[0 if legal_first else 1]
    assert tuple(node.label for node in written.children) == ("3", "3a")
    assert result.state.ir.children[1 if legal_first else 0] is conclusions
    (receipt,) = sinks.write_receipts_out
    assert receipt.created_paths == ((("section", "3a"),),)
    assert sinks.write_audits_out[0].audit_status == "clean"


def test_exact_section_insert_proof_conserves_the_other_wrapper() -> None:
    from lawvm.finland.apply_resolved_op import _proves_exact_full_tree_transition

    original = IRNode(kind=IRNodeKind.SECTION, label="3")
    added = IRNode(kind=IRNodeKind.SECTION, label="3a")
    legal = IRNode(kind=IRNodeKind.HCONTAINER, children=(original,))
    conclusions = IRNode(kind=IRNodeKind.HCONTAINER, attrs={"name": "conclusions"})
    before = IRNode(kind=IRNodeKind.BODY, children=(legal, conclusions))
    changed_body = dc_replace(legal, children=(original, added))
    clean_after = dc_replace(before, children=(changed_body, conclusions))
    changed_conclusions = dc_replace(conclusions, text="unreported write")
    adverse_after = dc_replace(before, children=(changed_body, changed_conclusions))
    target_path = (("section", "3a"),)

    assert _proves_exact_full_tree_transition(before, clean_after, target_path=target_path, action="INSERT")
    assert not _proves_exact_full_tree_transition(before, adverse_after, target_path=target_path, action="INSERT")


def test_unscoped_tail_insert_unproved_event_remains_strict_rejectable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A malformed event cannot acquire the exact receipt in strict replay."""

    import lawvm.finland.apply_resolved_op as apply_module

    real_apply = apply_module._apply_op_with_attempt_recorder

    def _apply_with_unproved_event(*args: Any, **kwargs: Any) -> ReplayState:
        result = real_apply(*args, **kwargs)
        events = kwargs["mutation_events_out"]
        events[-1] = dc_replace(
            events[-1],
            resolved_target_path=(("section", "59a"),),
            parent_path=(),
            created_paths=(),
        )
        return result

    monkeypatch.setattr(
        apply_module,
        "_apply_op_with_attempt_recorder",
        _apply_with_unproved_event,
    )
    _result, sinks = _run_unscoped_tail_section_insert(strict=True)

    receipt = sinks.write_receipts_out[0]
    assert receipt.bound_target_path == (("section", "59a"),)
    assert receipt.landed_primary_path == (("chapter", "11"),)
    assert not receipt.recovery_rule_ids
    assert not receipt.divergence_explained()
    assert sinks.findings_out is not None
    assert any(finding.blocking for finding in sinks.findings_out)


def _drive_apply(
    *,
    rop: ResolvedOp,
    new_ir: IRNode,
    strict: bool,
    state: ReplayState | None = None,
    replay_history: list[Any] | None = None,
    preseed_findings: list[Any] | None = None,
    findings_during_apply: list[Any] | None = None,
) -> list[Any]:
    """Drive the production apply_resolved_op_with_audit and return the findings.

    The production gate ``_enforce_per_op_apply_authority`` runs after the landed
    write; ``apply_op`` is stubbed only to land ``new_ir`` so the gate has a real
    before/after to reason over (the same pattern the existing boundary tests use).
    """
    import pytest as _pytest

    import lawvm.finland.apply_resolved_op as _mod

    state = state if state is not None else _state()

    def fake_apply_op(current_state: ReplayState, *_a: Any, **_k: Any) -> ReplayState:
        if findings_during_apply:
            _k["findings_out"].extend(findings_during_apply)
        return current_state.with_ir(new_ir)

    findings: list[Any] = list(preseed_findings or ())
    sinks = ApplyResolvedOpSinks(
        findings_out=findings,
        mutation_events_out=[],
        lo_ops_out=replay_history,
    )
    request = ApplyResolvedOpRequest(
        state=state,
        ctx=_ctx(state),
        rop=rop,
        amendment_id="12/2015",
        replay_mode="official_consolidation",
        strict_profile=_strict_profile() if strict else None,
    )
    with _pytest.MonkeyPatch.context() as mp:
        mp.setattr(_mod, "_apply_op_with_attempt_recorder", fake_apply_op)
        _mod.apply_resolved_op_with_audit(request, sinks)
    return findings


def _ls01_rop_target_section_1() -> ResolvedOp:
    """REPLACE rop carrying a typed core LegalOperation targeting section 1."""
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
    from lawvm.core.semantic_types import StructuralAction

    lo = LegalOperation(
        op_id="replace_1",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        source=OperationSource(statute_id="12/2015"),
    )
    op = AmendmentOp(
        op_id="replace_1",
        op_type=cast(Any, "REPLACE"),
        target_kind=TargetKind.SECTION,
        target_section="1",
        lo=lo,
    )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1"),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
    )


def _two_section_state() -> tuple[ReplayState, IRNode, IRNode]:
    """A live two-section base (1, 2). Returns (state, sec1_node, sec2_node).

    Replay state is persistent: a real apply that touches one section shares the
    untouched section by identity, so the per-op diff lands on the precise path.
    The fixtures below preserve that by reusing the untouched node by identity.
    """
    sec1 = IRNode(kind=IRNodeKind.SECTION, label="1", text="old one")
    sec2 = IRNode(kind=IRNodeKind.SECTION, label="2", text="old two")
    body = IRNode(kind=IRNodeKind.BODY, children=(sec1, sec2))
    return ReplayState(ir=body), sec1, sec2


def test_ls01_sibling_path_edit_strict_rejects_loud() -> None:
    """LS-01: a write that lands a SIBLING path (section 2) while the op declares
    section 1 → strict emits the blocking per-op boundary violation."""
    state, sec1, _sec2 = _two_section_state()
    rop = _ls01_rop_target_section_1()
    # Op declares section 1, but the landed write changes section 2 (sibling),
    # sharing section 1 by identity (persistent apply).
    sibling_landed = IRNode(
        kind=IRNodeKind.BODY,
        children=(sec1, IRNode(kind=IRNodeKind.SECTION, label="2", text="changed")),
    )
    findings = _drive_apply(rop=rop, new_ir=sibling_landed, strict=True, state=state)
    hits = [
        f
        for f in findings
        if f.kind == "APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP" and f.blocking
    ]
    assert hits, "sibling-path edit must strict-reject per-op (LS-01)"
    assert hits[0].detail["out_of_boundary_paths"], "violation must carry the offending paths"
    assert "section:2" in hits[0].detail["out_of_boundary_paths"][0]


def test_ls01_sibling_path_edit_quirks_records_nonblocking() -> None:
    """LS-01: under quirks (permissive) the same escape is recorded, not blocked."""
    state, sec1, _sec2 = _two_section_state()
    rop = _ls01_rop_target_section_1()
    sibling_landed = IRNode(
        kind=IRNodeKind.BODY,
        children=(sec1, IRNode(kind=IRNodeKind.SECTION, label="2", text="changed")),
    )
    findings = _drive_apply(rop=rop, new_ir=sibling_landed, strict=False, state=state)
    blocking = [f for f in findings if f.kind == "APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP"]
    accounting = [
        f
        for f in findings
        if f.kind == "APPLY.MUTATION_BOUNDARY_FINDING_AT_OP" and not f.blocking
    ]
    assert not blocking, "quirks must not block per-op"
    assert accounting, "quirks must still record the boundary escape (accounting)"


def test_ls01_in_boundary_write_is_clean() -> None:
    """LS-01: a write landing exactly the declared target is within boundary (no finding)."""
    state, _sec1, sec2 = _two_section_state()
    rop = _ls01_rop_target_section_1()
    in_boundary = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="amended"), sec2),
    )
    findings = _drive_apply(rop=rop, new_ir=in_boundary, strict=True, state=state)
    assert not [
        f
        for f in findings
        if f.kind
        in ("APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP", "APPLY.MUTATION_BOUNDARY_FINDING_AT_OP")
    ]


def test_ls01_projects_fi_item_coordinate_before_boundary_comparison() -> None:
    """The FI item/subitem vocabulary must compare as paragraph coordinates."""

    old_paragraph = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="2",
        text="old paragraph",
    )
    new_paragraph = dc_replace(old_paragraph, text="new paragraph")
    state = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            children=(old_paragraph,),
                        ),
                    ),
                ),
            ),
        )
    )
    raw_target = LegalAddress(
        path=(
            ("section", "1"),
            ("subsection", "1"),
            ("item", "2"),
        )
    )
    lo = LegalOperation(
        op_id="replace_item_2",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=raw_target,
        source=OperationSource(statute_id="12/2015"),
    )
    amendment = AmendmentOp(
        op_id="replace_item_2",
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="1",
        target_paragraph=1,
        target_item="2",
        lo=lo,
    )
    rop = ResolvedOp.from_amendment_op(
        amendment,
        muutos_ir=new_paragraph,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_address=raw_target,
    )
    landed = dc_replace(
        state.ir,
        children=(
            dc_replace(
                state.ir.children[0],
                children=(
                    dc_replace(
                        state.ir.children[0].children[0],
                        children=(new_paragraph,),
                    ),
                ),
            ),
        ),
    )

    from lawvm.finland.apply_resolved_op import _gate_mutation_boundary_at_op

    findings: list[Any] = []
    _gate_mutation_boundary_at_op(
        state,
        ReplayState(ir=landed),
        rop=rop,
        is_strict=True,
        source_statute="12/2015",
        findings_out=findings,
    )

    assert not [
        finding
        for finding in findings
        if finding.kind
        in (
            "APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP",
            "APPLY.MUTATION_BOUNDARY_FINDING_AT_OP",
        )
    ]


def test_ls03_invalid_occupancy_transition_strict_blocks() -> None:
    """LS-03: REPLACE on an ABSENT slot (no valid transition) strict-blocks."""
    rop = _rop(op_type=OpType.REPLACE, muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1"))
    # prev_state is an empty BODY: section 1 is ABSENT, so REPLACE has no valid
    # occupancy transition. The landed write installs section 1.
    landed = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
    )
    findings = _drive_apply(rop=rop, new_ir=landed, strict=True)
    hits = [
        f for f in findings if f.kind == "APPLY.OCCUPANCY_TRANSITION_BLOCKED" and f.blocking
    ]
    assert hits, "invalid occupancy transition must strict-block (LS-03)"
    assert hits[0].detail["current_occupancy"] == "absent"
    assert hits[0].detail["action"] == "replace"


def test_ls03_invalid_occupancy_transition_quirks_does_not_block() -> None:
    """LS-03: the same invalid transition under quirks does not emit the strict block."""
    rop = _rop(op_type=OpType.REPLACE, muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1"))
    landed = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
    )
    findings = _drive_apply(rop=rop, new_ir=landed, strict=False)
    assert not [f for f in findings if f.kind == "APPLY.OCCUPANCY_TRANSITION_BLOCKED"]


def test_ls03_base_frame_exception_uses_policy_owner_not_raw_table() -> None:
    """A named base-frame install is not re-decided as raw REPLACE-on-absent."""
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="new"),),
    )
    rop = _rop(op_type=OpType.REPLACE, muutos_ir=payload)
    landed = IRNode(kind=IRNodeKind.BODY, children=(payload,))
    findings = _drive_apply(rop=rop, new_ir=landed, strict=True)
    assert not [
        finding
        for finding in findings
        if finding.kind
        in {
            "APPLY.OCCUPANCY_TRANSITION_BLOCKED",
            "APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED",
        }
    ]
    receipts = [
        finding
        for finding in findings
        if finding.kind == "APPLY.FI_OCCUPANCY_NAMED_EXCEPTION_RECEIPT"
    ]
    assert len(receipts) == 1
    assert receipts[0].detail["rule_id"] == "replace_installs_base_frame_section"
    assert receipts[0].detail["observed_occupancy"] == "absent"
    assert receipts[0].detail["evaluated_path"] == (("section", "1"),)
    assert receipts[0].detail["base_frame_payload_kind"] == "section"
    assert receipts[0].detail["base_frame_substantive_child_kinds"] == ("subsection",)


def test_ls03_unbounded_occupied_insert_strict_blocks_as_invalid_transition() -> None:
    """An unbounded insert cannot be a bounded temporal exception."""
    old = IRNode(kind=IRNodeKind.SECTION, label="1", text="old")
    state = ReplayState(IRNode(kind=IRNodeKind.BODY, children=(old,)))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    rop = _rop(op_type=OpType.INSERT, muutos_ir=payload)
    landed = IRNode(kind=IRNodeKind.BODY, children=(payload,))
    findings = _drive_apply(rop=rop, new_ir=landed, strict=True, state=state)
    blocked = [
        finding
        for finding in findings
        if finding.kind == "APPLY.OCCUPANCY_TRANSITION_BLOCKED" and finding.blocking
    ]
    assert blocked
    assert not [
        finding
        for finding in findings
        if finding.kind == "APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED"
    ]


def test_ls03_bounded_insert_without_history_strict_blocks_as_unresolved() -> None:
    """A bounded insert retains temporal uncertainty when history is unavailable."""
    from lawvm.core.ir import OperationSource

    old = IRNode(kind=IRNodeKind.SECTION, label="1", text="old")
    state = ReplayState(IRNode(kind=IRNodeKind.BODY, children=(old,)))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    rop = _rop(op_type=OpType.INSERT, muutos_ir=payload)
    rop._op_source_override = OperationSource(
        statute_id="12/2015",
        effective="2020-01-01",
        expires="2020-06-01",
    )
    landed = IRNode(kind=IRNodeKind.BODY, children=(payload,))
    findings = _drive_apply(rop=rop, new_ir=landed, strict=True, state=state)
    unresolved = [
        finding
        for finding in findings
        if finding.kind == "APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED" and finding.blocking
    ]
    assert unresolved
    assert unresolved[0].detail["rule_id"] == "temporal_insert_history_unavailable"
    assert unresolved[0].detail["incoming_effective"] == "2020-01-01"
    assert unresolved[0].detail["incoming_expires"] == "2020-06-01"
    assert unresolved[0].detail["observed_occupancy"] == "substantive"
    assert unresolved[0].detail["evaluated_path"] == (("section", "1"),)


def test_ls03_preop_history_proves_named_temporal_exception() -> None:
    """The strict gate consumes the pre-op replay history already wired by apply."""
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
    from lawvm.core.semantic_types import StructuralAction

    old = IRNode(kind=IRNodeKind.SECTION, label="1", text="old")
    state = ReplayState(IRNode(kind=IRNodeKind.BODY, children=(old,)))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    rop = _rop(op_type=OpType.INSERT, muutos_ir=payload)
    rop._op_source_override = OperationSource(
        statute_id="12/2015",
        effective="2020-01-01",
        expires="2020-06-01",
    )
    occupant = LegalOperation(
        op_id="occupant",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "1"),)),
        source=OperationSource(
            statute_id="13/2015",
            effective="2020-06-01",
        ),
    )
    landed = IRNode(kind=IRNodeKind.BODY, children=(payload,))
    findings = _drive_apply(
        rop=rop,
        new_ir=landed,
        strict=True,
        state=state,
        replay_history=[occupant],
    )
    assert not [
        finding
        for finding in findings
        if finding.kind
        in {
            "APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED",
            "APPLY.OCCUPANCY_TRANSITION_BLOCKED",
        }
    ]
    receipts = [
        finding
        for finding in findings
        if finding.kind == "APPLY.FI_OCCUPANCY_NAMED_EXCEPTION_RECEIPT"
    ]
    assert len(receipts) == 1
    assert receipts[0].detail["rule_id"] == "temporally_disjoint_twin_insert"
    assert receipts[0].detail["temporal_exception_kind"] == "forward_twin"
    assert receipts[0].detail["incoming_effective"] == "2020-01-01"
    assert receipts[0].detail["incoming_expires"] == "2020-06-01"
    assert receipts[0].detail["occupant_effective"] == "2020-06-01"
    assert receipts[0].detail["occupant_expires"] == ""


def test_ls03_temporal_receipt_dedup_is_invocation_and_source_local() -> None:
    """Earlier or cross-source receipts cannot witness the current strict apply."""
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.finland.apply_policy import _check_occupancy_policy

    old = IRNode(kind=IRNodeKind.SECTION, label="1", text="old")
    state = ReplayState(IRNode(kind=IRNodeKind.BODY, children=(old,)))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    rop = _rop(op_type=OpType.INSERT, muutos_ir=payload)
    rop._source_statute_override = "12/2015"
    rop._op_source_override = OperationSource(
        statute_id="12/2015",
        effective="2020-01-01",
        expires="2020-06-01",
    )
    occupant = LegalOperation(
        op_id="occupant",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "1"),)),
        source=OperationSource(statute_id="13/2015", effective="2020-06-01"),
    )
    intent = rop.intent
    assert intent is not None
    legacy: list[Any] = []
    _check_occupancy_policy(
        state,
        rop,
        intent,
        (("section", "1"),),
        "dedup-current",
        findings_out=legacy,
        replay_history_ops=[occupant],
    )
    assert len(legacy) == 1
    landed = IRNode(kind=IRNodeKind.BODY, children=(payload,))

    preseeded = _drive_apply(
        rop=rop,
        new_ir=landed,
        strict=True,
        state=state,
        replay_history=[occupant],
        preseed_findings=legacy,
    )
    assert len(
        [
            finding
            for finding in preseeded
            if finding.kind == "APPLY.FI_OCCUPANCY_NAMED_EXCEPTION_RECEIPT"
        ]
    ) == 1

    current = _drive_apply(
        rop=rop,
        new_ir=landed,
        strict=True,
        state=state,
        replay_history=[occupant],
        findings_during_apply=legacy,
    )
    assert not [
        finding
        for finding in current
        if finding.kind == "APPLY.FI_OCCUPANCY_NAMED_EXCEPTION_RECEIPT"
    ]
    assert len(
        [
            finding
            for finding in current
            if finding.kind == "APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT"
        ]
    ) == 1

    rop._source_statute_override = "99/2015"
    cross_source_legacy: list[Any] = []
    _check_occupancy_policy(
        state,
        rop,
        intent,
        (("section", "1"),),
        "dedup-cross-source",
        findings_out=cross_source_legacy,
        replay_history_ops=[occupant],
    )
    crossed = _drive_apply(
        rop=rop,
        new_ir=landed,
        strict=True,
        state=state,
        replay_history=[occupant],
        findings_during_apply=cross_source_legacy,
    )
    receipts = [
        finding
        for finding in crossed
        if finding.kind == "APPLY.FI_OCCUPANCY_NAMED_EXCEPTION_RECEIPT"
    ]
    assert len(receipts) == 1
    assert receipts[0].detail["incoming_source_statute"] == "99/2015"
    assert receipts[0].detail["apply_source_statute"] == "12/2015"


@pytest.mark.parametrize(
    "address",
    [
        (("section", "1"), ("subsection", "1")),
        (("section", "1"), ("subsection", "1"), ("item", "a")),
    ],
)
def test_ls03_descendant_missing_intent_is_not_occupancy_applicable(address) -> None:
    """Paragraph/item writes cannot change the whole-section occupancy slot."""
    from lawvm.core.ir import LegalAddress

    old = IRNode(kind=IRNodeKind.SECTION, label="1", text="old")
    state = ReplayState(IRNode(kind=IRNodeKind.BODY, children=(old,)))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    rop = _rop(op_type=OpType.REPLACE, muutos_ir=payload)
    rop._target_address_override = LegalAddress(path=address)
    rop.intent = None
    landed = IRNode(kind=IRNodeKind.BODY, children=(payload,))
    findings = _drive_apply(rop=rop, new_ir=landed, strict=True, state=state)
    assert not [
        finding
        for finding in findings
        if finding.kind
        in {
            "APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED",
            "APPLY.OCCUPANCY_TRANSITION_BLOCKED",
        }
    ]


def test_ls03_special_and_unsupported_missing_intent_are_not_applicable() -> None:
    from lawvm.core.ir import LegalAddress
    from lawvm.core.semantic_types import FacetKind

    old = IRNode(kind=IRNodeKind.SECTION, label="1", text="old")
    state = ReplayState(IRNode(kind=IRNodeKind.BODY, children=(old,)))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    rops = [
        _rop(op_type=OpType.REPLACE, muutos_ir=payload),
        _rop(op_type=OpType.RENUMBER, muutos_ir=payload),
    ]
    rops[0]._target_address_override = LegalAddress(
        path=(("section", "1"),), special=FacetKind.HEADING
    )
    for rop in rops:
        rop.intent = None
        landed = IRNode(kind=IRNodeKind.BODY, children=(payload,))
        findings = _drive_apply(rop=rop, new_ir=landed, strict=True, state=state)
        assert not [
            finding
            for finding in findings
            if finding.kind
            in {
                "APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED",
                "APPLY.OCCUPANCY_TRANSITION_BLOCKED",
            }
        ]


def test_ls03_applicable_missing_intent_preserves_slot_evidence() -> None:
    old = IRNode(kind=IRNodeKind.SECTION, label="1", text="old")
    state = ReplayState(IRNode(kind=IRNodeKind.BODY, children=(old,)))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    rop = _rop(op_type=OpType.REPLACE, muutos_ir=payload)
    rop.intent = None
    landed = IRNode(kind=IRNodeKind.BODY, children=(payload,))
    findings = _drive_apply(rop=rop, new_ir=landed, strict=True, state=state)
    unresolved = [
        finding
        for finding in findings
        if finding.kind == "APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED"
    ]
    assert unresolved
    detail = unresolved[0].detail
    assert detail["rule_id"] == "typed_intent_absent"
    assert detail["observed_occupancy"] == "substantive"
    assert detail["evaluated_path"] == (("section", "1"),)


def test_ev05_op_without_authorization_rule_strict_blocks() -> None:
    """EV-05/FW-01: a state-mutating op with no resolvable authorization rule_id
    (empty op_id) strict-blocks with the authorization-required finding."""
    op = AmendmentOp(
        op_id="",  # no stable identity -> no execution-authorization rule resolves
        op_type=cast(Any, "REPLACE"),
        **fi_section_target("1"),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1"),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
    )
    # Land a write at the declared target so only the authorization gate is the
    # subject (occupancy: a write at section 1 from absent is the same lane, but
    # an absent REPLACE also trips occupancy; assert the authorization code is present).
    landed = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
    )
    findings = _drive_apply(rop=rop, new_ir=landed, strict=True)
    hits = [
        f
        for f in findings
        if f.kind == "EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED" and f.blocking
    ]
    assert hits, "an op with no resolvable authorization rule must strict-block (EV-05)"
    assert hits[0].detail["required_proofs"]


def test_ev05_op_id_is_not_replay_authority_strict_blocks() -> None:
    """AUTHORITY CONTAINMENT (S0-01): a stable op_id is NOT replay authority.

    An op carrying a non-empty op_id ("replace_1") still strict-blocks with the
    missing-authorization finding — its identity never mints replay authority. This
    replaces the old defect-pinning test that asserted op_id -> clean (no finding).
    """
    rop = _ls01_rop_target_section_1()  # op_id="replace_1"
    in_boundary = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="x"),),
    )
    findings = _drive_apply(rop=rop, new_ir=in_boundary, strict=True)
    hits = [
        f
        for f in findings
        if f.kind == "EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED" and f.blocking
    ]
    assert hits, (
        "a non-empty op_id must NOT resolve replay authority; the strict path must "
        "still block with the missing-authorization finding (op_id is not authority)"
    )
    assert hits[0].detail["required_proofs"]
    # The gate never reports the op's carrier as meeting the future replay-authorized
    # contract (and even an exact-True carrier is not accepted — no promotion proof).
    assert hits[0].detail["effect_execution_authorization_carrier_shape_ok"] is False


def test_resolve_op_execution_authorization_is_neutral_never_effect_execution_authorization() -> None:
    """S0-01: the per-op resolver returns a NEUTRAL authorization for EVERY op.

    A forged/arbitrary op_id can never yield ``effect_execution_authorization=True``. The
    authorization is executable (dry-run materialization) but carries no replay
    authority and names the absent verifier in ``required_proofs``.
    """
    from types import SimpleNamespace

    from lawvm.finland.apply_resolved_op import (
        _APPLY_OP_NEUTRAL_AUTHORIZATION_RULE_ID,
        _resolve_op_execution_authorization,
    )

    for op_id in ("forged-op-id", "replace_1", "", "  "):
        authorization = _resolve_op_execution_authorization(
            cast(Any, SimpleNamespace(op_id=op_id))
        )
        assert authorization is not None
        assert authorization.assessment_satisfied() is False
        assert authorization.required_proofs  # names the absent verifier
        # The rule_id is a fixed constant, NEVER derived from the op's identity.
        assert authorization.authorization_rule_id == _APPLY_OP_NEUTRAL_AUTHORIZATION_RULE_ID


def test_s0_02_post_write_gate_exception_blocks_and_not_consistent() -> None:
    """AUTHORITY CONTAINMENT (S0-02) FIRE-DRILL: a post-write gate exception is never
    swallowed into a clean-reading APPLY_FAILED.

    sol's exact reproduction: apply_op returns a CHANGED tree (the write lands), then
    ``_enforce_per_op_apply_authority`` raises RuntimeError. Pre-fix: the broad except
    muted it into APPLY_FAILED with blocking_findings=[] and the aggregate assessed
    CONSISTENT. Post-fix: the landed-but-unaudited write records a BLOCKING finding
    (conservative-blocking) + disposition APPLY_FAILED, and assessing over the
    collected receipts+findings is NOT CONSISTENT. (Genuine defect families —
    NameError/TypeError/AttributeError — and conservation-totality breaches fail loud
    instead; those are pinned in tests/test_fi_apply_write_receipt_seam.py.)
    """
    import lawvm.finland.apply_resolved_op as _mod
    from lawvm.finland.apply_replay_authorization import (
        assess_apply_outcome_consistency,
    )

    state = _state()
    rop = _ls01_rop_target_section_1()
    landed = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="x"),),
    )

    def fake_apply_op(current_state: ReplayState, *_a: Any, **_k: Any) -> ReplayState:
        return current_state.with_ir(landed)

    def exploding_gate(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("gate exploded")

    findings: list[Any] = []
    sinks = ApplyResolvedOpSinks(findings_out=findings, mutation_events_out=[])
    request = ApplyResolvedOpRequest(
        state=state,
        ctx=_ctx(state),
        rop=rop,
        amendment_id="12/2015",
        replay_mode="official_consolidation",
        strict_profile=None,
    )
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_mod, "_apply_op_with_attempt_recorder", fake_apply_op)
        mp.setattr(_mod, "_enforce_per_op_apply_authority", exploding_gate)
        result = apply_resolved_op_with_audit(request, sinks)

    # The landed write is surfaced as APPLY_FAILED, never a clean-reading APPLIED.
    assert result.disposition == "APPLY_FAILED"
    # A BLOCKING write-receipt-violation finding TAGGED as a post-write gate
    # exception was recorded for the landed write.
    post_write = [
        f
        for f in findings
        if f.kind == "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET"
        and f.blocking
        and f.detail.get("post_write_gate_exception") is True
    ]
    assert post_write, (
        "a post-write gate exception after a landed write must record a blocking "
        "finding tagged post_write_gate_exception"
    )
    # The aggregate over the collected receipts+findings is NOT CONSISTENT.
    consistency = assess_apply_outcome_consistency(
        write_receipts=sinks.write_receipts_out,
        findings=findings,
    )
    assert consistency.consistency_status != "CONSISTENT"


def test_s0_01_gate_never_accepts_forged_or_truthy_authorization() -> None:
    """P2-S0-01: the gate has NO accepting branch. A forged/truthy/subclass carrier —
    AND even a well-formed exact-True carrier — ALL strict-block; none is accepted."""
    from types import SimpleNamespace

    import lawvm.finland.apply_resolved_op as _mod
    from lawvm.core.execution_authorization import (
        AssessmentVerdict,
        ExecutionAuthorization,
    )

    def _neutral() -> ExecutionAuthorization:
        return cast(
            ExecutionAuthorization,
            _mod._resolve_op_execution_authorization(
                cast(Any, SimpleNamespace(op_id="seed"))
            ),
        )

    # 1) exact carrier left UNSATISFIED (default gate path; never an accepting branch).
    exact_one = _neutral()
    assert exact_one.assessment_verdict is not AssessmentVerdict.SATISFIED

    # 2) a genuine SUBCLASS with a lying SATISFIED property (exact-type fails).
    class _LyingSubclass(ExecutionAuthorization):  # type: ignore[misc]
        __slots__ = ()

        @property
        def assessment_verdict(self) -> AssessmentVerdict:  # type: ignore[override]
            return AssessmentVerdict.SATISFIED

    subclass = object.__new__(_LyingSubclass)
    object.__setattr__(subclass, "authorization_status", "lie")

    # 3) an UNRELATED object with a SATISFIED-shaped virtual attr.
    unrelated = SimpleNamespace(
        op_id="x",
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="lie",
    )

    # 4) a WELL-FORMED exact-SATISFIED carrier — still NOT accepted (no promotion proof).
    exact_true = _neutral()
    object.__setattr__(exact_true, "assessment_verdict", AssessmentVerdict.SATISFIED)

    for label, forged in (
        ("exact_one", exact_one),
        ("subclass", subclass),
        ("unrelated", unrelated),
        ("exact_true", exact_true),
    ):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(
                _mod,
                "_resolve_op_execution_authorization",
                lambda _rop, _f=forged: _f,
            )
            findings: list[Any] = []
            _mod._gate_execution_authorization_at_op(
                rop=cast(Any, SimpleNamespace(op_id="forged")),
                is_strict=True,
                source_statute="x",
                findings_out=findings,
            )
        blocked = [
            f
            for f in findings
            if f.kind == "EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED" and f.blocking
        ]
        assert blocked, (
            f"forged carrier {label} must strict-block (no accepting branch exists); "
            "it must NEVER be accepted as replay authority"
        )


def test_s0_02_landed_write_with_absent_finding_sink_fails_loud() -> None:
    """P2-S0-02: a LANDED write with no finding ledger fails loud — it can never skip
    its blocking authority/firewall record because the sink was None. Covers both the
    ordinary strict write and the post-write-exception reproduction."""
    import lawvm.finland.apply_resolved_op as _mod
    from lawvm.finland.apply_resolved_op import LandedWriteMissingFindingSinkError

    state = _state()
    rop = _ls01_rop_target_section_1()
    landed = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="x"),),
    )

    def fake_apply_op(current_state: ReplayState, *_a: Any, **_k: Any) -> ReplayState:
        return current_state.with_ir(landed)

    def exploding_gate(*_a: Any, **_k: Any) -> None:  # pragma: no cover - unreached
        raise RuntimeError("gate exploded")

    # ordinary strict write, findings_out=None (absent ledger) -> fail loud
    request = ApplyResolvedOpRequest(
        state=state,
        ctx=_ctx(state),
        rop=rop,
        amendment_id="12/2015",
        replay_mode="official_consolidation",
        strict_profile=_strict_profile(),
    )
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_mod, "_apply_op_with_attempt_recorder", fake_apply_op)
        with pytest.raises(LandedWriteMissingFindingSinkError):
            apply_resolved_op_with_audit(
                request, ApplyResolvedOpSinks(mutation_events_out=[])
            )

    # sol's post-write RuntimeError reproduction: the fail-loud fires FIRST (before
    # the post-write region), so the write can never read clean with an absent sink.
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_mod, "_apply_op_with_attempt_recorder", fake_apply_op)
        mp.setattr(_mod, "_enforce_per_op_apply_authority", exploding_gate)
        with pytest.raises(LandedWriteMissingFindingSinkError):
            apply_resolved_op_with_audit(
                request, ApplyResolvedOpSinks(mutation_events_out=[])
            )


def test_ev04_observation_cannot_enter_apply_authority_source_set() -> None:
    """EV-04: a blocking role=='observation' finding fed to the authority aggregate
    fails loud (observations explain authority, they do not become authority)."""
    from lawvm.core.phase_result import Finding
    from lawvm.finland.apply_replay_authorization import (
        ObservationPromotedToAuthorityError,
        _apply_authority_relevant_findings,
        assess_apply_outcome_consistency,
    )

    # A normal (blocking violation) finding is authority-relevant.
    violation = Finding(
        kind="REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET",
        role="violation",
        stage="apply",
        blocking=True,
        detail={},
    )
    assert _apply_authority_relevant_findings([violation]) == (violation,)

    # A non-blocking observation is simply not authority-relevant (filtered out).
    observation = Finding(
        kind="APPLY.MUTATION_BOUNDARY_FINDING_AT_OP",
        role="observation",
        stage="apply",
        blocking=False,
        detail={},
    )
    assert _apply_authority_relevant_findings([observation]) == ()
    # The assessment's blocking-finding conjunct stays clean when only a
    # non-blocking observation is present (it does not enter the source set).
    assert assess_apply_outcome_consistency(
        write_receipts=[], findings=[observation]
    ).no_blocking_apply_finding is True

    # A blocking observation (the EV-04 defect) is rejected loudly. Finding's own
    # validation forbids constructing one, so we build it via object.__new__ and
    # set fields directly to simulate the latent refactor hazard EV-04 guards
    # against (an observation that somehow became blocking and reached authority).
    promoted = object.__new__(Finding)
    object.__setattr__(promoted, "kind", "APPLY.MUTATION_BOUNDARY_FINDING_AT_OP")
    object.__setattr__(promoted, "role", "observation")
    object.__setattr__(promoted, "stage", "apply")
    object.__setattr__(promoted, "detail", {})
    object.__setattr__(promoted, "source_statute", "")
    object.__setattr__(promoted, "blocking", True)
    with pytest.raises(ObservationPromotedToAuthorityError):
        _apply_authority_relevant_findings([promoted])


def test_apply_resolved_op_audit_serializes_to_observation() -> None:
    state = _state()
    result = apply_resolved_op_with_audit(
        _request(state, _rop(muutos_ir=None)),
        ApplyResolvedOpSinks(),
    )

    observation = result.audit.to_observation()
    assert observation["kind"] == APPLY_RESOLVED_OP_AUDIT_KIND
    assert observation["source_statute"] == "12/2015"
    assert observation["detail"] == {
        "rule_id": FI_APPLY_RESOLVED_OP_RULE_ID,
        "source_effective": result.audit.source_effective,
        "source_expires": result.audit.source_expires,
        "op_id": "replace_1",
        "action_type": "REPLACE",
        "description": result.audit.description,
        "target_unit_kind": "section",
        "target_norm": "1",
        "target_chapter": "",
        "target_part": "",
        "target_paragraph": "",
        "target_item": "",
        "target_special": "",
        "disposition": "NO_APPLY_PASS",
    }


def _complete_section_receipt_rop(
    *,
    action: OpType,
    target_path: tuple[tuple[str, str], ...],
    payload: IRNode,
) -> ResolvedOp:
    """Build the exact typed input required by complete-section qualification."""

    from lawvm.core.payload_elaboration import PayloadCompletenessWitness

    source = OperationSource(
        statute_id="2099/1",
        effective="2099-01-01",
    )
    structural_action = {
        OpType.INSERT: StructuralAction.INSERT,
        OpType.REPLACE: StructuralAction.REPLACE,
    }[action]
    section_label = target_path[-1][1]
    chapter_label = next(
        (
            label
            for kind, label in reversed(target_path[:-1])
            if kind == "chapter"
        ),
        None,
    )
    op = AmendmentOp(
        op_id=f"{action.value.lower()}-{section_label}",
        op_type=action,
        target_kind=TargetKind.SECTION,
        target_unit_kind="section",
        target_section=section_label,
        target_chapter=chapter_label,
        source_statute=source.statute_id,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=0,
        action=structural_action,
        target=LegalAddress(path=target_path),
        payload=payload,
        source=source,
        snapshot_ownership="complete_subtree",
    )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm=section_label,
        target_chapter=chapter_label,
        target_address=LegalAddress(path=target_path),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_exact_complete_section",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=source,
    )


def _part_chapter_body(
    part_label: str,
    chapter_label: str,
    *sections: IRNode,
) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label=part_label,
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label=chapter_label,
                        children=sections,
                    ),
                ),
            ),
        ),
    )


def _chapter_body(chapter_label: str, *sections: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label=chapter_label,
                children=sections,
            ),
        ),
    )


def test_apply_path_resolution_memo_is_live_and_per_operation_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The public apply seam memoizes repeated receipt-path walks only per op."""

    import lawvm.finland.apply_resolved_op as apply_module

    old_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="88",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="old intro"),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="old item"),
        ),
    )
    new_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="88",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="new intro"),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="new item"),
        ),
    )
    before = ReplayState(_part_chapter_body("2", "11", old_section))
    after_ir = _part_chapter_body("2", "11", new_section)
    request = ApplyResolvedOpRequest(
        state=before,
        ctx=_ctx(before),
        rop=_complete_section_receipt_rop(
            action=OpType.REPLACE,
            target_path=(("chapter", "11"), ("section", "88")),
            payload=new_section,
        ),
        amendment_id="2099/1",
        replay_mode="official_consolidation",
    )
    calls: Counter[tuple[int, tuple[tuple[str, str], ...]]] = Counter()
    original_resolver = apply_module._resolve_canonical_receipt_path

    def counted_resolver(
        ir: IRNode,
        path: tuple[tuple[str, str], ...],
    ) -> IRNode | None:
        calls[(id(ir), path)] += 1
        return original_resolver(ir, path)

    def fake_apply(
        current_state: ReplayState,
        *_args: Any,
        **_kwargs: Any,
    ) -> ReplayState:
        return current_state.with_ir(after_ir)

    monkeypatch.setattr(
        apply_module,
        "_resolve_canonical_receipt_path",
        counted_resolver,
    )
    monkeypatch.setattr(
        apply_module,
        "_apply_op_with_attempt_recorder",
        fake_apply,
    )

    public_result = apply_module.apply_resolved_op_with_audit(
        request,
        ApplyResolvedOpSinks(),
    )
    public_calls = sum(calls.values())
    public_distinct = len(calls)
    assert apply_module._APPLY_PATH_RESOLUTION_SCOPE.get() is None

    calls.clear()
    private_result = apply_module._apply_resolved_op_with_audit(
        request,
        ApplyResolvedOpSinks(),
    )
    private_calls = sum(calls.values())
    private_distinct = len(calls)

    assert public_result.disposition == "APPLIED"
    assert private_result.disposition == "APPLIED"
    assert public_calls == public_distinct
    assert private_calls > private_distinct


def test_complete_section_replace_refines_descendant_diff_to_exact_live_target() -> None:
    """2011/1552 family: complete child writes account to the whole section."""

    import lawvm.finland.apply_resolved_op as apply_module
    from lawvm.finland.ops import SectionPathResolutionReason

    bound = (("chapter", "11"), ("section", "88"))
    exact = (("part", "2"), *bound)
    before_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="88",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="old intro"),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="old item"),
        ),
    )
    payload = dc_replace(
        before_section,
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="new intro"),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="new item"),
        ),
    )
    before = ReplayState(_part_chapter_body("2", "11", before_section))
    after = ReplayState(_part_chapter_body("2", "11", payload))
    observed = (
        (*exact, ("intro", "")),
        (*exact, ("paragraph", "1")),
    )
    sinks = ApplyResolvedOpSinks(findings_out=[])

    apply_module._collect_op_write_receipt(
        before,
        after,
        rop=_complete_section_receipt_rop(
            action=OpType.REPLACE,
            target_path=bound,
            payload=payload,
        ),
        strict_profile=None,
        source_statute="2099/1",
        sinks=sinks,
        observed_paths=observed,
    )

    assert len(sinks.write_receipts_out) == 1
    receipt = sinks.write_receipts_out[0]
    assert receipt.bound_target_path == exact
    assert receipt.landed_primary_path == exact
    assert receipt.replaced_paths == (exact,)
    assert receipt.recovery_rule_ids == (
        SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK.value,
    )
    assert sinks.write_audits_out[0].audit_status == "clean"


def test_complete_section_replace_ambiguous_live_suffix_stays_strict_rejectable() -> None:
    """Two live suffix matches cannot be collapsed to the convenient changed one."""

    import lawvm.finland.apply_resolved_op as apply_module
    from lawvm.finland.apply_replay_authorization import (
        _receipt_boundary_authorized,
    )

    bound = (("chapter", "11"), ("section", "88"))
    first_exact = (("part", "1"), *bound)
    old = IRNode(kind=IRNodeKind.SECTION, label="88", text="old")
    payload = IRNode(kind=IRNodeKind.SECTION, label="88", text="new")
    other = IRNode(kind=IRNodeKind.SECTION, label="88", text="other")
    before = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                _part_chapter_body("1", "11", old).children[0],
                _part_chapter_body("2", "11", other).children[0],
            ),
        )
    )
    after = ReplayState(
        dc_replace(
            before.ir,
            children=(
                _part_chapter_body("1", "11", payload).children[0],
                before.ir.children[1],
            ),
        )
    )
    sinks = ApplyResolvedOpSinks(findings_out=[])

    apply_module._collect_op_write_receipt(
        before,
        after,
        rop=_complete_section_receipt_rop(
            action=OpType.REPLACE,
            target_path=bound,
            payload=payload,
        ),
        strict_profile=_strict_profile(),
        source_statute="2099/1",
        sinks=sinks,
        observed_paths=((*first_exact, ("content", "")),),
    )

    receipt = sinks.write_receipts_out[0]
    assert receipt.bound_target_path == bound
    assert receipt.landed_primary_path == (*first_exact, ("content", ""))
    assert not receipt.divergence_explained()
    assert not _receipt_boundary_authorized(receipt)


def test_absent_section_insert_refines_covering_parent_to_exact_child() -> None:
    """2020/292 family: a proved chapter merge accounts to its inserted section."""

    import lawvm.finland.apply_resolved_op as apply_module
    from lawvm.core.recovery_kind import RecoveryKind

    bound = (("chapter", "12"), ("section", "99a"))
    parent = (("part", "5"), ("chapter", "12"))
    exact = (*parent, ("section", "99a"))
    existing = IRNode(kind=IRNodeKind.SECTION, label="99", text="existing")
    payload = IRNode(kind=IRNodeKind.SECTION, label="99a", text="temporary")
    before = ReplayState(_part_chapter_body("5", "12", existing))
    after = ReplayState(_part_chapter_body("5", "12", existing, payload))
    recovery = RecoveryKind.SECTION_INSERT_CHAPTER_MERGE_ABSORB.value
    sinks = ApplyResolvedOpSinks(findings_out=[])

    apply_module._collect_op_write_receipt(
        before,
        after,
        rop=_complete_section_receipt_rop(
            action=OpType.INSERT,
            target_path=bound,
            payload=payload,
        ),
        strict_profile=None,
        source_statute="2099/1",
        sinks=sinks,
        observed_paths=(parent,),
        recovery_rule_ids=(recovery,),
    )

    receipt = sinks.write_receipts_out[0]
    assert receipt.bound_target_path == exact
    assert receipt.landed_primary_path == exact
    assert receipt.created_paths == (exact,)
    assert receipt.recovery_rule_ids == (recovery,)
    assert sinks.write_audits_out[0].audit_status == "clean"


def test_absent_section_insert_payload_mismatch_stays_strict_rejectable() -> None:
    """A non-identical payload cannot borrow the chapter-merge landing."""

    import lawvm.finland.apply_resolved_op as apply_module
    from lawvm.finland.apply_replay_authorization import (
        _receipt_boundary_authorized,
    )
    from lawvm.core.recovery_kind import RecoveryKind

    bound = (("chapter", "12"), ("section", "99a"))
    parent = (("part", "5"), ("chapter", "12"))
    existing = IRNode(kind=IRNodeKind.SECTION, label="99", text="existing")
    claimed = IRNode(kind=IRNodeKind.SECTION, label="99a", text="claimed")
    landed = IRNode(kind=IRNodeKind.SECTION, label="99a", text="different")
    before = ReplayState(_part_chapter_body("5", "12", existing))
    after = ReplayState(_part_chapter_body("5", "12", existing, landed))
    sinks = ApplyResolvedOpSinks(findings_out=[])
    recovery = RecoveryKind.SECTION_INSERT_CHAPTER_MERGE_ABSORB.value

    apply_module._collect_op_write_receipt(
        before,
        after,
        rop=_complete_section_receipt_rop(
            action=OpType.INSERT,
            target_path=bound,
            payload=claimed,
        ),
        strict_profile=_strict_profile(),
        source_statute="2099/1",
        sinks=sinks,
        observed_paths=(parent,),
        recovery_rule_ids=(recovery,),
    )

    receipt = sinks.write_receipts_out[0]
    assert receipt.bound_target_path == bound
    assert receipt.landed_primary_path == parent
    assert not receipt.divergence_explained()
    assert not _receipt_boundary_authorized(receipt)


def test_absent_section_insert_ambiguous_parent_suffix_stays_strict_rejectable() -> None:
    """An observed parent cannot choose between duplicate live chapter suffixes."""

    import lawvm.finland.apply_resolved_op as apply_module
    from lawvm.finland.apply_replay_authorization import (
        _receipt_boundary_authorized,
    )
    from lawvm.core.recovery_kind import RecoveryKind

    bound = (("chapter", "12"), ("section", "99a"))
    first_parent = (("part", "1"), ("chapter", "12"))
    existing = IRNode(kind=IRNodeKind.SECTION, label="99", text="existing")
    payload = IRNode(kind=IRNodeKind.SECTION, label="99a", text="temporary")
    first_part = _part_chapter_body("1", "12", existing).children[0]
    second_part = _part_chapter_body("2", "12", existing).children[0]
    before = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(first_part, second_part),
        )
    )
    after = ReplayState(
        dc_replace(
            before.ir,
            children=(
                _part_chapter_body("1", "12", existing, payload).children[0],
                second_part,
            ),
        )
    )
    sinks = ApplyResolvedOpSinks(findings_out=[])
    recovery = RecoveryKind.SECTION_INSERT_CHAPTER_MERGE_ABSORB.value

    apply_module._collect_op_write_receipt(
        before,
        after,
        rop=_complete_section_receipt_rop(
            action=OpType.INSERT,
            target_path=bound,
            payload=payload,
        ),
        strict_profile=_strict_profile(),
        source_statute="2099/1",
        sinks=sinks,
        observed_paths=(first_parent,),
        recovery_rule_ids=(recovery,),
    )

    receipt = sinks.write_receipts_out[0]
    assert receipt.bound_target_path == bound
    assert receipt.landed_primary_path == first_parent
    assert not receipt.divergence_explained()
    assert not _receipt_boundary_authorized(receipt)


def test_absent_section_insert_without_recovery_rule_stays_strict_rejectable() -> None:
    """A unique live parent is evidence, not authority for scope expansion."""

    import lawvm.finland.apply_resolved_op as apply_module
    from lawvm.finland.apply_replay_authorization import (
        _receipt_boundary_authorized,
    )

    bound = (("chapter", "12"), ("section", "99a"))
    parent = (("part", "5"), ("chapter", "12"))
    existing = IRNode(kind=IRNodeKind.SECTION, label="99", text="existing")
    payload = IRNode(kind=IRNodeKind.SECTION, label="99a", text="temporary")
    before = ReplayState(_part_chapter_body("5", "12", existing))
    after = ReplayState(_part_chapter_body("5", "12", existing, payload))
    sinks = ApplyResolvedOpSinks(findings_out=[])

    apply_module._collect_op_write_receipt(
        before,
        after,
        rop=_complete_section_receipt_rop(
            action=OpType.INSERT,
            target_path=bound,
            payload=payload,
        ),
        strict_profile=_strict_profile(),
        source_statute="2099/1",
        sinks=sinks,
        observed_paths=(parent,),
    )

    receipt = sinks.write_receipts_out[0]
    assert receipt.bound_target_path == bound
    assert receipt.landed_primary_path == parent
    assert not receipt.divergence_explained()
    assert not _receipt_boundary_authorized(receipt)


def test_apply_absent_section_insert_ambiguous_parent_blocks_in_production() -> None:
    """The full apply seam must not authorize an order-selected chapter landing."""

    bound = (("chapter", "12"), ("section", "99a"))
    existing = IRNode(kind=IRNodeKind.SECTION, label="99", text="existing")
    payload = IRNode(kind=IRNodeKind.SECTION, label="99a", text="temporary")
    before = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                _part_chapter_body("1", "12", existing).children[0],
                _part_chapter_body("2", "12", existing).children[0],
            ),
        )
    )
    findings: list[Any] = []
    sinks = ApplyResolvedOpSinks(
        findings_out=findings,
        failed_ops_out=[],
        mutation_events_out=[],
        observed_touch_results_out=[],
    )

    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=before,
            ctx=_ctx(before),
            rop=_complete_section_receipt_rop(
                action=OpType.INSERT,
                target_path=bound,
                payload=payload,
            ),
            amendment_id="2099/1",
            replay_mode="official_consolidation",
            strict_profile=_strict_profile(),
            force_apply_pass=True,
        ),
        sinks,
    )

    assert result.disposition == "APPLY_FAILED"
    assert result.state.ir == before.ir
    assert result.landed_evidence is None
    assert sinks.write_receipts_out == sinks.write_audits_out == []
    assert result.migration_events == ()
    assert sinks.failed_ops_out is not None
    assert sinks.failed_ops_out[0].reason_code == "AmbiguousLookupError"
    assert "candidate_count=2" in sinks.failed_ops_out[0].reason
    assert sinks.mutation_events_out is not None
    assert all(event.outcome != "applied" for event in sinks.mutation_events_out)
    assert any(event.outcome == "failed" and event.failure_reason
               for event in sinks.mutation_events_out)


def test_apply_part_scoped_duplicate_section_rejects_without_write() -> None:
    """A duplicate chapterless section under one part cannot be first-match applied."""

    from lawvm.finland.apply_replay_authorization import (
        assess_apply_outcome_consistency,
    )

    before = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                _part_chapter_body(
                    "2",
                    "1",
                    IRNode(kind=IRNodeKind.SECTION, label="8", text="first"),
                ).children[0],
                _part_chapter_body(
                    "2",
                    "2",
                    IRNode(kind=IRNodeKind.SECTION, label="8", text="second"),
                ).children[0],
            ),
        )
    )
    op = AmendmentOp(
        op_id="replace_part_ii_section_8",
        op_type=OpType.REPLACE,
        **fi_section_target("8", part="II"),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="8", text="replacement"),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
        target_address=LegalAddress(
            path=(("part", "2"), ("section", "8"))
        ),
    )
    failed_ops: list[Any] = []
    mutation_events: list[Any] = []
    findings: list[Any] = []
    sinks = ApplyResolvedOpSinks(
        failed_ops_out=failed_ops,
        mutation_events_out=mutation_events,
        findings_out=findings,
    )

    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=before,
            ctx=_ctx(before),
            rop=rop,
            amendment_id="2099/1",
            replay_mode="official_consolidation",
            force_apply_pass=True,
        ),
        sinks,
    )

    assert result.state.ir == before.ir
    assert result.disposition == "APPLY_FAILED"
    assert sinks.write_receipts_out == []
    assert sinks.write_audits_out == []
    assert [failure.reason_code for failure in failed_ops] == [
        "resolver_binding_not_authoritative"
    ]
    assert [
        (event.outcome, event.reason_code)
        for event in mutation_events
        if event.op_id == rop.op_id
    ] == [("failed", "resolver_binding_not_authoritative")]
    assert not assess_apply_outcome_consistency(
        write_receipts=sinks.write_receipts_out,
        findings=findings,
    ).consistent


@pytest.mark.parametrize(
    "hostile_case",
    (
        "active_temporary",
        "underlying_permanent",
        "same_effective_tie",
        "temporary_payload_mismatch",
        "incoming_payload_mismatch",
        "extra_sibling_mutation",
        "covering_history",
        "related_migration",
        "underlying_same_effective_conflict",
        "zero_length_temporary",
    ),
)
def test_expired_temporary_section_insert_proof_fails_closed(
    hostile_case: str,
) -> None:
    """Only an exact expired overlay over legal absence earns INSERT proof."""

    import lawvm.finland.apply_resolved_op as apply_module

    target = (("chapter", "4"), ("section", "27"))
    old = IRNode(kind=IRNodeKind.SECTION, label="27", text="old permanent")
    temporary = IRNode(
        kind=IRNodeKind.SECTION,
        label="27",
        text="expired temporary",
    )
    canonical_incoming = IRNode(
        kind=IRNodeKind.SECTION,
        label="27",
        text="new permanent",
    )
    landed_incoming = canonical_incoming
    sibling = IRNode(kind=IRNodeKind.SECTION, label="28", text="unchanged")
    base = _chapter_body("4", old, sibling)
    before = ReplayState(_chapter_body("4", temporary, sibling))
    after_target = (
        dc_replace(landed_incoming, text="wrong incoming")
        if hostile_case == "incoming_payload_mismatch"
        else landed_incoming
    )
    after_sibling = (
        dc_replace(sibling, text="also changed")
        if hostile_case == "extra_sibling_mutation"
        else sibling
    )
    after = ReplayState(_chapter_body("4", after_target, after_sibling))
    source = OperationSource(
        statute_id="2099/1",
        effective="2099-01-01",
    )
    prior = LegalOperation(
        op_id="prior-owner",
        sequence=1,
        action=(
            StructuralAction.REPLACE
            if hostile_case == "underlying_permanent"
            else StructuralAction.REPEAL
        ),
        target=LegalAddress(path=target),
        payload=(
            old if hostile_case == "underlying_permanent" else None
        ),
        source=OperationSource(
            statute_id="2090/1",
            effective="2090-01-01",
        ),
    )
    temporary_owner = LegalOperation(
        op_id="temporary-owner",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target),
        payload=(
            dc_replace(temporary, text="different temporary")
            if hostile_case == "temporary_payload_mismatch"
            else temporary
        ),
        source=OperationSource(
            statute_id="2091/1",
            effective="2091-01-01",
            expires=(
                "2100-01-01"
                if hostile_case == "active_temporary"
                else (
                    "2091-01-01"
                    if hostile_case == "zero_length_temporary"
                    else "2098-01-01"
                )
            ),
        ),
    )
    history = [prior, temporary_owner]
    if hostile_case == "same_effective_tie":
        history.insert(
            1,
            dc_replace(
                temporary_owner,
                op_id="temporary-owner-tied",
            ),
        )
    if hostile_case == "covering_history":
        history.insert(
            1,
            LegalOperation(
                op_id="covering-chapter-owner",
                sequence=2,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("chapter", "4"),)),
                payload=IRNode(kind=IRNodeKind.CHAPTER, label="4"),
                source=OperationSource(
                    statute_id="2090/2",
                    effective="2090-06-01",
                ),
            ),
        )
    if hostile_case == "underlying_same_effective_conflict":
        history.insert(
            1,
            LegalOperation(
                op_id="same-day-permanent-owner",
                sequence=2,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=target),
                payload=old,
                source=OperationSource(
                    statute_id="2090/2",
                    effective="2090-01-01",
                ),
            ),
        )
    rop = _complete_section_receipt_rop(
        action=OpType.INSERT,
        target_path=target,
        payload=canonical_incoming,
    )
    rop._op_source_override = source
    sinks = ApplyResolvedOpSinks(findings_out=[])

    evidence = apply_module._collect_op_write_receipt(
        before,
        after,
        rop=rop,
        strict_profile=_strict_profile(),
        source_statute=source.statute_id,
        sinks=sinks,
        replay_history_ops=tuple(history),
        base_ir=base,
        migration_history_events=(
            (
                MigrationEvent(
                    event_id="related-move",
                    kind="move",
                    from_address=LegalAddress(
                        path=(("chapter", "3"), ("section", "27"))
                    ),
                    to_address=LegalAddress(path=target),
                    effective="2095-01-01",
                    source_statute="2095/1",
                ),
            )
            if hostile_case == "related_migration"
            else ()
        ),
    )

    assert evidence is not None
    assert evidence.expired_temporary_section_insert_proof is None


def test_expired_temporary_section_insert_proof_binds_exact_history() -> None:
    """A prior repeal plus one expired exact overlay earns the narrow proof."""

    import lawvm.finland.apply_resolved_op as apply_module

    target = (("chapter", "4"), ("section", "27"))
    old = IRNode(kind=IRNodeKind.SECTION, label="27", text="old permanent")
    temporary = IRNode(
        kind=IRNodeKind.SECTION,
        label="27",
        text="expired temporary",
    )
    canonical_incoming = IRNode(
        kind=IRNodeKind.SECTION,
        label="27",
        text="new permanent",
    )
    landed_incoming = canonical_incoming
    base = _chapter_body("4", old)
    before = ReplayState(_chapter_body("4", temporary))
    after = ReplayState(_chapter_body("4", landed_incoming))
    source = OperationSource(statute_id="2099/1", effective="2099-01-01")
    rop = _complete_section_receipt_rop(
        action=OpType.INSERT,
        target_path=target,
        payload=canonical_incoming,
    )
    rop._op_source_override = source
    history = (
        LegalOperation(
            op_id="prior-repeal",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=target),
            source=OperationSource(
                statute_id="2090/1",
                effective="2090-01-01",
            ),
        ),
        LegalOperation(
            op_id="temporary-owner",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=target),
            payload=temporary,
            source=OperationSource(
                statute_id="2091/1",
                effective="2091-01-01",
                expires="2098-01-01",
            ),
        ),
    )

    repeal_source = history[0].source
    temporary_source = history[1].source
    incoming_source = rop.resolved_op_source
    assert repeal_source is not None
    assert temporary_source is not None
    assert incoming_source is not None
    temporal_events = (
        TemporalEvent(
            event_id="test:repeal:commence",
            kind="commence",
            scope=TemporalScope(target_statute="test-parent"),
            effective=repeal_source.effective,
            source=repeal_source,
            target_operation=TemporalOperationSelector(
                source_statute=repeal_source.statute_id,
                operation_id=history[0].op_id,
            ),
        ),
        TemporalEvent(
            event_id="test:temporary:commence",
            kind="commence",
            scope=TemporalScope(target_statute="test-parent"),
            effective=temporary_source.effective,
            source=temporary_source,
            target_operation=TemporalOperationSelector(
                source_statute=temporary_source.statute_id,
                operation_id=history[1].op_id,
            ),
        ),
        TemporalEvent(
            event_id="test:temporary:expire",
            kind="expire",
            scope=TemporalScope(
                target_statute="test-parent",
                exact_addresses=(history[1].target,),
            ),
            expires=temporary_source.expires,
            source=temporary_source,
            target_operation=TemporalOperationSelector(
                source_statute=temporary_source.statute_id,
                operation_id=history[1].op_id,
            ),
        ),
        TemporalEvent(
            event_id="test:incoming:commence",
            kind="commence",
            scope=TemporalScope(target_statute="test-parent"),
            effective=incoming_source.effective,
            source=incoming_source,
            target_operation=TemporalOperationSelector(
                source_statute=incoming_source.statute_id,
                operation_id=rop.op_id,
            ),
        ),
    )

    evidence = apply_module._collect_op_write_receipt(
        before,
        after,
        rop=rop,
        strict_profile=_strict_profile(),
        source_statute=source.statute_id,
        sinks=ApplyResolvedOpSinks(findings_out=[]),
        replay_history_ops=history,
        base_ir=base,
        temporal_events=temporal_events,
        temporal_target_statute="test-parent",
    )

    assert evidence is not None
    proof = evidence.expired_temporary_section_insert_proof
    assert proof is not None, (
        evidence.receipt.bound_target_path,
        evidence.receipt.landed_primary_path,
        evidence.receipt.declared_footprint(),
        evidence.receipt.divergence_kind,
        evidence.audit.audit_status,
        evidence.exact_target_state.path
        if evidence.exact_target_state is not None
        else None,
    )
    assert proof.target_path == target
    assert proof.temporary_owner_op_id == "temporary-owner"
    assert proof.underlying_repeal_op_id == "prior-repeal"

    conflicting_temporal_event = TemporalEvent(
        event_id="test:incoming:conflict",
        kind="commence",
        scope=TemporalScope(target_statute="test-parent"),
        effective="2099-02-01",
        source=incoming_source,
        target_operation=TemporalOperationSelector(
            source_statute=incoming_source.statute_id,
            operation_id=rop.op_id,
        ),
    )
    conflicting_evidence = apply_module._collect_op_write_receipt(
        before,
        after,
        rop=rop,
        strict_profile=_strict_profile(),
        source_statute=source.statute_id,
        sinks=ApplyResolvedOpSinks(findings_out=[]),
        replay_history_ops=history,
        base_ir=base,
        temporal_events=(*temporal_events, conflicting_temporal_event),
        temporal_target_statute="test-parent",
    )
    assert conflicting_evidence is not None
    assert conflicting_evidence.expired_temporary_section_insert_proof is None

    missing_expiry_evidence = apply_module._collect_op_write_receipt(
        before,
        after,
        rop=rop,
        strict_profile=_strict_profile(),
        source_statute=source.statute_id,
        sinks=ApplyResolvedOpSinks(findings_out=[]),
        replay_history_ops=history,
        base_ir=base,
        temporal_events=tuple(
            event for event in temporal_events if event.kind != "expire"
        ),
        temporal_target_statute="test-parent",
    )
    assert missing_expiry_evidence is not None
    assert missing_expiry_evidence.expired_temporary_section_insert_proof is None


def test_complete_section_replace_captures_raw_to_target_audit_refinement() -> None:
    """Producer capture retains raw-to-target evidence; final receipt stays refined.

    Synthetic fixture via existing ``_complete_section_receipt_rop`` /
    ``_part_chapter_body`` helpers (reasons include
    ``synthetic_exact_complete_section``). Drives the production
    ``_collect_op_write_receipt`` producer used by apply-with-audit.
    Capture only — no parent-composition checker.
    """

    import lawvm.finland.apply_resolved_op as apply_module
    from lawvm.core.observed_write_audit import (
        COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE,
        ObservedCompleteSectionReplaceAuditRefinement,
        build_observed_write_audit,
    )

    bound = (("chapter", "11"), ("section", "88"))
    exact = (("part", "2"), *bound)
    before_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="88",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="old intro"),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="old item"),
        ),
    )
    payload = dc_replace(
        before_section,
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="new intro"),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="new item"),
        ),
    )
    before = ReplayState(_part_chapter_body("2", "11", before_section))
    after = ReplayState(_part_chapter_body("2", "11", payload))
    observed = (
        (*exact, ("intro", "")),
        (*exact, ("paragraph", "1")),
    )
    rop = _complete_section_receipt_rop(
        action=OpType.REPLACE,
        target_path=bound,
        payload=payload,
    )
    sinks = ApplyResolvedOpSinks(findings_out=[])
    evidence = apply_module._collect_op_write_receipt(
        before,
        after,
        rop=rop,
        strict_profile=None,
        source_statute="2099/1",
        sinks=sinks,
        observed_paths=observed,
    )
    assert evidence is not None
    refinement = evidence.complete_section_replace_audit_refinement
    assert type(refinement) is ObservedCompleteSectionReplaceAuditRefinement
    assert refinement.profile_id == COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE
    assert refinement.original_operation is rop.op.lo
    assert refinement.producer_observed_paths == observed
    assert refinement.canonicalized_observed_paths == (
        (*exact, ("intro", "")),
        (*exact, ("paragraph", "1")),
    )
    assert refinement.refinement_selected_paths == (exact,)
    assert refinement.pre_refinement_receipt is not evidence.receipt
    assert refinement.pre_refinement_receipt.declared_footprint() == observed
    assert refinement.pre_refinement_receipt.divergence_kind is None
    assert refinement.pre_refinement_receipt.recovery_rule_ids == ()
    assert refinement.pre_refinement_receipt.migration_rule_ids == ()
    assert refinement.pre_refinement_receipt.fallback_rule_ids == ()
    assert evidence.receipt.declared_footprint() == (exact,)
    assert evidence.audit.observed_changed_paths == (exact,)
    assert evidence.audit.audit_status == "clean"
    assert evidence.full_tree_before == before.ir
    assert evidence.full_tree_after == after.ir
    assert refinement.complete_physical_audit == build_observed_write_audit(
        before.ir,
        after.ir,
        refinement.pre_refinement_receipt,
    )
    assert sinks.findings_out == []


def test_complete_section_replace_audit_refinement_retained_on_apply_with_audit() -> None:
    """Real apply-with-audit retains capture-only refinement on landed_evidence.

    Synthetic complete-section REPLACE via ``_complete_section_receipt_rop`` /
    ``_part_chapter_body`` (``synthetic_exact_complete_section``). Drives the
    production ``apply_resolved_op_with_audit`` seam with the real apply
    executor — no fake recorder, invented mutation events, or observed-path
    override. ``strict_profile=None`` is observation-only; this does not prove
    admission or replay authorization. ``result.landed_evidence`` is the
    maintained consumer exercised here; occurrence-boundary retention is
    production wiring, not coverage claimed by this test.
    """

    from lawvm.core.observed_write_audit import (
        COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE,
        ObservedCompleteSectionReplaceAuditRefinement,
        build_observed_write_audit,
    )
    from lawvm.core.tree_ops import resolve

    bound = (("chapter", "11"), ("section", "88"))
    exact = (("part", "2"), *bound)
    before_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="88",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="old intro"),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="old item"),
        ),
    )
    payload = dc_replace(
        before_section,
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="new intro"),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="new item"),
        ),
    )
    before = ReplayState(_part_chapter_body("2", "11", before_section))
    surrounding_before = resolve(before.ir, (("part", "2"), ("chapter", "11")))
    assert surrounding_before is not None
    rop = _complete_section_receipt_rop(
        action=OpType.REPLACE,
        target_path=bound,
        payload=payload,
    )
    assert rop.op.lo is not None
    findings: list[Any] = []
    sinks = ApplyResolvedOpSinks(
        findings_out=findings,
        failed_ops_out=[],
        mutation_events_out=[],
        observed_touch_results_out=[],
    )
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=before,
            ctx=_ctx(before),
            rop=rop,
            amendment_id="2099/1",
            replay_mode="official_consolidation",
            strict_profile=None,
        ),
        sinks,
    )
    assert result.disposition == "APPLIED"
    after_ir = result.state.ir
    assert after_ir is not before.ir
    before_target = resolve(before.ir, exact)
    after_target = resolve(after_ir, exact)
    assert before_target == before_section
    assert after_target == payload
    surrounding_after = resolve(after_ir, (("part", "2"), ("chapter", "11")))
    assert surrounding_after is not None
    assert surrounding_after.kind == surrounding_before.kind
    assert surrounding_after.label == surrounding_before.label
    assert len(surrounding_after.children) == len(surrounding_before.children) == 1
    evidence = result.landed_evidence
    assert evidence is not None
    refinement = evidence.complete_section_replace_audit_refinement
    assert type(refinement) is ObservedCompleteSectionReplaceAuditRefinement
    assert refinement.profile_id == COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE
    assert refinement.original_operation is rop.op.lo
    assert refinement.refinement_selected_paths == (exact,)
    assert refinement.pre_refinement_receipt is not evidence.receipt
    assert refinement.pre_refinement_receipt.declared_footprint() == (
        (*exact, ("intro", "")),
        (*exact, ("paragraph", "1")),
    )
    assert refinement.producer_observed_paths == (
        (*exact, ("intro", "")),
        (*exact, ("paragraph", "1")),
    )
    assert refinement.complete_physical_audit == build_observed_write_audit(
        before.ir,
        after_ir,
        refinement.pre_refinement_receipt,
    )
    assert evidence.receipt.declared_footprint() == (exact,)
    assert evidence.receipt.bound_target_path == exact
    assert evidence.receipt.landed_primary_path == exact
    assert evidence.audit.observed_changed_paths == (exact,)
    assert evidence.audit.audit_status == "clean"
    assert evidence.audit.receipt_declared_paths == evidence.receipt.declared_footprint()
    assert evidence.full_tree_before == before.ir
    assert evidence.full_tree_after == after_ir
    assert not any(finding.blocking for finding in findings)
    assert any(
        finding.kind == "APPLY.MUTATION_BOUNDARY_FINDING_AT_OP"
        for finding in findings
    )
    assert sinks.write_audits_out == [evidence.audit]
    assert sinks.write_receipts_out == [evidence.receipt]


def test_complete_section_replace_audit_refinement_absent_on_unsupported_branch() -> None:
    """Other exact-target refinements do not mint the complete-section record."""

    import lawvm.finland.apply_resolved_op as apply_module

    bound = (("chapter", "11"), ("section", "88"))
    first_exact = (("part", "1"), *bound)
    old = IRNode(kind=IRNodeKind.SECTION, label="88", text="old")
    payload = IRNode(kind=IRNodeKind.SECTION, label="88", text="new")
    other = IRNode(kind=IRNodeKind.SECTION, label="88", text="other")
    before = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                _part_chapter_body("1", "11", old).children[0],
                _part_chapter_body("2", "11", other).children[0],
            ),
        )
    )
    after = ReplayState(
        dc_replace(
            before.ir,
            children=(
                _part_chapter_body("1", "11", payload).children[0],
                before.ir.children[1],
            ),
        )
    )
    sinks = ApplyResolvedOpSinks(findings_out=[])
    evidence = apply_module._collect_op_write_receipt(
        before,
        after,
        rop=_complete_section_receipt_rop(
            action=OpType.REPLACE,
            target_path=bound,
            payload=payload,
        ),
        strict_profile=_strict_profile(),
        source_statute="2099/1",
        sinks=sinks,
        observed_paths=((*first_exact, ("content", "")),),
    )
    assert evidence is not None
    assert evidence.complete_section_replace_audit_refinement is None


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("with_failure_sink", [False, True])
@pytest.mark.parametrize("base_has_snapshot_section", [False, True])
@pytest.mark.parametrize("parents", ["raw_exact", "duplicate", "normalized_tie", "complete_second", "complete_duplicate"])
def test_cited_parent_scaffold_keeps_complete_binding_and_failed_disposition(
    parents: str, base_has_snapshot_section: bool, strict: bool, with_failure_sink: bool,
) -> None:
    """PBR-HIST-01: both cited recovery callers reach the audited apply consumer."""
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.finland.strict_profile import default_finland_strict_profile

    def chapter(label: str, *children: IRNode) -> IRNode:
        return IRNode(kind=IRNodeKind.CHAPTER, label=label, children=children)

    def part(label: str, *children: IRNode) -> IRNode:
        return IRNode(kind=IRNodeKind.PART, label=label, children=children)

    first_label = "II" if parents in {"raw_exact", "normalized_tie"} else "2"
    second_label = "2." if parents == "normalized_tie" else "2"
    first_chapter = "9" if parents == "complete_duplicate" else "5"
    second_chapter = "9" if parents in {"complete_second", "complete_duplicate"} else "6"
    state = ReplayState(IRNode(kind=IRNodeKind.BODY, children=(
        part(first_label, chapter(first_chapter)),
        part(second_label, chapter(second_chapter)),
    )))
    snapshot = IRNode(kind=IRNodeKind.SECTION, label="131", text="OLD")
    target = LegalAddress(path=(("part", "2"), ("chapter", "9"), ("section", "131")))
    base = (IRNode(kind=IRNodeKind.BODY, children=(part("2", chapter("9", snapshot)),))
            if base_has_snapshot_section else state.ir)
    source = OperationSource(statute_id="2014/41")
    history = (LegalOperation(
        op_id="snapshot_section_131", sequence=0, action=StructuralAction.REPLACE,
        target=target, payload=snapshot, source=source,
    ),)
    op = AmendmentOp(
        op_id="cited_rebirth", op_type=OpType.REPLACE,
        **fi_section_target("131", chapter="9", part="2"),
        target_version_statute_id="2014/41", source_statute="2024/899",
    )
    rop = ResolvedOp.from_amendment_op(
        op, muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="131", text="RESTORED"),
        cross_ir=None, target_unit_kind="section", target_norm="131", target_chapter="9",
    )
    sinks = ApplyResolvedOpSinks(
        failed_ops_out=[] if with_failure_sink else None,
        source_pathologies_out=[], mutation_events_out=[], findings_out=[],
    )
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=StatuteContext(id="1999/132", title="Synthetic cited rebirth", base_ir=base,
                              base_xml_bytes=b"<body/>"),
            rop=rop, amendment_id="2024/899", replay_mode="legal_pit",
            replay_history_ops=history,
            strict_profile=default_finland_strict_profile() if strict else None,
        ), sinks,
    )
    if parents in {"duplicate", "normalized_tie", "complete_duplicate"}:
        assert result.disposition == "APPLY_FAILED"
        assert result.state.ir == state.ir
        assert sinks.write_receipts_out == sinks.write_audits_out == []
        assert result.migration_events == ()
        assert sinks.source_pathologies_out is not None
        refusal = next(p for p in sinks.source_pathologies_out
                       if p.code == "SECTION_PARENT_BINDING_REFUSED")
        assert refusal.detail["candidate_count"] == 2
        assert sinks.mutation_events_out is not None
        assert any(e.outcome == "failed" and e.reason_code == "AmbiguousLookupError"
                   for e in sinks.mutation_events_out)
        if sinks.failed_ops_out is not None:
            assert sinks.failed_ops_out[0].reason_code == "AmbiguousLookupError"
    else:
        assert result.disposition == "APPLIED"
        assert result.state.ir.children[0] == state.ir.children[0]
        assert "RESTORED" in irnode_to_text(result.state.ir.children[1])
        assert len(sinks.write_receipts_out) == 1


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("with_failure_sink", [False, True])
@pytest.mark.parametrize("duplicate_parent", [False, True])
def test_cross_heading_parent_refusal_is_failed_not_benign_noop(
    duplicate_parent: bool, strict: bool, with_failure_sink: bool,
) -> None:
    """PBR-XIR-03: a unique leaf does not prove its cross-heading parent."""
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.finland.strict_profile import default_finland_strict_profile

    def part(section: str) -> IRNode:
        return IRNode(kind=IRNodeKind.PART, label="2", children=(IRNode(
            kind=IRNodeKind.CHAPTER, label="9", children=(IRNode(
                kind=IRNodeKind.SECTION, label=section, text="OLD",
            ),),
        ),))

    children = (part("10"), part("33")) if duplicate_parent else (part("33"),)
    state = ReplayState(IRNode(kind=IRNodeKind.BODY, children=children))
    op = AmendmentOp(op_id="insert_cross", op_type=OpType.INSERT,
                     **fi_section_target("33", chapter="9", part="2"))
    rop = ResolvedOp.from_amendment_op(
        op, muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="33", text="NEW"),
        cross_ir=IRNode(kind=IRNodeKind.CROSS_HEADING, text="NEW CROSS HEADING"),
        target_unit_kind="section", target_norm="33", target_chapter="9",
    )
    sinks = ApplyResolvedOpSinks(
        failed_ops_out=[] if with_failure_sink else None,
        source_pathologies_out=[], mutation_events_out=[], findings_out=[],
    )
    result = apply_resolved_op_with_audit(ApplyResolvedOpRequest(
        state=state, ctx=_ctx(state), rop=rop, amendment_id="12/2015",
        replay_mode="legal_pit",
        strict_profile=default_finland_strict_profile() if strict else None,
    ), sinks)
    if duplicate_parent:
        assert result.disposition == "APPLY_FAILED"
        assert result.state.ir == state.ir
        assert result.migration_events == ()
        assert sinks.write_receipts_out == sinks.write_audits_out == []
        assert sinks.source_pathologies_out is not None
        refusal = next(p for p in sinks.source_pathologies_out
                       if p.code == "SECTION_INSERT_SCOPED_PARENT_AMBIGUOUS")
        assert refusal.detail["candidate_count"] == 2
        assert sinks.mutation_events_out is not None
        assert any(e.outcome == "failed" and e.failure_reason
                   for e in sinks.mutation_events_out)
    else:
        assert result.disposition == "APPLIED"
        assert "NEW CROSS HEADING" in irnode_to_text(result.state.ir)
        assert len(sinks.write_receipts_out) == 1
