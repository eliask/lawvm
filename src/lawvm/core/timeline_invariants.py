"""Timeline overlay invariant validators (Phase 7).

Validates temporal-layer invariants on compiled timelines. These checks
catch the "replay drift" class of bugs where the materialized PIT tree
diverges from what the timeline data predicts.

Invariants checked:
  1. No overlapping permanent versions at the same address
  2. Temporary overlay consistency (expires present, non-overlapping)
  3. Expiry chain monotonicity for extended temporary versions
  4. Replay-timeline consistency (IR tree matches timeline predictions)
  5. Aggregate check running all four above

The replay-timeline accounting also records a narrow ownership observation for
labelled descendants carried by an operation-created parent snapshot.  An
``INSERT`` creates one authoritative parent timeline; its child surface is
intentionally ancestor-owned until a child operation creates an independent
timeline (see ``core.timeline._seed_payload_descendants``).  That state is
not a missing-timeline failure, but it must remain visible in the typed
account so a reduction in ``ir_without_timeline`` cannot hide work.

Usage:
    from lawvm.core.timeline_invariants import check_all_timeline_invariants
    violations = check_all_timeline_invariants(ir_node, timelines, pit_date)

API tier
--------
Internal validator surface for kernel timeline correctness. Important for
tests/diagnostics, but not a primary public product API.
"""

from dataclasses import dataclass, field, replace as dc_replace
from itertools import pairwise
from typing import Literal, NamedTuple, TypedDict
from collections.abc import Mapping, Sequence

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.invariant_profiles import TimelineInvariantFamily
from lawvm.core.statute_facets import is_statute_title_address
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    OperationSource,
    ProvisionVersion,
    version_source_grouping_key,
)
from lawvm.core.ir_helpers import _kind_str
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.phase_result import Finding
from lawvm.core.projection_rows import require_string_key_mapping
from lawvm.core.provenance import ExpiryOverride
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline import (
    Timelines,
    VersionSelectionResult,
    select_active_version_ex,
)
from lawvm.core.timeline_addresses import (
    STRUCTURAL_RENUMBER_SNAPSHOT_ATTR,
    _iter_nodes_with_address,
    legal_address_prefix,
)
from lawvm.core.statute_tree_paths import STATUTE_SUPPLEMENTS_ROOT_LABEL


class _ExpiryChainViolation(NamedTuple):
    index: int
    override: ExpiryOverride
    previous_expires: str


# ---------------------------------------------------------------------------
# 1. No overlapping permanent versions
# ---------------------------------------------------------------------------


class _PermanentVersionIdentityKey(NamedTuple):
    effective: str
    enacted: str
    source_id: str
    content_key: str


def _permanent_version_identity_key(version: ProvisionVersion) -> _PermanentVersionIdentityKey:
    """Identity for duplicate-row detection at one timeline address."""
    source_id = version_source_grouping_key(version)
    if version.content_hash:
        content_key = version.content_hash
    elif version.content is not None:
        content_key = " ".join(irnode_to_text(version.content).split())
    else:
        content_key = ""
    return _PermanentVersionIdentityKey(
        version.effective,
        version.enacted,
        source_id,
        content_key,
    )


def _collect_permanent_overlap_violations(timelines: Timelines) -> list[TimelineInvariantViolation]:
    """Classify same-effective permanent groups as duplicate rows vs true ambiguity."""
    violations: list[TimelineInvariantViolation] = []

    for address, tl in timelines.items():
        permanent = [v for v in tl.versions if v.variant_kind == "permanent"]
        permanent.sort(key=lambda v: (v.effective, v.enacted))
        i = 0
        while i < len(permanent):
            j = i + 1
            while j < len(permanent) and permanent[j].effective == permanent[i].effective:
                j += 1
            count = j - i
            if count > 1:
                same_effective = permanent[i:j]
                enacted_groups: dict[str, list[ProvisionVersion]] = {}
                for version in same_effective:
                    enacted_groups.setdefault(version.enacted, []).append(version)
                for enacted, enacted_group in enacted_groups.items():
                    max_sequence_by_source: dict[str, int] = {}
                    for version in enacted_group:
                        # Canonical owner: an inline empty-source key here
                        # merges distinct affecting works into one rank group
                        # and drops all but the highest sequence, so a genuine
                        # cross-work overlap is never reported.
                        source_id = version_source_grouping_key(version)
                        max_sequence_by_source[source_id] = max(
                            max_sequence_by_source.get(source_id, -1),
                            version.operation_sequence,
                        )
                    group = [
                        version
                        for version in enacted_group
                        if version.operation_sequence
                        == max_sequence_by_source[
                            version_source_grouping_key(version)
                        ]
                    ]
                    if len(group) < 2:
                        continue
                    identity_keys = {_permanent_version_identity_key(v) for v in group}
                    operation_sequences = tuple(
                        sorted({version.operation_sequence for version in group})
                    )
                    if len(identity_keys) == 1:
                        violations.append(
                            _typed_violation_from_address(
                                kind="duplicate_permanent_version_row",
                                address=address,
                                message=(
                                    f"DUPLICATE_PERMANENT_VERSION_ROW: {address}: "
                                    f"{len(group)} identical permanent version rows at "
                                    f"effective={permanent[i].effective!r}, "
                                    f"enacted={enacted!r}, "
                                    f"operation_sequences={operation_sequences!r}"
                                ),
                                detail={
                                    "duplicate_count": len(group),
                                    "operation_sequences": operation_sequences,
                                },
                            )
                        )
                    else:
                        enacted_dates = {v.enacted for v in group}
                        source_ids = sorted(
                            {
                                key
                                for key in (
                                    version_source_grouping_key(version)
                                    for version in group
                                )
                                if key
                            }
                        )
                        semantic_keys = {
                            _permanent_version_identity_key(version)[3] for version in group
                        }
                        violations.append(
                            _typed_violation_from_address(
                                kind="overlapping_permanent",
                                address=address,
                                message=(
                                    f"{address}: {len(group)} permanent versions with same "
                                    f"effective={permanent[i].effective!r}, "
                                    f"enacted={enacted!r} after source-local operation "
                                    "ordering (ambiguous precedence)"
                                ),
                                detail={
                                    "effective": permanent[i].effective,
                                    "duplicate_count": len(group),
                                    "enacted_dates": sorted(enacted_dates),
                                    "operation_sequences": operation_sequences,
                                    "source_statute_ids": source_ids,
                                    "distinct_identity_count": len(identity_keys),
                                    "absent_content_count": sum(
                                        1 for version in group if version.content is None
                                    ),
                                    "semantic_text_equal": len(semantic_keys) == 1,
                                },
                            )
                        )
            i = j

    return violations


def check_no_overlapping_permanent_versions(timelines: Timelines) -> list[str]:
    """Check that no two permanent versions are active at the same date.

    Identical duplicate ledger rows are reported separately from true
    precedence ambiguity between competing permanent versions.
    """
    return [violation.message for violation in _collect_permanent_overlap_violations(timelines)]


# ---------------------------------------------------------------------------
# 2. Temporary overlay consistency
# ---------------------------------------------------------------------------


def check_temporary_overlay_consistency(timelines: Timelines) -> list[str]:
    """Check temporary version consistency at each address.

    For each address with temporary versions:
      - Each temporary version should have a non-empty expires date
      - If expires < effective, flag as violation (would never be active)
      - If two temporary versions overlap in time, flag as ambiguity
    """
    violations: list[str] = []

    for address, tl in timelines.items():
        temporaries = [v for v in tl.versions if v.variant_kind == "temporary"]
        if not temporaries:
            continue

        # Check each temporary has expires and expires >= effective
        for v in temporaries:
            if not v.expires:
                source_info = ""
                if v.source:
                    source_info = f" (source={v.source.statute_id})"
                violations.append(
                    f"{address}: temporary version effective={v.effective!r} has no expires date{source_info}"
                )
                continue

            if v.expires < v.effective:
                source_info = ""
                if v.source:
                    source_info = f" (source={v.source.statute_id})"
                violations.append(
                    f"{address}: temporary version has expires={v.expires!r} < effective={v.effective!r}{source_info}"
                )

        # Check for overlapping temporaries
        # Sort by effective date
        sorted_temps = sorted(temporaries, key=lambda v: (v.effective, v.enacted))
        for a, b in pairwise(sorted_temps):
            # a is active in [a.effective, a.expires)
            # b is active in [b.effective, b.expires)
            # They overlap if a.expires > b.effective (and both have expires)
            if a.expires and b.effective < a.expires:
                violations.append(
                    f"{address}: overlapping temporary versions — "
                    f"v1=[{a.effective}, {a.expires}) vs "
                    f"v2=[{b.effective}, {b.expires or '...'})"
                )

    return violations


