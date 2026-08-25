"""Production guard for UK invariant diagnostics' forest-root ownership."""

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.uk_legislation.uk_amendment_replay import replay_uk_ops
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
    detail = violations[0].detail
    assert detail["target"] == "@supplements schedule:1/paragraph:1"
    assert detail["violation"] == "schedule:1:schedule: duplicate paragraph:2 (2 times)"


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


def test_explicit_replay_roots_bind_duplicate_paths_to_their_compartment() -> None:
    """Global EID collisions must not override an explicit body/schedule root."""

    def section(text: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text=text,
            attrs={"eId": "shared-section-1"},
        )

    statute = IRStatute(
        statute_id="ukpga/2026/5",
        title="Test Act",
        body=IRNode(kind=IRNodeKind.BODY, children=(section("body old"),)),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(section("schedule old"),),
            ),
        ),
    )
    ops = [
        LegalOperation(
            op_id="uk_test_explicit_body_root",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),), root="body"),
            payload=section("body new"),
            source=OperationSource(statute_id="ukpga/2026/6"),
        ),
        LegalOperation(
            op_id="uk_test_explicit_schedule_root",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("schedule", "1"), ("section", "1")),
                root="supplements",
            ),
            payload=section("schedule new"),
            source=OperationSource(statute_id="ukpga/2026/7"),
        ),
    ]

    result = replay_uk_ops(statute, ops)

    assert result.body.children[0].text == "body new"
    assert result.supplements[0].children[0].text == "schedule new"


def test_unknown_explicit_root_is_rejected_before_any_forest_lookup() -> None:
    """An unknown root cannot fall through to the body or supplements index."""

    statute = IRStatute(
        statute_id="ukpga/2026/8",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="body old"),),
        ),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="schedule old"),),
            ),
        ),
    )
    adjudications = []
    result = replay_uk_ops(
        statute,
        (
            LegalOperation(
                op_id="uk_test_unknown_root",
                sequence=1,
                action=StructuralAction.REPLACE,
                target=LegalAddress(
                    path=(("section", "1"),),
                    root="annex",
                ),
                payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="must not land"),
                source=OperationSource(statute_id="ukpga/2026/9"),
            ),
        ),
        adjudications_out=adjudications,
    )

    assert result.body.children[0].text == "body old"
    assert result.supplements[0].children[0].text == "schedule old"
    assert [item.kind for item in adjudications] == [
        "uk_replay_malformed_target_address"
    ]
