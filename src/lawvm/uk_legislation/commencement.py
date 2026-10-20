"""Commencement-aware matching helpers for UK replay."""
import re
from functools import lru_cache
from typing import TYPE_CHECKING, Any
from collections.abc import Sequence

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.target_resolution import (
    SCOPE_CONFIDENCE_FALLBACK,
    TARGET_FALLBACK_RESOLVED,
    TargetResolutionCandidate,
    TargetResolutionCoverage,
)
from lawvm.core.temporal_resolution import (
    TEMPORAL_RECOVERY_FAMILY,
    TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
    TemporalResolutionEvidence,
)
from lawvm.uk_legislation.addressing import _uk_kind_value
from lawvm.uk_legislation.canonicalize import (
    uk_is_schedule_address,
    uk_is_transparent_wrapper_kind,
    uk_should_bubble_structural_commencement,
)
from lawvm.uk_legislation.effects import _COMMENCEMENT_EFFECT_TYPES
from lawvm.uk_legislation.target_parser import (
    _parse_affected_target,
    _split_metadata_provisions,
)

if TYPE_CHECKING:
    from lawvm.uk_legislation.effects import UKEffectRecord

_UK_COMMENCEMENT_UNDATED_EFFECTS_RULE_ID = (
    "uk_commencement_undated_effects_block_self_commencement"
)
_UK_COMMENCEMENT_UNNUMBERED_SINGLE_SCHEDULE_RULE_ID = (
    "uk_commencement_unnumbered_single_schedule_target_resolved"
)


def _uk_commencement_diagnostic(
    *,
    rule_id: str,
    family: str,
    reason: str,
    **detail: Any,
) -> dict[str, Any]:
    return diagnostic_detail(
        rule_id=rule_id,
        family=family,
        phase="commencement_filter",
        reason=reason,
        blocking=False,
        detail=detail,
    )


def _uk_commencement_undated_effects_temporal_resolution_evidence() -> TemporalResolutionEvidence:
    """Build undated commencement-row temporal evidence as the typed carrier.

    Projection to diagnostic detail is the caller's job at the nest.
    """

    return TemporalResolutionEvidence(
        rule_id=_UK_COMMENCEMENT_UNDATED_EFFECTS_RULE_ID,
        phase="commencement_filter",
        reason="missing_replay_applicable_effective_date",
        temporal_evidence_status=TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
        family=TEMPORAL_RECOVERY_FAMILY,
        blocking=False,
    )


def _uk_commencement_unnumbered_schedule_target_resolution_coverage(
    *,
    source_ref: str,
    selected_schedule_target: str,
) -> TargetResolutionCoverage:
    """Build unnumbered-schedule recovery coverage as the typed carrier.

    Projection to diagnostic detail is the caller's job at the nest.
    """

    return TargetResolutionCoverage(
        rule_id=_UK_COMMENCEMENT_UNNUMBERED_SINGLE_SCHEDULE_RULE_ID,
        phase="commencement_filter",
        reason="unnumbered_schedule_unique_live_root",
        resolution_status=TARGET_FALLBACK_RESOLVED,
        source_target=source_ref or "schedule:",
        candidate_count=1,
        candidates=(
            TargetResolutionCandidate(
                target=selected_schedule_target,
                reason="unique_schedule_root",
            ),
        ),
        selected_target=selected_schedule_target,
        scope_confidence=SCOPE_CONFIDENCE_FALLBACK,
        blocking=False,
    )


# Kind aliases used in LegalAddress paths that map to IR node kinds.
_ADDR_KIND_ALIASES: dict[str, set[str]] = {
    "section": {"section", "article", "rule", "regulation", "p1group"},
    "schedule": {"schedule"},
    "paragraph": {"paragraph", "p1", "p2", "p3", "subparagraph"},
    "subsection": {"subsection", "paragraph"},
    "part": {"part"},
    "chapter": {"chapter"},
}


