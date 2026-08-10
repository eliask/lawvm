"""Derived indexes for immutable :class:`IRNode` snapshots.

This module is the first, deliberately conservative step toward the indexed
snapshot/proof-transaction plan.  ``IRNode`` remains canonical and all indexes
are rebuildable acceleration state.  Nothing here authorizes an operation or
changes mutation semantics.

The important distinction from the legacy ``tree_ops.find`` helpers is that an
unordinaled address lookup never silently chooses a duplicate.  It returns a
typed ``missing``/``unique``/``ambiguous`` result; an ordinal-bearing
``LegalAddress`` identifies one candidate only when that ordinal exists.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Iterable, Literal, Mapping, TypeAlias

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import (
    _kind_str,
    structural_subtree_hash,
    structural_subtree_hash_cache_scope,
)
from lawvm.core.tree_ops import normalized_label_key


SnapshotPath: TypeAlias = tuple[tuple[str, str], ...]
SnapshotLabelKey: TypeAlias = tuple[str, str]
LookupStatus: TypeAlias = Literal["missing", "unique", "ambiguous"]


@dataclass(frozen=True, slots=True)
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


@dataclass(frozen=True, slots=True)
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
    ) -> "SnapshotLookup":
        """Construct the status from an ordered candidate sequence."""

        values = tuple(candidates)
        if not values:
            return SnapshotLookup("missing")
        if len(values) == 1:
            return SnapshotLookup("unique", values)
        return SnapshotLookup("ambiguous", values)

    @property
    def entry(self) -> SnapshotEntry:
        """Return the unique entry, failing loudly for missing/ambiguous paths."""

        if self.status != "unique":
            raise ValueError(
                f"snapshot lookup is {self.status}; expected unique ({len(self.candidates)} candidates)"
            )
        return self.candidates[0]


@dataclass(frozen=True, slots=True)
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


@dataclass(frozen=True, slots=True)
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
        for field_name in (
            "by_address",
            "by_path",
            "by_kind_label",
            "subtree_hashes",
            "subtree_node_counts",
            "sibling_facts",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, MappingProxyType):
                object.__setattr__(self, field_name, MappingProxyType(dict(value)))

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
                    ordinal = sibling_counts.get(child_key, 0) + 1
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
                self.by_path.get(path, ()), expected_entries, strict=True
            )) != tuple(True for _ in expected_entries)
            for path, expected_entries in expected_path_map.items()
        ):
            raise ValueError("IndexedTreeSnapshot.by_path is inconsistent with entries")
        expected_kind_label_map = {
            key: tuple(values) for key, values in expected_by_kind_label.items()
        }
        if dict(self.by_kind_label) != expected_kind_label_map or any(
            tuple(actual_entry is expected_entry for actual_entry, expected_entry in zip(
                self.by_kind_label.get(key, ()), expected_entries, strict=True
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
                key_counts[key] = key_counts.get(key, 0) + 1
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
    ) -> "IndexedTreeSnapshot":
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
                counts[key] = counts.get(key, 0) + 1
            sibling_facts[address] = SiblingFacts(
                child_count=len(node.children),
                normalized_labels=normalized_labels,
                duplicate_keys=tuple(sorted(key for key, count in counts.items() if count > 1)),
            )

            descendant_count = 1
            seen_keys: dict[tuple[str, str], int] = {}
            for index, child in enumerate(node.children):
                key = (_kind_str(child.kind), normalized_label_key(child.label))
                ordinal = seen_keys.get(key, 0) + 1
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
        """Resolve an address without broadening or duplicate collapsing."""

        # Snapshot entries represent structural nodes, not facet projections.
        # A caller carrying a facet must use the facet-aware owner rather than
        # having this index silently discard that semantic dimension.
        if address.root != self.root_selector or address.special is not None:
            return SnapshotLookup("missing")
        if address.ordinals:
            entry = self.by_address.get(address)
            return SnapshotLookup("missing" if entry is None else "unique", () if entry is None else (entry,))
        return SnapshotLookup.from_candidates(self.by_path.get(address.path, ()))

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
        candidates = self.by_kind_label.get((normalized_kind, normalized_label), ())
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

    def refreshed(self, root: IRNode) -> "IndexedTreeSnapshot":
        """Build a new snapshot for a new immutable root.

        This intentionally rebuilds in v1.  It is the reference/shadow path for
        a later changed-frontier updater; no unproven incremental shortcut is
        smuggled into the first implementation.
        """

        return type(self).build(root, root_selector=self.root_selector)

__all__ = [
    "IndexedTreeSnapshot",
    "SnapshotLabelKey",
    "SnapshotEntry",
    "SnapshotLookup",
    "SiblingFacts",
]
