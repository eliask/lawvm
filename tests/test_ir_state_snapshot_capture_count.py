"""IR state snapshots capture each tree once, and a replay fold each root once."""

from typing import cast

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.phase_result import PhaseResult
from lawvm.core.promotion_chain_carriers import state_snapshot as snapshot_mod
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    OwnedStateSnapshots,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.corpus_store import CorpusStore
from lawvm.substrate.canonical_json import JsonValue
from lawvm.finland.ops import ReplayProfile
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.replay_pipeline import (
    ReplayPlan,
    ReplaySignalBuffers,
    execute_replay_plan,
)
from lawvm.finland.statute import ReplayState, StatuteContext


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
        budget: snapshot_mod._CaptureBudget,
    ) -> dict[str, JsonValue]:
        if path == "root":
            captured.append(node.kind.value)
        return real(
            node,
            path=path,
            depth=depth,
            active_ids=active_ids,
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


def test_owned_snapshots_reuse_only_the_identical_root_object(
    tree_captures: list[str],
) -> None:
    snapshots = OwnedStateSnapshots()
    first = _section("a")
    equal_but_distinct = _section("a")
    changed = _section("b")

    a = snapshots.capture(first)
    assert snapshots.capture(first) is a
    assert len(tree_captures) == 1

    # Equal content in another object is a new capture with the same root.
    a_again = snapshots.capture(equal_but_distinct)
    assert a_again is not a
    assert a_again.snapshot_root == a.snapshot_root
    assert len(tree_captures) == 2

    b = snapshots.capture(changed)
    assert b.snapshot_root != a.snapshot_root
    # Only the last root is retained: returning to an earlier object recaptures
    # instead of serving a snapshot of the intervening tree.
    assert snapshots.capture(first).snapshot_root == a.snapshot_root
    assert len(tree_captures) == 4


def test_owned_snapshots_materialize_a_shared_dag() -> None:
    child = IRNode(kind=IRNodeKind.SECTION, label="1", text="Sama")
    dag = IRNode(kind=IRNodeKind.BODY, children=(child, child))
    tree = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="1", text="Sama"),
            IRNode(kind=IRNodeKind.SECTION, label="1", text="Sama"),
        ),
    )
    assert (
        OwnedStateSnapshots().capture(dag).snapshot_root
        == ImmutableIRStateSnapshot(exclusively_owned_root=tree).snapshot_root
    )


def test_owned_capture_does_not_allocate_an_intermediate_ir_tree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    child = IRNode(kind=IRNodeKind.SECTION, label="1", text="Sama")
    dag = IRNode(kind=IRNodeKind.BODY, children=(child, child))

    def forbid_ir_construction(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("capture must own bytes without cloning immutable IR")

    monkeypatch.setattr(IRNode, "__init__", forbid_ir_construction)
    snapshot = OwnedStateSnapshots().capture(dag)
    assert snapshot.node_count == 3
    assert snapshot.recompute_root() == snapshot.snapshot_root


def _record(statute_id: str) -> dict[str, str]:
    return {
        "statute_id": statute_id,
        "effective_date": "1991-01-01",
        "source_parent_id": "test/1",
        "edge_kind": "oracle_amendedBy",
    }


def test_replay_fold_captures_each_distinct_root_once(tree_captures: list[str]) -> None:
    """Three amendments, one of which changes the tree: two distinct roots.

    The parent population, pre-process state, every terminal's input and
    returned state, and the finalizer's four observations still each carry a
    snapshot; only repeated captures of the same root object are gone.
    """

    base = _section("alkuperäinen")
    changed = _section("muutettu")
    amendment_ids = ["1991/1", "1991/2", "1991/3"]
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=ReplayProfile(
            mode="legal_pit",
            synthesize_repeal_placeholders=False,
            replace_same_numbered_section_insert=False,
            replace_same_numbered_container_insert=False,
            normalize_replay_text=False,
        ),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=base,
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=base),
        amendment_records=[_record(statute_id) for statute_id in amendment_ids],
        amendment_ids=amendment_ids,
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    signals = ReplaySignalBuffers.empty()

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        if request.amendment_id == "1991/2":
            return PhaseResult(output=request.state.with_ir(changed))
        return PhaseResult(output=request.state)

    execute_replay_plan(
        plan,
        corpus=cast(CorpusStore, object()),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=lambda ir: [],
        signal_buffers=signals,
    )

    assert len(tree_captures) == 2
    base_root = ImmutableIRStateSnapshot(exclusively_owned_root=base).snapshot_root
    changed_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=changed
    ).snapshot_root
    population = signals.parent_source_population
    assert population is not None
    assert population.initial_state.snapshot_root == base_root
    assert signals.parent_pre_process_state is not None
    assert signals.parent_pre_process_state.snapshot_root == base_root
    terminals = signals.parent_source_terminals
    assert [terminal.source_work_id for terminal in terminals] == amendment_ids
    assert [terminal.input_state.snapshot_root for terminal in terminals] == [
        base_root,
        base_root,
        changed_root,
    ]
    assert [
        None if terminal.returned_state is None else terminal.returned_state.snapshot_root
        for terminal in terminals
    ] == [base_root, changed_root, changed_root]
    finalization = signals.parent_finalization_observation
    assert finalization is not None
    assert {
        finalization.before_state.snapshot_root,
        finalization.returned_state.snapshot_root,
        finalization.installed_state.snapshot_root,
        finalization.raw_parent_return.snapshot_root,
    } == {changed_root}
