"""Interaction review 2026-10-30, Finland typed apply.

Synthetic drivers for the owned apply waist. They are not corpus proof.
"""

import datetime as dt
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
)
from lawvm.core.phase_result import Finding
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    apply_resolved_op_with_audit,
)
from lawvm.finland.apply_runtime_support import (
    ExactExpiredSubsectionSlotProof,
    _container_replace_prior_child_paths,
    _emit_section_snapshot,
    _latest_non_expiring_subsection_payload_for_path,
    _latest_target_op_for_path,
    _section_node_from_base_ir,
    _snapshot_child_evidence_hash,
)
from lawvm.finland.payload_normalize import _build_subsection_slot_assignment
from lawvm.finland.apply_typed_dispatch import (
    _apply_intent_move,
    _apply_intent_relabel,
    apply_authorized_atomic_subsection_terminal_relabel,
)
from lawvm.finland.ops import (
    AmendmentOp,
    FailedOp,
    OpType,
    ResolvedOp,
    get_replay_profile,
)
from lawvm.finland.relabel_identity import AtomicSubsectionRelabelAuthorization
from lawvm.finland.replay_capture import ReplayLegalOperationCaptureList
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.target_selector_facades import (
    TargetSelectorKwarg,
    fi_chapter_target,
    fi_section_target,
)


def _ctx(state: ReplayState) -> StatuteContext:
    return StatuteContext(
        id="100/2010",
        title="Synthetic",
        base_ir=state.ir,
        base_xml_bytes=b"<akn/>",
    )


def _relabel_intent(source: LegalAddress, destination: LegalAddress) -> Relabel:
    return Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(source),
        destination=NodeTarget(destination),
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.same_slot_replace(),
            coverage=CoverageMode.EXACT,
        ),
    )


def _renumber_rop(
    *,
    op_id: str,
    source: LegalAddress,
    destination: LegalAddress,
    target_unit_kind: str,
    target_norm: str,
    target_chapter: str | None,
    selector: TargetSelectorKwarg,
) -> ResolvedOp:
    lo = LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=source,
        destination=destination,
        source=OperationSource(
            statute_id="12/2015",
            effective="2024-06-01",
        ),
    )
    op = AmendmentOp(
        op_id=op_id,
        op_type=OpType.RENUMBER,
        source_statute="12/2015",
        lo=lo,
        **selector,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind=cast(Any, target_unit_kind),
        target_norm=target_norm,
        target_chapter=target_chapter,
        target_address=source,
        destination_address=destination,
        op_source=lo.source,
    )
    bound_source = rop.resolved_target_address
    bound_destination = rop.resolved_destination_address
    assert bound_source is not None and bound_destination is not None
    rop.intent = _relabel_intent(bound_source, bound_destination)
    return rop


def _drive_relabel(
    state: ReplayState,
    rop: ResolvedOp,
    *,
    path_hint: tuple[tuple[str, str], ...] | None = None,
) -> tuple[ReplayState, list[FailedOp], list[Any]]:
    intent = rop.intent
    assert isinstance(intent, Relabel)
    failed: list[FailedOp] = []
    events: list[Any] = []
    new_state = _apply_intent_relabel(
        state,
        rop,
        rop.description(),
        intent,
        _ctx(state),
        get_replay_profile("official_consolidation"),
        "test",
        failed_ops_out=failed,
        mutation_events_out=events,
        findings_out=[],
        path_hint=path_hint,
    )
    return new_state, failed, events


def _subsection(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SUBSECTION, label=label, text=text)


def _item(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.PARAGRAPH, label=label, text=text)


def _labels(node: IRNode, kind: IRNodeKind) -> list[str]:
    return [child.label or "" for child in node.children if child.kind is kind]


def test_stage1_exception_records_failed_op_and_keeps_fi_runtime_loud() -> None:
    source = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "2"),))
    rop = _renumber_rop(
        op_id="renumber_1",
        source=source,
        destination=destination,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        selector=fi_section_target("1"),
    )
    state = ReplayState(IRNode(kind=IRNodeKind.BODY))
    request = ApplyResolvedOpRequest(
        state=state,
        ctx=_ctx(state),
        rop=rop,
        amendment_id="12/2015",
        replay_mode="official_consolidation",
    )

    def _boom(*_args: Any, **_kwargs: Any) -> ReplayState:
        raise RuntimeError("typed apply exploded")

    failed: list[FailedOp] = []
    events: list[Any] = []
    import lawvm.finland.apply_resolved_op as apply_mod

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(apply_mod, "_apply_op_with_attempt_recorder", _boom)
        result = apply_resolved_op_with_audit(
            request,
            ApplyResolvedOpSinks(
                failed_ops_out=failed,
                mutation_events_out=events,
                findings_out=[],
            ),
        )

    assert result.state is state
    assert result.disposition == "APPLY_FAILED"
    assert [(item.reason_code, item.reason) for item in failed] == [
        ("RuntimeError", "RuntimeError: typed apply exploded")
    ]
    assert [(event.outcome, event.reason_code, event.failure_reason) for event in events] == [
        ("failed", "RuntimeError", "RuntimeError: typed apply exploded")
    ]

    def _fi_contract(*_args: Any, **_kwargs: Any) -> ReplayState:
        raise RuntimeError("FI_MIGRATION_REBASE_PATH_EMPTY")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(apply_mod, "_apply_op_with_attempt_recorder", _fi_contract)
        with pytest.raises(RuntimeError, match="^FI_MIGRATION_REBASE_PATH_EMPTY$"):
            apply_resolved_op_with_audit(
                request,
                ApplyResolvedOpSinks(
                    failed_ops_out=[],
                    mutation_events_out=[],
                    findings_out=[],
                ),
            )


