"""Pinned candidate-universe observation for Finland W3A.

Each member is an exact revision commitment (amendment work + revision id +
content digest + expression), not merely a work identifier. Does not call
``select_applicable_amendments`` or oracle cutoffs.
"""

import hashlib
from dataclasses import dataclass

from lawvm.finland.compiler_source_selection.requirement import (
    CompilerSourceRequirementSet,
)
from lawvm.finland.source_history_qualification import (
    FI_2026_87_AFFECTING_RAW_WITNESS_HASH,
)


# Reviewed historical content commitments for the closed v0 tip pin.
# Digests are bare sha256 hex (no scheme prefix). Replication 2026/100 digest
# is the real-archive observation recorded in the Astra 2026-10-22 cutover
# review probe table and the Exact Replace family census.
# revision_id is the local manifestation label for that content commitment.
def reviewed_farchive_revision_id(content_digest: str) -> str:
    """Local manifestation label for a reviewed FI farchive content digest."""
    return f"fi_farchive_content:{content_digest}"


_W3A_REVIEWED_REVISION_POPULATION: dict[tuple[str, str], tuple[str, str]] = {
    (
        "eb139d564b24c9c9d91dcc74253c01aa3646a3ec",
        "2026/87",
    ): (
        FI_2026_87_AFFECTING_RAW_WITNESS_HASH.removeprefix("sha256:"),
        reviewed_farchive_revision_id(
            FI_2026_87_AFFECTING_RAW_WITNESS_HASH.removeprefix("sha256:")
        ),
    ),
    (
        "eb139d564b24c9c9d91dcc74253c01aa3646a3ec",
        "2026/100",
    ): (
        "5d3740a6cf311a05064ad4da902404502dcaac89193eded76de23ac3cd41de48",
        reviewed_farchive_revision_id(
            "5d3740a6cf311a05064ad4da902404502dcaac89193eded76de23ac3cd41de48"
        ),
    ),
}


def reviewed_farchive_content_commitment(
    tip_pin: str, amendment_id: str
) -> tuple[str, str] | None:
    """Return ``(content_digest, revision_id)`` for a reviewed tip/amendment.

    None when the tip pin has no reviewed commitment for that amendment work.
    """
    return _W3A_REVIEWED_REVISION_POPULATION.get((tip_pin, amendment_id))


@dataclass(frozen=True, slots=True)
class PinnedUniverseMember:
    """One exact revision candidate for an affected work."""

    amendment_id: str
    edge_kind: str
    archive_present: bool
    revision_id: str
    content_digest: str
    expression_language: str


@dataclass(frozen=True, slots=True)
class PinnedCandidateUniverse:
    """Finite pinned revision population for one requirement set."""

    requirement_set: CompilerSourceRequirementSet
    members: tuple[PinnedUniverseMember, ...]
    population_root: str
    universe_basis: str


def population_root_for_members(members: tuple[PinnedUniverseMember, ...]) -> str:
    """Deterministic root over sorted exact revision commitments."""
    lines = [
        (
            f"{m.amendment_id}\t{m.revision_id}\t{m.content_digest}\t"
            f"{m.expression_language}\t{m.edge_kind}\t{int(m.archive_present)}"
        )
        for m in sorted(
            members,
            key=lambda m: (
                m.amendment_id,
                m.revision_id,
                m.content_digest,
                m.expression_language,
                m.edge_kind,
            ),
        )
    ]
    payload = "\n".join(lines).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build_pinned_candidate_universe(
    requirement_set: CompilerSourceRequirementSet,
    *,
    members: tuple[PinnedUniverseMember, ...],
    tip_pin: str,
) -> PinnedCandidateUniverse:
    """Observe a pinned universe from exact revision members."""
    ordered = tuple(
        sorted(
            members,
            key=lambda m: (
                m.amendment_id,
                m.revision_id,
                m.content_digest,
                m.expression_language,
                m.edge_kind,
            ),
        )
    )
    basis = f"pinned_farchive_at_{tip_pin}"
    return PinnedCandidateUniverse(
        requirement_set=requirement_set,
        members=ordered,
        population_root=population_root_for_members(ordered),
        universe_basis=basis,
    )
