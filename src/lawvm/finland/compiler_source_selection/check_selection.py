"""Independent checker for pure W3A compiler-source selection."""

from enum import StrEnum

from lawvm.finland.compiler_source_selection.selection import (
    FinlandCompilerSourceSelectionComputation,
    RequirementSelectionTerminal,
    SelectionSetOutcome,
    select_compiler_sources,
)
from lawvm.finland.compiler_source_selection.universe import PinnedCandidateUniverse
from lawvm.substrate.roots import leaf_hash, set_root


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
    ROW_POPULATION_MISMATCH = "row_population_mismatch"
    COUNT_FIELD_MISMATCH = "count_field_mismatch"
    SELECTED_USE_FIELD_MISMATCH = "selected_use_field_mismatch"
    SELECTED_USE_ROOT_MISMATCH = "selected_use_root_mismatch"
    SELECTED_USE_EXPRESSION_MISMATCH = "selected_use_expression_mismatch"
    EMPTY_SELECTED_USES = "empty_selected_uses"
    SELECTED_SET_PROFILE_MISMATCH = "selected_set_profile_mismatch"
    SELECTED_SET_TIP_MISMATCH = "selected_set_tip_mismatch"
    SELECTED_SET_DECISION_MISMATCH = "selected_set_decision_mismatch"
    ACCOUNT_SET_ROOT_MISMATCH = "account_set_root_mismatch"
    REQUIREMENT_CLAIM_MISMATCH = "requirement_claim_mismatch"


_SELECTION_POLICY_ID = "fi_amendment_instruction_w3a_select_exact_revision_v1"


