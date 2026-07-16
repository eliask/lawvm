"""Adversarial pins for the FI action/intent/claim reconciliation kernel (step 3.2b-ii, V2).

`reconcile_action_family(rop, closed_op)` is a PURE, fail-closed kernel (sol 3.2b-ii design
ruling, Option C — off the one-writer waist). It recomputes the expected
`(OpType, CanonicalIntent variant, target family)` tuple from the ACTUAL `ResolvedOp` + its
typed intent, maps it through the CLOSED `_RECONCILE_MAP` (unknown → block), and mirror-checks
the presented projection's `execution_action` + `routing_intent`. These pins cover sol's five
first-increment requirements: positive node REPLACE, RENUMBER→Relabel, facet INSERT→Replace at
the mapper level, negative mismatches, and unknown-tuple blocking.
"""

from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.canonical_intent import (
    ExecutionContract,
    FacetTarget,
    Insert,
    InsertOrder,
    IntentKind,
    Move,
    NodeTarget,
    OccupancyPolicy,
    Relabel,
    Replace,
    Repeal,
)
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.finland.execution_subject_reconcile import (
    ActionReconciliationError,
    ActionReconciliationRejectionCode,
    FiClaimActionFamily,
    reconcile_action_family,
)
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp


def _rop(*, op_type_seed: OpType, intent: object) -> ResolvedOp:
    """A minimal ResolvedOp whose resolved_action_type + intent the kernel reads.

    The reconciliation kernel only touches `rop.resolved_action_type` (= `_op_type_seed`) and
    `rop.intent`; the rest of the op is inert here (the adapter's read-set enforcement, tested
    separately, guards full projection admissibility).
    """

    op = AmendmentOp(
        op_id="op:fi:1",
        op_type=op_type_seed,
        target_unit_kind="section",
        source_statute="1234/2020",
    )
    rop = ResolvedOp(
        op=op,
        muutos_ir=None,
        cross_ir=None,
        amend_sub_ir=None,
        target_norm="1",
        target_unit_kind="section",
        op_id="op:fi:1",
    )
    rop._op_type_seed = op_type_seed
    rop.intent = cast("Any", intent)
    return rop


def _closed_op(*, action: str, kind: str, family: str, facet: str | None) -> dict[str, Any]:
    """A synthetic closed projection carrying only the mirror lanes the kernel checks."""

    return {
        "execution_action": {"action": action},
        "routing_intent": {
            "kind": kind,
            "target_family": family,
            "target_facet": facet,
        },
    }


def _addr(*steps: tuple[str, str]) -> LegalAddress:
    return LegalAddress(path=tuple(steps))


def _payload() -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label="1", text="x")


def _replace_node_intent() -> Replace:
    return Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(_addr(("section", "1"))),
        payload=cast("Any", _payload()),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )


def _relabel_intent() -> Relabel:
    return Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(_addr(("section", "1"))),
        destination=NodeTarget(_addr(("section", "2"))),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )


def _facet_replace_intent() -> Replace:
    return Replace(
        kind=IntentKind.REPLACE,
        target=FacetTarget(host=_addr(("section", "1")), facet=FacetKind.HEADING),
        payload=cast("Any", _payload()),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )


# --------------------------------------------------------------------------- positive tuples


def test_node_replace_maps_to_fi_replace():
    rop = _rop(op_type_seed=OpType.REPLACE, intent=_replace_node_intent())
    closed = _closed_op(action="REPLACE", kind="Replace", family="node", facet=None)
    assert reconcile_action_family(rop, closed) is FiClaimActionFamily.REPLACE


def test_renumber_maps_to_relabel_registered_semantic():
    # sol §V2: RENUMBER -> Relabel is a REGISTERED FI semantic, not a spelling match.
    rop = _rop(op_type_seed=OpType.RENUMBER, intent=_relabel_intent())
    closed = _closed_op(action="RENUMBER", kind="Relabel", family="node", facet=None)
    assert reconcile_action_family(rop, closed) is FiClaimActionFamily.RELABEL


def test_facet_insert_maps_to_replace_at_mapper_level():
    # sol §V2: the Insert CanonicalIntent cannot carry a FacetTarget, so facet INSERT is
    # lowered to Replace(FacetTarget). The MAPPER recognizes ('INSERT','Replace','facet');
    # a facet MEMBER stays unrepresentable under frozen execution-subject v1 (tested there).
    rop = _rop(op_type_seed=OpType.INSERT, intent=_facet_replace_intent())
    closed = _closed_op(action="INSERT", kind="Replace", family="facet", facet="heading")
    assert reconcile_action_family(rop, closed) is FiClaimActionFamily.REPLACE


def test_node_insert_maps_to_fi_insert():
    intent = Insert(
        kind=IntentKind.INSERT,
        target=NodeTarget(_addr(("section", "1"))),
        payload=cast("Any", _payload()),
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.fresh_insert(), insert_order=InsertOrder.SORTED_FAMILY
        ),
    )
    rop = _rop(op_type_seed=OpType.INSERT, intent=intent)
    closed = _closed_op(action="INSERT", kind="Insert", family="node", facet=None)
    assert reconcile_action_family(rop, closed) is FiClaimActionFamily.INSERT


