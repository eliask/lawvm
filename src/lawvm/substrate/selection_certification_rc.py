"""Private RC0 selection-candidate completeness commitment.

This module defines only the versioned aggregate identity and checker-local
trust anchor.  It does not parse law, select a version, or authorize replay.
The producer's manifest root is an author declaration; independent status
exists only when a checker recomputes the root from canonical state rows and
matches an anchor supplied outside the pack under check.

Bank trigger: the real export→load→check seam detects coherent population
deletion/addition after every pack root is rebuilt.
Stop trigger: public schema/root freeze, self-derived anchors, generic
scope/precedence interpretation, or clean/qualified certification.
Deletion trigger: a ratified heterogeneous cell/universe schema replaces RC0
with an explicit identity crosswalk and semantic-equivalence gate.
"""

from __future__ import annotations

from dataclasses import dataclass

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import RootError, leaf_hash, map_root, set_root

SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0 = (
    "lawvm.selection_candidate_universe.exact_singleton_fact.rc0"
)
SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0 = (
    "selection_candidate_universe_root_rc0"
)

_MEMBER_DOMAIN = "selection_candidate_universe_member_rc0"
_CELL_POPULATION_DOMAIN = "selection_candidate_universe_cell_population_rc0"

IntervalRC0 = tuple[str, str | None]


class SelectionCandidateUniverseRC0Error(ValueError):
    """The producer attempted to build a non-map candidate universe."""


@dataclass(frozen=True, slots=True)
class SelectionCandidateUniverseMemberRC0:
    """One checker-reconstructible exact-cell population member."""

    cell_id: str
    fact_id: str
    node_version_id: str
    rail: str
    effect_interval: IntervalRC0
    scope_predicate_id: str

    def to_leaf_body(self) -> dict[str, JsonValue]:
        return {
            "rule_id": SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0,
            "fact_id": self.fact_id,
            "node_version_id": self.node_version_id,
            "rail": self.rail,
            "effect_interval": [
                self.effect_interval[0],
                self.effect_interval[1],
            ],
            "scope_predicate_id": self.scope_predicate_id,
        }

    @property
    def member_leaf_hash(self) -> str:
        return leaf_hash(_MEMBER_DOMAIN, self.to_leaf_body())

    @property
    def cell_population_root(self) -> str:
        # RC0 admits exactly one fact per cell. The SetRoot shape deliberately
        # survives into the heterogeneous successor without changing fact
        # identity or silently collapsing projection-equivalent facts.
        return set_root(_CELL_POPULATION_DOMAIN, [self.member_leaf_hash])


@dataclass(frozen=True, slots=True)
class SelectionCompletenessTrustAnchorRC0:
    """Out-of-pack expected roots; never construct this from the checked pack."""

    expected_universe_root: str
    expected_selection_profile_root: str
    expected_source_bundle_root: str
    derivation_rule_id: str = SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0


def build_selection_candidate_universe_root_rc0(
    members: tuple[SelectionCandidateUniverseMemberRC0, ...],
) -> str:
    """MapRoot(cell_id → exact fact-bearing singleton population root)."""

    by_cell: dict[str, str] = {}
    for member in members:
        if member.cell_id in by_cell:
            raise SelectionCandidateUniverseRC0Error(
                f"duplicate RC0 selection cell {member.cell_id!r}"
            )
        by_cell[member.cell_id] = member.cell_population_root
    try:
        return map_root(SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0, by_cell)
    except RootError as exc:
        raise SelectionCandidateUniverseRC0Error(str(exc)) from exc


__all__ = [
    "SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0",
    "SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0",
    "SelectionCandidateUniverseMemberRC0",
    "SelectionCandidateUniverseRC0Error",
    "SelectionCompletenessTrustAnchorRC0",
    "build_selection_candidate_universe_root_rc0",
]
