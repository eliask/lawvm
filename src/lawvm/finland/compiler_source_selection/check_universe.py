"""Independent checker for a pinned candidate universe observation."""

from enum import StrEnum

from lawvm.finland.compiler_source_selection.universe import (
    PinnedCandidateUniverse,
    population_root_for_members,
)


class PinnedUniverseViolation(StrEnum):
    EMPTY_POPULATION = "empty_population"
    DUPLICATE_AMENDMENT_ID = "duplicate_amendment_id"
    TIP_PIN_MISMATCH = "tip_pin_mismatch"
    POPULATION_ROOT_MISMATCH = "population_root_mismatch"
    IMPLICIT_LATEST_BASIS = "implicit_latest_basis"
    REQUIRED_AMENDING_ABSENT_FROM_EDGES = "required_amending_absent_from_edges"
    REQUIRED_AMENDING_ARCHIVE_MISSING = "required_amending_archive_missing"


def check_pinned_candidate_universe(
    universe: PinnedCandidateUniverse,
) -> tuple[PinnedUniverseViolation, ...]:
    """Return violations; empty means the observation is internally consistent.

    ``REQUIRED_AMENDING_ARCHIVE_MISSING`` is a typed Unavailable-shaped residual
    for the primary positive read — not permission to reselect another amendment.
    """
    violations: list[PinnedUniverseViolation] = []
    claim = universe.requirement_set.claim

    if not universe.members:
        violations.append(PinnedUniverseViolation.EMPTY_POPULATION)

    ids = [m.amendment_id for m in universe.members]
    if len(ids) != len(set(ids)):
        violations.append(PinnedUniverseViolation.DUPLICATE_AMENDMENT_ID)

    if not universe.universe_basis.startswith(f"pinned_farchive_at_{claim.tip_pin}"):
        if "latest" in universe.universe_basis or "keeper_global" in universe.universe_basis:
            violations.append(PinnedUniverseViolation.IMPLICIT_LATEST_BASIS)
        else:
            violations.append(PinnedUniverseViolation.TIP_PIN_MISMATCH)

    expected_root = population_root_for_members(universe.members)
    if universe.population_root != expected_root:
        violations.append(PinnedUniverseViolation.POPULATION_ROOT_MISMATCH)

    amending = claim.amending_work_id
    by_id = {m.amendment_id: m for m in universe.members}
    if amending not in by_id:
        violations.append(PinnedUniverseViolation.REQUIRED_AMENDING_ABSENT_FROM_EDGES)
    elif not by_id[amending].archive_present:
        violations.append(PinnedUniverseViolation.REQUIRED_AMENDING_ARCHIVE_MISSING)

    return tuple(dict.fromkeys(violations))