# ---------------------------------------------------------------------------
# 3. Expiry chain preserved
# ---------------------------------------------------------------------------


def check_expiry_chain_preserved(timelines: Timelines) -> list[str]:
    """Check that expiry extension chains are monotonically increasing.

    For addresses with temporary versions whose OperationSource has a
    non-empty expiry_chain:
      - Each successive extension should have a later new_expires than
        the previous one

    """
    violations: list[str] = []

    for address, tl in timelines.items():
        for v in tl.versions:
            if v.variant_kind != "temporary":
                continue
            if v.source is None:
                continue
            if not v.source.expiry_chain:
                continue

            for violation in _expiry_chain_violations(source=v.source):
                if violation.previous_expires == "empty":
                    violations.append(
                        f"{address}: expiry_chain[{violation.index}] has empty new_expires "
                        f"(source={violation.override.source_statute_id})"
                    )
                    continue
                violations.append(
                    f"{address}: expiry_chain[{violation.index}] new_expires="
                    f"{violation.override.new_expires!r} <= previous "
                    f"{violation.previous_expires!r} (not monotonically increasing)"
                )

    return violations


def _expiry_chain_violations(
    *,
    source: OperationSource,
) -> list[_ExpiryChainViolation]:
    violations: list[_ExpiryChainViolation] = []
    prev_expires = source.expires_original or ""
    for index, override in enumerate(source.expiry_chain):
        new_expires = override.new_expires or ""
        if not new_expires:
            violations.append(_ExpiryChainViolation(index, override, "empty"))
            continue
        if prev_expires and new_expires <= prev_expires:
            violations.append(_ExpiryChainViolation(index, override, prev_expires))
        prev_expires = new_expires
    return violations


# ---------------------------------------------------------------------------
# 4. Replay-timeline consistency
# ---------------------------------------------------------------------------


def _collect_addressed_nodes(
    node: IRNode,
    current_path: TreePath = (),
    *,
    root: str | None = None,
) -> dict[LegalAddress, IRNode]:
    """Collect all addressable nodes from an IR tree with their addresses.

    The timeline compiler preserves sparse ordinal selectors for duplicate
    labels carried through transparent containers.  The invariant checker
    must use the same identity-bearing traversal; a path-only map collapses
    those children and reports a false missing-materialization shadow.
    """
    if not current_path:
        return {
            dc_replace(address, root=root): addressed_node
            for address, addressed_node in _iter_nodes_with_address(node)
        }

    # ``current_path`` is retained for compatibility with the old private
    # helper signature.  Production callers start from a root, so this branch
    # is only a defensive adapter for any external diagnostic using the
    # historical recursive form.
    result: dict[LegalAddress, IRNode] = {}

    if node.kind == IRNodeKind.BODY:
        for child in node.children:
            result.update(_collect_addressed_nodes(child, current_path, root=root))
        return result

    if node.label is not None:
        addr_path = current_path + ((_kind_str(node.kind), node.label),)
        address = LegalAddress(path=addr_path, root=root)
        result[address] = node
        for child in node.children:
            result.update(_collect_addressed_nodes(child, addr_path, root=root))
    else:
        # Unlabelled node — not addressable; recurse under same path
        for child in node.children:
            result.update(_collect_addressed_nodes(child, current_path, root=root))

    return result


def _collect_statute_addressed_nodes(statute: IRStatute) -> dict[LegalAddress, IRNode]:
    """Collect all addressed nodes from both statute body and supplements."""
    result = _collect_addressed_nodes(statute.body, root=None)
    for supplement in statute.supplements:
        result.update(
            _collect_addressed_nodes(
                supplement,
                root=STATUTE_SUPPLEMENTS_ROOT_LABEL,
            )
        )
    return result


TimelineReplayConsistencyMode = Literal["full", "robust"]
TimelineInvariantTier = Literal["robust", "materialization_variant"]

_ROBUST_TIMELINE_VIOLATION_KINDS = frozenset(
    {
        "overlapping_permanent",
        "temporary_missing_expiry",
        "temporary_bad_interval",
        "temporary_overlap",
        "expiry_chain_non_monotone",
        "content_mismatch",
        "same_source_descendant_shadow",
        "ir_without_timeline",
        "timeline_without_ir",
        "active_descendant_not_materialized",
    }
)

# Robust timeline hits that prove replay/materialization drift — not temporal-ledger ambiguity.
# Apply-phase same-source conflicts are owned by REPLAY.TRANSITION_DETECTOR; these are
# post-materialization consistency witnesses suitable for PROVED_REPLAY_BUG promotion.
_EVIDENCE_PROMOTABLE_TIMELINE_KINDS = frozenset(
    {
        "content_mismatch",
        "same_source_descendant_shadow",
    }
)

_LEGACY_ALL_TIMELINE_INVARIANT_FAMILIES: tuple[TimelineInvariantFamily, ...] = (
    "temporal_overlap",
    "temporary_overlay",
    "expiry_chain",
    "replay_timeline",
)


def _materialization_roots(ir_node: IRNode | IRStatute) -> tuple[IRNode, ...]:
    if isinstance(ir_node, IRStatute):
        roots = [ir_node.body, *ir_node.supplements]
        return tuple(roots)
    if ir_node.kind == IRNodeKind.BODY:
        return (ir_node,)
    return (ir_node,)


def _resolve_nodes_at_path(
    ir_node: IRNode | IRStatute,
    address_or_path: LegalAddress | tuple[tuple[str, str], ...],
) -> tuple[IRNode, ...]:
    """Resolve materialized nodes by kind/label path, not only flat addressed indexes."""
    if isinstance(address_or_path, LegalAddress):
        address = address_or_path
        path = address.path
        root = address.root
    else:
        address = None
        path = address_or_path
        root = None
    # Rootless schedule addresses predate the compartment carrier. Preserve
    # that compatibility only for the explicit schedule path shape; a typed
    # body address remains body-scoped and never searches supplements.
    if root is None and path and path[0][0].casefold() == "schedule":
        root = STATUTE_SUPPLEMENTS_ROOT_LABEL
    if not path:
        if isinstance(ir_node, IRStatute) and root == STATUTE_SUPPLEMENTS_ROOT_LABEL:
            return tuple(ir_node.supplements)
        return _materialization_roots(ir_node)
    def _schedule_root_label_matches(actual: str, wanted: str) -> bool:
        """Match the two typed schedule-label spellings used by UK lanes.

        Source operations commonly carry ``22`` while enacted/replayed IR
        carries ``SCHEDULE 22``.  This is a presentation alias on the already
        selected supplements root, not a target search; both spellings are
        retained if the forest contains both so ambiguity cannot disappear.
        """

        actual_folded = actual.casefold().strip()
        wanted_folded = wanted.casefold().strip()
        if actual_folded == wanted_folded:
            return True
        actual_tail = actual_folded.removeprefix("schedule ").strip()
        wanted_tail = wanted_folded.removeprefix("schedule ").strip()
        return actual_tail == wanted_tail

    if isinstance(ir_node, IRStatute) and root == STATUTE_SUPPLEMENTS_ROOT_LABEL:
        frontier = list(ir_node.supplements)
        # A supplement is itself the top-level ``schedule`` node.  The
        # legacy rootless timeline address therefore consumes that root
        # segment before walking its children; treating it as a child lookup
        # makes every rooted schedule appear absent from the materialized IR.
        if path and frontier and path[0][0].casefold() == "schedule":
            first_kind, first_label = path[0]
            frontier = [
                node
                for node in frontier
                if _kind_str(node.kind) == first_kind
                and _schedule_root_label_matches(node.label or "", first_label)
            ]
            path = path[1:]
    elif isinstance(ir_node, IRStatute) and root is not None:
        frontier = []
    else:
        frontier = list(_materialization_roots(ir_node))

    def _matching_children(
        node: IRNode,
        wanted_kind: str,
        wanted_label: str,
    ) -> list[IRNode]:
        """Resolve one path step using the same transparent-carrier rule as
        ``_collect_addressed_nodes``.

        Anonymous XML carriers (p1group/crossheading/etc.) are not address
        components.  A direct-child-only lookup therefore disagrees with the
        addressed-node collector and reports every wrapped schedule child as
        absent.  Only labelled children can satisfy a path step; anonymous
        children are traversed, never admitted as a guessed target.
        """

        matches: list[IRNode] = []
        for child in node.children:
            if child.label is None:
                matches.extend(_matching_children(child, wanted_kind, wanted_label))
            elif _kind_str(child.kind) == wanted_kind and (child.label or "") == wanted_label:
                matches.append(child)
        return matches

    for kind, label in path:
        next_frontier: list[IRNode] = []
        for node in frontier:
            next_frontier.extend(_matching_children(node, kind, label))
        frontier = next_frontier
        if not frontier:
            return ()
    return tuple(frontier)