def _recomputed_selected_set_root(
    *,
    profile_id: str,
    tip_pin: str,
    universe_population_root: str,
    selection_decision_root: str,
    uses: tuple,
) -> str:
    use_set = set_root(
        "fi.w3a.selected_set.uses",
        (use.selected_use_root for use in uses),
    )
    return leaf_hash(
        "fi.w3a.selected_set",
        {
            "profile_id": profile_id,
            "tip_pin": tip_pin,
            "universe_population_root": universe_population_root,
            "selection_decision_root": selection_decision_root,
            "uses_root": use_set,
            "policy": _SELECTION_POLICY_ID,
        },
    )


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
    declared_ids = [r.requirement_id for r in computation.requirement_set.requirements]
    row_ids = [row.requirement_id for row in account.requirement_rows]
    if row_ids != declared_ids or len(row_ids) != len(set(row_ids)):
        violations.append(SelectionCheckViolation.ROW_POPULATION_MISMATCH)

    selected_count = sum(
        1
        for row in account.requirement_rows
        if row.terminal is RequirementSelectionTerminal.SELECTED
    )
    no_eligible_count = sum(
        1
        for row in account.requirement_rows
        if row.terminal is RequirementSelectionTerminal.NO_ELIGIBLE
    )
    ambiguous_count = sum(
        1
        for row in account.requirement_rows
        if row.terminal is RequirementSelectionTerminal.AMBIGUOUS
    )
    contradicted_count = sum(
        1
        for row in account.requirement_rows
        if row.terminal is RequirementSelectionTerminal.CONTRADICTED
    )
    universe_refused_count = sum(
        1
        for row in account.requirement_rows
        if row.terminal is RequirementSelectionTerminal.UNIVERSE_REFUSED
    )
    if (
        selected_count
        + no_eligible_count
        + ambiguous_count
        + contradicted_count
        + universe_refused_count
        != account.declared_requirement_count
    ):
        violations.append(SelectionCheckViolation.CONSERVATION_BROKEN)
    if (
        account.selected_count != selected_count
        or account.no_eligible_count != no_eligible_count
        or account.ambiguous_count != ambiguous_count
        or account.contradicted_count != contradicted_count
        or account.universe_refused_count != universe_refused_count
        or account.declared_requirement_count != len(account.requirement_rows)
    ):
        violations.append(SelectionCheckViolation.COUNT_FIELD_MISMATCH)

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
            or expected_row.eligible_revision_keys != row.eligible_revision_keys
        ):
            violations.append(SelectionCheckViolation.ROW_TERMINAL_MISMATCH)

    if expected.outcome is SelectionSetOutcome.PRODUCED:
        if computation.selected_set is None or expected.selected_set is None:
            violations.append(SelectionCheckViolation.SELECTED_SET_ABSENT)
        elif not computation.selected_set.selected_uses:
            violations.append(SelectionCheckViolation.EMPTY_SELECTED_USES)
        else:
            claim = computation.requirement_set.claim
            selected_set = computation.selected_set
            if selected_set.profile_id != claim.profile_id:
                violations.append(SelectionCheckViolation.SELECTED_SET_PROFILE_MISMATCH)
            if selected_set.tip_pin != claim.tip_pin:
                violations.append(SelectionCheckViolation.SELECTED_SET_TIP_MISMATCH)
            if (
                selected_set.selection_decision_root
                != account.selection_decision_root
            ):
                violations.append(SelectionCheckViolation.SELECTED_SET_DECISION_MISMATCH)
            if account.selected_set_root != selected_set.selected_set_root:
                violations.append(SelectionCheckViolation.ACCOUNT_SET_ROOT_MISMATCH)
            recomputed_set_root = _recomputed_selected_set_root(
                profile_id=selected_set.profile_id,
                tip_pin=selected_set.tip_pin,
                universe_population_root=computation.universe_population_root,
                selection_decision_root=selected_set.selection_decision_root,
                uses=selected_set.selected_uses,
            )
            if selected_set.selected_set_root != recomputed_set_root:
                violations.append(SelectionCheckViolation.SELECTED_SET_ROOT_MISMATCH)
            if (
                selected_set.selected_set_root
                != expected.selected_set.selected_set_root
            ):
                violations.append(SelectionCheckViolation.SELECTED_SET_ROOT_MISMATCH)
            if len(selected_set.selected_uses) != len(expected.selected_set.selected_uses):
                violations.append(SelectionCheckViolation.SELECTED_USE_FIELD_MISMATCH)
            else:
                for use, expected_use in zip(
                    selected_set.selected_uses,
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
                        or use.requirement_id != expected_use.requirement_id
                    ):
                        violations.append(
                            SelectionCheckViolation.SELECTED_USE_FIELD_MISMATCH
                        )
                    req = next(
                        (
                            r
                            for r in computation.requirement_set.requirements
                            if r.requirement_id == use.requirement_id
                        ),
                        None,
                    )
                    if req is None or use.expression_language != req.expression_language:
                        violations.append(
                            SelectionCheckViolation.SELECTED_USE_EXPRESSION_MISMATCH
                        )
                    if (
                        req is not None
                        and (
                            req.work_binding_affected != claim.affected_work_id
                            or req.work_binding_amending != claim.amending_work_id
                        )
                    ):
                        violations.append(
                            SelectionCheckViolation.REQUIREMENT_CLAIM_MISMATCH
                        )
                    recomputed = leaf_hash(
                        "fi.w3a.selected_use",
                        {
                            "requirement_id": use.requirement_id,
                            "selected_amendment_id": use.selected_amendment_id,
                            "selected_revision_id": use.selected_revision_id,
                            "content_digest": use.content_digest,
                            "expression_language": use.expression_language,
                            "source_unit_scope": use.source_unit_scope,
                            "role": use.role,
                            "amending": use.work_binding_amending,
                            "affected": use.work_binding_affected,
                            "policy": _SELECTION_POLICY_ID,
                        },
                    )
                    if req is not None and (
                        use.source_unit_scope != req.source_unit_scope
                        or use.role != req.role
                    ):
                        violations.append(
                            SelectionCheckViolation.SELECTED_USE_FIELD_MISMATCH
                        )
                    if use.selected_use_root != recomputed:
                        violations.append(
                            SelectionCheckViolation.SELECTED_USE_ROOT_MISMATCH
                        )
    elif computation.selected_set is not None:
        violations.append(SelectionCheckViolation.SELECTED_SET_UNEXPECTED)
    elif account.selected_set_root is not None:
        violations.append(SelectionCheckViolation.ACCOUNT_SET_ROOT_MISMATCH)

    for row in computation.account.requirement_rows:
        if row.terminal is not RequirementSelectionTerminal.SELECTED:
            continue
        req = next(
            (
                r
                for r in computation.requirement_set.requirements
                if r.requirement_id == row.requirement_id
            ),
            None,
        )
        if req is None or row.selected_amendment_id != req.work_binding_amending:
            violations.append(SelectionCheckViolation.ROW_TERMINAL_MISMATCH)

    return tuple(dict.fromkeys(violations))