def test_part_scoped_chapter_relabel_does_not_take_first_match() -> None:
    in_part = IRNode(kind=IRNodeKind.CHAPTER, label="1", text="in-part")
    at_root = IRNode(kind=IRNodeKind.CHAPTER, label="1", text="at-root")
    state = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.PART, label="2", children=(in_part,)),
                at_root,
            ),
        )
    )
    source = LegalAddress(path=(("part", "2"), ("chapter", "1")))
    destination = LegalAddress(path=(("part", "2"), ("chapter", "9")))
    rop = _renumber_rop(
        op_id="renumber_ch",
        source=source,
        destination=destination,
        target_unit_kind="chapter",
        target_norm="1",
        target_chapter=None,
        selector=fi_chapter_target("1", part="2"),
    )
    new_state, failed, _events = _drive_relabel(
        state,
        rop,
        path_hint=(("chapter", "1"),),
    )

    assert failed == []
    assert (resolved := new_state.resolve((("part", "2"), ("chapter", "9")))) is not None
    assert resolved.text == "in-part"
    assert (resolved := new_state.resolve((("chapter", "1"),))) is not None
    assert resolved.text == "at-root"


def test_unresolved_part_scope_skips_instead_of_find() -> None:
    first = IRNode(kind=IRNodeKind.CHAPTER, label="1", text="first")
    second = IRNode(kind=IRNodeKind.CHAPTER, label="1", text="second")
    state = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.PART, label="1", children=(first,)),
                IRNode(kind=IRNodeKind.PART, label="2", children=(second,)),
            ),
        )
    )
    source = LegalAddress(path=(("part", "II"), ("chapter", "1")))
    destination = LegalAddress(path=(("part", "II"), ("chapter", "9")))
    rop = _renumber_rop(
        op_id="renumber_roman",
        source=source,
        destination=destination,
        target_unit_kind="chapter",
        target_norm="1",
        target_chapter=None,
        selector=fi_chapter_target("1", part="II"),
    )
    # from_amendment_op canonicalizes II to 2. This function must still skip
    # a part-scoped path that does not resolve, so pin the source form here.
    rop._target_address_override = source
    rop._destination_address_override = destination
    rop.intent = _relabel_intent(source, destination)
    new_state, failed, events = _drive_relabel(state, rop)

    assert failed == []
    assert (resolved := new_state.resolve((("part", "1"), ("chapter", "1")))) is not None
    assert resolved.text == "first"
    assert (resolved := new_state.resolve((("part", "2"), ("chapter", "1")))) is not None
    assert resolved.text == "second"
    assert [(event.outcome, event.reason_code) for event in events] == [
        ("skipped", "source_container_missing")
    ]


def test_several_container_prefixes_fail_instead_of_first_match() -> None:
    state = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.CHAPTER, label="1", text="root"),
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    children=(
                        IRNode(kind=IRNodeKind.CHAPTER, label="1", text="nested"),
                    ),
                ),
            ),
        )
    )
    source = LegalAddress(path=(("chapter", "1"),))
    destination = LegalAddress(path=(("chapter", "9"),))
    rop = _renumber_rop(
        op_id="renumber_ambiguous",
        source=source,
        destination=destination,
        target_unit_kind="chapter",
        target_norm="1",
        target_chapter=None,
        selector=fi_chapter_target("1"),
    )
    new_state, failed, events = _drive_relabel(
        state,
        rop,
        path_hint=(("part", "2"), ("chapter", "1")),
    )

    assert new_state.ir is state.ir
    assert [item.reason_code for item in failed] == ["source_container_ambiguous"]
    assert [(event.outcome, event.reason_code) for event in events] == [
        ("failed", "source_container_ambiguous")
    ]
    assert (resolved := new_state.resolve((("chapter", "1"),))) is not None
    assert resolved.text == "root"
    assert (resolved := new_state.resolve((("part", "2"), ("chapter", "1")))) is not None
    assert resolved.text == "nested"


