"""Typed, projection-only statute-family and cross-work comparison helpers.

An amendment stream and a successor/re-enactment chain are different legal
relations.  This module models the latter only when a caller supplies an
explicit, witnessed edge.  It deliberately does not infer a family from
matching titles, amendment-parent indexes, dates, or equal labels.

The comparison helpers are likewise conservative.  An exact address plus an
equal structural/content hash is a same-coordinate content observation.  A
different payload at the same address is only a same-coordinate observation;
coordinates do not establish identity across works.  A matching hash at a
different address is likewise only a ``same_content_candidate``: it is useful
for finding likely renumbering, but it is not an identity or migration claim.
Ambiguous and unmatched rows remain in the projection so a viewer cannot turn
missing evidence into an apparently continuous statute.
"""

import datetime as dt
import difflib
import hashlib
from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum
from collections.abc import Iterable

from lawvm.core.population_admission import require_unique_element

class FamilyValidationError(ValueError):
    """An explicit family descriptor is structurally unsafe to project."""


class FamilyTransitionEffect(StrEnum):
    """A separately scoped effect supported by a witnessed work transition."""

    WORK_COMMENCEMENT = "work_commencement"
    WORK_REPEAL = "work_repeal"
    PARTIAL_REPEAL = "partial_repeal"
    REFERENCE_SUBSTITUTION = "reference_substitution"
    SAVINGS_RULE = "savings_rule"
    LEGACY_EFFECT_CONVERSION = "legacy_effect_conversion"
    DELEGATED_INSTRUMENT_CONTINUATION = "delegated_instrument_continuation"
    PERMIT_CONTINUATION = "permit_continuation"
    DECISION_CONTINUATION = "decision_continuation"
    PENDING_PROCEEDING_CONTINUATION = "pending_proceeding_continuation"
    TEMPORARY_OVERLAP = "temporary_overlap"
    APPLICATION_TO_OLD_FACTS = "application_to_old_facts"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FamilyTransitionEffectEvidence:
    """One separately witnessed effect on a work-transition boundary.

    The evidence is a projection carrier: it explains why an edge advertises
    an effect, but it never authorizes replay or synthesizes provision-level
    mutations.  ``scope`` and ``source_locator`` keep saved/legacy effects
    distinguishable from a general work lifecycle event.
    """

    effect: FamilyTransitionEffect
    witness_id: str
    witness_text: str
    rule_id: str
    source_locator: str = ""
    scope: str = ""
    effective_until: dt.date | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.effect, FamilyTransitionEffect):
            raise FamilyValidationError("effect evidence must use FamilyTransitionEffect values")
        value = self.witness_id
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("effect evidence witness_id must be non-empty")
        value = self.witness_text
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("effect evidence witness_text must be non-empty")
        value = self.rule_id
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("effect evidence rule_id must be non-empty")
        if not isinstance(self.source_locator, str):
            raise FamilyValidationError("effect evidence source_locator must be text")
        if not isinstance(self.scope, str):
            raise FamilyValidationError("effect evidence scope must be text")
        if self.effective_until is not None and not isinstance(self.effective_until, dt.date):
            raise FamilyValidationError("effect evidence effective_until must be a date or None")