@lru_cache(maxsize=4096)
def _normalize_commencement_match_label(kind: str, label: str) -> str:
    """Normalize UK source labels for commencement address matching only."""
    text = str(label or "").strip().replace("\u00a0", " ").lower()
    text = re.sub(r"\s+", " ", text).strip()
    text = text.strip("()")
    if kind == "schedule":
        text = re.sub(r"^schedule\s+", "", text)
    elif kind == "part":
        text = re.sub(r"^part\s+", "", text)
    elif kind == "chapter":
        text = re.sub(r"^chapter\s+", "", text)
    elif kind in {"section", "article", "rule", "regulation", "p1group"}:
        text = re.sub(r"^(?:section|article|rule|regulation|s\.)\s*", "", text)
    elif kind in {"paragraph", "p1", "p2", "p3", "subparagraph"}:
        text = re.sub(r"^(?:paragraph|para\.)\s*", "", text)
    text = text.strip("() ")
    return text.lstrip("0") or text


def _uk_commencement_container_descends_without_consuming(kind: str) -> bool:
    return kind in {"part", "chapter", "wrapper", "hcontainer"} or uk_is_transparent_wrapper_kind(kind)


@lru_cache(maxsize=32)
def _non_transparent_commencement_kinds(addr_kind: str) -> frozenset[str]:
    accepted_ir_kinds = _ADDR_KIND_ALIASES.get(addr_kind, {addr_kind})
    return frozenset(
        kind
        for kind in accepted_ir_kinds
        if kind not in {"part", "chapter", "wrapper", "hcontainer"} and not uk_is_transparent_wrapper_kind(kind)
    )


class _CommencementRootAddressIndex:
    """Index first-component commencement matches under transparent containers."""

    __slots__ = ("_matches",)

    def __init__(self, nodes: Sequence[IRNode]) -> None:
        matches: dict[tuple[str, str, str], list[IRNode]] = {}
        self._matches = matches
        self._index_nodes(nodes)

    def _index_nodes(self, nodes: Sequence[IRNode]) -> None:
        for node in nodes:
            node_kind = _uk_kind_value(node.kind)
            for addr_kind in _ADDR_KIND_ALIASES:
                if node_kind not in _non_transparent_commencement_kinds(addr_kind):
                    continue
                label = _normalize_commencement_match_label(node_kind, node.label or "")
                matches = self._matches.setdefault((addr_kind, node_kind, label), [])
                matches.append(node)
            if node_kind not in _ADDR_KIND_ALIASES and node_kind in _non_transparent_commencement_kinds(node_kind):
                label = _normalize_commencement_match_label(node_kind, node.label or "")
                matches = self._matches.setdefault((node_kind, node_kind, label), [])
                matches.append(node)
            if _uk_commencement_container_descends_without_consuming(node_kind):
                self._index_nodes(node.children)

    def root_matches(self, path: TreePath) -> tuple[IRNode, ...]:
        if not path:
            return ()
        addr_kind, addr_label = path[0]
        matches: list[IRNode] = []
        for node_kind in _non_transparent_commencement_kinds(addr_kind):
            label = _normalize_commencement_match_label(node_kind, addr_label)
            matches.extend(self._matches.get((addr_kind, node_kind, label), ()))
        return tuple(matches)


def _collect_all_eids(node: IRNode) -> set[str]:
    """Recursively collect all eId/id attrs from a node and its descendants."""
    result: set[str] = set()
    eid = node.attrs.get("eId") or node.attrs.get("id")
    if eid:
        result.add(eid)
    for child in node.children:
        result.update(_collect_all_eids(child))
    return result


