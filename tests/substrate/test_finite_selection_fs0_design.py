"""Bounded, design-only fixtures for the FS0 finite-selection packet.

FS0 is deliberately useful before A5 without becoming a second selector.  The
fixtures below model only the future question slots, owner obligations, lane
taxonomy, and fail-closed negative cases.  They do not import or call the
production selector, resolver, replay writer, or public-claim path, and they
contain no exact A5 subject or target.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class _FS0Slot(StrEnum):
    """Opaque future instantiation slots, not legal identifiers."""

    SINGLETON_1 = "A5_SINGLETON_SLOT_1"
    SINGLETON_2 = "A5_SINGLETON_SLOT_2"


class _FS0OwnerRole(StrEnum):
    QUESTION_SURFACE = "question_surface"
    POPULATION = "lower_level_population"
    CANDIDATE_PARTITION = "candidate_partition"
    POLICY = "policy"
    SELECTED_RESULT = "selected_result"
    CHECKER = "integrity_checker"


class _FS0Lane(StrEnum):
    """Complete FS0 candidate-lane vocabulary; not a production enum."""

    PERMANENT = "permanent"
    TEMPORARY_OVERLAY = "temporary/overlay"
    TOMBSTONE = "tombstone"
    NOT_COMMENCED = "not-commenced"
    EXPIRED = "expired"
    SCOPE_INELIGIBLE = "scope-ineligible"
    UNSUPPORTED = "unsupported"
    AMBIGUOUS = "ambiguous"
    RESIDUAL = "residual"


class _FS0NegativeCase(StrEnum):
    MISSING_OR_SURPLUS_FACTS = "missing_or_surplus_facts"
    MISSING_OR_SURPLUS_CELLS = "missing_or_surplus_cells"
    EMPTY_UNCLOSED_POPULATION = "empty_unclosed_population"
    DUPLICATE_CELLS = "duplicate_cells"
    FOREIGN_TARGET_OR_CONTEXT = "foreign_target_or_context"
    SELECTED_INELIGIBLE_OR_FOREIGN_CANDIDATE = (
        "selected_ineligible_or_foreign_candidate"
    )
    EQUAL_RANK_AMBIGUITY = "equal_rank_ambiguity"
    UNRESOLVED_BOUNDARY = "unresolved_boundary"
    SELECTOR_DERIVED_EXPECTED_TABLE = "selector_derived_expected_table"


class _FS0NegativeDisposition(StrEnum):
    REJECTED = "rejected"
    BLOCKED = "blocked"
    NOT_COMPUTED = "not_computed"


@dataclass(frozen=True, slots=True)
class _FS0QuestionTemplate:
    """An unbound question shape that A5 may instantiate later."""

    slot: _FS0Slot
    subject: str | None = None
    state: str | None = None
    target: str | None = None
    as_of: str | None = None
    branch: str | None = None
    language: str | None = None
    profile: str | None = None
    population_root: str | None = None
    candidate_root: str | None = None
    selected_result_root: str | None = None
    positive_account_root: str | None = None
    selection_authorized: bool = False
    replay_authorized: bool = False


@dataclass(frozen=True, slots=True)
class _FS0OwnerRequirement:
    role: _FS0OwnerRole
    owner_bound: bool = False
    exact_input_bound: bool = False


@dataclass(frozen=True, slots=True)
class _FS0LaneDesign:
    lane: _FS0Lane
    evidence_required: str
    positive_in_fs0: bool = False


@dataclass(frozen=True, slots=True)
class _FS0NegativeFixture:
    case: _FS0NegativeCase
    expected: _FS0NegativeDisposition
    exact_binding: str | None = None
    positive_account_root: str | None = None
    selection_authorized: bool = False
    replay_authorized: bool = False


_OWNER_REQUIREMENTS: tuple[_FS0OwnerRequirement, ...] = (
    _FS0OwnerRequirement(role=_FS0OwnerRole.QUESTION_SURFACE),
    _FS0OwnerRequirement(role=_FS0OwnerRole.POPULATION),
    _FS0OwnerRequirement(role=_FS0OwnerRole.CANDIDATE_PARTITION),
    _FS0OwnerRequirement(role=_FS0OwnerRole.POLICY),
    _FS0OwnerRequirement(role=_FS0OwnerRole.SELECTED_RESULT),
    _FS0OwnerRequirement(role=_FS0OwnerRole.CHECKER),
)


_LANE_DESIGNS: tuple[_FS0LaneDesign, ...] = (
    _FS0LaneDesign(
        lane=_FS0Lane.PERMANENT,
        evidence_required="durable substantive applicability and interval",
    ),
    _FS0LaneDesign(
        lane=_FS0Lane.TEMPORARY_OVERLAY,
        evidence_required="temporary or overlay applicability without collapse",
    ),
    _FS0LaneDesign(
        lane=_FS0Lane.TOMBSTONE,
        evidence_required="explicit tombstone occupancy, not absent text",
    ),
    _FS0LaneDesign(
        lane=_FS0Lane.NOT_COMMENCED,
        evidence_required="future or unstarted effect interval",
    ),
    _FS0LaneDesign(
        lane=_FS0Lane.EXPIRED,
        evidence_required="ended applicability or effect interval",
    ),
    _FS0LaneDesign(
        lane=_FS0Lane.SCOPE_INELIGIBLE,
        evidence_required="exact scope witness and exclusion reason",
    ),
    _FS0LaneDesign(
        lane=_FS0Lane.UNSUPPORTED,
        evidence_required="unmodeled required dimension or profile",
    ),
    _FS0LaneDesign(
        lane=_FS0Lane.AMBIGUOUS,
        evidence_required="complete incomparable candidate or context set",
    ),
    _FS0LaneDesign(
        lane=_FS0Lane.RESIDUAL,
        evidence_required="unresolved source, boundary, or applicability witness",
    ),
)


_NEGATIVE_FIXTURES: tuple[_FS0NegativeFixture, ...] = (
    _FS0NegativeFixture(
        case=_FS0NegativeCase.MISSING_OR_SURPLUS_FACTS,
        expected=_FS0NegativeDisposition.REJECTED,
    ),
    _FS0NegativeFixture(
        case=_FS0NegativeCase.MISSING_OR_SURPLUS_CELLS,
        expected=_FS0NegativeDisposition.REJECTED,
    ),
    _FS0NegativeFixture(
        case=_FS0NegativeCase.EMPTY_UNCLOSED_POPULATION,
        expected=_FS0NegativeDisposition.BLOCKED,
    ),
    _FS0NegativeFixture(
        case=_FS0NegativeCase.DUPLICATE_CELLS,
        expected=_FS0NegativeDisposition.REJECTED,
    ),
    _FS0NegativeFixture(
        case=_FS0NegativeCase.FOREIGN_TARGET_OR_CONTEXT,
        expected=_FS0NegativeDisposition.REJECTED,
    ),
    _FS0NegativeFixture(
        case=_FS0NegativeCase.SELECTED_INELIGIBLE_OR_FOREIGN_CANDIDATE,
        expected=_FS0NegativeDisposition.BLOCKED,
    ),
    _FS0NegativeFixture(
        case=_FS0NegativeCase.EQUAL_RANK_AMBIGUITY,
        expected=_FS0NegativeDisposition.BLOCKED,
    ),
    _FS0NegativeFixture(
        case=_FS0NegativeCase.UNRESOLVED_BOUNDARY,
        expected=_FS0NegativeDisposition.NOT_COMPUTED,
    ),
    _FS0NegativeFixture(
        case=_FS0NegativeCase.SELECTOR_DERIVED_EXPECTED_TABLE,
        expected=_FS0NegativeDisposition.REJECTED,
    ),
)


def test_fs0_has_two_unbound_slots_and_no_positive_account() -> None:
    templates = tuple(_FS0QuestionTemplate(slot=slot) for slot in _FS0Slot)

    assert tuple(template.slot for template in templates) == tuple(_FS0Slot)
    for template in templates:
        assert template.subject is None
        assert template.state is None
        assert template.target is None
        assert template.as_of is None
        assert template.branch is None
        assert template.language is None
        assert template.profile is None
        assert template.population_root is None
        assert template.candidate_root is None
        assert template.selected_result_root is None
        assert template.positive_account_root is None
        assert not template.selection_authorized
        assert not template.replay_authorized


def test_fs0_keeps_question_population_policy_result_and_checker_owners_distinct() -> None:
    roles = tuple(requirement.role for requirement in _OWNER_REQUIREMENTS)

    assert roles == tuple(_FS0OwnerRole)
    assert len(roles) == len(set(roles))
    assert all(not requirement.owner_bound for requirement in _OWNER_REQUIREMENTS)
    assert all(
        not requirement.exact_input_bound for requirement in _OWNER_REQUIREMENTS
    )


def test_fs0_lane_taxonomy_is_total_and_non_authorizing() -> None:
    lanes = tuple(design.lane for design in _LANE_DESIGNS)

    assert lanes == tuple(_FS0Lane)
    assert len(lanes) == len(set(lanes)) == 9
    assert all(design.evidence_required for design in _LANE_DESIGNS)
    assert all(not design.positive_in_fs0 for design in _LANE_DESIGNS)


def test_fs0_negative_fixture_matrix_is_closed_and_fail_closed() -> None:
    cases = tuple(fixture.case for fixture in _NEGATIVE_FIXTURES)

    assert cases == tuple(_FS0NegativeCase)
    assert all(fixture.expected for fixture in _NEGATIVE_FIXTURES)
    assert all(fixture.exact_binding is None for fixture in _NEGATIVE_FIXTURES)
    assert all(fixture.positive_account_root is None for fixture in _NEGATIVE_FIXTURES)
    assert all(not fixture.selection_authorized for fixture in _NEGATIVE_FIXTURES)
    assert all(not fixture.replay_authorized for fixture in _NEGATIVE_FIXTURES)
