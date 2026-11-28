"""Parity and ambiguity witnesses for the indexed IR snapshot shadow."""

from dataclasses import replace
from collections.abc import Mapping
from types import MappingProxyType
from typing import TypeVar

import pytest

from lawvm.core.indexed_tree_snapshot import IndexedTreeSnapshot, SiblingFacts, SnapshotEntry
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import resolve

_K = TypeVar("_K")
_V = TypeVar("_V")

def _tree_with_duplicates() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="2", text="first"),
                    IRNode(kind=IRNodeKind.SECTION, label="2", text="second"),
                ),
            ),
            IRNode(kind=IRNodeKind.SECTION, label="9", text="outside"),
        ),
    )


def test_snapshot_is_deterministic_and_preserves_duplicate_candidates() -> None:
    root = _tree_with_duplicates()
    first = IndexedTreeSnapshot.build(root)
    second = IndexedTreeSnapshot.build(root)

    assert first.root_hash == second.root_hash
    assert tuple(entry.address for entry in first.entries) == tuple(
        entry.address for entry in second.entries
    )

    path = LegalAddress(
        path=(("chapter", "1"), ("section", "2")),
    )
    lookup = first.lookup(path)
    assert lookup.status == "ambiguous"
    assert [entry.node.text for entry in lookup.candidates] == ["first", "second"]
    parent = lookup.candidates[0].parent
    assert parent is not None
    assert first.sibling_facts[parent].duplicate_keys == (
        ("section", "2"),
    )


def test_snapshot_ordinal_resolves_only_the_requested_duplicate() -> None:
    snapshot = IndexedTreeSnapshot.build(_tree_with_duplicates())
    second = LegalAddress(
        path=(("chapter", "1"), ("section", "2")),
        ordinals=((1, 2),),
    )

    lookup = snapshot.lookup(second)
    assert lookup.status == "unique"
    assert lookup.entry().node.text == "second"
    assert snapshot.hash_at(second) == snapshot.subtree_hashes[lookup.entry().address]


def test_explicit_ordinal_one_on_unique_child_is_that_child() -> None:
    first = IRNode(kind=IRNodeKind.SECTION, label="1", text="first")
    root = IRNode(kind=IRNodeKind.HCONTAINER, children=(first,))
    snapshot = IndexedTreeSnapshot.build(root)
    explicit_first = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 1),),
    )

    lookup = snapshot.lookup(explicit_first)
    assert lookup.status == "unique"
    assert lookup.entry().node.text == "first"
    assert snapshot.lookup(
        LegalAddress(path=(("section", "1"),), ordinals=((0, 2),))
    ).status == "missing"
    # The stored chapter address omits ordinal 1.  The query still names it.
    nested = IndexedTreeSnapshot.build(_tree_with_duplicates())
    qualified = LegalAddress(
        path=(("chapter", "1"), ("section", "2")),
        ordinals=((0, 1), (1, 2)),
    )
    nested_lookup = nested.lookup(qualified)
    assert nested_lookup.status == "unique"
    assert nested_lookup.entry().node.text == "second"


def test_unordinaled_duplicate_labels_stay_ambiguous() -> None:
    first = IRNode(kind=IRNodeKind.SECTION, label="1", text="first")
    second = IRNode(kind=IRNodeKind.SECTION, label="1", text="second")
    root = IRNode(kind=IRNodeKind.HCONTAINER, children=(first, second))
    snapshot = IndexedTreeSnapshot.build(root)
    plain = LegalAddress(path=(("section", "1"),))

    lookup = snapshot.lookup(plain)
    assert lookup.status == "ambiguous"
    assert [entry.node.text for entry in lookup.candidates] == ["first", "second"]
    second_lookup = snapshot.lookup(
        LegalAddress(path=(("section", "1"),), ordinals=((0, 2),))
    )
    assert second_lookup.status == "unique"
    assert second_lookup.entry().node.text == "second"


def test_snapshot_missing_lookup_is_typed_and_does_not_broaden() -> None:
    snapshot = IndexedTreeSnapshot.build(_tree_with_duplicates())
    missing = LegalAddress(path=(("chapter", "99"), ("section", "2")))

    lookup = snapshot.lookup(missing)
    assert lookup.status == "missing"
    assert lookup.candidates == ()


def test_snapshot_kind_label_index_preserves_order_and_parent_scope() -> None:
    snapshot = IndexedTreeSnapshot.build(_tree_with_duplicates())
    all_sections = snapshot.find_all("section", "2")
    assert [entry.node.text for entry in all_sections] == ["first", "second"]
    chapter = snapshot.lookup(LegalAddress(path=(("chapter", "1"),))).entry()
    scoped = snapshot.find_all("section", "2", parent=chapter.address)
    assert [entry.node.text for entry in scoped] == ["first", "second"]