def _nodes_matching_address(
    nodes: Sequence[IRNode],
    path: TreePath,
    depth: int = 0,
    *,
    observations_out: list[dict[str, Any]] | None = None,
    effect: "UKEffectRecord | None" = None,
    source_ref: str = "",
) -> list[IRNode]:
    """Walk an IR node list and return nodes that match the LegalAddress path.

    The path is a sequence of (kind, label) pairs from LegalAddress.path.
    Matching is hierarchical: each step drills into children of matched nodes.
    An empty path means "match all nodes at this level."

    Transparent kinds (part, chapter, crossheading, p1group, etc.) are
    descended into without consuming a path component, so "s. 1" matches
    a section nested arbitrarily deep under structural containers.
    """
    if depth >= len(path):
        # Consumed the whole path: return all nodes at this level.
        return list(nodes)

    addr_kind, addr_label = path[depth]
    # Remove transparent kinds from accepted set: a p1group with label=None
    # should never match an addr_label like '1'.
    non_transparent_accepted = _non_transparent_commencement_kinds(addr_kind)
    unique_unnumbered_schedule: IRNode | None = None
    if addr_kind == "schedule" and not str(addr_label or "").strip():
        schedule_candidates = [
            node
            for node in nodes
            if _uk_kind_value(node.kind) in non_transparent_accepted
        ]
        if len(schedule_candidates) == 1:
            unique_unnumbered_schedule = schedule_candidates[0]
            if observations_out is not None:
                selected_schedule_target = f"schedule:{unique_unnumbered_schedule.label or ''}"
                typed_target_resolution = (
                    _uk_commencement_unnumbered_schedule_target_resolution_coverage(
                        source_ref=source_ref,
                        selected_schedule_target=selected_schedule_target,
                    )
                )
                observations_out.append(
                    _uk_commencement_diagnostic(
                        rule_id=_UK_COMMENCEMENT_UNNUMBERED_SINGLE_SCHEDULE_RULE_ID,
                        family="target_resolution_recovery",
                        reason=(
                            "UK commencement metadata named an unnumbered schedule target; "
                            "the enacted source has exactly one schedule root."
                        ),
                        effect_id=effect.effect_id if effect is not None else "",
                        affecting_act_id=effect.affecting_act_id if effect is not None else "",
                        affected_provisions=effect.affected_provisions if effect is not None else source_ref,
                        affecting_provisions=effect.affecting_provisions if effect is not None else "",
                        effect_type=effect.effect_type if effect is not None else "",
                        source_ref=source_ref,
                        target_resolution=typed_target_resolution.to_diagnostic_detail(),
                    )
                )

    matched: list[IRNode] = []
    for node in nodes:
        node_kind = _uk_kind_value(node.kind)

        if node_kind not in non_transparent_accepted:
            # Commencement addresses often name sections beneath parts,
            # chapters, and crossheadings. Those containers are structural
            # context, not a reason to drop the named section.
            if _uk_commencement_container_descends_without_consuming(node_kind):
                matched.extend(
                    _nodes_matching_address(
                        node.children,
                        path,
                        depth,
                        observations_out=observations_out,
                        effect=effect,
                        source_ref=source_ref,
                    )
                )
            continue

        node_label = _normalize_commencement_match_label(node_kind, node.label or "")
        addr_lbl_norm = _normalize_commencement_match_label(node_kind, addr_label)

        node_matches = (
            node is unique_unnumbered_schedule
            if unique_unnumbered_schedule is not None
            else node_label == addr_lbl_norm
        )
        if not node_matches:
            if _uk_commencement_container_descends_without_consuming(node_kind):
                matched.extend(
                    _nodes_matching_address(
                        node.children,
                        path,
                        depth,
                        observations_out=observations_out,
                        effect=effect,
                        source_ref=source_ref,
                    )
                )
            continue

        # This node matches this path component: descend for the rest.
        if depth + 1 >= len(path):
            matched.append(node)
        else:
            sub = _nodes_matching_address(
                node.children,
                path,
                depth + 1,
                observations_out=observations_out,
                effect=effect,
                source_ref=source_ref,
            )
            if sub:
                matched.extend(sub)
            else:
                # Path extends beyond what this node has: still include the
                # parent node (commencing s. 1(2) when only s. 1 exists is fine).
                matched.append(node)

    return matched


