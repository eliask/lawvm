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
import re
import unicodedata

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import IRNodeKind
from lawvm.uk_legislation.state_coordinate import (
    UKCheckpointCommensurability,
    UKCheckpointCommensurabilityStatus,
    UKLegalStateCoordinate,
    compare_uk_state_coordinates,
)


UK_COMPARISON_RULE_ID = "uk_comparison_v2.rooted_collision_total"
UK_COMPARISON_EXACT_PROFILE_RULE_ID = "uk_comparison_v2.profile.exact"
UK_COMPARISON_CANONICAL_PROFILE_RULE_ID = "uk_comparison_v2.profile.canonical_text_state"
UK_COMPARISON_PRESENTATION_PROFILE_RULE_ID = (
    "uk_comparison_v2.profile.presentation_inspection"
)


class UKComparisonDisposition(StrEnum):
    ONLY_REPLAY = "only_replay"
    ONLY_ORACLE = "only_oracle"
    SAME = "same"
    TEXT_DIFF = "text_diff"
    COLLISION = "collision"


class UKComparisonProfile(StrEnum):
    """Named comparison policies; only ``EXACT`` is assurance-safe by default.

    ``CANONICAL_TEXT_STATE`` applies only the proved transport-level text
    canonicalization (Unicode NFC and line-ending normalization).  It does not
    alter punctuation, spacing, labels, topology, or table layout witnesses.
    ``PRESENTATION_INSPECTION`` is an explicitly diagnostic projection that may
    collapse punctuation/whitespace; callers must not use it to authorize a
    legal-state conclusion.
    """

    EXACT = "exact"
    CANONICAL_TEXT_STATE = "canonical_text_state"
    PRESENTATION_INSPECTION = "presentation_inspection"

    @property
    def rule_id(self) -> str:
        """Stable evidence/rule identifier for the selected profile."""

        if self is UKComparisonProfile.EXACT:
            return UK_COMPARISON_EXACT_PROFILE_RULE_ID
        if self is UKComparisonProfile.CANONICAL_TEXT_STATE:
            return UK_COMPARISON_CANONICAL_PROFILE_RULE_ID
        if self is UKComparisonProfile.PRESENTATION_INSPECTION:
            return UK_COMPARISON_PRESENTATION_PROFILE_RULE_ID
        raise ValueError(f"{UK_COMPARISON_RULE_ID}: unknown comparison profile {self!r}")


@dataclass(frozen=True, slots=True)
class UKComparisonNodeKey:
    """Intrinsic projection identity for one physical UK node."""

    statute_id: str
    address: LegalAddress

    def __post_init__(self) -> None:
        if type(self.statute_id) is not str:
            raise TypeError(f"{UK_COMPARISON_RULE_ID}: statute_id must be text")
        if not self.statute_id.strip():
            raise ValueError(f"{UK_COMPARISON_RULE_ID}: statute_id is required")
        if type(self.address) is not LegalAddress:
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
    # Transparent UK wrappers (for example an unlabeled ``p1group``) do not
    # have an intrinsic label of their own.  This projection-only token keeps
    # comparison identity stable when a source operation inserts a sibling
    # wrapper and therefore shifts the physical occurrence ordinal.  It is
    # never serialized as a LegalAddress and never authorizes replay.
    identity_token: str = ""

    def __post_init__(self) -> None:
        if type(self.key) is not UKComparisonNodeKey:
            raise TypeError(f"{UK_COMPARISON_RULE_ID}: surface key must be UKComparisonNodeKey")
        for field_name, value in (
            ("kind", self.kind),
            ("label", self.label),
            ("raw_eid", self.raw_eid),
            ("heading_text", self.heading_text),
            ("own_text", self.own_text),
            ("table_text", self.table_text),
            ("topology_digest", self.topology_digest),
            ("structural_digest", self.structural_digest),
            ("identity_token", self.identity_token),
        ):
            if type(value) is not str:
                raise TypeError(f"{UK_COMPARISON_RULE_ID}: surface {field_name} must be text")
        if type(self.table_cells) is not tuple or any(
            type(cell) is not UKTableCellSurface for cell in self.table_cells
        ):
            raise TypeError(
                f"{UK_COMPARISON_RULE_ID}: surface table_cells must be typed tuple"
            )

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

    def __post_init__(self) -> None:
        for field_name, value in (
            ("table_index", self.table_index),
            ("row_index", self.row_index),
            ("column_index", self.column_index),
        ):
            if type(value) is not int or value < 0:
                raise ValueError(
                    f"{UK_COMPARISON_RULE_ID}: table cell {field_name} must be non-negative integer"
                )
        for field_name, value in (
            ("kind", self.kind),
            ("text", self.text),
            ("row_key", self.row_key),
            ("column_id", self.column_id),
            ("rowspan", self.rowspan),
            ("colspan", self.colspan),
        ):
            if type(value) is not str:
                raise TypeError(
                    f"{UK_COMPARISON_RULE_ID}: table cell {field_name} must be text"
                )


