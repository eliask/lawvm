"""Typed StructuralTransformPlan for large-restructure amendments.

When an amendment contains chapter/part inserts alongside cross-container
moves, renumber operations, or a high proportion of uncovered body, the
standard leaf-level replay is insufficient.  A StructuralTransformPlan
captures the restructure intent so that:

  1. Moves / relabels are identified first.
  2. Subtree claims under new chapter/part nodes are carried along.
  3. Leaf replacements are ordered after the structural scaffold is laid.

Plan building: ``build_restructure_plan()`` constructs the plan from
clause-surface data and body coverage.

Plan execution: ``execute_restructure_plan()`` applies MOVE and RELABEL
ops to the IR state tree via copy-on-write rebuilds.  Other op kinds
(INSERT_SUBTREE, REPLACE_LEAF, etc.) are handled by existing replay paths
and are skipped by the executor.

Types are Finland-specific and live in the finland frontend, not in core.
"""

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, assert_never

from lawvm.core.canonical_intent import Relabel
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.phase_result import Finding
from lawvm.finland.source_pathology import build_recodification_source_chain_gap_pathology
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.totalization import FailureClass, NoopIdempotent, Reject
from lawvm.core import tree_ops as _tops
from lawvm.contracts import WireValue
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.relabel_identity import RelabelParentKey
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.finland.totalization_table import FI_TOTALIZATION_TABLE

if TYPE_CHECKING:
    from lawvm.finland.migration_ledger import MigrationLedger

logger = logging.getLogger(__name__)

FI_RESTRUCTURE_RELABEL_MIGRATION_LEDGER_LOOKUP_RULE_ID = (
    "fi.restructure.relabel_migration_ledger_lookup"
)
FI_RESTRUCTURE_RELABEL_STRUCTURAL_LABEL_ALIAS_LOOKUP_RULE_ID = (
    "fi.restructure.relabel_structural_label_alias_lookup"
)
_COORDINATED_SAME_LABEL_SECTION_MOVE_RULE_ID = (
    "fi.coordinated_same_label_section_move"
)

@dataclass(frozen=True, slots=True)
class _RestructureTargetView:
    """Typed target fields used by restructure-signal and plan construction."""

    target_unit_kind: str
    target_section: str
    target_chapter: str | None
    target_part: str | None
    target_paragraph: int | None
    target_item: str | None
    target_special: str | None


def _restructure_target_view(op: AmendmentOp) -> _RestructureTargetView:
    selector = op.target_selector
    focus = selector.relative_path[0]
    target_chapter: str | None = None
    target_part: str | None = None
    for segment in selector.scope.path:
        if segment.kind == "chapter":
            target_chapter = segment.label
        elif segment.kind == "part":
            target_part = segment.label
    target_paragraph: int | None = None
    target_item: str | None = None
    for segment in selector.relative_path[1:]:
        if segment.kind == "subsection":
            target_paragraph = int(segment.label)
        elif segment.kind == "item":
            target_item = segment.label
    return _RestructureTargetView(
        target_unit_kind=focus.kind,
        target_section=focus.label,
        target_chapter=target_chapter,
        target_part=target_part,
        target_paragraph=target_paragraph,
        target_item=target_item,
        target_special=selector.special_raw,
    )

OwnedRelabelSignature = tuple[
    tuple[tuple[str, str], ...],
    tuple[tuple[str, str], ...],
]


@dataclass(slots=True)
class _RelabelLookupCache:
    """Per-plan path candidate cache for immutable relabel tree snapshots."""

    active_tree: IRNode | None = None
    exact_paths: dict[tuple[int, str, str], tuple[tuple[tuple[str, str], ...], ...]] = field(
        default_factory=dict
    )
    structural_paths: dict[tuple[int, str, str], tuple[tuple[tuple[str, str], ...], ...]] = field(
        default_factory=dict
    )
    exact_label_index: _tops.LabelIndex | None = None


def _prepare_relabel_lookup_cache(
    tree: IRNode,
    lookup_cache: _RelabelLookupCache | None,
) -> None:
    if lookup_cache is None or lookup_cache.active_tree is tree:
        return
    lookup_cache.active_tree = tree
    lookup_cache.exact_paths.clear()
    lookup_cache.structural_paths.clear()
    lookup_cache.exact_label_index = None


def _find_all_relabel_candidates(
    tree: IRNode,
    kind: str,
    label: str,
    *,
    lookup_cache: _RelabelLookupCache | None = None,
) -> tuple[tuple[tuple[str, str], ...], ...]:
    """Return exact label candidates, indexing only repeatedly queried snapshots."""
    if lookup_cache is None or not label:
        return tuple(_tops.find_all(tree, kind, label))
    _prepare_relabel_lookup_cache(tree, lookup_cache)

    tree_id = id(tree)
    cache_key = (tree_id, kind, label)
    cached = lookup_cache.exact_paths.get(cache_key)
    if cached is not None:
        return cached

    label_index = lookup_cache.exact_label_index
    if label_index is None:
        label_index = _tops.build_provision_label_index(tree)
        lookup_cache.exact_label_index = label_index

    candidates = tuple(_tops.find_all(tree, kind, label, label_index=label_index))
    lookup_cache.exact_paths[cache_key] = candidates
    return candidates


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class RestructureSignal(Enum):
    """Observable signals that indicate a large-restructure amendment."""

    CHAPTER_INSERT = "chapter_insert"
    PART_INSERT = "part_insert"
    CROSS_CONTAINER_MOVE = "cross_container_move"
    RELABEL = "relabel"
    HIGH_UNCOVERED_BODY = "high_uncovered_body"


class TransformOpKind(Enum):
    """Ordered operation kinds for structural transform execution.

    Ordering contract (lower ordinal = must execute first):
      1. MOVE / RELABEL — reposition or rename structural containers
      2. INSERT_SUBTREE — insert new chapter/part with claimed children
      3. REPLACE_SUBTREE — replace an existing subtree wholesale
      4. REPLACE_LEAF — replace a single section/subsection leaf
      5. REPEAL_NODE — repeal a node (leaf or container)

    Callers that iterate ops to execute them should sort by
    ``TransformOpKind.execution_order()``.
    """

    MOVE = "move"
    RELABEL = "relabel"
    INSERT_SUBTREE = "insert_subtree"
    REPLACE_SUBTREE = "replace_subtree"
    REPLACE_LEAF = "replace_leaf"
    REPEAL_NODE = "repeal_node"

    def execution_order(self) -> int:
        """Return a stable execution-order key (lower = earlier)."""
        _ORDER: dict[str, int] = {
            "move": 0,
            "relabel": 0,
            "insert_subtree": 1,
            "replace_subtree": 2,
            "replace_leaf": 3,
            "repeal_node": 4,
        }
        return _ORDER.get(self.value, 99)


# ---------------------------------------------------------------------------
# StructuralTransformOp
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StructuralTransformOp:
    """One atomic operation within a StructuralTransformPlan.

    ``target`` is a normalized address string (e.g. "chapter:3" or
    "chapter:3/section:20").  ``destination`` is used for MOVE ops.
    ``payload_claim_ids`` lists the body units (ObservedBodyUnit.unit_id)
    claimed as payload for this op — used for subtree INSERT/REPLACE.
    """

    kind: TransformOpKind
    target: str
    destination: str | None = None
    payload_claim_ids: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    op_id: str = ""
    sequence: int = 0

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "kind": self.kind.value,
            "target": self.target,
            "destination": self.destination,
            "payload_claim_ids": list(self.payload_claim_ids),
            "notes": list(self.notes),
            "op_id": self.op_id,
            "sequence": self.sequence,
        }


# ---------------------------------------------------------------------------
# StructuralTransformPlan
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StructuralTransformPlan:
    """Plan for replaying a large-restructure amendment.

    ``signals`` records why this plan was built (the detected restructure
    evidence).  ``ops`` is the ordered sequence of operations to execute
    — callers should iterate in the order given or sort by
    ``op.kind.execution_order()``.  ``confidence`` is in [0, 1] and
    reflects confidence that the plan correctly models the restructure
    intent (lower = more speculative).

    The plan is built from clause-surface data and body coverage; it
    describes structural intent.  MOVE and RELABEL ops are executed by
    ``execute_restructure_plan()`` before leaf-level replay proceeds.
    Other op kinds (INSERT_SUBTREE, REPLACE_LEAF, etc.) are handled by
    the standard replay pipeline.
    """

    statute_id: str
    amendment_id: str
    signals: tuple[RestructureSignal, ...]
    ops: tuple[StructuralTransformOp, ...]
    confidence: float

    @property
    def has_unexecuted_ops(self) -> bool:
        """True if any ops require future execution (MOVE/RELABEL)."""
        return any(op.kind in (TransformOpKind.MOVE, TransformOpKind.RELABEL) for op in self.ops)

    @property
    def ops_ordered(self) -> tuple[StructuralTransformOp, ...]:
        """Ops sorted by execution order (stable sort, preserves tie order)."""
        return tuple(sorted(self.ops, key=lambda op: op.kind.execution_order()))

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "statute_id": self.statute_id,
            "amendment_id": self.amendment_id,
            "signals": [s.value for s in self.signals],
            "ops": [op.to_dict() for op in self.ops_ordered],
            "confidence": self.confidence,
            "has_unexecuted_ops": self.has_unexecuted_ops,
        }


# ---------------------------------------------------------------------------
# Plan builder
# ---------------------------------------------------------------------------

# Thresholds for restructure detection
_CHAPTER_INSERT_UNCOV_RATIO_THRESHOLD = 0.5
_CHAPTER_INSERT_TOTAL_UNITS_THRESHOLD = 10


def detect_restructure_signals(
    *,
    ops: list[AmendmentOp],
    uncov_ratio: float,
    total_units: int,
) -> tuple[RestructureSignal, ...]:
    """Detect which restructure signals are present for an amendment.

    Returns an empty tuple if no signals are detected.
    """
    signals: list[RestructureSignal] = []

    has_chapter_insert = any(_restructure_target_view(op).target_unit_kind == "chapter" and op.op_type == OpType.INSERT for op in ops)
    has_part_insert = any(_restructure_target_view(op).target_unit_kind == "part" and op.op_type == OpType.INSERT for op in ops)
    has_renumber = any(op.op_type == OpType.RENUMBER for op in ops)

    if has_chapter_insert:
        signals.append(RestructureSignal.CHAPTER_INSERT)
    if has_part_insert:
        signals.append(RestructureSignal.PART_INSERT)
    if has_renumber:
        signals.append(RestructureSignal.RELABEL)
    if (
        total_units > _CHAPTER_INSERT_TOTAL_UNITS_THRESHOLD
        and uncov_ratio > _CHAPTER_INSERT_UNCOV_RATIO_THRESHOLD
    ):
        signals.append(RestructureSignal.HIGH_UNCOVERED_BODY)

    return tuple(signals)