def _legacy_schedule_address_aliases(address: LegalAddress) -> tuple[LegalAddress, ...]:
    """Return the explicit/rootless compatibility pair for schedule paths."""

    if not address.path or address.path[0][0].casefold() != "schedule":
        return (address,)
    alternate_root = (
        STATUTE_SUPPLEMENTS_ROOT_LABEL
        if address.root is None
        else None
    )
    alternate = LegalAddress(
        path=address.path,
        special=address.special,
        ordinals=address.ordinals,
        root=alternate_root,
    )
    return (address, alternate)


def _active_version_for_address(
    address: LegalAddress,
    active_versions: Mapping[LegalAddress, ProvisionVersion],
) -> ProvisionVersion | None:
    """Resolve one active version without crossing distinct schedule roots."""

    candidates = [
        active_versions[alias]
        for alias in _legacy_schedule_address_aliases(address)
        if alias in active_versions
    ]
    if not candidates:
        return None
    first, *rest = candidates
    if all(candidate == first for candidate in rest):
        return first
    return None


def _selection_detail_for_address(
    address: LegalAddress,
    selection_notes: Mapping[LegalAddress, SelectionDetail],
) -> SelectionDetail | None:
    candidates = [
        selection_notes[alias]
        for alias in _legacy_schedule_address_aliases(address)
        if alias in selection_notes
    ]
    if not candidates:
        return None
    first, *rest = candidates
    if all(candidate == first for candidate in rest):
        return first
    return None


def _normalized_ir_text(node: IRNode) -> str:
    return " ".join(irnode_to_text(node).split())


def _is_facet_timeline_address(address: LegalAddress) -> bool:
    """Timeline addresses for facets/title carriers outside the addressed-node walk."""
    return is_statute_title_address(address) or address.special is not None


def _address_present_in_materialized_tree(
    ir_node: IRNode | IRStatute,
    address: LegalAddress,
    ir_nodes: Mapping[LegalAddress, IRNode],
) -> bool:
    if address in ir_nodes:
        return True
    return bool(_resolve_nodes_at_path(ir_node, address))


def _materialized_node_for_address(
    ir_node: IRNode | IRStatute,
    address: LegalAddress,
    ir_nodes: Mapping[LegalAddress, IRNode],
) -> IRNode | None:
    if address in ir_nodes:
        return ir_nodes[address]
    resolved = _resolve_nodes_at_path(ir_node, address)
    if len(resolved) == 1:
        return resolved[0]
    return None


def _ancestor_owned_insert_descendant_witness(
    *,
    address: LegalAddress,
    materialized_node: IRNode,
    active_versions: Mapping[LegalAddress, ProvisionVersion],
) -> tuple[LegalAddress, ProvisionVersion] | None:
    """Prove that an unindexed IR descendant is carried by an inserted parent.

    ``compile_timelines`` deliberately does not mint independent rows for
    every child of an ``INSERT`` payload.  Treating those children as orphaned
    would turn an intentional ownership boundary into a false
    ``IR_WITHOUT_TIMELINE`` finding.  This helper is deliberately narrow:

    * the nearest active ancestor must have operation provenance (a base
      snapshot has no ``OperationSource`` and cannot confer this exception);
    * the ancestor's selected payload must contain exactly one node at the
      descendant's relative address; and
    * that node must be structurally equal to the materialized node.

    A text-only or label-only match is insufficient: sibling deletion or a
    stale overlay must remain a real residual.
    """
    if len(address.path) <= 1:
        return None

    def resolve_relative(root: IRNode, relative: tuple[tuple[str, str], ...]) -> IRNode | None:
        frontier: tuple[IRNode, ...] = (root,)

        def matching_children(
            node: IRNode,
            wanted_kind: str,
            wanted_label: str,
        ) -> tuple[IRNode, ...]:
            """Walk anonymous presentation carriers without making them address steps.

            The addressed-node collector and timeline seeder flatten unlabeled
            carriers such as ``p1group``/``crossheading``.  Ancestor ownership
            must use the same coordinate frame: otherwise a structurally exact
            child carried by an inserted parent is misclassified as an orphan.
            Traversal remains conservative—every labelled match is retained, so
            duplicate carriers are ambiguous rather than first-match wins.
            """

            matches: list[IRNode] = []
            for child in node.children:
                if child.label is None:
                    matches.extend(
                        matching_children(child, wanted_kind, wanted_label)
                    )
                elif (
                    _kind_str(child.kind) == wanted_kind
                    and (child.label or "") == wanted_label
                ):
                    matches.append(child)
            return tuple(matches)

        for kind, label in relative:
            matches: list[IRNode] = []
            for node in frontier:
                matches.extend(matching_children(node, kind, label))
            if len(matches) != 1:
                return None
            (only_match,) = matches
            frontier = (only_match,)
        return frontier[0]

    # Prefer the nearest owner.  A parent-created snapshot is the only
    # authority we need; allowing a farther base ancestor would hide a real
    # missing child timeline when an intermediate node is malformed.
    for depth in range(len(address.path) - 1, 0, -1):
        ancestor = LegalAddress(
            path=address.path[:depth],
            ordinals=tuple(
                (index, ordinal)
                for index, ordinal in address.ordinals
                if index < depth
            ),
            root=address.root,
        )
        version = _active_version_for_address(ancestor, active_versions)
        if version is None or version.content is None or version.source is None:
            continue
        candidate = resolve_relative(version.content, address.path[depth:])
        if candidate is None or candidate != materialized_node:
            continue
        return ancestor, version
    return None


def _ancestor_owned_insert_descendant_message(
    *,
    address: LegalAddress,
    ancestor_address: LegalAddress,
    ancestor_version: ProvisionVersion,
    pit_date: str,
) -> str:
    source_statute = _source_statute_id(ancestor_version)
    source_text = f" from {source_statute}" if source_statute else ""
    return (
        f"ANCESTOR_OWNED_INSERT_DESCENDANT: {address} is present in the "
        f"materialized IR at {pit_date} but has no independent timeline row; "
        f"the exact node is carried by operation-created ancestor "
        f"{ancestor_address}{source_text}. This is an accounting observation, "
        "not a missing-timeline failure; an independently scoped child op may "
        "mint its own row."
    )


