"""IR state snapshots capture each tree once."""

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers import state_snapshot as snapshot_mod
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.canonical_json import JsonValue


@pytest.fixture
def tree_captures(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record the root path of every complete tree capture."""

    captured: list[str] = []
    real = snapshot_mod._capture_node

    def counting(
        node: IRNode,
        *,
        path: str,
        depth: int,
        active_ids: set[int],
        seen_ids: set[int],
        budget: snapshot_mod._CaptureBudget,
    ) -> dict[str, JsonValue]:
        if path == "root":
            captured.append(node.kind.value)
        return real(
            node,
            path=path,
            depth=depth,
            active_ids=active_ids,
            seen_ids=seen_ids,
            budget=budget,
        )

    monkeypatch.setattr(snapshot_mod, "_capture_node", counting)
    return captured


def _section(text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text=text),),
    )


def test_snapshot_construction_captures_the_tree_once(tree_captures: list[str]) -> None:
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=_section("a"))
    assert tree_captures == ["body"]
    # Rereading an untouched carrier does not capture again.
    assert snapshot.recompute_root() == snapshot.snapshot_root
    assert tree_captures == ["body"]