@dataclass(frozen=True, slots=True)
class UKComparisonCollision:
    key: UKComparisonNodeKey
    raw_eids: tuple[str, ...]
    node_count: int

    def __post_init__(self) -> None:
        if type(self.key) is not UKComparisonNodeKey:
            raise TypeError(f"{UK_COMPARISON_RULE_ID}: collision key must be UKComparisonNodeKey")
        if type(self.raw_eids) is not tuple or any(
            type(raw_eid) is not str for raw_eid in self.raw_eids
        ):
            raise TypeError(f"{UK_COMPARISON_RULE_ID}: collision raw_eids must be text tuple")
        if type(self.node_count) is not int or self.node_count < 2:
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
        if type(self.statute_id) is not str:
            raise TypeError(f"{UK_COMPARISON_RULE_ID}: snapshot statute_id must be text")
        if not self.statute_id.strip():
            raise ValueError(f"{UK_COMPARISON_RULE_ID}: snapshot statute_id is required")
        if type(self.nodes) is not tuple:
            raise TypeError(f"{UK_COMPARISON_RULE_ID}: snapshot nodes must be a tuple")
        if type(self.collisions) is not tuple:
            raise TypeError(f"{UK_COMPARISON_RULE_ID}: snapshot collisions must be a tuple")
        nodes = self.nodes
        collisions = self.collisions
        if any(type(node) is not UKNodeSurface for node in nodes):
            raise TypeError(
                f"{UK_COMPARISON_RULE_ID}: snapshot nodes must be UKNodeSurface values"
            )
        if any(type(collision) is not UKComparisonCollision for collision in collisions):
            raise TypeError(
                f"{UK_COMPARISON_RULE_ID}: snapshot collisions must be UKComparisonCollision values"
            )
        object.__setattr__(self, "nodes", nodes)
        object.__setattr__(self, "collisions", collisions)
        node_keys = tuple(node.key for node in self.nodes)
        if any(key.statute_id != self.statute_id for key in node_keys):
            raise ValueError(
                f"{UK_COMPARISON_RULE_ID}: snapshot node belongs to a different statute"
            )
        if len(set(node_keys)) != len(node_keys):
            raise ValueError(
                f"{UK_COMPARISON_RULE_ID}: snapshot nodes must be collision-free"
            )
        collision_keys = tuple(collision.key for collision in self.collisions)
        if any(key.statute_id != self.statute_id for key in collision_keys):
            raise ValueError(
                f"{UK_COMPARISON_RULE_ID}: snapshot collision belongs to a different statute"
            )
        if len(set(collision_keys)) != len(collision_keys):
            raise ValueError(
                f"{UK_COMPARISON_RULE_ID}: snapshot collision keys must be unique"
            )
        if set(node_keys) & set(collision_keys):
            raise ValueError(
                f"{UK_COMPARISON_RULE_ID}: a collision key cannot also be a snapshot node"
            )
        identity_tokens = tuple(
            node.identity_token for node in self.nodes if node.identity_token
        )
        if len(set(identity_tokens)) != len(identity_tokens):
            raise ValueError(
                f"{UK_COMPARISON_RULE_ID}: snapshot identity tokens must be collision-free"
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
    profile: UKComparisonProfile = UKComparisonProfile.EXACT
    # Collision rows retain the number of physical members on each side.
    # ``replay``/``oracle`` are intentionally empty for a collision: selecting
    # one member would violate the collision-total contract.  These typed
    # cardinalities keep the omitted members in the downstream universe
    # account without turning a collision representative into legal identity.
    replay_collision_count: int = 0
    oracle_collision_count: int = 0

    def __post_init__(self) -> None:
        if type(self.key) is not UKComparisonNodeKey:
            raise TypeError(f"{UK_COMPARISON_RULE_ID}: row key must be UKComparisonNodeKey")
        if type(self.disposition) is not UKComparisonDisposition:
            raise TypeError(
                f"{UK_COMPARISON_RULE_ID}: row disposition must be UKComparisonDisposition"
            )
        if type(self.profile) is not UKComparisonProfile:
            raise TypeError(
                f"{UK_COMPARISON_RULE_ID}: row profile must be UKComparisonProfile"
            )
        for field_name, surface in (("replay", self.replay), ("oracle", self.oracle)):
            if surface is not None and type(surface) is not UKNodeSurface:
                raise TypeError(
                    f"{UK_COMPARISON_RULE_ID}: row {field_name} must be UKNodeSurface"
                )
            if surface is not None and surface.key.statute_id != self.key.statute_id:
                raise ValueError(
                    f"{UK_COMPARISON_RULE_ID}: row {field_name} has a different statute"
                )
        if type(self.replay_collision_count) is not int or self.replay_collision_count < 0:
            raise ValueError("replay_collision_count must be a non-negative integer")
        if type(self.oracle_collision_count) is not int or self.oracle_collision_count < 0:
            raise ValueError("oracle_collision_count must be a non-negative integer")
        if self.disposition is UKComparisonDisposition.COLLISION:
            if type(self.collision) is not UKComparisonCollision:
                raise TypeError(
                    f"{UK_COMPARISON_RULE_ID}: collision rows require a collision witness"
                )
            if self.collision.key != self.key:
                raise ValueError(
                    f"{UK_COMPARISON_RULE_ID}: collision witness key must equal row key"
                )
            if self.replay is not None or self.oracle is not None:
                raise ValueError(
                    f"{UK_COMPARISON_RULE_ID}: collision rows must not select a surface"
                )
            if (
                self.replay_collision_count + self.oracle_collision_count
                != self.collision.node_count
            ):
                raise ValueError(
                    f"{UK_COMPARISON_RULE_ID}: collision cardinalities must conserve members"
                )
            return
        if self.collision is not None:
            raise ValueError(
                f"{UK_COMPARISON_RULE_ID}: non-collision rows cannot carry a collision witness"
            )
        if self.replay_collision_count or self.oracle_collision_count:
            raise ValueError(
                "collision cardinalities are only valid on collision rows"
            )
        expected_presence = {
            UKComparisonDisposition.ONLY_REPLAY: (True, False),
            UKComparisonDisposition.ONLY_ORACLE: (False, True),
            UKComparisonDisposition.SAME: (True, True),
            UKComparisonDisposition.TEXT_DIFF: (True, True),
        }[self.disposition]
        if (self.replay is not None, self.oracle is not None) != expected_presence:
            raise ValueError(
                f"{UK_COMPARISON_RULE_ID}: row surfaces do not match disposition"
            )


@dataclass(frozen=True, slots=True)
class UKCoordinateComparison:
    """Comparison result guarded by an exact legal-state coordinate."""

    commensurability: UKCheckpointCommensurability
    rows: tuple[UKComparisonRow, ...]
    profile: UKComparisonProfile = UKComparisonProfile.EXACT

    def __post_init__(self) -> None:
        if type(self.commensurability) is not UKCheckpointCommensurability:
            raise TypeError(
                f"{UK_COMPARISON_RULE_ID}: coordinate comparison requires commensurability"
            )
        if type(self.rows) is not tuple or any(
            type(row) is not UKComparisonRow for row in self.rows
        ):
            raise TypeError(
                f"{UK_COMPARISON_RULE_ID}: coordinate comparison rows must be typed tuple"
            )
        if type(self.profile) is not UKComparisonProfile:
            raise TypeError(
                f"{UK_COMPARISON_RULE_ID}: coordinate comparison profile must be UKComparisonProfile"
            )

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


def _stable_descendant_anchor(node: IRNode) -> str:
    """Return the first named descendant anchor for an unlabeled wrapper.

    UK's XML-to-IR waist contains transparent wrappers with no label or eId.
    Their positional ordinal is not an identity: inserting a new sibling would
    shift every later wrapper and manufacture only-replay/only-oracle rows.
    A nearest named descendant (kind + label, or a raw id when no label exists)
    is a conservative projection witness for those wrappers.  If two wrappers
    share the same anchor, the snapshot remains collision-blocked rather than
    selecting by traversal order.
    """

    # A transparent crossheading often owns its human heading in ``text``
    # while all structural children are unlabeled wrappers.  Use a bounded,
    # punctuation-insensitive witness so a presentation-only heading change
    # still joins to one comparison row and remains a text difference.
    if node.text:
        normalized = re.sub(r"[^a-z0-9]+", "", node.text.casefold())
        if normalized:
            return f"{node.kind.value}:text:{hashlib.sha256(normalized.encode('utf-8')).hexdigest()[:16]}"

    pending = list(node.children)
    while pending:
        current = pending.pop(0)
        label = _node_label(current)
        if label:
            return f"{current.kind.value}:{label}"
        raw_eid = _raw_eid(current)
        if raw_eid:
            return f"{current.kind.value}:eid:{raw_eid}"
        pending.extend(current.children)
    return ""


def _identity_segment(node: IRNode, ordinal: int | None) -> str:
    """Build one stable comparison segment without changing legal addresses."""

    kind = node.kind.value
    label = _node_label(node)
    if label:
        if ordinal is not None:
            return f"{kind}:{label}#occ:{ordinal}"
        return f"{kind}:{label}"
    anchor = _stable_descendant_anchor(node)
    if anchor:
        return f"{kind}#anchor:{anchor}"
    if ordinal is not None:
        return f"{kind}#occ:{ordinal}"
    return kind


_TRANSPARENT_IDENTITY_WRAPPERS = frozenset(
    {
        IRNodeKind.P1GROUP,
        IRNodeKind.PGROUP,
    }
)


def _address_identity_token(address: LegalAddress) -> str:
    """Fallback identity for caller-constructed surfaces without a token."""

    return repr(
        (
            address.root or "body",
            address.path,
            address.ordinals,
            address.special.value if address.special is not None else "",
        )
    )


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
    identity_path: tuple[str, ...] = (),
    descendant_identity_path: tuple[str, ...] = (),
) -> Iterable[tuple[IRNode, LegalAddress, str]]:
    """Yield each node with address and a stable comparison identity witness.

    ``LegalAddress`` remains the physical rooted coordinate used by the rest
    of the evidence pipeline.  ``identity_token`` is an additional comparison
    projection only: transparent wrappers use a named descendant anchor rather
    than their shifting sibling ordinal.  Keeping the two values separate is
    important because comparison must not mint a replay target from a
    presentation identity.
    """

    address = LegalAddress(
        path=parent_path,
        ordinals=parent_ordinals,
        root=root_name,
    )
    identity_token = f"{root_name}/{'/'.join(identity_path)}" if identity_path else root_name
    yield root, address, identity_token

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
        child_identity_path = (
            *descendant_identity_path,
            _identity_segment(child, ordinal_at_child),
        )
        if child.kind in _TRANSPARENT_IDENTITY_WRAPPERS and not _node_label(child):
            # Keep the wrapper's own anchor as a comparison subject, but do
            # not make every named descendant depend on that wrapper's
            # physical placement.  This is what lets an inserted section move
            # from one anonymous p1group to another without manufacturing a
            # second section identity.
            child_descendant_identity_path = descendant_identity_path
        else:
            child_descendant_identity_path = child_identity_path
        yield from _iter_rooted_nodes(
            child,
            root_name=root_name,
            parent_path=child_path,
            parent_ordinals=child_ordinals_full,
            identity_path=child_identity_path,
            descendant_identity_path=child_descendant_identity_path,
        )


