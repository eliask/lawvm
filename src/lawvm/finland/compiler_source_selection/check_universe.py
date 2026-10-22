"""Independent checker for a pinned candidate universe observation."""

from enum import StrEnum

from lawvm.finland.compiler_source_selection.universe import (
    PinnedCandidateUniverse,
    population_root_for_members,
)


class PinnedUniverseViolation(StrEnum):
    EMPTY_POPULATION = "empty_population"
    DUPLICATE_REVISION = "duplicate_revision"
    TIP_PIN_MISMATCH = "tip_pin_mismatch"
    POPULATION_ROOT_MISMATCH = "population_root_mismatch"
    IMPLICIT_LATEST_BASIS = "implicit_latest_basis"
    REQUIRED_AMENDING_ABSENT_FROM_EDGES = "required_amending_absent_from_edges"
    REQUIRED_AMENDING_ARCHIVE_MISSING = "required_amending_archive_missing"
    MISSING_CONTENT_DIGEST = "missing_content_digest"
    MISSING_REVISION_ID = "missing_revision_id"


def check_pinned_candidate_universe(
    universe: PinnedCandidateUniverse,
) -> tuple[PinnedUniverseViolation, ...]:
    """Return violations; empty means the observation is internally consistent."""
    violations: list[PinnedUniverseViolation] = []
    claim = universe.requirement_set.claim

    if not universe.members:
        violations.append(PinnedUniverseViolation.EMPTY_POPULATION)

    keys = [
        (m.amendment_id, m.revision_id, m.content_digest, m.expression_language)
        for m in universe.members
    ]
    if len(keys) != len(set(keys)):
        violations.append(PinnedUniverseViolation.DUPLICATE_REVISION)

    for member in universe.members:
        if not member.revision_id:
            violations.append(PinnedUniverseViolation.MISSING_REVISION_ID)
        if not member.content_digest:
            violations.append(PinnedUniverseViolation.MISSING_CONTENT_DIGEST)

    expected_basis = f"pinned_farchive_at_{claim.tip_pin}"
    if universe.universe_basis != expected_basis:
        if "latest" in universe.universe_basis or "keeper_global" in universe.universe_basis:
            violations.append(PinnedUniverseViolation.IMPLICIT_LATEST_BASIS)
        else:
            violations.append(PinnedUniverseViolation.TIP_PIN_MISMATCH)
    if "latest" in universe.universe_basis or "keeper_global" in universe.universe_basis:
        violations.append(PinnedUniverseViolation.IMPLICIT_LATEST_BASIS)

    expected_root = population_root_for_members(universe.members)
    if universe.population_root != expected_root:
        violations.append(PinnedUniverseViolation.POPULATION_ROOT_MISMATCH)

    amending = claim.amending_work_id
    matching = [m for m in universe.members if m.amendment_id == amending]
    if not matching:
        violations.append(PinnedUniverseViolation.REQUIRED_AMENDING_ABSENT_FROM_EDGES)
    elif not any(m.archive_present for m in matching):
        violations.append(PinnedUniverseViolation.REQUIRED_AMENDING_ARCHIVE_MISSING)

    return tuple(dict.fromkeys(violations))
