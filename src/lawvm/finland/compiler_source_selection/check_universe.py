"""Independent checker for a pinned candidate universe observation."""

from enum import StrEnum

from lawvm.finland.compiler_source_selection.universe import (
    PinnedCandidateUniverse,
    _W3A_REVIEWED_REVISION_POPULATION,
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
    REVIEWED_DIGEST_MISMATCH = "reviewed_digest_mismatch"
    REVIEWED_REVISION_MISMATCH = "reviewed_revision_mismatch"
    REQUIREMENT_CLAIM_MISMATCH = "requirement_claim_mismatch"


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

    for requirement in universe.requirement_set.requirements:
        if (
            requirement.work_binding_affected != claim.affected_work_id
            or requirement.work_binding_amending != claim.amending_work_id
        ):
            violations.append(PinnedUniverseViolation.REQUIREMENT_CLAIM_MISMATCH)

    expected_population = _W3A_REVIEWED_REVISION_POPULATION.get(
        (claim.tip_pin, amending)
    )
    if expected_population is not None:
        expected_digest, expected_revision_id = expected_population
        for member in matching:
            if member.content_digest != expected_digest:
                violations.append(PinnedUniverseViolation.REVIEWED_DIGEST_MISMATCH)
            if member.revision_id != expected_revision_id:
                violations.append(PinnedUniverseViolation.REVIEWED_REVISION_MISMATCH)

    return tuple(dict.fromkeys(violations))
