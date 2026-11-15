"""Typed identity helpers for same-parent Finnish relabel chains."""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from lawvm.core.canonical_intent import (
    Insert,
    NodeTarget,
    Relabel,
    Replace,
)
from lawvm.core import tree_ops as _tops
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import Path, normalized_label_key
from lawvm.finland.apply_runtime_support import (
    ExactExpiredSubsectionSlotProof,
    ExactExpiredSubsectionSlotStatus,
    assess_exact_expired_temporary_subsection_slot,
)
from lawvm.finland.op_provenance import RecognizerId, has_recognizer
from lawvm.finland.ops import ResolvedOp

if TYPE_CHECKING:
    from lawvm.core.ir import LegalOperation
    from lawvm.finland.statute import ReplayState

FI_ATOMIC_SUBSECTION_RELABEL_WAVE_RULE_ID = (
    "fi.atomic_subsection_relabel_wave.v1"
)
FI_RENUMBER_DESTINATION_PAYLOAD_BINDING_RULE_ID = (
    "renumber_destination_payload_slot"
)


def bound_renumber_destination_payload(
    rop: ResolvedOp,
    *,
    destination_label: str,
) -> IRNode | None:
    """Return one elaboration-owned destination payload for a renumber."""

    assignment = rop.slot_assignment
    payload = rop.resolved_amend_sub_ir()
    op_id = str(rop.op_id or "").strip()
    source_paragraph = rop.effective_target_paragraph
    if (
        assignment is None
        or payload is None
        or payload.kind is not IRNodeKind.SUBSECTION
        or not op_id
        or source_paragraph is None
        or not assignment.has_owned_bound_payload_for_stable_op_id(op_id)
        or assignment.for_stable_op_id(op_id) is not payload
    ):
        return None
    destination_key = normalized_label_key(destination_label)
    candidates = tuple(
        binding
        for binding in assignment.sparse_slot_bindings
        if (
            binding.op_id == op_id
            and binding.op_type == str(rop.resolved_action_type)
            and binding.op_type == "RENUMBER"
            and binding.binding_rule_id
            == FI_RENUMBER_DESTINATION_PAYLOAD_BINDING_RULE_ID
            and binding.target_paragraph == source_paragraph
            and binding.target_item is None
            and binding.target_special is None
            and normalized_label_key(binding.payload_slot_label)
            == destination_key
        )
    )
    if len(candidates) != 1:
        return None
    if normalized_label_key(payload.label or "") != destination_key:
        return None
    return payload


@dataclass(frozen=True, slots=True)
class RelabelParentKey:
    """Identity of a relabel chain constrained to one parent path."""

    unit_kind: str
    parent_path: Path


class AtomicSubsectionWaveFailureCode(StrEnum):
    """Closed reasons an otherwise-candidate subsection wave is withheld."""

    DUPLICATE_OR_BLANK_OP_ID = "duplicate_or_blank_op_id"
    RESOLVED_BINDING_MISMATCH = "resolved_binding_mismatch"
    SOURCE_OR_DESTINATION_AMBIGUOUS = "source_or_destination_ambiguous"
    CYCLE_OR_BRANCH = "cycle_or_branch"
    TEMPORAL_IDENTITY_MISMATCH = "temporal_identity_mismatch"
    EXACT_PARENT_MISSING = "exact_parent_missing"
    SOURCE_SLOT_MISSING_OR_AMBIGUOUS = "source_slot_missing_or_ambiguous"
    VACATED_SOURCE_INSERT_MISSING_OR_AMBIGUOUS = (
        "vacated_source_insert_missing_or_ambiguous"
    )
    VACATED_SOURCE_INSERT_PAYLOAD_UNPROVED = (
        "vacated_source_insert_payload_unproved"
    )
    POST_WAVE_WRITE_AMBIGUOUS = "post_wave_write_ambiguous"
    POST_WAVE_REPLACE_PAYLOAD_UNPROVED = (
        "post_wave_replace_payload_unproved"
    )
    UNACCOUNTED_SLOT_WRITE = "unaccounted_slot_write"
    TERMINAL_DESTINATION_AMBIGUOUS = "terminal_destination_ambiguous"
    TERMINAL_DESTINATION_NOT_EXPIRED = "terminal_destination_not_expired"