def test_snapshot_does_not_cross_address_root_or_facet_boundaries() -> None:
    snapshot = IndexedTreeSnapshot.build(_tree_with_duplicates(), root_selector="body")
    body_address = LegalAddress(path=(("section", "9"),), root="body")
    assert snapshot.lookup(body_address).status == "unique"
    assert snapshot.lookup(
        LegalAddress(path=(("section", "9"),), root="supplements")
    ).status == "missing"


def test_snapshot_resolve_matches_tree_ops_for_unique_address() -> None:
    root = _tree_with_duplicates()
    snapshot = IndexedTreeSnapshot.build(root)
    address = LegalAddress(path=(("section", "9"),))

    assert snapshot.lookup(address).entry().node is resolve(root, address.path)


def test_snapshot_refreshed_root_does_not_mutate_previous_snapshot() -> None:
    before = _tree_with_duplicates()
    old_snapshot = IndexedTreeSnapshot.build(before)
    after = IRNode(
        kind=before.kind,
        children=(
            before.children[0],
            IRNode(kind=IRNodeKind.SECTION, label="9", text="changed"),
        ),
    )

    new_snapshot = old_snapshot.refreshed(after)
    assert old_snapshot.root_hash != new_snapshot.root_hash
    assert old_snapshot.lookup(LegalAddress(path=(("section", "9"),))).entry().node.text == "outside"
    assert new_snapshot.lookup(LegalAddress(path=(("section", "9"),))).entry().node.text == "changed"


def test_snapshot_refresh_reuses_identical_root_without_rebuilding() -> None:
    root = _tree_with_duplicates()
    snapshot = IndexedTreeSnapshot.build(root)
    assert snapshot.refreshed(root) is snapshot


def test_snapshot_change_frontier_is_complete_against_fresh_rebuild() -> None:
    before_root = _tree_with_duplicates()
    before = IndexedTreeSnapshot.build(before_root)
    changed_first = IRNode(kind=IRNodeKind.SECTION, label="2", text="changed")
    after_root = IRNode(
        kind=before_root.kind,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(changed_first, before_root.children[0].children[1]),
            ),
            IRNode(kind=IRNodeKind.SECTION, label="9", text="outside"),
            IRNode(kind=IRNodeKind.SECTION, label="10", text="added"),
        ),
    )
    after = IndexedTreeSnapshot.build(after_root)
    frontier = before.change_frontier(after_root)

    frontier.assert_complete_against(before, after)
    assert frontier.changed_ancestor_frontier == (frontier.changed_addresses[0],)
    assert frontier.changed_addresses[0].path == ()
    assert LegalAddress(path=(("section", "10"),)) in frontier.added_addresses
    assert any(
        address.path == (("chapter", "1"), ("section", "2"))
        for address in frontier.reused_subtree_roots
    )


def test_snapshot_change_frontier_reports_removed_nodes() -> None:
    before_root = _tree_with_duplicates()
    before = IndexedTreeSnapshot.build(before_root)
    after_root = IRNode(kind=before_root.kind, children=(before_root.children[0],))
    after = IndexedTreeSnapshot.build(after_root)
    frontier = before.change_frontier(after_root)

    frontier.assert_complete_against(before, after)
    assert LegalAddress(path=(("section", "9"),)) in frontier.removed_addresses
    assert frontier.reused_subtree_roots == (
        LegalAddress(path=(("chapter", "1"),)),
    )


def test_snapshot_change_frontier_covers_many_disjoint_reused_subtrees() -> None:
    """Preorder range reuse must not under-account unchanged siblings."""

    children = tuple(
        IRNode(kind=IRNodeKind.SECTION, label=str(index), text=str(index))
        for index in range(128)
    )
    before_root = IRNode(kind=IRNodeKind.BODY, children=children)
    after_root = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="0", text="changed"),
            *children[1:],
        ),
    )
    before = IndexedTreeSnapshot.build(before_root)
    after = IndexedTreeSnapshot.build(after_root)

    frontier = before.change_frontier(after_root)

    frontier.assert_complete_against(before, after)
    assert len(frontier.reused_subtree_roots) == 127
    assert len(frontier.changed_addresses) == 2


def test_snapshot_frontier_rejects_overclaimed_changed_or_ancestor_sets() -> None:
    before_root = _tree_with_duplicates()
    before = IndexedTreeSnapshot.build(before_root)
    after_root = IRNode(
        kind=before_root.kind,
        children=(
            before_root.children[0],
            IRNode(kind=IRNodeKind.SECTION, label="9", text="changed"),
        ),
    )
    after = IndexedTreeSnapshot.build(after_root)
    frontier = before.change_frontier(after_root)
    reused = next(iter(frontier.reused_subtree_roots))

    forged_changed = replace(
        frontier,
        changed_addresses=frontier.changed_addresses + (reused,),
    )
    with pytest.raises(ValueError, match="changed-address set mismatch"):
        forged_changed.assert_complete_against(before, after)

    non_frontier_changed = next(
        address
        for address in frontier.changed_addresses
        if address not in frontier.changed_ancestor_frontier
    )
    forged_ancestors = replace(
        frontier,
        changed_ancestor_frontier=frontier.changed_ancestor_frontier
        + (non_frontier_changed,),
    )
    with pytest.raises(ValueError, match="changed-ancestor set mismatch"):
        forged_ancestors.assert_complete_against(before, after)


