from __future__ import annotations

from dataclasses import dataclass
from typing import Any, NamedTuple
from collections.abc import Sequence

from lawvm.core.ir import LegalOperation
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.semantic_types import TextPatchKindEnum, legacy_text_action_value
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.addressing import _action_name


@dataclass(frozen=True, slots=True)
class UKBeforeEdgeCycle:
    """A cycle witness over the existing replay before-edge identity lane."""

    operation_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        if len(self.operation_ids) < 2:
            raise ValueError("before-edge cycle requires at least two operation ids")
        if len(set(self.operation_ids)) != len(self.operation_ids):
            raise ValueError("before-edge cycle operation ids must be unique")


class UKBeforeEdgeOrderingError(ValueError):
    """Typed failure when before-edge ordering cannot produce a total order."""

    def __init__(
        self,
        *,
        cycles: tuple[UKBeforeEdgeCycle, ...],
        operation_ids: tuple[str, ...],
        reason: str,
    ) -> None:
        if not reason.strip():
            raise ValueError("before-edge ordering failure requires a reason")
        if any(not operation_id.strip() for operation_id in operation_ids):
            raise ValueError("before-edge ordering operation ids must be non-empty")
        self.cycles = cycles
        self.operation_ids = operation_ids
        self.reason = reason
        super().__init__(reason)

    def to_dict(self) -> dict[str, object]:
        return {
            "reason": self.reason,
            "operation_ids": list(self.operation_ids),
            "cycles": [list(cycle.operation_ids) for cycle in self.cycles],
        }


def _collect_renumber_before_insert_edges(
    ops: Sequence[LegalOperation],
) -> dict[str, set[str]]:
    """Return edges that force RENAME/RENUMBER ops before descendant INSERT ops.

    When an amendment both renumbers an existing provision as its own descendant
    (e.g. ``section:262`` -> ``section:262/subsection:1``) and inserts further
    descendants (e.g. ``section:262/subsection:2``), the renumber must be
    applied first.  Otherwise the inserted descendants get swept into the newly
    created renumbered node, producing structurally invalid nesting such as
    ``subsection inside subsection`` and ``heading inside subsection``.

    Edges are added from each RENUMBER/RENAME op to any INSERT op whose target
    path is a strict descendant of the renumber source path.
    """
    edges: dict[str, set[str]] = {}
    renumber_ops = [
        op for op in ops
        if _action_name(op.action) in {"renumber", "rename"}
    ]
    if not renumber_ops:
        return edges
    for op in ops:
        if _action_name(op.action) != "insert":
            continue
        target_path = op.target.path
        if not target_path:
            continue
        for renumber_op in renumber_ops:
            source_path = renumber_op.target.path
            if not source_path:
                continue
            # renumber target path is the *source* of the renumber; inserts whose
            # target starts with that path are strictly inside the renumbered node.
            if (
                len(target_path) > len(source_path)
                and op.target.has_prefix(renumber_op.target)
            ):
                edges.setdefault(renumber_op.op_id, set()).add(op.op_id)
    return edges


class UKSameSourceTextPatchOverlapClassification(NamedTuple):
    overlapping_op_ids: set[str]
    disjoint_overlap_op_ids: set[str]
    disjoint_before_edges: dict[str, set[str]]


@dataclass(frozen=True, slots=True)
class UKTextPatchPreimageChainAmbiguity:
    """A same-target exact text chain that has no unique legal order.

    The indices are positions in the operation sequence supplied to the
    classifier.  They are deliberately positional rather than keyed by
    ``op_id``: UK lowering can emit multiple physical operations carrying one
    effect id, and an id-keyed rejection would silently collapse that
    multiplicity.
    """

    operation_indices: tuple[int, ...]
    reason_code: str

    def __post_init__(self) -> None:
        if not self.operation_indices:
            raise ValueError("text-patch chain ambiguity requires operations")
        if any(index < 0 for index in self.operation_indices):
            raise ValueError("text-patch chain ambiguity indices must be non-negative")
        if len(set(self.operation_indices)) != len(self.operation_indices):
            raise ValueError("text-patch chain ambiguity indices must be unique")
        if not self.reason_code.strip():
            raise ValueError("text-patch chain ambiguity requires a reason code")


