"""Typed, projection-only statute-family and cross-major comparison helpers.

An amendment stream and a successor/re-enactment chain are different legal
relations.  This module models the latter only when a caller supplies an
explicit, witnessed edge.  It deliberately does not infer a family from
matching titles, amendment-parent indexes, dates, or equal labels.

The comparison helpers are likewise conservative.  An exact address plus an
equal structural/content hash is an ``unchanged`` observation.  A matching
hash at a different address is only a ``same_content_candidate``: it is useful
for finding likely renumbering, but it is not an identity or migration claim.
Ambiguous and unmatched rows remain in the projection so a viewer cannot turn
missing evidence into an apparently continuous statute.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum
from typing import Iterable


class FamilyValidationError(ValueError):
    """An explicit family descriptor is structurally unsafe to project."""


class FamilyMatchStatus(StrEnum):
    """Closed status vocabulary for one cross-major node comparison."""

    UNCHANGED = "unchanged"
    UNCHANGED_TEXT = "unchanged_text"
    CHANGED = "changed"
    SAME_CONTENT_CANDIDATE = "same_content_candidate"
    SAME_TEXT_CANDIDATE = "same_text_candidate"
    AMBIGUOUS_CONTENT = "ambiguous_content"
    AMBIGUOUS_TEXT = "ambiguous_text"
    UNMATCHED_PREDECESSOR = "unmatched_predecessor"
    UNMATCHED_SUCCESSOR = "unmatched_successor"


@dataclass(frozen=True, slots=True)
class StatuteFamilySegment:
    """One independently certified statute work in a family projection."""

    work_id: str
    title: str
    jurisdiction: str
    artifact: str
    effective_from: dt.date | None = None

    def __post_init__(self) -> None:
        for field_name in ("work_id", "jurisdiction", "artifact"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise FamilyValidationError(f"segment {field_name} must be non-empty")
        if not isinstance(self.title, str) or not self.title.strip():
            raise FamilyValidationError("segment title must be non-empty")
        if self.effective_from is not None and not isinstance(self.effective_from, dt.date):
            raise FamilyValidationError("segment effective_from must be a date or None")


@dataclass(frozen=True, slots=True)
class StatuteFamilyEdge:
    """A witnessed successor edge; this is not an amendment-parent edge."""

    predecessor_work_id: str
    successor_work_id: str
    effective_from: dt.date
    witness_id: str
    witness_text: str
    rule_id: str

    def __post_init__(self) -> None:
        for field_name in (
            "predecessor_work_id",
            "successor_work_id",
            "witness_id",
            "witness_text",
            "rule_id",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise FamilyValidationError(f"edge {field_name} must be non-empty")
        if self.predecessor_work_id == self.successor_work_id:
            raise FamilyValidationError("a family edge cannot point a work to itself")
        if not isinstance(self.effective_from, dt.date):
            raise FamilyValidationError("edge effective_from must be a date")


@dataclass(frozen=True, slots=True)
class StatuteFamily:
    """An explicit chain of independent certified segments."""

    family_id: str
    segments: tuple[StatuteFamilySegment, ...]
    edges: tuple[StatuteFamilyEdge, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.family_id, str) or not self.family_id.strip():
            raise FamilyValidationError("family_id must be non-empty")
        if not self.segments:
            raise FamilyValidationError("a statute family needs at least one segment")
        if len(self.segments) > 1 and not self.edges:
            raise FamilyValidationError("multiple family segments require explicit successor edges")
        by_id: dict[str, StatuteFamilySegment] = {}
        for segment in self.segments:
            if segment.work_id in by_id:
                raise FamilyValidationError(f"duplicate family segment {segment.work_id!r}")
            by_id[segment.work_id] = segment
        seen_pairs: set[tuple[str, str]] = set()
        for edge in self.edges:
            pair = (edge.predecessor_work_id, edge.successor_work_id)
            if pair in seen_pairs:
                raise FamilyValidationError(f"duplicate family edge {pair!r}")
            seen_pairs.add(pair)
            if edge.predecessor_work_id not in by_id or edge.successor_work_id not in by_id:
                raise FamilyValidationError(
                    "family edge must reference explicit segments: "
                    f"{edge.predecessor_work_id!r} -> {edge.successor_work_id!r}"
                )
        # A family is a chain for the viewer, not a general graph.  Branches and
        # cycles are retained as a validation error rather than flattened by
        # iteration order.
        outgoing: dict[str, list[str]] = defaultdict(list)
        edge_by_predecessor: dict[str, StatuteFamilyEdge] = {}
        incoming: dict[str, list[str]] = defaultdict(list)
        for edge in self.edges:
            outgoing[edge.predecessor_work_id].append(edge.successor_work_id)
            edge_by_predecessor[edge.predecessor_work_id] = edge
            incoming[edge.successor_work_id].append(edge.predecessor_work_id)
        if any(len(values) > 1 for values in outgoing.values()):
            raise FamilyValidationError("family chain branches at a predecessor")
        if any(len(values) > 1 for values in incoming.values()):
            raise FamilyValidationError("family chain merges at a successor")
        if self.edges:
            starts = [segment.work_id for segment in self.segments if not incoming.get(segment.work_id)]
            if len(starts) != 1:
                raise FamilyValidationError("family chain must have exactly one start segment")
            visited: set[str] = set()
            current = starts[0]
            previous_effective_from: dt.date | None = None
            while current not in visited:
                visited.add(current)
                successors = outgoing.get(current, ())
                if not successors:
                    break
                edge = edge_by_predecessor[current]
                if (
                    previous_effective_from is not None
                    and edge.effective_from <= previous_effective_from
                ):
                    raise FamilyValidationError(
                        "family successor dates must be strictly increasing"
                    )
                previous_effective_from = edge.effective_from
                current = successors[0]
            if len(visited) != len(self.segments):
                raise FamilyValidationError("family segments are not one unbroken chain")

    @property
    def ordered_segments(self) -> tuple[StatuteFamilySegment, ...]:
        """Return the explicit chain order, never lexical/id order."""
        if not self.edges:
            return self.segments
        outgoing = {edge.predecessor_work_id: edge.successor_work_id for edge in self.edges}
        incoming = {edge.successor_work_id for edge in self.edges}
        current = next(segment.work_id for segment in self.segments if segment.work_id not in incoming)
        by_id = {segment.work_id: segment for segment in self.segments}
        ordered: list[StatuteFamilySegment] = []
        while current in by_id:
            ordered.append(by_id[current])
            if current not in outgoing:
                break
            current = outgoing[current]
        return tuple(ordered)


@dataclass(frozen=True, slots=True)
class NodeSnapshot:
    """A node snapshot used by the cross-major comparison projection."""

    address: str
    content_hash: str
    text_hash: str | None = None
    text: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.address, str) or not self.address.strip():
            raise FamilyValidationError("node address must be non-empty")
        if not isinstance(self.content_hash, str) or not self.content_hash.strip():
            raise FamilyValidationError("node content_hash must be non-empty")
        if self.text_hash is not None and (
            not isinstance(self.text_hash, str) or not self.text_hash.strip()
        ):
            raise FamilyValidationError("node text_hash must be non-empty when supplied")
        if self.text is not None and not isinstance(self.text, str):
            raise FamilyValidationError("node text must be a string or None")


@dataclass(frozen=True, slots=True)
class FamilyMatch:
    """One evidence-bearing comparison row between two segment baselines."""

    predecessor_address: str | None
    successor_address: str | None
    status: FamilyMatchStatus
    rule_id: str
    evidence: str
    candidate_addresses: tuple[str, ...] = ()
    predecessor_content_hash: str | None = None
    successor_content_hash: str | None = None
    predecessor_text_hash: str | None = None
    successor_text_hash: str | None = None
    predecessor_text: str | None = None
    successor_text: str | None = None


EXACT_HASH_RULE_ID = "core.statute_family.exact_address_content_hash_v1"
EXACT_TEXT_RULE_ID = "core.statute_family.exact_address_text_hash_v1"
EXACT_CHANGED_RULE_ID = "core.statute_family.exact_address_changed_v1"
CONTENT_CANDIDATE_RULE_ID = "core.statute_family.unique_content_hash_candidate_v1"
TEXT_CANDIDATE_RULE_ID = "core.statute_family.unique_text_hash_candidate_v1"
AMBIGUOUS_CONTENT_RULE_ID = "core.statute_family.ambiguous_content_hash_v1"
AMBIGUOUS_TEXT_RULE_ID = "core.statute_family.ambiguous_text_hash_v1"
UNMATCHED_RULE_ID = "core.statute_family.unmatched_address_v1"


def text_hash(text: str) -> str:
    """Hash normalized display text for an unchanged-text observation."""
    normalized = " ".join(text.split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def compare_segment_nodes(
    predecessor: Iterable[NodeSnapshot], successor: Iterable[NodeSnapshot]
) -> tuple[FamilyMatch, ...]:
    """Compare two baselines without asserting identity across addresses.

    Exact addresses are compared first.  Only unique hashes are used for
    cross-address candidates; duplicates become explicit ambiguity rows.  The
    output is sorted by the predecessor address, then successor address, so it
    is deterministic and suitable for a committed projection artifact.
    """
    pred_by_addr = _index_nodes(predecessor, "predecessor")
    succ_by_addr = _index_nodes(successor, "successor")
    matches: list[FamilyMatch] = []
    unmatched_pred: list[NodeSnapshot] = []
    unmatched_succ: list[NodeSnapshot] = []

    for address in sorted(set(pred_by_addr) | set(succ_by_addr)):
        left = pred_by_addr.get(address)
        right = succ_by_addr.get(address)
        if left is None:
            if right is None:
                raise FamilyValidationError(f"missing successor node for indexed address {address!r}")
            unmatched_succ.append(right)
            continue
        if right is None:
            unmatched_pred.append(left)
            continue
        if left.content_hash == right.content_hash:
            matches.append(
                FamilyMatch(
                    address,
                    address,
                    FamilyMatchStatus.UNCHANGED,
                    EXACT_HASH_RULE_ID,
                    "exact address and equal structural content hash",
                    predecessor_content_hash=left.content_hash,
                    successor_content_hash=right.content_hash,
                    predecessor_text_hash=left.text_hash,
                    successor_text_hash=right.text_hash,
                    predecessor_text=left.text,
                    successor_text=right.text,
                )
            )
        elif left.text_hash and right.text_hash and left.text_hash == right.text_hash:
            matches.append(
                FamilyMatch(
                    address,
                    address,
                    FamilyMatchStatus.UNCHANGED_TEXT,
                    EXACT_TEXT_RULE_ID,
                    "exact address and equal normalized text hash; structure/metadata differs",
                    predecessor_content_hash=left.content_hash,
                    successor_content_hash=right.content_hash,
                    predecessor_text_hash=left.text_hash,
                    successor_text_hash=right.text_hash,
                    predecessor_text=left.text,
                    successor_text=right.text,
                )
            )
        else:
            matches.append(
                FamilyMatch(
                    address,
                    address,
                    FamilyMatchStatus.CHANGED,
                    EXACT_CHANGED_RULE_ID,
                    "exact address exists in both segments but content differs",
                    predecessor_content_hash=left.content_hash,
                    successor_content_hash=right.content_hash,
                    predecessor_text_hash=left.text_hash,
                    successor_text_hash=right.text_hash,
                    predecessor_text=left.text,
                    successor_text=right.text,
                )
            )

    content_candidates: dict[str, list[NodeSnapshot]] = defaultdict(list)
    predecessor_content_candidates: dict[str, list[NodeSnapshot]] = defaultdict(list)
    text_candidates: dict[str, list[NodeSnapshot]] = defaultdict(list)
    predecessor_text_candidates: dict[str, list[NodeSnapshot]] = defaultdict(list)
    for node in unmatched_pred:
        predecessor_content_candidates[node.content_hash].append(node)
        if node.text_hash:
            predecessor_text_candidates[node.text_hash].append(node)
    for node in unmatched_succ:
        content_candidates[node.content_hash].append(node)
        if node.text_hash:
            text_candidates[node.text_hash].append(node)

    consumed_successors: set[str] = set()
    content_ambiguity_successors: set[str] = set()
    text_ambiguity_successors: set[str] = set()
    for left in unmatched_pred:
        candidates = [
            node
            for node in content_candidates.get(left.content_hash, [])
            if node.address not in consumed_successors
        ]
        predecessor_count = len(predecessor_content_candidates[left.content_hash])
        if len(candidates) == 1 and predecessor_count == 1:
            right = candidates[0]
            consumed_successors.add(right.address)
            matches.append(
                FamilyMatch(
                    left.address,
                    right.address,
                    FamilyMatchStatus.SAME_CONTENT_CANDIDATE,
                    CONTENT_CANDIDATE_RULE_ID,
                    "unique equal structural content hash at a different address; migration not asserted",
                    (right.address,),
                    left.content_hash,
                    right.content_hash,
                    left.text_hash,
                    right.text_hash,
                    left.text,
                    right.text,
                )
            )
            continue
        if candidates and (len(candidates) > 1 or predecessor_count > 1):
            content_ambiguity_successors.update(node.address for node in candidates)
            ambiguity_side = (
                "predecessor and successor baselines"
                if predecessor_count > 1 and len(candidates) > 1
                else "predecessor baseline"
                if predecessor_count > 1
                else "successor baseline"
            )
            matches.append(
                FamilyMatch(
                    left.address,
                    None,
                    FamilyMatchStatus.AMBIGUOUS_CONTENT,
                    AMBIGUOUS_CONTENT_RULE_ID,
                    f"equal structural content hash is not unique in the {ambiguity_side}",
                    tuple(sorted(node.address for node in candidates)),
                    left.content_hash,
                    None,
                    left.text_hash,
                    None,
                    left.text,
                    None,
                )
            )
            continue
        text_matches = text_candidates.get(left.text_hash or "", []) if left.text_hash else []
        text_matches = [
            node
            for node in text_matches
            if node.address not in consumed_successors
            and node.address not in content_ambiguity_successors
        ]
        predecessor_text_count = len(predecessor_text_candidates.get(left.text_hash or "", [])) if left.text_hash else 0
        if len(text_matches) == 1 and predecessor_text_count == 1:
            right = text_matches[0]
            consumed_successors.add(right.address)
            matches.append(
                FamilyMatch(
                    left.address,
                    right.address,
                    FamilyMatchStatus.SAME_TEXT_CANDIDATE,
                    TEXT_CANDIDATE_RULE_ID,
                    "unique equal normalized text hash at a different address; migration not asserted",
                    (right.address,),
                    left.content_hash,
                    right.content_hash,
                    left.text_hash,
                    right.text_hash,
                    left.text,
                    right.text,
                )
            )
        elif text_matches and (len(text_matches) > 1 or predecessor_text_count > 1):
            text_ambiguity_successors.update(node.address for node in text_matches)
            ambiguity_side = (
                "predecessor and successor baselines"
                if predecessor_text_count > 1 and len(text_matches) > 1
                else "predecessor baseline"
                if predecessor_text_count > 1
                else "successor baseline"
            )
            matches.append(
                FamilyMatch(
                    left.address,
                    None,
                    FamilyMatchStatus.AMBIGUOUS_TEXT,
                    AMBIGUOUS_TEXT_RULE_ID,
                    f"equal normalized text hash is not unique in the {ambiguity_side}",
                    tuple(sorted(node.address for node in text_matches)),
                    left.content_hash,
                    None,
                    left.text_hash,
                    None,
                    left.text,
                    None,
                )
            )
        else:
            matches.append(
                FamilyMatch(
                    left.address,
                    None,
                    FamilyMatchStatus.UNMATCHED_PREDECESSOR,
                    UNMATCHED_RULE_ID,
                    "no unique content/text match in successor baseline",
                    predecessor_content_hash=left.content_hash,
                    predecessor_text_hash=left.text_hash,
                    predecessor_text=left.text,
                )
            )

    for right in unmatched_succ:
        if (
            right.address in consumed_successors
            or right.address in content_ambiguity_successors
            or right.address in text_ambiguity_successors
        ):
            continue
        matches.append(
            FamilyMatch(
                None,
                right.address,
                FamilyMatchStatus.UNMATCHED_SUCCESSOR,
                UNMATCHED_RULE_ID,
                "no predecessor address or unique content/text match",
                successor_content_hash=right.content_hash,
                successor_text_hash=right.text_hash,
                successor_text=right.text,
            )
        )

    return tuple(
        sorted(
            matches,
            key=lambda row: (row.predecessor_address or "~", row.successor_address or "~", row.status.value),
        )
    )


def _index_nodes(nodes: Iterable[NodeSnapshot], side: str) -> dict[str, NodeSnapshot]:
    indexed: dict[str, NodeSnapshot] = {}
    for node in nodes:
        if node.address in indexed:
            raise FamilyValidationError(f"duplicate {side} node address {node.address!r}")
        indexed[node.address] = node
    return indexed


__all__ = [
    "AMBIGUOUS_CONTENT_RULE_ID",
    "AMBIGUOUS_TEXT_RULE_ID",
    "CONTENT_CANDIDATE_RULE_ID",
    "EXACT_CHANGED_RULE_ID",
    "EXACT_HASH_RULE_ID",
    "EXACT_TEXT_RULE_ID",
    "FamilyMatch",
    "FamilyMatchStatus",
    "FamilyValidationError",
    "NodeSnapshot",
    "StatuteFamily",
    "StatuteFamilyEdge",
    "StatuteFamilySegment",
    "TEXT_CANDIDATE_RULE_ID",
    "UNMATCHED_RULE_ID",
    "compare_segment_nodes",
    "text_hash",
]