@dataclass(frozen=True, slots=True)
class AtomicSubsectionWaveBlock:
    """All-or-nothing denial shared by every operation in one candidate wave."""

    wave_id: str
    parent_path: Path
    member_op_ids: tuple[str, ...]
    failure_code: AtomicSubsectionWaveFailureCode
    reason: str


@dataclass(frozen=True, slots=True)
class AtomicSubsectionRelabelAuthorization:
    """Preflight authority for one relabel member of a proved atomic wave."""

    wave_id: str
    op_id: str
    source_path: Path
    destination_path: Path
    terminal_expired_slot_proof: ExactExpiredSubsectionSlotProof | None = None


@dataclass(frozen=True, slots=True)
class AtomicSubsectionWavePlan:
    """Scheduled operations plus typed authorization/denial receipts."""

    ordered_ops: tuple[ResolvedOp, ...]
    authorizations: tuple[AtomicSubsectionRelabelAuthorization, ...] = ()
    blocks: tuple[AtomicSubsectionWaveBlock, ...] = ()

    def authorization_for(
        self,
        op_id: str,
    ) -> AtomicSubsectionRelabelAuthorization | None:
        matches = tuple(
            authorization
            for authorization in self.authorizations
            if authorization.op_id == op_id
        )
        if len(matches) > 1:
            raise RuntimeError(
                "FI_ATOMIC_SUBSECTION_RELABEL_AUTHORIZATION_AMBIGUOUS"
            )
        return matches[0] if matches else None

    def block_for(self, op_id: str) -> AtomicSubsectionWaveBlock | None:
        matches = tuple(
            block for block in self.blocks if op_id in block.member_op_ids
        )
        if len(matches) > 1:
            raise RuntimeError("FI_ATOMIC_SUBSECTION_RELABEL_BLOCK_AMBIGUOUS")
        return matches[0] if matches else None


@dataclass(frozen=True, slots=True)
class _SubsectionRelabelEdge:
    index: int
    rop: ResolvedOp
    parent_path: Path
    source_label: str
    destination_label: str
    resolved_binding_matches_intent: bool