def test_subsection_and_item_relabel_do_not_reorder_other_siblings() -> None:
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="heading"),
            _subsection("1", "one"),
            _subsection("b", "letter"),
            _subsection("3", "three"),
        ),
    )
    state = ReplayState(IRNode(kind=IRNodeKind.BODY, children=(section,)))
    source = LegalAddress(path=(("section", "1"), ("subsection", "3")))
    destination = LegalAddress(path=(("section", "1"), ("subsection", "2")))
    rop = _renumber_rop(
        op_id="renumber_sub",
        source=source,
        destination=destination,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        selector=fi_section_target("1", subsection=3),
    )
    new_state, failed, events = _drive_relabel(state, rop)
    landed = new_state.resolve((("section", "1"),))
    assert landed is not None
    assert _labels(landed, IRNodeKind.SUBSECTION) == ["1", "b", "2"]
    assert landed.children[0].kind is IRNodeKind.HEADING
    assert failed == []
    assert events[-1].renumbered_paths == (
        (
            (("section", "1"), ("subsection", "3")),
            (("section", "1"), ("subsection", "2")),
        ),
    )

    item_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    _item("1", "one"),
                    _item("b", "letter"),
                    _item("3", "three"),
                ),
            ),
        ),
    )
    item_state = ReplayState(
        IRNode(kind=IRNodeKind.BODY, children=(item_section,))
    )
    item_source = LegalAddress(
        path=(("section", "1"), ("subsection", "1"), ("item", "3"))
    )
    item_destination = LegalAddress(
        path=(("section", "1"), ("subsection", "1"), ("item", "2"))
    )
    item_rop = _renumber_rop(
        op_id="renumber_item",
        source=item_source,
        destination=item_destination,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        selector=fi_section_target("1", subsection=1, item="3"),
    )
    item_landed_state, item_failed, item_events = _drive_relabel(
        item_state,
        item_rop,
    )
    item_parent = item_landed_state.resolve(
        (("section", "1"), ("subsection", "1"))
    )
    assert item_parent is not None
    assert _labels(item_parent, IRNodeKind.PARAGRAPH) == ["1", "b", "2"]
    assert item_failed == []
    assert len(item_events[-1].renumbered_paths) == 1


def test_atomic_subsection_relabel_moves_only_the_relabeled_sibling() -> None:
    destination_node = _subsection("2", "expired")
    source_node = _subsection("3", "moving")
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            _subsection("1", "one"),
            _subsection("b", "letter"),
            source_node,
            destination_node,
        ),
    )
    state = ReplayState(IRNode(kind=IRNodeKind.BODY, children=(section,)))
    source = LegalAddress(path=(("section", "1"), ("subsection", "3")))
    destination = LegalAddress(path=(("section", "1"), ("subsection", "2")))
    rop = _renumber_rop(
        op_id="renumber_atomic",
        source=source,
        destination=destination,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        selector=fi_section_target("1", subsection=3),
    )
    bound_source = rop.resolved_target_address
    bound_destination = rop.resolved_destination_address
    assert bound_source is not None and bound_destination is not None
    authorization = AtomicSubsectionRelabelAuthorization(
        wave_id="wave-1",
        op_id=rop.op_id or "",
        source_path=tuple(bound_source.path),
        destination_path=tuple(bound_destination.path),
        terminal_expired_slot_proof=ExactExpiredSubsectionSlotProof(
            target_path=tuple(bound_destination.path),
            owner_op_id="owner",
            owner_source_statute="1/2000",
            owner_effective="2019-01-01",
            owner_expires="2020-01-01",
            incoming_effective="2024-06-01",
            owner_payload_hash=_snapshot_child_evidence_hash(destination_node),
        ),
    )
    events: list[Any] = []
    new_state = apply_authorized_atomic_subsection_terminal_relabel(
        state,
        rop,
        authorization,
        mutation_events_out=events,
        findings_out=[],
    )
    landed = new_state.resolve((("section", "1"),))
    assert landed is not None
    assert _labels(landed, IRNodeKind.SUBSECTION) == ["1", "b", "2"]
    moved = next(
        child
        for child in landed.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "2"
    )
    assert moved.text == "moving"
    assert len(events) == 1
    assert len(events[0].renumbered_paths) == 1


def test_section_node_from_base_ir_keeps_part_and_caches_resolved_path() -> None:
    part_one = IRNode(kind=IRNodeKind.SECTION, label="5", text="part-one")
    part_two = IRNode(kind=IRNodeKind.SECTION, label="5", text="part-two")
    base = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="1",
                        children=(part_one,),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="1",
                        children=(part_two,),
                    ),
                ),
            ),
        ),
    )
    failed_path = (("part", "II"), ("chapter", "1"), ("section", "5"))
    resolved_path = (("part", "2"), ("chapter", "1"), ("section", "5"))
    cache: dict[tuple[tuple[str, str], ...], IRNode | None] = {}
    found = _section_node_from_base_ir(base, failed_path, cache)
    assert found is part_two
    assert cache[resolved_path] is part_two
    assert failed_path not in cache

    ambiguous_path = (("chapter", "1"), ("section", "5"))
    ambiguous_cache: dict[tuple[tuple[str, str], ...], IRNode | None] = {}
    assert _section_node_from_base_ir(base, ambiguous_path, ambiguous_cache) is None
    assert ambiguous_cache[ambiguous_path] is None
    assert part_one not in ambiguous_cache.values()