def test_snapshot_frontier_updater_matches_fresh_rebuild_and_reuses_entries() -> None:
    before_root = _tree_with_duplicates()
    before = IndexedTreeSnapshot.build(before_root)
    after_root = IRNode(
        kind=before_root.kind,
        children=(
            before_root.children[0],
            IRNode(kind=IRNodeKind.SECTION, label="9", text="changed"),
            IRNode(kind=IRNodeKind.SECTION, label="10", text="added"),
        ),
    )

    frontier = before.change_frontier(after_root)
    updated = before.updated_from_frontier(after_root, frontier)
    rebuilt = IndexedTreeSnapshot.build(after_root)

    frontier.assert_complete_against(before, rebuilt)
    assert updated.root is after_root
    assert updated.root_hash == rebuilt.root_hash
    assert tuple(entry.address for entry in updated.entries) == tuple(
        entry.address for entry in rebuilt.entries
    )
    assert updated.by_address == rebuilt.by_address
    assert updated.subtree_hashes == rebuilt.subtree_hashes
    assert updated.subtree_node_counts == rebuilt.subtree_node_counts
    assert updated.sibling_facts == rebuilt.sibling_facts
    reused_path = (("chapter", "1"), ("section", "2"))
    assert updated.by_path[reused_path][0] is before.by_path[reused_path][0]


def test_snapshot_frontier_updater_rejects_stale_after_root() -> None:
    before_root = _tree_with_duplicates()
    before = IndexedTreeSnapshot.build(before_root)
    after_root = IRNode(
        kind=before_root.kind,
        children=(
            before_root.children[0],
            IRNode(kind=IRNodeKind.SECTION, label="9", text="changed"),
        ),
    )
    frontier = before.change_frontier(after_root)
    forged = replace(frontier, after_root_hash="0" * 64)

    with pytest.raises(ValueError, match="different after-state root"):
        before.updated_from_frontier(after_root, forged)


def test_snapshot_frontier_updater_preserves_removed_subtree_accounting() -> None:
    before_root = _tree_with_duplicates()
    before = IndexedTreeSnapshot.build(before_root)
    after_root = IRNode(kind=before_root.kind, children=(before_root.children[0],))
    frontier = before.change_frontier(after_root)

    updated = before.updated_from_frontier(after_root, frontier)
    rebuilt = IndexedTreeSnapshot.build(after_root)

    assert set(updated.by_address) == set(rebuilt.by_address)
    assert LegalAddress(path=(("section", "9"),)) in frontier.removed_addresses
    assert LegalAddress(path=(("section", "9"),)) not in updated.by_address


def test_snapshot_lookup_rejects_forged_status() -> None:
    with pytest.raises(ValueError, match="status does not match"):
        # The constructor is an invariant boundary; a non-empty candidate set
        # cannot be reported as missing.
        from lawvm.core.indexed_tree_snapshot import SnapshotEntry, SnapshotLookup

        node = IRNode(kind=IRNodeKind.SECTION, label="1")
        entry = SnapshotEntry(
            address=LegalAddress(path=(("section", "1"),)),
            node=node,
            parent=None,
            sibling_index=0,
            label_ordinal=1,
        )
        SnapshotLookup(status="missing", candidates=(entry,))


def test_snapshot_rejects_forged_derived_index() -> None:
    snapshot = IndexedTreeSnapshot.build(_tree_with_duplicates())
    with pytest.raises(ValueError, match="by_path is inconsistent"):
        replace(snapshot, by_path={})


def test_snapshot_rejects_forged_hash_counts_and_sibling_facts() -> None:
    snapshot = IndexedTreeSnapshot.build(_tree_with_duplicates())
    with pytest.raises(ValueError, match="root_hash"):
        replace(snapshot, root_hash="0" * 64)

    root_address = snapshot.entries[0].address
    forged_counts = dict(snapshot.subtree_node_counts)
    forged_counts[root_address] += 1
    with pytest.raises(ValueError, match="subtree_node_counts"):
        replace(snapshot, subtree_node_counts=forged_counts)

    forged_facts = dict(snapshot.sibling_facts)
    forged_facts[root_address] = SiblingFacts(
        child_count=0,
        normalized_labels=(),
        duplicate_keys=(),
    )
    with pytest.raises(ValueError, match="sibling_facts"):
        replace(snapshot, sibling_facts=forged_facts)


