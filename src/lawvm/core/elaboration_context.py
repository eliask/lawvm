"""Typed live-state snapshot types for LawVM's elaboration phase.

These types replace raw ``master`` access in ``_compile_group`` with narrow,
auditable dependencies.  They are the **environment** for elaboration — not a
waist in the pipeline.  The three pipeline waists remain:

    ClauseAST          — clause surface waist (parse output)
    PayloadSurface     — amendment body surface waist (future)
    late-waist bridge  — elaboration → apply

``TargetContext`` is the *local* snapshot for a single amendment group's
target section/chapter/part, computed from the live replay tree immediately
before elaboration begins.  It supports the absent-target case (insert-new
families where ``live_node`` is ``None``).

``ReplayLookups`` is the *global* index — a small, bounded set of facts
extracted once per amendment from the current replay snapshot, shared across
all groups.  It captures uniqueness, chapter membership, and containment
without exposing the full tree.

Neither ``TargetContext`` nor ``ReplayLookups`` has methods that reach back
into ``master``.  They are frozen, serializable, and fact-bearing only.

Cross-jurisdiction shared execution authority continues to converge on
``LegalOperation``.

Architecture reference: ``notes/PRO_RESPONSE3_1.md`` §§ 4, 6, 7.

API tier
--------
Internal elaboration environment contract. Shared inside the compiler, but not
the preferred public/reporting API surface.
"""

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol, runtime_checkable
from collections.abc import Callable, Mapping, Sequence

from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.target_scope import TargetUnitKind
from lawvm.core import tree_ops as _tops
from lawvm.core.tree_ops import Path, PathStep

_REPLAY_LOOKUPS_BY_PROVISION_INDEX_CACHE: dict[int, tuple[Mapping[tuple[str, str], Sequence[Path]], "ReplayLookups"]] = {}

def clear_replay_lookup_caches() -> None:
    """Release indexes derived from one amendment's live replay state.

    ``snapshot_replay_lookups`` keeps the provision-index object alongside its
    immutable facts so an ``id(index)`` hit can be checked by identity.  The
    index is therefore a strong reference to a particular replay snapshot and
    is not a process/corpus cache.  It is useful while compiling one
    amendment, but retaining up to 512 snapshots across a long replay chain
    needlessly retains their path tables.  The Finland amendment boundary
    calls this hook after the last consumer has finished.
    """

    _REPLAY_LOOKUPS_BY_PROVISION_INDEX_CACHE.clear()


@runtime_checkable
class _TargetSnapshotStateLike(Protocol):
    @property
    def ir(self) -> IRNode: ...

    def find_section_path(
        self,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None = None,
    ) -> Path | None: ...

    def find(
        self,
        kind: str,
        label: str,
        scope_kind: str | None = None,
        scope_label: str | None = None,
    ) -> Path | None: ...


@runtime_checkable
class _ReplayLookupStateLike(_TargetSnapshotStateLike, Protocol):
    @property
    def snapshot_rev(self) -> int: ...

    @property
    def provision_index(self) -> Mapping[tuple[str, str], Sequence[Path]]: ...


def _identity_row_anchor_normalizer(text: str) -> str:
    return text


# ---------------------------------------------------------------------------
# LiveSubsectionSlot
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LiveSubsectionSlot:
    """One subsection position in the live target section.

    Populated from the live replay tree at snapshot time.  ``ordinal`` is the
    1-based positional index among subsection children of the target node.
    ``label`` is the XML label attribute (may be ``None`` for unlabelled
    nodes).  ``intro_present`` is ``True`` when the subsection has a leading
    intro text node before its item list.  ``item_labels`` collects the labels
    of direct item children (e.g. ``("a", "b", "c")``).  ``row_anchors``
    collects row-id attributes for table rows inside the subsection.
    """

    ordinal: int
    label: str | None
    node: IRNode
    intro_present: bool
    item_labels: tuple[str, ...]
    row_anchors: tuple[str, ...]


