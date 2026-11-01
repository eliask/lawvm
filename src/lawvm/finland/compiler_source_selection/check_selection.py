"""Independent checker for pure W3A compiler-source selection."""

from enum import StrEnum

from lawvm.finland.compiler_source_selection.check_universe import (
    check_pinned_candidate_universe,
)
from lawvm.finland.compiler_source_selection.requirement import (
    CompilerSourceRequirement,
    CompilerSourceRequirementSet,
)
from lawvm.finland.compiler_source_selection.selection import (
    FinlandCompilerSourceSelectionComputation,
    RequirementSelectionRow,
    RequirementSelectionTerminal,
    SelectionSetOutcome,
)
from lawvm.finland.compiler_source_selection.universe import (
    PinnedCandidateUniverse,
    PinnedUniverseMember,
)
from lawvm.substrate.roots import RootError, leaf_hash, set_root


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

_SUPPORTED_SOURCE_UNIT_SCOPES = frozenset({"amendment_instruction_xml"})

_NON_SELECTING_TERMINALS = (
    RequirementSelectionTerminal.NO_ELIGIBLE,
    RequirementSelectionTerminal.AMBIGUOUS,
    RequirementSelectionTerminal.CONTRADICTED,
    RequirementSelectionTerminal.UNIVERSE_REFUSED,
)


def _unique_eligible_commitment(
    universe: PinnedCandidateUniverse,
    requirement: CompilerSourceRequirement,
) -> tuple[str, str, str] | None:
    """One eligible ``(amendment_id, revision_id, content_digest)``, or None.

    A universe member is eligible when its amendment id and expression language
    are the requirement's. Repeated observations of that same revision
    commitment are one candidate. None means no eligible candidate or more
    than one. This is not ``select_compiler_sources``.
    """
    commitments = {
        (member.amendment_id, member.revision_id, member.content_digest)
        for member in universe.members
        if member.amendment_id == requirement.work_binding_amending
        and member.expression_language == requirement.expression_language
    }
    if len(commitments) != 1:
        return None
    return next(iter(commitments))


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


def _relation_refused(requirement_set: CompilerSourceRequirementSet) -> bool:
    """Unsupported claim/requirement relation for the closed v0 profile.

    This is the checker's own predicate. It does not call
    ``select_compiler_sources``.
    """
    claim = requirement_set.claim
    if claim.currentness_required:
        return True
    for requirement in requirement_set.requirements:
        if requirement.source_unit_scope not in _SUPPORTED_SOURCE_UNIT_SCOPES:
            return True
        if requirement.work_binding_affected != claim.affected_work_id:
            return True
        if requirement.work_binding_amending != claim.amending_work_id:
            return True
        if requirement.expression_language != "fi":
            return True
        if requirement.role != "amendment_instruction_source":
            return True
    return False


def _eligible_members(
    universe: PinnedCandidateUniverse,
    requirement: CompilerSourceRequirement,
) -> tuple[PinnedUniverseMember, ...]:
    return tuple(
        member
        for member in universe.members
        if member.amendment_id == requirement.work_binding_amending
        and member.expression_language == requirement.expression_language
    )


def _expected_row(
    universe: PinnedCandidateUniverse,
    requirement: CompilerSourceRequirement,
    *,
    universe_refused: bool,
) -> RequirementSelectionRow:
    if universe_refused:
        return RequirementSelectionRow(
            requirement_id=requirement.requirement_id,
            terminal=RequirementSelectionTerminal.UNIVERSE_REFUSED,
            eligible_revision_keys=(),
            selected_amendment_id=None,
            selected_revision_id=None,
            content_digest=None,
        )
    eligible = _eligible_members(universe, requirement)
    keys = tuple(
        sorted(
            (
                member.amendment_id,
                member.revision_id,
                member.content_digest,
                member.expression_language,
            )
            for member in eligible
        )
    )
    distinct = {
        (member.revision_id, member.content_digest, member.expression_language)
        for member in eligible
    }
    if len(eligible) == 0:
        return RequirementSelectionRow(
            requirement_id=requirement.requirement_id,
            terminal=RequirementSelectionTerminal.NO_ELIGIBLE,
            eligible_revision_keys=keys,
            selected_amendment_id=None,
            selected_revision_id=None,
            content_digest=None,
        )
    if len(distinct) > 1:
        return RequirementSelectionRow(
            requirement_id=requirement.requirement_id,
            terminal=RequirementSelectionTerminal.AMBIGUOUS,
            eligible_revision_keys=keys,
            selected_amendment_id=None,
            selected_revision_id=None,
            content_digest=None,
        )
    chosen = eligible[0]
    return RequirementSelectionRow(
        requirement_id=requirement.requirement_id,
        terminal=RequirementSelectionTerminal.SELECTED,
        eligible_revision_keys=keys,
        selected_amendment_id=chosen.amendment_id,
        selected_revision_id=chosen.revision_id,
        content_digest=chosen.content_digest,
    )


