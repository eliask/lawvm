"""Pinned candidate-universe observation for Finland W3A.

Builds a finite ``PinnedCandidateUniverse`` from supplied child-edge and
archive-presence facts. Does not call ``select_applicable_amendments``,
``get_consolidated_meta``, or ``latest_cached_editorial``. Does not select a
revision or authorize compiler input.
"""

import hashlib
from dataclasses import dataclass

from lawvm.finland.compiler_source_selection.requirement import (
    CompilerSourceRequirementSet,
)


@dataclass(frozen=True, slots=True)
class PinnedUniverseMember:
    """One observed amendment-source candidate for an affected work."""

    amendment_id: str
    edge_kind: str
    archive_present: bool


@dataclass(frozen=True, slots=True)
class PinnedCandidateUniverse:
    """Finite pinned population for one requirement set (observation only)."""

    requirement_set: CompilerSourceRequirementSet
    members: tuple[PinnedUniverseMember, ...]
    population_root: str
    universe_basis: str


def population_root_for_members(members: tuple[PinnedUniverseMember, ...]) -> str:
    """Deterministic root over sorted member identity + archive presence."""
    lines = [
        f"{m.amendment_id}\t{m.edge_kind}\t{int(m.archive_present)}"
        for m in sorted(members, key=lambda m: (m.amendment_id, m.edge_kind))
    ]
    payload = "\n".join(lines).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build_pinned_candidate_universe(
    requirement_set: CompilerSourceRequirementSet,
    *,
    child_edges: tuple[tuple[str, str], ...],
    archive_presence: dict[str, bool],
    tip_pin: str,
) -> PinnedCandidateUniverse:
    """Observe a pinned universe from edges + presence map.

    ``child_edges`` is ``(amendment_id, edge_kind)`` for the affected work.
    ``archive_presence`` maps amendment_id → whether bytes are present at tip.
    Missing presence keys are treated as absent (False).
    """
    members = tuple(
        PinnedUniverseMember(
            amendment_id=amendment_id,
            edge_kind=edge_kind,
            archive_present=bool(archive_presence.get(amendment_id, False)),
        )
        for amendment_id, edge_kind in sorted(child_edges, key=lambda e: (e[0], e[1]))
    )
    basis = f"pinned_farchive_at_{tip_pin}"
    return PinnedCandidateUniverse(
        requirement_set=requirement_set,
        members=members,
        population_root=population_root_for_members(members),
        universe_basis=basis,
    )