# ---------------------------------------------------------------------------
# TargetContext
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TargetContext:
    """Typed snapshot of the live replay state for one amendment group's target.

    Computed from ``master`` immediately before elaboration.  Immutable,
    serializable, fact-bearing.  No ability to wander back into ``master``.

    **Absent-target case:** For insert-new groups the target does not yet exist
    in the live tree.  In that case ``live_node`` is ``None`` and ``node_path``
    is ``None``, but ``parent_node``, ``parent_path``, and ``sibling_labels``
    are still populated so elaboration can determine insertion order.
    """

    # ------------------------------------------------------------------
    # Target identity
    # ------------------------------------------------------------------
    target_unit_kind: TargetUnitKind
    target_norm: str  # normalized section/chapter/part number
    target_chapter: str | None  # enclosing chapter label, if any

    # ------------------------------------------------------------------
    # Path into the replay tree (None if target doesn't exist yet)
    # ------------------------------------------------------------------
    node_path: Path | None
    parent_path: Path | None

    # ------------------------------------------------------------------
    # Live nodes (None for insert-new targets)
    # ------------------------------------------------------------------
    live_node: IRNode | None
    parent_node: IRNode | None
    sibling_labels: tuple[str, ...]

    # ------------------------------------------------------------------
    # Subsection structure of the live target
    # ------------------------------------------------------------------
    subsection_slots: tuple[LiveSubsectionSlot, ...]

    # ------------------------------------------------------------------
    # Optional target scope refinement
    # ------------------------------------------------------------------
    target_part: str | None = None  # enclosing part label, if any

    # ------------------------------------------------------------------
    # Derived property
    # ------------------------------------------------------------------
    @property
    def target_exists(self) -> bool:
        """True when the target section/chapter/part exists in the live tree."""
        return self.live_node is not None

    def __post_init__(self) -> None:
        if self.live_node is None and self.node_path is not None:
            raise ValueError("TargetContext cannot carry node_path without live_node")
        if self.live_node is not None and self.node_path is None:
            raise ValueError("TargetContext with live_node must carry node_path")
        if self.live_node is None and self.subsection_slots:
            raise ValueError("TargetContext without live_node cannot carry subsection_slots")
        if self.node_path is not None and self.node_path[-1][0] != self.target_unit_kind:
            raise ValueError("TargetContext.node_path leaf kind must match target_unit_kind")

# ---------------------------------------------------------------------------
# ReplayLookups
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplayLookups:
    """Immutable global indexes from the current replay state.

    Extracted once per amendment, shared across all groups.  Contains bounded
    global facts (not the full tree) needed by elaboration:

    ``snapshot_rev``
        Replay-snapshot freshness token used by elaboration caches to detect
        stale snapshots. A true monotonic mutation counter is preferred, but
        the current factory may fall back to a best-effort tree-identity token
        until state owners expose one explicitly.

    ``unique_section_paths``
        Maps ``(target_norm, target_chapter)`` to the node path for sections
        that appear exactly once in the live tree.  Used for uniqueness checks
        during address resolution.

    ``chapter_members``
        Maps chapter label to the frozenset of section labels it contains.
        Used for container-shadowing and supplemental synthesis decisions.

    ``part_members``
        Maps part label to the frozenset of chapter labels it contains.
        Analogous to ``chapter_members`` one level up.

    ``all_section_labels``
        The set of all section labels present anywhere in the live tree.
        Used for existence checks that don't require path resolution
        (e.g. "does section 3a exist somewhere?").
    """

    snapshot_rev: int

    # (target_norm, target_chapter) → node path
    unique_section_paths: Mapping[tuple[str, str | None], Path]

    # chapter label → frozenset of member section labels
    chapter_members: Mapping[str, frozenset[str]]

    # part label → frozenset of member chapter labels
    part_members: Mapping[str, frozenset[str]]

    # all section labels in the tree (for existence checks)
    all_section_labels: frozenset[str]

    def __post_init__(self) -> None:
        # Named freeze owner for the three global index maps: copy then seal
        # via MappingProxyType so callers cannot alias-mutate the snapshot.
        object.__setattr__(
            self,
            "unique_section_paths",
            MappingProxyType(dict(self.unique_section_paths)),
        )
        object.__setattr__(
            self,
            "chapter_members",
            MappingProxyType(dict(self.chapter_members)),
        )
        object.__setattr__(
            self,
            "part_members",
            MappingProxyType(dict(self.part_members)),
        )
        for (section_label, _chapter_label), path in self.unique_section_paths.items():
            if not path or path[-1][0] != IRNodeKind.SECTION.value:
                raise ValueError("ReplayLookups.unique_section_paths must point to section paths")
            if section_label != path[-1][1]:
                raise ValueError("ReplayLookups.unique_section_paths key label must match path leaf label")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _make_subsection_slot(ordinal: int, sub: IRNode) -> LiveSubsectionSlot:
    """Build a ``LiveSubsectionSlot`` from a subsection IRNode."""
    intro_present = any(child.kind == IRNodeKind.INTRO for child in sub.children)
    item_labels = tuple(
        child.label for child in sub.children if child.kind in (IRNodeKind.PARAGRAPH, IRNodeKind.ITEM) and child.label
    )
    row_anchors = tuple(
        child.attrs.get("row_anchor") or ""
        for child in sub.children
        if child.kind in (IRNodeKind.PARAGRAPH, IRNodeKind.ITEM) and child.attrs.get("row_anchor")
    )
    return LiveSubsectionSlot(
        ordinal=ordinal,
        label=sub.label,
        node=sub,
        intro_present=intro_present,
        item_labels=item_labels,
        row_anchors=row_anchors,
    )