def _materialized_text_witness(
    *,
    ir_node: IRNode | IRStatute,
    address: LegalAddress,
    timeline_text: str,
    ir_nodes: Mapping[LegalAddress, IRNode],
) -> bool:
    """Return True when timeline text is already represented in the materialized tree."""
    norm_tl = " ".join(timeline_text.split())
    if not norm_tl:
        return True

    seen: set[int] = set()
    candidates: list[IRNode] = []
    if address in ir_nodes:
        candidates.append(ir_nodes[address])
    candidates.extend(_resolve_nodes_at_path(ir_node, address))
    for node in candidates:
        node_id = id(node)
        if node_id in seen:
            continue
        seen.add(node_id)
        if norm_tl in _normalized_ir_text(node):
            return True

    for depth in range(len(address.path) - 1, 0, -1):
        prefix = legal_address_prefix(address, depth)
        prefix_nodes: list[IRNode] = []
        if prefix in ir_nodes:
            prefix_nodes.append(ir_nodes[prefix])
        prefix_nodes.extend(_resolve_nodes_at_path(ir_node, prefix))
        for node in prefix_nodes:
            node_id = id(node)
            if node_id in seen:
                continue
            seen.add(node_id)
            if norm_tl in _normalized_ir_text(node):
                return True
    return False


def check_replay_timeline_consistency(
    ir_node: IRNode | IRStatute,
    timelines: Timelines,
    pit_date: str,
) -> list[str]:
    """Compare materialized PIT IR tree with timeline predictions.

    This is the most important validator — catches "replay drift" bugs where
    the materialized tree diverges from what select_active_version predicts.

    Checks:
      - Every section-level node in the IR has a corresponding active
        timeline version
      - Every timeline with an active version at pit_date has content
        in the IR (or is a known tombstone)
      - Content text matches between timeline version and IR node
    """
    violations: list[str] = []

    # Collect all addressed nodes from the IR tree
    ir_nodes = (
        _collect_statute_addressed_nodes(ir_node)
        if isinstance(ir_node, IRStatute)
        else _collect_addressed_nodes(ir_node)
    )

    # Collect all active timeline versions at pit_date
    active_versions, selection_notes = _active_versions_with_selection_notes(timelines, pit_date)

    # Check 1: IR nodes without corresponding active timeline version
    for address in ir_nodes:
        if _active_version_for_address(address, active_versions) is None:
            if _is_facet_timeline_address(address):
                continue
            # Not necessarily a bug — the IR may contain base content that
            # predates the timeline system (e.g., unlabeled structural nodes).
            # Only flag section-level addresses (depth 1-2) which should
            # always have timeline entries.
            if len(address.path) <= 2:
                ancestor_witness = _ancestor_owned_insert_descendant_witness(
                    address=address,
                    materialized_node=ir_nodes[address],
                    active_versions=active_versions,
                )
                if ancestor_witness is not None:
                    ancestor_address, ancestor_version = ancestor_witness
                    violations.append(
                        _ancestor_owned_insert_descendant_message(
                            address=address,
                            ancestor_address=ancestor_address,
                            ancestor_version=ancestor_version,
                            pit_date=pit_date,
                        )
                    )
                    continue
                note = _selection_detail_for_address(address, selection_notes)
                note_text = f" ({_selection_note_from_detail(note)})" if note else ""
                violations.append(
                    f"IR_WITHOUT_TIMELINE: {address} present in IR "
                    f"but has no active timeline version at {pit_date}{note_text}"
                )

    # Check 2: Active timeline versions without corresponding IR nodes
    for address, version in active_versions.items():
        if version is None:
            continue
        is_tombstone = version.content is None
        if is_tombstone:
            # Tombstone — IR should NOT have this address (it's repealed).
            # But some implementations materialize tombstones as placeholder
            # text (e.g., "§ X on kumottu"). Check for presence but don't
            # flag as error — the placeholder pattern is valid.
            continue

        if _is_facet_timeline_address(address):
            continue
        if _address_present_in_materialized_tree(ir_node, address, ir_nodes):
            continue
        if _ancestor_repeal_masks_descendant(
            address=address,
            descendant_version=version,
            active_versions=active_versions,
        ) or _lower_parent_snapshot_masks_descendant(
            address=address,
            descendant_version=version,
            active_versions=active_versions,
        ) or _complete_parent_snapshot_masks_descendant(
            address=address,
            descendant_version=version,
            active_versions=active_versions,
        ):
            continue
        if len(address.path) <= 2:
            violations.append(
                f"TIMELINE_WITHOUT_IR: {address} has active timeline version at {pit_date} but is missing from IR"
            )

    # Check 3: Content text mismatch between timeline and IR
    for address, version in active_versions.items():
        if version is None:
            continue
        if version.content is None:
            continue  # tombstone
        materialized_node = _materialized_node_for_address(ir_node, address, ir_nodes)
        if materialized_node is None:
            continue

        timeline_text = irnode_to_text(version.content).strip()
        ir_text = _normalized_ir_text(materialized_node)

        # Normalize whitespace for comparison
        timeline_norm = " ".join(timeline_text.split())
        ir_norm = " ".join(ir_text.split())

        if timeline_norm and ir_norm and timeline_norm != ir_norm:
            # Only flag section-node mismatches. Deeper descendants may be
            # intentionally composed into their parent during materialization.
            if _is_section_address(address):
                tl_preview = timeline_norm[:80]
                ir_preview = ir_norm[:80]
                violations.append(f"CONTENT_MISMATCH: {address} timeline={tl_preview!r}... vs ir={ir_preview!r}...")

    for violation in _same_source_descendant_shadow_violations(
        ir_nodes=ir_nodes,
        active_versions=active_versions,
        pit_date=pit_date,
    ):
        violations.append(
            _same_source_descendant_shadow_message(
                address=violation.address,
                ancestor_address=violation.ancestor_address,
                descendant_version=violation.descendant_version,
                timeline_text=violation.timeline_text,
                materialized_text=violation.materialized_text,
                pit_date=pit_date,
            )
        )

    for violation in _active_descendant_materialization_violations(
        ir_node=ir_node,
        ir_nodes=ir_nodes,
        active_versions=active_versions,
    ):
        violations.append(
            _active_descendant_materialization_message(
                violation=violation,
                pit_date=pit_date,
            )
        )

    return violations


# ---------------------------------------------------------------------------
# 5. Aggregate check
# ---------------------------------------------------------------------------


def check_all_timeline_invariants(
    ir_node: IRNode | IRStatute,
    timelines: Timelines,
    pit_date: str,
) -> list[str]:
    """Run all timeline invariant checks and return combined violations.

    Args:
        ir_node:    The materialized PIT IR body node.
        timelines:  Compiled timelines dict (from compile_timelines or ingest_*).
        pit_date:   The point-in-time date used for materialization.

    Returns:
        List of violation description strings. Empty = all invariants hold.
    """
    violations: list[str] = []
    violations.extend(check_no_overlapping_permanent_versions(timelines))
    violations.extend(check_temporary_overlay_consistency(timelines))
    violations.extend(check_expiry_chain_preserved(timelines))
    violations.extend(check_replay_timeline_consistency(ir_node, timelines, pit_date))
    return violations


# ---------------------------------------------------------------------------
# C3: Typed section-local invariant violations
# ---------------------------------------------------------------------------

InvariantKind = Literal[
    "overlapping_permanent",
    "duplicate_permanent_version_row",
    "temporary_missing_expiry",
    "temporary_bad_interval",
    "temporary_overlap",
    "expiry_chain_non_monotone",
    "ir_without_timeline",
    "ancestor_owned_insert_descendant",
    "timeline_without_ir",
    "content_mismatch",
    "same_source_descendant_shadow",
    "active_descendant_not_materialized",
]


class SelectionDetail(TypedDict):
    selection_status: str
    required_dimensions: tuple[str, ...]
    candidate_count: int


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineInvariantViolation:
    """Typed timeline invariant violation with section attribution (C3).

    Carries the section label affected and enough detail for evidence
    to promote to PROVED_REPLAY_BUG.
    """

    kind: InvariantKind
    section_label: str  # extracted from LegalAddress (e.g., "12")
    address_path: str  # full address string for diagnostics
    message: str
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "detail", freeze_mapping(self.detail))


