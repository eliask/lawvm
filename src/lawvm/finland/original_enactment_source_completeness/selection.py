"""Sibling selector. Does not read bytes and does not call the amendment selector."""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.original_enactment_source_completeness.pins import (
    ORIGINAL_ENACTMENT_SCOPE,
    ORIGINAL_ENACTMENT_SELECTION_POLICY_ID,
)
from lawvm.finland.original_enactment_source_completeness.universe import (
    OriginalEnactmentUniverse,
    OriginalEnactmentUniverseMember,
)
from lawvm.substrate.roots import leaf_hash


class OriginalEnactmentSelectionTerminal(StrEnum):
    SELECTED = "CompilerSourceRequirementSelected"
    NO_ELIGIBLE = "CompilerSourceRequirementNoEligible"
    AMBIGUOUS = "CompilerSourceRequirementAmbiguous"
    CONTRADICTED = "CompilerSourceRequirementContradicted"


class OriginalEnactmentSelectionOutcome(StrEnum):
    PRODUCED = "CompilerSourceSetProduced"
    CONTRADICTED = "CompilerSourceSetContradicted"
    UNAVAILABLE = "CompilerSourceSetUnavailable"


@dataclass(frozen=True, slots=True)
class OriginalEnactmentSelectionRow:
    requirement_id: str
    terminal: OriginalEnactmentSelectionTerminal
    revision_id: str | None
    content_digest: str | None


@dataclass(frozen=True, slots=True)
class OriginalEnactmentSelectedUseDraft:
    """Selector output before the base-source use root is sealed."""

    requirement_id: str
    base_role: str
    work_id: str
    revision_id: str
    content_digest: str
    expression_language: str
    source_unit_scope: str


@dataclass(frozen=True, slots=True)
class OriginalEnactmentSelection:
    outcome: OriginalEnactmentSelectionOutcome
    rows: tuple[OriginalEnactmentSelectionRow, ...]
    selected: tuple[OriginalEnactmentSelectedUseDraft, ...]
    selection_root: str


def _eligible(
    universe: OriginalEnactmentUniverse,
    *,
    work_id: str,
    expression_language: str,
) -> tuple[OriginalEnactmentUniverseMember, ...]:
    return tuple(
        member
        for member in universe.members
        if member.work_id == work_id
        and member.expression_language == expression_language
    )


def select_original_enactment_sources(
    universe: OriginalEnactmentUniverse,
) -> OriginalEnactmentSelection:
    """Select the one pinned revision for each of the three requirements."""
    rows: list[OriginalEnactmentSelectionRow] = []
    selected: list[OriginalEnactmentSelectedUseDraft] = []
    for requirement in universe.requirement_set.requirements:
        if requirement.source_unit_scope != ORIGINAL_ENACTMENT_SCOPE:
            rows.append(
                OriginalEnactmentSelectionRow(
                    requirement_id=requirement.requirement_id,
                    terminal=OriginalEnactmentSelectionTerminal.CONTRADICTED,
                    revision_id=None,
                    content_digest=None,
                )
            )
            continue
        eligible = _eligible(
            universe,
            work_id=requirement.work_id,
            expression_language=requirement.expression_language,
        )
        distinct = {
            (member.revision_id, member.content_digest) for member in eligible
        }
        if not eligible:
            rows.append(
                OriginalEnactmentSelectionRow(
                    requirement_id=requirement.requirement_id,
                    terminal=OriginalEnactmentSelectionTerminal.NO_ELIGIBLE,
                    revision_id=None,
                    content_digest=None,
                )
            )
            continue
        if len(distinct) != 1:
            rows.append(
                OriginalEnactmentSelectionRow(
                    requirement_id=requirement.requirement_id,
                    terminal=OriginalEnactmentSelectionTerminal.AMBIGUOUS,
                    revision_id=None,
                    content_digest=None,
                )
            )
            continue
        member = eligible[0]
        rows.append(
            OriginalEnactmentSelectionRow(
                requirement_id=requirement.requirement_id,
                terminal=OriginalEnactmentSelectionTerminal.SELECTED,
                revision_id=member.revision_id,
                content_digest=member.content_digest,
            )
        )
        selected.append(
            OriginalEnactmentSelectedUseDraft(
                requirement_id=requirement.requirement_id,
                base_role=str(requirement.base_role),
                work_id=member.work_id,
                revision_id=member.revision_id,
                content_digest=member.content_digest,
                expression_language=member.expression_language,
                source_unit_scope=requirement.source_unit_scope,
            )
        )
    row_tuple = tuple(rows)
    if (
        len(selected) == len(row_tuple)
        and all(
            row.terminal is OriginalEnactmentSelectionTerminal.SELECTED
            for row in row_tuple
        )
    ):
        outcome = OriginalEnactmentSelectionOutcome.PRODUCED
    elif any(
        row.terminal is OriginalEnactmentSelectionTerminal.NO_ELIGIBLE
        for row in row_tuple
    ):
        outcome = OriginalEnactmentSelectionOutcome.UNAVAILABLE
    else:
        outcome = OriginalEnactmentSelectionOutcome.CONTRADICTED
    return OriginalEnactmentSelection(
        outcome=outcome,
        rows=row_tuple,
        selected=tuple(selected) if outcome is OriginalEnactmentSelectionOutcome.PRODUCED else (),
        selection_root=leaf_hash(
            "fi.j4.original_enactment.selection",
            {
                "policy": ORIGINAL_ENACTMENT_SELECTION_POLICY_ID,
                "population_root": universe.population_root,
                "rows": [
                    {
                        "requirement_id": row.requirement_id,
                        "terminal": str(row.terminal),
                        "revision_id": row.revision_id,
                        "content_digest": row.content_digest,
                    }
                    for row in row_tuple
                ],
            },
        ),
    )
