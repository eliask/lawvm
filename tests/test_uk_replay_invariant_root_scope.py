"""Production guard for UK invariant diagnostics' forest-root ownership."""

from __future__ import annotations

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.uk_legislation.replay_executor import UKReplayExecutor


def test_schedule_invariant_scope_ignores_colliding_body_eid() -> None:
    """A body EID collision must not steal a rooted schedule invariant scope."""

    colliding_parent_eid = "schedule-1-paragraph-1"
    statute = IRStatute(
        statute_id="ukpga/2026/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SCHEDULE,
                    label="1",
                    attrs={"eId": "schedule-1"},
                ),
            ),
        ),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                attrs={"eId": "schedule-1"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        attrs={"eId": colliding_parent_eid},
                    ),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="2"),
                ),
            ),
        ),
    )
    adjudications = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_rooted_invariant_scope",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(
                    ("schedule", "1"),
                    ("paragraph", "1"),
                ),
                root="supplements",
            ),
            payload=IRNode(kind=IRNodeKind.PARAGRAPH, label="2"),
            source=OperationSource(statute_id="ukpga/2026/2", title="Amending Act"),
        )
    )

    assert [child.label for child in executor.statute.supplements[0].children] == ["2", "2"]
    violations = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "uk_replay_tree_invariant_violation"
    ]
    assert len(violations) == 1
    assert "duplicate paragraph:2" in str(violations[0].detail["violation"])
    assert "schedule:1" in str(violations[0].detail)


def test_body_top_scope_ignores_colliding_supplement_eid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The body top-scope fallback must not adopt a supplement EID."""

    statute = IRStatute(
        statute_id="ukpga/2026/3",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                attrs={"eId": "part-1"},
            ),
        ),
    )
    executor = UKReplayExecutor(statute, adjudications_out=[])
    scanned_roots: list[tuple[str, str | None]] = []

    import lawvm.uk_legislation.replay_invariant_diagnostics as invariant_mod

    def collect_scanned_root(root: IRNode, **_kwargs: object) -> list[object]:
        scanned_roots.append((root.kind.value, root.label))
        return []

    monkeypatch.setattr(
        invariant_mod,
        "_collect_duplicate_order_invariant_records",
        collect_scanned_root,
    )

    executor.apply_op(
        LegalOperation(
            op_id="uk_test_body_top_scope",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(
                path=(("part", "1"), ("section", "1")),
            ),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
            source=OperationSource(statute_id="ukpga/2026/4", title="Amending Act"),
        )
    )

    assert scanned_roots == [("body", None)]