def _timeline_violation_tier(kind: InvariantKind, *, mode: TimelineReplayConsistencyMode) -> TimelineInvariantTier:
    if kind not in _ROBUST_TIMELINE_VIOLATION_KINDS:
        return "materialization_variant"
    if mode == "full":
        return "robust"
    if kind in {
        "ir_without_timeline",
        "timeline_without_ir",
        "active_descendant_not_materialized",
    }:
        return "materialization_variant"
    return "robust"


def _with_timeline_tier(
    violation: TimelineInvariantViolation,
    *,
    mode: TimelineReplayConsistencyMode,
) -> TimelineInvariantViolation:
    tier = _timeline_violation_tier(violation.kind, mode=mode)
    detail = dict(violation.detail)
    detail["tier"] = tier
    return TimelineInvariantViolation(
        kind=violation.kind,
        section_label=violation.section_label,
        address_path=violation.address_path,
        message=violation.message,
        detail=detail,
    )


def _typed_violation_from_address(
    *,
    kind: InvariantKind,
    address: LegalAddress,
    message: str,
    detail: Mapping[str, JsonValue] | None = None,
) -> TimelineInvariantViolation:
    """Build a typed violation from a concrete LegalAddress."""
    return TimelineInvariantViolation(
        kind=kind,
        section_label=_section_label_from_address(address),
        address_path=str(address),
        message=message,
        detail=dict(detail or {}),
    )


def _section_label_from_address(address: LegalAddress) -> str:
    """Extract section-level label from a LegalAddress.

    Returns the label of the first 'section'-kind path element,
    or the leaf label if no explicit section kind exists.
    """
    for kind, label in address.path:
        if kind == "section":
            return label
    # Fallback: use leaf label
    return address.path[-1][1] if address.path else ""


def _is_section_address(address: LegalAddress) -> bool:
    """Return True when the address points at a section node."""
    return bool(address.path) and address.path[-1][0] == "section"


def _has_newer_active_descendant_overlay(
    address: LegalAddress,
    parent_version: ProvisionVersion,
    active_versions: Mapping[LegalAddress, ProvisionVersion],
) -> bool:
    """Return whether materialization may overlay a newer child snapshot.

    Section timeline rows are structural snapshots.  Materialization can
    legitimately replace a snapshot's descendants with later child versions
    (or remove a child via a later tombstone), so the rendered section text is
    not expected to remain byte-identical to that parent row.  Keep the
    content-mismatch invariant for standalone section writes, but do not call
    this normal descendant overlay a replay defect.
    """
    parent_order = (
        parent_version.effective,
        parent_version.enacted,
        parent_version.operation_sequence,
    )
    for address_alias in _legacy_schedule_address_aliases(address):
        for descendant_address, descendant_version in active_versions.items():
            if descendant_version is None:
                continue
            if len(descendant_address.path) <= len(address_alias.path):
                continue
            if descendant_address.path[: len(address_alias.path)] != address_alias.path:
                continue
            if address_alias.root != descendant_address.root:
                continue
            if (
                descendant_version.effective,
                descendant_version.enacted,
                descendant_version.operation_sequence,
            ) > parent_order:
                return True
    return False


def _section_path_depth(address: LegalAddress) -> int | None:
    for index, (kind, _label) in enumerate(address.path, start=1):
        if kind == "section":
            return index
    return None


def _is_section_descendant_address(address: LegalAddress) -> bool:
    section_depth = _section_path_depth(address)
    return section_depth is not None and len(address.path) > section_depth


def _source_statute_id(version: ProvisionVersion) -> str:
    return version_source_grouping_key(version)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _SameSourceDescendantShadowViolation:
    address: LegalAddress
    ancestor_address: LegalAddress
    descendant_version: ProvisionVersion
    ancestor_version: ProvisionVersion
    timeline_text: str
    materialized_text: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ActiveDescendantMaterializationViolation:
    address: LegalAddress
    ancestor_address: LegalAddress | None
    descendant_version: ProvisionVersion
    timeline_text: str
    ancestor_materialized_text: str


def _nearest_same_source_ancestor_version(
    address: LegalAddress,
    version: ProvisionVersion,
    active_versions: Mapping[LegalAddress, ProvisionVersion],
) -> tuple[LegalAddress, ProvisionVersion] | None:
    source_statute = _source_statute_id(version)
    if not source_statute:
        return None
    for depth in range(len(address.path) - 1, 0, -1):
        ancestor_address = legal_address_prefix(address, depth)
        ancestor_version = _active_version_for_address(ancestor_address, active_versions)
        if ancestor_version is None or ancestor_version.content is None:
            continue
        if _source_statute_id(ancestor_version) == source_statute:
            return ancestor_address, ancestor_version
    return None


def _same_source_descendant_shadow_violations(
    *,
    ir_nodes: Mapping[LegalAddress, IRNode],
    active_versions: Mapping[LegalAddress, ProvisionVersion],
    pit_date: str,
) -> list[_SameSourceDescendantShadowViolation]:
    violations: list[_SameSourceDescendantShadowViolation] = []
    for address, version in active_versions.items():
        if len(address.path) <= 1:
            continue
        if version.content is None:
            continue
        if _ancestor_repeal_masks_descendant(
            address=address,
            descendant_version=version,
            active_versions=active_versions,
        ) or _lower_parent_snapshot_masks_descendant(
            address=address,
            descendant_version=version,
            active_versions=active_versions,
        ) or _complete_parent_snapshot_masks_descendant(
            address=address,
            descendant_version=version,
            active_versions=active_versions,
        ):
            continue
        ancestor_pair = _nearest_same_source_ancestor_version(address, version, active_versions)
        if ancestor_pair is None:
            continue
        ancestor_address, ancestor_version = ancestor_pair
        if _has_newer_active_descendant_overlay(
            address,
            version,
            active_versions,
        ):
            continue
        timeline_text = " ".join(irnode_to_text(version.content).split())
        if not timeline_text:
            continue
        materialized_node = next(
            (
                ir_nodes[alias]
                for alias in _legacy_schedule_address_aliases(address)
                if alias in ir_nodes
            ),
            None,
        )
        materialized_text = (
            " ".join(irnode_to_text(materialized_node).split())
            if materialized_node is not None
            else ""
        )
        if materialized_text == timeline_text:
            continue
        violations.append(
            _SameSourceDescendantShadowViolation(
                address=address,
                ancestor_address=ancestor_address,
                descendant_version=version,
                ancestor_version=ancestor_version,
                timeline_text=timeline_text,
                materialized_text=materialized_text,
            )
        )
    return violations


def _same_source_descendant_shadow_message(
    *,
    address: LegalAddress,
    ancestor_address: LegalAddress,
    descendant_version: ProvisionVersion,
    timeline_text: str,
    materialized_text: str,
    pit_date: str,
) -> str:
    source_statute = _source_statute_id(descendant_version)
    materialized_preview = materialized_text[:80] if materialized_text else "<missing>"
    return (
        f"SAME_SOURCE_DESCENDANT_SHADOW: {address} selected descendant from "
        f"{source_statute} at {pit_date} is not materialized under same-source "
        f"ancestor {ancestor_address}; timeline={timeline_text[:80]!r}... vs "
        f"ir={materialized_preview!r}..."
    )


def _nearest_materialized_ancestor(
    address: LegalAddress,
    ir_nodes: Mapping[LegalAddress, IRNode],
) -> tuple[LegalAddress, IRNode] | None:
    for depth in range(len(address.path) - 1, 0, -1):
        ancestor_address = legal_address_prefix(address, depth)
        ancestor_node = next(
            (
                ir_nodes[alias]
                for alias in _legacy_schedule_address_aliases(ancestor_address)
                if alias in ir_nodes
            ),
            None,
        )
        if ancestor_node is not None:
            selected_address = next(
                alias
                for alias in _legacy_schedule_address_aliases(ancestor_address)
                if alias in ir_nodes
            )
            return selected_address, ancestor_node
    return None