def test_node_repeal_maps_to_fi_repeal():
    intent = Repeal(
        kind=IntentKind.REPEAL,
        target=NodeTarget(_addr(("section", "1"))),
        contract=ExecutionContract(occupancy=OccupancyPolicy.repeal_to_tombstone()),
    )
    rop = _rop(op_type_seed=OpType.REPEAL, intent=intent)
    closed = _closed_op(action="REPEAL", kind="Repeal", family="node", facet=None)
    assert reconcile_action_family(rop, closed) is FiClaimActionFamily.REPEAL


# --------------------------------------------------------------------------- fail-closed


def _expect(code: ActionReconciliationRejectionCode, rop: ResolvedOp, closed: dict[str, Any]):
    with pytest.raises(ActionReconciliationError) as exc:
        reconcile_action_family(rop, closed)
    assert exc.value.code is code


def test_unknown_tuple_blocks():
    # A REPEAL OpType paired with a Replace intent is not a registered FI tuple → block.
    rop = _rop(op_type_seed=OpType.REPEAL, intent=_replace_node_intent())
    closed = _closed_op(action="REPEAL", kind="Replace", family="node", facet=None)
    _expect(ActionReconciliationRejectionCode.ACTION_INTENT_TUPLE_UNKNOWN, rop, closed)


def test_move_intent_is_unrepresentable_v0_and_blocks():
    # FI v0 does not execute Move; ('*','Move','node') is absent from the closed map.
    intent = Move(
        kind=IntentKind.MOVE,
        source=NodeTarget(_addr(("section", "1"))),
        destination_parent=_addr(("chapter", "2")),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )
    rop = _rop(op_type_seed=OpType.RENUMBER, intent=intent)
    closed = _closed_op(action="RENUMBER", kind="Move", family="node", facet=None)
    _expect(ActionReconciliationRejectionCode.ACTION_INTENT_TUPLE_UNKNOWN, rop, closed)


def test_absent_intent_blocks():
    rop = _rop(op_type_seed=OpType.REPLACE, intent=_replace_node_intent())
    rop.intent = None
    closed = _closed_op(action="REPLACE", kind="Replace", family="node", facet=None)
    _expect(ActionReconciliationRejectionCode.INTENT_ABSENT, rop, closed)


def test_execution_action_mirror_mismatch_blocks():
    # The projection claims a different effective action than the op it describes.
    rop = _rop(op_type_seed=OpType.REPLACE, intent=_replace_node_intent())
    closed = _closed_op(action="INSERT", kind="Replace", family="node", facet=None)
    _expect(ActionReconciliationRejectionCode.EXECUTION_ACTION_MIRROR_MISMATCH, rop, closed)


def test_routing_kind_mirror_mismatch_blocks():
    rop = _rop(op_type_seed=OpType.REPLACE, intent=_replace_node_intent())
    closed = _closed_op(action="REPLACE", kind="Repeal", family="node", facet=None)
    _expect(ActionReconciliationRejectionCode.ROUTING_KIND_MIRROR_MISMATCH, rop, closed)


def test_routing_family_mirror_mismatch_blocks():
    rop = _rop(op_type_seed=OpType.REPLACE, intent=_replace_node_intent())
    closed = _closed_op(action="REPLACE", kind="Replace", family="facet", facet="heading")
    _expect(ActionReconciliationRejectionCode.ROUTING_FAMILY_MIRROR_MISMATCH, rop, closed)


def test_routing_facet_mirror_mismatch_blocks():
    # Node family must carry a null facet mirror; a populated facet contradicts the intent.
    rop = _rop(op_type_seed=OpType.REPLACE, intent=_replace_node_intent())
    closed = _closed_op(action="REPLACE", kind="Replace", family="node", facet="heading")
    _expect(ActionReconciliationRejectionCode.ROUTING_FACET_MIRROR_MISMATCH, rop, closed)


def test_presented_action_family_mismatch_blocks():
    rop = _rop(op_type_seed=OpType.REPLACE, intent=_replace_node_intent())
    closed = _closed_op(action="REPLACE", kind="Replace", family="node", facet=None)
    with pytest.raises(ActionReconciliationError) as exc:
        reconcile_action_family(rop, closed, presented_action_family="fi.insert")
    assert exc.value.code is ActionReconciliationRejectionCode.PRESENTED_CLAIM_FAMILY_MISMATCH


def test_presented_action_family_match_accepted():
    rop = _rop(op_type_seed=OpType.REPLACE, intent=_replace_node_intent())
    closed = _closed_op(action="REPLACE", kind="Replace", family="node", facet=None)
    assert (
        reconcile_action_family(rop, closed, presented_action_family="fi.replace")
        is FiClaimActionFamily.REPLACE
    )


def test_reconcile_matches_real_adapter_projection():
    # Lock-step with the real adapter: a projection built by extract_closed_executable_operation
    # reconciles without a synthetic closed_op. Proves the mirror lanes agree with production.
    from tests.test_fi_execution_subject_adapter import _replace_rop
    from lawvm.finland.execution_subject_adapter import extract_closed_executable_operation

    rop, _address, _payload_node = _replace_rop()
    closed = extract_closed_executable_operation(rop)
    assert reconcile_action_family(rop, cast("Any", closed)) is FiClaimActionFamily.REPLACE