def _without_entry(
    snapshot: IndexedTreeSnapshot,
    omitted: SnapshotEntry,
) -> IndexedTreeSnapshot:
    """Project maps from the entries that remain after one real child is dropped."""

    kept = tuple(entry for entry in snapshot.entries if entry is not omitted)

    def drop_address(mapping: Mapping[_K, _V]) -> dict[_K, _V]:
        return {key: value for key, value in mapping.items() if key != omitted.address}

    def drop_entry(mapping: Mapping[_K, tuple[_V, ...]]) -> dict[_K, tuple[_V, ...]]:
        projected: dict[_K, tuple[_V, ...]] = {}
        for key, values in mapping.items():
            kept_values = tuple(entry for entry in values if entry is not omitted)
            if kept_values:
                projected[key] = kept_values
        return projected

    return replace(
        snapshot,
        entries=kept,
        by_address=drop_address(snapshot.by_address),
        by_path=drop_entry(snapshot.by_path),
        by_kind_label=drop_entry(snapshot.by_kind_label),
        subtree_hashes=drop_address(snapshot.subtree_hashes),
        subtree_node_counts=drop_address(snapshot.subtree_node_counts),
        sibling_facts=drop_address(snapshot.sibling_facts),
    )


def test_snapshot_copies_owned_and_proxy_maps_before_later_reads() -> None:
    snapshot = IndexedTreeSnapshot.build(_tree_with_duplicates())
    root_address = snapshot.entries[0].address
    section = LegalAddress(path=(("section", "9"),))
    by_address = dict(snapshot.by_address)
    by_path = dict(snapshot.by_path)
    by_kind_label = dict(snapshot.by_kind_label)
    subtree_hashes = dict(snapshot.subtree_hashes)
    subtree_node_counts = dict(snapshot.subtree_node_counts)
    sibling_facts = dict(snapshot.sibling_facts)
    maps = {
        "by_address": by_address,
        "by_path": by_path,
        "by_kind_label": by_kind_label,
        "subtree_hashes": subtree_hashes,
        "subtree_node_counts": subtree_node_counts,
        "sibling_facts": sibling_facts,
    }
    owned = replace(snapshot, **maps)
    proxies = {
        "by_address": MappingProxyType(by_address),
        "by_path": MappingProxyType(by_path),
        "by_kind_label": MappingProxyType(by_kind_label),
        "subtree_hashes": MappingProxyType(subtree_hashes),
        "subtree_node_counts": MappingProxyType(subtree_node_counts),
        "sibling_facts": MappingProxyType(sibling_facts),
    }
    wrapped = replace(snapshot, **proxies)
    for values in maps.values():
        values.clear()

    assert owned.lookup(section).entry().node.text == "outside"
    assert owned.by_address[root_address] is snapshot.entries[0]
    assert owned.by_path[()][0] is snapshot.entries[0]
    assert owned.subtree_hashes[root_address] == snapshot.root_hash
    assert owned.subtree_node_counts[root_address] == len(snapshot.entries)
    assert owned.sibling_facts[root_address].child_count == 2
    assert wrapped.lookup(section).entry().node.text == "outside"
    assert wrapped.by_address[root_address] is snapshot.entries[0]
    assert wrapped.by_path[()][0] is snapshot.entries[0]
    assert wrapped.by_kind_label[("body", "")][0] is snapshot.entries[0]
    assert wrapped.subtree_hashes[root_address] == snapshot.root_hash
    assert wrapped.subtree_node_counts[root_address] == len(snapshot.entries)
    assert wrapped.sibling_facts[root_address].child_count == 2


def test_snapshot_rejects_entries_that_omit_a_real_child_of_the_root() -> None:
    snapshot = IndexedTreeSnapshot.build(_tree_with_duplicates())
    omitted = snapshot.lookup(LegalAddress(path=(("section", "9"),))).entry()
    assert omitted.parent == snapshot.entries[0].address

    with pytest.raises(ValueError, match="omit a real child of the root"):
        _without_entry(snapshot, omitted)

    nested = next(entry for entry in snapshot.entries if entry.node.text == "first")
    with pytest.raises(ValueError, match="omit a real child of the root"):
        _without_entry(snapshot, nested)


def test_snapshot_rejects_cloned_entry_in_exact_address_map() -> None:
    snapshot = IndexedTreeSnapshot.build(_tree_with_duplicates())
    root_entry = snapshot.entries[0]
    forged_entries = dict(snapshot.by_address)
    forged_entries[root_entry.address] = replace(root_entry)
    with pytest.raises(ValueError, match="does not own its entries"):
        replace(snapshot, by_address=forged_entries)
