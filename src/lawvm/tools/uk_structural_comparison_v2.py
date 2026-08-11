"""Rooted, collision-total UK replay/state comparison.

The historical structural reviewer used ``dict[eid] = text`` and then
deleted punctuation, whitespace, physical roots, and container differences.
This module is the typed projection seam for the assurance comparison.  It
does not authorize replay and it deliberately does not know how an operation
was produced.

The comparison key is a rooted :class:`~lawvm.core.ir.LegalAddress` with sparse
ordinals.  Raw ``eId``/``id`` values are retained as witnesses only.  If two
nodes claim the same rooted address, the snapshot records a collision and the
comparison refuses to select one by traversal order.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from enum import StrEnum
import hashlib
from collections.abc import Iterable, Mapping

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.semantic_types import IRNodeKind
from lawvm.uk_legislation.state_coordinate import (
    UKCheckpointCommensurability,
    UKLegalStateCoordinate,
    compare_uk_state_coordinates,
)


UK_COMPARISON_RULE_ID = "uk_comparison_v2.rooted_collision_total"


class UKComparisonDisposition(StrEnum):
    ONLY_REPLAY = "only_replay"
    ONLY_ORACLE = "only_oracle"
    SAME = "same"
    TEXT_DIFF = "text_diff"
    COLLISION = "collision"


@dataclass(frozen=True, slots=True)
class UKComparisonNodeKey:
    """Intrinsic projection identity for one physical UK node."""

    statute_id: str
    address: LegalAddress

    def __post_init__(self) -> None:
        if not self.statute_id:
            raise ValueError(f"{UK_COMPARISON_RULE_ID}: statute_id is required")
        if not isinstance(self.address, LegalAddress):
            raise TypeError(f"{UK_COMPARISON_RULE_ID}: address must be LegalAddress")

    @property
    def root(self) -> str:
        return self.address.root or "body"


@dataclass(frozen=True, slots=True)
class UKNodeSurface:
    """Separated structural/text components for one comparison node."""

    key: UKComparisonNodeKey
    kind: str
    label: str
    raw_eid: str
    heading_text: str
    own_text: str
    table_text: str
    table_cells: tuple["UKTableCellSurface", ...]
    topology_digest: str
    structural_digest: str

    def exact_components(self) -> tuple[str, str, str, str, str]:
        """Return the legally significant exact comparison components."""

        return (
            self.kind,
            self.label,
            self.heading_text,
            self.own_text,
            self.table_text,
        )


@dataclass(frozen=True, slots=True)
class UKTableCellSurface:
    """A table cell with its projection coordinate and layout witnesses.

    Row/column positions are comparison coordinates, not legal identity.  The
    raw row/column attributes are retained as source witnesses when the
    grafter supplied them; they never authorize a replay target.
    """

    table_index: int
    row_index: int
    column_index: int
    kind: str
    text: str
    row_key: str = ""
    column_id: str = ""
    rowspan: str = ""
    colspan: str = ""


@dataclass(frozen=True, slots=True)
class UKComparisonCollision:
    key: UKComparisonNodeKey
    raw_eids: tuple[str, ...]
    node_count: int

    def __post_init__(self) -> None:
        if self.node_count < 2:
            raise ValueError(
                f"{UK_COMPARISON_RULE_ID}: a collision needs at least two nodes"
            )
        if len(self.raw_eids) != self.node_count:
            raise ValueError(
                f"{UK_COMPARISON_RULE_ID}: collision witness count mismatch"
            )


@dataclass(frozen=True, slots=True)
class UKComparisonSnapshot:
    statute_id: str
    nodes: tuple[UKNodeSurface, ...]
    collisions: tuple[UKComparisonCollision, ...]

    def __post_init__(self) -> None:
        if not self.statute_id:
            raise ValueError(f"{UK_COMPARISON_RULE_ID}: snapshot statute_id is required")
        node_keys = tuple(node.key for node in self.nodes)
        if len(set(node_keys)) != len(node_keys):
            raise ValueError(
                f"{UK_COMPARISON_RULE_ID}: snapshot nodes must be collision-free"
            )

    @property
    def by_key(self) -> Mapping[UKComparisonNodeKey, UKNodeSurface]:
        return {node.key: node for node in self.nodes}

    @property
    def collision_keys(self) -> frozenset[UKComparisonNodeKey]:
        return frozenset(collision.key for collision in self.collisions)


@dataclass(frozen=True, slots=True)
class UKComparisonRow:
    key: UKComparisonNodeKey
    disposition: UKComparisonDisposition
    replay: UKNodeSurface | None
    oracle: UKNodeSurface | None
    collision: UKComparisonCollision | None = None


@dataclass(frozen=True, slots=True)
class UKCoordinateComparison:
    """Comparison result guarded by an exact legal-state coordinate."""

    commensurability: UKCheckpointCommensurability
    rows: tuple[UKComparisonRow, ...]

    @property
    def comparable(self) -> bool:
        return not self.commensurability.blocking


def comparison_address_text(address: LegalAddress) -> str:
    """Render a comparison address without dropping sparse occurrence identity."""

    ordinal_by_index = dict(address.ordinals)
    parts: list[str] = []
    for index, (kind, label) in enumerate(address.path):
        ordinal = ordinal_by_index.get(index)
        suffix = f"[{ordinal}]" if ordinal is not None else ""
        parts.append(f"{kind}:{label}{suffix}")
    rendered = "/".join(parts)
    if address.special is not None:
        rendered = f"{rendered}/{address.special.value}"
    if address.root is not None:
        rendered = f"@{address.root} {rendered}"
    return rendered


def _comparison_address_sort_key(address: LegalAddress) -> tuple[object, ...]:
    return (
        address.root or "body",
        tuple(address.path),
        tuple(address.ordinals),
        address.special.value if address.special is not None else "",
    )


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _node_label(node: IRNode) -> str:
    if node.label is not None:
        return node.label
    # A missing label remains visibly missing.  Raw IDs are witnesses, not
    # silently substituted legal addresses.
    return ""


def _raw_eid(node: IRNode) -> str:
    for name in ("eId", "id"):
        value = node.attrs.get(name)
        if isinstance(value, str) and value:
            return value
    return ""


def _child_occurrence_ordinals(children: tuple[IRNode, ...]) -> tuple[tuple[int, int], ...]:
    counts = Counter((child.kind.value, _node_label(child)) for child in children)
    seen: defaultdict[tuple[str, str], int] = defaultdict(int)
    result: list[tuple[int, int]] = []
    for index, child in enumerate(children):
        identity = (child.kind.value, _node_label(child))
        seen[identity] += 1
        if counts[identity] > 1:
            result.append((index, seen[identity]))
    return tuple(result)


def _topology_digest(node: IRNode) -> str:
    digest = hashlib.sha256()

    def visit(current: IRNode) -> None:
        digest.update(current.kind.value.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(_node_label(current).encode("utf-8"))
        digest.update(b"\x00")
        digest.update(str(len(current.children)).encode("ascii"))
        digest.update(b"\x01")
        for child in current.children:
            visit(child)

    visit(node)
    return digest.hexdigest()


def _surface_fields(
    node: IRNode,
) -> tuple[str, str, str, tuple[UKTableCellSurface, ...]]:
    headings: list[str] = []
    table_parts: list[str] = []
    table_cells: list[UKTableCellSurface] = []
    table_index = 0

    def visit(current: IRNode, *, include_table: bool) -> None:
        nonlocal table_index
        if current.kind is IRNodeKind.HEADING:
            headings.append(current.text)
        if current.kind is IRNodeKind.TABLE:
            current_table_index = table_index
            table_index += 1
            for row_index, row in enumerate(current.children):
                if row.kind is not IRNodeKind.ROW:
                    continue
                for column_index, cell in enumerate(row.children):
                    if cell.kind not in {
                        IRNodeKind.CELL,
                        IRNodeKind.HEADER_CELL,
                    }:
                        continue
                    table_cells.append(
                        UKTableCellSurface(
                            table_index=current_table_index,
                            row_index=row_index,
                            column_index=column_index,
                            kind=cell.kind.value,
                            text=cell.text,
                            row_key=_text(cell.attrs.get("row_key")),
                            column_id=_text(cell.attrs.get("column_id")),
                            rowspan=_text(cell.attrs.get("rowspan")),
                            colspan=_text(cell.attrs.get("colspan")),
                        )
                    )
        if include_table and current.kind in {
            IRNodeKind.CELL,
            IRNodeKind.HEADER_CELL,
        }:
            table_parts.append(current.text)
        for child in current.children:
            visit(child, include_table=include_table or current.kind is IRNodeKind.TABLE)

    for child in node.children:
        visit(child, include_table=False)
    return " ".join(headings), node.text, " ".join(table_parts), tuple(table_cells)


def _iter_rooted_nodes(
    root: IRNode,
    *,
    root_name: str,
    parent_path: tuple[tuple[str, str], ...] = (),
    parent_ordinals: tuple[tuple[int, int], ...] = (),
) -> Iterable[tuple[IRNode, LegalAddress]]:
    """Yield each node with a stable rooted, ordinal-aware address."""

    address = LegalAddress(
        path=parent_path,
        ordinals=parent_ordinals,
        root=root_name,
    )
    yield root, address

    child_ordinals = _child_occurrence_ordinals(root.children)
    for index, child in enumerate(root.children):
        child_path = (*parent_path, (child.kind.value, _node_label(child)))
        # The child ordinal is relative to its parent and therefore shifts by
        # one path element when nested below an already-ordinal address.
        ordinal_at_child = next(
            (ordinal for child_index, ordinal in child_ordinals if child_index == index),
            None,
        )
        child_ordinals_full = tuple(parent_ordinals)
        if ordinal_at_child is not None:
            child_ordinals_full = (*child_ordinals_full, (len(child_path) - 1, ordinal_at_child))
        yield from _iter_rooted_nodes(
            child,
            root_name=root_name,
            parent_path=child_path,
            parent_ordinals=child_ordinals_full,
        )


def _surface_for_node(
    statute_id: str,
    node: IRNode,
    address: LegalAddress,
) -> UKNodeSurface:
    heading_text, own_text, table_text, table_cells = _surface_fields(node)
    return UKNodeSurface(
        key=UKComparisonNodeKey(statute_id=statute_id, address=address),
        kind=node.kind.value,
        label=_node_label(node),
        raw_eid=_raw_eid(node),
        heading_text=heading_text,
        own_text=own_text,
        table_text=table_text,
        table_cells=table_cells,
        topology_digest=_topology_digest(node),
        structural_digest=structural_subtree_hash(node),
    )


def snapshot_from_ir(statute: IRStatute) -> UKComparisonSnapshot:
    """Build a collision-total rooted snapshot from one immutable IR statute."""

    candidates: list[UKNodeSurface] = []
    for node, address in _iter_rooted_nodes(
        statute.body,
        root_name="body",
    ):
        candidates.append(_surface_for_node(statute.statute_id, node, address))
    for supplement in statute.supplements:
        # A schedule/annex is a real root node in the supplements compartment,
        # not an anonymous container.  Its legal address therefore starts with
        # its own kind/label (``schedule:1``), matching replay targets and
        # preserving duplicate-label collisions at that rooted path.  Body is
        # the sole synthetic statute root and intentionally remains at ``()``.
        supplement_path = ((supplement.kind.value, _node_label(supplement)),)
        for node, address in _iter_rooted_nodes(
            supplement,
            root_name="supplements",
            parent_path=supplement_path,
        ):
            candidates.append(_surface_for_node(statute.statute_id, node, address))

    by_key: dict[UKComparisonNodeKey, list[UKNodeSurface]] = defaultdict(list)
    for candidate in candidates:
        by_key[candidate.key].append(candidate)

    collisions: list[UKComparisonCollision] = []
    nodes: list[UKNodeSurface] = []
    for key, members in by_key.items():
        if len(members) > 1:
            collisions.append(
                UKComparisonCollision(
                    key=key,
                    raw_eids=tuple(member.raw_eid for member in members),
                    node_count=len(members),
                )
            )
        else:
            nodes.append(members[0])

    # Keep the collision itself as evidence, never one arbitrary member.
    return UKComparisonSnapshot(
        statute_id=statute.statute_id,
        nodes=tuple(
            sorted(
                nodes,
                key=lambda node: (
                    _comparison_address_sort_key(node.key.address),
                    node.raw_eid,
                ),
            )
        ),
        collisions=tuple(
            sorted(
                collisions,
                key=lambda collision: _comparison_address_sort_key(
                    collision.key.address
                ),
            )
        ),
    )


def _surface_equal(replay: UKNodeSurface, oracle: UKNodeSurface) -> bool:
    return (
        replay.exact_components() == oracle.exact_components()
        and replay.table_cells == oracle.table_cells
        and replay.topology_digest == oracle.topology_digest
    )


def compare_snapshots(
    replay: UKComparisonSnapshot,
    oracle: UKComparisonSnapshot,
) -> tuple[UKComparisonRow, ...]:
    """Compare rooted snapshots without normalization or first-wins lookup."""

    if replay.statute_id != oracle.statute_id:
        raise ValueError(
            f"{UK_COMPARISON_RULE_ID}: snapshots must name the same statute"
        )
    replay_map = replay.by_key
    oracle_map = oracle.by_key
    all_keys = set(replay_map) | set(oracle_map) | replay.collision_keys | oracle.collision_keys
    rows: list[UKComparisonRow] = []
    replay_collisions = {collision.key: collision for collision in replay.collisions}
    oracle_collisions = {collision.key: collision for collision in oracle.collisions}
    for key in sorted(
        all_keys,
        key=lambda item: _comparison_address_sort_key(item.address),
    ):
        collision = replay_collisions.get(key) or oracle_collisions.get(key)
        if collision is not None:
            rows.append(
                UKComparisonRow(
                    key=key,
                    disposition=UKComparisonDisposition.COLLISION,
                    replay=replay_map.get(key),
                    oracle=oracle_map.get(key),
                    collision=collision,
                )
            )
            continue
        replay_node = replay_map.get(key)
        oracle_node = oracle_map.get(key)
        if replay_node is None:
            disposition = UKComparisonDisposition.ONLY_ORACLE
        elif oracle_node is None:
            disposition = UKComparisonDisposition.ONLY_REPLAY
        elif _surface_equal(replay_node, oracle_node):
            disposition = UKComparisonDisposition.SAME
        else:
            disposition = UKComparisonDisposition.TEXT_DIFF
        rows.append(
            UKComparisonRow(
                key=key,
                disposition=disposition,
                replay=replay_node,
                oracle=oracle_node,
            )
        )
    return tuple(rows)


def compare_snapshots_at_coordinate(
    replay: UKComparisonSnapshot,
    oracle: UKComparisonSnapshot,
    *,
    replay_coordinate: UKLegalStateCoordinate,
    oracle_coordinate: UKLegalStateCoordinate,
) -> UKCoordinateComparison:
    """Refuse rooted text comparison until coordinates are commensurate."""

    commensurability = compare_uk_state_coordinates(
        replay_coordinate,
        oracle_coordinate,
    )
    if commensurability.blocking:
        return UKCoordinateComparison(commensurability=commensurability, rows=())
    return UKCoordinateComparison(
        commensurability=commensurability,
        rows=compare_snapshots(replay, oracle),
    )


def comparison_counts(rows: Iterable[UKComparisonRow]) -> Mapping[UKComparisonDisposition, int]:
    counts: Counter[UKComparisonDisposition] = Counter(row.disposition for row in rows)
    return {disposition: counts.get(disposition, 0) for disposition in UKComparisonDisposition}
