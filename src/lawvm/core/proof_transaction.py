"""Shadow-only one-operation transaction workspace and proof checker.

This is the P3 mechanical experiment from the persistent-IR plan.  The
workspace performs one exact structural edit over an immutable
``IndexedTreeSnapshot`` using copy-on-write parent vectors.  It records a
candidate frontier, then freezes to ordinary ``IRNode`` plus rebuilt indexes.

The independent checker deliberately reconstructs both snapshots and the
frontier from public roots; it does not replay the workspace edit script.  A
valid report is evidence for later promotion, never an execution permit or an
operation/receipt owner.  FI apply/replay and all legal action-family,
precedence, migration, and authorization semantics remain outside this
module.
"""

from dataclasses import dataclass
from typing import Literal, TypeAlias, TypeGuard

from lawvm.core.indexed_tree_snapshot import (
    IndexedTreeSnapshot,
    SnapshotChangeFrontier,
    SnapshotEntry,
)
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import _kind_str
from lawvm.core.mutation_boundary import (
    build_mutation_boundary_report,
    tree_path_from_legal_address,
)
from lawvm.core.provenance import MigrationEvent
from lawvm.core.tree_ops import normalized_label_key, with_children

EditKind: TypeAlias = Literal[
    "replace",
    "replace_fields",
    "replace_same_kind_label",
    "relabel",
    "move",
    "remove",
    "insert",
    "insert_no_collision",
]
ProofStatus: TypeAlias = Literal["valid", "invalid"]