def _path_to_tuple(path: Sequence[PathStep] | None) -> Path | None:
    """Convert a ``tree_ops`` list path to a hashable tuple, or return None."""
    if path is None:
        return None
    return tuple(path)


def _parent_path(path: Path | None) -> Path | None:
    """Return the parent path (all but the last step), or None."""
    if path is None or len(path) < 1:
        return None
    parent = path[:-1]
    return parent if parent else None


def _snapshot_revision(master: _ReplayLookupStateLike) -> int:
    """Return the best available replay-snapshot freshness token.

    Replay snapshots should expose an explicit freshness token via
    ``snapshot_rev``. The current replay state already does this; other
    callers should implement the same narrow contract instead of relying on
    attribute probing.
    """
    return master.snapshot_rev


# ---------------------------------------------------------------------------
# Factory implementations
# ---------------------------------------------------------------------------


def snapshot_replay_lookups(master: _ReplayLookupStateLike) -> ReplayLookups:
    """Build ``ReplayLookups`` from live master state.

    Extracts from the replay state's sparse provision index:

    * ``unique_section_paths`` — sections that appear exactly once (the
      common case), keyed by ``(section_label, chapter_label | None)``.
    * ``chapter_members`` — for each chapter, the frozenset of section labels.
    * ``part_members`` — for each part, the frozenset of chapter labels.

    """
    # Maps (section_label, chapter_label_or_None) → list of paths
    snapshot_rev = _snapshot_revision(master)
    index = master.provision_index
    cache_key = id(index)
    cached = _REPLAY_LOOKUPS_BY_PROVISION_INDEX_CACHE.get(cache_key)
    if cached is not None and cached[0] is index:
        lookups = cached[1]
        if lookups.snapshot_rev == snapshot_rev:
            return lookups
        return ReplayLookups(
            snapshot_rev=snapshot_rev,
            unique_section_paths=lookups.unique_section_paths,
            chapter_members=lookups.chapter_members,
            part_members=lookups.part_members,
            all_section_labels=lookups.all_section_labels,
        )

    section_path_lists: dict[tuple[str, str | None], list[Path]] = {}
    chapter_member_sets: dict[str, set[str]] = {}
    part_member_sets: dict[str, set[str]] = {}
    all_section_labels_set: set[str] = set()
    chapter_kind = IRNodeKind.CHAPTER.value
    part_kind = IRNodeKind.PART.value
    section_kind = IRNodeKind.SECTION.value
    # Keep the original section-batch order while avoiding a second traversal
    # of the provision-index mapping. Chapter/part facts are still populated
    # in this first pass, exactly as before; section facts are consumed only
    # after that pass so dict insertion order remains unchanged.
    section_path_batches: list[Sequence[Path]] = []

    for (kind, _label_norm), raw_paths in index.items():
        if kind == chapter_kind:
            for path in raw_paths:
                if not path:
                    continue
                chapter_label = path[-1][1]
                if chapter_label:
                    chapter_member_sets.setdefault(chapter_label, set())
                if len(path) > 1 and path[-2][0] == part_kind:
                    part_label = path[-2][1]
                    if part_label and chapter_label:
                        part_member_sets.setdefault(part_label, set()).add(chapter_label)
        elif kind == part_kind:
            for path in raw_paths:
                if path and path[-1][1]:
                    part_member_sets.setdefault(path[-1][1], set())
        elif kind == section_kind:
            section_path_batches.append(raw_paths)

    for raw_paths in section_path_batches:
        for raw_path in raw_paths:
            path = tuple(raw_path)
            if not path:
                continue
            sec_label = path[-1][1]
            if not sec_label:
                continue
            all_section_labels_set.add(sec_label)

            current_chapter = None
            for ancestor_kind, label in reversed(path[:-1]):
                if ancestor_kind == chapter_kind and label:
                    current_chapter = label
                    break
            direct_parent = path[:-1]
            if current_chapter and direct_parent and direct_parent[-1][0] == chapter_kind:
                chapter_member_sets.setdefault(current_chapter, set()).add(sec_label)

            # Keyed with chapter scope.
            key_with_chap: tuple[str, str | None] = (sec_label, current_chapter)
            section_path_lists.setdefault(key_with_chap, []).append(path)
            # Also key with None chapter for unscoped lookups.  This preserves
            # the historical duplicate append for top-level sections.
            key_no_chap: tuple[str, str | None] = (sec_label, None)
            section_path_lists.setdefault(key_no_chap, []).append(path)

    # Unique section paths: only include entries with exactly one candidate
    unique_section_paths: dict[tuple[str, str | None], Path] = {
        key: paths[0] for key, paths in section_path_lists.items() if len(paths) == 1
    }

    lookups = ReplayLookups(
        snapshot_rev=snapshot_rev,
        unique_section_paths=unique_section_paths,
        chapter_members={
            label: frozenset(members) for label, members in chapter_member_sets.items()
        },
        part_members={
            label: frozenset(members) for label, members in part_member_sets.items()
        },
        all_section_labels=frozenset(all_section_labels_set),
    )
    if len(_REPLAY_LOOKUPS_BY_PROVISION_INDEX_CACHE) > 512:
        _REPLAY_LOOKUPS_BY_PROVISION_INDEX_CACHE.clear()
    _REPLAY_LOOKUPS_BY_PROVISION_INDEX_CACHE[cache_key] = (index, lookups)
    return lookups