def _text_replace_preimage_chain_key(
    op: LegalOperation,
) -> tuple[str, str] | None:
    """Return the exact-chain identity owned by one text replacement op."""

    if legacy_text_action_value(op) != "text_replace" or op.text_patch is None:
        return None
    if op.text_patch.kind is not TextPatchKindEnum.REPLACE:
        return None
    replacement = op.text_patch.replacement
    match_text = op.text_patch.selector.match_text
    if not replacement or not match_text:
        return None
    if match_text.startswith(("TEXT_", "FROM_")):
        return None
    source = op.source
    return (
        legal_address_identity_token(op.target),
        source.effective if source is not None else "",
    )


def _classify_text_patch_preimage_chains(
    ops: Sequence[LegalOperation],
) -> tuple[UKTextPatchPreimageChainAmbiguity, ...]:
    """Find exact preimage groups whose ordering is ambiguous or cyclic.

    This is an evidence-only classifier used at the replay preparation
    boundary.  A unique exact replacement chain is safe to order; a branching
    or cyclic graph is not.  The caller must conserve every member of an
    ambiguous group as a typed rejection rather than replaying the original
    input order.
    """

    grouped: dict[tuple[str, str], list[int]] = {}
    for index, op in enumerate(ops):
        key = _text_replace_preimage_chain_key(op)
        if key is not None:
            grouped.setdefault(key, []).append(index)

    ambiguities: list[UKTextPatchPreimageChainAmbiguity] = []
    for indices in grouped.values():
        if len(indices) < 2:
            continue
        group_ops = [ops[index] for index in indices]
        successors: dict[int, set[int]] = {
            index: set() for index in range(len(group_ops))
        }
        predecessors: dict[int, set[int]] = {
            index: set() for index in range(len(group_ops))
        }
        for left_index, left in enumerate(group_ops):
            if left.text_patch is None or not left.text_patch.replacement:
                continue
            for right_index, right in enumerate(group_ops):
                if left_index == right_index or right.text_patch is None:
                    continue
                if left.text_patch.replacement == right.text_patch.selector.match_text:
                    successors[left_index].add(right_index)
                    predecessors[right_index].add(left_index)
        if not any(successors.values()):
            continue
        if any(len(items) > 1 for items in successors.values()) or any(
            len(items) > 1 for items in predecessors.values()
        ):
            ambiguities.append(
                UKTextPatchPreimageChainAmbiguity(
                    operation_indices=tuple(indices),
                    reason_code="same_target_text_patch_preimage_chain_not_unique",
                )
            )
            continue

        ready = [index for index in range(len(group_ops)) if not predecessors[index]]
        ordered: list[int] = []
        remaining_predecessors = {
            index: set(items) for index, items in predecessors.items()
        }
        while ready:
            index = ready.pop(0)
            ordered.append(index)
            for successor in sorted(successors[index]):
                remaining_predecessors[successor].discard(index)
                if not remaining_predecessors[successor]:
                    ready.append(successor)
            ready.sort(key=lambda item: indices[item])
        if len(ordered) != len(group_ops):
            ambiguities.append(
                UKTextPatchPreimageChainAmbiguity(
                    operation_indices=tuple(indices),
                    reason_code="same_target_text_patch_preimage_chain_cycle",
                )
            )
    return tuple(ambiguities)


class _SameSourceTextPatchGroupKey(NamedTuple):
    source_statute_id: str
    source_effective_date: str
    target_special: str
    target_path: TreePath
    target_root: str
    target_ordinals: tuple[tuple[int, int], ...]


class _LiteralTextSpan(NamedTuple):
    child_path: tuple[int, ...]
    start: int
    end: int


def _literal_text_spans_in_subtree(
    node: Any,
    needle: str,
) -> list[_LiteralTextSpan]:
    spans: list[_LiteralTextSpan] = []
    if not needle:
        return spans

    def _walk(current: Any, path: tuple[int, ...] = ()) -> None:
        text = current.text or ""
        start = 0
        while True:
            pos = text.find(needle, start)
            if pos == -1:
                break
            end = pos + len(needle)
            spans.append(_LiteralTextSpan(child_path=path, start=pos, end=end))
            start = end
        for index, child in enumerate(current.children):
            _walk(child, path + (index,))

    _walk(node)
    return spans