def _normalized_ir_text(node: IRNode) -> str:
    return " ".join(irnode_to_text(node).split())


def _node_has_relative_address(
    node: IRNode,
    relative_path: tuple[tuple[str, str], ...],
) -> bool:
    """Return whether a complete parent payload carries one child path.

    The materializer treats unlabeled structural carriers as transparent when
    resolving a descendant address.  The invariant checker must use the same
    proof rather than a flat child lookup; otherwise a complete parent snapshot
    can be mistaken for missing state merely because the source inserted a
    crossheading/p1group wrapper around the child.
    """
    if not relative_path:
        return True
    kind, label = relative_path[0]
    for child in node.children:
        if child.label is None:
            if _kind_str(child.kind) == kind and not label:
                if _node_has_relative_address(child, relative_path[1:]):
                    return True
                continue
            if _node_has_relative_address(child, relative_path):
                return True
            continue
        if _kind_str(child.kind) != kind or child.label != label:
            continue
        if _node_has_relative_address(child, relative_path[1:]):
            return True
    return False


def _complete_parent_snapshot_masks_descendant(
    *,
    address: LegalAddress,
    descendant_version: ProvisionVersion,
    active_versions: Mapping[LegalAddress, ProvisionVersion],
) -> bool:
    """Prove that a missing active child is owned by a newer parent snapshot.

    ``materialize_pit_ex`` removes an older descendant when a typed complete
    parent snapshot (``snapshot_ownership=complete_subtree``) supersedes that
    child.  The
    timeline invariant pass receives the pre-materialization active-version
    map, so it must apply the same narrow ownership rule before calling the
    child's absence a replay defect.  Absence from a complete payload is
    intentional negative space; a child that is carried by the payload, or a
    child newer than the parent, remains fully checkable.
    """
    if len(address.path) <= 1:
        return False
    for depth in range(len(address.path) - 1, 0, -1):
        parent_address = legal_address_prefix(address, depth)
        parent_version = _active_version_for_address(parent_address, active_versions)
        if parent_version is None or parent_version.content is None:
            continue
        if parent_address.leaf_kind() not in {
            "schedule",
            "part",
            "chapter",
            "section",
            "subsection",
        }:
            continue
        content = parent_version.content
        if parent_version.snapshot_ownership != "complete_subtree":
            continue
        parent_date_rank = (parent_version.effective, parent_version.enacted)
        descendant_date_rank = (descendant_version.effective, descendant_version.enacted)
        if parent_date_rank < descendant_date_rank:
            continue
        if parent_date_rank == descendant_date_rank:
            # Equal-date precedence is source-scoped. A parser sequence from a
            # different source is not authority for hiding a child; the
            # materializer only admits this tie-break for a same-source section
            # snapshot with a proved structural payload.
            if parent_address.leaf_kind() == "section":
                if _source_statute_id(parent_version) != _source_statute_id(descendant_version):
                    continue
                if parent_version.operation_sequence < descendant_version.operation_sequence:
                    continue
                if not any(
                    _kind_str(child.kind) in {"subsection", "item"} and child.label
                    for child in content.children
                ):
                    continue
            elif parent_address.leaf_kind() == "subsection":
                if _source_statute_id(parent_version) != _source_statute_id(descendant_version):
                    continue
                if parent_version.operation_sequence < descendant_version.operation_sequence:
                    continue
            else:
                continue
        if _node_has_relative_address(content, address.path[depth:]):
            continue
        return True
    return False


def _lower_parent_snapshot_masks_descendant(
    *,
    address: LegalAddress,
    descendant_version: ProvisionVersion,
    active_versions: Mapping[LegalAddress, ProvisionVersion],
) -> bool:
    """Mirror PIT masking for a selected lower-granularity parent snapshot.

    ``materialize_pit_ex`` treats a selected parent below section/chapter/part
    as the complete post-operation subtree for that address.  A later parent
    snapshot therefore owns older child timeline rows even when the parent is
    a subsection or definition paragraph rather than a section root.  The
    invariant checker previously omitted this lower-parent branch and reported
    the intentionally absent historical children as active replay defects.

    The proof is deliberately temporal and address-based: only a strictly
    newer parent version can mask the child, and structural renumber snapshots
    remain outside this recovery lane. Equal-date precedence stays visible to
    the existing typed complete-parent/source rules.
    """

    if len(address.path) <= 1:
        return False
    descendant_rank = (descendant_version.effective, descendant_version.enacted)
    for depth in range(len(address.path) - 1, 0, -1):
        parent_address = legal_address_prefix(address, depth)
        parent_version = _active_version_for_address(parent_address, active_versions)
        if parent_version is None or parent_version.content is None:
            continue
        if parent_address.leaf_kind() in {"schedule", "part", "chapter", "section"}:
            continue
        if parent_version.content.attrs.get(STRUCTURAL_RENUMBER_SNAPSHOT_ATTR) == "1":
            continue
        parent_rank = (parent_version.effective, parent_version.enacted)
        if parent_rank > descendant_rank:
            return True
    return False


def _ancestor_repeal_masks_descendant(
    *,
    address: LegalAddress,
    descendant_version: ProvisionVersion,
    active_versions: Mapping[LegalAddress, ProvisionVersion],
) -> bool:
    """Mirror PIT subtree masking for a selected ancestor repeal.

    ``materialize_pit_ex`` removes every selected descendant whose effective
    rank is at or before a selected ancestor tombstone.  The timeline map still
    retains those historical child rows for auditability, so treating them as
    active-but-missing materialized nodes would report a replay defect for an
    intentional repeal.  Keep the exemption exact: a child effective after the
    repeal remains independently actionable, and no address/text heuristic is
    used to cross a missing ancestor.
    """

    if len(address.path) <= 1:
        return False
    descendant_date_rank = (descendant_version.effective, descendant_version.enacted)
    for depth in range(len(address.path) - 1, 0, -1):
        ancestor_address = legal_address_prefix(address, depth)
        ancestor_version = _active_version_for_address(ancestor_address, active_versions)
        if ancestor_version is None or ancestor_version.content is not None:
            continue
        ancestor_date_rank = (ancestor_version.effective, ancestor_version.enacted)
        if descendant_date_rank <= ancestor_date_rank:
            return True
    return False


def _active_descendant_materialization_violations(
    *,
    ir_node: IRNode | IRStatute,
    ir_nodes: Mapping[LegalAddress, IRNode],
    active_versions: Mapping[LegalAddress, ProvisionVersion],
) -> list[_ActiveDescendantMaterializationViolation]:
    violations: list[_ActiveDescendantMaterializationViolation] = []
    for address, version in active_versions.items():
        if not _is_section_descendant_address(address):
            continue
        if version.content is None:
            continue
        if _ancestor_repeal_masks_descendant(
            address=address,
            descendant_version=version,
            active_versions=active_versions,
        ) or _lower_parent_snapshot_masks_descendant(
            address=address,
            descendant_version=version,
            active_versions=active_versions,
        ) or _complete_parent_snapshot_masks_descendant(
            address=address,
            descendant_version=version,
            active_versions=active_versions,
        ):
            continue
        if address in ir_nodes or _resolve_nodes_at_path(ir_node, address):
            continue
        timeline_text = _normalized_ir_text(version.content)
        if not timeline_text:
            continue
        if _materialized_text_witness(
            ir_node=ir_node,
            address=address,
            timeline_text=timeline_text,
            ir_nodes=ir_nodes,
        ):
            continue
        ancestor_pair = _nearest_materialized_ancestor(address, ir_nodes)
        if ancestor_pair is None:
            for depth in range(len(address.path) - 1, 0, -1):
                prefix = legal_address_prefix(address, depth)
                resolved = _resolve_nodes_at_path(ir_node, prefix)
                if resolved:
                    ancestor_pair = (prefix, resolved[0])
                    break
        if ancestor_pair is None:
            violations.append(
                _ActiveDescendantMaterializationViolation(
                    address=address,
                    ancestor_address=None,
                    descendant_version=version,
                    timeline_text=timeline_text,
                    ancestor_materialized_text="",
                )
            )
            continue
        ancestor_address, ancestor_node = ancestor_pair
        ancestor_text = _normalized_ir_text(ancestor_node)
        violations.append(
            _ActiveDescendantMaterializationViolation(
                address=address,
                ancestor_address=ancestor_address,
                descendant_version=version,
                timeline_text=timeline_text,
                ancestor_materialized_text=ancestor_text,
            )
        )
    return violations


