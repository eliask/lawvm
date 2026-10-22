"""Independent checker for pure W3A compiler-source selection."""

from enum import StrEnum

from lawvm.finland.compiler_source_selection.selection import (
    FinlandCompilerSourceSelectionComputation,
    RequirementSelectionTerminal,
    SelectionSetOutcome,
    select_compiler_sources,
)
from lawvm.finland.compiler_source_selection.universe import PinnedCandidateUniverse
from lawvm.substrate.roots import leaf_hash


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
    SELECTED_USE_FIELD_MISMATCH = "selected_use_field_mismatch"
    SELECTED_USE_ROOT_MISMATCH = "selected_use_root_mismatch"


def check_compiler_source_selection(
    universe: PinnedCandidateUniverse,
    computation: FinlandCompilerSourceSelectionComputation,
) -> tuple[SelectionCheckViolation, ...]:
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
        + account.universe_refused_count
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
        row.requirement_id: row for row in expected.account.requirement_rows
    }
    for row in computation.account.requirement_rows:
        expected_row = expected_rows.get(row.requirement_id)
        if expected_row is None or expected_row.terminal is not row.terminal:
            violations.append(SelectionCheckViolation.ROW_TERMINAL_MISMATCH)
        elif (
            expected_row.selected_amendment_id != row.selected_amendment_id
            or expected_row.selected_revision_id != row.selected_revision_id
            or expected_row.content_digest != row.content_digest
        ):
            violations.append(SelectionCheckViolation.ROW_TERMINAL_MISMATCH)

    if expected.outcome is SelectionSetOutcome.PRODUCED:
        if computation.selected_set is None or expected.selected_set is None:
            violations.append(SelectionCheckViolation.SELECTED_SET_ABSENT)
        else:
            if (
                computation.selected_set.selected_set_root
                != expected.selected_set.selected_set_root
            ):
                violations.append(SelectionCheckViolation.SELECTED_SET_ROOT_MISMATCH)
            for use, expected_use in zip(
                computation.selected_set.selected_uses,
                expected.selected_set.selected_uses,
                strict=True,
            ):
                if (
                    use.selected_amendment_id != expected_use.selected_amendment_id
                    or use.selected_revision_id != expected_use.selected_revision_id
                    or use.content_digest != expected_use.content_digest
                    or use.expression_language != expected_use.expression_language
                    or use.work_binding_affected != expected_use.work_binding_affected
                    or use.work_binding_amending != expected_use.work_binding_amending
                ):
                    violations.append(SelectionCheckViolation.SELECTED_USE_FIELD_MISMATCH)
                recomputed = leaf_hash(
                    "fi.w3a.selected_use",
                    {
                        "requirement_id": use.requirement_id,
                        "selected_amendment_id": use.selected_amendment_id,
                        "selected_revision_id": use.selected_revision_id,
                        "content_digest": use.content_digest,
                        "expression_language": use.expression_language,
                        "amending": use.work_binding_amending,
                        "affected": use.work_binding_affected,
                        "policy": "fi_amendment_instruction_w3a_select_exact_revision_v1",
                    },
                )
                if use.selected_use_root != recomputed:
                    violations.append(SelectionCheckViolation.SELECTED_USE_ROOT_MISMATCH)
    elif computation.selected_set is not None:
        violations.append(SelectionCheckViolation.SELECTED_SET_UNEXPECTED)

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