def _surface_for_node(
    statute_id: str,
    node: IRNode,
    address: LegalAddress,
    identity_token: str,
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
        identity_token=identity_token,
    )


def snapshot_from_ir(statute: IRStatute) -> UKComparisonSnapshot:
    """Build a collision-total rooted snapshot from one immutable IR statute."""

    candidates: list[UKNodeSurface] = []
    for node, address, identity_token in _iter_rooted_nodes(
        statute.body,
        root_name="body",
    ):
        candidates.append(
            _surface_for_node(statute.statute_id, node, address, identity_token)
        )
    for supplement in statute.supplements:
        # A schedule/annex is a real root node in the supplements compartment,
        # not an anonymous container.  Its legal address therefore starts with
        # its own kind/label (``schedule:1``), matching replay targets and
        # preserving duplicate-label collisions at that rooted path.  Body is
        # the sole synthetic statute root and intentionally remains at ``()``.
        supplement_label = _node_label(supplement)
        supplement_path = ((supplement.kind.value, supplement_label),)
        supplement_identity = _identity_segment(supplement, None)
        for node, address, identity_token in _iter_rooted_nodes(
            supplement,
            root_name="supplements",
            parent_path=supplement_path,
            identity_path=(supplement_identity,),
            descendant_identity_path=(supplement_identity,),
        ):
            candidates.append(
                _surface_for_node(statute.statute_id, node, address, identity_token)
            )

    by_key: dict[UKComparisonNodeKey, list[UKNodeSurface]] = defaultdict(list)
    for candidate in candidates:
        by_key[candidate.key].append(candidate)

    collisions: list[UKComparisonCollision] = []
    non_colliding_nodes: list[UKNodeSurface] = []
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
            non_colliding_nodes.append(members[0])

    # A transparent wrapper can have a different physical ordinal after an
    # insertion while retaining the same named descendant anchor.  Treat a
    # repeated stable token as a collision, never as an arbitrary first/last
    # winner.  This is separate from the LegalAddress collision above because
    # the two physical addresses may differ while their comparison identity is
    # still ambiguous.
    by_identity: dict[str, list[UKNodeSurface]] = defaultdict(list)
    for candidate in non_colliding_nodes:
        token = candidate.identity_token or _address_identity_token(candidate.key.address)
        by_identity[token].append(candidate)
    nodes: list[UKNodeSurface] = []
    for token, members in by_identity.items():
        if len(members) > 1:
            collisions.append(
                UKComparisonCollision(
                    key=members[0].key,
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


_PRESENTATION_WHITESPACE_RE = compile_classifier_regex(
    r"\s+",
    classifier_id="uk.comparison_v2.presentation_whitespace",
    enable_prefilter=False,
)


def _canonical_text(value: str) -> str:
    """Apply only transport-level canonicalization proved safe for text."""

    return unicodedata.normalize("NFC", value).replace("\r\n", "\n").replace("\r", "\n")


def _presentation_text(value: str) -> str:
    """Return a diagnostic-only editorial projection of text.

    This deliberately drops punctuation and folds whitespace only in the
    presentation profile.  The result is never stored on a legal node and
    never changes the default exact comparison.
    """

    canonical = _canonical_text(value)
    without_punctuation = "".join(
        character
        for character in canonical
        if not unicodedata.category(character).startswith("P")
    )
    return _PRESENTATION_WHITESPACE_RE.sub(" ", without_punctuation).strip()


def _profile_text(value: str, profile: UKComparisonProfile) -> str:
    if profile is UKComparisonProfile.EXACT:
        return value
    if profile is UKComparisonProfile.CANONICAL_TEXT_STATE:
        return _canonical_text(value)
    if profile is UKComparisonProfile.PRESENTATION_INSPECTION:
        return _presentation_text(value)
    raise ValueError(f"{UK_COMPARISON_RULE_ID}: unknown comparison profile {profile!r}")


def _surface_equal(
    replay: UKNodeSurface,
    oracle: UKNodeSurface,
    *,
    profile: UKComparisonProfile,
) -> bool:
    replay_components = replay.exact_components()
    oracle_components = oracle.exact_components()
    if profile is UKComparisonProfile.EXACT:
        components_equal = replay_components == oracle_components
    else:
        components_equal = all(
            _profile_text(left, profile) == _profile_text(right, profile)
            for left, right in zip(replay_components, oracle_components, strict=True)
        )
    if not components_equal or replay.topology_digest != oracle.topology_digest:
        return False
    if profile is UKComparisonProfile.EXACT:
        return replay.table_cells == oracle.table_cells
    if len(replay.table_cells) != len(oracle.table_cells):
        return False
    return all(
        left.table_index == right.table_index
        and left.row_index == right.row_index
        and left.column_index == right.column_index
        and left.kind == right.kind
        and _profile_text(left.text, profile) == _profile_text(right.text, profile)
        and left.row_key == right.row_key
        and left.column_id == right.column_id
        and left.rowspan == right.rowspan
        and left.colspan == right.colspan
        for left, right in zip(replay.table_cells, oracle.table_cells, strict=True)
    )


def compare_snapshots(
    replay: UKComparisonSnapshot,
    oracle: UKComparisonSnapshot,
    *,
    profile: UKComparisonProfile = UKComparisonProfile.EXACT,
) -> tuple[UKComparisonRow, ...]:
    """Compare rooted snapshots under one named, non-authorizing profile."""

    if replay.statute_id != oracle.statute_id:
        raise ValueError(
            f"{UK_COMPARISON_RULE_ID}: snapshots must name the same statute"
        )
    replay_map = replay.by_key
    oracle_map = oracle.by_key
    rows: list[UKComparisonRow] = []
    replay_collisions = {collision.key: collision for collision in replay.collisions}
    oracle_collisions = {collision.key: collision for collision in oracle.collisions}
    collision_keys = set(replay_collisions) | set(oracle_collisions)
    for key in sorted(
        collision_keys,
        key=lambda item: _comparison_address_sort_key(item.address),
    ):
        replay_collision = replay_collisions.get(key)
        oracle_collision = oracle_collisions.get(key)
        # A key may be ambiguous on only one side while the other snapshot
        # contains one ordinary surface at that coordinate.  That counterpart
        # is still part of the compared node universe, but it must not be
        # selected into a collision row: doing so violates the row carrier's
        # collision invariant and, in production, raised before the account
        # could conserve the statute.  Count one counterpart on a non-collision
        # side and aggregate all raw-EID witnesses into one collision record.
        replay_surface = replay_map.get(key)
        oracle_surface = oracle_map.get(key)
        replay_collision_count = (
            replay_collision.node_count
            if replay_collision is not None
            else 1
            if replay_surface is not None
            else 0
        )
        oracle_collision_count = (
            oracle_collision.node_count
            if oracle_collision is not None
            else 1
            if oracle_surface is not None
            else 0
        )
        replay_witnesses = (
            replay_collision.raw_eids
            if replay_collision is not None
            else (replay_surface.raw_eid,)
            if replay_surface is not None
            else ()
        )
        oracle_witnesses = (
            oracle_collision.raw_eids
            if oracle_collision is not None
            else (oracle_surface.raw_eid,)
            if oracle_surface is not None
            else ()
        )
        raw_eids = (*replay_witnesses, *oracle_witnesses)
        collision = UKComparisonCollision(
            key=key,
            raw_eids=raw_eids,
            node_count=replay_collision_count + oracle_collision_count,
        )
        rows.append(
            UKComparisonRow(
                key=key,
                disposition=UKComparisonDisposition.COLLISION,
                replay=None,
                oracle=None,
                collision=collision,
                profile=profile,
                replay_collision_count=replay_collision_count,
                oracle_collision_count=oracle_collision_count,
            )
        )

    def _identity_map(
        snapshot: UKComparisonSnapshot,
    ) -> dict[str, UKNodeSurface]:
        return {
            node.identity_token or _address_identity_token(node.key.address): node
            for node in snapshot.nodes
            if node.key not in collision_keys
        }

    replay_identity = _identity_map(replay)
    oracle_identity = _identity_map(oracle)
    all_identity_tokens = set(replay_identity) | set(oracle_identity)
    unmatched_replay: list[UKNodeSurface] = []
    unmatched_oracle: list[UKNodeSurface] = []
    for identity_token in sorted(all_identity_tokens):
        replay_node = replay_identity.get(identity_token)
        oracle_node = oracle_identity.get(identity_token)
        if replay_node is None:
            if oracle_node is not None:
                unmatched_oracle.append(oracle_node)
            continue
        elif oracle_node is None:
            unmatched_replay.append(replay_node)
            continue
        elif _surface_equal(replay_node, oracle_node, profile=profile):
            disposition = UKComparisonDisposition.SAME
        else:
            disposition = UKComparisonDisposition.TEXT_DIFF
        if replay_node is not None:
            row_key = replay_node.key
        else:
            if oracle_node is None:  # defensive; the token came from one map
                raise AssertionError(
                    f"{UK_COMPARISON_RULE_ID}: identity token has no surface"
                )
            row_key = oracle_node.key
        rows.append(
            UKComparisonRow(
                # Preserve the replay physical coordinate when both sides
                # match.  For one-sided rows the surviving side is the only
                # defensible subject.  The stable token is an internal
                # comparison join; no address is rebuilt from it.
                key=row_key,
                disposition=disposition,
                replay=replay_node,
                oracle=oracle_node,
                profile=profile,
            )
        )

    # If a transparent wrapper's own anchor changes but its physical address
    # remains exact, pair those two surfaces here.  This keeps the wrapper as
    # a typed text/topology difference rather than producing duplicate rows at
    # one address.  It is deliberately exact-address-only: no nearby or
    # descendant search is allowed to widen comparison identity.
    replay_by_address = {node.key.address: node for node in unmatched_replay}
    oracle_by_address = {node.key.address: node for node in unmatched_oracle}
    for address in sorted(
        set(replay_by_address) & set(oracle_by_address),
        key=_comparison_address_sort_key,
    ):
        replay_node = replay_by_address.pop(address)
        oracle_node = oracle_by_address.pop(address)
        disposition = (
            UKComparisonDisposition.SAME
            if _surface_equal(replay_node, oracle_node, profile=profile)
            else UKComparisonDisposition.TEXT_DIFF
        )
        rows.append(
            UKComparisonRow(
                key=replay_node.key,
                disposition=disposition,
                replay=replay_node,
                oracle=oracle_node,
                profile=profile,
            )
        )

    for replay_node in replay_by_address.values():
        rows.append(
            UKComparisonRow(
                key=replay_node.key,
                disposition=UKComparisonDisposition.ONLY_REPLAY,
                replay=replay_node,
                oracle=None,
                profile=profile,
            )
        )
    for oracle_node in oracle_by_address.values():
        rows.append(
            UKComparisonRow(
                key=oracle_node.key,
                disposition=UKComparisonDisposition.ONLY_ORACLE,
                replay=None,
                oracle=oracle_node,
                profile=profile,
            )
        )
    # A stable identity join can still leave two different projection tokens
    # claiming one exact physical address (typically a transparent wrapper
    # whose anchor changed).  Preserve that ambiguity as one collision row;
    # never emit duplicate keyed rows or let a downstream account choose one.
    by_address: dict[LegalAddress, list[UKComparisonRow]] = defaultdict(list)
    for row in rows:
        by_address[row.key.address].append(row)
    total_rows: list[UKComparisonRow] = []
    for address, address_rows in by_address.items():
        if len(address_rows) == 1:
            total_rows.append(address_rows[0])
            continue
        raw_eids = [
            raw_eid
            for row in address_rows
            for raw_eid in (
                row.collision.raw_eids
                if row.collision is not None
                else tuple(
                    surface.raw_eid
                    for surface in (row.replay, row.oracle)
                    if surface is not None
                )
            )
        ]
        replay_collision_count = sum(
            row.replay_collision_count for row in address_rows
        ) + sum(1 for row in address_rows if row.replay is not None)
        oracle_collision_count = sum(
            row.oracle_collision_count for row in address_rows
        ) + sum(1 for row in address_rows if row.oracle is not None)
        total_collision_count = replay_collision_count + oracle_collision_count
        raw_eids = (raw_eids + [""] * total_collision_count)[:total_collision_count]
        total_rows.append(
            UKComparisonRow(
                key=address_rows[0].key,
                disposition=UKComparisonDisposition.COLLISION,
                replay=None,
                oracle=None,
                collision=UKComparisonCollision(
                    key=address_rows[0].key,
                    raw_eids=tuple(raw_eids),
                    node_count=total_collision_count,
                ),
                profile=profile,
                replay_collision_count=replay_collision_count,
                oracle_collision_count=oracle_collision_count,
            )
        )
    return tuple(
        sorted(
            total_rows,
            key=lambda row: _comparison_address_sort_key(row.key.address),
        )
    )


def compare_snapshots_at_coordinate(
    replay: UKComparisonSnapshot,
    oracle: UKComparisonSnapshot,
    *,
    replay_coordinate: UKLegalStateCoordinate,
    oracle_coordinate: UKLegalStateCoordinate,
    profile: UKComparisonProfile = UKComparisonProfile.EXACT,
) -> UKCoordinateComparison:
    """Refuse rooted text comparison until coordinates are commensurate."""

    commensurability = compare_uk_state_coordinates(
        replay_coordinate,
        oracle_coordinate,
    )
    subject_mismatches: list[str] = []
    if replay.statute_id != replay_coordinate.statute_id:
        subject_mismatches.append("replay_snapshot_statute_id")
    if oracle.statute_id != oracle_coordinate.statute_id:
        subject_mismatches.append("oracle_snapshot_statute_id")
    if replay.statute_id != oracle.statute_id:
        subject_mismatches.append("snapshot_statute_id")
    if subject_mismatches:
        # A coordinate is a query for one legal work, not a portable permit
        # that can be attached to an unrelated projection.  Keep this
        # mismatch in the evidence plane and refuse comparison before
        # ``compare_snapshots`` can raise on (or accidentally compare) the
        # wrong subject.
        commensurability = UKCheckpointCommensurability(
            left_digest=commensurability.left_digest,
            right_digest=commensurability.right_digest,
            status=UKCheckpointCommensurabilityStatus.NON_COMMENSURATE,
            mismatched_dimensions=tuple(
                dict.fromkeys(
                    (*commensurability.mismatched_dimensions, *subject_mismatches)
                )
            ),
            reason="snapshot statute subject does not match its legal-state coordinate",
            matched_dimensions=commensurability.matched_dimensions,
            blocking_findings=tuple(
                dict.fromkeys(
                    (
                        *commensurability.blocking_findings,
                        "uk_state_coordinate.dimension_mismatch",
                    )
                )
            ),
        )
    if commensurability.blocking:
        return UKCoordinateComparison(
            commensurability=commensurability,
            rows=(),
            profile=profile,
        )
    return UKCoordinateComparison(
        commensurability=commensurability,
        rows=compare_snapshots(replay, oracle, profile=profile),
        profile=profile,
    )


def comparison_counts(rows: Iterable[UKComparisonRow]) -> Mapping[UKComparisonDisposition, int]:
    counts: Counter[UKComparisonDisposition] = Counter(row.disposition for row in rows)
    return {disposition: counts.get(disposition, 0) for disposition in UKComparisonDisposition}