def stabilize_same_parent_relabel_order(resolved: list[ResolvedOp]) -> list[ResolvedOp]:
    """Reorder same-parent RELABEL chains so consumers run before producers.

    This covers chapter relabel chains like ``10 luku -> 11 luku`` / ``11 luku -> 12 luku``
    and same-parent section relabel chains like ``9 § -> 10 §`` / ``10 § -> 11 §`` /
    ``11 § -> 12 §``. Applied naively in textual order, the first relabel can create the
    label that the second relabel then mistakenly consumes from the just-renamed node.

    We group relabels by (unit_kind, parent_path) so only genuine same-parent chains are
    reordered. Non-relabel ops remain in their original positions.
    """

    def _relabel_key(rop: ResolvedOp) -> RelabelParentKey | None:
        if rop.resolved_action_type != "RENUMBER":
            return None
        intent = rop.intent
        if not isinstance(intent, Relabel):
            return None
        if intent.destination is None:
            return None
        if not intent.source.address.path or not intent.destination.address.path:
            return None
        unit_kind = intent.source.address.path[-1][0]
        if unit_kind != intent.destination.address.path[-1][0]:
            return None
        if unit_kind not in {"chapter", "section", "subsection", "item", "subitem"}:
            return None
        source_parent = intent.source.address.path[:-1]
        dest_parent = intent.destination.address.path[:-1]
        if source_parent != dest_parent:
            return None
        return RelabelParentKey(unit_kind=unit_kind, parent_path=source_parent)

    def _relabel_dest(rop: ResolvedOp) -> str | None:
        intent = rop.intent
        if not isinstance(intent, Relabel) or intent.destination is None:
            return None
        return intent.destination.address.leaf_label()

    def _relabel_source(rop: ResolvedOp) -> str | None:
        intent = rop.intent
        if not isinstance(intent, Relabel):
            return None
        return intent.source.address.leaf_label()

    keyed_positions: dict[RelabelParentKey, list[int]] = {}
    keyed_ops: dict[RelabelParentKey, list[ResolvedOp]] = {}
    keyed_dests: dict[RelabelParentKey, list[str]] = {}
    for idx, rop in enumerate(resolved):
        key = _relabel_key(rop)
        dest = _relabel_dest(rop)
        if key is None or dest is None:
            continue
        keyed_positions.setdefault(key, []).append(idx)
        keyed_ops.setdefault(key, []).append(rop)
        keyed_dests.setdefault(key, []).append(dest)

    result = list(resolved)
    for key, relabel_ops in keyed_ops.items():
        if len(relabel_ops) < 2:
            continue
        relabel_positions = keyed_positions[key]
        relabel_dests = keyed_dests[key]

        source_to_rel_idx: dict[str, int] = {}
        for rel_idx, rop in enumerate(relabel_ops):
            source_label = _relabel_source(rop)
            if source_label is not None:
                source_to_rel_idx[source_label] = rel_idx

        n_rel = len(relabel_ops)
        before: list[set[int]] = [set() for _ in range(n_rel)]
        has_chain = False
        for rel_idx, dest in enumerate(relabel_dests):
            if dest in source_to_rel_idx:
                consumer_idx = source_to_rel_idx[dest]
                if consumer_idx != rel_idx:
                    before[rel_idx].add(consumer_idx)
                    has_chain = True

        if not has_chain:
            continue

        in_degree = [len(b) for b in before]
        unblocks: list[list[int]] = [[] for _ in range(n_rel)]
        for j in range(n_rel):
            for k in before[j]:
                unblocks[k].append(j)

        queue = [j for j in range(n_rel) if in_degree[j] == 0]
        topo_order: list[int] = []
        while queue:
            cur = queue.pop(0)
            topo_order.append(cur)
            for nxt in unblocks[cur]:
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    queue.append(nxt)

        if len(topo_order) != n_rel:
            continue

        for pos_in_list, rel_idx in zip(relabel_positions, topo_order, strict=True):
            result[pos_in_list] = relabel_ops[rel_idx]
    return result


def _subsection_relabel_edge(
    index: int,
    rop: ResolvedOp,
) -> _SubsectionRelabelEdge | None:
    if not rop.is_renumber_action:
        return None
    intent = rop.intent
    if not isinstance(intent, Relabel) or intent.destination is None:
        return None
    source_path = intent.source.address.path
    destination_path = intent.destination.address.path
    if (
        not source_path
        or not destination_path
        or source_path[-1][0] != "subsection"
        or destination_path[-1][0] != "subsection"
        or source_path[:-1] != destination_path[:-1]
    ):
        return None
    return _SubsectionRelabelEdge(
        index=index,
        rop=rop,
        parent_path=source_path[:-1],
        source_label=source_path[-1][1],
        destination_label=destination_path[-1][1],
        resolved_binding_matches_intent=(
            rop.resolved_target_address == intent.source.address
            and _resolved_destination_matches_intent(
                rop.resolved_destination_address,
                intent.destination.address,
            )
        ),
    )


def _resolved_destination_matches_intent(
    resolved: LegalAddress | None,
    intended: LegalAddress,
) -> bool:
    """Accept only the intended destination or its scope-less exact suffix."""
    if resolved is None:
        return False
    if (
        resolved.special != intended.special
        or resolved.ordinals != intended.ordinals
        or resolved.root != intended.root
        or not resolved.path
        or len(resolved.path) > len(intended.path)
    ):
        return False
    return intended.path[-len(resolved.path) :] == resolved.path


def _exact_subsection_target(
    rop: ResolvedOp,
) -> tuple[Path, str] | None:
    address = rop.resolved_target_address
    if (
        address is None
        or address.special is not None
        or not address.path
        or address.path[-1][0] != "subsection"
    ):
        return None
    return address.path[:-1], address.path[-1][1]


