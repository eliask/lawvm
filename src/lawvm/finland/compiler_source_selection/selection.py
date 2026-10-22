"""Pure total compiler-source selection (Finland W3A step 3).

Selects from a supplied ``PinnedCandidateUniverse`` without reading bytes,
calling ``select_applicable_amendments``, or consulting oracle cutoffs.
See ``notes/LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md`` §10–11 and §21 step 3.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.compiler_source_selection.requirement import (
    CompilerSourceRequirement,
    CompilerSourceRequirementSet,
)
from lawvm.finland.compiler_source_selection.universe import PinnedCandidateUniverse
from lawvm.substrate.roots import leaf_hash, set_root


class RequirementSelectionTerminal(StrEnum):
    SELECTED = "CompilerSourceRequirementSelected"
    NO_ELIGIBLE = "CompilerSourceRequirementNoEligible"
    AMBIGUOUS = "CompilerSourceRequirementAmbiguous"
    CONTRADICTED = "CompilerSourceRequirementContradicted"


class SelectionSetOutcome(StrEnum):
    PRODUCED = "CompilerSourceSetProduced"
    WITHHELD = "CompilerSourceSetWithheld"
    UNAVAILABLE = "CompilerSourceSetUnavailable"
    CONTRADICTED = "CompilerSourceSetContradicted"


@dataclass(frozen=True, slots=True)
class FinlandSelectedCompilerSourceUse:
    """One immutable selected use — no bytes, handles, or parser objects."""

    requirement_id: str
    selected_amendment_id: str
    work_binding_amending: str
    work_binding_affected: str
    selected_use_root: str


@dataclass(frozen=True, slots=True)
class FinlandSelectedCompilerSourceSet:
    """Positive selected set for one compilation claim."""

    profile_id: str
    tip_pin: str
    selected_uses: tuple[FinlandSelectedCompilerSourceUse, ...]
    selection_decision_root: str
    selected_set_root: str


@dataclass(frozen=True, slots=True)
class RequirementSelectionRow:
    requirement_id: str
    terminal: RequirementSelectionTerminal
    eligible_amendment_ids: tuple[str, ...]
    selected_amendment_id: str | None


@dataclass(frozen=True, slots=True)
class FinlandCompilerSourceSelectionAccount:
    requirement_rows: tuple[RequirementSelectionRow, ...]
    selection_decision_root: str
    selected_set_root: str | None
    declared_requirement_count: int
    selected_count: int
    no_eligible_count: int
    ambiguous_count: int
    contradicted_count: int


@dataclass(frozen=True, slots=True)
class FinlandCompilerSourceSelectionComputation:
    requirement_set: CompilerSourceRequirementSet
    universe_population_root: str
    outcome: SelectionSetOutcome
    account: FinlandCompilerSourceSelectionAccount
    selected_set: FinlandSelectedCompilerSourceSet | None


_SELECTION_POLICY_ID = "fi_amendment_instruction_w3a_select_amending_member_v0"


def _use_root(
    requirement: CompilerSourceRequirement,
    selected_amendment_id: str,
) -> str:
    return leaf_hash(
        "fi.w3a.selected_use",
        {
            "requirement_id": requirement.requirement_id,
            "selected_amendment_id": selected_amendment_id,
            "amending": requirement.work_binding_amending,
            "affected": requirement.work_binding_affected,
            "policy": _SELECTION_POLICY_ID,
        },
    )


def _decision_root(
    claim_profile_id: str,
    universe_population_root: str,
    rows: tuple[RequirementSelectionRow, ...],
) -> str:
    row_leaves = [
        leaf_hash(
            "fi.w3a.requirement_row",
            {
                "requirement_id": row.requirement_id,
                "terminal": str(row.terminal),
                "eligible": list(row.eligible_amendment_ids),
                "selected": row.selected_amendment_id,
            },
        )
        for row in rows
    ]
    return leaf_hash(
        "fi.w3a.selection_decision",
        {
            "profile_id": claim_profile_id,
            "universe_population_root": universe_population_root,
            "policy": _SELECTION_POLICY_ID,
            "rows": row_leaves,
        },
    )


def _selected_set_root(uses: tuple[FinlandSelectedCompilerSourceUse, ...]) -> str:
    return set_root(
        "fi.w3a.selected_set",
        (use.selected_use_root for use in uses),
    )


def _eligible_ids_for_requirement(
    universe: PinnedCandidateUniverse,
    requirement: CompilerSourceRequirement,
) -> tuple[str, ...]:
    """Eligible = universe members whose amendment_id matches amending work.

    Archive presence does not decide selection; unreadability is a later read
    terminal (spec §9–10).
    """
    return tuple(
        sorted(
            {
                member.amendment_id
                for member in universe.members
                if member.amendment_id == requirement.work_binding_amending
            }
        )
    )


def _row_for_requirement(
    universe: PinnedCandidateUniverse,
    requirement: CompilerSourceRequirement,
) -> RequirementSelectionRow:
    eligible = _eligible_ids_for_requirement(universe, requirement)
    if len(eligible) == 0:
        return RequirementSelectionRow(
            requirement_id=requirement.requirement_id,
            terminal=RequirementSelectionTerminal.NO_ELIGIBLE,
            eligible_amendment_ids=(),
            selected_amendment_id=None,
        )
    if len(eligible) > 1:
        return RequirementSelectionRow(
            requirement_id=requirement.requirement_id,
            terminal=RequirementSelectionTerminal.AMBIGUOUS,
            eligible_amendment_ids=eligible,
            selected_amendment_id=None,
        )
    return RequirementSelectionRow(
        requirement_id=requirement.requirement_id,
        terminal=RequirementSelectionTerminal.SELECTED,
        eligible_amendment_ids=eligible,
        selected_amendment_id=eligible[0],
    )


def select_compiler_sources(
    universe: PinnedCandidateUniverse,
) -> FinlandCompilerSourceSelectionComputation:
    """Pure total selection over a supplied pinned universe (no I/O)."""
    requirement_set = universe.requirement_set

    rows = tuple(
        _row_for_requirement(universe, requirement)
        for requirement in requirement_set.requirements
    )
    selected_count = sum(
        1 for row in rows if row.terminal is RequirementSelectionTerminal.SELECTED
    )
    no_eligible_count = sum(
        1 for row in rows if row.terminal is RequirementSelectionTerminal.NO_ELIGIBLE
    )
    ambiguous_count = sum(
        1 for row in rows if row.terminal is RequirementSelectionTerminal.AMBIGUOUS
    )
    contradicted_count = sum(
        1 for row in rows if row.terminal is RequirementSelectionTerminal.CONTRADICTED
    )
    declared = len(rows)
    if (
        selected_count
        + no_eligible_count
        + ambiguous_count
        + contradicted_count
        != declared
    ):
        raise RuntimeError("selection conservation broken before emit")

    decision_root = _decision_root(
        requirement_set.claim.profile_id,
        universe.population_root,
        rows,
    )

    if ambiguous_count or contradicted_count:
        outcome = SelectionSetOutcome.CONTRADICTED
        selected_set = None
        selected_set_root: str | None = None
    elif no_eligible_count:
        outcome = SelectionSetOutcome.UNAVAILABLE
        selected_set = None
        selected_set_root = None
    elif selected_count == declared:
        uses: list[FinlandSelectedCompilerSourceUse] = []
        req_by_id = {r.requirement_id: r for r in requirement_set.requirements}
        for row in rows:
            requirement = req_by_id[row.requirement_id]
            selected_id = row.selected_amendment_id
            if selected_id is None:
                raise RuntimeError("SELECTED row missing selected_amendment_id")
            uses.append(
                FinlandSelectedCompilerSourceUse(
                    requirement_id=requirement.requirement_id,
                    selected_amendment_id=selected_id,
                    work_binding_amending=requirement.work_binding_amending,
                    work_binding_affected=requirement.work_binding_affected,
                    selected_use_root=_use_root(requirement, selected_id),
                )
            )
        use_tuple = tuple(uses)
        selected_set_root = _selected_set_root(use_tuple)
        selected_set = FinlandSelectedCompilerSourceSet(
            profile_id=requirement_set.claim.profile_id,
            tip_pin=requirement_set.claim.tip_pin,
            selected_uses=use_tuple,
            selection_decision_root=decision_root,
            selected_set_root=selected_set_root,
        )
        outcome = SelectionSetOutcome.PRODUCED
    else:
        outcome = SelectionSetOutcome.WITHHELD
        selected_set = None
        selected_set_root = None

    account = FinlandCompilerSourceSelectionAccount(
        requirement_rows=rows,
        selection_decision_root=decision_root,
        selected_set_root=selected_set_root,
        declared_requirement_count=declared,
        selected_count=selected_count,
        no_eligible_count=no_eligible_count,
        ambiguous_count=ambiguous_count,
        contradicted_count=contradicted_count,
    )
    return FinlandCompilerSourceSelectionComputation(
        requirement_set=requirement_set,
        universe_population_root=universe.population_root,
        outcome=outcome,
        account=account,
        selected_set=selected_set,
    )