def _spans_overlap(
    left: _LiteralTextSpan,
    right: _LiteralTextSpan,
) -> bool:
    return left.child_path == right.child_path and left.start < right.end and right.start < left.end


def _same_source_ordinal_text_patch_overlap_status(
    op: LegalOperation,
    broader_ops: Sequence[LegalOperation],
    *,
    base_executor: Any | None,
) -> str:
    """Classify whether an ordinal text patch overlaps broader same-source patches."""
    if base_executor is None or op.text_patch is None:
        return "unknown"
    occurrence = op.text_patch.selector.occurrence
    if occurrence <= 0:
        return "unknown"
    node, _, _ = base_executor._find_node_by_target(op.target)
    if node is None:
        return "unknown"
    match_text = op.text_patch.selector.match_text
    match_spans = _literal_text_spans_in_subtree(node, match_text)
    if len(match_spans) < occurrence:
        return "unknown"
    claimed_span = match_spans[occurrence - 1]
    saw_unknown = False
    for broader_op in broader_ops:
        if broader_op.text_patch is None:
            saw_unknown = True
            continue
        broader_match = broader_op.text_patch.selector.match_text
        broader_spans = _literal_text_spans_in_subtree(node, broader_match)
        if not broader_spans:
            saw_unknown = True
            continue
        if any(_spans_overlap(claimed_span, broader_span) for broader_span in broader_spans):
            return "overlap"
    if saw_unknown:
        return "unknown"
    return "disjoint"


def _classify_same_source_text_patch_overlaps(
    ops: Sequence[LegalOperation],
    *,
    base_executor: Any | None,
) -> UKSameSourceTextPatchOverlapClassification:
    """Classify same-source text patch overlaps before replay ordering."""
    overlapping_text_patch_op_ids: set[str] = set()
    disjoint_text_patch_overlap_op_ids: set[str] = set()
    disjoint_text_patch_before_edges: dict[str, set[str]] = {}
    grouped_text_ops: dict[_SameSourceTextPatchGroupKey, list[LegalOperation]] = {}
    for op in ops:
        if legacy_text_action_value(op) != "text_replace" or op.text_patch is None:
            continue
        match_text = op.text_patch.selector.match_text
        if match_text.startswith(("TEXT_", "FROM_")):
            continue
        source = op.source
        group_key = _SameSourceTextPatchGroupKey(
            source_statute_id=source.statute_id if source else "",
            source_effective_date=source.effective if source else "",
            target_special=str(op.target.special or ""),
            target_path=op.target.path,
            target_root=op.target.root or "",
            target_ordinals=op.target.ordinals,
        )
        grouped_text_ops.setdefault(group_key, []).append(op)

    for group_ops in grouped_text_ops.values():
        if len(group_ops) < 2:
            continue
        for op in group_ops:
            if op.text_patch is None or op.text_patch.selector.occurrence == 0:
                continue
            match_text = op.text_patch.selector.match_text
            if len(match_text.strip()) < 3:
                continue
            broader_ops: list[LegalOperation] = []
            for other in group_ops:
                if other is op or other.text_patch is None:
                    continue
                other_match = other.text_patch.selector.match_text
                if other_match.startswith(("TEXT_", "FROM_")):
                    continue
                if len(other_match) <= len(match_text):
                    continue
                if match_text.strip() in other_match:
                    broader_ops.append(other)
            if not broader_ops:
                continue
            overlap_status = _same_source_ordinal_text_patch_overlap_status(
                op,
                broader_ops,
                base_executor=base_executor,
            )
            if overlap_status == "disjoint":
                disjoint_text_patch_overlap_op_ids.add(op.op_id)
                disjoint_text_patch_before_edges.setdefault(op.op_id, set()).update(
                    broader_op.op_id for broader_op in broader_ops
                )
            else:
                overlapping_text_patch_op_ids.add(op.op_id)
    return UKSameSourceTextPatchOverlapClassification(
        overlapping_op_ids=overlapping_text_patch_op_ids,
        disjoint_overlap_op_ids=disjoint_text_patch_overlap_op_ids,
        disjoint_before_edges=disjoint_text_patch_before_edges,
    )