def build_restructure_plan(
    statute_id: str,
    amendment_id: str,
    *,
    ops: list[AmendmentOp],
    uncov_ratio: float,
    total_units: int,
    body_unit_ids_by_chapter: dict[tuple[str, str], list[str]] | None = None,
) -> StructuralTransformPlan | None:
    """Build a StructuralTransformPlan when restructure signals are present.

    Returns None if no signals are detected (not a restructure amendment).

    ``body_unit_ids_by_chapter`` maps ``(part_label, chapter_label)`` to the
    list of body-unit IDs that fall under that chapter. When provided, chapter
    INSERT ops are augmented with the body-unit IDs of their claimed sections
    as subtree payload claims.

    Op ordering in the returned plan: MOVE/RELABEL < INSERT_SUBTREE <
    REPLACE_SUBTREE < REPLACE_LEAF < REPEAL_NODE.
    """
    signals = detect_restructure_signals(
        ops=ops,
        uncov_ratio=uncov_ratio,
        total_units=total_units,
    )
    if not signals:
        return None

    body_unit_ids_by_chapter = body_unit_ids_by_chapter or {}

    transform_ops: list[StructuralTransformOp] = []
    seen_transform_ops: set[StructuralTransformOp] = set()

    def _normalize_label(kind: str, label: str) -> str:
        if not label:
            return label
        if kind in {"part", "chapter", "section"}:
            return _norm_num_token(label)
        return label

    def _address_to_string(path: tuple[tuple[str, str], ...] | list[tuple[str, str]]) -> str:
        return "/".join(
            f"{kind}:{_normalize_label(kind, label)}"
            for kind, label in path
            if label
        )

    for op in ops:
        op_type = op.op_type
        source_op_id = op.op_id or (op.lo.op_id if op.lo is not None else "")
        source_sequence = op.lo.sequence if op.lo is not None else 0
        view = _restructure_target_view(op)
        target_unit_kind = view.target_unit_kind
        target_section = _normalize_label("section", str(view.target_section or ""))
        target_chapter = _normalize_label("chapter", str(view.target_chapter or ""))
        target_part = _normalize_label("part", str(view.target_part or ""))

        is_chapter = target_unit_kind == "chapter"
        is_part = target_unit_kind == "part"
        is_section = target_unit_kind == "section"

        match op_type:
            case OpType.RENUMBER:
                # The canonical coordinated move already owns exact source and
                # destination addresses and lowers to a typed Move intent. Keep
                # it on the ordinary apply seam so that seam emits the
                # cross-parent WriteReceipt and MigrationEvent. Treating it as a
                # restructure RELABEL would erase the move distinction, record
                # ``kind=renumber``, and suppress the per-op receipt.
                if (
                    op.witness_rule_id
                    == _COORDINATED_SAME_LABEL_SECTION_MOVE_RULE_ID
                    and op.move_clause_target_unit_kind in {"chapter", "part"}
                    and op.lo is not None
                    and op.lo.destination is not None
                    and op.lo.target.parent()
                    != op.lo.destination.parent()
                ):
                    continue
                is_root_relabel = (
                    view.target_paragraph is None
                    and not view.target_item
                    and not view.target_special
                )
                if not is_root_relabel:
                    continue
                destination_addr = None
                if op.lo is not None and op.lo.target is not None:
                    target_addr = _address_to_string(op.lo.target.path)
                elif is_chapter:
                    if target_section:
                        target_addr = (
                            f"part:{target_part}/chapter:{target_section}"
                            if target_part
                            else f"chapter:{target_section}"
                        )
                    else:
                        target_addr = (
                            f"part:{target_part}/chapter:{target_chapter}"
                            if target_part and target_chapter
                            else f"chapter:{target_chapter}"
                        )
                elif is_part:
                    target_addr = f"part:{target_section}" if target_section else f"part:{target_part}"
                elif is_section:
                    target_addr = (
                        (
                            f"part:{target_part}/chapter:{target_chapter}/section:{target_section}"
                            if target_part
                            else f"chapter:{target_chapter}/section:{target_section}"
                        )
                        if target_chapter
                        else (
                            f"part:{target_part}/section:{target_section}"
                            if target_part
                            else f"section:{target_section}"
                        )
                    )
                else:
                    target_addr = target_section
                if op.lo is not None and op.lo.destination is not None:
                    destination_addr = _address_to_string(op.lo.destination.path)
                op_out = StructuralTransformOp(
                    kind=TransformOpKind.RELABEL,
                    target=target_addr,
                    destination=destination_addr,
                    notes=("from_amendment_op",),
                    op_id=source_op_id,
                    sequence=source_sequence,
                )
                if op_out not in seen_transform_ops:
                    seen_transform_ops.add(op_out)
                    transform_ops.append(op_out)

            case OpType.INSERT:
                if is_chapter and target_section:
                    chapter_label = target_section
                    chapter_key = (target_part, chapter_label)
                    # Gather body units under this chapter as subtree payload claims
                    subtree_ids = tuple(body_unit_ids_by_chapter[chapter_key] if chapter_key in body_unit_ids_by_chapter else [])
                    target_addr = (
                        f"part:{target_part}/chapter:{chapter_label}"
                        if target_part
                        else f"chapter:{chapter_label}"
                    )
                    note = "chapter_insert_subtree"
                    if subtree_ids:
                        note = f"chapter_insert_subtree:{len(subtree_ids)}_children"
                    op_out = StructuralTransformOp(
                        kind=TransformOpKind.INSERT_SUBTREE,
                        target=target_addr,
                        payload_claim_ids=subtree_ids,
                        notes=(note,),
                        op_id=source_op_id,
                        sequence=source_sequence,
                    )
                    if op_out not in seen_transform_ops:
                        seen_transform_ops.add(op_out)
                        transform_ops.append(op_out)
                elif is_part and target_section:
                    op_out = StructuralTransformOp(
                        kind=TransformOpKind.INSERT_SUBTREE,
                        target=f"part:{_normalize_label('part', target_section)}",
                        notes=("part_insert_subtree",),
                        op_id=source_op_id,
                        sequence=source_sequence,
                    )
                    if op_out not in seen_transform_ops:
                        seen_transform_ops.add(op_out)
                        transform_ops.append(op_out)
                elif is_section and target_section:
                    target_addr = (
                        (
                            f"part:{target_part}/chapter:{target_chapter}/section:{target_section}"
                            if target_part
                            else f"chapter:{target_chapter}/section:{target_section}"
                        )
                        if target_chapter
                        else (
                            f"part:{target_part}/section:{target_section}"
                            if target_part
                            else f"section:{target_section}"
                        )
                    )
                    op_out = StructuralTransformOp(
                        kind=TransformOpKind.REPLACE_LEAF,
                        target=target_addr,
                        notes=("section_insert",),
                        op_id=source_op_id,
                        sequence=source_sequence,
                    )
                    if op_out not in seen_transform_ops:
                        seen_transform_ops.add(op_out)
                        transform_ops.append(op_out)

            case OpType.REPLACE:
                if is_chapter and target_section:
                    op_out = StructuralTransformOp(
                        kind=TransformOpKind.REPLACE_SUBTREE,
                        target=(
                            f"part:{target_part}/chapter:{target_section}"
                            if target_part
                            else f"chapter:{target_section}"
                        ),
                        notes=("chapter_replace",),
                        op_id=source_op_id,
                        sequence=source_sequence,
                    )
                    if op_out not in seen_transform_ops:
                        seen_transform_ops.add(op_out)
                        transform_ops.append(op_out)
                elif is_section and target_section:
                    target_addr = (
                        (
                            f"part:{target_part}/chapter:{target_chapter}/section:{target_section}"
                            if target_part
                            else f"chapter:{target_chapter}/section:{target_section}"
                        )
                        if target_chapter
                        else (
                            f"part:{target_part}/section:{target_section}"
                            if target_part
                            else f"section:{target_section}"
                        )
                    )
                    op_out = StructuralTransformOp(
                        kind=TransformOpKind.REPLACE_LEAF,
                        target=target_addr,
                        notes=("section_replace",),
                        op_id=source_op_id,
                        sequence=source_sequence,
                    )
                    if op_out not in seen_transform_ops:
                        seen_transform_ops.add(op_out)
                        transform_ops.append(op_out)

            case OpType.REPEAL:
                if is_chapter and target_section:
                    op_out = StructuralTransformOp(
                        kind=TransformOpKind.REPEAL_NODE,
                        target=(
                            f"part:{target_part}/chapter:{target_section}"
                            if target_part
                            else f"chapter:{target_section}"
                        ),
                        notes=("chapter_repeal",),
                        op_id=source_op_id,
                        sequence=source_sequence,
                    )
                    if op_out not in seen_transform_ops:
                        seen_transform_ops.add(op_out)
                        transform_ops.append(op_out)
                elif is_section and target_section:
                    target_addr = (
                        (
                            f"part:{target_part}/chapter:{target_chapter}/section:{target_section}"
                            if target_part
                            else f"chapter:{target_chapter}/section:{target_section}"
                        )
                        if target_chapter
                        else (
                            f"part:{target_part}/section:{target_section}"
                            if target_part
                            else f"section:{target_section}"
                        )
                    )
                    op_out = StructuralTransformOp(
                        kind=TransformOpKind.REPEAL_NODE,
                        target=target_addr,
                        notes=("section_repeal",),
                        op_id=source_op_id,
                        sequence=source_sequence,
                    )
                    if op_out not in seen_transform_ops:
                        seen_transform_ops.add(op_out)
                        transform_ops.append(op_out)
            case _ as unreachable:
                assert_never(unreachable)

    # Coalesce exact duplicate transform ops while preserving first-seen order.
    # Recovery/restructure planning can observe the same normalized section
    # target through multiple fine-grained ops. The plan must carry one
    # structural leaf rewrite per exact target/op shape, not replay the same
    # structural rewrite repeatedly and rely on replay-fold dedup to recover.
    seen_transform_ops: set[StructuralTransformOp] = set()
    coalesced_transform_ops: list[StructuralTransformOp] = []
    for transform_op in transform_ops:
        if transform_op in seen_transform_ops:
            continue
        seen_transform_ops.add(transform_op)
        coalesced_transform_ops.append(transform_op)

    # Sort by execution order
    transform_ops_sorted = tuple(sorted(coalesced_transform_ops, key=lambda op: op.kind.execution_order()))

    # Confidence: lower when we have MOVE/RELABEL ops (future execution needed)
    # or when the uncov ratio is very high (may be wholesale replacement).
    has_relabel = any(op.kind == TransformOpKind.RELABEL for op in transform_ops_sorted)
    plan_confidence: float
    if has_relabel and uncov_ratio > 0.8:
        plan_confidence = 0.4
    elif has_relabel:
        plan_confidence = 0.6
    elif uncov_ratio > 0.8:
        plan_confidence = 0.5
    else:
        plan_confidence = 0.75

    return StructuralTransformPlan(
        statute_id=statute_id,
        amendment_id=amendment_id,
        signals=signals,
        ops=transform_ops_sorted,
        confidence=plan_confidence,
    )


# ---------------------------------------------------------------------------
# Address parsing
# ---------------------------------------------------------------------------


def _parse_address(address: str) -> list[tuple[str, str]]:
    """Parse a plan address string into a path of (kind, label) pairs.

    Examples:
        "chapter:3"            → [("chapter", "3")]
        "chapter:3/section:20" → [("chapter", "3"), ("section", "20")]
        "section:5"            → [("section", "5")]
    """
    parts: list[tuple[str, str]] = []
    for segment in address.split("/"):
        if ":" not in segment:
            continue
        kind, label = segment.split(":", 1)
        norm_kind = kind.strip()
        norm_label = label.strip()
        if norm_kind in {"part", "chapter", "section"}:
            norm_label = _norm_num_token(norm_label)
        parts.append((norm_kind, norm_label))
    return parts


