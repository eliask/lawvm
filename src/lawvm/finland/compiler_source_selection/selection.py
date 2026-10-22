"""Pure total compiler-source selection (Finland W3A step 3).

Selects exact revisions from a supplied ``PinnedCandidateUniverse``. Refuses
when the universe checker reports violations. Does not read bytes or consult
oracle cutoffs.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.compiler_source_selection.check_universe import (
    check_pinned_candidate_universe,
)
from lawvm.finland.compiler_source_selection.requirement import (
    CompilerSourceRequirement,
    CompilerSourceRequirementSet,
)
from lawvm.finland.compiler_source_selection.universe import (
    PinnedCandidateUniverse,
    PinnedUniverseMember,
)
from lawvm.substrate.roots import leaf_hash, set_root


class RequirementSelectionTerminal(StrEnum):
    SELECTED = "CompilerSourceRequirementSelected"
    NO_ELIGIBLE = "CompilerSourceRequirementNoEligible"
    AMBIGUOUS = "CompilerSourceRequirementAmbiguous"
    CONTRADICTED = "CompilerSourceRequirementContradicted"
    UNIVERSE_REFUSED = "CompilerSourceRequirementUniverseRefused"


class SelectionSetOutcome(StrEnum):
    PRODUCED = "CompilerSourceSetProduced"
    WITHHELD = "CompilerSourceSetWithheld"
    UNAVAILABLE = "CompilerSourceSetUnavailable"
    CONTRADICTED = "CompilerSourceSetContradicted"


@dataclass(frozen=True, slots=True)
class FinlandSelectedCompilerSourceUse:
    """One immutable selected use — commits exact revision + content digest."""

    requirement_id: str
    selected_amendment_id: str
    selected_revision_id: str
    content_digest: str
    expression_language: str
    source_unit_scope: str
    role: str
    work_binding_amending: str
    work_binding_affected: str
    selected_use_root: str


@dataclass(frozen=True, slots=True)
class FinlandSelectedCompilerSourceSet:
    profile_id: str
    tip_pin: str
    selected_uses: tuple[FinlandSelectedCompilerSourceUse, ...]
    selection_decision_root: str
    selected_set_root: str


@dataclass(frozen=True, slots=True)
class RequirementSelectionRow:
    requirement_id: str
    terminal: RequirementSelectionTerminal
    eligible_revision_keys: tuple[tuple[str, str, str, str], ...]
    selected_amendment_id: str | None
    selected_revision_id: str | None
    content_digest: str | None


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
    universe_refused_count: int


@dataclass(frozen=True, slots=True)
class FinlandCompilerSourceSelectionComputation:
    requirement_set: CompilerSourceRequirementSet
    universe_population_root: str
    outcome: SelectionSetOutcome
    account: FinlandCompilerSourceSelectionAccount
    selected_set: FinlandSelectedCompilerSourceSet | None


_SELECTION_POLICY_ID = "fi_amendment_instruction_w3a_select_exact_revision_v1"


_SUPPORTED_SOURCE_UNIT_SCOPES = frozenset({"amendment_instruction_xml"})


def _requirement_set_refused(
    requirement_set: CompilerSourceRequirementSet,
) -> bool:
    """Refuse unsupported claim/requirement combinations for the closed v0 profile."""
    claim = requirement_set.claim
    if claim.currentness_required:
        return True
    for requirement in requirement_set.requirements:
        if requirement.source_unit_scope not in _SUPPORTED_SOURCE_UNIT_SCOPES:
            return True
        if requirement.work_binding_affected != claim.affected_work_id:
            return True
        if requirement.work_binding_amending != claim.amending_work_id:
            # v0 profiles declare exactly one amending work on the claim.
            return True
        if requirement.expression_language != "fi":
            return True
        if requirement.role != "amendment_instruction_source":
            return True
    return False


def _use_root(
    requirement: CompilerSourceRequirement,
    member: PinnedUniverseMember,
) -> str:
    return leaf_hash(
        "fi.w3a.selected_use",
        {
            "requirement_id": requirement.requirement_id,
            "selected_amendment_id": member.amendment_id,
            "selected_revision_id": member.revision_id,
            "content_digest": member.content_digest,
            "expression_language": member.expression_language,
            "source_unit_scope": requirement.source_unit_scope,
            "role": requirement.role,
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
                "eligible": [list(k) for k in row.eligible_revision_keys],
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


def _selected_set_root(
    uses: tuple[FinlandSelectedCompilerSourceUse, ...],
    *,
    profile_id: str,
    tip_pin: str,
    universe_population_root: str,
    selection_decision_root: str,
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


def _row_for_requirement(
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
                m.amendment_id,
                m.revision_id,
                m.content_digest,
                m.expression_language,
            )
            for m in eligible
        )
    )
    # Distinct revision commitments including expression — not just amendment ids.
    distinct = {
        (m.revision_id, m.content_digest, m.expression_language) for m in eligible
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


def select_compiler_sources(
    universe: PinnedCandidateUniverse,
) -> FinlandCompilerSourceSelectionComputation:
    """Pure total selection over a supplied pinned universe (no I/O)."""
    requirement_set = universe.requirement_set
    universe_violations = check_pinned_candidate_universe(universe)
    universe_refused = bool(universe_violations) or _requirement_set_refused(
        requirement_set
    )

    rows = tuple(
        _row_for_requirement(universe, requirement, universe_refused=universe_refused)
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
    universe_refused_count = sum(
        1 for row in rows if row.terminal is RequirementSelectionTerminal.UNIVERSE_REFUSED
    )
    declared = len(rows)
    if (
        selected_count
        + no_eligible_count
        + ambiguous_count
        + contradicted_count
        + universe_refused_count
        != declared
    ):
        raise RuntimeError("selection conservation broken before emit")

    decision_root = _decision_root(
        requirement_set.claim.profile_id,
        universe.population_root,
        rows,
    )

    if universe_refused or ambiguous_count or contradicted_count:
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
        members_by_key = {
            (
                m.amendment_id,
                m.revision_id,
                m.content_digest,
                m.expression_language,
            ): m
            for m in universe.members
        }
        for row in rows:
            requirement = req_by_id[row.requirement_id]
            if (
                row.selected_amendment_id is None
                or row.selected_revision_id is None
                or row.content_digest is None
            ):
                raise RuntimeError("SELECTED row missing revision commitment")
            member = members_by_key[
                (
                    row.selected_amendment_id,
                    row.selected_revision_id,
                    row.content_digest,
                    requirement.expression_language,
                )
            ]
            if member.expression_language != requirement.expression_language:
                raise RuntimeError(
                    "selected member expression disagrees with requirement"
                )
            uses.append(
                FinlandSelectedCompilerSourceUse(
                    requirement_id=requirement.requirement_id,
                    selected_amendment_id=member.amendment_id,
                    selected_revision_id=member.revision_id,
                    content_digest=member.content_digest,
                    expression_language=member.expression_language,
                    source_unit_scope=requirement.source_unit_scope,
                    role=requirement.role,
                    work_binding_amending=requirement.work_binding_amending,
                    work_binding_affected=requirement.work_binding_affected,
                    selected_use_root=_use_root(requirement, member),
                )
            )
        use_tuple = tuple(uses)
        selected_set_root = _selected_set_root(
            use_tuple,
            profile_id=requirement_set.claim.profile_id,
            tip_pin=requirement_set.claim.tip_pin,
            universe_population_root=universe.population_root,
            selection_decision_root=decision_root,
        )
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
        universe_refused_count=universe_refused_count,
    )
    return FinlandCompilerSourceSelectionComputation(
        requirement_set=requirement_set,
        universe_population_root=universe.population_root,
        outcome=outcome,
        account=account,
        selected_set=selected_set,
    )