def snapshot_target_context(
    master: _TargetSnapshotStateLike,
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    target_chapter: str | None,
    lookups: ReplayLookups,
    target_part: str | None = None,
) -> TargetContext:
    """Build ``TargetContext`` from live master state.

    Resolves the target node in ``master.ir`` and captures:

    * ``node_path`` / ``live_node`` — the target itself (None if absent)
    * ``parent_path`` / ``parent_node`` — the enclosing container
    * ``sibling_labels`` — labels of all children of the parent node
    * ``subsection_slots`` — subsection children of the live target section

    Supports the absent-target case: for insert-new families ``live_node``
    will be ``None`` but parent context is still populated.
    """
    unit_kind = target_unit_kind
    ir = master.ir
    expected_child_kind = (
        IRNodeKind.SECTION
        if unit_kind == "section"
        else IRNodeKind.CHAPTER
        if unit_kind == "chapter"
        else IRNodeKind.PART
        if unit_kind == "part"
        else None
    )

    # ------------------------------------------------------------------
    # Resolve target path
    # ------------------------------------------------------------------
    if unit_kind == "section":
        raw_path = master.find_section_path(target_norm, target_chapter, target_part)
    elif unit_kind == "chapter":
        if target_part:
            part_path = master.find("part", target_part)
            part_node = _tops.resolve(ir, part_path) if part_path is not None else None
            chapter_path = _tops.find(part_node, "chapter", target_norm) if part_node is not None else None
            raw_path = part_path + chapter_path if part_path is not None and chapter_path is not None else None
        else:
            raw_path = master.find("chapter", target_norm)
    elif unit_kind == "part":
        raw_path = master.find("part", target_norm)
    else:
        raw_path = master.find_section_path(target_norm, target_chapter, target_part)

    live_node: IRNode | None = _tops.resolve(ir, raw_path) if raw_path is not None else None
    if raw_path is not None and live_node is None:
        raw_path = None
    node_path: Path | None = _path_to_tuple(raw_path)

    # ------------------------------------------------------------------
    # Resolve parent
    # ------------------------------------------------------------------
    raw_parent_path: Path | None = _parent_path(raw_path)
    if raw_parent_path is None:
        if unit_kind == "section" and target_chapter:
            if target_part:
                part_path = master.find("part", target_part)
                part_node = _tops.resolve(ir, part_path) if part_path is not None else None
                chapter_path = _tops.find(part_node, "chapter", target_chapter) if part_node is not None else None
                if part_path is not None and chapter_path is not None:
                    raw_parent_path = part_path + chapter_path
            if raw_parent_path is None:
                raw_parent_path = master.find("chapter", target_chapter)
        elif unit_kind == "chapter" and target_part:
            raw_parent_path = master.find("part", target_part)
        if raw_parent_path is None:
            raw_parent_path = ()
    parent_path: Path | None = _path_to_tuple(raw_parent_path)
    parent_node: IRNode | None = (
        _tops.resolve(ir, raw_parent_path) if raw_parent_path is not None else ir  # target is a top-level child of body
    )

    # ------------------------------------------------------------------
    # Sibling labels from parent
    # ------------------------------------------------------------------
    if parent_node is not None:
        sibling_labels: tuple[str, ...] = tuple(
            child.label
            for child in parent_node.children
            if expected_child_kind is not None and child.kind is expected_child_kind and child.label
        )
    else:
        sibling_labels = ()

    # ------------------------------------------------------------------
    # Subsection slots from live target node (sections only)
    # ------------------------------------------------------------------
    subsection_slots: tuple[LiveSubsectionSlot, ...] = ()
    if live_node is not None and unit_kind == "section":
        slots: list[LiveSubsectionSlot] = []
        ordinal = 0
        for child in live_node.children:
            if child.kind == IRNodeKind.SUBSECTION:
                ordinal += 1
                slots.append(_make_subsection_slot(ordinal, child))
        subsection_slots = tuple(slots)

    return TargetContext(
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
        target_chapter=target_chapter,
        target_part=target_part,
        node_path=node_path,
        parent_path=parent_path,
        live_node=live_node,
        parent_node=parent_node,
        sibling_labels=sibling_labels,
        subsection_slots=subsection_slots,
    )


