"""Independent checker for pure W3A compiler-source selection.

Recomputes dispositions and roots from the supplied universe + computation.
Does not rebuild the universe, read bytes, or consult amendment_selection.
"""

from enum import StrEnum

from lawvm.finland.compiler_source_selection.selection import (
    FinlandCompilerSourceSelectionComputation,
    RequirementSelectionTerminal,
    SelectionSetOutcome,
    select_compiler_sources,
)
from lawvm.finland.compiler_source_selection.universe import PinnedCandidateUniverse


class SelectionCheckViolation(StrEnum):
    UNIVERSE_ROOT_MISMATCH = "universe_root_mismatch"
    REQUIREMENT_SET_MISMATCH = "requirement_set_mismatch"
    CONSERVATION_BROKEN = "conservation_broken"
    OUTCOME_MISMATCH = "outcome_mismatch"
    DECISION_ROOT_MISMATCH = "decision_root_mismatch"
    SELECTED_SET_ROOT_MISMATCH = "selected_set_root_mismatch"
    SELECTED_SET_ABSENT = "selected_set_absent"
    SELECTED_SET_UNEXPECTED = "selected_set_unexpected"
    ROW_TERMINAL_MISMATCH = "row_terminal_mismatch"


def check_compiler_source_selection(
    universe: PinnedCandidateUniverse,
    computation: FinlandCompilerSourceSelectionComputation,
) -> tuple[SelectionCheckViolation, ...]:
    """Return violations against an independent recomputation."""
    violations: list[SelectionCheckViolation] = []

    if computation.universe_population_root != universe.population_root:
        violations.append(SelectionCheckViolation.UNIVERSE_ROOT_MISMATCH)
    if computation.requirement_set != universe.requirement_set:
        violations.append(SelectionCheckViolation.REQUIREMENT_SET_MISMATCH)

    account = computation.account
    if (
        account.selected_count
        + account.no_eligible_count
        + account.ambiguous_count
        + account.contradicted_count
        != account.declared_requirement_count
    ):
        violations.append(SelectionCheckViolation.CONSERVATION_BROKEN)

    expected = select_compiler_sources(universe)
    if expected.outcome is not computation.outcome:
        violations.append(SelectionCheckViolation.OUTCOME_MISMATCH)
    if (
        expected.account.selection_decision_root
        != computation.account.selection_decision_root
    ):
        violations.append(SelectionCheckViolation.DECISION_ROOT_MISMATCH)

    expected_rows = {
        row.requirement_id: row.terminal for row in expected.account.requirement_rows
    }
    for row in computation.account.requirement_rows:
        if expected_rows.get(row.requirement_id) is not row.terminal:
            violations.append(SelectionCheckViolation.ROW_TERMINAL_MISMATCH)

    if expected.outcome is SelectionSetOutcome.PRODUCED:
        if computation.selected_set is None or expected.selected_set is None:
            violations.append(SelectionCheckViolation.SELECTED_SET_ABSENT)
        elif (
            computation.selected_set.selected_set_root
            != expected.selected_set.selected_set_root
        ):
            violations.append(SelectionCheckViolation.SELECTED_SET_ROOT_MISMATCH)
        elif (
            computation.account.selected_set_root
            != expected.selected_set.selected_set_root
        ):
            violations.append(SelectionCheckViolation.SELECTED_SET_ROOT_MISMATCH)
    elif computation.selected_set is not None:
        violations.append(SelectionCheckViolation.SELECTED_SET_UNEXPECTED)

    # Every SELECTED row must name the amending work id for this v0 policy.
    for row in computation.account.requirement_rows:
        if row.terminal is not RequirementSelectionTerminal.SELECTED:
            continue
        req = next(
            r
            for r in computation.requirement_set.requirements
            if r.requirement_id == row.requirement_id
        )
        if row.selected_amendment_id != req.work_binding_amending:
            violations.append(SelectionCheckViolation.ROW_TERMINAL_MISMATCH)

    return tuple(dict.fromkeys(violations))
