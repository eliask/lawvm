"""Opt-in ReplayState bridge for the duplicate-aware indexed shadow."""

from __future__ import annotations

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import resolve
from lawvm.finland.statute import ReplayState


def _root() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(IRNode(kind=IRNodeKind.SECTION, label="2", text="old"),),
            ),
        ),
    )


def test_replay_state_indexed_snapshot_is_lazy_and_reused() -> None:
    state = ReplayState(ir=_root())
    assert state._indexed_snapshot is None
    first = state.indexed_snapshot
    assert state.indexed_snapshot is first

    address = LegalAddress(path=(("chapter", "1"), ("section", "2")))
    lookup = state.indexed_lookup(address)
    assert lookup.status == "unique"
    assert lookup.entry.node is resolve(state.ir, address.path)


def test_replay_state_new_ir_invalidates_indexed_snapshot() -> None:
    state = ReplayState(ir=_root())
    old_snapshot = state.indexed_snapshot
    changed = IRNode(
        kind=state.ir.kind,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(IRNode(kind=IRNodeKind.SECTION, label="2", text="new"),),
            ),
        ),
    )
    next_state = state.with_ir(changed)
    assert next_state._indexed_snapshot is None
    assert next_state.indexed_snapshot is not old_snapshot
    assert next_state.indexed_lookup(
        LegalAddress(path=(("chapter", "1"), ("section", "2")))
    ).entry.node.text == "new"


def test_replay_state_noop_root_preserves_indexed_snapshot() -> None:
    state = ReplayState(ir=_root())
    old_snapshot = state.indexed_snapshot
    next_state = state.with_ir(state.ir)

    assert next_state._indexed_snapshot is old_snapshot
    assert next_state.indexed_snapshot is old_snapshot