def _same_parsed_relabel_address(
    target_path: list[tuple[str, str]],
    dest_path: list[tuple[str, str]],
) -> bool:
    """True when a relabel's source and destination name the same address."""
    if not target_path or not dest_path:
        return False
    if len(dest_path) == 1 and target_path[-1][0] == dest_path[-1][0]:
        kind, target_label = target_path[-1]
        _dest_kind, dest_label = dest_path[-1]
        if kind in {"part", "chapter", "section"}:
            return _norm_num_token(target_label) == _norm_num_token(dest_label)
        return target_label == dest_label
    if len(target_path) != len(dest_path):
        return False
    return tuple(
        (
            kind,
            _norm_num_token(label) if kind in {"part", "chapter", "section"} else label,
        )
        for kind, label in target_path
    ) == tuple(
        (
            kind,
            _norm_num_token(label) if kind in {"part", "chapter", "section"} else label,
        )
        for kind, label in dest_path
    )


def _relabel_destination_path_in_target_frame(
    target_path: list[tuple[str, str]],
    dest_path: list[tuple[str, str]],
) -> list[tuple[str, str]]:
    """Expand a leaf-only relabel destination in its typed source-parent frame."""
    if (
        len(dest_path) == 1
        and target_path
        and target_path[-1][0] == dest_path[-1][0]
    ):
        return [*target_path[:-1], dest_path[-1]]
    return dest_path


def _find_paths_by_structural_label(
    tree: IRNode,
    kind: str,
    label: str,
) -> list[tuple[tuple[str, str], ...]]:
    """Return live paths whose structural label normalizes to the target token."""
    norm_label = _norm_num_token(label)
    matches: list[tuple[tuple[str, str], ...]] = []

    def _walk(node: IRNode, prefix: tuple[tuple[str, str], ...]) -> None:
        for child in node.children:
            child_kind = child.kind.value
            child_label = child.label or ""
            child_path = prefix + ((child_kind, child_label),)
            if child_kind == kind and _norm_num_token(child_label) == norm_label:
                matches.append(child_path)
            _walk(child, child_path)

    _walk(tree, ())
    return matches


def _found_via_structural_label_alias(
    tree: IRNode,
    target_path: list[tuple[str, str]],
    found_path: tuple[tuple[str, str], ...],
    *,
    lookup_cache: _RelabelLookupCache | None = None,
) -> bool:
    """True when lookup matched only through Finland structural-label normalization."""
    if not target_path:
        return False
    leaf_kind, leaf_label = target_path[-1]
    if leaf_kind not in {"part", "chapter", "section"}:
        return False
    exact_matches = _find_all_relabel_candidates(
        tree,
        leaf_kind,
        leaf_label,
        lookup_cache=lookup_cache,
    )
    if exact_matches:
        return False
    return _norm_num_token(found_path[-1][1]) == _norm_num_token(leaf_label)


def _find_path_by_suffix(
    tree: IRNode,
    target_path: list[tuple[str, str]],
    *,
    lookup_cache: _RelabelLookupCache | None = None,
) -> tuple[tuple[str, str], ...] | None:
    """Find a live tree path whose suffix matches the plan-owned target path."""
    if not target_path:
        return None
    leaf_kind, leaf_label = target_path[-1]
    candidates = _find_all_relabel_candidates(
        tree,
        leaf_kind,
        leaf_label,
        lookup_cache=lookup_cache,
    )
    if not candidates and leaf_kind in {"part", "chapter", "section"}:
        structural_cache_key = (id(tree), leaf_kind, _norm_num_token(leaf_label))
        if lookup_cache is not None:
            candidates = lookup_cache.structural_paths.get(structural_cache_key)
            if candidates is None:
                candidates = tuple(_find_paths_by_structural_label(tree, leaf_kind, leaf_label))
                lookup_cache.structural_paths[structural_cache_key] = candidates
        else:
            candidates = tuple(_find_paths_by_structural_label(tree, leaf_kind, leaf_label))
    target_suffix = tuple(target_path)

    def _normalize_path(
        path: tuple[tuple[str, str], ...],
    ) -> tuple[tuple[str, str], ...]:
        return tuple(
            (
                kind,
                _norm_num_token(label) if kind in {"part", "chapter", "section"} else label,
            )
            for kind, label in path
        )

    normalized_target_suffix = _normalize_path(target_suffix)
    for candidate in candidates:
        if len(candidate) < len(target_suffix):
            continue
        if _normalize_path(tuple(candidate[-len(target_suffix):])) == normalized_target_suffix:
            return tuple(candidate)
    return None


def _strip_hcontainer_from_path(
    path: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...]:
    """Drop editorial hcontainer wrappers from a legal-address path."""
    return tuple(step for step in path if step[0] != "hcontainer")


def _resolve_live_section_snapshot_path(
    tree: IRNode,
    applied_path: tuple[tuple[str, str], ...],
    *,
    lookup_cache: _RelabelLookupCache | None = None,
) -> tuple[tuple[str, str], ...] | None:
    """Map a relabel-time path to the live post-plan section address.

    Section relabels can record an amendment-frame or pre-part-relabel path.
    Later grouped part relabels may move the section container before snapshot
    emission runs against the final replay-fold tree.
    """
    stripped = _strip_hcontainer_from_path(applied_path)
    if not stripped or stripped[-1][0] != "section":
        return None
    if _tops.resolve(tree, stripped) is not None:
        return stripped
    internal_prefixes = (("hcontainer", ""), ("hcontainer", "statuteProvisionsWrapper"))
    for prefix in internal_prefixes:
        if _tops.resolve(tree, (prefix,) + stripped) is not None:
            return stripped
    found = _find_path_by_suffix(tree, list(stripped), lookup_cache=lookup_cache)
    if found is not None:
        return _strip_hcontainer_from_path(found)
    if len(stripped) >= 3 and stripped[0][0] == "part":
        found = _find_path_by_suffix(tree, list(stripped[1:]), lookup_cache=lookup_cache)
        if found is not None:
            return _strip_hcontainer_from_path(found)
    return None


def _resolve_section_node_at_live_path(
    tree: IRNode,
    live_path: tuple[tuple[str, str], ...],
) -> IRNode | None:
    """Resolve one section node from a legal address or internal hcontainer path."""
    node = _tops.resolve(tree, live_path)
    if node is not None:
        return node
    for prefix in (("hcontainer", ""), ("hcontainer", "statuteProvisionsWrapper")):
        node = _tops.resolve(tree, (prefix,) + live_path)
        if node is not None:
            return node
    return None


def _tree_has_part_nodes(tree: IRNode) -> bool:
    stack = [tree]
    while stack:
        node = stack.pop()
        if node.kind is IRNodeKind.PART:
            return True
        stack.extend(reversed(node.children))
    return False


def _find_path_in_pre_partification_frame(
    tree: IRNode,
    target_path: list[tuple[str, str]],
    *,
    lookup_cache: _RelabelLookupCache | None = None,
) -> tuple[tuple[str, str], ...] | None:
    """Resolve part-scoped targets against a pre-partification live tree.

    Some large Finland restructure waves describe targets under newly created
    parts even though the live pre-amendment tree still has only root chapters.
    When the tree has no PART nodes yet, allow a bounded fallback that strips
    one leading part prefix and resolves the remainder in the old frame.
    """
    if _tree_has_part_nodes(tree):
        return None
    if not target_path or target_path[0][0] != "part":
        return None
    return _find_path_by_suffix(tree, target_path[1:], lookup_cache=lookup_cache)


def _find_path_in_loose_trailing_section_frame(
    tree: IRNode,
    target_path: list[tuple[str, str]],
    *,
    part_relabel_sources: dict[str, str] | None = None,
    lookup_cache: _RelabelLookupCache | None = None,
) -> tuple[tuple[str, str], ...] | None:
    """Resolve chapter-scoped section relabels against one loose trailing sibling.

    Some historical Finland pre-wave trees keep the last section of a chapter as
    a loose sibling immediately after the chapter wrapper even though the
    amendment text explicitly scopes the target under that chapter. When the
    chapter exists, the scoped section does not, and there is exactly one loose
    trailing section with the same label immediately after the chapter, allow a
    bounded recovery lookup to that pre-wrapper source leaf.
    """
    if len(target_path) < 2 or target_path[-1][0] != "section" or target_path[-2][0] != "chapter":
        return None
    parent_found = _resolve_relabel_lookup_path(
        tree,
        target_path[:-1],
        part_relabel_sources=part_relabel_sources,
        lookup_cache=lookup_cache,
    )
    if parent_found is None:
        return None
    parent_container_path = tuple(parent_found[:-1])
    parent_container = _tops.resolve(tree, parent_container_path) if parent_container_path else tree
    if parent_container is None:
        return None
    try:
        chapter_index = next(
            idx
            for idx, child in enumerate(parent_container.children)
            if child.kind is IRNodeKind.CHAPTER and _norm_num_token(child.label or "") == _norm_num_token(parent_found[-1][1])
        )
    except StopIteration:
        return None

    target_norm = _norm_num_token(target_path[-1][1])
    scan_index = chapter_index + 1
    candidate_path: tuple[tuple[str, str], ...] | None = None
    while scan_index < len(parent_container.children):
        child = parent_container.children[scan_index]
        if child.kind in {IRNodeKind.CHAPTER, IRNodeKind.PART}:
            break
        if child.kind is not IRNodeKind.SECTION:
            return None
        if _norm_num_token(child.label or "") == target_norm:
            if candidate_path is not None:
                return None
            candidate_path = parent_container_path + (("section", child.label or ""),)
        scan_index += 1
    return candidate_path


def _find_path_in_pre_part_relabel_frame(
    tree: IRNode,
    target_path: list[tuple[str, str]],
    *,
    part_relabel_sources: dict[str, str],
    lookup_cache: _RelabelLookupCache | None = None,
) -> tuple[tuple[str, str], ...] | None:
    """Resolve a part-scoped target against the pre-part-relabel live tree.

    Large Finland restructure waves such as ``2019/371`` can express section
    relabel targets under the amendment's post-relabel part numbering even
    though plan execution still runs against the pre-wave tree. When the plan
    itself also carries a part relabel chain (for example ``IIa`` / ``2a -> 3`` and
    ``3 -> 4``), prefer a bounded one-step rewrite of the leading part label
    back to its source frame before ordinary lookup. This prevents explicit
    post-wave targets from silently hijacking an unrelated live same-label
    provision that already exists under the destination part.
    """
    if not target_path or target_path[0][0] != "part":
        return None
    source_part = part_relabel_sources.get(_norm_num_token(target_path[0][1]))
    if not source_part:
        return None
    remapped_path = [("part", source_part), *target_path[1:]]
    return _find_path_by_suffix(tree, remapped_path, lookup_cache=lookup_cache)