def _order_ops_by_before_edges(
    ops: Sequence[LegalOperation],
    before_edges: dict[str, set[str]],
) -> list[LegalOperation]:
    return [
        ops[index]
        for index in _order_op_indices_by_before_edges(ops, before_edges)
    ]


def _find_before_edge_cycles(
    ops: Sequence[LegalOperation],
    before_edges: dict[str, set[str]],
) -> tuple[UKBeforeEdgeCycle, ...]:
    """Return deterministic cycles instead of allowing input-order fallback."""

    present = {op.op_id for op in ops}
    successors: dict[str, tuple[str, ...]] = {
        before_id: tuple(sorted(after_id for after_id in after_ids if after_id in present))
        for before_id, after_ids in before_edges.items()
        if before_id in present
    }
    index = 0
    stack: list[str] = []
    on_stack: set[str] = set()
    indices: dict[str, int] = {}
    lowlinks: dict[str, int] = {}
    cycles: list[UKBeforeEdgeCycle] = []

    def visit(operation_id: str) -> None:
        nonlocal index
        indices[operation_id] = index
        lowlinks[operation_id] = index
        index += 1
        stack.append(operation_id)
        on_stack.add(operation_id)
        for successor in successors.get(operation_id, ()):
            if successor not in indices:
                visit(successor)
                lowlinks[operation_id] = min(lowlinks[operation_id], lowlinks[successor])
            elif successor in on_stack:
                lowlinks[operation_id] = min(lowlinks[operation_id], indices[successor])
        if lowlinks[operation_id] != indices[operation_id]:
            return
        component: list[str] = []
        while True:
            member = stack.pop()
            on_stack.remove(member)
            component.append(member)
            if member == operation_id:
                break
        if len(component) > 1:
            cycles.append(UKBeforeEdgeCycle(operation_ids=tuple(sorted(component))))

    for operation_id in sorted(present):
        if operation_id not in indices:
            visit(operation_id)
    return tuple(sorted(cycles, key=lambda cycle: cycle.operation_ids))


def _order_op_indices_by_before_edges(
    ops: Sequence[LegalOperation],
    before_edges: dict[str, set[str]],
) -> list[int]:
    """Return the stable topological order as input positions.

    Preparation accounting needs to carry each operation's original input
    position through the same ordering used for replay.  Returning positions
    keeps that provenance typed and avoids re-identifying duplicate ``op_id``
    values after the ordering step.
    """

    if not before_edges:
        return list(range(len(ops)))
    cycles = _find_before_edge_cycles(ops, before_edges)
    if cycles:
        raise UKBeforeEdgeOrderingError(
            cycles=cycles,
            operation_ids=tuple(sorted(op.op_id for op in ops)),
            reason="before-edge dependency cycle blocks deterministic ordering",
        )
    op_indices_by_id: dict[str, list[int]] = {}
    for index, op in enumerate(ops):
        op_indices_by_id.setdefault(op.op_id, []).append(index)
    successors: dict[int, set[int]] = {index: set() for index, _op in enumerate(ops)}
    predecessors: dict[int, set[int]] = {index: set() for index, _op in enumerate(ops)}
    for before_id, after_ids in before_edges.items():
        before_indices = op_indices_by_id.get(before_id)
        if not before_indices:
            continue
        for after_id in after_ids:
            after_indices = op_indices_by_id.get(after_id)
            if not after_indices:
                continue
            for before_index in before_indices:
                for after_index in after_indices:
                    if after_index == before_index:
                        continue
                    successors[before_index].add(after_index)
                    predecessors[after_index].add(before_index)

    ready = [index for index in range(len(ops)) if not predecessors[index]]
    ordered_indices: list[int] = []
    while ready:
        ready.sort()
        index = ready.pop(0)
        ordered_indices.append(index)
        for successor in sorted(successors[index]):
            predecessors[successor].discard(index)
            if not predecessors[successor]:
                ready.append(successor)
    if len(ordered_indices) != len(ops):
        remaining = tuple(
            sorted(
                op.op_id
                for index, op in enumerate(ops)
                if index not in ordered_indices
            )
        )
        raise UKBeforeEdgeOrderingError(
            cycles=(),
            operation_ids=remaining,
            reason="before-edge dependency graph did not yield a total order",
        )
    return ordered_indices