def test_post_write_failure_returns_receipt_or_refuses_receiptless_state() -> None:
    import lawvm.finland.apply_resolved_op as apply_mod

    source = LegalAddress(path=(("section", "1"),))
    lo = LegalOperation(
        op_id="replace_gate",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=source,
        source=OperationSource(statute_id="12/2015", effective="2024-06-01"),
    )
    op = AmendmentOp(
        op_id="replace_gate",
        op_type=OpType.REPLACE,
        source_statute="12/2015",
        lo=lo,
        **fi_section_target("1"),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_address=source,
        op_source=lo.source,
    )
    before = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
    )
    state = ReplayState(before)
    landed = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),),
    )

    def _land(current: ReplayState, *_args: Any, **_kwargs: Any) -> ReplayState:
        return current.with_ir(landed)

    def _cross_check_boom(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("cross-check exploded")

    findings: list[Any] = []
    request = ApplyResolvedOpRequest(
        state=state,
        ctx=_ctx(state),
        rop=rop,
        amendment_id="12/2015",
        replay_mode="official_consolidation",
    )
    sinks = ApplyResolvedOpSinks(
        findings_out=findings,
        mutation_events_out=[],
        failed_ops_out=[],
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(apply_mod, "_apply_op_with_attempt_recorder", _land)
        patch.setattr(
            apply_mod,
            "cross_check_observed_vs_declared",
            _cross_check_boom,
        )
        result = apply_resolved_op_with_audit(request, sinks)

    assert result.disposition == "APPLY_FAILED"
    assert result.state is state
    assert result.state.ir is not landed
    assert result.landed_evidence is not None
    assert result.landed_evidence.full_tree_after is landed
    assert result.rejected_landed_write is not None
    assert result.rejected_landed_write.failed_candidate.ir is landed
    assert sinks.write_receipts_out == [result.landed_evidence.receipt]
    assert any(
        finding.detail.get("post_write_gate_exception") is True
        for finding in findings
    )

    def _receipt_boom(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("receipt exploded")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(apply_mod, "_apply_op_with_attempt_recorder", _land)
        patch.setattr(apply_mod, "_collect_op_write_receipt", _receipt_boom)
        receipt_failed = apply_resolved_op_with_audit(
            request,
            ApplyResolvedOpSinks(mutation_events_out=[]),
        )
    assert receipt_failed.disposition == "APPLY_FAILED"
    assert receipt_failed.state is state
    assert receipt_failed.state.ir is not landed
    assert receipt_failed.rejected_landed_write is not None
    assert receipt_failed.rejected_landed_write.failed_candidate.ir is landed
    assert (
        receipt_failed.rejected_landed_write.exception_diagnostic
        == "receipt exploded"
    )


def _history_op(
    op_id: str,
    path: tuple[tuple[str, str], ...],
    *,
    special: FacetKind | None = None,
    expires: str = "",
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=path, special=special),
        source=OperationSource(statute_id="12/2015", expires=expires),
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label=path[-1][1], text=op_id),
    )


def _reverse_selected_op(
    ops: list[LegalOperation],
    path: tuple[tuple[str, str], ...],
) -> LegalOperation | None:
    return next(
        (
            operation
            for operation in reversed(ops)
            if operation.target.special is None and operation.target.path == path
        ),
        None,
    )


def test_latest_target_op_index_selects_the_same_op_as_the_reverse_scan() -> None:
    path = (("section", "1"), ("subsection", "2"))
    other = (("section", "1"), ("subsection", "9"))
    older = _history_op("older", path, expires="")
    special = _history_op("special", path, special=FacetKind.HEADING, expires="")
    expiring = _history_op("expiring", path, expires="2020-01-01")
    elsewhere = _history_op("elsewhere", other)
    plain = [older, special, elsewhere, expiring]
    assert _latest_target_op_for_path(plain, path) is expiring
    assert _latest_target_op_for_path(plain, path) is _reverse_selected_op(plain, path)
    # The non-expiring payload walk is a different selection. The index must
    # not be treated as that walk: it returns the later expiring op.
    non_expiring = next(
        operation.payload
        for operation in reversed(plain)
        if (
            operation.target.special is None
            and operation.target.path == path
            and operation.source is not None
            and not operation.source.expires
            and operation.payload is not None
            and operation.payload.kind is IRNodeKind.SUBSECTION
        )
    )
    assert non_expiring is older.payload
    assert _latest_target_op_for_path(plain, path) is not older

    captured = ReplayLegalOperationCaptureList()
    captured.extend((older, special))
    assert _latest_target_op_for_path(captured, path) is _reverse_selected_op(
        captured,
        path,
    )
    captured.append(expiring)
    assert _latest_target_op_for_path(captured, path) is expiring
    assert _latest_target_op_for_path(captured, path) is _reverse_selected_op(
        list(captured),
        path,
    )


def test_payload_absent_subsection_insert_keeps_lettered_sibling_after_one() -> None:
    """A payload-backed insert places ``2`` after ``b`` on the rejected candidate.

    ``default_label_sort_key`` puts a non-numeric label before ``1``. Sorting the
    whole sibling list would move ``b`` in front of ``1``. The receipt account
    for this relabel shape fails, so that candidate is evidence and the
    successor stays the original tree.
    """

    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="heading"),
            _subsection("1", "one"),
            _subsection("b", "letter"),
            _subsection("3", "three"),
        ),
    )
    state = ReplayState(IRNode(kind=IRNodeKind.BODY, children=(section,)))
    source = LegalAddress(path=(("section", "1"), ("subsection", "4")))
    destination = LegalAddress(path=(("section", "1"), ("subsection", "2")))
    lo = LegalOperation(
        op_id="renumber_absent_lettered",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=source,
        destination=destination,
        source=OperationSource(
            statute_id="12/2015",
            enacted="2024-01-01",
            effective="2024-06-01",
            raw_text="nykyinen 4 momentti siirtyy 2 momentiksi",
        ),
    )
    op = AmendmentOp(
        op_id=lo.op_id,
        op_type=OpType.RENUMBER,
        target_section="1",
        target_unit_kind="section",
        target_paragraph=4,
        source_statute=lo.source.statute_id if lo.source is not None else "",
        lo=lo,
    )
    payload_subsection = _subsection("2", "inserted")
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(payload_subsection,),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        slot_assignment=_build_subsection_slot_assignment(payload, [op]),
    )
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=_ctx(state),
            rop=rop,
            amendment_id="12/2015",
            replay_mode="official_consolidation",
        ),
        ApplyResolvedOpSinks(
            failed_ops_out=[],
            mutation_events_out=[],
            findings_out=[],
        ),
    )
    assert result.disposition == "APPLY_FAILED"
    assert result.state.ir is state.ir
    successor = result.state.resolve((("section", "1"),))
    assert successor is not None
    assert _labels(successor, IRNodeKind.SUBSECTION) == ["1", "b", "3"]
    rejected = result.rejected_landed_write
    assert rejected is not None
    assert rejected.exception_diagnostic == "FI_RELABEL_RECEIPT_EVENT_ACCOUNT_INVALID"
    candidate = rejected.failed_candidate.resolve((("section", "1"),))
    assert candidate is not None
    assert candidate.children[0].kind is IRNodeKind.HEADING
    assert _labels(candidate, IRNodeKind.SUBSECTION) == ["1", "b", "2", "3"]
    inserted = next(
        child
        for child in candidate.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "2"
    )
    assert inserted.text == "inserted"