# ---------------------------------------------------------------------------
# PayloadElaborationContext
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PayloadElaborationContext:
    """Typed context for payload normalization — replaces raw master access.

    Derived from TargetContext + ReplayLookups.  Carries the full local live
    subtree for omission/text/tree-sensitive work, plus precomputed indexes
    for repeated normalized lookups.

    Rule: arbitrary depth inside a bounded snapshot is fine.
    Arbitrary breadth over the live master is not.

    Dependency classes for helpers below _elaborate_group:

    - Class 1 (amendment-only): no live state — use PayloadSurface only
    - Class 2 (local live subtree): traverse ctx.live_node
    - Class 3 (replay topology): use ctx.lookups
    - Class 4 (ambient master): FORBIDDEN below _elaborate_group
    """

    # Target identity (copied from TargetContext)
    target_unit_kind: TargetUnitKind
    target_norm: str
    target_chapter: str | None
    target_part: str | None

    # Bounded local snapshot — traversal allowed to any depth
    live_node: IRNode | None
    parent_node: IRNode | None

    # From TargetContext
    subsection_slots: tuple[LiveSubsectionSlot, ...]

    # Precomputed indexes (high fan-out across helpers)
    live_subsections: tuple[IRNode, ...]
    subsection_by_label: Mapping[str, IRNode]  # label -> subsection node
    item_index: Mapping[tuple[int, str], IRNode]  # (subsection_ordinal, item_label) -> node
    row_anchor_index: Mapping[str, IRNode]  # normalized anchor text -> node
    container_member_labels: frozenset[str] | None

    # Bounded global facts only
    lookups: ReplayLookups

    # A source-pair seam may prove that an operation-language row anchor and
    # the payload-language row anchor name the same structural table row.  The
    # map is deliberately a narrow, source-bound carrier; it is not a
    # language dictionary and is never consulted outside named-row lowering.
    row_anchor_aliases: Mapping[str, str] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        if self.live_node is None:
            if self.live_subsections:
                raise ValueError("PayloadElaborationContext without live_node cannot carry live_subsections")
            if self.subsection_by_label or self.item_index or self.row_anchor_index:
                raise ValueError("PayloadElaborationContext without live_node cannot carry live-derived indexes")
        else:
            direct_subsections = tuple(child for child in self.live_node.children if child.kind == IRNodeKind.SUBSECTION)
            if self.live_subsections != direct_subsections:
                raise ValueError("PayloadElaborationContext.live_subsections must match direct live subsections")
        if self.container_member_labels is not None and self.target_chapter is None:
            raise ValueError("PayloadElaborationContext.container_member_labels requires target_chapter")
        if any(ordinal < 1 or ordinal > len(self.live_subsections) for ordinal, _label in self.item_index):
            raise ValueError("PayloadElaborationContext.item_index ordinals must refer to live_subsections")
        object.__setattr__(
            self,
            "row_anchor_aliases",
            freeze_mapping(dict(self.row_anchor_aliases)),
        )


