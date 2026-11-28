"""Derived indexes for immutable :class:`IRNode` snapshots.

This module is the first, deliberately conservative step toward the indexed
snapshot/proof-transaction plan.  ``IRNode`` remains canonical and all indexes
are rebuildable acceleration state.  Nothing here authorizes an operation or
changes mutation semantics.

The important distinction from the legacy ``tree_ops.find`` helpers is that an
unordinaled address lookup never silently chooses a duplicate.  It returns a
typed ``missing``/``unique``/``ambiguous`` result.  An ordinal-bearing
``LegalAddress`` selects the sibling with that label ordinal, including
ordinal 1 on a unique child.  The match uses the entry's label ordinal, not
whether the stored address omitted that ordinal because the sibling was unique.
"""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, TypeAlias
from collections.abc import Iterable, Mapping

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import (
    _kind_str,
    structural_subtree_hash,
    structural_subtree_hash_cache_scope,
)
from lawvm.core.population_admission import require_unique_element
from lawvm.core.tree_ops import normalized_label_key

SnapshotPath: TypeAlias = tuple[tuple[str, str], ...]
SnapshotLabelKey: TypeAlias = tuple[str, str]
LookupStatus: TypeAlias = Literal["missing", "unique", "ambiguous"]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SnapshotEntry:
    """One derived node entry; the ``IRNode`` remains the canonical value."""

    address: LegalAddress
    node: IRNode
    parent: LegalAddress | None
    sibling_index: int
    label_ordinal: int

    def __post_init__(self) -> None:
        if not isinstance(self.address, LegalAddress):
            raise TypeError("SnapshotEntry.address must be LegalAddress")
        if not isinstance(self.node, IRNode):
            raise TypeError("SnapshotEntry.node must be IRNode")
        if self.parent is not None and not isinstance(self.parent, LegalAddress):
            raise TypeError("SnapshotEntry.parent must be LegalAddress or None")
        if type(self.sibling_index) is not int or self.sibling_index < 0:
            raise ValueError("SnapshotEntry.sibling_index must be non-negative")
        if type(self.label_ordinal) is not int or self.label_ordinal < 1:
            raise ValueError("SnapshotEntry.label_ordinal must be >= 1")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SnapshotLookup:
    """Typed result of an exact snapshot lookup."""

    status: LookupStatus
    candidates: tuple[SnapshotEntry, ...] = ()

    def __post_init__(self) -> None:
        candidates = tuple(self.candidates)
        if not all(isinstance(entry, SnapshotEntry) for entry in candidates):
            raise TypeError("SnapshotLookup.candidates must contain SnapshotEntry values")
        expected: LookupStatus = (
            "missing" if not candidates else "unique" if len(candidates) == 1 else "ambiguous"
        )
        if self.status != expected:
            raise ValueError(
                "SnapshotLookup status does not match candidate cardinality: "
                f"status={self.status!r}, candidates={len(candidates)}"
            )
        object.__setattr__(self, "candidates", candidates)

    @staticmethod
    def from_candidates(
        candidates: Iterable[SnapshotEntry],
    ) -> SnapshotLookup:
        """Construct the status from an ordered candidate sequence."""

        values = tuple(candidates)
        if not values:
            return SnapshotLookup(status="missing")
        if len(values) == 1:
            return SnapshotLookup(status="unique", candidates=values)
        return SnapshotLookup(status="ambiguous", candidates=values)

    @property
    def entry(self) -> SnapshotEntry:
        """Return the unique entry, failing loudly for missing/ambiguous paths."""

        if self.status != "unique":
            raise ValueError(
                f"snapshot lookup is {self.status}; expected unique ({len(self.candidates)} candidates)"
            )
        return require_unique_element(
            self.candidates,
            subject="SnapshotLookup.entry",
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SiblingFacts:
    """Multiplicity/order facts for one parent snapshot entry."""

    child_count: int
    normalized_labels: tuple[str, ...]
    duplicate_keys: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        if type(self.child_count) is not int or self.child_count < 0:
            raise ValueError("SiblingFacts.child_count must be non-negative")
        labels = tuple(self.normalized_labels)
        duplicates = tuple(self.duplicate_keys)
        if len(labels) != self.child_count:
            raise ValueError("SiblingFacts.normalized_labels must cover every child")
        if not all(isinstance(label, str) for label in labels):
            raise TypeError("SiblingFacts.normalized_labels must contain strings")
        if not all(
            isinstance(key, tuple)
            and len(key) == 2
            and all(isinstance(value, str) for value in key)
            for key in duplicates
        ):
            raise TypeError("SiblingFacts.duplicate_keys must contain string pairs")
        object.__setattr__(self, "normalized_labels", labels)
        object.__setattr__(self, "duplicate_keys", duplicates)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SnapshotChangeFrontier:
    """Conservative changed/reused regions between two immutable roots.

    This is an acceleration fact, not a mutation proof.  It is derived from
    object identity and exact edge metadata, then checked against a fresh full
    snapshot during the shadow migration.  A reused subtree is safe to skip
    only because ``IRNode`` is immutable and its address/parent edge did not
    change; no runtime handle or ordinal escapes this carrier.
    """

    before_root_hash: str
    after_root_hash: str
    changed_addresses: tuple[LegalAddress, ...]
    added_addresses: tuple[LegalAddress, ...]
    removed_addresses: tuple[LegalAddress, ...]
    reused_subtree_roots: tuple[LegalAddress, ...]
    changed_ancestor_frontier: tuple[LegalAddress, ...]

    def __post_init__(self) -> None:
        value = self.before_root_hash
        if (
            type(value) is not str
            or len(value) != 64
            or any(char not in "0123456789abcdef" for char in value)
        ):
            raise ValueError("SnapshotChangeFrontier.before_root_hash must be a SHA-256 digest")
        value = self.after_root_hash
        if (
            type(value) is not str
            or len(value) != 64
            or any(char not in "0123456789abcdef" for char in value)
        ):
            raise ValueError("SnapshotChangeFrontier.after_root_hash must be a SHA-256 digest")
        values = tuple(self.changed_addresses)
        if not all(isinstance(address, LegalAddress) for address in values):
            raise TypeError(
                "SnapshotChangeFrontier.changed_addresses must contain LegalAddress values"
            )
        if len(set(values)) != len(values):
            raise ValueError(
                "SnapshotChangeFrontier.changed_addresses must not contain duplicates"
            )
        object.__setattr__(self, 'changed_addresses', values)
        values = tuple(self.added_addresses)
        if not all(isinstance(address, LegalAddress) for address in values):
            raise TypeError(
                "SnapshotChangeFrontier.added_addresses must contain LegalAddress values"
            )
        if len(set(values)) != len(values):
            raise ValueError(
                "SnapshotChangeFrontier.added_addresses must not contain duplicates"
            )
        object.__setattr__(self, 'added_addresses', values)
        values = tuple(self.removed_addresses)
        if not all(isinstance(address, LegalAddress) for address in values):
            raise TypeError(
                "SnapshotChangeFrontier.removed_addresses must contain LegalAddress values"
            )
        if len(set(values)) != len(values):
            raise ValueError(
                "SnapshotChangeFrontier.removed_addresses must not contain duplicates"
            )
        object.__setattr__(self, 'removed_addresses', values)
        values = tuple(self.reused_subtree_roots)
        if not all(isinstance(address, LegalAddress) for address in values):
            raise TypeError(
                "SnapshotChangeFrontier.reused_subtree_roots must contain LegalAddress values"
            )
        if len(set(values)) != len(values):
            raise ValueError(
                "SnapshotChangeFrontier.reused_subtree_roots must not contain duplicates"
            )
        object.__setattr__(self, 'reused_subtree_roots', values)
        values = tuple(self.changed_ancestor_frontier)
        if not all(isinstance(address, LegalAddress) for address in values):
            raise TypeError(
                "SnapshotChangeFrontier.changed_ancestor_frontier must contain LegalAddress values"
            )
        if len(set(values)) != len(values):
            raise ValueError(
                "SnapshotChangeFrontier.changed_ancestor_frontier must not contain duplicates"
            )
        object.__setattr__(self, 'changed_ancestor_frontier', values)

        changed = set(self.changed_addresses)
        added = set(self.added_addresses)
        if not added <= changed:
            raise ValueError("added snapshot addresses must be changed addresses")
        if not set(self.changed_ancestor_frontier) <= changed:
            raise ValueError("changed ancestor frontier must be changed addresses")

    def assert_complete_against(
        self,
        before: IndexedTreeSnapshot,
        after: IndexedTreeSnapshot,
    ) -> None:
        """Fail closed if the conservative frontier misses a full-snapshot fact."""

        if self.before_root_hash != before.root_hash or self.after_root_hash != after.root_hash:
            raise ValueError("snapshot frontier root hashes do not match snapshots")
        old_addresses = set(before.by_address)
        new_addresses = set(after.by_address)
        expected_added = new_addresses - old_addresses
        expected_removed = old_addresses - new_addresses
        if set(self.added_addresses) != expected_added:
            raise ValueError("snapshot frontier misses an added address")
        if set(self.removed_addresses) != expected_removed:
            raise ValueError("snapshot frontier misses a removed address")
        expected_changed = {
            address
            for address in old_addresses & new_addresses
            if (
                before.by_address[address].node is not after.by_address[address].node
                or before.by_address[address].parent != after.by_address[address].parent
                or before.by_address[address].sibling_index
                != after.by_address[address].sibling_index
                or before.by_address[address].label_ordinal
                != after.by_address[address].label_ordinal
            )
        }
        expected_changed |= expected_added
        actual_changed = set(self.changed_addresses)
        if actual_changed != expected_changed:
            missing = expected_changed - actual_changed
            extra = actual_changed - expected_changed
            raise ValueError(
                "snapshot frontier changed-address set mismatch: "
                f"missing={sorted(missing, key=str)!r}, "
                f"extra={sorted(extra, key=str)!r}"
            )
        def parent_for(address: LegalAddress) -> LegalAddress | None:
            entry = after.by_address.get(address)
            if entry is None:
                entry = before.by_address.get(address)
            return entry.parent if entry is not None else None

        expected_ancestor_frontier = {
            address
            for address in expected_changed
            if parent_for(address) not in expected_changed
        }
        if set(self.changed_ancestor_frontier) != expected_ancestor_frontier:
            raise ValueError(
                "snapshot frontier changed-ancestor set mismatch: "
                f"expected={sorted(expected_ancestor_frontier, key=str)!r}, "
                f"actual={sorted(self.changed_ancestor_frontier, key=str)!r}"
            )
        if set(self.reused_subtree_roots) & set(self.changed_addresses):
            raise ValueError("a snapshot address cannot be both reused and changed")
        for address in self.reused_subtree_roots:
            before_entry = before.by_address.get(address)
            after_entry = after.by_address.get(address)
            if before_entry is None or after_entry is None or before_entry.node is not after_entry.node:
                raise ValueError("snapshot frontier claims a non-identical reused subtree")
            for descendant in after.entries:
                if _address_is_under(descendant.address, address):
                    old_descendant = before.by_address.get(descendant.address)
                    if old_descendant is None or old_descendant.node is not descendant.node:
                        raise ValueError("snapshot frontier reused subtree has changed descendants")


def _address_is_under(candidate: LegalAddress, ancestor: LegalAddress) -> bool:
    """Return whether one exact address is at or below another address."""

    return (
        candidate.root == ancestor.root
        and len(candidate.path) >= len(ancestor.path)
        and candidate.path[: len(ancestor.path)] == ancestor.path
        and candidate.ordinals[: len(ancestor.ordinals)] == ancestor.ordinals
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IndexedTreeSnapshot:
    """An immutable, fully rebuildable index over one canonical IR root.

    The maps are mapping proxies so callers cannot mutate the snapshot.  They
    are intentionally not persisted here; a future artifact encoder must use
    an explicit schema and restore typed carriers before a semantic boundary.
    """

    root: IRNode
    root_selector: str | None
    schema: str
    root_hash: str
    entries: tuple[SnapshotEntry, ...]
    by_address: Mapping[LegalAddress, SnapshotEntry]
    by_path: Mapping[SnapshotPath, tuple[SnapshotEntry, ...]]
    by_kind_label: Mapping[SnapshotLabelKey, tuple[SnapshotEntry, ...]]
    subtree_hashes: Mapping[LegalAddress, str]
    subtree_node_counts: Mapping[LegalAddress, int]
    sibling_facts: Mapping[LegalAddress, SiblingFacts]

    SCHEMA = "lawvm.indexed_tree_snapshot.v1"

    def __post_init__(self) -> None:
        if not isinstance(self.root, IRNode):
            raise TypeError("IndexedTreeSnapshot.root must be IRNode")
        if self.schema != self.SCHEMA:
            raise ValueError(
                f"unsupported IndexedTreeSnapshot schema: {self.schema!r}"
            )
        if self.root_selector is not None and (
            type(self.root_selector) is not str or not self.root_selector.strip()
        ):
            raise ValueError("IndexedTreeSnapshot.root_selector must be non-empty or None")
        if (
            type(self.root_hash) is not str
            or len(self.root_hash) != 64
            or any(char not in "0123456789abcdef" for char in self.root_hash)
        ):
            raise ValueError("IndexedTreeSnapshot.root_hash must be a lowercase SHA-256 digest")
        if not self.entries:
            raise ValueError("IndexedTreeSnapshot requires a root entry")
        entries = tuple(self.entries)
        if not all(isinstance(entry, SnapshotEntry) for entry in entries):
            raise TypeError("IndexedTreeSnapshot.entries must contain SnapshotEntry values")
        if entries[0].node is not self.root:
            raise ValueError("IndexedTreeSnapshot first entry must own the root IRNode")
        if self.entries[0].address.path:
            raise ValueError("IndexedTreeSnapshot first entry must be the root")
        if self.entries[0].address.root != self.root_selector:
            raise ValueError("IndexedTreeSnapshot root entry has the wrong root selector")
        object.__setattr__(self, "entries", entries)
        # MappingProxyType does not copy. Retaining its backing dictionary
        # would let a caller change later reads, so every external map is copied.
        object.__setattr__(self, "by_address", MappingProxyType(dict(self.by_address)))
        object.__setattr__(self, "by_path", MappingProxyType(dict(self.by_path)))
        object.__setattr__(self, "by_kind_label", MappingProxyType(dict(self.by_kind_label)))
        object.__setattr__(self, "subtree_hashes", MappingProxyType(dict(self.subtree_hashes)))
        object.__setattr__(
            self, "subtree_node_counts", MappingProxyType(dict(self.subtree_node_counts))
        )
        object.__setattr__(self, "sibling_facts", MappingProxyType(dict(self.sibling_facts)))

        expected_by_address = {entry.address: entry for entry in entries}
        if len(expected_by_address) != len(entries) or dict(self.by_address) != expected_by_address:
            raise ValueError("IndexedTreeSnapshot.by_address is inconsistent with entries")
        # A mapping equality check alone would accept a structurally equal
        # cloned entry carrier.  The snapshot is a derived index over this
        # exact immutable root, so every map must point at the entry object
        # owned by ``entries`` and every non-root entry must describe the real
        # parent edge/ordinal in that root.
        sibling_data_by_parent: dict[
            LegalAddress,
            tuple[
                tuple[SnapshotLabelKey, ...],
                tuple[int, ...],
                dict[SnapshotLabelKey, int],
            ],
        ] = {}
        for address, expected_entry in expected_by_address.items():
            actual_entry = self.by_address.get(address)
            if actual_entry is not expected_entry:
                raise ValueError("IndexedTreeSnapshot.by_address does not own its entries")
            if address == entries[0].address:
                if (
                    expected_entry.parent is not None
                    or expected_entry.sibling_index != 0
                    or expected_entry.label_ordinal != 1
                ):
                    raise ValueError("IndexedTreeSnapshot root entry has invalid parent facts")
                continue
            parent = expected_entry.parent
            if parent is None or parent not in expected_by_address:
                raise ValueError("IndexedTreeSnapshot entry has an unknown parent")
            parent_entry = expected_by_address[parent]
            if expected_entry.sibling_index >= len(parent_entry.node.children):
                raise ValueError("IndexedTreeSnapshot sibling index is out of range")
            if parent_entry.node.children[expected_entry.sibling_index] is not expected_entry.node:
                raise ValueError("IndexedTreeSnapshot parent edge does not own the child node")
            expected_path = parent.path + (
                (_kind_str(expected_entry.node.kind), expected_entry.node.label or ""),
            )
            if address.path != expected_path or address.root != parent.root:
                raise ValueError("IndexedTreeSnapshot entry address disagrees with its parent")
            sibling_data = sibling_data_by_parent.get(parent)
            if sibling_data is None:
                sibling_keys_list: list[SnapshotLabelKey] = []
                sibling_ordinals_list: list[int] = []
                sibling_counts: dict[SnapshotLabelKey, int] = {}
                for child in parent_entry.node.children:
                    child_key = (
                        _kind_str(child.kind),
                        normalized_label_key(child.label),
                    )
                    sibling_keys_list.append(child_key)
                    ordinal = (sibling_counts[child_key] if child_key in sibling_counts else 0) + 1
                    sibling_counts[child_key] = ordinal
                    sibling_ordinals_list.append(ordinal)
                sibling_data = (
                    tuple(sibling_keys_list),
                    tuple(sibling_ordinals_list),
                    sibling_counts,
                )
                sibling_data_by_parent[parent] = sibling_data
            sibling_keys, sibling_ordinals, sibling_counts = sibling_data
            child_key = sibling_keys[expected_entry.sibling_index]
            prior = sibling_ordinals[expected_entry.sibling_index]
            if expected_entry.label_ordinal != prior:
                raise ValueError("IndexedTreeSnapshot label ordinal disagrees with sibling order")
            total_same_key = sibling_counts[child_key]
            expected_ordinals = (
                parent.ordinals + ((len(parent.path), prior),)
                if total_same_key > 1
                else parent.ordinals
            )
            if address.ordinals != expected_ordinals:
                raise ValueError("IndexedTreeSnapshot address ordinal disagrees with sibling multiplicity")
        # Maps derived from the supplied entries can agree with those entries
        # while a real child of this root is still absent.
        claimed_child_slots = {
            (entry.parent, entry.sibling_index)
            for entry in entries
            if entry.parent is not None
        }
        for entry in entries:
            for index in range(len(entry.node.children)):
                if (entry.address, index) not in claimed_child_slots:
                    raise ValueError(
                        "IndexedTreeSnapshot entries omit a real child of the root"
                    )
        expected_by_path: dict[SnapshotPath, list[SnapshotEntry]] = {}
        expected_by_kind_label: dict[SnapshotLabelKey, list[SnapshotEntry]] = {}
        for entry in entries:
            expected_by_path.setdefault(entry.address.path, []).append(entry)
            expected_by_kind_label.setdefault(
                (_kind_str(entry.node.kind), normalized_label_key(entry.node.label)),
                [],
            ).append(entry)
        expected_path_map = {
            path: tuple(values) for path, values in expected_by_path.items()
        }
        if dict(self.by_path) != expected_path_map or any(
            tuple(actual_entry is expected_entry for actual_entry, expected_entry in zip(
                self.by_path[path] if path in self.by_path else (), expected_entries, strict=True
            )) != tuple(True for _ in expected_entries)
            for path, expected_entries in expected_path_map.items()
        ):
            raise ValueError("IndexedTreeSnapshot.by_path is inconsistent with entries")
        expected_kind_label_map = {
            key: tuple(values) for key, values in expected_by_kind_label.items()
        }
        if dict(self.by_kind_label) != expected_kind_label_map or any(
            tuple(actual_entry is expected_entry for actual_entry, expected_entry in zip(
                self.by_kind_label[key] if key in self.by_kind_label else (), expected_entries, strict=True
            )) != tuple(True for _ in expected_entries)
            for key, expected_entries in expected_kind_label_map.items()
        ):
            raise ValueError("IndexedTreeSnapshot.by_kind_label is inconsistent with entries")
        with structural_subtree_hash_cache_scope(
            max_entries=max(8192, len(entries))
        ):
            expected_root_hash = structural_subtree_hash(self.root)
            expected_subtree_hashes = {
                entry.address: structural_subtree_hash(entry.node) for entry in entries
            }
        if self.root_hash != expected_root_hash:
            raise ValueError("IndexedTreeSnapshot.root_hash disagrees with the root IRNode")
        if dict(self.subtree_hashes) != expected_subtree_hashes:
            raise ValueError("IndexedTreeSnapshot.subtree_hashes is inconsistent with entries")
        expected_node_counts: dict[LegalAddress, int] = {}
        node_counts_by_identity: dict[int, int] = {}
        stack: list[tuple[IRNode, bool]] = [(self.root, False)]
        while stack:
            node, closing = stack.pop()
            node_identity = id(node)
            if closing:
                node_counts_by_identity[node_identity] = 1 + sum(
                    node_counts_by_identity[id(child)] for child in node.children
                )
                continue
            if node_identity in node_counts_by_identity:
                continue
            stack.append((node, True))
            stack.extend((child, False) for child in reversed(node.children))
        for entry in entries:
            expected_node_counts[entry.address] = node_counts_by_identity[id(entry.node)]
        if dict(self.subtree_node_counts) != expected_node_counts:
            raise ValueError("IndexedTreeSnapshot.subtree_node_counts is inconsistent with entries")
        expected_sibling_facts: dict[LegalAddress, SiblingFacts] = {}
        for entry in entries:
            child_keys = tuple(
                (_kind_str(child.kind), normalized_label_key(child.label))
                for child in entry.node.children
            )
            key_counts: dict[tuple[str, str], int] = {}
            for key in child_keys:
                key_counts[key] = (key_counts[key] if key in key_counts else 0) + 1
            expected_sibling_facts[entry.address] = SiblingFacts(
                child_count=len(entry.node.children),
                normalized_labels=tuple(
                    normalized_label_key(child.label) for child in entry.node.children
                ),
                duplicate_keys=tuple(
                    sorted(key for key, count in key_counts.items() if count > 1)
                ),
            )
        if dict(self.sibling_facts) != expected_sibling_facts:
            raise ValueError("IndexedTreeSnapshot.sibling_facts is inconsistent with entries")

    @classmethod
    def build(
        cls,
        root: IRNode,
        *,
        root_selector: str | None = None,
    ) -> IndexedTreeSnapshot:
        """Build all indexes in deterministic depth-first/source order."""

        entries: list[SnapshotEntry] = []
        by_address: dict[LegalAddress, SnapshotEntry] = {}
        by_path: dict[SnapshotPath, list[SnapshotEntry]] = {}
        by_kind_label: dict[SnapshotLabelKey, list[SnapshotEntry]] = {}
        subtree_hashes: dict[LegalAddress, str] = {}
        subtree_node_counts: dict[LegalAddress, int] = {}
        sibling_facts: dict[LegalAddress, SiblingFacts] = {}

        def visit(
            node: IRNode,
            address: LegalAddress,
            parent: LegalAddress | None,
            sibling_index: int,
            label_ordinal: int,
        ) -> int:
            entry = SnapshotEntry(
                address=address,
                node=node,
                parent=parent,
                sibling_index=sibling_index,
                label_ordinal=label_ordinal,
            )
            entries.append(entry)
            by_address[address] = entry
            by_path.setdefault(address.path, []).append(entry)
            by_kind_label.setdefault(
                (_kind_str(node.kind), normalized_label_key(node.label)),
                [],
            ).append(entry)
            subtree_hashes[address] = structural_subtree_hash(node)

            normalized_labels = tuple(
                normalized_label_key(child.label) for child in node.children
            )
            child_keys = tuple(
                (_kind_str(child.kind), normalized_label_key(child.label))
                for child in node.children
            )
            counts: dict[tuple[str, str], int] = {}
            for key in child_keys:
                counts[key] = (counts[key] if key in counts else 0) + 1
            sibling_facts[address] = SiblingFacts(
                child_count=len(node.children),
                normalized_labels=normalized_labels,
                duplicate_keys=tuple(sorted(key for key, count in counts.items() if count > 1)),
            )

            descendant_count = 1
            seen_keys: dict[tuple[str, str], int] = {}
            for index, child in enumerate(node.children):
                key = (_kind_str(child.kind), normalized_label_key(child.label))
                ordinal = (seen_keys[key] if key in seen_keys else 0) + 1
                seen_keys[key] = ordinal
                child_address = LegalAddress(
                    path=address.path + ((_kind_str(child.kind), child.label or ""),),
                    ordinals=(
                        address.ordinals + ((len(address.path), ordinal),)
                        if counts[key] > 1
                        else address.ordinals
                    ),
                    root=root_selector,
                )
                descendant_count += visit(
                    child,
                    child_address,
                    address,
                    index,
                    ordinal,
                )
            subtree_node_counts[address] = descendant_count
            return descendant_count

        # Each node is hashed before its children. The existing scope retains
        # those subtree fragments; it does not install a second cache.
        node_count = 0
        pending: list[IRNode] = [root]
        while pending:
            current = pending.pop()
            node_count += 1
            pending.extend(current.children)
        with structural_subtree_hash_cache_scope(
            max_entries=max(8192, node_count)
        ):
            visit(root, LegalAddress(path=(), root=root_selector), None, 0, 1)
            frozen_by_path = {
                path: tuple(candidates) for path, candidates in by_path.items()
            }
            frozen_by_kind_label = {
                key: tuple(candidates) for key, candidates in by_kind_label.items()
            }
            return cls(
                root=root,
                root_selector=root_selector,
                schema=cls.SCHEMA,
                root_hash=structural_subtree_hash(root),
                entries=tuple(entries),
                by_address=by_address,
                by_path=frozen_by_path,
                by_kind_label=frozen_by_kind_label,
                subtree_hashes=subtree_hashes,
                subtree_node_counts=subtree_node_counts,
                sibling_facts=sibling_facts,
            )

    def lookup(self, address: LegalAddress) -> SnapshotLookup:
        """Resolve an address without broadening or duplicate collapsing.

        Requested ordinals are sibling label positions.  A unique child is
        ordinal 1 even when its stored address left that ordinal out.  A path
        with no ordinals keeps every duplicate candidate.
        """

        # Snapshot entries represent structural nodes, not facet projections.
        # A caller carrying a facet must use the facet-aware owner rather than
        # having this index silently discard that semantic dimension.
        if address.root != self.root_selector or address.special is not None:
            return SnapshotLookup(status="missing")
        candidates = self.by_path[address.path] if address.path in self.by_path else ()
        if not address.ordinals:
            return SnapshotLookup.from_candidates(candidates)
        wanted = dict(address.ordinals)
        return SnapshotLookup.from_candidates(
            entry for entry in candidates if self._satisfies_query_ordinals(entry, wanted)
        )

    def _satisfies_query_ordinals(
        self,
        entry: SnapshotEntry,
        wanted: Mapping[int, int],
    ) -> bool:
        """Match query ordinals against this entry's label-ordinal chain.

        Depths the query does not name stay unconstrained, so duplicate labels
        at those depths remain separate candidates.  A requested depth that
        this chain does not reach is not a match.
        """

        pending = dict(wanted)
        current = entry
        while pending and current.address.path:
            depth = len(current.address.path) - 1
            required = pending.pop(depth, None)
            if required is not None and current.label_ordinal != required:
                return False
            parent = current.parent
            if parent is None:
                break
            parent_entry = self.by_address.get(parent)
            if parent_entry is None:
                return False
            current = parent_entry
        return not pending

    def find_all(
        self,
        kind: str,
        label: str,
        *,
        parent: LegalAddress | None = None,
    ) -> tuple[SnapshotEntry, ...]:
        """Return all exact normalized candidates in source order."""

        normalized_kind = _kind_str(kind)
        normalized_label = normalized_label_key(label)
        candidates = self.by_kind_label[
            (normalized_kind, normalized_label)
        ] if (normalized_kind, normalized_label) in self.by_kind_label else ()
        if parent is not None:
            candidates = tuple(entry for entry in candidates if entry.parent == parent)
        return candidates

    def hash_at(self, address: LegalAddress) -> str:
        """Return the verified structural hash for a unique address."""

        entry = self.lookup(address).entry
        return self.subtree_hashes[entry.address]

    def node_count_at(self, address: LegalAddress) -> int:
        """Return the subtree node count for a unique address."""

        entry = self.lookup(address).entry
        return self.subtree_node_counts[entry.address]

    def refreshed(self, root: IRNode) -> IndexedTreeSnapshot:
        """Build a new snapshot for a new immutable root.

        This intentionally rebuilds in v1.  It is the reference/shadow path for
        a later changed-frontier updater; no unproven incremental shortcut is
        smuggled into the first implementation.
        """

        if root is self.root:
            return self
        return type(self).build(root, root_selector=self.root_selector)

    def updated_from_frontier(
        self,
        root: IRNode,
        frontier: SnapshotChangeFrontier,
    ) -> IndexedTreeSnapshot:
        """Construct a snapshot by reusing the frontier's immutable subtrees.

        This is the first changed-frontier updater, and is intentionally still
        a shadow mechanism: callers must compare its result with
        :meth:`build` before serving it.  ``IRNode`` remains the canonical
        state; the updater only reuses exact old ``SnapshotEntry`` ranges whose
        node identity *and* address/edge facts are unchanged.  Any stale or
        forged frontier fails closed instead of broadening a lookup or silently
        dropping an address.
        """

        if not isinstance(root, IRNode):
            raise TypeError("IndexedTreeSnapshot.updated_from_frontier root must be IRNode")
        if type(frontier) is not SnapshotChangeFrontier:
            raise TypeError(
                "IndexedTreeSnapshot.updated_from_frontier frontier must be "
                "SnapshotChangeFrontier"
            )
        if frontier.before_root_hash != self.root_hash:
            raise ValueError(
                "snapshot frontier is bound to a different before-state root"
            )
        # The after-root hash encodes every subtree fragment. Per-node digests
        # and the constructor check reuse this scope instead of walking again.
        with structural_subtree_hash_cache_scope(
            max_entries=max(
                8192,
                len(self.entries) + len(frontier.added_addresses),
            )
        ):
            after_root_hash = structural_subtree_hash(root)
            if frontier.after_root_hash != after_root_hash:
                raise ValueError(
                    "snapshot frontier is bound to a different after-state root"
                )
            if root is self.root:
                if frontier.changed_addresses or frontier.added_addresses or frontier.removed_addresses:
                    raise ValueError(
                        "an identical root cannot carry changed/added/removed addresses"
                    )
                return self

            reused_addresses = set(frontier.reused_subtree_roots)
            changed_addresses = set(frontier.changed_addresses)
            if reused_addresses & changed_addresses:
                raise ValueError(
                    "snapshot frontier marks an address as both reused and changed"
                )
            old_positions = {
                entry.address: position
                for position, entry in enumerate(self.entries)
            }
            entries: list[SnapshotEntry] = []
            by_address: dict[LegalAddress, SnapshotEntry] = {}
            by_path: dict[SnapshotPath, list[SnapshotEntry]] = {}
            by_kind_label: dict[SnapshotLabelKey, list[SnapshotEntry]] = {}
            subtree_hashes: dict[LegalAddress, str] = {}
            subtree_node_counts: dict[LegalAddress, int] = {}
            sibling_facts: dict[LegalAddress, SiblingFacts] = {}

            def append_entry(entry: SnapshotEntry) -> None:
                if entry.address in by_address:
                    raise ValueError(
                        "snapshot frontier updater produced a duplicate address"
                    )
                entries.append(entry)
                by_address[entry.address] = entry
                by_path.setdefault(entry.address.path, []).append(entry)
                by_kind_label.setdefault(
                    (_kind_str(entry.node.kind), normalized_label_key(entry.node.label)),
                    [],
                ).append(entry)
                sibling_facts[entry.address] = self.sibling_facts[entry.address]
                subtree_hashes[entry.address] = self.subtree_hashes[entry.address]
                subtree_node_counts[entry.address] = self.subtree_node_counts[entry.address]

            def append_reused_subtree(
                address: LegalAddress,
                node: IRNode,
                parent: LegalAddress | None,
                sibling_index: int,
                label_ordinal: int,
            ) -> int:
                old_entry = self.by_address.get(address)
                if old_entry is None:
                    raise ValueError("snapshot frontier reuses an unknown address")
                if (
                    old_entry.node is not node
                    or old_entry.parent != parent
                    or old_entry.sibling_index != sibling_index
                    or old_entry.label_ordinal != label_ordinal
                ):
                    raise ValueError(
                        "snapshot frontier reused subtree edge facts are stale"
                    )
                start = old_positions.get(address)
                subtree_count = self.subtree_node_counts.get(address)
                if start is None or subtree_count is None or subtree_count <= 0:
                    raise ValueError(
                        "snapshot frontier cannot locate a reused subtree range"
                    )
                end = start + subtree_count
                if end > len(self.entries):
                    raise ValueError(
                        "snapshot frontier reused subtree range exceeds entries"
                    )
                for old_subentry in self.entries[start:end]:
                    append_entry(old_subentry)
                return subtree_count

            def visit(
                node: IRNode,
                address: LegalAddress,
                parent: LegalAddress | None,
                sibling_index: int,
                label_ordinal: int,
            ) -> int:
                if address in reused_addresses:
                    return append_reused_subtree(
                        address,
                        node,
                        parent,
                        sibling_index,
                        label_ordinal,
                    )

                entry = SnapshotEntry(
                    address=address,
                    node=node,
                    parent=parent,
                    sibling_index=sibling_index,
                    label_ordinal=label_ordinal,
                )
                append_entry_new(entry)
                child_keys = tuple(
                    (_kind_str(child.kind), normalized_label_key(child.label))
                    for child in node.children
                )
                counts: dict[SnapshotLabelKey, int] = {}
                for key in child_keys:
                    counts[key] = (counts[key] if key in counts else 0) + 1
                seen_keys: dict[SnapshotLabelKey, int] = {}
                descendant_count = 1
                for index, child in enumerate(node.children):
                    key = child_keys[index]
                    ordinal = (seen_keys[key] if key in seen_keys else 0) + 1
                    seen_keys[key] = ordinal
                    child_address = LegalAddress(
                        path=address.path + ((_kind_str(child.kind), child.label or ""),),
                        ordinals=(
                            address.ordinals + ((len(address.path), ordinal),)
                            if counts[key] > 1
                            else address.ordinals
                        ),
                        root=self.root_selector,
                    )
                    descendant_count += visit(
                        child,
                        child_address,
                        address,
                        index,
                        ordinal,
                    )
                subtree_hashes[address] = structural_subtree_hash(node)
                subtree_node_counts[address] = descendant_count
                sibling_facts[address] = SiblingFacts(
                    child_count=len(node.children),
                    normalized_labels=tuple(
                        normalized_label_key(child.label) for child in node.children
                    ),
                    duplicate_keys=tuple(
                        sorted(key for key, count in counts.items() if count > 1)
                    ),
                )
                return descendant_count

            def append_entry_new(entry: SnapshotEntry) -> None:
                if entry.address in by_address:
                    raise ValueError(
                        "snapshot frontier updater produced a duplicate address"
                    )
                entries.append(entry)
                by_address[entry.address] = entry
                by_path.setdefault(entry.address.path, []).append(entry)
                by_kind_label.setdefault(
                    (_kind_str(entry.node.kind), normalized_label_key(entry.node.label)),
                    [],
                ).append(entry)

            visit(
                root,
                LegalAddress(path=(), root=self.root_selector),
                None,
                0,
                1,
            )
            old_addresses = set(self.by_address)
            new_addresses = set(by_address)
            expected_addresses = (
                old_addresses - set(frontier.removed_addresses)
            ) | set(frontier.added_addresses)
            if new_addresses != expected_addresses:
                raise ValueError(
                    "snapshot frontier updater does not conserve the address population"
                )
            if not set(frontier.changed_addresses) <= new_addresses:
                raise ValueError(
                    "snapshot frontier updater lost a changed address"
                )
            return type(self)(
                root=root,
                root_selector=self.root_selector,
                schema=self.SCHEMA,
                root_hash=after_root_hash,
                entries=tuple(entries),
                by_address=by_address,
                by_path={path: tuple(values) for path, values in by_path.items()},
                by_kind_label={
                    key: tuple(values) for key, values in by_kind_label.items()
                },
                subtree_hashes=subtree_hashes,
                subtree_node_counts=subtree_node_counts,
                sibling_facts=sibling_facts,
            )

    def change_frontier(self, root: IRNode) -> SnapshotChangeFrontier:
        """Derive a conservative identity/edge frontier for a candidate update.

        The method does not mutate or replace the snapshot.  It is the shadow
        input for a future changed-frontier updater; callers must compare its
        claims with ``IndexedTreeSnapshot.build(root)`` before promotion.
        """

        if not isinstance(root, IRNode):
            raise TypeError("IndexedTreeSnapshot.change_frontier root must be IRNode")
        if root is self.root:
            return SnapshotChangeFrontier(
                before_root_hash=self.root_hash,
                after_root_hash=self.root_hash,
                changed_addresses=(),
                added_addresses=(),
                removed_addresses=(),
                reused_subtree_roots=(self.entries[0].address,),
                changed_ancestor_frontier=(),
            )

        changed: list[LegalAddress] = []
        added: list[LegalAddress] = []
        reused: list[LegalAddress] = []
        new_addresses: set[LegalAddress] = set()
        new_parents: dict[LegalAddress, LegalAddress | None] = {}
        # ``build`` emits entries in deterministic preorder, and the
        # validated subtree-node count therefore gives every immutable
        # subtree a contiguous entry range.  Keep the address→preorder
        # position map once per frontier walk.  The old implementation
        # searched *all* old entries for every reused root; a changed root
        # with many unchanged children consequently turned a linear frontier
        # walk into O(reused_subtrees × old_tree_size).
        entry_positions = {
            entry.address: position
            for position, entry in enumerate(self.entries)
        }

        def visit(
            node: IRNode,
            address: LegalAddress,
            parent: LegalAddress | None,
            sibling_index: int,
            label_ordinal: int,
        ) -> None:
            new_addresses.add(address)
            new_parents[address] = parent
            old_entry = self.by_address.get(address)
            if (
                old_entry is not None
                and old_entry.node is node
                and old_entry.parent == parent
                and old_entry.sibling_index == sibling_index
                and old_entry.label_ordinal == label_ordinal
            ):
                reused.append(address)
                # The traversal intentionally skips immutable descendants;
                # include their exact addresses in the new population so
                # removed-address accounting remains complete.  Preorder
                # ranges are disjoint because visiting a reused root skips
                # all of its descendants, so each reused node is admitted
                # exactly once without a repeated full-list scan.
                start = entry_positions.get(address)
                subtree_count = self.subtree_node_counts.get(address)
                if start is None or subtree_count is None:
                    # This should be unreachable for a validated snapshot;
                    # fail closed if a future constructor violates the
                    # derived-index contract rather than silently under-
                    # accounting removed addresses.
                    raise ValueError(
                        "snapshot frontier cannot locate a reused subtree range"
                    )
                end = start + subtree_count
                if end > len(self.entries):
                    raise ValueError(
                        "snapshot frontier reused subtree range exceeds entries"
                    )
                new_addresses.update(
                    entry.address for entry in self.entries[start:end]
                )
                return

            changed.append(address)
            if old_entry is None:
                added.append(address)
            child_keys = tuple(
                (_kind_str(child.kind), normalized_label_key(child.label))
                for child in node.children
            )
            counts: dict[SnapshotLabelKey, int] = {}
            for key in child_keys:
                counts[key] = (counts[key] if key in counts else 0) + 1
            seen_keys: dict[SnapshotLabelKey, int] = {}
            for index, child in enumerate(node.children):
                key = child_keys[index]
                ordinal = (seen_keys[key] if key in seen_keys else 0) + 1
                seen_keys[key] = ordinal
                child_address = LegalAddress(
                    path=address.path + ((_kind_str(child.kind), child.label or ""),),
                    ordinals=(
                        address.ordinals + ((len(address.path), ordinal),)
                        if counts[key] > 1
                        else address.ordinals
                    ),
                    root=self.root_selector,
                )
                visit(child, child_address, address, index, ordinal)

        root_address = LegalAddress(path=(), root=self.root_selector)
        visit(root, root_address, None, 0, 1)
        removed = [entry.address for entry in self.entries if entry.address not in new_addresses]
        changed_set = set(changed)
        changed_frontier = tuple(
            address
            for address in changed
            if new_parents[address] not in changed_set
        )
        with structural_subtree_hash_cache_scope(max_entries=max(8192, len(self.entries))):
            after_root_hash = structural_subtree_hash(root)
        return SnapshotChangeFrontier(
            before_root_hash=self.root_hash,
            after_root_hash=after_root_hash,
            changed_addresses=tuple(changed),
            added_addresses=tuple(added),
            removed_addresses=tuple(removed),
            reused_subtree_roots=tuple(reused),
            changed_ancestor_frontier=changed_frontier,
        )

__all__ = [
    "IndexedTreeSnapshot",
    "SnapshotLabelKey",
    "SnapshotEntry",
    "SnapshotLookup",
    "SnapshotChangeFrontier",
    "SiblingFacts",
]