def test_expired_later_op_does_not_hide_latest_non_expiring_payload() -> None:
    path = (("section", "1"), ("subsection", "2"))
    older = _history_op("older-permanent", path, expires="")
    newer = _history_op("newer-permanent", path, expires="")
    expiring = _history_op("later-expiring", path, expires="2020-01-01")
    plain = [older, newer, expiring]
    assert _latest_non_expiring_subsection_payload_for_path(plain, path) is newer.payload
    assert _latest_non_expiring_subsection_payload_for_path(plain, path) is not older.payload
    assert _latest_target_op_for_path(plain, path) is expiring

    captured = ReplayLegalOperationCaptureList()
    captured.append(older)
    assert _latest_non_expiring_subsection_payload_for_path(captured, path) is older.payload
    captured.append(newer)
    assert _latest_non_expiring_subsection_payload_for_path(captured, path) is newer.payload
    captured.append(expiring)
    assert _latest_non_expiring_subsection_payload_for_path(captured, path) is newer.payload
    assert _latest_target_op_for_path(captured, path) is expiring
    assert _latest_target_op_for_path(captured, path) is _reverse_selected_op(
        list(captured),
        path,
    )


def test_container_child_set_matches_direct_history_selection() -> None:
    chapter = (("chapter", "1"),)
    section_1 = chapter + (("section", "1"),)
    section_2 = chapter + (("section", "2"),)
    section_3 = chapter + (("section", "3"),)
    section_5 = chapter + (("section", "5"),)
    other = (("chapter", "9"), ("section", "1"))
    nested = section_1 + (("subsection", "1"),)
    part = (("part", "1"),)
    part_chapter = part + (("chapter", "2"),)

    def _container_op(
        op_id: str,
        path: tuple[tuple[str, str], ...],
        action: StructuralAction = StructuralAction.REPLACE,
        *,
        special: FacetKind | None = None,
    ) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=1,
            action=action,
            target=LegalAddress(path=path, special=special),
            source=OperationSource(statute_id="1/2000"),
        )

    ops = [
        _container_op("s1-old", section_1, StructuralAction.INSERT),
        _container_op("s2", section_2, StructuralAction.INSERT),
        _container_op("s1-new", section_1),
        _container_op("s2-repeal", section_2, StructuralAction.REPEAL),
        _container_op("s3-repeal", section_3, StructuralAction.REPEAL),
        _container_op("s1-heading", section_1, special=FacetKind.HEADING),
        _container_op("other", other, StructuralAction.INSERT),
        _container_op("nested", nested, StructuralAction.INSERT),
        _container_op("ch-old", part_chapter, StructuralAction.INSERT),
        _container_op("ch-new", part_chapter),
    ]
    base = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="heading"),
            IRNode(kind=IRNodeKind.SECTION, label="1", text="base-one"),
            IRNode(kind=IRNodeKind.SECTION, label="4", text="base-four"),
        ),
    )
    expected_sections = {
        "1": section_1,
        "2": section_2,
        "4": chapter + (("section", "4"),),
    }
    expected_chapters = {"2": part_chapter}

    def _section_set(history: list[LegalOperation]) -> set[tuple[str, tuple[tuple[str, str], ...]]]:
        found = _container_replace_prior_child_paths(
            container_path=chapter,
            base_container_payload=base,
            replay_history_ops=history,
            child_kind=IRNodeKind.SECTION,
        )
        return set(found.items())

    assert _section_set(ops) == set(expected_sections.items())
    chapters = _container_replace_prior_child_paths(
        container_path=part,
        base_container_payload=None,
        replay_history_ops=ops,
        child_kind=IRNodeKind.CHAPTER,
    )
    assert set(chapters.items()) == set(expected_chapters.items())

    captured = ReplayLegalOperationCaptureList()
    captured.extend(ops)
    assert _section_set(captured) == set(expected_sections.items())
    assert set(
        _container_replace_prior_child_paths(
            container_path=part,
            base_container_payload=None,
            replay_history_ops=captured,
            child_kind=IRNodeKind.CHAPTER,
        ).items()
    ) == set(expected_chapters.items())
    captured.append(_container_op("s5", section_5, StructuralAction.INSERT))
    assert _section_set(captured) == set(expected_sections.items()) | {("5", section_5)}
    captured.append(_container_op("s5-repeal", section_5, StructuralAction.REPEAL))
    assert _section_set(captured) == set(expected_sections.items()) | {("5", section_5)}