def _intent_subsection_target(
    rop: ResolvedOp,
) -> tuple[Path, str] | None:
    intent = rop.intent
    if (
        not isinstance(intent, (Insert, Replace))
        or not isinstance(intent.target, NodeTarget)
    ):
        return None
    address = intent.target.address
    if (
        address.special is not None
        or not address.path
        or address.path[-1][0] != "subsection"
    ):
        return None
    return address.path[:-1], address.path[-1][1]


def _post_write_resolved_binding_matches_intent(
    rop: ResolvedOp,
) -> bool:
    intent = rop.intent
    return (
        isinstance(intent, (Insert, Replace))
        and isinstance(intent.target, NodeTarget)
        and rop.resolved_target_address == intent.target.address
    )


def _has_typed_post_wave_replace_role(
    rop: ResolvedOp,
    *,
    parent_path: Path,
    first_destination: str,
    forward_destinations: frozenset[str],
) -> bool:
    """Prove that one REPLACE belongs after the relabel chain.

    The duplicate-target repair is tied to the first destination vacated from
    the inserted head.  The changed-renumber-source repair instead follows the
    typed edge whose source was replaced, so its exact target may be any
    destination in the proved forward chain.  Provenance alone never admits a
    write to the head or another unrelated slot.
    """
    target = _exact_subsection_target(rop)
    if (
        not rop.is_replace_action
        or target is None
        or target[0] != parent_path
    ):
        return False
    target_label = target[1]
    return (
        target_label == first_destination
        and has_recognizer(
            rop.provenance,
            RecognizerId.REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE,
        )
    ) or (
        target_label in forward_destinations
        and has_recognizer(
            rop.provenance,
            RecognizerId.REBASE_REPLACED_RENUMBER_SOURCE,
        )
    )


def _resolve_exact_parent(
    state: "ReplayState",
    parent_path: Path,
) -> tuple[Path, IRNode] | None:
    """Resolve the exact or uniquely chapter-scoped physical section parent."""
    if not parent_path:
        return None
    direct_candidates = (
        tuple(parent_path),
        (("hcontainer", ""),) + tuple(parent_path),
    )
    direct_matches = tuple(
        (candidate, node)
        for candidate in direct_candidates
        if (node := _tops.resolve(state.ir, candidate)) is not None
    )
    if len(direct_matches) == 1:
        path, node = direct_matches[0]
        return (path, node) if node.kind is IRNodeKind.SECTION else None
    if direct_matches:
        return None

    # Finnish chapter/section citations may omit a containing part. Reuse the
    # frontend's owned resolver, which succeeds only for one direct live
    # chapter/section match across all parts. The complete requested suffix
    # must still agree; a same-label global section is never enough.
    if (
        len(parent_path) < 2
        or parent_path[-2][0] != "chapter"
        or parent_path[-1][0] != "section"
        or any(kind == "part" for kind, _label in parent_path)
    ):
        return None
    physical_path = state.find_section_path(
        parent_path[-1][1],
        parent_path[-2][1],
        None,
    )
    if (
        physical_path is None
        or len(physical_path) < len(parent_path)
        or physical_path[-len(parent_path) :] != tuple(parent_path)
    ):
        return None
    node = _tops.resolve(state.ir, physical_path)
    if node is None or node.kind is not IRNodeKind.SECTION:
        return None
    return physical_path, node


def _connected_edge_components(
    edges: tuple[_SubsectionRelabelEdge, ...],
) -> tuple[tuple[_SubsectionRelabelEdge, ...], ...]:
    pending = list(edges)
    components: list[tuple[_SubsectionRelabelEdge, ...]] = []
    while pending:
        component = [pending.pop(0)]
        labels = {
            component[0].source_label,
            component[0].destination_label,
        }
        changed = True
        while changed:
            changed = False
            for edge in tuple(pending):
                if (
                    edge.source_label in labels
                    or edge.destination_label in labels
                ):
                    pending.remove(edge)
                    component.append(edge)
                    labels.update(
                        (edge.source_label, edge.destination_label)
                    )
                    changed = True
        components.append(tuple(component))
    return tuple(components)