def build_payload_elaboration_context(
    target_ctx: TargetContext,
    lookups: ReplayLookups,
    *,
    row_anchor_normalizer: Callable[[str], str] = _identity_row_anchor_normalizer,
    row_anchor_aliases: Mapping[str, str] | None = None,
) -> PayloadElaborationContext:
    """Build PayloadElaborationContext from TargetContext + ReplayLookups.

    Copies target identity fields and live snapshot from target_ctx, then
    builds the precomputed indexes over the live subsection children:

    * ``live_subsections`` — tuple of subsection children of live_node
    * ``subsection_by_label`` — {label: node} for labelled subsections
    * ``item_index`` — {(subsection_ordinal, item_label): paragraph_node}
      where subsection_ordinal is the 1-based ordinal of the parent subsection
      and item_label is the paragraph's label attribute
    * ``row_anchor_index`` — {normalized_anchor_text: paragraph_node}
      for paragraph children of subsections that carry a row_anchor attr
    * ``container_member_labels`` — frozenset of member section labels for
      the enclosing chapter, or None if target_chapter is absent
    """
    live_node = target_ctx.live_node

    # Build live_subsections and subsection_by_label
    live_subsections_list: list[IRNode] = []
    subsection_by_label: dict[str, IRNode] = {}
    if live_node is not None:
        for child in live_node.children:
            if child.kind == IRNodeKind.SUBSECTION:
                live_subsections_list.append(child)
                if child.label:
                    subsection_by_label[child.label] = child

    live_subsections: tuple[IRNode, ...] = tuple(live_subsections_list)

    # Build item_index and row_anchor_index
    # item_index: (subsection_ordinal, paragraph_label) -> paragraph node
    # row_anchor_index: normalized row_anchor attr text -> paragraph node
    item_index_dict: dict[tuple[int, str], IRNode] = {}
    row_anchor_index_dict: dict[str, IRNode] = {}
    for ordinal, sub in enumerate(live_subsections, start=1):
        for child in sub.children:
            if child.kind in {IRNodeKind.PARAGRAPH, IRNodeKind.ITEM}:
                if child.label:
                    item_index_dict[(ordinal, child.label)] = child
                row_anchor = row_anchor_normalizer(child.attrs.get("row_anchor") or "")
                if row_anchor:
                    row_anchor_index_dict[row_anchor] = child

    # container_member_labels from chapter membership in lookups
    container_member_labels: frozenset[str] | None = None
    if target_ctx.target_chapter is not None:
        container_member_labels = lookups.chapter_members.get(target_ctx.target_chapter)

    return PayloadElaborationContext(
        target_unit_kind=target_ctx.target_unit_kind,
        target_norm=target_ctx.target_norm,
        target_chapter=target_ctx.target_chapter,
        target_part=target_ctx.target_part,
        live_node=live_node,
        parent_node=target_ctx.parent_node,
        subsection_slots=target_ctx.subsection_slots,
        live_subsections=live_subsections,
        subsection_by_label=subsection_by_label,
        item_index=item_index_dict,
        row_anchor_index=row_anchor_index_dict,
        row_anchor_aliases=dict(row_anchor_aliases or {}),
        container_member_labels=container_member_labels,
        lookups=lookups,
    )