def _active_descendant_materialization_message(
    *,
    violation: _ActiveDescendantMaterializationViolation,
    pit_date: str,
) -> str:
    source_statute = _source_statute_id(violation.descendant_version)
    source_text = f" from {source_statute}" if source_statute else ""
    ancestor_address = (
        str(violation.ancestor_address)
        if violation.ancestor_address is not None
        else "<missing>"
    )
    ancestor_text = violation.ancestor_materialized_text
    ancestor_preview = ancestor_text[:80] if ancestor_text else "<missing>"
    return (
        f"ACTIVE_DESCENDANT_NOT_MATERIALIZED: {violation.address} has active "
        f"descendant timeline content{source_text} at {pit_date}, but no "
        f"materialized address and no text witness under ancestor "
        f"{ancestor_address}; timeline={violation.timeline_text[:80]!r}... vs "
        f"ancestor_ir={ancestor_preview!r}..."
    )


def _selection_detail(selection: VersionSelectionResult) -> SelectionDetail:
    """Extract ambiguity-preserving metadata from a selection result."""
    certificate = selection.certificate
    return {
        "selection_status": selection.selection_status,
        "required_dimensions": tuple(selection.required_dimensions),
        "candidate_count": certificate.candidate_count if certificate is not None else 0,
    }


def _selection_note(selection: VersionSelectionResult) -> str:
    detail = _selection_detail(selection)
    return (
        f"selection_status={detail['selection_status']}; "
        f"required_dimensions={detail['required_dimensions']!r}; "
        f"candidate_count={detail['candidate_count']}"
    )


def _selection_note_from_detail(detail: SelectionDetail) -> str:
    return (
        f"selection_status={detail['selection_status']}; "
        f"required_dimensions={detail['required_dimensions']!r}; "
        f"candidate_count={detail['candidate_count']}"
    )


def _active_versions_with_selection_notes(
    timelines: Timelines,
    pit_date: str,
    ) -> tuple[dict[LegalAddress, ProvisionVersion], dict[LegalAddress, SelectionDetail]]:
    """Collect active versions while preserving ambiguous-scope notes."""
    active_versions: dict[LegalAddress, ProvisionVersion] = {}
    selection_notes: dict[LegalAddress, SelectionDetail] = {}
    for address, tl in timelines.items():
        selection = select_active_version_ex(tl, pit_date)
        if selection.selection_status == "selected" and selection.version is not None:
            active_versions[address] = selection.version
        elif selection.is_ambiguous():
            selection_notes[address] = _selection_detail(selection)
    return active_versions, selection_notes