def _selection_decision_root(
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
                "eligible": [list(key) for key in row.eligible_revision_keys],
                "selected_amendment_id": row.selected_amendment_id,
                "selected_revision_id": row.selected_revision_id,
                "content_digest": row.content_digest,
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


def _outcome_for_rows(
    rows: tuple[RequirementSelectionRow, ...],
    *,
    universe_refused: bool,
) -> SelectionSetOutcome:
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
    if universe_refused or ambiguous_count or contradicted_count:
        return SelectionSetOutcome.CONTRADICTED
    if no_eligible_count:
        return SelectionSetOutcome.UNAVAILABLE
    if selected_count == len(rows):
        return SelectionSetOutcome.PRODUCED
    return SelectionSetOutcome.WITHHELD


def _row_disagrees(
    candidate: RequirementSelectionRow,
    expected: RequirementSelectionRow,
    violations: list[SelectionCheckViolation],
) -> None:
    if (
        candidate.terminal is not expected.terminal
        or candidate.selected_amendment_id != expected.selected_amendment_id
        or candidate.selected_revision_id != expected.selected_revision_id
        or candidate.content_digest != expected.content_digest
    ):
        violations.append(SelectionCheckViolation.ROW_TERMINAL_MISMATCH)
    if candidate.eligible_revision_keys != expected.eligible_revision_keys:
        violations.append(SelectionCheckViolation.ROW_POPULATION_MISMATCH)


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

    requirements_by_id = {
        requirement.requirement_id: requirement
        for requirement in universe.requirement_set.requirements
    }
    universe_refused = bool(check_pinned_candidate_universe(universe)) or (
        _relation_refused(universe.requirement_set)
    )
    expected_rows = tuple(
        _expected_row(universe, requirement, universe_refused=universe_refused)
        for requirement in universe.requirement_set.requirements
    )
    expected_by_id = {row.requirement_id: row for row in expected_rows}
    if [row.requirement_id for row in account.requirement_rows] == [
        row.requirement_id for row in expected_rows
    ]:
        for candidate, expected in zip(
            account.requirement_rows, expected_rows, strict=True
        ):
            _row_disagrees(candidate, expected, violations)
    else:
        for candidate in account.requirement_rows:
            expected = expected_by_id.get(candidate.requirement_id)
            if expected is not None:
                _row_disagrees(candidate, expected, violations)
    expected_decision = _selection_decision_root(
        universe.requirement_set.claim.profile_id,
        universe.population_root,
        expected_rows,
    )
    if account.selection_decision_root != expected_decision:
        violations.append(SelectionCheckViolation.DECISION_ROOT_MISMATCH)
    expected_outcome = _outcome_for_rows(
        expected_rows, universe_refused=universe_refused
    )
    if computation.outcome is not expected_outcome:
        violations.append(SelectionCheckViolation.OUTCOME_MISMATCH)
    selected_ids = [
        row.requirement_id
        for row in expected_rows
        if row.terminal is RequirementSelectionTerminal.SELECTED
    ]

    if computation.outcome is SelectionSetOutcome.PRODUCED:
        if computation.selected_set is None:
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
            use_ids = [use.requirement_id for use in selected_set.selected_uses]
            use_roots = [use.selected_use_root for use in selected_set.selected_uses]
            if use_ids != selected_ids or len(use_roots) != len(set(use_roots)):
                violations.append(SelectionCheckViolation.ROW_POPULATION_MISMATCH)
            try:
                recomputed_set_root = _recomputed_selected_set_root(
                    profile_id=selected_set.profile_id,
                    tip_pin=selected_set.tip_pin,
                    universe_population_root=computation.universe_population_root,
                    selection_decision_root=selected_set.selection_decision_root,
                    uses=selected_set.selected_uses,
                )
            except RootError:
                violations.append(SelectionCheckViolation.SELECTED_SET_ROOT_MISMATCH)
            else:
                if selected_set.selected_set_root != recomputed_set_root:
                    violations.append(
                        SelectionCheckViolation.SELECTED_SET_ROOT_MISMATCH
                    )
            for use in selected_set.selected_uses:
                req = requirements_by_id.get(use.requirement_id)
                if req is None or use.expression_language != req.expression_language:
                    violations.append(
                        SelectionCheckViolation.SELECTED_USE_EXPRESSION_MISMATCH
                    )
                if req is not None and (
                    req.work_binding_affected != claim.affected_work_id
                    or req.work_binding_amending != claim.amending_work_id
                ):
                    violations.append(
                        SelectionCheckViolation.REQUIREMENT_CLAIM_MISMATCH
                    )
                if req is not None and (
                    use.source_unit_scope != req.source_unit_scope
                    or use.role != req.role
                    or use.work_binding_amending != req.work_binding_amending
                    or use.work_binding_affected != req.work_binding_affected
                ):
                    violations.append(
                        SelectionCheckViolation.SELECTED_USE_FIELD_MISMATCH
                    )
                commitment = (
                    _unique_eligible_commitment(universe, req)
                    if req is not None
                    else None
                )
                if commitment != (
                    use.selected_amendment_id,
                    use.selected_revision_id,
                    use.content_digest,
                ):
                    violations.append(
                        SelectionCheckViolation.SELECTED_USE_FIELD_MISMATCH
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
                if use.selected_use_root != recomputed:
                    violations.append(
                        SelectionCheckViolation.SELECTED_USE_ROOT_MISMATCH
                    )
    elif computation.selected_set is not None:
        violations.append(SelectionCheckViolation.SELECTED_SET_UNEXPECTED)
    elif account.selected_set_root is not None:
        violations.append(SelectionCheckViolation.ACCOUNT_SET_ROOT_MISMATCH)
    elif expected_outcome is SelectionSetOutcome.PRODUCED:
        violations.append(SelectionCheckViolation.SELECTED_SET_ABSENT)

    for row in computation.account.requirement_rows:
        if row.terminal in _NON_SELECTING_TERMINALS:
            if (
                row.selected_amendment_id is not None
                or row.selected_revision_id is not None
                or row.content_digest is not None
            ):
                violations.append(SelectionCheckViolation.ROW_TERMINAL_MISMATCH)
            continue
        req = requirements_by_id.get(row.requirement_id)
        commitment = (
            _unique_eligible_commitment(universe, req) if req is not None else None
        )
        if commitment != (
            row.selected_amendment_id,
            row.selected_revision_id,
            row.content_digest,
        ):
            violations.append(SelectionCheckViolation.ROW_TERMINAL_MISMATCH)

    return tuple(dict.fromkeys(violations))
