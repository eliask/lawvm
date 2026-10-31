"""Sibling pinned universe for the original Finnish act.

``PinnedUniverseMember.amendment_id`` stays the amendment universe's field.
This member carries ``work_id``. ``2023/127`` is not inserted into
``_W3A_REVIEWED_REVISION_POPULATION``.
"""

from dataclasses import dataclass

from lawvm.finland.original_enactment_source_completeness.pins import (
    ORIGINAL_ENACTMENT_DIGEST,
    ORIGINAL_ENACTMENT_LANGUAGE,
    ORIGINAL_ENACTMENT_LOCATOR,
    ORIGINAL_ENACTMENT_REVISION_ID,
    ORIGINAL_ENACTMENT_WORK_ID,
)
from lawvm.finland.original_enactment_source_completeness.requirement import (
    OriginalEnactmentSourceRequirementSet,
)
from lawvm.substrate.roots import leaf_hash


@dataclass(frozen=True, slots=True)
class OriginalEnactmentUniverseMember:
    """One eligible revision. Not an amendment-universe member."""

    work_id: str
    revision_id: str
    content_digest: str
    expression_language: str
    locator_witness: str


@dataclass(frozen=True, slots=True)
class OriginalEnactmentUniverse:
    requirement_set: OriginalEnactmentSourceRequirementSet
    members: tuple[OriginalEnactmentUniverseMember, ...]
    population_root: str


def _member_leaf(member: OriginalEnactmentUniverseMember) -> str:
    return leaf_hash(
        "fi.j4.original_enactment.universe_member",
        {
            "work_id": member.work_id,
            "revision_id": member.revision_id,
            "content_digest": member.content_digest,
            "expression_language": member.expression_language,
            "locator_witness": member.locator_witness,
        },
    )


def original_enactment_universe(
    requirement_set: OriginalEnactmentSourceRequirementSet,
) -> OriginalEnactmentUniverse:
    member = OriginalEnactmentUniverseMember(
        work_id=ORIGINAL_ENACTMENT_WORK_ID,
        revision_id=ORIGINAL_ENACTMENT_REVISION_ID,
        content_digest=ORIGINAL_ENACTMENT_DIGEST,
        expression_language=ORIGINAL_ENACTMENT_LANGUAGE,
        locator_witness=ORIGINAL_ENACTMENT_LOCATOR,
    )
    return OriginalEnactmentUniverse(
        requirement_set=requirement_set,
        members=(member,),
        population_root=leaf_hash(
            "fi.j4.original_enactment.universe",
            {"members": [_member_leaf(member)]},
        ),
    )


def observed_original_enactment_universe(
    requirement_set: OriginalEnactmentSourceRequirementSet,
    members: tuple[OriginalEnactmentUniverseMember, ...],
) -> OriginalEnactmentUniverse:
    """One universe from supplied members. Member order is not the selection."""
    ordered = tuple(
        sorted(
            members,
            key=lambda member: (
                member.work_id,
                member.revision_id,
                member.content_digest,
                member.expression_language,
                member.locator_witness,
            ),
        )
    )
    return OriginalEnactmentUniverse(
        requirement_set=requirement_set,
        members=ordered,
        population_root=leaf_hash(
            "fi.j4.original_enactment.universe",
            {"members": [_member_leaf(member) for member in ordered]},
        ),
    )