def check_all_timeline_invariants_typed(
    ir_node: IRNode | IRStatute,
    timelines: Timelines,
    pit_date: str,
    families: Sequence[TimelineInvariantFamily] | None = None,
) -> list[TimelineInvariantViolation]:
    """Typed version of check_all_timeline_invariants for C3 evidence wiring.

    Returns structured violations with section attribution instead of
    plain strings. Evidence layer consumes these for per-section
    PROVED_REPLAY_BUG promotion.
    """
    selected = tuple(families) if families is not None else _LEGACY_ALL_TIMELINE_INVARIANT_FAMILIES
    replay_mode: TimelineReplayConsistencyMode = (
        "full" if "replay_timeline" in selected else "robust"
    )
    typed_violations: list[TimelineInvariantViolation] = []

    if "temporal_overlap" not in selected and "temporary_overlay" not in selected and "expiry_chain" not in selected and "replay_timeline" not in selected and "replay_timeline_robust" not in selected:
        return []

    run_replay_checks = "replay_timeline" in selected or "replay_timeline_robust" in selected

    if "temporal_overlap" in selected:
        typed_violations.extend(_collect_permanent_overlap_violations(timelines))

    for address, tl in timelines.items():
        if "temporary_overlay" in selected:
            temporaries = [v for v in tl.versions if v.variant_kind == "temporary"]
            for v in temporaries:
                if not v.expires:
                    source_info = f" (source={v.source.statute_id})" if v.source else ""
                    typed_violations.append(
                        _typed_violation_from_address(
                            kind="temporary_missing_expiry",
                            address=address,
                            message=(
                                f"{address}: temporary version effective={v.effective!r} has no expires date{source_info}"
                            ),
                        )
                    )
                    continue

                if v.expires < v.effective:
                    source_info = f" (source={v.source.statute_id})" if v.source else ""
                    typed_violations.append(
                        _typed_violation_from_address(
                            kind="temporary_bad_interval",
                            address=address,
                            message=(
                                f"{address}: temporary version has expires="
                                f"{v.expires!r} < effective={v.effective!r}{source_info}"
                            ),
                        )
                    )

            sorted_temps = sorted(temporaries, key=lambda v: (v.effective, v.enacted))
            for a, b in pairwise(sorted_temps):
                if a.expires and b.effective < a.expires:
                    typed_violations.append(
                        _typed_violation_from_address(
                            kind="temporary_overlap",
                            address=address,
                            message=(
                                f"{address}: overlapping temporary versions — "
                                f"v1=[{a.effective}, {a.expires}) vs "
                                f"v2=[{b.effective}, {b.expires or '...'})"
                            ),
                        )
                    )

        if "expiry_chain" in selected:
            for v in tl.versions:
                if v.variant_kind != "temporary":
                    continue
                if v.source is None:
                    continue
                if not v.source.expiry_chain:
                    continue

                for i, override, previous in _expiry_chain_violations(source=v.source):
                    if previous == "empty":
                        typed_violations.append(
                            _typed_violation_from_address(
                                kind="expiry_chain_non_monotone",
                                address=address,
                                message=(
                                    f"{address}: expiry_chain[{i}] has empty new_expires "
                                    f"(source={override.source_statute_id})"
                                ),
                            )
                        )
                        continue
                    typed_violations.append(
                        _typed_violation_from_address(
                            kind="expiry_chain_non_monotone",
                            address=address,
                            message=(
                                f"{address}: expiry_chain[{i}] new_expires="
                                f"{override.new_expires!r} <= previous "
                                f"{previous!r} (not monotonically increasing)"
                            ),
                        )
                    )

    if run_replay_checks:
        ir_nodes = (
            _collect_statute_addressed_nodes(ir_node)
            if isinstance(ir_node, IRStatute)
            else _collect_addressed_nodes(ir_node)
        )
        active_versions, selection_notes = _active_versions_with_selection_notes(timelines, pit_date)

        for address in ir_nodes:
            if _active_version_for_address(address, active_versions) is not None or _is_facet_timeline_address(address):
                continue
            if len(address.path) <= 2:
                ancestor_witness = _ancestor_owned_insert_descendant_witness(
                    address=address,
                    materialized_node=ir_nodes[address],
                    active_versions=active_versions,
                )
                if ancestor_witness is not None:
                    ancestor_address, ancestor_version = ancestor_witness
                    typed_violations.append(
                        _typed_violation_from_address(
                            kind="ancestor_owned_insert_descendant",
                            address=address,
                            message=_ancestor_owned_insert_descendant_message(
                                address=address,
                                ancestor_address=ancestor_address,
                                ancestor_version=ancestor_version,
                                pit_date=pit_date,
                            ),
                            detail={
                                "ancestor_address": str(ancestor_address),
                                "source_statute": _source_statute_id(ancestor_version),
                                "ancestor_effective": ancestor_version.effective,
                                "ancestor_enacted": ancestor_version.enacted,
                                "ownership": "ancestor_owned_insert_payload",
                            },
                        )
                    )
                    continue
                note = _selection_detail_for_address(address, selection_notes)
                note_text = f" ({_selection_note_from_detail(note)})" if note else ""
                typed_violations.append(
                    _typed_violation_from_address(
                        kind="ir_without_timeline",
                        address=address,
                        message=(
                            f"IR_WITHOUT_TIMELINE: {address} present in IR "
                            f"but has no active timeline version at {pit_date}{note_text}"
                        ),
                        detail=note or {},
                    )
                )

        for address, version in active_versions.items():
            if version is None or version.content is None:
                continue
            if _is_facet_timeline_address(address):
                continue
            materialized_node = _materialized_node_for_address(ir_node, address, ir_nodes)
            if materialized_node is None:
                if _ancestor_repeal_masks_descendant(
                    address=address,
                    descendant_version=version,
                    active_versions=active_versions,
                ) or _lower_parent_snapshot_masks_descendant(
                    address=address,
                    descendant_version=version,
                    active_versions=active_versions,
                ) or _complete_parent_snapshot_masks_descendant(
                    address=address,
                    descendant_version=version,
                    active_versions=active_versions,
                ):
                    continue
                if len(address.path) <= 2:
                    typed_violations.append(
                        _typed_violation_from_address(
                            kind="timeline_without_ir",
                            address=address,
                            message=(
                                f"TIMELINE_WITHOUT_IR: {address} has active "
                                f"timeline version at {pit_date} but is missing from IR"
                            ),
                        )
                    )
                continue

            timeline_text = irnode_to_text(version.content).strip()
            ir_text = _normalized_ir_text(materialized_node)
            timeline_norm = " ".join(timeline_text.split())
            ir_norm = " ".join(ir_text.split())
            if (
                timeline_norm
                and ir_norm
                and timeline_norm != ir_norm
                and _is_section_address(address)
                and not _has_newer_active_descendant_overlay(
                    address,
                    version,
                    active_versions,
                )
            ):
                typed_violations.append(
                    _typed_violation_from_address(
                        kind="content_mismatch",
                        address=address,
                        message=(
                            f"CONTENT_MISMATCH: {address} timeline={timeline_norm[:80]!r}... vs ir={ir_norm[:80]!r}..."
                        ),
                    )
                )

        for violation in _same_source_descendant_shadow_violations(
            ir_nodes=ir_nodes,
            active_versions=active_versions,
            pit_date=pit_date,
        ):
            typed_violations.append(
                _typed_violation_from_address(
                    kind="same_source_descendant_shadow",
                    address=violation.address,
                    message=_same_source_descendant_shadow_message(
                        address=violation.address,
                        ancestor_address=violation.ancestor_address,
                        descendant_version=violation.descendant_version,
                        timeline_text=violation.timeline_text,
                        materialized_text=violation.materialized_text,
                        pit_date=pit_date,
                    ),
                    detail={
                        "ancestor_address": str(violation.ancestor_address),
                        "source_statute": _source_statute_id(violation.descendant_version),
                        "descendant_effective": violation.descendant_version.effective,
                        "descendant_enacted": violation.descendant_version.enacted,
                        "ancestor_effective": violation.ancestor_version.effective,
                        "ancestor_enacted": violation.ancestor_version.enacted,
                        "timeline_preview": violation.timeline_text[:120],
                        "materialized_preview": violation.materialized_text[:120],
                    },
                )
            )

        for violation in _active_descendant_materialization_violations(
            ir_node=ir_node,
            ir_nodes=ir_nodes,
            active_versions=active_versions,
        ):
            typed_violations.append(
                _typed_violation_from_address(
                    kind="active_descendant_not_materialized",
                    address=violation.address,
                    message=_active_descendant_materialization_message(
                        violation=violation,
                        pit_date=pit_date,
                    ),
                    detail={
                        "ancestor_address": (
                            str(violation.ancestor_address)
                            if violation.ancestor_address is not None
                            else ""
                        ),
                        "source_statute": _source_statute_id(violation.descendant_version),
                        "descendant_effective": violation.descendant_version.effective,
                        "descendant_enacted": violation.descendant_version.enacted,
                        "timeline_preview": violation.timeline_text[:120],
                        "ancestor_materialized_preview": violation.ancestor_materialized_text[:120],
                    },
                )
            )

    include_variants = replay_mode == "full" or "replay_timeline" in selected
    filtered: list[TimelineInvariantViolation] = []
    for violation in typed_violations:
        tiered = _with_timeline_tier(violation, mode=replay_mode)
        if include_variants or tiered.detail.get("tier") == "robust":
            filtered.append(tiered)
    return filtered


def timeline_invariant_violation_row(
    violation: TimelineInvariantViolation,
) -> dict[str, WireValue]:
    """Serialize a typed violation at the exact evidence/bench wire boundary.

    ``TimelineInvariantViolation.detail`` is an immutable phase-local mapping,
    but it may still contain tuple carriers or registered frozen mappings.  The
    row is a persisted/projection surface, so encode the complete mapping
    rather than relying on a ``repr`` or leaking Python container shape.
    """
    row: dict[str, JsonValue] = {
        "kind": violation.kind,
        "section_label": violation.section_label,
        "address_path": violation.address_path,
        "message": violation.message,
    }
    row.update(dict(violation.detail))
    encoded = to_wire_jsonable(row, path="timeline_invariant_violation_row")
    if type(encoded) is not dict:
        raise TypeError("timeline_invariant_violation_row must encode to a mapping")
    return encoded


def collect_apply_phase_shadow_paths(
    findings: Sequence[Mapping[str, JsonValue] | Finding],
) -> frozenset[str]:
    """Collect descendant paths already witnessed by apply-phase transition detectors."""
    paths: set[str] = set()
    for finding in findings:
        if isinstance(finding, Mapping):
            mapping_finding = require_string_key_mapping(
                finding,
                owner="TimelineInvariant",
                field_name="finding",
                rule_id="timeline_invariant.finding_mapping",
            )
            kind = str(mapping_finding.get("kind") or "")
            detail = mapping_finding.get("detail") or {}
        elif isinstance(finding, Finding):
            kind = finding.kind
            detail = finding.detail
        else:
            continue
        if kind != "REPLAY.TRANSITION_DETECTOR":
            continue
        if not isinstance(detail, Mapping):
            continue
        if str(detail.get("detector") or "") != "same_source_descendant_snapshot_shadow":
            continue
        path = str(detail.get("path") or "").strip()
        if path:
            paths.add(path)
    return frozenset(paths)


def is_promotable_timeline_invariant_row(
    row: Mapping[str, JsonValue],
    *,
    apply_phase_shadow_paths: frozenset[str] | None = None,
) -> bool:
    """Return True when a violation row may promote to PROVED_REPLAY_BUG."""
    tier = str(row.get("tier") or "").strip()
    if tier and tier != "robust":
        return False
    kind = str(row.get("kind") or "").strip()
    if kind not in _EVIDENCE_PROMOTABLE_TIMELINE_KINDS:
        return False
    if (
        kind == "same_source_descendant_shadow"
        and apply_phase_shadow_paths
        and str(row.get("address_path") or "").strip() in apply_phase_shadow_paths
    ):
        return False
    if tier:
        return True
    return kind in _EVIDENCE_PROMOTABLE_TIMELINE_KINDS


def filter_promotable_timeline_invariant_rows(
    rows: Sequence[Mapping[str, JsonValue]],
    *,
    apply_phase_shadow_paths: frozenset[str] | None = None,
) -> list[dict[str, JsonValue]]:
    """Keep only robust-tier timeline violations for evidence promotion."""
    return [
        dict(row)
        for row in rows
        if is_promotable_timeline_invariant_row(
            row,
            apply_phase_shadow_paths=apply_phase_shadow_paths,
        )
    ]