def _candidate_source_paths_for_relabel_lookup(
    target_path: list[tuple[str, str]],
    *,
    part_relabel_sources: dict[str, str] | None = None,
) -> tuple[tuple[tuple[str, str], ...], ...]:
    """Return bounded source-path candidates that relabel lookup may consume.

    This is used only for diagnosis when a later relabel cannot resolve its
    target because an earlier relabel in the same plan already consumed the
    relevant pre-wave source node. Candidates mirror the explicit source path
    and the one-step pre-part remap frame; we deliberately do not broaden this
    to arbitrary lookup fallbacks.
    """
    candidates: list[tuple[tuple[str, str], ...]] = []
    if target_path:
        candidates.append(tuple(target_path))
    if part_relabel_sources and target_path and target_path[0][0] == "part":
        source_part = part_relabel_sources.get(_norm_num_token(target_path[0][1]))
        if source_part:
            remapped = (("part", source_part), *tuple(target_path[1:]))
            if remapped not in candidates:
                candidates.append(remapped)
    return tuple(candidates)


def _resolve_relabel_lookup_path_on_tree(
    tree: IRNode,
    target_path: list[tuple[str, str]],
    *,
    part_relabel_sources: dict[str, str] | None = None,
    lookup_cache: _RelabelLookupCache | None = None,
) -> tuple[tuple[str, str], ...] | None:
    """Resolve one explicit address against the live tree without migration replay."""
    found_path = _find_path_by_suffix(tree, target_path, lookup_cache=lookup_cache)
    if found_path is None:
        if len(target_path) == 1:
            found_path = _tops.find(tree, target_path[-1][0], target_path[-1][1])
    if found_path is None and part_relabel_sources and len(target_path) > 1:
        found_path = _find_path_in_pre_part_relabel_frame(
            tree,
            target_path,
            part_relabel_sources=part_relabel_sources,
            lookup_cache=lookup_cache,
        )
    if found_path is None:
        found_path = _find_path_in_pre_partification_frame(
            tree,
            target_path,
            lookup_cache=lookup_cache,
        )
    if found_path is None:
        found_path = _find_path_in_loose_trailing_section_frame(
            tree,
            target_path,
            part_relabel_sources=part_relabel_sources,
            lookup_cache=lookup_cache,
        )
    return found_path


def _resolve_relabel_lookup_path(
    tree: IRNode,
    target_path: list[tuple[str, str]],
    *,
    part_relabel_sources: dict[str, str] | None = None,
    migration_ledger: "MigrationLedger | None" = None,
    migration_as_of_date: str = "",
    lookup_cache: _RelabelLookupCache | None = None,
) -> tuple[tuple[str, str], ...] | None:
    """Resolve one relabel lookup path using the executor's bounded search rules."""
    found_path = _resolve_relabel_lookup_path_on_tree(
        tree,
        target_path,
        part_relabel_sources=part_relabel_sources,
        lookup_cache=lookup_cache,
    )
    if found_path is not None or migration_ledger is None or not target_path:
        return found_path

    # Amendment-frame relabel targets name pre-wave addresses (e.g. part III
    # after part III→IV). Use as_of_date, not not_before: not_before would
    # exclude prior-wave migrations because effective < current wave date.
    source_address = LegalAddress(path=tuple(target_path))
    migrated = migration_ledger.current_address_with_prefix_migrations(
        source_address,
        as_of_date=migration_as_of_date,
    )
    if migrated.path == source_address.path:
        return None
    migrated_path = list(migrated.path)
    return _resolve_relabel_lookup_path_on_tree(
        tree,
        migrated_path,
        part_relabel_sources=part_relabel_sources,
        lookup_cache=lookup_cache,
    )


def _restore_missing_source_part_alias(
    tree: IRNode,
    found_path: tuple[tuple[str, str], ...],
    *,
    target_part: str,
    source_part: str,
) -> tuple[IRNode, tuple[tuple[str, str], ...]] | None:
    """Restore a named source-part alias before a post-frame leaf relabel.

    A recodification plan can describe descendant relabels in the destination
    part frame while also carrying a part relabel that proves the pre-wave
    source label. If the old source label is absent but the destination part is
    the node found, keep that recovery explicit by relabeling the ancestor part
    back to the source label for the descendant operation. This is intentionally
    bounded to letter-suffix source labels such as ``2a``; numeric-to-numeric part
    chains stay on the ordinary exact lookup path.
    """
    if not source_part or source_part.isdigit():
        return None
    part_index = next(
        (
            idx
            for idx, (kind, label) in enumerate(found_path)
            if kind == "part" and _norm_num_token(label) == _norm_num_token(target_part)
        ),
        None,
    )
    if part_index is None:
        return None
    part_path = found_path[: part_index + 1]
    part_node = _tops.resolve(tree, part_path)
    if part_node is None or part_node.kind is not IRNodeKind.PART:
        return None
    restored_part = _relabel_node(part_node, _norm_num_token(source_part))
    restored_tree = _tops.replace_at(tree, part_path, restored_part)
    restored_path = (
        found_path[:part_index]
        + (("part", _norm_num_token(source_part)),)
        + found_path[part_index + 1 :]
    )
    return restored_tree, restored_path


def _classify_missing_relabel_reason(
    tree: IRNode,
    target_path: list[tuple[str, str]],
    *,
    part_relabel_sources: dict[str, str] | None = None,
    consumed_source_paths: set[tuple[tuple[str, str], ...]] | None = None,
    lookup_cache: _RelabelLookupCache | None = None,
) -> str:
    """Classify why a relabel target could not be resolved.

    The executor must keep missing-target reasons phase-local:
    - a consumed pre-wave source path is distinct from a generic miss
    - a missing leaf under an existing parent is distinct from an absent target
      container produced by a sparse earlier source chain
    """
    if consumed_source_paths:
        candidate_paths = _candidate_source_paths_for_relabel_lookup(
            target_path,
            part_relabel_sources=part_relabel_sources,
        )
        if any(candidate in consumed_source_paths for candidate in candidate_paths):
            return "source_consumed_by_prior_relabel"

    if len(target_path) == 1 and target_path[0][0] == "part":
        return "target_part_absent_in_pre_partification_frame"

    if len(target_path) > 1:
        parent_found = _resolve_relabel_lookup_path(
            tree,
            target_path[:-1],
            part_relabel_sources=part_relabel_sources,
            lookup_cache=lookup_cache,
        )
        if parent_found is not None:
            return "target_leaf_absent_under_existing_parent"

        for depth in range(len(target_path) - 2, 0, -1):
            ancestor_found = _resolve_relabel_lookup_path(
                tree,
                target_path[:depth],
                part_relabel_sources=part_relabel_sources,
                lookup_cache=lookup_cache,
            )
            if ancestor_found is not None:
                return "target_container_absent"

    return "target_not_found"


# ---------------------------------------------------------------------------
# Tree manipulation helpers (copy-on-write)
# ---------------------------------------------------------------------------


def _relabel_node(node: IRNode, new_label: str) -> IRNode:
    """Return a new IRNode with the label changed to ``new_label``.

    Finland replay products are rendered from the IR tree itself, so a relabel
    must retarget the displayed NUM child for structural roots rather than
    keeping a stale heading like ``5 b §`` under a node now labeled ``5 c``.
    """
    new_children = node.children
    if node.kind in {IRNodeKind.SECTION, IRNodeKind.CHAPTER} and node.children:
        replacement_text = f"{new_label} §" if node.kind is IRNodeKind.SECTION else f"{new_label} luku"
        rewritten_children: list[IRNode] = []
        rewrote_num = False
        for child in node.children:
            if not rewrote_num and child.kind is IRNodeKind.NUM:
                rewritten_children.append(
                    IRNode(
                        kind=child.kind,
                        label=child.label,
                        text=replacement_text,
                        attrs=dict(child.attrs),
                        children=child.children,
                    )
                )
                rewrote_num = True
            else:
                rewritten_children.append(child)
        new_children = tuple(rewritten_children)
    return IRNode(
        kind=node.kind,
        label=new_label,
        text=node.text,
        attrs=dict(node.attrs),
        children=new_children,
    )


# ---------------------------------------------------------------------------
# Execution result
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExecutedOp:
    """Record of one executed structural transform operation."""

    op: StructuralTransformOp
    success: bool
    note: str = ""
    reason_code: str = ""
    witness_rule_id: str = ""
    applied_path: tuple[tuple[str, str], ...] | None = None
    snapshot_payload: IRNode | None = None


def _record_pending_source_chain_relabel_lineage(
    op: StructuralTransformOp,
    *,
    reason_code: str,
    migration_ledger: "MigrationLedger | None",
    effective_date: str,
    source_statute: str,
) -> bool:
    """Record explicit relabel lineage for absent future source-chain leaves.

    Recodification waves can rename a provision that is not live yet because an
    earlier-numbered amendment has a later commencement date. The tree must not
    be mutated in that case, but the explicit relabel still owns future lineage
    for delayed inserts into the old address.
    """
    if migration_ledger is None or reason_code != "target_leaf_absent_under_existing_parent":
        return False
    target_path = tuple(_parse_address(op.target))
    dest_path = tuple(_parse_address(op.destination or ""))
    if not target_path or not dest_path:
        return False
    target_kind, _target_label = target_path[-1]
    dest_kind, dest_label = dest_path[-1]
    if target_kind != "section" or dest_kind != "section":
        return False
    if len(target_path) < 2:
        return False
    to_path = target_path[:-1] + ((target_kind, dest_label),)
    migration_ledger.record_renumber(
        LegalAddress(path=target_path),
        LegalAddress(path=to_path),
        effective=effective_date,
        source_statute=source_statute,
        witness={
            "rule_id": "restructure.pending_source_chain_relabel_lineage",
            "reason_code": reason_code,
            "target": op.target,
            "destination": op.destination or "",
        },
    )
    return True


def relabel_structural_label_alias_lookup_finding(
    executed: ExecutedOp,
    *,
    source_statute: str,
) -> Finding | None:
    """Emit observation when a relabel target resolved via structural label aliasing."""
    if (
        not executed.success
        or executed.op.kind is not TransformOpKind.RELABEL
        or executed.witness_rule_id != FI_RESTRUCTURE_RELABEL_STRUCTURAL_LABEL_ALIAS_LOOKUP_RULE_ID
    ):
        return None
    return Finding(
        kind="APPLY.RELABEL_STRUCTURAL_LABEL_ALIAS_LOOKUP",
        role="observation",
        stage="restructure_plan",
        blocking=False,
        source_statute=source_statute,
        detail={
            "message": (
                "Restructure-plan relabel resolved the amendment-frame target through "
                "Finland structural-label normalization."
            ),
            "witness_rule_id": executed.witness_rule_id,
            "target": executed.op.target,
            "destination": executed.op.destination or "",
            "note": executed.note,
        },
    )


def relabel_migration_ledger_lookup_finding(
    executed: ExecutedOp,
    *,
    source_statute: str,
) -> Finding | None:
    """Emit observation when a relabel target resolved via prior migration lineage."""
    if (
        not executed.success
        or executed.op.kind is not TransformOpKind.RELABEL
        or executed.witness_rule_id != FI_RESTRUCTURE_RELABEL_MIGRATION_LEDGER_LOOKUP_RULE_ID
    ):
        return None
    return Finding(
        kind="APPLY.RELABEL_MIGRATION_LEDGER_LOOKUP",
        role="observation",
        stage="restructure_plan",
        blocking=False,
        source_statute=source_statute,
        detail={
            "message": (
                "Restructure-plan relabel resolved the amendment-frame target through "
                "prior same-statute migration lineage."
            ),
            "witness_rule_id": executed.witness_rule_id,
            "target": executed.op.target,
            "destination": executed.op.destination or "",
            "note": executed.note,
        },
    )


