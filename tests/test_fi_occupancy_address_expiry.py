"""R6 occupancy identity: root, ordinal, chapter, and observed expiry.

The live strict gate is ``_gate_occupancy_transition_at_op``. A wrong slot
or an expiry that is not the checked empty non-expiry must block as
``APPLY.OCCUPANCY_TRANSITION_BLOCKED``. It must not become a named temporal
exception by matching path text alone or by blanking the observed expiry.
"""

from typing import Any

import pytest

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.apply_policy import (
    FiOccupancyPolicyEvaluationDisposition,
    evaluate_fi_occupancy_policy,
)
from lawvm.finland.apply_resolved_op import (
    FI_OCCUPANCY_NAMED_EXCEPTION_RECEIPT_CODE,
    OCCUPANCY_TRANSITION_BLOCKED_FINDING_CODE,
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    _gate_occupancy_transition_at_op,
    apply_resolved_op_with_audit,
)
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.finland.statute import ReplayState, StatuteContext

_BLOCKED = OCCUPANCY_TRANSITION_BLOCKED_FINDING_CODE
_RECEIPT = FI_OCCUPANCY_NAMED_EXCEPTION_RECEIPT_CODE

_SLOT = LegalAddress(path=(("chapter", "8"), ("section", "78c")))
_INCOMING_EFFECTIVE = "2023-01-01"
_INCOMING_EXPIRES = "2023-07-01"
_OPEN_OCCUPANT_EFFECTIVE = "2023-07-01"


def _source(
    statute_id: str,
    effective: str,
    expires: str = "",
) -> OperationSource:
    return OperationSource(
        statute_id=statute_id,
        effective=effective,
        expires=expires,
    )


def _insert_rop(
    address: LegalAddress,
    *,
    effective: str = _INCOMING_EFFECTIVE,
    expires: str = _INCOMING_EXPIRES,
    statute_id: str = "2022/1282",
) -> ResolvedOp:
    section = next(
        label for kind, label in reversed(address.path) if kind == "section"
    )
    chapter = next(
        (label for kind, label in address.path if kind == "chapter"),
        None,
    )
    op = AmendmentOp(
        op_id="incoming-insert",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section=section,
        target_chapter=chapter,
        source_statute=statute_id,
    )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=IRNode(kind=IRNodeKind.SECTION, label=section, text="incoming"),
        cross_ir=None,
        target_unit_kind="section",
        target_norm=section,
        target_chapter=chapter,
        op_source=_source(statute_id, effective, expires),
        target_address=address,
    )


def _row(
    address: LegalAddress,
    *,
    effective: str,
    expires: str = "",
    statute_id: str = "2022/1281",
    op_id: str = "occupant",
    sequence: int = 0,
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=StructuralAction.INSERT,
        target=address,
        source=_source(statute_id, effective, expires),
    )


def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _chapter(label: str, text: str, section_label: str = "78c") -> IRNode:
    return IRNode(
        kind=IRNodeKind.CHAPTER,
        label=label,
        children=(_section(section_label, text),),
    )


def _occupied_body() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            _chapter("8", "live chapter 8"),
            _chapter("5", "kept chapter 5"),
        ),
    )


def _texts(node: IRNode) -> tuple[str, ...]:
    found = [node.text] if node.text else []
    for child in node.children:
        found.extend(_texts(child))
    return tuple(found)


def _gate(
    rop: ResolvedOp,
    history: list[LegalOperation],
    body: IRNode | None = None,
) -> tuple[ReplayState, list[Any]]:
    state = ReplayState(ir=body if body is not None else _occupied_body())
    findings: list[Any] = []
    _gate_occupancy_transition_at_op(
        state,
        rop=rop,
        is_strict=True,
        source_statute=rop.resolved_source_statute,
        findings_out=findings,
        replay_history_ops=tuple(history),
    )
    return state, findings


def _assert_blocked(findings: list[Any]) -> None:
    blocked = [finding for finding in findings if finding.kind == _BLOCKED]
    assert len(blocked) == 1
    assert blocked[0].blocking is True
    assert blocked[0].detail["action"] == "insert"
    assert blocked[0].detail["current_occupancy"] == "substantive"
    assert not [finding for finding in findings if finding.kind == _RECEIPT]


def _assert_receipt(
    findings: list[Any],
    *,
    kind: str,
    occupant_expires: str,
    rule_id: str,
    incoming_effective: str = _INCOMING_EFFECTIVE,
) -> None:
    receipts = [finding for finding in findings if finding.kind == _RECEIPT]
    assert len(receipts) == 1
    detail = receipts[0].detail
    assert detail["temporal_exception_kind"] == kind
    assert detail["occupant_expires"] == occupant_expires
    assert detail["rule_id"] == rule_id
    assert detail["incoming_effective"] == incoming_effective
    assert not [finding for finding in findings if finding.kind == _BLOCKED]


