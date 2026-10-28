"""Sibling original-enactment requirement set.

Does not enter ``FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0`` and does not widen
``RequirementRole`` or ``_SUPPORTED_SOURCE_UNIT_SCOPES``.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from lawvm.finland.base_source_set.roles import BaseSourceRole
from lawvm.finland.original_enactment_source_completeness.pins import (
    CANONICAL_REQUIREMENT_IDS,
    ORIGINAL_ENACTMENT_LANGUAGE,
    ORIGINAL_ENACTMENT_REQUIREMENT_SET_ID,
    ORIGINAL_ENACTMENT_SCOPE,
    ORIGINAL_ENACTMENT_WORK_ID,
    REQ_BASE_METADATA,
    REQ_BASE_PAYLOAD_TEXT,
    REQ_BASE_STRUCTURE,
)
from lawvm.substrate.roots import leaf_hash


class OriginalEnactmentRequirementVariant(StrEnum):
    METADATA = "FinlandBaseMetadataSourceRequirement"
    STRUCTURE = "FinlandBaseStructureSourceRequirement"
    PAYLOAD_TEXT = "FinlandBasePayloadTextSourceRequirement"


@dataclass(frozen=True, slots=True)
class OriginalEnactmentSourceRequirement:
    """One base requirement. Candidate revision, digest, and locator stay out."""

    requirement_id: str
    variant: OriginalEnactmentRequirementVariant
    base_role: BaseSourceRole
    source_unit_scope: Literal["original_enactment_xml"]
    expression_language: Literal["fi"]
    work_id: Literal["2023/127"]
    currentness_required: Literal[False]
    amending_work_id: None
    section_labels: tuple[()]
    candidate_revision_id: None
    content_digest: None
    locator: None


@dataclass(frozen=True, slots=True)
class OriginalEnactmentSourceRequirementSet:
    """Closed three-requirement population. One id is a different set."""

    set_id: str
    requirements: tuple[OriginalEnactmentSourceRequirement, ...]
    requirement_set_root: str

    def __post_init__(self) -> None:
        ids = tuple(row.requirement_id for row in self.requirements)
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate original-enactment requirement_id")
        if ids != CANONICAL_REQUIREMENT_IDS:
            raise ValueError(
                "original-enactment requirement set is the three base ids"
            )
        if self.set_id != ORIGINAL_ENACTMENT_REQUIREMENT_SET_ID:
            raise ValueError("original-enactment requirement set id is pinned")


_NOT_CURRENT: Literal[False] = False


def _requirement(
    requirement_id: str,
    variant: OriginalEnactmentRequirementVariant,
    role: BaseSourceRole,
) -> OriginalEnactmentSourceRequirement:
    return OriginalEnactmentSourceRequirement(
        requirement_id=requirement_id,
        variant=variant,
        base_role=role,
        source_unit_scope=ORIGINAL_ENACTMENT_SCOPE,
        expression_language=ORIGINAL_ENACTMENT_LANGUAGE,
        work_id=ORIGINAL_ENACTMENT_WORK_ID,
        currentness_required=_NOT_CURRENT,
        amending_work_id=None,
        section_labels=(),
        candidate_revision_id=None,
        content_digest=None,
        locator=None,
    )


def requirement_set_root_for(
    requirements: tuple[OriginalEnactmentSourceRequirement, ...],
) -> str:
    return leaf_hash(
        "fi.j4.original_enactment.requirement_set",
        {
            "set_id": ORIGINAL_ENACTMENT_REQUIREMENT_SET_ID,
            "requirements": [
                {
                    "requirement_id": row.requirement_id,
                    "variant": str(row.variant),
                    "base_role": str(row.base_role),
                    "source_unit_scope": row.source_unit_scope,
                    "expression_language": row.expression_language,
                    "work_id": row.work_id,
                    "currentness_required": row.currentness_required,
                    "amending_work_id": row.amending_work_id,
                    "section_labels": list(row.section_labels),
                }
                for row in requirements
            ],
        },
    )


def fi_original_enactment_source_w3a_primary_v0() -> (
    OriginalEnactmentSourceRequirementSet
):
    """The sibling set. Three ids, one work, no amendment scope."""
    requirements = (
        _requirement(
            REQ_BASE_METADATA,
            OriginalEnactmentRequirementVariant.METADATA,
            BaseSourceRole.METADATA_EXPRESSION,
        ),
        _requirement(
            REQ_BASE_STRUCTURE,
            OriginalEnactmentRequirementVariant.STRUCTURE,
            BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        ),
        _requirement(
            REQ_BASE_PAYLOAD_TEXT,
            OriginalEnactmentRequirementVariant.PAYLOAD_TEXT,
            BaseSourceRole.BODY_TEXT_EXPRESSION,
        ),
    )
    return OriginalEnactmentSourceRequirementSet(
        set_id=ORIGINAL_ENACTMENT_REQUIREMENT_SET_ID,
        requirements=requirements,
        requirement_set_root=requirement_set_root_for(requirements),
    )