def relabel_skip_finding(
    executed: ExecutedOp,
    *,
    source_statute: str,
) -> Finding | None:
    """Convert a failed restructure-plan RELABEL ExecutedOp into a governed finding."""
    if executed.success or executed.op.kind is not TransformOpKind.RELABEL:
        return None
    raw_reason = executed.note.strip()
    if not raw_reason:
        return None

    reason_code = executed.reason_code or "unknown"

    return Finding(
        kind="APPLY.RELABEL_SKIP",
        role="observation",
        stage="restructure_plan",
        blocking=False,
        source_statute=source_statute,
        detail={
            "message": "Restructure-plan relabel was skipped for a governed reason.",
            "reason_code": reason_code,
            "raw_reason": raw_reason,
            "target": executed.op.target,
            "destination": executed.op.destination or "",
            "plan_notes": list(executed.op.notes),
            "grouped": reason_code.startswith("group_"),
        },
    )


def relabel_skip_source_pathology_finding(
    executed: ExecutedOp,
    *,
    source_statute: str,
) -> Finding | None:
    """Project bounded relabel-skip recodification gaps into source-pathology."""
    if executed.success or executed.op.kind is not TransformOpKind.RELABEL:
        return None
    reason_code = executed.reason_code or ""
    if reason_code not in {
        "target_leaf_absent_under_existing_parent",
        "target_container_absent",
        "source_consumed_by_prior_relabel",
        "target_part_absent_in_pre_partification_frame",
    }:
        return None

    target_path = _parse_address(executed.op.target)
    if not target_path:
        return None
    leaf_kind, leaf_label = target_path[-1]
    if leaf_kind not in {"part", "chapter", "section"}:
        return None

    target_label = ""
    if leaf_kind == "section":
        chapter_label = ""
        for kind, label in target_path[:-1]:
            if kind == "chapter":
                chapter_label = label
        target_label = f"{chapter_label} luku {leaf_label} §".strip() if chapter_label else f"{leaf_label} §"
    elif leaf_kind == "chapter":
        target_label = f"{leaf_label} luku"
    else:
        target_label = f"{leaf_label} osa"

    pathology = build_recodification_source_chain_gap_pathology(
        source_statute=source_statute,
        target_unit_kind=leaf_kind,
        target_label=target_label,
        diagnostic_reason=reason_code,
    )
    return Finding(
        kind="ELAB.SOURCE_PATHOLOGY",
        role="observation",
        stage="restructure_plan",
        blocking=False,
        source_statute=source_statute,
        detail={
            "code": pathology.code,
            "message": pathology.message,
            "target_unit_kind": pathology.target_unit_kind,
            "target_label": pathology.target_label,
            "detail": dict(pathology.detail),
        },
    )


def move_skip_finding(
    executed: ExecutedOp,
    *,
    source_statute: str,
) -> Finding | None:
    """Convert a failed restructure-plan MOVE ExecutedOp into a governed finding."""
    if executed.success or executed.op.kind is not TransformOpKind.MOVE:
        return None
    raw_reason = executed.note.strip()
    if not raw_reason:
        return None

    reason_code = executed.reason_code or "unknown"

    return Finding(
        kind="APPLY.MOVE_SKIP",
        role="observation",
        stage="restructure_plan",
        blocking=False,
        source_statute=source_statute,
        detail={
            "message": "Restructure-plan move was skipped for a governed reason.",
            "reason_code": reason_code,
            "raw_reason": raw_reason,
            "target": executed.op.target,
            "destination": executed.op.destination or "",
            "plan_notes": list(executed.op.notes),
        },
    )


def deferred_plan_op_finding(
    executed: ExecutedOp,
    *,
    source_statute: str,
) -> Finding | None:
    """Convert a non-executor-owned plan op into an explicit deferral finding."""
    if executed.success or executed.reason_code != "non_executable_deferred_to_leaf_replay":
        return None

    return Finding(
        kind="APPLY.RESTRUCTURE_PLAN_OP_DEFERRED",
        role="observation",
        stage="restructure_plan",
        blocking=False,
        source_statute=source_statute,
        detail={
            "message": "Restructure-plan op was deferred to the ordinary leaf/subtree replay path.",
            "reason_code": executed.reason_code,
            "target": executed.op.target,
            "destination": executed.op.destination or "",
            "plan_op_kind": executed.op.kind.value,
            "payload_claim_ids": list(executed.op.payload_claim_ids),
            "plan_notes": list(executed.op.notes),
        },
    )


# ---------------------------------------------------------------------------
# execute_restructure_plan
# ---------------------------------------------------------------------------

# Op kinds that the executor handles.  Other kinds (INSERT_SUBTREE,
# REPLACE_LEAF, etc.) are applied by the existing leaf-level replay path.
_EXECUTABLE_OP_KINDS = frozenset({TransformOpKind.MOVE, TransformOpKind.RELABEL})
_RESTRUCTURE_RELABEL_DESTINATION_SCAFFOLD_ATTR = "lawvm_restructure_relabel_destination_scaffold"


def _stabilize_same_parent_relabel_exec_order(
    ops: tuple[StructuralTransformOp, ...],
) -> tuple[StructuralTransformOp, ...]:
    """Reorder same-parent RELABEL chains so consumers run before producers.

    This mirrors the replay-side relabel stabilization for cases like:

      9 § -> 10 §
      10 § -> 11 §
      11 § -> 12 §

    Applied naively in textual order, the first RELABEL can create the source
    label that the next RELABEL then consumes from the just-renamed node.
    The correct execution order is the reverse dependency order:

      11 -> 12, 10 -> 11, 9 -> 10

    Only genuine same-parent RELABEL chains are reordered; all non-RELABEL ops
    stay in their original positions.
    """

    def _relabel_key(op: StructuralTransformOp) -> RelabelParentKey | None:
        if op.kind is not TransformOpKind.RELABEL or op.destination is None:
            return None
        target_path = _parse_address(op.target)
        dest_path = _parse_address(op.destination)
        if not target_path or not dest_path:
            return None
        dest_path = _relabel_destination_path_in_target_frame(
            target_path,
            dest_path,
        )
        if target_path[:-1] != dest_path[:-1]:
            return None
        if target_path[-1][0] != dest_path[-1][0]:
            return None
        unit_kind = target_path[-1][0]
        if unit_kind not in {"section", "chapter", "part", "subsection", "item", "subitem"}:
            return None
        return RelabelParentKey(
            unit_kind=unit_kind,
            parent_path=tuple(target_path[:-1]),
        )

    def _source_label(op: StructuralTransformOp) -> str | None:
        target_path = _parse_address(op.target)
        return target_path[-1][1] if target_path else None

    def _dest_label(op: StructuralTransformOp) -> str | None:
        if op.destination is None:
            return None
        dest_path = _parse_address(op.destination)
        return dest_path[-1][1] if dest_path else None

    keyed_positions: dict[RelabelParentKey, list[int]] = {}
    keyed_ops: dict[RelabelParentKey, list[StructuralTransformOp]] = {}
    for idx, op in enumerate(ops):
        key = _relabel_key(op)
        if key is None:
            continue
        keyed_positions.setdefault(key, []).append(idx)
        keyed_ops.setdefault(key, []).append(op)

    result = list(ops)
    for key, relabel_ops in keyed_ops.items():
        if len(relabel_ops) < 2:
            continue
        source_to_idx: dict[str, int] = {}
        dests: list[str] = []
        valid = True
        for rel_idx, op in enumerate(relabel_ops):
            src = _source_label(op)
            dst = _dest_label(op)
            if src is None or dst is None:
                valid = False
                break
            source_to_idx[src] = rel_idx
            dests.append(dst)
        if not valid:
            continue

        before: list[set[int]] = [set() for _ in range(len(relabel_ops))]
        has_chain = False
        for rel_idx, dest in enumerate(dests):
            consumer_idx = source_to_idx.get(dest)
            if consumer_idx is not None and consumer_idx != rel_idx:
                before[rel_idx].add(consumer_idx)
                has_chain = True
        if not has_chain:
            continue

        in_degree = [len(b) for b in before]
        unblocks: list[list[int]] = [[] for _ in range(len(relabel_ops))]
        for j in range(len(relabel_ops)):
            for k in before[j]:
                unblocks[k].append(j)

        queue = [j for j in range(len(relabel_ops)) if in_degree[j] == 0]
        topo_order: list[int] = []
        while queue:
            cur = queue.pop(0)
            topo_order.append(cur)
            for nxt in unblocks[cur]:
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    queue.append(nxt)

        if len(topo_order) != len(relabel_ops):
            continue

        for pos, rel_idx in zip(keyed_positions[key], topo_order, strict=True):
            result[pos] = relabel_ops[rel_idx]

    return tuple(result)


def _prioritize_descendant_relabels(
    ops: tuple[StructuralTransformOp, ...],
) -> tuple[StructuralTransformOp, ...]:
    """Run deeper relabels before ancestor relabels while preserving relabel slots.

    Large Finland restructure waves can relabel a part, then a chapter inside
    that part, then sections inside that chapter. Descendant relabels must run
    against the pre-ancestor snapshot; otherwise the later lookup chases an old
    chapter/part address that has already been renamed away.
    """
    relabel_positions: list[int] = []
    relabel_ops: list[tuple[int, StructuralTransformOp]] = []
    for idx, op in enumerate(ops):
        if op.kind is not TransformOpKind.RELABEL:
            continue
        relabel_positions.append(idx)
        relabel_ops.append((idx, op))
    if len(relabel_ops) < 2:
        return ops

    ordered_relabels = [
        op
        for _idx, op in sorted(
            relabel_ops,
            key=lambda item: (-len(_parse_address(item[1].target)), item[0]),
        )
    ]
    result = list(ops)
    for pos, op in zip(relabel_positions, ordered_relabels, strict=True):
        result[pos] = op
    return tuple(result)


def restructure_plan_owned_renumber_signatures(
    plan: StructuralTransformPlan,
) -> set[OwnedRelabelSignature]:
    """Return exact relabel signatures owned by one active restructure plan.

    StructuralTransformPlan execution is only authoritative for the relabels it
    actually encodes. Descendant renumbers produced by the ordinary lowering
    path must continue through typed/apply dispatch even when the same
    amendment also has a section/chapter relabel plan.
    """
    owned: set[OwnedRelabelSignature] = set()
    for op in plan.ops:
        if op.kind != TransformOpKind.RELABEL or op.destination is None:
            continue
        target_path = tuple(_parse_address(op.target))
        dest_path = tuple(_parse_address(op.destination))
        if not target_path or not dest_path:
            continue
        owned.add((target_path, dest_path))
    return owned