def commencement_eid_set(
    effects: list["UKEffectRecord"],
    statute_ir: IRStatute,
    *,
    applicability_mode: str = "effective_date_plus_feed_applied",
    observations_out: list[dict[str, Any]] | None = None,
) -> set[str]:
    """Return the set of EIDs that have been brought into force.

    Parses "coming into force" effects, maps their provision references to
    nodes in *statute_ir*, and returns the union of EIDs for those nodes,
    their descendants, AND any structural ancestor nodes (part, chapter,
    crossheading) that contain at least one commenced provision.

    An EID is "commenced" when at least one replay-applicable commencement-like
    effect with a non-empty effective date covers the provision (or any
    ancestor).

    If no commencement effects are found at all, returns the full set of EIDs
    from the statute (treat all provisions as in force: self-commencement).
    If commencement-like rows exist but none has a replay-applicable date,
    returns an empty set and emits an observation instead of guessing.
    """
    commencement_like_effects = [
        e
        for e in effects
        if e.effect_type.lower() in _COMMENCEMENT_EFFECT_TYPES
    ]
    comm_effects = [
        e
        for e in commencement_like_effects
        if e.effective_date  # must have a real date
        and e.is_applicable_for_replay(applicability_mode=applicability_mode)
    ]

    all_ir_nodes: list[IRNode] = list(statute_ir.body.children)
    for sched in statute_ir.supplements:
        all_ir_nodes.append(sched)

    if not comm_effects:
        if commencement_like_effects:
            if observations_out is not None:
                observations_out.append(
                    _uk_commencement_diagnostic(
                        rule_id=_UK_COMMENCEMENT_UNDATED_EFFECTS_RULE_ID,
                        family="temporal_recovery",
                        reason=(
                            "UK source has commencement-style effect rows, but none "
                            "has a replay-applicable effective date; LawVM will not "
                            "silently treat the whole instrument as commenced."
                        ),
                        effect_count=len(commencement_like_effects),
                        effect_types=sorted(
                            {
                                (effect.effect_type or "").strip()
                                for effect in commencement_like_effects
                                if (effect.effect_type or "").strip()
                            }
                        ),
                        temporal_resolution=_uk_commencement_undated_effects_temporal_resolution_evidence().to_diagnostic_detail(),
                    )
                )
            return set()
        # No commencement orders found: treat all provisions as in force.
        all_eids: set[str] = set()
        for node in all_ir_nodes:
            all_eids.update(_collect_all_eids(node))
        return all_eids

    # Collect directly commenced EIDs: section/schedule/paragraph nodes and descendants.
    commenced: set[str] = set()
    match_cache: dict[TreePath, tuple[IRNode, ...]] = {}
    root_address_index = _CommencementRootAddressIndex(all_ir_nodes)

    for effect in comm_effects:
        prov_str = effect.affected_provisions.strip()
        if not prov_str:
            continue

        prov_parts = _split_metadata_provisions(prov_str)
        for part in prov_parts:
            part = part.strip()
            if not part:
                continue

            addr = _parse_affected_target(part)

            if str(addr.special or "") == "whole_act":
                for node in all_ir_nodes:
                    commenced.update(_collect_all_eids(node))
                return commenced

            if not addr.path:
                continue

            # An unlabeled schedule root (``@supplements ("schedule", "")``) is
            # non-cacheable: its match set depends on live schedule state, not the
            # path alone. Detect the schedule compartment via the typed ``root``
            # selector (§5.3 / §7 delta #6) with the legacy first-path-element
            # sniff retained as a byte-safe fallback.
            cacheable_match = not (
                uk_is_schedule_address(addr) and not str(addr.path[0][1] or "").strip()
            )
            if cacheable_match and addr.path in match_cache:
                matching = match_cache[addr.path]
            else:
                root_matching = root_address_index.root_matches(addr.path)
                if root_matching and len(addr.path) == 1:
                    matching = root_matching
                elif root_matching:
                    collected: list[IRNode] = []
                    for node in root_matching:
                        sub = _nodes_matching_address(
                            node.children,
                            addr.path,
                            1,
                            observations_out=observations_out,
                            effect=effect,
                            source_ref=part,
                        )
                        if sub:
                            collected.extend(sub)
                        else:
                            collected.append(node)
                    matching = tuple(collected)
                else:
                    matching = tuple(
                        _nodes_matching_address(
                            all_ir_nodes,
                            addr.path,
                            observations_out=observations_out,
                            effect=effect,
                            source_ref=part,
                        )
                    )
                if cacheable_match:
                    match_cache[addr.path] = matching
            for node in matching:
                commenced.update(_collect_all_eids(node))

    # Bubble-up pass: add structural ancestors whose subtrees contain at least
    # one commenced EID. These structural EIDs appear in the oracle but are
    # never named in commencement orders.
    def _add_structural_ancestors(nodes: Sequence[IRNode]) -> bool:
        """Return True if any descendant is commenced. Side-effect: adds structural EIDs."""
        any_child_commenced = False
        for node in nodes:
            eid = node.attrs.get("eId") or node.attrs.get("id")
            if eid and eid in commenced:
                any_child_commenced = True
                continue
            sub_commenced = _add_structural_ancestors(node.children)
            if sub_commenced:
                any_child_commenced = True
                if uk_should_bubble_structural_commencement(node) and eid:
                    commenced.add(eid)
        return any_child_commenced

    _add_structural_ancestors(all_ir_nodes)

    return commenced