_SNAPSHOT_DATE = dt.date(2024, 6, 1)


def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _chapter(label: str, text: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.CHAPTER, label=label, text=text, children=children)


def _part(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.PART, label=label, children=children)


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=children)


def _drive_relabel_observed(
    state: ReplayState,
    rop: ResolvedOp,
) -> tuple[ReplayState, list[FailedOp], list[Any], list[Finding]]:
    intent = rop.intent
    assert isinstance(intent, Relabel)
    failed: list[FailedOp] = []
    events: list[Any] = []
    findings: list[Finding] = []
    new_state = _apply_intent_relabel(
        state,
        rop,
        rop.description(),
        intent,
        _ctx(state),
        get_replay_profile("official_consolidation"),
        "test",
        failed_ops_out=failed,
        mutation_events_out=events,
        findings_out=findings,
    )
    return new_state, failed, events, findings


def _drive_move(
    state: ReplayState,
    source: LegalAddress,
    destination_parent: LegalAddress,
) -> tuple[ReplayState, list[FailedOp], list[Any], list[Finding]]:
    # Relabel rejects a parent-only destination. Build a same-kind envelope,
    # then replace it with the Move the production branch consumes.
    leaf_kind = source.leaf_kind() or "subsection"
    leaf_label = source.leaf_label() or "1"
    rop = _renumber_rop(
        op_id="move_child",
        source=source,
        destination=LegalAddress(path=source.path[:-1] + ((leaf_kind, "dest-label"),)),
        target_unit_kind="section",
        target_norm=leaf_label,
        target_chapter=None,
        selector=fi_section_target(leaf_label),
    )
    rop.intent = Move(
        kind=IntentKind.MOVE,
        source=NodeTarget(source),
        destination_parent=destination_parent,
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.same_slot_replace(),
            coverage=CoverageMode.EXACT,
        ),
    )
    intent = rop.intent
    assert isinstance(intent, Move)
    failed: list[FailedOp] = []
    events: list[Any] = []
    findings: list[Finding] = []
    new_state = _apply_intent_move(
        state,
        rop,
        rop.description(),
        intent,
        _ctx(state),
        get_replay_profile("official_consolidation"),
        "test",
        failed_ops_out=failed,
        mutation_events_out=events,
        findings_out=findings,
    )
    return new_state, failed, events, findings


def _container_snapshot(
    state: ReplayState,
    *,
    unit_kind: str,
    target_norm: str,
    target_part: str | None,
) -> tuple[list[LegalOperation], list[Finding]]:
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id=f"replace_{unit_kind}_{target_norm}",
            op_type=OpType.REPLACE,
            target_section=target_norm,
            target_unit_kind=cast(Any, unit_kind),
            source_statute="12/2015",
            source_issue_date=_SNAPSHOT_DATE,
        ),
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind=cast(Any, unit_kind),
        target_norm=target_norm,
        target_chapter=None,
    )
    lo_ops: list[LegalOperation] = []
    findings: list[Finding] = []
    _emit_section_snapshot(
        state,
        cast(Any, unit_kind),
        target_norm,
        None,
        target_part,
        [rop],
        lo_ops,
        "12/2015",
        "Synthetic",
        _SNAPSHOT_DATE,
        _SNAPSHOT_DATE,
        findings_out=findings,
    )
    return lo_ops, findings


def test_section_relabel_duplicate_chapter_stays_in_declared_part() -> None:
    earliest = _section("3", "earliest")
    source = _section("7", "source")
    state = ReplayState(
        _body(
            _part("1", _chapter("1", "earliest-chapter", earliest)),
            _part(
                "2",
                _chapter("2", "source-chapter", source),
                _chapter("1", "dest-chapter"),
            ),
        )
    )
    rop = _renumber_rop(
        op_id="relabel_declared_part",
        source=LegalAddress(path=(("part", "2"), ("chapter", "2"), ("section", "7"))),
        destination=LegalAddress(
            path=(("part", "2"), ("chapter", "1"), ("section", "7a"))
        ),
        target_unit_kind="section",
        target_norm="7",
        target_chapter="2",
        selector=fi_section_target("7", chapter="2", part="2"),
    )
    new_state, failed, events, findings = _drive_relabel_observed(state, rop)

    assert failed == []
    assert findings == []
    assert events[-1].outcome == "applied"
    assert (resolved := new_state.resolve((("part", "1"), ("chapter", "1"), ("section", "3")))) is not None
    assert resolved.text == "earliest"
    assert new_state.resolve((("part", "2"), ("chapter", "2"), ("section", "7"))) is None
    landed = new_state.resolve((("part", "2"), ("chapter", "1"), ("section", "7a")))
    assert landed is not None
    assert landed.text == "source"