def resolved_op_is_owned_by_restructure_plan(
    rop: ResolvedOp,
    owned_relabels: set[OwnedRelabelSignature],
) -> bool:
    """True when the active restructure plan already owns this renumber op."""
    if rop.resolved_action_type != "RENUMBER":
        return False
    if not isinstance(rop.intent, Relabel):
        return False
    destination = rop.intent.destination
    if destination is None:
        return False

    if not owned_relabels:
        return False

    def _path_scope_label(
        path: tuple[tuple[str, str], ...],
        kind: str,
    ) -> str | None:
        for seg_kind, seg_label in path:
            if seg_kind == kind:
                return seg_label
        return None

    def _trim_leading_part_scope(
        path: tuple[tuple[str, str], ...],
    ) -> tuple[tuple[str, str], ...]:
        if path and path[0][0] == "part":
            return path[1:]
        return path

    def _matches_legacy_scope(
        owned_source: tuple[tuple[str, str], ...],
        owned_destination: tuple[tuple[str, str], ...],
    ) -> bool:
        if not owned_source or not owned_destination:
            return False
        source_leaf_kind, source_leaf_label = owned_source[-1]
        dest_leaf_kind, dest_leaf_label = owned_destination[-1]
        if rop.target_unit_kind != source_leaf_kind or source_leaf_kind != dest_leaf_kind:
            return False
        if _norm_num_token(rop.target_norm) != source_leaf_label:
            return False
        if source_leaf_kind == "section":
            owned_chapter = _path_scope_label(owned_source, "chapter")
            owned_part = _path_scope_label(owned_source, "part")
            rop_chapter = (
                _norm_num_token(rop.resolved_target_scope_chapter_label or "")
                if rop.resolved_target_scope_chapter_label
                else None
            )
            rop_part = (
                _norm_num_token(rop.resolved_target_scope_part_label or "")
                if rop.resolved_target_scope_part_label
                else None
            )
            if rop_chapter != owned_chapter:
                return False
            if owned_part is not None and rop_part != owned_part:
                return False
        elif source_leaf_kind == "chapter":
            owned_part = _path_scope_label(owned_source, "part")
            rop_part = (
                _norm_num_token(rop.resolved_target_scope_part_label or "")
                if rop.resolved_target_scope_part_label
                else None
            )
            if owned_part is not None and rop_part != owned_part:
                return False
        resolved_destination = rop.resolved_destination_address
        if resolved_destination is None:
            return False
        return _norm_num_token(resolved_destination.leaf_label()) == dest_leaf_label

    source_path = tuple(rop.intent.source.address.path)
    destination_path = tuple(destination.address.path)
    for owned_source, owned_destination in owned_relabels:
        if _matches_legacy_scope(owned_source, owned_destination):
            return True
        candidate_pairs = (
            (source_path, destination_path, owned_source, owned_destination),
            (
                _trim_leading_part_scope(source_path),
                _trim_leading_part_scope(destination_path),
                _trim_leading_part_scope(owned_source),
                _trim_leading_part_scope(owned_destination),
            ),
        )
        for cand_source, cand_destination, cand_owned_source, cand_owned_destination in candidate_pairs:
            if len(cand_source) < len(cand_owned_source) or len(cand_destination) < len(cand_owned_destination):
                continue
            if cand_source[-len(cand_owned_source):] != cand_owned_source:
                continue
            if cand_destination[-len(cand_owned_destination):] != cand_owned_destination:
                continue
            return True
    return False


def _execute_same_parent_relabel_group(
    tree: IRNode,
    ops: tuple[StructuralTransformOp, ...],
    *,
    part_relabel_sources: dict[str, str] | None = None,
    consumed_source_paths: set[tuple[tuple[str, str], ...]] | None = None,
    migration_ledger: "MigrationLedger | None" = None,
    effective_date: str = "",
    source_statute: str = "",
    lookup_cache: _RelabelLookupCache | None = None,
) -> tuple[IRNode, list[ExecutedOp]]:
    """Execute a same-parent RELABEL chain atomically against one parent snapshot.

    GROUP-ATOMICITY (θ §5.5) IS DELIBERATELY N-A HERE. "Atomically" means every
    member is resolved against ONE consistent parent snapshot (so intra-group
    relabels do not interfere), NOT that a failing member rolls the group back.
    Unlike US compound instructions (``us_federal/amendatory.py::_lower_atomic_
    group`` → ``core.filter_result.enforce_group_atomicity``, all-or-none), FI is
    PARTIAL-APPLY by design: an individual member's ``self_relabel_noop`` /
    ``target_not_found`` failure is recorded on that member while the OTHER members
    still land. Only GROUP-STRUCTURAL failures (parse / parent-mismatch / parent-
    not-found / destination-collision below) fail the whole group — and those
    already return every op failed WITHOUT the kernel transform. This matches FI's
    non-blocking observation model (a FI amendment clause lowers to a FLAT list of
    INDEPENDENT ops — ``johtolause/lower_surface.py::lower_surface_clause_to_
    parsed_ops`` — never a 1→N atomic legal act), so wiring
    ``enforce_group_atomicity`` here would CHANGE behaviour (flip partial-applies
    to whole-group rejections) — it is correctly NOT wired. See #206 assessment.
    """

    if not ops:
        return tree, []

    found_paths: dict[StructuralTransformOp, tuple[tuple[str, str], ...]] = {}
    via_ledger_by_op: dict[StructuralTransformOp, bool] = {}
    via_alias_by_op: dict[StructuralTransformOp, bool] = {}
    op_by_source: dict[tuple[str, str], StructuralTransformOp] = {}
    dest_by_source: dict[tuple[str, str], str] = {}
    missing_executed: list[ExecutedOp] = []
    for op in ops:
        target_path = _parse_address(op.target)
        dest_path = _parse_address(op.destination or "")
        if not target_path or not dest_path:
            return tree, [
                ExecutedOp(
                    op=o,
                    success=False,
                    note="could not parse grouped relabel address",
                    reason_code="group_parse_failed",
                )
                for o in ops
            ]
        if _same_parsed_relabel_address(target_path, dest_path):
            # θ (RENUMBER, SELF_RELABEL) — source == destination, nothing to move.
            # Routed through FI's θ TotalizationTable so the table is the single
            # source of the disposition code (byte-identical: the cell resolves to
            # NoopIdempotent("self_relabel_noop"), the literal the site emitted).
            _disp = FI_TOTALIZATION_TABLE.lookup(
                StructuralAction.RENUMBER, FailureClass.SELF_RELABEL
            )
            if not isinstance(_disp, NoopIdempotent):
                raise AssertionError("invariant violated: isinstance(_disp, NoopIdempotent)")
            missing_executed.append(
                ExecutedOp(
                    op=op,
                    success=False,
                    note="RELABEL op source and destination are identical",
                    reason_code=_disp.code,
                )
            )
            continue
        found_path = _resolve_relabel_lookup_path(
            tree,
            target_path,
            part_relabel_sources=part_relabel_sources,
            migration_ledger=migration_ledger,
            migration_as_of_date=effective_date,
            lookup_cache=lookup_cache,
        )
        via_ledger_by_op[op] = (
            found_path is not None
            and _resolve_relabel_lookup_path_on_tree(
                tree,
                target_path,
                part_relabel_sources=part_relabel_sources,
                lookup_cache=lookup_cache,
            )
            is None
            and migration_ledger is not None
        )
        via_alias_by_op[op] = (
            found_path is not None
            and not via_ledger_by_op[op]
            and _found_via_structural_label_alias(
                tree,
                target_path,
                found_path,
                lookup_cache=lookup_cache,
            )
        )
        if found_path is None:
            consumed_reason = _classify_missing_relabel_reason(
                tree,
                target_path,
                part_relabel_sources=part_relabel_sources,
                consumed_source_paths=consumed_source_paths,
                lookup_cache=lookup_cache,
            )
            lineage_recorded = _record_pending_source_chain_relabel_lineage(
                op,
                reason_code=consumed_reason,
                migration_ledger=migration_ledger,
                effective_date=effective_date,
                source_statute=source_statute,
            )
            logger.warning(
                "[%s] RELABEL target not found: %s (reason=%s, plan %s/%s)",
                source_statute or "-",
                op.target,
                consumed_reason,
                op.notes,
                op.destination,
            )
            missing_executed.append(
                ExecutedOp(
                    op=op,
                    success=False,
                    note=(
                        f"target not found: {op.target}; pending relabel lineage recorded"
                        if lineage_recorded
                        else f"target not found: {op.target}"
                    ),
                    reason_code=consumed_reason,
                )
            )
            continue
        found_paths[op] = tuple(found_path)
        source_key = found_path[-1]
        op_by_source[source_key] = op
        dest_by_source[source_key] = dest_path[-1][1]

    if not found_paths:
        return tree, missing_executed

    parent_paths = {path[:-1] for path in found_paths.values()}
    if len(parent_paths) != 1:
        return tree, missing_executed + [
            ExecutedOp(
                op=o,
                success=False,
                note="grouped relabel paths do not share one parent",
                reason_code="group_parent_mismatch",
            )
            for o in found_paths
        ]
    parent_path = next(iter(parent_paths))
    parent_node = _tops.resolve(tree, parent_path) if parent_path else tree
    if parent_node is None:
        return tree, missing_executed + [
            ExecutedOp(
                op=op,
                success=False,
                note=f"parent not found: {parent_path!r}",
                reason_code="group_parent_not_found",
            )
            for op in found_paths
        ]

    parent_child_keys = {
        (child.kind.value, child.label)
        for child in parent_node.children
        if child.label is not None
    }
    found_source_keys = set(op_by_source)
    collision_ops: list[ExecutedOp] = []
    for source_key, op in op_by_source.items():
        dest_label = dest_by_source[source_key]
        dest_key = (source_key[0], dest_label)
        if dest_key in parent_child_keys and dest_key not in found_source_keys:
            collision_ops.append(
                ExecutedOp(
                    op=op,
                    success=False,
                    note=f"grouped relabel destination occupied: {dest_key[0]}:{dest_key[1]}",
                    reason_code="group_destination_collision",
                )
            )
    if collision_ops:
        return tree, missing_executed + collision_ops

    new_children: list[IRNode] = []
    executed: list[ExecutedOp] = list(missing_executed)
    seen_sources: set[tuple[str, str]] = set()
    for child in parent_node.children:
        if child.label is None:
            new_children.append(child)
            continue
        source_key = (child.kind.value, child.label)
        if source_key in dest_by_source:
            seen_sources.add(source_key)
            relabeled_child = _relabel_node(child, dest_by_source[source_key])
            new_children.append(relabeled_child)
            if migration_ledger is not None:
                ledger = migration_ledger
                found_path = found_paths[op_by_source[source_key]]
                from_addr = LegalAddress(path=found_path)
                to_addr = LegalAddress(path=found_path[:-1] + ((found_path[-1][0], dest_by_source[source_key]),))
                ledger.record_renumber(
                    from_addr,
                    to_addr,
                    effective=effective_date,
                    source_statute=source_statute,
                )
            relabel_op = op_by_source[source_key]
            found_path = found_paths[relabel_op]
            applied_to = found_path[:-1] + (
                (found_path[-1][0], dest_by_source[source_key]),
            )
            applied_path = _strip_hcontainer_from_path(applied_to)
            snapshot_payload = relabeled_child if source_key[0] == "section" else None
            executed.append(
                ExecutedOp(
                    op=relabel_op,
                    success=True,
                    note=f"relabeled to {dest_by_source[source_key]}",
                    witness_rule_id=(
                        FI_RESTRUCTURE_RELABEL_MIGRATION_LEDGER_LOOKUP_RULE_ID
                        if via_ledger_by_op.get(relabel_op, False)
                        else FI_RESTRUCTURE_RELABEL_STRUCTURAL_LABEL_ALIAS_LOOKUP_RULE_ID
                        if via_alias_by_op.get(relabel_op, False)
                        else ""
                    ),
                    applied_path=applied_path,
                    snapshot_payload=snapshot_payload,
                )
            )
        else:
            new_children.append(child)

    missing_sources = [source_key for source_key in op_by_source if source_key not in seen_sources]
    if missing_sources:
        for source_key in missing_sources:
            op = op_by_source[source_key]
            logger.warning(
                "[%s] RELABEL target not found: %s (reason=%s, plan %s/%s)",
                source_statute or "-",
                op.target,
                "target_not_found",
                op.notes,
                op.destination,
            )
            executed.append(
                ExecutedOp(
                    op=op,
                    success=False,
                    note=f"target not found: {op.target}",
                    reason_code="target_not_found",
                )
            )

    rebuilt_parent = IRNode(
        kind=parent_node.kind,
        label=parent_node.label,
        text=parent_node.text,
        attrs=dict(parent_node.attrs),
        children=tuple(new_children),
    )
    if parent_path:
        tree = _tops.replace_at(tree, parent_path, rebuilt_parent)
    else:
        tree = rebuilt_parent
    tree = _tops.resort_children(tree)
    return tree, executed