def _require_operation_id(value: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError("transaction edit operation_id must be non-empty text")
    return value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplaceTreeEdit:
    """One exact structural replacement candidate."""

    target: LegalAddress
    content: IRNode
    operation_id: str = "tree.replace"
    kind: EditKind = "replace"

    def __post_init__(self) -> None:
        if type(self.target) is not LegalAddress:
            raise TypeError("ReplaceTreeEdit.target must be LegalAddress")
        if type(self.content) is not IRNode:
            raise TypeError("ReplaceTreeEdit.content must be IRNode")
        _require_operation_id(self.operation_id)
        if self.kind != "replace":
            raise ValueError("ReplaceTreeEdit.kind must be 'replace'")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplaceNodeFieldsEdit:
    """Replace text/attrs while preserving the target node's exact shape.

    This is a mechanical P4 primitive, not a legal text-patch operation.  The
    checker requires the target kind, label, and ordered child *identities* to
    remain unchanged, so topology and descendants cannot be smuggled through a
    payload-only edit.  Frontends still own whether a source operation is
    allowed to change these fields and must emit their normal typed evidence.
    """

    target: LegalAddress
    content: IRNode
    operation_id: str = "tree.replace_fields"
    kind: EditKind = "replace_fields"

    def __post_init__(self) -> None:
        if type(self.target) is not LegalAddress:
            raise TypeError("ReplaceNodeFieldsEdit.target must be LegalAddress")
        if type(self.content) is not IRNode:
            raise TypeError("ReplaceNodeFieldsEdit.content must be IRNode")
        _require_operation_id(self.operation_id)
        if self.kind != "replace_fields":
            raise ValueError("ReplaceNodeFieldsEdit.kind must be 'replace_fields'")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplaceSameKindLabelEdit:
    """Replace one node while retaining its kind and label.

    Descendant topology may change only inside the exact target boundary.  The
    edit carries no action-family, target-resolution, migration, or replay
    authority; it is a shadow/reference primitive for the proof workspace.
    """

    target: LegalAddress
    content: IRNode
    operation_id: str = "tree.replace_same_kind_label"
    kind: EditKind = "replace_same_kind_label"

    def __post_init__(self) -> None:
        if type(self.target) is not LegalAddress:
            raise TypeError("ReplaceSameKindLabelEdit.target must be LegalAddress")
        if type(self.content) is not IRNode:
            raise TypeError("ReplaceSameKindLabelEdit.content must be IRNode")
        _require_operation_id(self.operation_id)
        if self.kind != "replace_same_kind_label":
            raise ValueError(
                "ReplaceSameKindLabelEdit.kind must be 'replace_same_kind_label'"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RelabelTreeEdit:
    """Relabel one exact node with an explicit same-parent migration witness.

    This is the first renumber-shaped P4 mechanical primitive. It models only a
    same-parent label change: kind, parent, ordered descendants, text, and
    attrs remain fixed, while the caller supplies a typed ``MigrationEvent``
    proving the old and new addresses. The event is evidence for this shadow
    checker, never operation identity, lineage authority, or replay permission.
    Cross-parent moves, collisions, rebirth, and jurisdiction-specific
    renumber semantics remain outside this module.
    """

    target: LegalAddress
    new_label: str
    migration_event: MigrationEvent
    operation_id: str = "tree.relabel"
    kind: EditKind = "relabel"

    def __post_init__(self) -> None:
        if type(self.target) is not LegalAddress:
            raise TypeError("RelabelTreeEdit.target must be LegalAddress")
        if not self.target.path:
            raise ValueError("RelabelTreeEdit.target must name a non-root node")
        if type(self.new_label) is not str or not self.new_label.strip():
            raise ValueError("RelabelTreeEdit.new_label must be non-empty text")
        if self.new_label != self.new_label.strip():
            raise ValueError("RelabelTreeEdit.new_label must be canonical")
        if type(self.migration_event) is not MigrationEvent:
            raise TypeError("RelabelTreeEdit.migration_event must be MigrationEvent")
        if self.migration_event.kind != "renumber":
            raise ValueError("RelabelTreeEdit requires a renumber migration event")
        if self.migration_event.from_address != self.target:
            raise ValueError(
                "RelabelTreeEdit migration event must start at the target address"
            )
        parent = self.target.parent()
        destination = self.migration_event.to_address
        same_parent = (
            destination.parent() == parent
            if parent is not None
            else destination.parent() is None
        )
        if not same_parent:
            raise ValueError(
                "RelabelTreeEdit migration event must stay within the target parent"
            )
        if destination.leaf_kind() != self.target.leaf_kind():
            raise ValueError(
                "RelabelTreeEdit migration event must preserve the target kind"
            )
        if destination.leaf_label() != self.new_label:
            raise ValueError(
                "RelabelTreeEdit migration destination must use new_label"
            )
        if destination.ordinals != self.target.ordinals:
            raise ValueError(
                "RelabelTreeEdit migration destination must preserve ordinals"
            )
        if destination.root != self.target.root or destination.special != self.target.special:
            raise ValueError(
                "RelabelTreeEdit migration destination must preserve address facets"
            )
        _require_operation_id(self.operation_id)
        if self.kind != "relabel":
            raise ValueError("RelabelTreeEdit.kind must be 'relabel'")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MoveTreeEdit:
    """Move one exact, collision-free subtree to an explicit parent/index.

    This is a conservative P4 mechanical primitive.  The moved node keeps its
    kind, label, text, attrs, and ordered descendants; the caller supplies a
    typed ``MigrationEvent(kind="move")`` whose destination names the exact
    new parent/leaf coordinate.  The destination key must be free after the
    source edge is removed.  Duplicate-label and rebirth moves need a
    jurisdiction-owned primitive and are intentionally rejected by the
    independent checker rather than inferred here.
    """

    target: LegalAddress
    destination_parent: LegalAddress
    child_index: int
    migration_event: MigrationEvent
    operation_id: str = "tree.move"
    kind: EditKind = "move"

    def __post_init__(self) -> None:
        if type(self.target) is not LegalAddress:
            raise TypeError("MoveTreeEdit.target must be LegalAddress")
        if not self.target.path:
            raise ValueError("MoveTreeEdit.target must name a non-root node")
        if type(self.destination_parent) is not LegalAddress:
            raise TypeError(
                "MoveTreeEdit.destination_parent must be LegalAddress"
            )
        if type(self.child_index) is not int or self.child_index < 0:
            raise ValueError("MoveTreeEdit.child_index must be non-negative")
        if type(self.migration_event) is not MigrationEvent:
            raise TypeError("MoveTreeEdit.migration_event must be MigrationEvent")
        if self.migration_event.kind != "move":
            raise ValueError("MoveTreeEdit requires a move migration event")
        if self.migration_event.from_address != self.target:
            raise ValueError(
                "MoveTreeEdit migration event must start at the target address"
            )
        if self.target.ordinal_at(len(self.target.path) - 1) is not None:
            raise ValueError(
                "MoveTreeEdit target leaf must not use an ordinal disambiguator"
            )
        if self.destination_parent.root != self.target.root:
            raise ValueError("MoveTreeEdit destination must stay in the same root")
        if self.destination_parent.special != self.target.special:
            raise ValueError(
                "MoveTreeEdit destination must preserve the address facet"
            )
        source_parent = self.target.parent() or LegalAddress(
            path=(),
            root=self.target.root,
            special=self.target.special,
        )
        if self.destination_parent == source_parent:
            raise ValueError(
                "MoveTreeEdit does not model same-parent reordering"
            )
        if self.destination_parent == self.target or self.destination_parent.has_prefix(
            self.target
        ):
            raise ValueError("MoveTreeEdit destination parent may not be inside target")
        destination = self.migration_event.to_address
        if destination.parent() != self.destination_parent:
            raise ValueError(
                "MoveTreeEdit migration destination must use destination_parent"
            )
        if destination.leaf_kind() != self.target.leaf_kind():
            raise ValueError("MoveTreeEdit migration destination must preserve kind")
        if destination.leaf_label() != self.target.leaf_label():
            raise ValueError("MoveTreeEdit migration destination must preserve label")
        if destination.root != self.target.root or destination.special != self.target.special:
            raise ValueError(
                "MoveTreeEdit migration destination must preserve address facets"
            )
        if destination.ordinal_at(len(destination.path) - 1) is not None:
            raise ValueError(
                "MoveTreeEdit migration destination leaf must not be ordinal"
            )
        _require_operation_id(self.operation_id)
        if self.kind != "move":
            raise ValueError("MoveTreeEdit.kind must be 'move'")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RemoveTreeEdit:
    """One exact structural removal candidate."""

    target: LegalAddress
    operation_id: str = "tree.remove"
    kind: EditKind = "remove"

    def __post_init__(self) -> None:
        if type(self.target) is not LegalAddress:
            raise TypeError("RemoveTreeEdit.target must be LegalAddress")
        _require_operation_id(self.operation_id)
        if self.kind != "remove":
            raise ValueError("RemoveTreeEdit.kind must be 'remove'")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class InsertTreeEdit:
    """One exact child-vector insertion candidate.

    ``child_index`` is a mechanical position, not a legal ordering rule.  A
    frontend may propose it only after its typed operation/ordering owner has
    selected the destination; this workspace never infers a position from a
    label or iteration order.
    """

    parent: LegalAddress
    child_index: int
    content: IRNode
    operation_id: str = "tree.insert"
    kind: EditKind = "insert"

    def __post_init__(self) -> None:
        if type(self.parent) is not LegalAddress:
            raise TypeError("InsertTreeEdit.parent must be LegalAddress")
        if type(self.child_index) is not int or self.child_index < 0:
            raise ValueError("InsertTreeEdit.child_index must be non-negative")
        if type(self.content) is not IRNode:
            raise TypeError("InsertTreeEdit.content must be IRNode")
        _require_operation_id(self.operation_id)
        if self.kind != "insert":
            raise ValueError("InsertTreeEdit.kind must be 'insert'")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class InsertNoCollisionEdit:
    """Insert at an explicit index only when the parent's label key is free.

    ``no collision`` is deliberately a conservative mechanical claim: an
    existing child with the same normalized kind/label rejects the candidate,
    even where a jurisdiction could legally permit duplicate labels.  The
    frontend's typed operation/occupancy owner must choose a different
    primitive for those cases.
    """

    parent: LegalAddress
    child_index: int
    content: IRNode
    operation_id: str = "tree.insert_no_collision"
    kind: EditKind = "insert_no_collision"

    def __post_init__(self) -> None:
        if type(self.parent) is not LegalAddress:
            raise TypeError("InsertNoCollisionEdit.parent must be LegalAddress")
        if type(self.child_index) is not int or self.child_index < 0:
            raise ValueError("InsertNoCollisionEdit.child_index must be non-negative")
        if type(self.content) is not IRNode:
            raise TypeError("InsertNoCollisionEdit.content must be IRNode")
        _require_operation_id(self.operation_id)
        if self.kind != "insert_no_collision":
            raise ValueError("InsertNoCollisionEdit.kind must be 'insert_no_collision'")


TreeTransactionEdit: TypeAlias = (
    ReplaceTreeEdit
    | ReplaceNodeFieldsEdit
    | ReplaceSameKindLabelEdit
    | RelabelTreeEdit
    | MoveTreeEdit
    | RemoveTreeEdit
    | InsertTreeEdit
    | InsertNoCollisionEdit
)
ReplaceTreeEditLike: TypeAlias = (
    ReplaceTreeEdit | ReplaceNodeFieldsEdit | ReplaceSameKindLabelEdit
)
InsertTreeEditLike: TypeAlias = InsertTreeEdit | InsertNoCollisionEdit


def _is_replace_edit(edit: TreeTransactionEdit) -> TypeGuard[ReplaceTreeEditLike]:
    """Narrow the closed replacement family without accepting subclasses."""

    return type(edit) in (
        ReplaceTreeEdit,
        ReplaceNodeFieldsEdit,
        ReplaceSameKindLabelEdit,
    )


def _is_relabel_edit(edit: TreeTransactionEdit) -> TypeGuard[RelabelTreeEdit]:
    """Narrow the exact same-parent relabel family."""

    return type(edit) is RelabelTreeEdit


def _is_move_edit(edit: TreeTransactionEdit) -> TypeGuard[MoveTreeEdit]:
    """Narrow the exact explicit-migration move family."""

    return type(edit) is MoveTreeEdit


def _is_insert_edit(edit: TreeTransactionEdit) -> TypeGuard[InsertTreeEditLike]:
    """Narrow the closed insertion family without accepting subclasses."""

    return type(edit) in (InsertTreeEdit, InsertNoCollisionEdit)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FrozenTreeResult:
    """One frozen workspace result with candidate mechanical evidence."""

    edit: TreeTransactionEdit
    before_snapshot: IndexedTreeSnapshot
    after_snapshot: IndexedTreeSnapshot
    candidate_frontier: SnapshotChangeFrontier

    def __post_init__(self) -> None:
        if not isinstance(
            self.edit,
            (
                ReplaceTreeEdit,
                ReplaceNodeFieldsEdit,
                ReplaceSameKindLabelEdit,
                RelabelTreeEdit,
                MoveTreeEdit,
                RemoveTreeEdit,
                InsertTreeEdit,
                InsertNoCollisionEdit,
            ),
        ):
            raise TypeError("FrozenTreeResult.edit must be a typed tree edit")
        if type(self.before_snapshot) is not IndexedTreeSnapshot:
            raise TypeError("FrozenTreeResult.before_snapshot must be indexed")
        if type(self.after_snapshot) is not IndexedTreeSnapshot:
            raise TypeError("FrozenTreeResult.after_snapshot must be indexed")
        if type(self.candidate_frontier) is not SnapshotChangeFrontier:
            raise TypeError("FrozenTreeResult.candidate_frontier must be typed")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TransactionProofReport:
    """Independent proof-check result; it carries no authorization."""

    proof_status: ProofStatus
    reasons: tuple[str, ...] = ()
    independent_frontier: SnapshotChangeFrontier | None = None

    def __post_init__(self) -> None:
        if self.proof_status not in {"valid", "invalid"}:
            raise ValueError("TransactionProofReport.proof_status is invalid")
        reasons = tuple(self.reasons)
        if not all(type(reason) is str and reason for reason in reasons):
            raise ValueError("TransactionProofReport.reasons must be non-empty strings")
        if self.proof_status == "valid" and reasons:
            raise ValueError("a valid transaction proof cannot carry reasons")
        if self.proof_status == "invalid" and not reasons:
            raise ValueError("an invalid transaction proof requires reasons")
        if self.independent_frontier is not None and type(
            self.independent_frontier
        ) is not SnapshotChangeFrontier:
            raise TypeError("TransactionProofReport.independent_frontier is malformed")
        object.__setattr__(self, "reasons", reasons)

    @property
    def valid(self) -> bool:
        return self.proof_status == "valid"

    def require_valid(self) -> None:
        """Raise when a caller attempts to promote an invalid candidate."""

        if not self.valid:
            raise ValueError("transaction proof is invalid: " + "; ".join(self.reasons))


def _entry_for(snapshot: IndexedTreeSnapshot, address: LegalAddress, role: str) -> SnapshotEntry:
    lookup = snapshot.lookup(address)
    if lookup.status != "unique":
        raise ValueError(
            f"transaction {role} address is {lookup.status}; exact unique target required"
        )
    return lookup.entry


def _entry_chain(snapshot: IndexedTreeSnapshot, entry: SnapshotEntry) -> tuple[SnapshotEntry, ...]:
    chain: list[SnapshotEntry] = [entry]
    current = entry
    while current.parent is not None:
        current = _entry_for(snapshot, current.parent, "parent")
        chain.append(current)
    chain.reverse()
    if not chain or chain[0].parent is not None:
        raise ValueError("transaction entry chain does not reach the root")
    return tuple(chain)


def _replace_exact(
    snapshot: IndexedTreeSnapshot,
    entry: SnapshotEntry,
    content: IRNode,
) -> IRNode:
    chain = _entry_chain(snapshot, entry)

    def rebuild(current: IRNode, depth: int) -> IRNode:
        if depth == len(chain) - 1:
            return content
        child_entry = chain[depth + 1]
        index = child_entry.sibling_index
        if current.children[index] is not child_entry.node:
            raise ValueError("transaction replacement child edge is stale")
        child = rebuild(current.children[index], depth + 1)
        children = list(current.children)
        children[index] = child
        return with_children(current, children)

    return rebuild(snapshot.root, 0)


def _relabel_exact(
    snapshot: IndexedTreeSnapshot,
    entry: SnapshotEntry,
    new_label: str,
) -> IRNode:
    """Copy-on-write relabel preserving every non-address field and child."""

    old = entry.node
    content = IRNode(
        kind=old.kind,
        label=new_label,
        text=old.text,
        attrs=old.attrs,
        children=old.children,
    )
    return _replace_exact(snapshot, entry, content)


def _move_exact(
    snapshot: IndexedTreeSnapshot,
    entry: SnapshotEntry,
    destination_parent: SnapshotEntry,
    child_index: int,
) -> IRNode:
    """Move one immutable node, rebuilding only affected ancestor paths."""

    if entry.parent is None:
        raise ValueError("transaction move may not move the root")
    source_parent = _entry_for(snapshot, entry.parent, "move source parent")
    source_index = entry.sibling_index
    if source_parent.address == destination_parent.address:
        children = list(source_parent.node.children)
        if source_index >= len(children) or children[source_index] is not entry.node:
            raise ValueError("transaction move source edge is stale")
        del children[source_index]
        if child_index > len(children):
            raise ValueError("transaction move index is outside the destination vector")
        children.insert(child_index, entry.node)
        return _replace_exact(snapshot, source_parent, with_children(source_parent.node, children))

    intermediate_root = _remove_exact(snapshot, entry)
    intermediate = IndexedTreeSnapshot.build(
        intermediate_root,
        root_selector=snapshot.root_selector,
    )
    destination = _entry_for(
        intermediate,
        destination_parent.address,
        "move destination parent",
    )
    return _insert_exact(intermediate, destination, child_index, entry.node)


def _remove_exact(snapshot: IndexedTreeSnapshot, entry: SnapshotEntry) -> IRNode:
    if entry.parent is None:
        raise ValueError("transaction removal may not remove the root")
    chain = _entry_chain(snapshot, entry)

    def rebuild(current: IRNode, depth: int) -> IRNode:
        child_entry = chain[depth + 1]
        index = child_entry.sibling_index
        if depth + 1 == len(chain) - 1:
            if current.children[index] is not child_entry.node:
                raise ValueError("transaction removal child edge is stale")
            children = list(current.children)
            del children[index]
            return with_children(current, children)
        if current.children[index] is not child_entry.node:
            raise ValueError("transaction removal ancestor edge is stale")
        child = rebuild(current.children[index], depth + 1)
        children = list(current.children)
        children[index] = child
        return with_children(current, children)

    return rebuild(snapshot.root, 0)


def _insert_exact(
    snapshot: IndexedTreeSnapshot,
    parent: SnapshotEntry,
    child_index: int,
    content: IRNode,
) -> IRNode:
    if child_index > len(parent.node.children):
        raise ValueError("transaction insertion index is outside the parent vector")
    chain = _entry_chain(snapshot, parent)

    def rebuild(current: IRNode, depth: int) -> IRNode:
        if depth == len(chain) - 1:
            children = list(current.children)
            children.insert(child_index, content)
            return with_children(current, children)
        child_entry = chain[depth + 1]
        index = child_entry.sibling_index
        if current.children[index] is not child_entry.node:
            raise ValueError("transaction insertion ancestor edge is stale")
        child = rebuild(current.children[index], depth + 1)
        children = list(current.children)
        children[index] = child
        return with_children(current, children)

    return rebuild(snapshot.root, 0)


class TreeTransactionWorkspace:
    """Ephemeral one-operation copy-on-write mechanical workspace."""

    def __init__(self, before: IndexedTreeSnapshot) -> None:
        if type(before) is not IndexedTreeSnapshot:
            raise TypeError("TreeTransactionWorkspace requires an IndexedTreeSnapshot")
        self._before = before
        self._current_root = before.root
        self._edit: TreeTransactionEdit | None = None
        self._frozen: FrozenTreeResult | None = None

    @property
    def before(self) -> IndexedTreeSnapshot:
        return self._before

    @property
    def current_root(self) -> IRNode:
        return self._current_root

    def _ensure_open(self) -> None:
        if self._frozen is not None:
            raise RuntimeError("transaction workspace is already frozen")
        if self._edit is not None:
            raise RuntimeError("P3 workspace accepts exactly one operation")

    def apply(self, edit: TreeTransactionEdit) -> None:
        """Apply one typed mechanical edit; no legal authorization is inferred."""

        self._ensure_open()
        if _is_replace_edit(edit):
            entry = _entry_for(self._before, edit.target, "replace target")
            self._current_root = _replace_exact(self._before, entry, edit.content)
        elif _is_relabel_edit(edit):
            entry = _entry_for(self._before, edit.target, "relabel target")
            self._current_root = _relabel_exact(
                self._before,
                entry,
                edit.new_label,
            )
        elif _is_move_edit(edit):
            entry = _entry_for(self._before, edit.target, "move target")
            destination_parent = _entry_for(
                self._before,
                edit.destination_parent,
                "move destination parent",
            )
            self._current_root = _move_exact(
                self._before,
                entry,
                destination_parent,
                edit.child_index,
            )
        elif type(edit) is RemoveTreeEdit:
            entry = _entry_for(self._before, edit.target, "remove target")
            self._current_root = _remove_exact(self._before, entry)
        elif _is_insert_edit(edit):
            parent = _entry_for(self._before, edit.parent, "insert parent")
            self._current_root = _insert_exact(
                self._before,
                parent,
                edit.child_index,
                edit.content,
            )
        else:
            raise TypeError("TreeTransactionWorkspace.apply requires a typed tree edit")
        self._edit = edit

    def freeze(self) -> FrozenTreeResult:
        """Freeze once to an ordinary root, rebuilt snapshot, and candidate frontier."""

        if self._frozen is not None:
            raise RuntimeError("transaction workspace may be frozen only once")
        if self._edit is None:
            raise RuntimeError("cannot freeze a transaction without one operation")
        after = IndexedTreeSnapshot.build(
            self._current_root,
            root_selector=self._before.root_selector,
        )
        candidate = self._before.change_frontier(self._current_root)
        self._frozen = FrozenTreeResult(
            edit=self._edit,
            before_snapshot=self._before,
            after_snapshot=after,
            candidate_frontier=candidate,
        )
        return self._frozen


def _same_children_except(
    before: tuple[IRNode, ...],
    after: tuple[IRNode, ...],
    index: int,
) -> bool:
    expected = before[:index] + before[index + 1 :]
    return after == expected


def _same_node_sequence(
    before: tuple[IRNode, ...],
    after: tuple[IRNode, ...],
) -> bool:
    """Compare an ordered edge vector by immutable node identity."""

    return len(before) == len(after) and all(
        before_node is after_node
        for before_node, after_node in zip(before, after, strict=True)
    )


def _declared_boundary_prefixes(edit: TreeTransactionEdit) -> tuple[tuple[tuple[str, str], ...], ...]:
    """Return the conservative mechanical footprint for one typed edit.

    A replacement owns its target path; insertion/removal own the parent
    child-vector path.  Ordinal-bearing replacements/removals use the parent
    path because the lossless mutation-boundary path language has no ordinal
    component; ``_check_edit_semantics`` then performs the exact child-vector
    check at that parent.  This keeps duplicate labels rejectable without
    treating an unordinaled path as a unique target.
    """

    if _is_replace_edit(edit):
        if edit.target.ordinals:
            parent = edit.target.parent()
            return (
                (tree_path_from_legal_address(parent),)
                if parent is not None
                else ((),)
            )
        return (tree_path_from_legal_address(edit.target),)
    if _is_relabel_edit(edit):
        parent = edit.target.parent()
        return (
            (tree_path_from_legal_address(parent),)
            if parent is not None
            else ((),)
        )
    if _is_move_edit(edit):
        source_parent = edit.target.parent()
        source_path = (
            tree_path_from_legal_address(source_parent)
            if source_parent is not None
            else ()
        )
        return (
            source_path,
            tree_path_from_legal_address(edit.destination_parent),
        )
    if type(edit) is RemoveTreeEdit:
        parent = edit.target.parent()
        return (
            (tree_path_from_legal_address(parent),)
            if parent is not None
            else ((),)
        )
    if _is_insert_edit(edit):
        return (tree_path_from_legal_address(edit.parent),)
    return ((),)


def _check_edit_semantics(
    edit: TreeTransactionEdit,
    before: IndexedTreeSnapshot,
    after: IndexedTreeSnapshot,
) -> tuple[str, ...]:
    reasons: list[str] = []
    if _is_replace_edit(edit):
        try:
            old = _entry_for(before, edit.target, "replace target")
        except ValueError as exc:
            return (str(exc),)
        if type(edit) is ReplaceNodeFieldsEdit:
            if old.node.kind != edit.content.kind:
                reasons.append("field replacement changes node kind")
            if old.node.label != edit.content.label:
                reasons.append("field replacement changes node label")
            if len(old.node.children) != len(edit.content.children) or any(
                before_child is not after_child
                for before_child, after_child in zip(
                    old.node.children,
                    edit.content.children,
                    strict=True,
                )
            ):
                reasons.append("field replacement changes ordered child topology")
        elif type(edit) is ReplaceSameKindLabelEdit:
            if old.node.kind != edit.content.kind:
                reasons.append("same-kind replacement changes node kind")
            if old.node.label != edit.content.label:
                reasons.append("same-kind replacement changes node label")
        if old.parent is None:
            if after.root is not edit.content:
                reasons.append("replacement does not own the after root")
            return tuple(reasons)
        try:
            before_parent = _entry_for(before, old.parent, "replacement parent before")
            parent = _entry_for(after, old.parent, "replacement parent")
        except ValueError as exc:
            return (str(exc),)
        expected = (
            before_parent.node.children[: old.sibling_index]
            + (edit.content,)
            + before_parent.node.children[old.sibling_index + 1 :]
        )
        if parent.node.children != expected:
            reasons.append("replacement after-child sequence disagrees with the candidate")
    elif _is_relabel_edit(edit):
        try:
            old = _entry_for(before, edit.target, "relabel target")
        except ValueError as exc:
            return (str(exc),)
        if old.parent is None:
            reasons.append("root relabel is not a supported P4 primitive")
            return tuple(reasons)
        target_parent = edit.target.parent() or LegalAddress(
            path=(),
            root=edit.target.root,
            special=edit.target.special,
        )
        expected_destination = LegalAddress(
            path=(
                *target_parent.path,
                (_kind_str(old.node.kind), edit.new_label),
            ),
            ordinals=edit.target.ordinals,
            root=edit.target.root,
            special=edit.target.special,
        )
        if edit.migration_event.from_address != edit.target:
            reasons.append("relabel migration event source disagrees with target")
        if edit.migration_event.to_address != expected_destination:
            reasons.append("relabel migration event destination disagrees with target")
        try:
            before_parent = _entry_for(before, old.parent, "relabel parent before")
            after_parent = _entry_for(after, old.parent, "relabel parent after")
        except ValueError as exc:
            return (str(exc),)
        before_children = before_parent.node.children
        after_children = after_parent.node.children
        if len(before_children) != len(after_children):
            reasons.append("relabel changes the parent child count")
            return tuple(reasons)
        changed = after_children[old.sibling_index]
        if changed.kind != old.node.kind or changed.label != edit.new_label:
            reasons.append("relabel after-child does not have the requested kind/label")
        if changed.text != old.node.text or changed.attrs != old.node.attrs:
            reasons.append("relabel changes text or attrs")
        if len(changed.children) != len(old.node.children) or any(
            before_child is not after_child
            for before_child, after_child in zip(
                old.node.children,
                changed.children,
                strict=True,
            )
        ):
            reasons.append("relabel changes ordered child identity")
        for index, (before_child, after_child) in enumerate(
            zip(before_children, after_children, strict=True)
        ):
            if index != old.sibling_index and before_child is not after_child:
                reasons.append("relabel changes an unrelated sibling")
                break
    elif _is_move_edit(edit):
        try:
            old = _entry_for(before, edit.target, "move target")
        except ValueError as exc:
            return (str(exc),)
        if old.parent is None:
            reasons.append("root move is not a supported P4 primitive")
            return tuple(reasons)
        try:
            source_parent = _entry_for(before, old.parent, "move source parent")
            destination_parent = _entry_for(
                before,
                edit.destination_parent,
                "move destination parent",
            )
            after_source_parent = _entry_for(
                after,
                source_parent.address,
                "move source parent after",
            )
            after_destination_parent = _entry_for(
                after,
                destination_parent.address,
                "move destination parent after",
            )
            destination_chain_before = _entry_chain(before, destination_parent)
            destination_chain_after = _entry_chain(after, after_destination_parent)
        except ValueError as exc:
            return (str(exc),)
        expected_destination = LegalAddress(
            path=(
                *edit.destination_parent.path,
                (_kind_str(old.node.kind), old.node.label or ""),
            ),
            ordinals=edit.destination_parent.ordinals,
            root=edit.target.root,
            special=edit.target.special,
        )
        if edit.migration_event.from_address != edit.target:
            reasons.append("move migration event source disagrees with target")
        if edit.migration_event.to_address != expected_destination:
            reasons.append("move migration event destination disagrees with target")
        if source_parent.address == destination_parent.address:
            reasons.append("same-parent move is not a supported P4 primitive")
            return tuple(reasons)
        source_children = source_parent.node.children
        if old.sibling_index >= len(source_children) or source_children[old.sibling_index] is not old.node:
            reasons.append("move source child edge disagrees with the candidate")

        # If the destination is nested below the source parent, the destination
        # ancestor is itself copy-on-write rebuilt.  Compare that one edge to
        # the corresponding after-chain node rather than requiring the stale
        # before ancestor identity.  Every other surviving source edge must be
        # the exact immutable node from the before snapshot.
        source_chain_index = next(
            (
                index
                for index, chain_entry in enumerate(destination_chain_before)
                if chain_entry.address == source_parent.address
            ),
            None,
        )
        destination_child_before: SnapshotEntry | None = None
        destination_child_after: SnapshotEntry | None = None
        if source_chain_index is not None:
            if source_chain_index + 1 >= len(destination_chain_before):
                reasons.append("move destination chain does not descend from source parent")
            elif source_chain_index + 1 >= len(destination_chain_after):
                reasons.append("move destination after-chain lost its source-parent edge")
            else:
                destination_child_before = destination_chain_before[source_chain_index + 1]
                destination_child_after = destination_chain_after[source_chain_index + 1]
                if destination_chain_after[source_chain_index].address != after_source_parent.address:
                    reasons.append("move destination after-chain disagrees with source parent")

        expected_source_children: list[IRNode] = []
        for index, child in enumerate(source_children):
            if index == old.sibling_index:
                continue
            if destination_child_before is not None and child is destination_child_before.node:
                if destination_child_after is not None:
                    expected_source_children.append(destination_child_after.node)
            else:
                expected_source_children.append(child)
        if not _same_node_sequence(
            tuple(expected_source_children),
            after_source_parent.node.children,
        ):
            reasons.append("move source-parent child sequence disagrees with the candidate")
        destination_children = destination_parent.node.children
        if (
            after_destination_parent.node.kind != destination_parent.node.kind
            or after_destination_parent.node.label != destination_parent.node.label
            or after_destination_parent.node.text != destination_parent.node.text
            or after_destination_parent.node.attrs != destination_parent.node.attrs
        ):
            reasons.append("move changes destination-parent fields")
        destination_key = (
            _kind_str(old.node.kind),
            normalized_label_key(old.node.label or ""),
        )
        if any(
            (_kind_str(child.kind), normalized_label_key(child.label or ""))
            == destination_key
            for child in destination_children
        ):
            reasons.append("move destination reuses an occupied kind/label key")
        if edit.child_index > len(destination_children):
            reasons.append("move destination index is outside the parent vector")
        else:
            expected_destination_children = (
                destination_children[: edit.child_index]
                + (old.node,)
                + destination_children[edit.child_index :]
            )
            if not _same_node_sequence(
                expected_destination_children,
                after_destination_parent.node.children,
            ):
                reasons.append(
                    "move destination-parent child sequence disagrees with the candidate"
                )
        moved = after.lookup(expected_destination)
        if moved.status != "unique":
            reasons.append("move destination is not uniquely addressable after the edit")
        elif moved.entry.node is not old.node:
            reasons.append("move does not preserve moved subtree identity")
        if after.lookup(edit.target).status != "missing":
            reasons.append("move leaves the source address occupied")
    elif type(edit) is RemoveTreeEdit:
        try:
            old = _entry_for(before, edit.target, "remove target")
        except ValueError as exc:
            return (str(exc),)
        if old.parent is None:
            reasons.append("root removal is not a supported P3 primitive")
            return tuple(reasons)
        try:
            before_parent = _entry_for(before, old.parent, "remove parent")
            after_parent = _entry_for(after, old.parent, "remove parent after")
        except ValueError as exc:
            return (str(exc),)
        if not _same_children_except(
            before_parent.node.children,
            after_parent.node.children,
            old.sibling_index,
        ):
            reasons.append("removal after-child sequence disagrees with the candidate")
    elif _is_insert_edit(edit):
        try:
            before_parent = _entry_for(before, edit.parent, "insert parent")
            after_parent = _entry_for(after, edit.parent, "insert parent after")
        except ValueError as exc:
            return (str(exc),)
        expected = (
            before_parent.node.children[: edit.child_index]
            + (edit.content,)
            + before_parent.node.children[edit.child_index :]
        )
        if after_parent.node.children != expected:
            reasons.append("insertion after-child sequence disagrees with the candidate")
        if type(edit) is InsertNoCollisionEdit:
            content_key = (_kind_str(edit.content.kind), normalized_label_key(edit.content.label))
            existing_keys = {
                (_kind_str(child.kind), normalized_label_key(child.label))
                for child in before_parent.node.children
            }
            if content_key in existing_keys:
                reasons.append("no-collision insertion reuses an occupied kind/label key")
    else:
        reasons.append("unknown transaction edit family")
    return tuple(reasons)


def check_frozen_tree_transaction(result: FrozenTreeResult) -> TransactionProofReport:
    """Independently rebuild and check one frozen transaction candidate."""

    if type(result) is not FrozenTreeResult:
        raise TypeError("check_frozen_tree_transaction expects FrozenTreeResult")
    reasons: list[str] = []
    before = IndexedTreeSnapshot.build(
        result.before_snapshot.root,
        root_selector=result.before_snapshot.root_selector,
    )
    after = IndexedTreeSnapshot.build(
        result.after_snapshot.root,
        root_selector=result.after_snapshot.root_selector,
    )
    if before != result.before_snapshot:
        reasons.append("before snapshot is not a fresh derived rebuild")
    if after != result.after_snapshot:
        reasons.append("after snapshot is not a fresh derived rebuild")

    independent_frontier = before.change_frontier(after.root)
    try:
        independent_frontier.assert_complete_against(before, after)
    except ValueError as exc:
        reasons.append(f"independent frontier is incomplete: {exc}")
    if result.candidate_frontier != independent_frontier:
        reasons.append("candidate frontier disagrees with independently derived frontier")
    boundary = build_mutation_boundary_report(
        before.root,
        after.root,
        _declared_boundary_prefixes(result.edit),
    )
    if boundary.unexplained_changed_paths:
        reasons.append(
            "mutation boundary has unexplained changed paths: "
            + repr(boundary.unexplained_changed_paths)
        )
    reasons.extend(_check_edit_semantics(result.edit, before, after))
    return TransactionProofReport(
        proof_status="valid" if not reasons else "invalid",
        reasons=tuple(dict.fromkeys(reasons)),
        independent_frontier=independent_frontier,
    )


__all__ = [
    "FrozenTreeResult",
    "InsertNoCollisionEdit",
    "InsertTreeEdit",
    "MoveTreeEdit",
    "RelabelTreeEdit",
    "RemoveTreeEdit",
    "ReplaceNodeFieldsEdit",
    "ReplaceSameKindLabelEdit",
    "ReplaceTreeEdit",
    "TransactionProofReport",
    "TreeTransactionEdit",
    "TreeTransactionWorkspace",
    "check_frozen_tree_transaction",
]