def test_section_relabel_missing_part_does_not_fall_through_to_first_chapter() -> None:
    state = ReplayState(
        _body(
            _part("1", _chapter("1", "earliest-chapter", _section("3", "earliest"))),
            _part("2", _chapter("2", "source-chapter", _section("7", "source"))),
        )
    )
    rop = _renumber_rop(
        op_id="relabel_missing_part",
        source=LegalAddress(path=(("part", "2"), ("chapter", "2"), ("section", "7"))),
        destination=LegalAddress(
            path=(("part", "9"), ("chapter", "1"), ("section", "7a"))
        ),
        target_unit_kind="section",
        target_norm="7",
        target_chapter="2",
        selector=fi_section_target("7", chapter="2", part="2"),
    )
    new_state, failed, events, findings = _drive_relabel_observed(state, rop)

    assert new_state.ir is state.ir
    assert (resolved := new_state.resolve((("part", "1"), ("chapter", "1"), ("section", "3")))) is not None
    assert resolved.text == "earliest"
    assert (resolved := new_state.resolve((("part", "2"), ("chapter", "2"), ("section", "7")))) is not None
    assert resolved.text == "source"
    assert [item.reason_code for item in failed] == ["destination_part_not_found"]
    assert [(event.outcome, event.reason_code) for event in events] == [
        ("failed", "destination_part_not_found")
    ]
    assert findings == []


def test_section_relabel_duplicate_chapter_without_part_is_ambiguous() -> None:
    state = ReplayState(
        _body(
            _chapter("2", "source-chapter", _section("7", "source")),
            _chapter("1", "earliest-chapter", _section("1", "earliest")),
            _part("2", _chapter("1", "other-chapter", _section("4", "other"))),
        )
    )
    rop = _renumber_rop(
        op_id="relabel_ambiguous_chapter",
        source=LegalAddress(path=(("chapter", "2"), ("section", "7"))),
        destination=LegalAddress(path=(("chapter", "1"), ("section", "7a"))),
        target_unit_kind="section",
        target_norm="7",
        target_chapter="2",
        selector=fi_section_target("7", chapter="2"),
    )
    new_state, failed, events, findings = _drive_relabel_observed(state, rop)

    assert new_state.ir is state.ir
    assert (resolved := new_state.resolve((("chapter", "1"), ("section", "1")))) is not None
    assert resolved.text == "earliest"
    assert (resolved := new_state.resolve((("part", "2"), ("chapter", "1"), ("section", "4")))) is not None
    assert resolved.text == "other"
    assert (resolved := new_state.resolve((("chapter", "2"), ("section", "7")))) is not None
    assert resolved.text == "source"
    assert [item.reason_code for item in failed] == ["destination_parent_ambiguous"]
    assert [(event.outcome, event.reason_code) for event in events] == [
        ("failed", "destination_parent_ambiguous")
    ]
    assert findings == []


def test_section_relabel_unique_chapter_still_moves() -> None:
    state = ReplayState(
        _body(
            _chapter("2", "source-chapter", _section("7", "source")),
            _chapter("1", "dest-chapter", _section("1", "keep")),
        )
    )
    rop = _renumber_rop(
        op_id="relabel_unique_chapter",
        source=LegalAddress(path=(("chapter", "2"), ("section", "7"))),
        destination=LegalAddress(path=(("chapter", "1"), ("section", "7a"))),
        target_unit_kind="section",
        target_norm="7",
        target_chapter="2",
        selector=fi_section_target("7", chapter="2"),
    )
    new_state, failed, _events, findings = _drive_relabel_observed(state, rop)

    assert failed == []
    assert findings == []
    assert (resolved := new_state.resolve((("chapter", "1"), ("section", "1")))) is not None
    assert resolved.text == "keep"
    assert new_state.resolve((("chapter", "2"), ("section", "7"))) is None
    landed = new_state.resolve((("chapter", "1"), ("section", "7a")))
    assert landed is not None
    assert landed.text == "source"


