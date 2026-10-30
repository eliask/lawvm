"""Interaction review 2026-10-30, Finland typed apply, issues 1–6.

Synthetic drivers for the owned apply waist. They are not corpus proof.
"""

from typing import Any, cast

import pytest

from lawvm.core.canonical_intent import (
    CoverageMode,
    ExecutionContract,
    IntentKind,
    NodeTarget,
    OccupancyPolicy,
    Relabel,
)
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    LandedWriteMissingFindingSinkError,
    apply_resolved_op_with_audit,
)
from lawvm.finland.apply_runtime_support import (
    ExactExpiredSubsectionSlotProof,
    _latest_target_op_for_path,
    _section_node_from_base_ir,
    _snapshot_child_evidence_hash,
)
from lawvm.finland.apply_typed_dispatch import (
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
    selector: dict[str, Any],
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
    assert new_state.resolve((("part", "2"), ("chapter", "9"))).text == "in-part"  # type: ignore[union-attr]
    assert new_state.resolve((("chapter", "1"),)).text == "at-root"  # type: ignore[union-attr]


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
    assert new_state.resolve((("part", "1"), ("chapter", "1"))).text == "first"  # type: ignore[union-attr]
    assert new_state.resolve((("part", "2"), ("chapter", "1"))).text == "second"  # type: ignore[union-attr]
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
    assert new_state.resolve((("chapter", "1"),)).text == "root"  # type: ignore[union-attr]
    assert new_state.resolve((("part", "2"), ("chapter", "1"))).text == "nested"  # type: ignore[union-attr]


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
    assert result.state.ir is landed
    assert result.landed_evidence is not None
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
        with pytest.raises(LandedWriteMissingFindingSinkError):
            apply_resolved_op_with_audit(
                request,
                ApplyResolvedOpSinks(mutation_events_out=[]),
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