def _wave_identity(
    *,
    source_statute: str,
    effective: str,
    parent_path: Path,
    edges: tuple[_SubsectionRelabelEdge, ...],
) -> str:
    path_text = "/".join(f"{kind}:{label}" for kind, label in parent_path)
    edge_text = ",".join(
        f"{edge.source_label}->{edge.destination_label}"
        for edge in sorted(
            edges,
            key=lambda candidate: (
                candidate.source_label,
                candidate.destination_label,
            ),
        )
    )
    return (
        f"{FI_ATOMIC_SUBSECTION_RELABEL_WAVE_RULE_ID}:"
        f"{source_statute}:{effective}:{path_text}:{edge_text}"
    )


def plan_atomic_subsection_relabel_waves(
    resolved: list[ResolvedOp],
    *,
    amendment_id: str,
    state: "ReplayState",
    replay_history_ops: list["LegalOperation"] | None,
) -> AtomicSubsectionWavePlan:
    """Preflight and schedule exact same-parent subsection relabel waves.

    A candidate is a connected chain of typed subsection ``Relabel`` operations
    plus exactly one same-source INSERT into the vacated head slot.  A chain of
    at least two relabels is always a candidate.  A single relabel is a
    candidate only when the same group also inserts into its head: that is the
    ``lisätään uusi N momentti, jolloin muutettu N momentti siirtyy N+1
    momentiksi`` shape, where the INSERT and the relabel must be scheduled as
    one displacement.  A lone relabel with no head INSERT stays an ordinary
    operation and is neither reordered nor blocked here.

    The chain is scheduled destination-vacating-first, followed by the INSERT
    and then zero or more typed REPLACEs, at most one for each distinct chain
    destination.  An occupied terminal destination is admitted only through
    the exact typed replay-history proof.  Every candidate failure blocks all
    operations touching the wave slots.
    """
    edges_by_parent: dict[Path, list[_SubsectionRelabelEdge]] = {}
    global_op_id_counts: dict[str, int] = {}
    for index, rop in enumerate(resolved):
        op_id = rop.op_id or ""
        global_op_id_counts[op_id] = (
            global_op_id_counts.get(op_id, 0) + 1
        )
        edge = _subsection_relabel_edge(index, rop)
        if edge is not None:
            edges_by_parent.setdefault(edge.parent_path, []).append(edge)

    result = list(resolved)
    authorizations: list[AtomicSubsectionRelabelAuthorization] = []
    blocks: list[AtomicSubsectionWaveBlock] = []

    for parent_path, parent_edges_list in edges_by_parent.items():
        for edges in _connected_edge_components(tuple(parent_edges_list)):
            if len(edges) < 2:
                if len(edges) != 1:
                    continue
                # A single insert-displacement edge is a wave only when the
                # same group inserts into its vacated head. Without that INSERT
                # the relabel is an ordinary operation, not a missing-member
                # candidate. Same-source custody keeps unrelated head writes
                # from turning a lone relabel into a blocked wave.
                edge = edges[0]
                edge_source = edge.rop.resolved_op_source
                edge_temporal = (
                    (
                        edge_source.statute_id,
                        edge_source.effective or edge_source.enacted,
                    )
                    if edge_source is not None
                    else ("", "")
                )
                has_same_source_head_insert = any(
                    rop.is_insert_action
                    and not rop.op.is_temporary
                    and _exact_subsection_target(rop)
                    == (parent_path, edge.source_label)
                    and (
                        (insert_source := rop.resolved_op_source)
                        is not None
                    )
                    and (
                        insert_source.statute_id,
                        insert_source.effective or insert_source.enacted,
                    )
                    == edge_temporal
                    for rop in resolved
                )
                if not has_same_source_head_insert:
                    continue
            labels = frozenset(
                label
                for edge in edges
                for label in (edge.source_label, edge.destination_label)
            )
            touching_by_index = {
                edge.index: edge.rop for edge in edges
            }
            touching_by_index.update(
                {
                    index: rop
                    for index, rop in enumerate(resolved)
                    if (
                        (
                            target := _exact_subsection_target(rop)
                        )
                        is not None
                        and target[0] == parent_path
                        and target[1] in labels
                    )
                    or (
                        (
                            intent_target :=
                            _intent_subsection_target(rop)
                        )
                        is not None
                        and intent_target[0] == parent_path
                        and intent_target[1] in labels
                    )
                }
            )
            touching = tuple(
                sorted(touching_by_index.items())
            )
            member_ids = tuple(
                dict.fromkeys(rop.op_id or "" for _index, rop in touching)
            )
            temporal_identities = tuple(
                (
                    source.statute_id,
                    source.effective or source.enacted,
                )
                if (source := rop.resolved_op_source) is not None
                else ("", "")
                for _index, rop in touching
            )
            source_statute, effective = (
                temporal_identities[0] if temporal_identities else ("", "")
            )
            wave_id = _wave_identity(
                source_statute=source_statute,
                effective=effective,
                parent_path=parent_path,
                edges=edges,
            )

            def _block(
                failure_code: AtomicSubsectionWaveFailureCode,
                reason: str,
                *,
                _wave_id: str = wave_id,
                _parent_path: Path = parent_path,
                _member_ids: tuple[str, ...] = member_ids,
            ) -> None:
                blocks.append(
                    AtomicSubsectionWaveBlock(
                        wave_id=_wave_id,
                        parent_path=_parent_path,
                        member_op_ids=_member_ids,
                        failure_code=failure_code,
                        reason=reason,
                    )
                )

            if (
                not member_ids
                or "" in member_ids
                or len(member_ids) != len(touching)
                or any(
                    global_op_id_counts[op_id] != 1
                    for op_id in member_ids
                )
            ):
                _block(
                    AtomicSubsectionWaveFailureCode.DUPLICATE_OR_BLANK_OP_ID,
                    "candidate wave operations do not have unique stable op ids",
                )
                continue
            if any(
                not edge.resolved_binding_matches_intent
                for edge in edges
            ) or any(
                (
                    rop.is_insert_action or rop.is_replace_action
                )
                and (
                    intent_target := _intent_subsection_target(rop)
                )
                is not None
                and intent_target[0] == parent_path
                and intent_target[1] in labels
                and not _post_write_resolved_binding_matches_intent(rop)
                for _index, rop in touching
            ):
                _block(
                    AtomicSubsectionWaveFailureCode
                    .RESOLVED_BINDING_MISMATCH,
                    "relabel intent source/destination disagrees with its exact resolved binding",
                )
                continue

            sources = [edge.source_label for edge in edges]
            destinations = [edge.destination_label for edge in edges]
            if (
                len(set(sources)) != len(sources)
                or len(set(destinations)) != len(destinations)
            ):
                _block(
                    AtomicSubsectionWaveFailureCode.SOURCE_OR_DESTINATION_AMBIGUOUS,
                    "candidate relabel sources or destinations are not unique",
                )
                continue
            heads = set(sources) - set(destinations)
            terminals = set(destinations) - set(sources)
            if len(heads) != 1 or len(terminals) != 1:
                _block(
                    AtomicSubsectionWaveFailureCode.CYCLE_OR_BRANCH,
                    "candidate relabel graph is cyclic or does not have one head and terminal",
                )
                continue
            head = next(iter(heads))
            terminal = next(iter(terminals))
            edge_from_source = {
                edge.source_label: edge for edge in edges
            }
            forward: list[_SubsectionRelabelEdge] = []
            cursor = head
            visited: set[str] = set()
            while cursor in edge_from_source and cursor not in visited:
                visited.add(cursor)
                edge = edge_from_source[cursor]
                forward.append(edge)
                cursor = edge.destination_label
            if (
                cursor != terminal
                or len(forward) != len(edges)
                or len(labels) != len(edges) + 1
            ):
                _block(
                    AtomicSubsectionWaveFailureCode.CYCLE_OR_BRANCH,
                    "candidate relabel graph is not one complete acyclic chain",
                )
                continue

            if (
                not temporal_identities
                or len(set(temporal_identities)) != 1
                or not source_statute
                or source_statute != amendment_id
                or not effective
            ):
                _block(
                    AtomicSubsectionWaveFailureCode.TEMPORAL_IDENTITY_MISMATCH,
                    "wave members do not share one non-empty source statute and effective date",
                )
                continue

            parent_resolution = _resolve_exact_parent(state, parent_path)
            if parent_resolution is None:
                _block(
                    AtomicSubsectionWaveFailureCode.EXACT_PARENT_MISSING,
                    "candidate wave exact subsection parent does not resolve uniquely",
                )
                continue
            physical_parent_path, parent_node = parent_resolution
            subsection_children = tuple(
                child
                for child in parent_node.children
                if child.kind is IRNodeKind.SUBSECTION
            )
            source_counts = {
                label: sum(child.label == label for child in subsection_children)
                for label in sources
            }
            destination_counts = {
                label: sum(
                    child.label == label
                    for child in subsection_children
                )
                for label in destinations
            }
            recoverable_absent_sources = frozenset(
                edge.source_label
                for edge in edges
                if (
                    source_counts[edge.source_label] == 0
                    and destination_counts[edge.destination_label] == 0
                    and bound_renumber_destination_payload(
                        edge.rop,
                        destination_label=edge.destination_label,
                    )
                    is not None
                )
            )
            if any(
                count != 1
                and label not in recoverable_absent_sources
                for label, count in source_counts.items()
            ):
                _block(
                    AtomicSubsectionWaveFailureCode.SOURCE_SLOT_MISSING_OR_AMBIGUOUS,
                    "one or more wave source slots are absent without one "
                    "governed destination payload, or duplicate in the exact parent",
                )
                continue

            inserts = tuple(
                (index, rop)
                for index, rop in touching
                if rop.is_insert_action
                and _exact_subsection_target(rop) == (parent_path, head)
            )
            if len(inserts) != 1:
                _block(
                    AtomicSubsectionWaveFailureCode.VACATED_SOURCE_INSERT_MISSING_OR_AMBIGUOUS,
                    "candidate wave must have exactly one INSERT into its vacated source slot",
                )
                continue
            insert_rop = inserts[0][1]
            insert_payload = insert_rop.resolved_amend_sub_ir()
            if (
                not insert_rop.replay_requires_apply_pass
                or not isinstance(insert_rop.intent, Insert)
                or insert_rop.intent.target.address
                != insert_rop.resolved_target_address
                or insert_payload is None
                or insert_payload.kind is not IRNodeKind.SUBSECTION
            ):
                _block(
                    AtomicSubsectionWaveFailureCode
                    .VACATED_SOURCE_INSERT_PAYLOAD_UNPROVED,
                    "vacated-slot INSERT lacks one typed assigned subsection payload",
                )
                continue

            first_destination = forward[0].destination_label
            forward_destinations = frozenset(
                edge.destination_label for edge in forward
            )
            replacements = tuple(
                (index, rop)
                for index, rop in touching
                if rop.is_replace_action
            )
            typed_replacements = tuple(
                item
                for item in replacements
                if _has_typed_post_wave_replace_role(
                    item[1],
                    parent_path=parent_path,
                    first_destination=first_destination,
                    forward_destinations=forward_destinations,
                )
            )
            replacement_targets = tuple(
                _exact_subsection_target(rop)
                for _index, rop in typed_replacements
            )
            if (
                len(typed_replacements) != len(replacements)
                or any(target is None for target in replacement_targets)
                or len(set(replacement_targets)) != len(replacement_targets)
            ):
                _block(
                    AtomicSubsectionWaveFailureCode.POST_WAVE_WRITE_AMBIGUOUS,
                    "post-wave REPLACE is duplicate, ambiguous, or lacks a typed "
                    "chain-destination rebase witness",
                )
                continue
            replacement_payloads = tuple(
                (replacement_rop, replacement_rop.resolved_amend_sub_ir())
                for _replacement_index, replacement_rop in typed_replacements
            )
            if any(
                (
                    not replacement_rop.replay_requires_apply_pass
                    or not isinstance(replacement_rop.intent, Replace)
                    or not isinstance(
                        replacement_rop.intent.target,
                        NodeTarget,
                    )
                    or replacement_rop.intent.target.address
                    != replacement_rop.resolved_target_address
                    or replacement_payload is None
                    or replacement_payload.kind
                    is not IRNodeKind.SUBSECTION
                )
                for replacement_rop, replacement_payload in replacement_payloads
            ):
                _block(
                    AtomicSubsectionWaveFailureCode
                    .POST_WAVE_REPLACE_PAYLOAD_UNPROVED,
                    "typed post-wave REPLACE lacks one assigned subsection payload",
                )
                continue

            selected_indices = {
                *(edge.index for edge in edges),
                *(index for index, _rop in inserts),
                *(index for index, _rop in typed_replacements),
            }
            unaccounted = tuple(
                (index, rop)
                for index, rop in touching
                if index not in selected_indices
            )
            if unaccounted:
                _block(
                    AtomicSubsectionWaveFailureCode.UNACCOUNTED_SLOT_WRITE,
                    "another operation touches a wave slot without a typed wave role",
                )
                continue

            terminal_nodes = tuple(
                child
                for child in subsection_children
                if child.label == terminal
            )
            if len(terminal_nodes) > 1:
                _block(
                    AtomicSubsectionWaveFailureCode.TERMINAL_DESTINATION_AMBIGUOUS,
                    "terminal wave destination is duplicate in the exact parent",
                )
                continue
            terminal_proof: ExactExpiredSubsectionSlotProof | None = None
            if terminal_nodes:
                assessment = assess_exact_expired_temporary_subsection_slot(
                    op=forward[-1].rop,
                    section_path=physical_parent_path,
                    subsection_label=terminal,
                    live_destination=terminal_nodes[0],
                    replay_history_ops=replay_history_ops,
                )
                if (
                    assessment.assessment_status
                    is not ExactExpiredSubsectionSlotStatus.PROVED
                ):
                    _block(
                        AtomicSubsectionWaveFailureCode.TERMINAL_DESTINATION_NOT_EXPIRED,
                        "terminal destination occupancy lacks exact expired-slot proof: "
                        f"{assessment.assessment_status.value}",
                    )
                    continue
                terminal_proof = assessment.proof

            vacate_order = tuple(reversed(forward))
            post_writes = tuple(rop for _index, rop in inserts) + tuple(
                rop for _index, rop in typed_replacements
            )
            scheduled = tuple(edge.rop for edge in vacate_order) + post_writes
            positions = sorted(selected_indices)
            if len(positions) != len(scheduled):
                raise RuntimeError(
                    "FI_ATOMIC_SUBSECTION_RELABEL_SCHEDULE_CARDINALITY_MISMATCH"
                )
            for position, rop in zip(positions, scheduled, strict=True):
                result[position] = rop

            for edge in edges:
                proof = (
                    terminal_proof
                    if edge.destination_label == terminal
                    else None
                )
                authorizations.append(
                    AtomicSubsectionRelabelAuthorization(
                        wave_id=wave_id,
                        op_id=edge.rop.op_id or "",
                        source_path=physical_parent_path
                        + (("subsection", edge.source_label),),
                        destination_path=physical_parent_path
                        + (("subsection", edge.destination_label),),
                        terminal_expired_slot_proof=proof,
                    )
                )

    return AtomicSubsectionWavePlan(
        ordered_ops=tuple(result),
        authorizations=tuple(authorizations),
        blocks=tuple(blocks),
    )


def stabilize_chapter_relabel_order(resolved: list[ResolvedOp]) -> list[ResolvedOp]:
    """Backward-compat alias for the broader same-parent relabel ordering helper."""
    return stabilize_same_parent_relabel_order(resolved)