def test_move_binds_full_source_address_not_earliest_section() -> None:
    state = ReplayState(
        _body(
            _chapter(
                "1",
                "earliest",
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(_subsection("2", "earliest-child"),),
                ),
            ),
            _chapter(
                "2",
                "real",
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(_subsection("2", "real-child"),),
                ),
            ),
            _chapter("3", "dest"),
        )
    )
    new_state, failed, events, findings = _drive_move(
        state,
        LegalAddress(path=(("chapter", "2"), ("section", "1"), ("subsection", "2"))),
        LegalAddress(path=(("chapter", "3"),)),
    )

    assert failed == []
    assert findings == []
    assert events[-1].outcome == "applied"
    assert (
        resolved := new_state.resolve(
            (("chapter", "1"), ("section", "1"), ("subsection", "2"))
        )
    ) is not None
    assert resolved.text == "earliest-child"
    assert new_state.resolve(
        (("chapter", "2"), ("section", "1"), ("subsection", "2"))
    ) is None
    landed = new_state.resolve((("chapter", "3"), ("subsection", "2")))
    assert landed is not None
    assert landed.text == "real-child"


def test_move_ambiguous_subsection_does_not_take_earliest_section() -> None:
    state = ReplayState(
        _body(
            _chapter(
                "1",
                "earliest",
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(_subsection("2", "earliest-child"),),
                ),
            ),
            _chapter(
                "2",
                "real",
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(_subsection("2", "real-child"),),
                ),
            ),
            _chapter("3", "dest"),
        )
    )
    new_state, failed, events, findings = _drive_move(
        state,
        LegalAddress(path=(("section", "1"), ("subsection", "2"))),
        LegalAddress(path=(("chapter", "3"),)),
    )

    assert new_state.ir is state.ir
    assert (
        resolved := new_state.resolve(
            (("chapter", "1"), ("section", "1"), ("subsection", "2"))
        )
    ) is not None
    assert resolved.text == "earliest-child"
    assert (
        resolved_real := new_state.resolve(
            (("chapter", "2"), ("section", "1"), ("subsection", "2"))
        )
    ) is not None
    assert resolved_real.text == "real-child"
    assert new_state.resolve((("chapter", "3"), ("subsection", "2"))) is None
    assert [item.reason_code for item in failed] == ["source_address_ambiguous"]
    assert [(event.outcome, event.reason_code) for event in events] == [
        ("failed", "source_address_ambiguous")
    ]
    assert findings == []


def test_move_unique_subsection_still_moves() -> None:
    state = ReplayState(
        _body(
            _chapter(
                "1",
                "only",
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(_subsection("2", "only-child"),),
                ),
            ),
            _chapter("3", "dest"),
        )
    )
    new_state, failed, events, _findings = _drive_move(
        state,
        LegalAddress(path=(("section", "1"), ("subsection", "2"))),
        LegalAddress(path=(("chapter", "3"),)),
    )

    assert failed == []
    assert events[-1].outcome == "applied"
    assert new_state.resolve(
        (("chapter", "1"), ("section", "1"), ("subsection", "2"))
    ) is None
    landed = new_state.resolve((("chapter", "3"), ("subsection", "2")))
    assert landed is not None
    assert landed.text == "only-child"


def test_chapter_snapshot_uses_target_part_and_refuses_duplicates() -> None:
    state = ReplayState(
        _body(
            _part(
                "1",
                _chapter("1", "earliest", _section("1", "earliest-section")),
            ),
            _part(
                "2",
                _chapter("1", "wanted", _section("1", "wanted-section")),
            ),
        )
    )
    scoped, scoped_findings = _container_snapshot(
        state,
        unit_kind="chapter",
        target_norm="1",
        target_part="2",
    )
    assert scoped_findings == []
    assert (("part", "1"), ("chapter", "1")) not in [op.target.path for op in scoped]
    parent = next(op for op in scoped if op.target.path == (("part", "2"), ("chapter", "1")))
    assert parent.payload is not None
    assert parent.payload.text == "wanted"
    assert all(
        op.payload is None or op.payload.text != "earliest"
        for op in scoped
    )

    ambiguous, ambiguous_findings = _container_snapshot(
        state,
        unit_kind="chapter",
        target_norm="1",
        target_part=None,
    )
    assert ambiguous == []
    assert [item.detail["rule_id"] for item in ambiguous_findings] == [
        "container_snapshot_target_ambiguous"
    ]

    mismatched, mismatched_findings = _container_snapshot(
        state,
        unit_kind="chapter",
        target_norm="1",
        target_part="9",
    )
    assert mismatched == []
    assert [item.detail["rule_id"] for item in mismatched_findings] == [
        "container_snapshot_part_mismatch"
    ]


def test_part_snapshot_refuses_duplicate_labels() -> None:
    state = ReplayState(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="1",
                text="earliest-part",
                children=(_section("1", "earliest-section"),),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="1",
                text="other-part",
                children=(_section("2", "other-section"),),
            ),
        )
    )
    ambiguous, findings = _container_snapshot(
        state,
        unit_kind="part",
        target_norm="1",
        target_part="1",
    )
    assert ambiguous == []
    assert [item.detail["rule_id"] for item in findings] == [
        "container_snapshot_target_ambiguous"
    ]

    unique_state = ReplayState(
        _body(IRNode(kind=IRNodeKind.PART, label="1", text="only-part"))
    )
    unique, unique_findings = _container_snapshot(
        unique_state,
        unit_kind="part",
        target_norm="1",
        target_part="1",
    )
    assert unique_findings == []
    assert [op.target.path for op in unique] == [(("part", "1"),)]
    assert unique[0].payload is not None
    assert unique[0].payload.text == "only-part"
