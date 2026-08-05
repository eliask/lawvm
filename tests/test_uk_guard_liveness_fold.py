from __future__ import annotations

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.replay_executor import replay_uk_ops


def _statute() -> IRStatute:
    return IRStatute(
        statute_id="uk_guard/1",
        title="",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", children=()),),
        ),
        supplements=(),
    )


def test_guard_liveness_receipt_is_on_the_conserved_replay_fold(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_GUARD_LIVENESS", "1")
    adjudications: list[CompileAdjudication] = []

    replay_uk_ops(_statute(), [], allow_oracle_alignment=False, adjudications_out=adjudications)

    receipts = [
        row
        for row in adjudications
        if row.kind == "uk_replay_guard_liveness_executed"
    ]
    assert len(receipts) == 1
    assert receipts[0].detail["owner_phase"] == "replay_invariants"
    assert receipts[0].detail["guard_lane"] == "uk_conserved_replay_fold_exit"
    assert receipts[0].detail["probe_count"] == 12