class FamilyMatchStatus(StrEnum):
    """Closed vocabulary for one cross-work comparison observation."""

    SAME_COORDINATE_EQUAL_CONTENT = "same_coordinate_equal_content"
    SAME_COORDINATE_EQUAL_TEXT = "same_coordinate_equal_text"
    SAME_COORDINATE_DIFFERENT_CONTENT = "same_coordinate_different_content"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    SAME_CONTENT_CANDIDATE = "same_content_candidate"
    SAME_TEXT_CANDIDATE = "same_text_candidate"
    AMBIGUOUS_CONTENT = "ambiguous_content"
    AMBIGUOUS_TEXT = "ambiguous_text"
    UNMAPPED_PREDECESSOR = "unmapped_predecessor"
    UNMAPPED_SUCCESSOR = "unmapped_successor"

    # Compatibility names for early callers. Their values intentionally use
    # the truthful public vocabulary rather than emitting legacy semantics.
    UNCHANGED = SAME_COORDINATE_EQUAL_CONTENT
    UNCHANGED_TEXT = SAME_COORDINATE_EQUAL_TEXT
    SAME_ADDRESS_CANDIDATE = SAME_COORDINATE_DIFFERENT_CONTENT
    UNMATCHED_PREDECESSOR = UNMAPPED_PREDECESSOR
    UNMATCHED_SUCCESSOR = UNMAPPED_SUCCESSOR


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StatuteFamilySegment:
    """One independently certified statute work in a family projection."""

    work_id: str
    title: str
    jurisdiction: str
    artifact: str
    effective_from: dt.date | None = None

    def __post_init__(self) -> None:
        value = self.work_id
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("segment work_id must be non-empty")
        value = self.jurisdiction
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("segment jurisdiction must be non-empty")
        value = self.artifact
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("segment artifact must be non-empty")
        if not isinstance(self.title, str) or not self.title.strip():
            raise FamilyValidationError("segment title must be non-empty")
        if self.effective_from is not None and not isinstance(self.effective_from, dt.date):
            raise FamilyValidationError("segment effective_from must be a date or None")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StatuteFamilyEdge:
    """A witnessed successor edge; this is not an amendment-parent edge."""

    predecessor_work_id: str
    successor_work_id: str
    effective_from: dt.date
    witness_id: str
    witness_text: str
    rule_id: str
    effects: tuple[FamilyTransitionEffect, ...] = ()
    effect_evidence: tuple[FamilyTransitionEffectEvidence, ...] = ()

    def __post_init__(self) -> None:
        value = self.predecessor_work_id
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("edge predecessor_work_id must be non-empty")
        value = self.successor_work_id
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("edge successor_work_id must be non-empty")
        value = self.witness_id
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("edge witness_id must be non-empty")
        value = self.witness_text
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("edge witness_text must be non-empty")
        value = self.rule_id
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("edge rule_id must be non-empty")
        if self.predecessor_work_id == self.successor_work_id:
            raise FamilyValidationError("a family edge cannot point a work to itself")
        if not isinstance(self.effective_from, dt.date):
            raise FamilyValidationError("edge effective_from must be a date")
        if not isinstance(self.effects, tuple):
            raise FamilyValidationError("edge effects must be a tuple")
        if any(not isinstance(effect, FamilyTransitionEffect) for effect in self.effects):
            raise FamilyValidationError("edge effects must use FamilyTransitionEffect values")
        if not isinstance(self.effect_evidence, tuple):
            raise FamilyValidationError("edge effect_evidence must be a tuple")
        if any(not isinstance(row, FamilyTransitionEffectEvidence) for row in self.effect_evidence):
            raise FamilyValidationError("edge effect_evidence has an invalid row")
        if any(
            row.effective_until is not None and row.effective_until <= self.effective_from
            for row in self.effect_evidence
        ):
            raise FamilyValidationError(
                "effect evidence effective_until must be after the transition effective_from"
            )
        if any(row.effect not in self.effects for row in self.effect_evidence):
            raise FamilyValidationError("effect evidence must be declared in edge effects")
        witnessed_effects = {row.effect for row in self.effect_evidence}
        missing_effects = set(self.effects) - witnessed_effects
        if missing_effects:
            missing = ", ".join(sorted(effect.value for effect in missing_effects))
            raise FamilyValidationError(
                "every declared transition effect needs effect-specific evidence: "
                f"missing {missing}"
            )

    @property
    def ends_predecessor_work(self) -> bool:
        """Whether a witnessed *whole-work* repeal closes the predecessor.

        ``WORK_REPEAL`` is also used by source dossiers that scope a repeal to
        a named provision.  The effect name alone therefore cannot close the
        segment: only an unqualified predecessor-work scope is allowed to
        set its terminal interval.  A scoped row remains an effect in the
        boundary dossier without manufacturing a whole-Act repeal.
        """

        whole_work_scopes = {"", "predecessor_work", "whole_work", "whole_statute"}
        return any(
            evidence.effect is FamilyTransitionEffect.WORK_REPEAL
            and evidence.scope.strip() in whole_work_scopes
            for evidence in self.effect_evidence
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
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
                successors = outgoing[current] if current in outgoing else ()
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


@dataclass(frozen=True, slots=True, match_args=False)
class NodeSnapshot:
    """A node snapshot used by the cross-work comparison projection."""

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


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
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


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CrossWorkCorrespondence:
    """A ranked text correspondence observation, never a legal mapping.

    These rows are deliberately separate from :class:`FamilyMatch`: a useful
    old↔new text resemblance may cross addresses, split/merge units, or have
    no legal continuity at all.  Consumers may use it to inspect a diff, but
    it carries no replay or identity authority.
    """

    predecessor_address: str
    successor_address: str
    score: float
    text_similarity: float
    token_overlap: float
    rule_id: str
    evidence: str
    predecessor_text: str
    successor_text: str
    rank: int

    def __post_init__(self) -> None:
        value = self.predecessor_address
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("correspondence predecessor_address must be non-empty")
        value = self.successor_address
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("correspondence successor_address must be non-empty")
        value = self.rule_id
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("correspondence rule_id must be non-empty")
        value = self.evidence
        if not isinstance(value, str) or not value.strip():
            raise FamilyValidationError("correspondence evidence must be non-empty")
        if not isinstance(self.predecessor_text, str):
            raise FamilyValidationError("correspondence predecessor_text must be text")
        if not isinstance(self.successor_text, str):
            raise FamilyValidationError("correspondence successor_text must be text")
        value = self.score
        if not isinstance(value, float) or not 0.0 <= value <= 1.0:
            raise FamilyValidationError("correspondence score must be in [0, 1]")
        value = self.text_similarity
        if not isinstance(value, float) or not 0.0 <= value <= 1.0:
            raise FamilyValidationError("correspondence text_similarity must be in [0, 1]")
        value = self.token_overlap
        if not isinstance(value, float) or not 0.0 <= value <= 1.0:
            raise FamilyValidationError("correspondence token_overlap must be in [0, 1]")
        if type(self.rank) is not int or self.rank < 1:
            raise FamilyValidationError("correspondence rank must be positive")


EXACT_HASH_RULE_ID = "core.statute_family.same_coordinate_content_hash_v2"
EXACT_TEXT_RULE_ID = "core.statute_family.same_coordinate_text_hash_v2"
CONFLICTING_EVIDENCE_RULE_ID = "core.statute_family.conflicting_hash_evidence_v1"
SAME_COORDINATE_DIFFERENT_RULE_ID = "core.statute_family.same_coordinate_different_content_v1"
# Kept as a Python import alias; it no longer appears in emitted statuses.
SAME_ADDRESS_CANDIDATE_RULE_ID = SAME_COORDINATE_DIFFERENT_RULE_ID
CONTENT_CANDIDATE_RULE_ID = "core.statute_family.unique_content_hash_candidate_v1"
TEXT_CANDIDATE_RULE_ID = "core.statute_family.unique_text_hash_candidate_v1"
AMBIGUOUS_CONTENT_RULE_ID = "core.statute_family.ambiguous_content_hash_v1"
AMBIGUOUS_TEXT_RULE_ID = "core.statute_family.ambiguous_text_hash_v1"
UNMATCHED_RULE_ID = "core.statute_family.unmatched_address_v1"
TEXT_CORRESPONDENCE_RULE_ID = "core.statute_family.text_correspondence_candidate_v1"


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
    same_address_pairs: dict[str, tuple[NodeSnapshot, NodeSnapshot]] = {}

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
        if (
            left.content_hash == right.content_hash
            and left.text_hash
            and right.text_hash
            and left.text_hash != right.text_hash
        ):
            matches.append(
                FamilyMatch(
                    predecessor_address=address,
                    successor_address=address,
                    status=FamilyMatchStatus.CONFLICTING_EVIDENCE,
                    rule_id=CONFLICTING_EVIDENCE_RULE_ID,
                    evidence="equal structural content hash conflicts with unequal normalized text hashes",
                    candidate_addresses=(address,),
                    predecessor_content_hash=left.content_hash,
                    successor_content_hash=right.content_hash,
                    predecessor_text_hash=left.text_hash,
                    successor_text_hash=right.text_hash,
                    predecessor_text=left.text,
                    successor_text=right.text,
                )
            )
        elif left.content_hash == right.content_hash:
            matches.append(
                FamilyMatch(
                    predecessor_address=address,
                    successor_address=address,
                    status=FamilyMatchStatus.SAME_COORDINATE_EQUAL_CONTENT,
                    rule_id=EXACT_HASH_RULE_ID,
                    evidence="exact address and equal structural content hash",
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
                    predecessor_address=address,
                    successor_address=address,
                    status=FamilyMatchStatus.SAME_COORDINATE_EQUAL_TEXT,
                    rule_id=EXACT_TEXT_RULE_ID,
                    evidence="exact address and equal normalized text hash; structure/metadata differs",
                    predecessor_content_hash=left.content_hash,
                    successor_content_hash=right.content_hash,
                    predecessor_text_hash=left.text_hash,
                    successor_text_hash=right.text_hash,
                    predecessor_text=left.text,
                    successor_text=right.text,
                )
            )
        else:
            # Equal coordinates in different works are not provision identity.
            # Keep both nodes available for stronger cross-address content/text
            # matching before retaining the coordinate as a weak candidate.
            same_address_pairs[address] = (left, right)
            unmatched_pred.append(left)
            unmatched_succ.append(right)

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
        content_matches = content_candidates.get(left.content_hash)
        candidates = [
            node
            for node in (content_matches if content_matches is not None else ())
            if node.address not in consumed_successors
        ]
        predecessor_count = len(predecessor_content_candidates[left.content_hash])
        if len(candidates) == 1 and predecessor_count == 1:
            right = require_unique_element(
                candidates,
                subject="statute_family.content_candidate",
            )
            consumed_successors.add(right.address)
            matches.append(
                FamilyMatch(
                    predecessor_address=left.address,
                    successor_address=right.address,
                    status=FamilyMatchStatus.SAME_CONTENT_CANDIDATE,
                    rule_id=CONTENT_CANDIDATE_RULE_ID,
                    evidence="unique equal structural content hash at a different address; migration not asserted",
                    candidate_addresses=(right.address,),
                    predecessor_content_hash=left.content_hash,
                    successor_content_hash=right.content_hash,
                    predecessor_text_hash=left.text_hash,
                    successor_text_hash=right.text_hash,
                    predecessor_text=left.text,
                    successor_text=right.text,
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
                    predecessor_address=left.address,
                    successor_address=None,
                    status=FamilyMatchStatus.AMBIGUOUS_CONTENT,
                    rule_id=AMBIGUOUS_CONTENT_RULE_ID,
                    evidence=f"equal structural content hash is not unique in the {ambiguity_side}",
                    candidate_addresses=tuple(sorted(node.address for node in candidates)),
                    predecessor_content_hash=left.content_hash,
                    successor_content_hash=None,
                    predecessor_text_hash=left.text_hash,
                    successor_text_hash=None,
                    predecessor_text=left.text,
                    successor_text=None,
                )
            )
            continue
        text_matches = (
            text_candidates[left.text_hash or ""]
            if left.text_hash and (left.text_hash or "") in text_candidates
            else []
        ) if left.text_hash else []
        text_matches = [
            node
            for node in text_matches
            if node.address not in consumed_successors
            and node.address not in content_ambiguity_successors
        ]
        predecessor_text_count = (
            len(predecessor_text_candidates[left.text_hash or ""])
            if left.text_hash and (left.text_hash or "") in predecessor_text_candidates
            else 0
        ) if left.text_hash else 0
        if len(text_matches) == 1 and predecessor_text_count == 1:
            right = require_unique_element(
                text_matches,
                subject="statute_family.text_candidate",
            )
            consumed_successors.add(right.address)
            matches.append(
                FamilyMatch(
                    predecessor_address=left.address,
                    successor_address=right.address,
                    status=FamilyMatchStatus.SAME_TEXT_CANDIDATE,
                    rule_id=TEXT_CANDIDATE_RULE_ID,
                    evidence="unique equal normalized text hash at a different address; migration not asserted",
                    candidate_addresses=(right.address,),
                    predecessor_content_hash=left.content_hash,
                    successor_content_hash=right.content_hash,
                    predecessor_text_hash=left.text_hash,
                    successor_text_hash=right.text_hash,
                    predecessor_text=left.text,
                    successor_text=right.text,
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
                    predecessor_address=left.address,
                    successor_address=None,
                    status=FamilyMatchStatus.AMBIGUOUS_TEXT,
                    rule_id=AMBIGUOUS_TEXT_RULE_ID,
                    evidence=f"equal normalized text hash is not unique in the {ambiguity_side}",
                    candidate_addresses=tuple(sorted(node.address for node in text_matches)),
                    predecessor_content_hash=left.content_hash,
                    successor_content_hash=None,
                    predecessor_text_hash=left.text_hash,
                    successor_text_hash=None,
                    predecessor_text=left.text,
                    successor_text=None,
                )
            )
        else:
            same_address = same_address_pairs.get(left.address)
            if (
                same_address is not None
                and same_address[1].address not in consumed_successors
                and same_address[1].address not in content_ambiguity_successors
                and same_address[1].address not in text_ambiguity_successors
            ):
                right = same_address[1]
                consumed_successors.add(right.address)
                matches.append(
                    FamilyMatch(
                        predecessor_address=left.address,
                        successor_address=right.address,
                    status=FamilyMatchStatus.SAME_COORDINATE_DIFFERENT_CONTENT,
                    rule_id=SAME_COORDINATE_DIFFERENT_RULE_ID,
                    evidence="equal coordinate in separate works; content differs and identity is not asserted",
                        candidate_addresses=(right.address,),
                        predecessor_content_hash=left.content_hash,
                        successor_content_hash=right.content_hash,
                        predecessor_text_hash=left.text_hash,
                        successor_text_hash=right.text_hash,
                        predecessor_text=left.text,
                        successor_text=right.text,
                    )
                )
                continue
            matches.append(
                FamilyMatch(
                    predecessor_address=left.address,
                    successor_address=None,
                    status=FamilyMatchStatus.UNMAPPED_PREDECESSOR,
                    rule_id=UNMATCHED_RULE_ID,
                    evidence="no unique content/text match in successor baseline",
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
                predecessor_address=None,
                successor_address=right.address,
                status=FamilyMatchStatus.UNMAPPED_SUCCESSOR,
                rule_id=UNMATCHED_RULE_ID,
                evidence="no predecessor address or unique content/text match",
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


def rank_cross_work_correspondence(
    predecessor: Iterable[NodeSnapshot],
    successor: Iterable[NodeSnapshot],
    *,
    max_per_predecessor: int = 3,
    minimum_score: float = 0.18,
) -> tuple[CrossWorkCorrespondence, ...]:
    """Rank likely old↔new text counterparts for human inspection.

    This is a bounded, deterministic observation lane.  It uses only textual
    similarity and a lexical overlap index to avoid an O(N²) corpus scan, and
    it never upgrades a row to a mapping, migration, repeal, or replay op.
    Exact structural/text matches are left to ``compare_segment_nodes`` so the
    two projections do not duplicate their conservative evidence rows.
    """

    if type(max_per_predecessor) is not int or max_per_predecessor < 1:
        raise FamilyValidationError("max_per_predecessor must be positive")
    if not isinstance(minimum_score, float) or not 0.0 <= minimum_score <= 1.0:
        raise FamilyValidationError("minimum_score must be in [0, 1]")
    left = _index_nodes(predecessor, "predecessor")
    right = _index_nodes(successor, "successor")
    right_tokens = {address: _text_tokens(node.text) for address, node in right.items()}
    token_index: dict[str, set[str]] = defaultdict(set)
    for address, tokens in right_tokens.items():
        for token in tokens:
            token_index[token].add(address)
    rows: list[CrossWorkCorrespondence] = []
    for left_address in sorted(left):
        left_node = left[left_address]
        if not left_node.text or not left_node.text.strip():
            continue
        left_tokens = _text_tokens(left_node.text)
        candidate_addresses: set[str] = set()
        for token in left_tokens:
            candidate_addresses.update(
                token_index[token] if token in token_index else ()
            )
        # A same-coordinate pair is useful even when a short changed clause
        # shares no lexical token with its replacement.
        if left_address in right:
            candidate_addresses.add(left_address)
        scored: list[tuple[float, str, float, float]] = []
        for right_address in sorted(candidate_addresses):
            right_node = right[right_address]
            if not right_node.text or not right_node.text.strip():
                continue
            if (
                left_node.content_hash == right_node.content_hash
                or left_node.text_hash and right_node.text_hash and left_node.text_hash == right_node.text_hash
            ):
                continue
            right_token_set = right_tokens[right_address]
            union = left_tokens | right_token_set
            overlap = len(left_tokens & right_token_set) / len(union) if union else 0.0
            normalized_left = " ".join(left_node.text.casefold().split())
            normalized_right = " ".join(right_node.text.casefold().split())
            similarity = difflib.SequenceMatcher(
                None, normalized_left[:12000], normalized_right[:12000], autojunk=False
            ).ratio()
            score = 0.75 * similarity + 0.25 * overlap
            if score >= minimum_score:
                scored.append((score, right_address, similarity, overlap))
        scored.sort(key=lambda item: (-item[0], item[1]))
        for rank, (score, right_address, similarity, overlap) in enumerate(
            scored[:max_per_predecessor], 1
        ):
            rows.append(
                CrossWorkCorrespondence(
                    predecessor_address=left_address,
                    successor_address=right_address,
                    # score/similarity/overlap are already exact floats from
                    # ratio()/division — do not invoke float() conversion.
                    score=score,
                    text_similarity=similarity,
                    token_overlap=overlap,
                    rule_id=TEXT_CORRESPONDENCE_RULE_ID,
                    evidence=(
                        "deterministic normalized-text similarity candidate; "
                        "no cross-work identity or legal mapping asserted"
                    ),
                    predecessor_text=left_node.text,
                    successor_text=right[right_address].text or "",
                    rank=rank,
                )
            )
    return tuple(
        sorted(
            rows,
            key=lambda row: (
                row.predecessor_address,
                row.rank,
                row.successor_address,
            ),
        )
    )


def _text_tokens(text: str | None) -> set[str]:
    if not text:
        return set()
    return {
        token.strip(".,;:!?()[]{}«»\"'“”–—")
        for token in text.casefold().split()
        if len(token.strip(".,;:!?()[]{}«»\"'“”–—")) >= 3
    }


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
    "CONFLICTING_EVIDENCE_RULE_ID",
    "EXACT_HASH_RULE_ID",
    "EXACT_TEXT_RULE_ID",
    "SAME_ADDRESS_CANDIDATE_RULE_ID",
    "FamilyMatch",
    "FamilyMatchStatus",
    "CrossWorkCorrespondence",
    "FamilyTransitionEffect",
    "FamilyTransitionEffectEvidence",
    "FamilyValidationError",
    "NodeSnapshot",
    "StatuteFamily",
    "StatuteFamilyEdge",
    "StatuteFamilySegment",
    "TEXT_CANDIDATE_RULE_ID",
    "TEXT_CORRESPONDENCE_RULE_ID",
    "UNMATCHED_RULE_ID",
    "compare_segment_nodes",
    "rank_cross_work_correspondence",
    "text_hash",
]
