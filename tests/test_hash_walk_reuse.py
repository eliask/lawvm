"""Build-scope structural hashes stay byte-identical, and frontier memo does not move the winner."""

from lawvm.core.indexed_tree_snapshot import IndexedTreeSnapshot
from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.ir_helpers import irnode_content_hash, structural_subtree_hash
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_selection import select_active_version_ex


def _chain(depth: int) -> IRNode:
    node = IRNode(kind=IRNodeKind.SECTION, label=str(depth), text=f"leaf {depth}")
    for index in range(depth - 1, -1, -1):
        node = IRNode(
            kind=IRNodeKind.CHAPTER,
            label=str(index),
            text=f"chapter {index}",
            children=(node,),
        )
    return node


def _uncached_hashes(root: IRNode) -> dict[int, str]:
    hashes: dict[int, str] = {}
    pending = [root]
    while pending:
        node = pending.pop()
        hashes[id(node)] = structural_subtree_hash(node)
        pending.extend(node.children)
    return hashes


def test_snapshot_build_matches_uncached_structural_hash() -> None:
    root = _chain(12)
    uncached = _uncached_hashes(root)
    snapshot = IndexedTreeSnapshot.build(root)

    assert snapshot.root_hash == uncached[id(root)]
    assert len(snapshot.entries) == len(uncached)
    for entry in snapshot.entries:
        assert snapshot.subtree_hashes[entry.address] == uncached[id(entry.node)]


def test_repeated_frontier_keeps_the_selected_candidate() -> None:
    address = LegalAddress(path=(("section", "1"),))
    shared_content = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="Shared provision text.",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Nested duty."),),
    )
    shared_source = OperationSource(
        statute_id="2023/10",
        raw_text="The same amendment language applies to both rows.",
    )
    first = ProvisionVersion(
        effective="2024-01-01",
        enacted="2023-12-01",
        content=shared_content,
        source=shared_source,
        operation_sequence=1,
    )
    repeat = ProvisionVersion(
        effective="2024-01-01",
        enacted="2023-12-01",
        content=shared_content,
        source=shared_source,
        operation_sequence=1,
    )
    timeline = ProvisionTimeline(address=address, versions=(first, repeat))
    selected = []
    for _ in range(2):
        result = select_active_version_ex(timeline, "2024-06-01")
        assert result.selection_status == "selected"
        assert result.version is first
        selected.append(result.version)
    assert selected[0] is selected[1]

    later_text = ProvisionVersion(
        effective="2024-01-01",
        enacted="2023-12-01",
        content=shared_content,
        source=OperationSource(statute_id="2023/10", raw_text="zzz witness"),
        operation_sequence=1,
    )
    earlier_text = ProvisionVersion(
        effective="2024-01-01",
        enacted="2023-12-01",
        content=shared_content,
        source=OperationSource(statute_id="2023/10", raw_text="aaa witness"),
        operation_sequence=1,
    )
    absent = ProvisionVersion(
        effective="2024-01-01",
        enacted="2023-12-01",
        content=None,
        source=shared_source,
        operation_sequence=1,
    )
    live = ProvisionVersion(
        effective="2024-01-01",
        enacted="2023-12-01",
        content=shared_content,
        source=OperationSource(statute_id="2023/11", raw_text="other act"),
        operation_sequence=1,
    )
    source_order = []
    absent_order = []
    for _ in range(2):
        distinct_sources = select_active_version_ex(
            ProvisionTimeline(address=address, versions=(later_text, earlier_text)),
            "2024-06-01",
        )
        assert distinct_sources.selection_status == "ambiguous_equal_rank"
        assert distinct_sources.version is None
        source_states = distinct_sources.precedence_conflicts[0].candidate_states
        seen_texts = []
        for state in source_states:
            assert state.source is not None
            seen_texts.append(state.source.raw_text)
        source_order.append(tuple(seen_texts))
        assert source_order[-1] == ("aaa witness", "zzz witness")

        absent_live = select_active_version_ex(
            ProvisionTimeline(address=address, versions=(live, absent)),
            "2024-06-01",
        )
        assert absent_live.selection_status == "ambiguous_equal_rank"
        assert absent_live.version is None
        absent_states = absent_live.precedence_conflicts[0].candidate_states
        absent_order.append(tuple(state.content_hash for state in absent_states))
        assert absent_order[-1] == ("<absent>", irnode_content_hash(shared_content))
    assert source_order[0] == source_order[1]
    assert absent_order[0] == absent_order[1]