def test_live_gate_refuses_wrong_root_ordinal_and_chapter_without_deleting() -> None:
    """A same-label row in another root, ordinal, or chapter is not the slot."""

    body = _occupied_body()
    before = _texts(body)
    open_dates = {
        "effective": _OPEN_OCCUPANT_EFFECTIVE,
        "expires": "",
    }
    cases = [
        LegalAddress(path=_SLOT.path, root="supplements"),
        LegalAddress(path=_SLOT.path, ordinals=((1, 2),)),
        LegalAddress(path=(("chapter", "5"), ("section", "78c"))),
    ]
    for address in cases:
        state, findings = _gate(
            _insert_rop(address),
            [_row(_SLOT, **open_dates)],
            body,
        )
        _assert_blocked(findings)
        assert _texts(state.ir) == before
        assert "kept chapter 5" in before
        assert "live chapter 8" in before


def test_live_gate_refuses_later_foreign_row_that_path_text_would_accept() -> None:
    """The latest foreign path twin must not erase the exact slot's expiry."""

    exact = LegalAddress(path=_SLOT.path, ordinals=((1, 2),))
    foreign = LegalAddress(path=_SLOT.path, ordinals=((1, 1),))
    history = [
        _row(
            exact,
            effective="2024-01-01",
            expires="2025-01-01",
            op_id="exact-finite",
            sequence=0,
        ),
        _row(
            foreign,
            effective=_OPEN_OCCUPANT_EFFECTIVE,
            expires="",
            op_id="later-foreign",
            sequence=1,
        ),
    ]
    _state, findings = _gate(_insert_rop(exact), history)
    _assert_blocked(findings)

    evaluation = evaluate_fi_occupancy_policy(
        ReplayState(ir=_occupied_body()),
        _insert_rop(exact),
        _insert_rop(exact).intent,
        exact.path,
        replay_history_ops=tuple(history),
        require_exception_closure=True,
    )
    assert evaluation.disposition is FiOccupancyPolicyEvaluationDisposition.CHECKABLE
    assert evaluation.occupant_expires == ""
    assert evaluation.temporal_exception_kind is None


def test_live_gate_refuses_finite_and_unknown_expiry_instead_of_blanking() -> None:
    """Finite and unknown occupant expiry are not checked non-expiry."""

    incoming = _insert_rop(_SLOT)
    finite_forward = _row(
        _SLOT,
        effective="2024-01-01",
        expires="2024-06-01",
    )
    finite_overlay = _row(
        _SLOT,
        effective=_INCOMING_EFFECTIVE,
        expires="2024-01-01",
    )
    unknown_forward = _row(
        _SLOT,
        effective=_OPEN_OCCUPANT_EFFECTIVE,
        expires="unknown",
    )
    unknown_overlay = _row(
        _SLOT,
        effective=_INCOMING_EFFECTIVE,
        expires="2023-7-1",
    )
    for history in (
        [finite_forward],
        [finite_overlay],
        [unknown_forward],
        [unknown_overlay],
    ):
        _state, findings = _gate(incoming, history)
        _assert_blocked(findings)
        evaluation = evaluate_fi_occupancy_policy(
            ReplayState(ir=_occupied_body()),
            incoming,
            incoming.intent,
            _SLOT.path,
            replay_history_ops=tuple(history),
            require_exception_closure=True,
        )
        assert (
            evaluation.disposition
            is FiOccupancyPolicyEvaluationDisposition.CHECKABLE
        )
        assert evaluation.temporal_exception_kind is None
        assert evaluation.occupant_expires == ""


def test_live_gate_does_not_skip_a_later_exact_row_to_force_a_match() -> None:
    """A later exact installer with no effective date ends the scan."""

    history = [
        _row(_SLOT, effective=_OPEN_OCCUPANT_EFFECTIVE, op_id="earlier", sequence=0),
        _row(_SLOT, effective="", op_id="later-exact", sequence=1),
    ]
    _state, findings = _gate(_insert_rop(_SLOT), history)
    _assert_blocked(findings)


