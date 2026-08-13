from __future__ import annotations

import dataclasses

import pytest

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.uk_legislation.replay_prepare import prepare_replay_uk_ops


def _op(
    op_id: str,
    action: StructuralAction,
    target: LegalAddress,
    *,
    sequence: int,
    payload: IRNode | None = None,
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=action,
        target=target,
        payload=payload,
        source=OperationSource(statute_id="ukpga/2020/1", effective="2020-01-01"),
    )


def test_replay_prepare_conserves_and_blocks_before_edge_cycle(monkeypatch) -> None:
    parent = LegalAddress(path=(("section", "1"),))
    child = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    insert = _op(
        "insert-parent",
        StructuralAction.INSERT,
        parent,
        sequence=2,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
    )
    edit = _op("edit-child", StructuralAction.REPLACE, child, sequence=1)
    adjudications = []
    # Drive the real preparation lane with a cycle witness.  The production
    # edge producers are intentionally patched only at this seam so this test
    # proves the guard is live without inventing a legal source construction.
    from lawvm.uk_legislation import replay_prepare as replay_prepare_module

    monkeypatch.setattr(
        replay_prepare_module,
        "_collect_renumber_before_insert_edges",
        lambda _ops: {
            "insert-parent": {"edit-child"},
            "edit-child": {"insert-parent"},
        },
    )

    result = prepare_replay_uk_ops(
        (insert, edit),
        adjudications_out=adjudications,
    )

    assert result.accepted_ops == ()
    assert {op.op_id for op in result.rejected_ops} == {"insert-parent", "edit-child"}
    assert len(result.rejected_adjudications) == 2
    assert all(
        adjudication.kind == "uk_replay_ordering_cycle_blocked"
        for adjudication in result.rejected_adjudications
    )
    assert len(adjudications) == 2


def test_replay_prepare_result_rejects_untyped_lanes_and_misaligned_receipts() -> None:
    op = _op(
        "accepted",
        StructuralAction.INSERT,
        LegalAddress(path=(("section", "1"),)),
        sequence=1,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
    )
    result = prepare_replay_uk_ops((op,))
    with pytest.raises(TypeError, match="accepted_ops must be a tuple"):
        dataclasses.replace(result, accepted_ops=[op])
    with pytest.raises(ValueError, match="accepted_input_indices must contain"):
        dataclasses.replace(result, accepted_input_indices=(True,))
    with pytest.raises(ValueError, match="rejected ops/adjudications must be aligned"):
        dataclasses.replace(result, rejected_ops=(op,), rejected_adjudications=())