def execute_restructure_plan(
    plan: StructuralTransformPlan,
    tree: IRNode,
    *,
    migration_ledger: "MigrationLedger | None" = None,
    effective_date: str = "",
) -> tuple[IRNode, list[ExecutedOp]]:
    """Execute MOVE and RELABEL ops from a StructuralTransformPlan.

    Other op kinds are not mutated here because they are handled by the
    ordinary replay pipeline, but they are still returned as explicit deferred
    ExecutedOp records.

    Args:
        plan: The plan to execute.
        tree: The current IR state tree (body-level IRNode).

    Returns:
        (modified_tree, executed_ops) — the tree after applying all
        executable ops, and a list of ExecutedOp records for auditing.
    """
    executed: list[ExecutedOp] = []
    part_relabel_sources: dict[str, str] = {}
    for op in plan.ops:
        if op.kind is not TransformOpKind.RELABEL:
            continue
        target_path = _parse_address(op.target)
        dest_path = _parse_address(op.destination or "")
        if (
            target_path
            and dest_path
            and len(target_path) == 1
            and len(dest_path) == 1
            and target_path[0][0] == "part"
            and dest_path[0][0] == "part"
        ):
            part_relabel_sources[_norm_num_token(dest_path[0][1])] = _norm_num_token(target_path[0][1])

    ordered_ops = _stabilize_same_parent_relabel_exec_order(plan.ops_ordered)
    ordered_ops = _prioritize_descendant_relabels(ordered_ops)
    consumed_relabel_sources: set[tuple[tuple[str, str], ...]] = set()
    lookup_cache = _RelabelLookupCache()
    i = 0
    while i < len(ordered_ops):
        op = ordered_ops[i]
        if op.kind is TransformOpKind.RELABEL:
            target_path = _parse_address(op.target)
            if target_path:
                parent_path = tuple(target_path[:-1])
                leaf_kind = target_path[-1][0]
                group: list[StructuralTransformOp] = [op]
                j = i + 1
                while j < len(ordered_ops):
                    next_op = ordered_ops[j]
                    if next_op.kind is not TransformOpKind.RELABEL:
                        break
                    next_target = _parse_address(next_op.target)
                    next_dest = _parse_address(next_op.destination or "")
                    if (
                        not next_target
                        or not next_dest
                        or tuple(next_target[:-1]) != parent_path
                        or next_target[-1][0] != leaf_kind
                        or tuple(next_dest[:-1]) != parent_path
                        or next_dest[-1][0] != leaf_kind
                    ):
                        break
                    group.append(next_op)
                    j += 1
                if len(group) > 1:
                    tree, group_exec = _execute_same_parent_relabel_group(
                        tree,
                        tuple(group),
                        part_relabel_sources=part_relabel_sources,
                        consumed_source_paths=consumed_relabel_sources,
                        migration_ledger=migration_ledger,
                        effective_date=effective_date,
                        source_statute=plan.amendment_id,
                        lookup_cache=lookup_cache,
                    )
                    executed.extend(group_exec)
                    for exec_op in group_exec:
                        if exec_op.success:
                            target_path = tuple(_parse_address(exec_op.op.target))
                            if target_path:
                                consumed_relabel_sources.add(target_path)
                    i = j
                    continue

        if op.kind not in _EXECUTABLE_OP_KINDS:
            executed.append(
                ExecutedOp(
                    op=op,
                    success=False,
                    note=f"{op.kind.value} deferred to ordinary leaf/subtree replay",
                    reason_code="non_executable_deferred_to_leaf_replay",
                )
            )
            i += 1
            continue

        if op.kind == TransformOpKind.RELABEL:
            tree, exec_op = _execute_relabel(
                tree,
                op,
                part_relabel_sources=part_relabel_sources,
                consumed_source_paths=consumed_relabel_sources,
                migration_ledger=migration_ledger,
                effective_date=effective_date,
                source_statute=plan.amendment_id,
                lookup_cache=lookup_cache,
            )
            executed.append(exec_op)
            if exec_op.success:
                target_path = tuple(_parse_address(exec_op.op.target))
                if target_path:
                    consumed_relabel_sources.add(target_path)

        elif op.kind == TransformOpKind.MOVE:
            tree, exec_op = _execute_move(
                tree,
                op,
                migration_ledger=migration_ledger,
                effective_date=effective_date,
                source_statute=plan.amendment_id,
            )
            executed.append(exec_op)
        i += 1
    return tree, executed


def _ensure_relabel_destination_parent(
    tree: IRNode,
    parent_path: tuple[tuple[str, str], ...],
) -> IRNode | None:
    """Ensure a cross-parent relabel destination container exists."""
    current = tree
    prefix: tuple[tuple[str, str], ...] = ()
    for kind, label in parent_path:
        if kind not in {"part", "chapter"}:
            return None
        next_prefix = prefix + ((kind, label),)
        if _tops.resolve(current, next_prefix) is not None:
            prefix = next_prefix
            continue
        if kind == "part":
            if prefix:
                return None
            node = IRNode(
                kind=IRNodeKind.PART,
                label=label,
                attrs={_RESTRUCTURE_RELABEL_DESTINATION_SCAFFOLD_ATTR: "1"},
                children=(),
            )
            current = _tops.insert_sorted(current, (), node)
        elif kind == "chapter":
            parent = _tops.resolve(current, prefix) if prefix else current
            if parent is None or parent.kind not in {IRNodeKind.BODY, IRNodeKind.PART}:
                return None
            node = IRNode(
                kind=IRNodeKind.CHAPTER,
                label=label,
                attrs={_RESTRUCTURE_RELABEL_DESTINATION_SCAFFOLD_ATTR: "1"},
                children=(),
            )
            current = _tops.insert_sorted(current, prefix, node)
        prefix = next_prefix
    return current