def test_live_gate_keeps_adjacent_gap_overlay_and_serial_controls() -> None:
    """Supported windows stay distinct and keep the observed occupant expiry."""

    adjacent, adjacent_findings = _gate(
        _insert_rop(_SLOT),
        [_row(_SLOT, effective=_OPEN_OCCUPANT_EFFECTIVE)],
    )
    gap, gap_findings = _gate(
        _insert_rop(_SLOT),
        [_row(_SLOT, effective="2024-01-01")],
    )
    spelled, spelled_findings = _gate(
        _insert_rop(_SLOT),
        [
            _row(
                LegalAddress(path=(("chapter", "8"), ("section", "78 c"))),
                effective="2024-01-01",
            )
        ],
    )
    rooted = LegalAddress(path=_SLOT.path, root="supplements", ordinals=((1, 2),))
    same_identity, same_identity_findings = _gate(
        _insert_rop(rooted),
        [_row(rooted, effective="2024-01-01")],
    )
    overlay, overlay_findings = _gate(
        _insert_rop(_SLOT, effective="2023-01-01", expires="2024-01-01"),
        [_row(_SLOT, effective="2023-01-01")],
    )
    serial, serial_findings = _gate(
        _insert_rop(_SLOT, effective="2023-07-01", expires="2024-01-01"),
        [_row(_SLOT, effective="2023-01-01", expires="2023-07-01")],
    )
    for state in (adjacent, gap, spelled, same_identity, overlay, serial):
        assert _texts(state.ir) == _texts(_occupied_body())

    _assert_receipt(
        adjacent_findings,
        kind="forward_twin",
        occupant_expires="",
        rule_id="temporally_disjoint_twin_insert",
    )
    assert adjacent_findings[0].detail["occupant_effective"] == _OPEN_OCCUPANT_EFFECTIVE
    _assert_receipt(
        gap_findings,
        kind="forward_twin",
        occupant_expires="",
        rule_id="temporally_disjoint_twin_insert",
    )
    assert gap_findings[0].detail["occupant_effective"] == "2024-01-01"
    _assert_receipt(
        spelled_findings,
        kind="forward_twin",
        occupant_expires="",
        rule_id="temporally_disjoint_twin_insert",
    )
    _assert_receipt(
        same_identity_findings,
        kind="forward_twin",
        occupant_expires="",
        rule_id="temporally_disjoint_twin_insert",
    )
    _assert_receipt(
        overlay_findings,
        kind="bounded_overlay",
        occupant_expires="",
        rule_id="temporally_bounded_overlay_insert",
    )
    assert overlay_findings[0].detail["incoming_effective"] == "2023-01-01"
    assert overlay_findings[0].detail["occupant_effective"] == "2023-01-01"
    _assert_receipt(
        serial_findings,
        kind="serial_reenactment",
        occupant_expires="2023-07-01",
        rule_id="temporally_disjoint_twin_insert",
        incoming_effective="2023-07-01",
    )
    assert serial_findings[0].detail["incoming_effective"] == "2023-07-01"


def test_later_foreign_row_does_not_hide_an_exact_open_ended_forward_proof() -> None:
    """An unrelated later row is skipped; the exact open-ended installer remains."""

    foreign = LegalAddress(path=(("chapter", "5"), ("section", "78c")))
    history = [
        _row(_SLOT, effective=_OPEN_OCCUPANT_EFFECTIVE, op_id="exact", sequence=0),
        _row(
            foreign,
            effective="2020-01-01",
            expires="2020-06-01",
            op_id="later-other-chapter",
            sequence=1,
        ),
    ]
    state, findings = _gate(_insert_rop(_SLOT), history)
    assert "kept chapter 5" in _texts(state.ir)
    _assert_receipt(
        findings,
        kind="forward_twin",
        occupant_expires="",
        rule_id="temporally_disjoint_twin_insert",
    )


def test_production_apply_refuses_finite_expiry_and_keeps_adjacent_forward() -> None:
    """The strict apply entry observes the same refusal and the adjacent control."""

    from lawvm.core.compile_result import StrictProfile

    def drive(
        rop: ResolvedOp,
        history: list[LegalOperation],
    ) -> list[Any]:
        state = ReplayState(ir=_occupied_body())
        landed = IRNode(
            kind=IRNodeKind.BODY,
            children=(
                _chapter("8", "landed chapter 8"),
                _chapter("5", "kept chapter 5"),
            ),
        )

        def fake_apply(current: ReplayState, *_args: Any, **_kwargs: Any) -> ReplayState:
            return current.with_ir(landed)

        findings: list[Any] = []
        sinks = ApplyResolvedOpSinks(
            findings_out=findings,
            mutation_events_out=[],
            lo_ops_out=list(history),
        )
        request = ApplyResolvedOpRequest(
            state=state,
            ctx=StatuteContext(
                id="100/2010",
                title="Synthetic",
                base_ir=state.ir,
                base_xml_bytes=b"<akn/>",
            ),
            rop=rop,
            amendment_id="2022/1282",
            replay_mode="official_consolidation",
            strict_profile=StrictProfile(name="r6_occupancy_address_expiry"),
            replay_history_ops=tuple(history),
        )
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                "lawvm.finland.apply_resolved_op._apply_op_with_attempt_recorder",
                fake_apply,
            )
            apply_resolved_op_with_audit(request, sinks)
        return findings

    refused = drive(
        _insert_rop(_SLOT),
        [_row(_SLOT, effective="2024-01-01", expires="2024-06-01")],
    )
    _assert_blocked(refused)

    accepted = drive(
        _insert_rop(_SLOT),
        [_row(_SLOT, effective=_OPEN_OCCUPANT_EFFECTIVE)],
    )
    _assert_receipt(
        accepted,
        kind="forward_twin",
        occupant_expires="",
        rule_id="temporally_disjoint_twin_insert",
    )