def _execute_relabel(
    tree: IRNode,
    op: StructuralTransformOp,
    *,
    part_relabel_sources: dict[str, str] | None = None,
    consumed_source_paths: set[tuple[tuple[str, str], ...]] | None = None,
    migration_ledger: "MigrationLedger | None" = None,
    effective_date: str = "",
    source_statute: str = "",
    lookup_cache: _RelabelLookupCache | None = None,
) -> tuple[IRNode, ExecutedOp]:
    """Execute a RELABEL op: find target node and change its label.

    The ``target`` address identifies the node to relabel.
    The ``destination`` address provides the new label (leaf label of the
    destination path).  If destination is None, the op is skipped.
    """
    if op.destination is None:
        return tree, ExecutedOp(
            op=op,
            success=False,
            note="RELABEL op has no destination",
            reason_code="missing_destination",
        )

    target_path = _parse_address(op.target)
    dest_path = _parse_address(op.destination)
    if not target_path or not dest_path:
        return tree, ExecutedOp(
            op=op,
            success=False,
            note=f"could not parse target={op.target!r} or destination={op.destination!r}",
            reason_code="parse_failed",
        )
    if _same_parsed_relabel_address(target_path, dest_path):
        # θ (RENUMBER, SELF_RELABEL) — routed through FI's θ TotalizationTable
        # (byte-identical: NoopIdempotent("self_relabel_noop")).
        _disp = FI_TOTALIZATION_TABLE.lookup(
            StructuralAction.RENUMBER, FailureClass.SELF_RELABEL
        )
        if not isinstance(_disp, NoopIdempotent):
            raise AssertionError("invariant violated: isinstance(_disp, NoopIdempotent)")
        return tree, ExecutedOp(
            op=op,
            success=False,
            note="RELABEL op source and destination are identical",
            reason_code=_disp.code,
        )

    new_label = dest_path[-1][1]  # leaf label of destination
    explicit_destination_parent = tuple(dest_path[:-1])

    # Find the target node in the tree.
    found_path = _resolve_relabel_lookup_path(
        tree,
        target_path,
        part_relabel_sources=part_relabel_sources,
        migration_ledger=migration_ledger,
        migration_as_of_date=effective_date,
        lookup_cache=lookup_cache,
    )
    via_migration_ledger_lookup = (
        found_path is not None
        and _resolve_relabel_lookup_path_on_tree(
            tree,
            target_path,
            part_relabel_sources=part_relabel_sources,
            lookup_cache=lookup_cache,
        )
        is None
        and migration_ledger is not None
    )
    via_structural_label_alias_lookup = (
        found_path is not None
        and not via_migration_ledger_lookup
        and _found_via_structural_label_alias(
            tree,
            target_path,
            found_path,
            lookup_cache=lookup_cache,
        )
    )
    relabel_lookup_witness_rule_id = (
        FI_RESTRUCTURE_RELABEL_MIGRATION_LEDGER_LOOKUP_RULE_ID
        if via_migration_ledger_lookup
        else FI_RESTRUCTURE_RELABEL_STRUCTURAL_LABEL_ALIAS_LOOKUP_RULE_ID
        if via_structural_label_alias_lookup
        else ""
    )
    found_via_pre_part_relabel_frame = False
    if found_path is not None and part_relabel_sources and target_path and target_path[0][0] == "part":
        target_part = _norm_num_token(target_path[0][1])
        source_part = part_relabel_sources.get(target_part)
        if (
            source_part
            and found_path
            and found_path[0][0] == "part"
            and _norm_num_token(found_path[0][1]) == _norm_num_token(source_part)
            and _find_path_by_suffix(tree, target_path, lookup_cache=lookup_cache) is None
        ):
            found_via_pre_part_relabel_frame = True
    restored_source_alias = False
    if (
        found_path is not None
        and part_relabel_sources
        and consumed_source_paths is None
        and target_path
        and target_path[0][0] == "part"
    ):
        target_part = _norm_num_token(target_path[0][1])
        source_part = part_relabel_sources.get(target_part)
        if source_part:
            source_path = [("part", source_part), *target_path[1:]]
            source_found = _find_path_by_suffix(tree, source_path, lookup_cache=lookup_cache)
            if source_found is None:
                restored = _restore_missing_source_part_alias(
                    tree,
                    found_path,
                    target_part=target_part,
                    source_part=source_part,
                )
                if restored is not None:
                    tree, found_path = restored
                    restored_source_alias = True

    if found_path is None:
        reason_code = _classify_missing_relabel_reason(
            tree,
            target_path,
            part_relabel_sources=part_relabel_sources,
            consumed_source_paths=consumed_source_paths,
            lookup_cache=lookup_cache,
        )
        lineage_recorded = _record_pending_source_chain_relabel_lineage(
            op,
            reason_code=reason_code,
            migration_ledger=migration_ledger,
            effective_date=effective_date,
            source_statute=source_statute,
        )
        logger.warning(
            "[%s] RELABEL target not found: %s (reason=%s, plan %s/%s)",
            source_statute or "-",
            op.target,
            reason_code,
            op.notes,
            op.destination,
        )
        return tree, ExecutedOp(
            op=op,
            success=False,
            note=(
                f"target not found: {op.target}; pending relabel lineage recorded"
                if lineage_recorded
                else f"target not found: {op.target}"
            ),
            reason_code=reason_code,
        )

    # Resolve the node and create a relabeled copy.
    target_node = _tops.resolve(tree, found_path)
    if target_node is None:
        return tree, ExecutedOp(
            op=op,
            success=False,
            note=f"target resolved to None: {op.target}",
            reason_code="target_resolved_none",
        )

    destination_parent_path = (
        explicit_destination_parent
        if explicit_destination_parent
        else tuple(found_path[:-1])
    )
    destination_parent = (
        _tops.resolve(tree, destination_parent_path)
        if destination_parent_path
        else tree
    )
    destination_occupants = (
        ()
        if destination_parent is None
        else tuple(
            child
            for child in destination_parent.children
            if child.kind.value == dest_path[-1][0]
            and _tops.normalized_label_key(child.label)
            == _tops.normalized_label_key(new_label)
        )
    )
    foreign_destination_occupants = tuple(
        occupant
        for occupant in destination_occupants
        if occupant is not target_node
    )
    if foreign_destination_occupants:
        # θ (RENUMBER, DEST_OCCUPIED): validate before removing/relabeling the
        # source.  The same gate covers same-parent and cross-parent relabels;
        # a failed op is therefore byte-preserving and cannot create a
        # normalized-label duplicate or silently erase its source.
        _disp = FI_TOTALIZATION_TABLE.lookup(
            StructuralAction.RENUMBER, FailureClass.DEST_OCCUPIED
        )
        if not isinstance(_disp, Reject):
            raise AssertionError("invariant violated: isinstance(_disp, Reject)")
        return tree, ExecutedOp(
            op=op,
            success=False,
            note=f"destination already contains {dest_path[-1][0]}:{new_label}",
            reason_code=_disp.code,
            witness_rule_id=relabel_lookup_witness_rule_id,
        )

    relabeled = _relabel_node(target_node, new_label)
    if explicit_destination_parent and tuple(found_path[:-1]) != explicit_destination_parent:
        tree_with_parent = _ensure_relabel_destination_parent(tree, explicit_destination_parent)
        if tree_with_parent is None:
            return tree, ExecutedOp(
                op=op,
                success=False,
                note=f"unsupported relabel destination parent: {op.destination}",
                reason_code="unsupported_destination_parent",
            )
        tree = tree_with_parent
        tree = _tops.remove_at(tree, found_path)
        parent_node = _tops.resolve(tree, explicit_destination_parent)
        if parent_node is None:
            return tree, ExecutedOp(
                op=op,
                success=False,
                note=f"destination parent not found: {explicit_destination_parent!r}",
                reason_code="destination_parent_missing",
            )
        tree = _tops.insert_sorted(tree, explicit_destination_parent, relabeled)
        applied_from = tuple(found_path)
        applied_to = explicit_destination_parent + ((dest_path[-1][0], new_label),)
        if tuple(target_path[:-1]) == explicit_destination_parent:
            note = f"reparented loose trailing leaf and relabeled to {new_label}"
        else:
            note = f"moved to {op.destination} and relabeled to {new_label}"
    else:
        explicit_parent_found = None
        if len(target_path) > 1:
            explicit_parent_found = _resolve_relabel_lookup_path(
                tree,
                target_path[:-1],
                part_relabel_sources=part_relabel_sources,
                lookup_cache=lookup_cache,
            )

        if (
            explicit_parent_found is not None
            and tuple(found_path[:-1]) != tuple(explicit_parent_found)
            and found_path[-1][0] == target_path[-1][0]
            and not found_via_pre_part_relabel_frame
        ):
            tree = _tops.remove_at(tree, found_path)
            parent_node = _tops.resolve(tree, explicit_parent_found) if explicit_parent_found else tree
            if parent_node is None:
                return tree, ExecutedOp(
                    op=op,
                    success=False,
                    note=f"parent not found after loose-leaf recovery: {explicit_parent_found!r}",
                    reason_code="recovered_parent_missing",
                )
            rebuilt_parent = IRNode(
                kind=parent_node.kind,
                label=parent_node.label,
                text=parent_node.text,
                attrs=dict(parent_node.attrs),
                children=tuple(list(parent_node.children) + [relabeled]),
            )
            rebuilt_parent = _tops.resort_children(rebuilt_parent)
            tree = _tops.replace_at(tree, explicit_parent_found, rebuilt_parent)
            applied_from = tuple(found_path)
            applied_to = tuple(explicit_parent_found) + ((target_path[-1][0], new_label),)
            note = f"reparented loose trailing leaf and relabeled to {new_label}"
        else:
            tree = _tops.replace_at(tree, found_path, relabeled)
            applied_from = tuple(found_path)
            applied_to = tuple(found_path[:-1]) + ((found_path[-1][0], new_label),)
            note = f"relabeled to {new_label}"
    if restored_source_alias:
        note = f"{note}; restored missing source part alias"
    if migration_ledger is not None:
        ledger = migration_ledger
        ledger.record_renumber(
            LegalAddress(path=applied_from),
            LegalAddress(path=applied_to),
            effective=effective_date,
            source_statute=source_statute,
        )

    logger.info(
        "RELABEL executed: %s → %s",
        op.target, new_label,
    )
    applied_path = (
        _strip_hcontainer_from_path(applied_to)
        if applied_to[-1][0] == "section"
        else None
    )
    snapshot_payload = relabeled if applied_to[-1][0] == "section" else None
    return tree, ExecutedOp(
        op=op,
        success=True,
        note=note,
        witness_rule_id=relabel_lookup_witness_rule_id,
        applied_path=applied_path,
        snapshot_payload=snapshot_payload,
    )


def _execute_move(
    tree: IRNode,
    op: StructuralTransformOp,
    *,
    migration_ledger: "MigrationLedger | None" = None,
    effective_date: str = "",
    source_statute: str = "",
) -> tuple[IRNode, ExecutedOp]:
    """Execute a MOVE op: remove source node and insert at destination.

    The ``target`` address identifies the node to move.
    The ``destination`` address identifies the container to move it into.
    """
    if op.destination is None:
        return tree, ExecutedOp(
            op=op,
            success=False,
            note="MOVE op has no destination",
            reason_code="missing_destination",
        )

    target_path = _parse_address(op.target)
    dest_path = _parse_address(op.destination)
    if not target_path or not dest_path:
        return tree, ExecutedOp(
            op=op,
            success=False,
            note=f"could not parse target={op.target!r} or destination={op.destination!r}",
            reason_code="parse_failed",
        )

    # Find the source node.
    source_found = _tops.find(tree, target_path[-1][0], target_path[-1][1],
                              scope_kind=target_path[0][0] if len(target_path) > 1 else None,
                              scope_label=target_path[0][1] if len(target_path) > 1 else None)
    if source_found is None and len(target_path) == 1:
        source_found = _tops.find(tree, target_path[-1][0], target_path[-1][1])

    if source_found is None:
        logger.warning(
            "MOVE source not found: %s (plan %s)",
            op.target, op.notes,
        )
        return tree, ExecutedOp(
            op=op,
            success=False,
            note=f"source not found: {op.target}",
            reason_code="source_not_found",
        )

    source_node = _tops.resolve(tree, source_found)
    if source_node is None:
        return tree, ExecutedOp(
            op=op,
            success=False,
            note=f"source resolved to None: {op.target}",
            reason_code="source_resolved_none",
        )

    # Find the destination container.
    dest_container_found = _tops.find(tree, dest_path[-1][0], dest_path[-1][1],
                                      scope_kind=dest_path[0][0] if len(dest_path) > 1 else None,
                                      scope_label=dest_path[0][1] if len(dest_path) > 1 else None)
    if dest_container_found is None:
        dest_container_found = _tops.find(tree, dest_path[-1][0], dest_path[-1][1])

    if dest_container_found is None:
        logger.warning(
            "MOVE destination not found: %s (plan %s)",
            op.destination, op.notes,
        )
        return tree, ExecutedOp(
            op=op,
            success=False,
            note=f"destination not found: {op.destination}",
            reason_code="destination_not_found",
        )

    # Step 1: Remove node from current location.  Keep the exact input tree
    # so a failure after this staged removal cannot land the removal.
    prestate = tree
    tree = _tops.remove_at(tree, source_found)

    # Step 2: Insert node at destination (sorted position).
    # Re-find dest after removal (tree changed).
    dest_container_found = _tops.find(tree, dest_path[-1][0], dest_path[-1][1],
                                      scope_kind=dest_path[0][0] if len(dest_path) > 1 else None,
                                      scope_label=dest_path[0][1] if len(dest_path) > 1 else None)
    if dest_container_found is None:
        dest_container_found = _tops.find(tree, dest_path[-1][0], dest_path[-1][1])

    if dest_container_found is None:
        # Destination disappeared after removal — the destination was the
        # source itself or lay inside the removed subtree.  Return the exact
        # prestate: a failed MOVE must not land the source removal.
        logger.warning(
            "MOVE destination disappeared after source removal: %s (plan %s)",
            op.destination, op.notes,
        )
        return prestate, ExecutedOp(
            op=op,
            success=False,
            note=f"destination disappeared after source removal: {op.destination}",
            reason_code="destination_disappeared",
        )

    tree = _tops.insert_sorted(tree, dest_container_found, source_node)

    if migration_ledger is not None:
        ledger = migration_ledger
        ledger.record_move(
            LegalAddress(path=tuple(source_found)),
            LegalAddress(path=tuple(dest_container_found) + ((source_found[-1][0], source_found[-1][1]),)),
            effective=effective_date,
            source_statute=source_statute,
        )

    logger.info(
        "MOVE executed: %s → %s",
        op.target, op.destination,
    )
    return tree, ExecutedOp(
        op=op,
        success=True,
        note=f"moved to {op.destination}",
    )
