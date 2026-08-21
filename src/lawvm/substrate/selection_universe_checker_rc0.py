"""Independent FS5 checker for the private RC0 selection universe.

This module is intentionally a checker seam, not another selector.  It accepts
already-typed :class:`SelectionCandidateUniverseMemberRC0` values and compares
their independently derived candidate-universe root with a trust anchor that
must have been supplied outside the checked population.  It never reads
producer status/eligibility/completeness fields and never imports a frontend,
source reader, replay engine, or public/authority owner.

The optional ``expected_members`` census is another externally owned input.  It
lets the checker name missing, surplus, duplicate, and re-keyed populations;
the anchored root comparison remains load-bearing when the census is omitted.
Re-rooting a changed population therefore cannot pass against an unchanged
anchor.  RC0 does not claim the future heterogeneous selection/result algebra:
the checker proves only the exact fact-bearing candidate population admitted by
``selection_certification_rc``.
"""

from collections.abc import Hashable, Iterable
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TypeVar

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.selection_certification_rc import (
    SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0,
    SelectionCandidateUniverseMemberRC0,
    SelectionCompletenessTrustAnchorRC0,
    SelectionUniverseVerificationCodeRC0,
    SelectionUniverseVerificationIssueRC0,
    SelectionUniverseVerificationResultRC0,
    SelectionUniverseVerificationStatusRC0,
    build_selection_candidate_universe_root_rc0,
)
from lawvm.substrate.selection import (
    FiniteBlockerSet,
    FiniteSelectionDataset,
    FiniteSelectionIndex,
    FiniteSelectionError,
    FiniteSelectionRow,
)
from lawvm.substrate.roots import leaf_hash

class SelectionCandidateUniverseCheckCodeRC0(StrEnum):
    """Typed failures owned by the independent RC0 checker."""

    INPUT_MISSING = "SELECTION_RC0.INPUT_MISSING"
    UNSUPPORTED_LANE = "SELECTION_RC0.UNSUPPORTED_LANE"
    MALFORMED_MEMBER = "SELECTION_RC0.MALFORMED_MEMBER"
    EMPTY_POPULATION = "SELECTION_RC0.EMPTY_POPULATION"
    DUPLICATE_CELL = "SELECTION_RC0.DUPLICATE_CELL"
    DUPLICATE_MEMBER = "SELECTION_RC0.DUPLICATE_MEMBER"
    DUPLICATE_FACT = "SELECTION_RC0.DUPLICATE_FACT"
    MISSING_CELL = "SELECTION_RC0.MISSING_CELL"
    SURPLUS_CELL = "SELECTION_RC0.SURPLUS_CELL"
    MISSING_MEMBER = "SELECTION_RC0.MISSING_MEMBER"
    SURPLUS_MEMBER = "SELECTION_RC0.SURPLUS_MEMBER"
    REKEYED_CELL = "SELECTION_RC0.REKEYED_CELL"
    CANDIDATE_ROOT_MISMATCH = "SELECTION_RC0.CANDIDATE_ROOT_MISMATCH"
    PROFILE_ROOT_MISMATCH = "SELECTION_RC0.PROFILE_ROOT_MISMATCH"
    SOURCE_ROOT_MISMATCH = "SELECTION_RC0.SOURCE_ROOT_MISMATCH"
    TRUST_ANCHOR_MISMATCH = "SELECTION_RC0.TRUST_ANCHOR_MISMATCH"
    OWNERSHIP_MISMATCH = "SELECTION_RC0.OWNERSHIP_MISMATCH"


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionCandidateUniverseCheckIssueRC0:
    """One self-evidencing independent-checker issue."""

    code: SelectionCandidateUniverseCheckCodeRC0
    subject: str
    detail: str
    expected: str | None = None
    actual: str | None = None

    def __post_init__(self) -> None:
        if type(self.code) is not SelectionCandidateUniverseCheckCodeRC0:
            raise TypeError("selection RC0 checker issue code must be the exact enum")
        if type(self.subject) is not str or not self.subject.strip():
            raise ValueError("selection RC0 checker issue subject must be non-empty")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("selection RC0 checker issue detail must be non-empty")
        for name, value in (("expected", self.expected), ("actual", self.actual)):
            if value is not None and type(value) is not str:
                raise TypeError(f"selection RC0 checker issue {name} must be a string or None")


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionAddressOwnershipRC0:
    """Typed address ownership derived by a separate checker-local adapter.

    RC0 members carry cell/fact identity, not an address.  Consequently this
    carrier is optional evidence from the address-account seam; this checker
    does not infer an address by parsing or guessing a cell id.  It only
    returns addresses after the candidate population and this ownership map
    both pass exact checks.
    """

    cell_id: str
    address_id: str

    def __post_init__(self) -> None:
        if type(self.cell_id) is not str or not self.cell_id.strip():
            raise ValueError("ownership cell_id must be a non-empty string")
        if type(self.address_id) is not str or not self.address_id.strip():
            raise ValueError("ownership address_id must be a non-empty string")


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionCandidateUniverseCheckInputRC0:
    """Typed input to the independent checker.

    ``trust_anchor`` and ``expected_members`` are checker-external inputs.  A
    caller must not derive either from ``members`` in the same checked object.
    ``selection_profile_root`` and ``source_bundle_root`` are the roots of the
    supplied population's profile/source scope and are compared to the anchor;
    omitting either keeps the result ``NOT_COMPUTED``.

    ``selected_address_ownership`` is an optional typed ownership seam.  The
    checker never infers an address from a cell id; it derives the sorted
    address list from this map only after every exact population/root check
    succeeds.  ``expected_selected_address_ownership`` is an optional external
    census for that map.
    """

    members: tuple[SelectionCandidateUniverseMemberRC0, ...]
    trust_anchor: SelectionCompletenessTrustAnchorRC0
    expected_members: tuple[SelectionCandidateUniverseMemberRC0, ...] | None = None
    selection_profile_root: str | None = None
    source_bundle_root: str | None = None
    selected_address_ownership: tuple[SelectionAddressOwnershipRC0, ...] = ()
    expected_selected_address_ownership: (
        tuple[SelectionAddressOwnershipRC0, ...] | None
    ) = None

    def __post_init__(self) -> None:
        if type(self.members) is not tuple or any(
            type(member) is not SelectionCandidateUniverseMemberRC0
            for member in self.members
        ):
            raise TypeError("RC0 checker members must be a tuple of exact typed members")
        if type(self.trust_anchor) is not SelectionCompletenessTrustAnchorRC0:
            raise TypeError("RC0 checker trust_anchor must be the exact RC0 anchor")
        if self.expected_members is not None and (
            type(self.expected_members) is not tuple
            or any(
                type(member) is not SelectionCandidateUniverseMemberRC0
                for member in self.expected_members
            )
        ):
            raise TypeError("RC0 expected_members must be a tuple of exact typed members")
        for name, value in (
            ("selection_profile_root", self.selection_profile_root),
            ("source_bundle_root", self.source_bundle_root),
        ):
            if value is not None and type(value) is not str:
                raise TypeError(f"{name} must be a string or None")
        if type(self.selected_address_ownership) is not tuple or any(
            type(owner) is not SelectionAddressOwnershipRC0
            for owner in self.selected_address_ownership
        ):
            raise TypeError(
                "selected_address_ownership must be a tuple of exact typed owners"
            )
        if self.expected_selected_address_ownership is not None and (
            type(self.expected_selected_address_ownership) is not tuple
            or any(
                type(owner) is not SelectionAddressOwnershipRC0
                for owner in self.expected_selected_address_ownership
            )
        ):
            raise TypeError(
                "expected_selected_address_ownership must be a tuple of exact typed owners"
            )

    @property
    def replay_authorized(self) -> bool:
        """The checker input is evidence only and can never authorize replay."""

        return False


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionCandidateUniverseCheckResultRC0:
    """Independent RC0 result with no authority-bearing field.

    ``verification`` reuses the existing narrow RC0 status/issue/result carrier
    so downstream consumers can remain on that waist.  ``issues`` retains the
    checker-local mutation vocabulary rather than collapsing all population
    failures into one untyped string.
    """

    verification: SelectionUniverseVerificationResultRC0
    issues: tuple[SelectionCandidateUniverseCheckIssueRC0, ...]
    result_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "result_root",
            leaf_hash("selection_candidate_universe_check_result_rc0", self._body()),
        )

    def with_fields(self, **changes: object) -> "SelectionCandidateUniverseCheckResultRC0":
        """Named successor: patch init fields; recomputes result_root."""
        allowed = {"issues", "verification"}
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "SelectionCandidateUniverseCheckResultRC0.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.selection_candidate_universe_check_result.rc0",
            "verification": self.verification.to_canonical_dict(),
            "issues": [
                {
                    "code": issue.code.value,
                    "subject": issue.subject,
                    "detail": issue.detail,
                    "expected": issue.expected,
                    "actual": issue.actual,
                }
                for issue in self.issues
            ],
        }

    def recompute_result_root(self) -> str:
        return leaf_hash("selection_candidate_universe_check_result_rc0", self._body())

    def result_root_matches_body(self) -> bool:
        try:
            return type(self.result_root) is str and self.result_root == self.recompute_result_root()
        except (AttributeError, TypeError, ValueError):
            return False

    @property
    def selection_universe_status(self) -> SelectionUniverseVerificationStatusRC0:
        return self.verification.selection_universe_status

    @property
    def status(self) -> SelectionUniverseVerificationStatusRC0:
        """Short status alias for checker callers."""

        return self.verification.selection_universe_status

    @property
    def derived_universe_root(self) -> str | None:
        return self.verification.derived_universe_root

    @property
    def checker_derived_selected_address_ids(self) -> tuple[str, ...]:
        return self.verification.checker_derived_selected_address_ids

    @property
    def replay_authorized(self) -> bool:
        """Exact structural verification never mints replay authority."""

        return False

    @property
    def effect_execution_authorization(self) -> bool:
        """Explicit authority firewall for callers using the generic name."""

        return False

    @property
    def valid(self) -> bool:
        return (
            self.status is SelectionUniverseVerificationStatusRC0.VERIFIED_EXACT
            and self.verification.result_root_matches_body()
            and self.result_root_matches_body()
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "result_root": self.result_root}

    def has_code(self, code: SelectionCandidateUniverseCheckCodeRC0) -> bool:
        return any(issue.code is code for issue in self.issues)


def check_selection_candidate_universe_rc0(
    check_input: SelectionCandidateUniverseCheckInputRC0,
) -> SelectionCandidateUniverseCheckResultRC0:
    """Independently derive and verify the exact RC0 candidate population.

    A root mismatch remains a mismatch even when the caller has rebuilt every
    producer-side root.  Only the out-of-pack ``trust_anchor`` can establish a
    positive result.  ``expected_members`` is optional because the external
    root is sufficient to detect a changed population; when supplied it gives
    the checker enough information to name the exact missing/surplus/re-keyed
    cells as well.  The input carrier itself is admitted by exact type at this
    semantic boundary; an exact-shaped lookalike is not a typed claim.
    """

    if type(check_input) is not SelectionCandidateUniverseCheckInputRC0:
        raise TypeError(
            "check_input must be exactly SelectionCandidateUniverseCheckInputRC0"
        )

    issues: list[SelectionCandidateUniverseCheckIssueRC0] = []
    members = check_input.members
    anchor = check_input.trust_anchor

    _check_anchor_shape(anchor, issues)
    if anchor.derivation_rule_id != SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0:
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.TRUST_ANCHOR_MISMATCH,
            "trust_anchor.derivation_rule_id",
            "anchor names a derivation rule outside the admitted RC0 lane",
            expected=SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0,
            actual=anchor.derivation_rule_id,
        )

    actual_keys = _validate_members(members, "members", issues)
    expected_keys: frozenset[tuple[str, str, str, str, tuple[str, str | None], str]] = (
        frozenset()
    )
    if check_input.expected_members is not None:
        expected_keys = _validate_members(
            check_input.expected_members, "expected_members", issues
        )
        _compare_expected_population(
            actual_keys=actual_keys,
            expected_keys=expected_keys,
            issues=issues,
        )

    _validate_ownership(
        check_input.selected_address_ownership,
        "selected_address_ownership",
        issues,
    )
    if check_input.expected_selected_address_ownership is not None:
        _validate_ownership(
            check_input.expected_selected_address_ownership,
            "expected_selected_address_ownership",
            issues,
        )

    if not members:
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.EMPTY_POPULATION,
            "members",
            "RC0 exact verification requires a non-empty fact-bearing population",
        )

    derived_root = _derive_root(members, issues)
    _check_observed_root(
        name="selection_profile_root",
        actual=check_input.selection_profile_root,
        expected=anchor.expected_selection_profile_root,
        code=SelectionCandidateUniverseCheckCodeRC0.PROFILE_ROOT_MISMATCH,
        issues=issues,
    )
    _check_observed_root(
        name="source_bundle_root",
        actual=check_input.source_bundle_root,
        expected=anchor.expected_source_bundle_root,
        code=SelectionCandidateUniverseCheckCodeRC0.SOURCE_ROOT_MISMATCH,
        issues=issues,
    )
    if derived_root is None:
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.UNSUPPORTED_LANE,
            "candidate_universe",
            "candidate-universe root could not be independently derived from typed members",
        )
    elif derived_root != anchor.expected_universe_root:
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.CANDIDATE_ROOT_MISMATCH,
            "candidate_universe_root_rc0",
            "derived candidate-universe root differs from the external trust anchor",
            expected=anchor.expected_universe_root,
            actual=derived_root,
        )

    ordered_issues = _ordered_issues(issues)
    status = _status_for(ordered_issues)
    selected_address_ids = ()
    if status is SelectionUniverseVerificationStatusRC0.VERIFIED_EXACT:
        selected_address_ids = _derive_selected_address_ids(
            check_input,
            actual_keys,
            issues,
        )
        ordered_issues = _ordered_issues(issues)
        status = _status_for(ordered_issues)
        if status is not SelectionUniverseVerificationStatusRC0.VERIFIED_EXACT:
            selected_address_ids = ()
    existing_issues = tuple(_to_existing_issue(issue) for issue in ordered_issues)
    verification = SelectionUniverseVerificationResultRC0(
        selection_universe_status=status,
        derived_universe_root=derived_root,
        derivation_rule_id=SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0,
        issues=existing_issues
        if status is not SelectionUniverseVerificationStatusRC0.VERIFIED_EXACT
        else (),
        checker_derived_selected_address_ids=selected_address_ids,
    )
    return SelectionCandidateUniverseCheckResultRC0(
        verification=verification,
        issues=ordered_issues,
    )


def verify_selection_candidate_universe_rc0(
    check_input: SelectionCandidateUniverseCheckInputRC0,
) -> SelectionCandidateUniverseCheckResultRC0:
    """Alias emphasizing that this function is the checker seam."""

    return check_selection_candidate_universe_rc0(check_input)


class SelectionCandidateUniverseCheckerRC0:
    """Stateless named checker facade for production-path seams."""

    @staticmethod
    def check(
        check_input: SelectionCandidateUniverseCheckInputRC0,
    ) -> SelectionCandidateUniverseCheckResultRC0:
        return check_selection_candidate_universe_rc0(check_input)


MemberKeyRC0 = tuple[str, str, str, str, tuple[str, str | None], str]


def _member_key(member: SelectionCandidateUniverseMemberRC0) -> MemberKeyRC0:
    return (
        member.cell_id,
        member.fact_id,
        member.node_version_id,
        member.rail,
        member.effect_interval,
        member.scope_predicate_id,
    )


def _member_without_cell_key(
    key: MemberKeyRC0,
) -> tuple[str, str, str, tuple[str, str | None], str]:
    return key[1:]


def _validate_members(
    members: tuple[SelectionCandidateUniverseMemberRC0, ...],
    subject: str,
    issues: list[SelectionCandidateUniverseCheckIssueRC0],
) -> frozenset[MemberKeyRC0]:
    keys: list[MemberKeyRC0] = []
    for index, member in enumerate(members):
        try:
            key = _member_key(member)
            if (
                any(type(value) is not str or not value.strip() for value in key[:4])
                or type(key[4]) is not tuple
                or len(key[4]) != 2
                or type(key[4][0]) is not str
                or not key[4][0].strip()
                or (
                    key[4][1] is not None
                    and (type(key[4][1]) is not str or not key[4][1].strip())
                )
                or type(key[5]) is not str
                or not key[5].strip()
            ):
                raise ValueError("member fields must be exact non-empty RC0 values")
        except (IndexError, TypeError, ValueError) as exc:
            _issue(
                issues,
                SelectionCandidateUniverseCheckCodeRC0.MALFORMED_MEMBER,
                f"{subject}[{index}]",
                f"typed member cannot be admitted to the RC0 root: {exc}",
            )
            continue
        keys.append(key)
    for cell_id in _duplicate_values(key[0] for key in keys):
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.DUPLICATE_CELL,
            f"{subject}.cell:{cell_id}",
            "more than one typed member claims the same exact RC0 cell",
        )
    for member_key in _duplicate_values(keys):
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.DUPLICATE_MEMBER,
            f"{subject}.member:{member_key!r}",
            "the exact typed RC0 member occurs more than once",
        )
    for fact_id in _duplicate_values(key[1] for key in keys):
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.DUPLICATE_FACT,
            f"{subject}.fact:{fact_id}",
            "one fact id is claimed by more than one exact RC0 cell",
        )
    return frozenset(keys)


def _validate_ownership(
    owners: tuple[SelectionAddressOwnershipRC0, ...],
    subject: str,
    issues: list[SelectionCandidateUniverseCheckIssueRC0],
) -> None:
    cell_ids = [owner.cell_id for owner in owners]
    address_ids = [owner.address_id for owner in owners]
    for cell_id in _duplicate_values(cell_ids):
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.OWNERSHIP_MISMATCH,
            f"{subject}.cell:{cell_id}",
            "more than one address owner claims the same cell",
        )
    for address_id in _duplicate_values(address_ids):
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.OWNERSHIP_MISMATCH,
            f"{subject}.address:{address_id}",
            "more than one cell claims the same selected address",
        )


def _derive_selected_address_ids(
    check_input: SelectionCandidateUniverseCheckInputRC0,
    actual_keys: frozenset[MemberKeyRC0],
    issues: list[SelectionCandidateUniverseCheckIssueRC0],
) -> tuple[str, ...]:
    owners = check_input.selected_address_ownership
    if not owners:
        if check_input.expected_selected_address_ownership:
            _issue(
                issues,
                SelectionCandidateUniverseCheckCodeRC0.OWNERSHIP_MISMATCH,
                "expected_selected_address_ownership",
                "external expected address owners are absent from checked ownership",
            )
        return ()
    owner_by_cell = {owner.cell_id: owner.address_id for owner in owners}
    actual_cells = {key[0] for key in actual_keys}
    owner_cells = set(owner_by_cell)
    for cell_id in sorted(actual_cells - owner_cells):
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.OWNERSHIP_MISMATCH,
            f"ownership.cell:{cell_id}",
            "checked exact cell has no typed address owner",
        )
    for cell_id in sorted(owner_cells - actual_cells):
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.OWNERSHIP_MISMATCH,
            f"ownership.cell:{cell_id}",
            "typed address owner has no checked exact cell",
        )
    expected_owners = check_input.expected_selected_address_ownership
    if expected_owners is not None:
        expected_by_cell = {owner.cell_id: owner.address_id for owner in expected_owners}
        if expected_by_cell != owner_by_cell:
            _issue(
                issues,
                SelectionCandidateUniverseCheckCodeRC0.OWNERSHIP_MISMATCH,
                "expected_selected_address_ownership",
                "typed address ownership differs from the external expected census",
                expected=repr(sorted(expected_by_cell.items())),
                actual=repr(sorted(owner_by_cell.items())),
            )
    if any(issue.code is SelectionCandidateUniverseCheckCodeRC0.OWNERSHIP_MISMATCH for issue in issues):
        return ()
    return tuple(sorted(owner_by_cell.values()))


def _compare_expected_population(
    *,
    actual_keys: frozenset[MemberKeyRC0],
    expected_keys: frozenset[MemberKeyRC0],
    issues: list[SelectionCandidateUniverseCheckIssueRC0],
) -> None:
    actual_cells = {key[0] for key in actual_keys}
    expected_cells = {key[0] for key in expected_keys}
    for cell_id in sorted(expected_cells - actual_cells):
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.MISSING_CELL,
            f"cell:{cell_id}",
            "external expected population contains a cell absent from checked members",
            expected=cell_id,
        )
    for cell_id in sorted(actual_cells - expected_cells):
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.SURPLUS_CELL,
            f"cell:{cell_id}",
            "checked members contain a cell absent from the external expected population",
            actual=cell_id,
        )

    expected_without_cell: dict[
        tuple[str, str, str, tuple[str, str | None], str], str
    ] = {}
    actual_without_cell: dict[
        tuple[str, str, str, tuple[str, str | None], str], str
    ] = {}
    for key in expected_keys:
        expected_without_cell[_member_without_cell_key(key)] = key[0]
    for key in actual_keys:
        actual_without_cell[_member_without_cell_key(key)] = key[0]
    for fingerprint in sorted(set(expected_without_cell) & set(actual_without_cell)):
        expected_cell = expected_without_cell[fingerprint]
        actual_cell = actual_without_cell[fingerprint]
        if expected_cell != actual_cell:
            _issue(
                issues,
                SelectionCandidateUniverseCheckCodeRC0.REKEYED_CELL,
                f"cell:{actual_cell}",
                "member identity matches an expected fact except for its cell key",
                expected=expected_cell,
                actual=actual_cell,
            )

    for key in sorted(expected_keys - actual_keys):
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.MISSING_MEMBER,
            f"cell:{key[0]}",
            "external expected member is absent from checked members",
            expected=repr(key),
        )
    for key in sorted(actual_keys - expected_keys):
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.SURPLUS_MEMBER,
            f"cell:{key[0]}",
            "checked member is absent from external expected members",
            actual=repr(key),
        )


def _derive_root(
    members: tuple[SelectionCandidateUniverseMemberRC0, ...],
    issues: list[SelectionCandidateUniverseCheckIssueRC0],
) -> str | None:
    if any(issue.code is SelectionCandidateUniverseCheckCodeRC0.MALFORMED_MEMBER for issue in issues):
        return None
    try:
        return build_selection_candidate_universe_root_rc0(members)
    except (TypeError, ValueError, IndexError, KeyError) as exc:
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.UNSUPPORTED_LANE,
            "candidate_universe_root_rc0",
            f"typed RC0 members could not form a unique map root: {exc}",
        )
        return None


def _check_anchor_shape(
    anchor: SelectionCompletenessTrustAnchorRC0,
    issues: list[SelectionCandidateUniverseCheckIssueRC0],
) -> None:
    for name, value in (
        ("expected_universe_root", anchor.expected_universe_root),
        ("expected_selection_profile_root", anchor.expected_selection_profile_root),
        ("expected_source_bundle_root", anchor.expected_source_bundle_root),
    ):
        if not _is_canonical_root(value):
            _issue(
                issues,
                SelectionCandidateUniverseCheckCodeRC0.TRUST_ANCHOR_MISMATCH,
                f"trust_anchor.{name}",
                "external RC0 root must be a canonical lowercase sha256 identifier",
                actual=repr(value),
            )


def _check_observed_root(
    *,
    name: str,
    actual: str | None,
    expected: str,
    code: SelectionCandidateUniverseCheckCodeRC0,
    issues: list[SelectionCandidateUniverseCheckIssueRC0],
) -> None:
    if actual is None:
        _issue(
            issues,
            SelectionCandidateUniverseCheckCodeRC0.INPUT_MISSING,
            name,
            "independent checker requires the observed profile/source root",
        )
    elif not _is_canonical_root(actual):
        _issue(
            issues,
            code,
            name,
            "observed profile/source root is not a canonical lowercase sha256 identifier",
            expected=expected,
            actual=actual,
        )
    elif actual != expected:
        _issue(
            issues,
            code,
            name,
            "observed root differs from the external trust anchor",
            expected=expected,
            actual=actual,
        )


def _status_for(
    issues: tuple[SelectionCandidateUniverseCheckIssueRC0, ...],
) -> SelectionUniverseVerificationStatusRC0:
    if not issues:
        return SelectionUniverseVerificationStatusRC0.VERIFIED_EXACT
    mismatch_codes = frozenset(
        {
            SelectionCandidateUniverseCheckCodeRC0.DUPLICATE_CELL,
            SelectionCandidateUniverseCheckCodeRC0.DUPLICATE_MEMBER,
            SelectionCandidateUniverseCheckCodeRC0.DUPLICATE_FACT,
            SelectionCandidateUniverseCheckCodeRC0.MISSING_CELL,
            SelectionCandidateUniverseCheckCodeRC0.SURPLUS_CELL,
            SelectionCandidateUniverseCheckCodeRC0.MISSING_MEMBER,
            SelectionCandidateUniverseCheckCodeRC0.SURPLUS_MEMBER,
            SelectionCandidateUniverseCheckCodeRC0.REKEYED_CELL,
            SelectionCandidateUniverseCheckCodeRC0.CANDIDATE_ROOT_MISMATCH,
            SelectionCandidateUniverseCheckCodeRC0.PROFILE_ROOT_MISMATCH,
            SelectionCandidateUniverseCheckCodeRC0.SOURCE_ROOT_MISMATCH,
            SelectionCandidateUniverseCheckCodeRC0.TRUST_ANCHOR_MISMATCH,
            SelectionCandidateUniverseCheckCodeRC0.OWNERSHIP_MISMATCH,
        }
    )
    if any(issue.code in mismatch_codes for issue in issues):
        return SelectionUniverseVerificationStatusRC0.MISMATCH
    not_computed_codes = frozenset(
        {
            SelectionCandidateUniverseCheckCodeRC0.INPUT_MISSING,
            SelectionCandidateUniverseCheckCodeRC0.UNSUPPORTED_LANE,
            SelectionCandidateUniverseCheckCodeRC0.MALFORMED_MEMBER,
            SelectionCandidateUniverseCheckCodeRC0.EMPTY_POPULATION,
        }
    )
    if any(issue.code in not_computed_codes for issue in issues):
        return SelectionUniverseVerificationStatusRC0.NOT_COMPUTED
    return SelectionUniverseVerificationStatusRC0.MISMATCH


def _to_existing_issue(
    issue: SelectionCandidateUniverseCheckIssueRC0,
) -> SelectionUniverseVerificationIssueRC0:
    if issue.code in {
        SelectionCandidateUniverseCheckCodeRC0.INPUT_MISSING,
    }:
        code = SelectionUniverseVerificationCodeRC0.INPUT_MISSING
    elif issue.code in {
        SelectionCandidateUniverseCheckCodeRC0.UNSUPPORTED_LANE,
        SelectionCandidateUniverseCheckCodeRC0.MALFORMED_MEMBER,
        SelectionCandidateUniverseCheckCodeRC0.EMPTY_POPULATION,
    }:
        code = SelectionUniverseVerificationCodeRC0.UNSUPPORTED_LANE
    elif issue.code in {
        SelectionCandidateUniverseCheckCodeRC0.PROFILE_ROOT_MISMATCH,
        SelectionCandidateUniverseCheckCodeRC0.SOURCE_ROOT_MISMATCH,
        SelectionCandidateUniverseCheckCodeRC0.TRUST_ANCHOR_MISMATCH,
        SelectionCandidateUniverseCheckCodeRC0.CANDIDATE_ROOT_MISMATCH,
        SelectionCandidateUniverseCheckCodeRC0.OWNERSHIP_MISMATCH,
    }:
        code = SelectionUniverseVerificationCodeRC0.TRUST_ANCHOR_MISMATCH
    else:
        code = SelectionUniverseVerificationCodeRC0.POPULATION_MISMATCH
    return SelectionUniverseVerificationIssueRC0(
        code=code,
        subject=issue.subject,
        detail=f"{issue.code.value}: {issue.detail}",
    )


def _ordered_issues(
    issues: Iterable[SelectionCandidateUniverseCheckIssueRC0],
) -> tuple[SelectionCandidateUniverseCheckIssueRC0, ...]:
    return tuple(
        sorted(
            issues,
            key=lambda issue: (
                issue.code.value,
                issue.subject,
                issue.detail,
                issue.expected or "",
                issue.actual or "",
            ),
        )
    )


_HashableValue = TypeVar("_HashableValue", bound=Hashable)


def _duplicate_values(values: Iterable[_HashableValue]) -> tuple[_HashableValue, ...]:
    seen: set[_HashableValue] = set()
    duplicates: set[_HashableValue] = set()
    for value in values:
        if value in seen:
            duplicates.add(value)
        seen.add(value)
    return tuple(sorted(duplicates, key=repr))


def _issue(
    issues: list[SelectionCandidateUniverseCheckIssueRC0],
    code: SelectionCandidateUniverseCheckCodeRC0,
    subject: str,
    detail: str,
    *,
    expected: str | None = None,
    actual: str | None = None,
) -> None:
    issues.append(
        SelectionCandidateUniverseCheckIssueRC0(
            code=code,
            subject=subject,
            detail=detail,
            expected=expected,
            actual=actual,
        )
    )


def _is_canonical_root(value: str | None) -> bool:
    if type(value) is not str or not value.startswith("sha256:"):
        return False
    digest = value[len("sha256:") :]
    return len(digest) == 64 and all(character in "0123456789abcdef" for character in digest)


__all__ = [
    "SelectionCandidateUniverseCheckCodeRC0",
    "SelectionCandidateUniverseCheckInputRC0",
    "SelectionCandidateUniverseCheckIssueRC0",
    "SelectionCandidateUniverseCheckResultRC0",
    "SelectionCandidateUniverseCheckerRC0",
    "SelectionAddressOwnershipRC0",
    "check_selection_candidate_universe_rc0",
    "verify_selection_candidate_universe_rc0",
]


# --------------------------------------------------------------------------- #
# FS5 finite-universe checker (kept beside, but distinct from, RC0)           #
# --------------------------------------------------------------------------- #


class FiniteSelectionVerificationStatusRC0(StrEnum):
    """Checker result status for the private finite selection lane."""

    VERIFIED_EXACT = "verified_exact"
    MISMATCH = "mismatch"
    NOT_COMPUTED = "not_computed"


class FiniteSelectionCheckCodeRC0(StrEnum):
    """Closed, mutation-oriented diagnostics for finite exact checking."""

    TRUST_ANCHOR_MISSING = "FINITE_SELECTION.TRUST_ANCHOR_MISSING"
    EXPECTED_UNIVERSE_MISSING = "FINITE_SELECTION.EXPECTED_UNIVERSE_MISSING"
    EXPECTED_UNIVERSE_SELF_REFERENCE = (
        "FINITE_SELECTION.EXPECTED_UNIVERSE_SELF_REFERENCE"
    )
    TRUST_ANCHOR_MISMATCH = "FINITE_SELECTION.TRUST_ANCHOR_MISMATCH"
    DERIVATION_RULE_MISMATCH = "FINITE_SELECTION.DERIVATION_RULE_MISMATCH"
    DECLARED_CELL_DOMAIN_MISMATCH = (
        "FINITE_SELECTION.DECLARED_CELL_DOMAIN_MISMATCH"
    )
    CELL_DOMAIN_MISMATCH = "FINITE_SELECTION.CELL_DOMAIN_MISMATCH"
    ROW_DERIVATION_MISMATCH = "FINITE_SELECTION.ROW_DERIVATION_MISMATCH"
    BLOCKER_SET_MISMATCH = "FINITE_SELECTION.BLOCKER_SET_MISMATCH"
    BLOCK_REASON_PROJECTION_MISMATCH = (
        "FINITE_SELECTION.BLOCK_REASON_PROJECTION_MISMATCH"
    )
    CANDIDATE_SET_MISMATCH = "FINITE_SELECTION.CANDIDATE_SET_MISMATCH"
    CANDIDATE_POPULATION_MISMATCH = "FINITE_SELECTION.CANDIDATE_POPULATION_MISMATCH"
    BINDING_MISMATCH = "FINITE_SELECTION.BINDING_MISMATCH"
    INDEX_ROOT_MISMATCH = "FINITE_SELECTION.INDEX_ROOT_MISMATCH"
    INPUT_MALFORMED = "FINITE_SELECTION.INPUT_MALFORMED"


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteSelectionCheckIssueRC0:
    code: FiniteSelectionCheckCodeRC0
    subject: str
    detail: str
    expected: str | None = None
    actual: str | None = None

    def __post_init__(self) -> None:
        if type(self.code) is not FiniteSelectionCheckCodeRC0:
            raise TypeError("finite selection issue code must be the exact enum")
        if type(self.subject) is not str or not self.subject.strip():
            raise ValueError("finite selection issue subject must be non-empty")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("finite selection issue detail must be non-empty")
        for name, value in (("expected", self.expected), ("actual", self.actual)):
            if value is not None and type(value) is not str:
                raise TypeError(f"finite selection issue {name} must be str or None")


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteSelectionTrustAnchorRC0:
    """Expected roots supplied outside the finite index under check."""

    source_bundle_root: str
    profile_root: str
    fact_root: str
    scope_predicate_root: str
    scope_query_root: str
    residual_policy_root: str
    precedence_override_root: str
    effect_boundary_root: str
    account_boundary_root: str
    candidate_universe_root: str
    selection_universe_root: str
    derivation_rule_id: str = "lawvm.selection.finite.v1"

    def __post_init__(self) -> None:
        fields = (
            ("source_bundle_root", self.source_bundle_root),
            ("profile_root", self.profile_root),
            ("fact_root", self.fact_root),
            ("scope_predicate_root", self.scope_predicate_root),
            ("scope_query_root", self.scope_query_root),
            ("residual_policy_root", self.residual_policy_root),
            ("precedence_override_root", self.precedence_override_root),
            ("effect_boundary_root", self.effect_boundary_root),
            ("account_boundary_root", self.account_boundary_root),
            ("candidate_universe_root", self.candidate_universe_root),
            ("selection_universe_root", self.selection_universe_root),
            ("derivation_rule_id", self.derivation_rule_id),
        )
        for field_name, value in fields:
            if type(value) is not str or not value.strip():
                raise TypeError(f"finite trust anchor {field_name} must be non-empty str")

    @classmethod
    def from_index(
        cls,
        index: FiniteSelectionIndex,
        *,
        externally_owned: bool = False,
    ) -> "FiniteSelectionTrustAnchorRC0":
        """Fixture helper; production callers must provide an external anchor."""

        if not externally_owned:
            raise FiniteSelectionError(
                "self-derived finite trust anchors are forbidden; acknowledge an external fixture"
            )
        return cls(
            source_bundle_root=index.binding.source_bundle_root,
            profile_root=index.profile_root,
            fact_root=index.fact_root,
            scope_predicate_root=index.scope_predicate_root,
            scope_query_root=index.scope_query_root,
            residual_policy_root=index.residual_policy_root,
            precedence_override_root=index.precedence_override_root,
            effect_boundary_root=index.effect_boundary_root,
            account_boundary_root=index.account_boundary_root,
            candidate_universe_root=index.candidate_universe_root,
            selection_universe_root=index.selection_universe_root,
        )


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteSelectionCheckInputRC0:
    """Typed finite dossier, claim, expected universe, and trust anchor.

    ``expected_index`` is deliberately supplied by an independent producer or
    fixture.  The checker does not call ``derive_finite_selection_index``:
    doing so would make the checker a second invocation of the production
    selector rather than an independent qualification seam.  Omitting the
    expected index is therefore a typed ``NOT_COMPUTED`` blocker, even when a
    trust anchor is present.
    """

    dataset: FiniteSelectionDataset
    claimed_index: FiniteSelectionIndex
    trust_anchor: FiniteSelectionTrustAnchorRC0 | None
    expected_index: FiniteSelectionIndex | None = None

    def __post_init__(self) -> None:
        if type(self.dataset) is not FiniteSelectionDataset:
            raise TypeError("finite checker dataset must be FiniteSelectionDataset")
        if type(self.claimed_index) is not FiniteSelectionIndex:
            raise TypeError("finite checker claimed_index must be FiniteSelectionIndex")
        if self.trust_anchor is not None and type(self.trust_anchor) is not FiniteSelectionTrustAnchorRC0:
            raise TypeError("finite checker trust_anchor must be FiniteSelectionTrustAnchorRC0 or None")
        if self.expected_index is not None and type(self.expected_index) is not FiniteSelectionIndex:
            raise TypeError(
                "finite checker expected_index must be FiniteSelectionIndex or None"
            )


@dataclass(frozen=True, slots=True, match_args=False)
class FiniteSelectionCheckResultRC0:
    status: FiniteSelectionVerificationStatusRC0
    issues: tuple[FiniteSelectionCheckIssueRC0, ...]
    expected_index_root: str | None = None
    result_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "result_root",
            leaf_hash("finite_selection_check_result_rc0", self._body()),
        )

    def with_fields(self, **changes: object) -> "FiniteSelectionCheckResultRC0":
        """Named successor: patch init fields; recomputes result_root."""
        allowed = {"expected_index_root", "issues", "status"}
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "FiniteSelectionCheckResultRC0.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.finite_selection_check_result.rc0",
            "status": self.status.value,
            "issues": [
                {
                    "code": issue.code.value,
                    "subject": issue.subject,
                    "detail": issue.detail,
                    "expected": issue.expected,
                    "actual": issue.actual,
                }
                for issue in self.issues
            ],
            "expected_index_root": self.expected_index_root,
        }

    def recompute_result_root(self) -> str:
        return leaf_hash("finite_selection_check_result_rc0", self._body())

    def result_root_matches_body(self) -> bool:
        try:
            return type(self.result_root) is str and self.result_root == self.recompute_result_root()
        except (AttributeError, TypeError, ValueError):
            return False

    @property
    def valid(self) -> bool:
        return (
            self.status is FiniteSelectionVerificationStatusRC0.VERIFIED_EXACT
            and self.result_root_matches_body()
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "result_root": self.result_root}

    @property
    def replay_authorized(self) -> bool:
        return False

    @property
    def selection_authorized(self) -> bool:
        """Exact checking is evidence, never a portable selection permit."""

        return False

    def has_code(self, code: FiniteSelectionCheckCodeRC0) -> bool:
        return any(issue.code is code for issue in self.issues)


def _finite_check_issue(
    code: FiniteSelectionCheckCodeRC0,
    subject: str,
    detail: str,
    *,
    expected: str | None = None,
    actual: str | None = None,
) -> FiniteSelectionCheckIssueRC0:
    return FiniteSelectionCheckIssueRC0(
        code=code,
        subject=subject,
        detail=detail,
        expected=expected,
        actual=actual,
    )


def _finite_compare_blocker_set(
    subject: str,
    claimed_row: FiniteSelectionRow,
    expected_row: FiniteSelectionRow,
) -> list[FiniteSelectionCheckIssueRC0]:
    """Compare semantic blocker records and their legacy display projection."""

    issues: list[FiniteSelectionCheckIssueRC0] = []
    claimed_blockers = claimed_row.blocker_set
    expected_blockers = expected_row.blocker_set
    if not isinstance(claimed_blockers, FiniteBlockerSet) or not isinstance(
        expected_blockers, FiniteBlockerSet
    ):
        issues.append(
            _finite_check_issue(
                FiniteSelectionCheckCodeRC0.BLOCKER_SET_MISMATCH,
                f"{subject}.blocker_set",
                "claimed or externally expected blocker set is malformed",
                expected=type(expected_blockers).__name__,
                actual=type(claimed_blockers).__name__,
            )
        )
        return issues
    if claimed_blockers != expected_blockers:
        issues.append(
            _finite_check_issue(
                FiniteSelectionCheckCodeRC0.BLOCKER_SET_MISMATCH,
                f"{subject}.blocker_set",
                "claimed blocker records differ from externally expected records",
                expected=expected_blockers.blocker_set_id,
                actual=claimed_blockers.blocker_set_id,
            )
        )
    claimed_reason = claimed_row.block_reason
    expected_reason = expected_row.block_reason
    if claimed_reason != claimed_blockers.display_reason:
        issues.append(
            _finite_check_issue(
                FiniteSelectionCheckCodeRC0.BLOCK_REASON_PROJECTION_MISMATCH,
                f"{subject}.block_reason",
                "claimed block_reason is not the registered blocker-set display projection",
                expected=claimed_blockers.display_reason,
                actual=claimed_reason,
            )
        )
    if expected_reason != expected_blockers.display_reason:
        issues.append(
            _finite_check_issue(
                FiniteSelectionCheckCodeRC0.BLOCK_REASON_PROJECTION_MISMATCH,
                f"{subject}.expected_block_reason",
                "externally expected block_reason is not the registered blocker-set display projection",
                expected=expected_blockers.display_reason,
                actual=expected_reason,
            )
        )
    return issues


def _finite_compare_claimed_index(
    claimed: FiniteSelectionIndex,
    expected: FiniteSelectionIndex,
) -> list[FiniteSelectionCheckIssueRC0]:
    issues: list[FiniteSelectionCheckIssueRC0] = []
    claimed_cells = set(claimed.rows)
    expected_cells = set(expected.rows)
    if claimed_cells != expected_cells:
        issues.append(
            _finite_check_issue(
                FiniteSelectionCheckCodeRC0.CELL_DOMAIN_MISMATCH,
                "selection_universe",
                "claimed finite cell domain differs from externally expected domain",
                expected=repr(sorted(expected_cells)),
                actual=repr(sorted(claimed_cells)),
            )
        )
    common_cells = sorted(claimed_cells & expected_cells)
    for cell_id in common_cells:
        claimed_row = claimed.rows[cell_id]
        expected_row = expected.rows[cell_id]
        if claimed_row.row_id != expected_row.row_id:
            issues.append(
                _finite_check_issue(
                    FiniteSelectionCheckCodeRC0.ROW_DERIVATION_MISMATCH,
                    cell_id,
                    "claimed row differs from externally expected typed row",
                    expected=expected_row.row_id,
                    actual=claimed_row.row_id,
                )
            )
        issues.extend(
            _finite_compare_blocker_set(
                f"{cell_id}.row",
                claimed_row,
                expected_row,
            )
        )
        claimed_candidates = claimed.candidate_sets.get(cell_id)
        expected_candidates = expected.candidate_sets.get(cell_id)
        if claimed_candidates is None or expected_candidates is None:
            issues.append(
                _finite_check_issue(
                    FiniteSelectionCheckCodeRC0.CANDIDATE_SET_MISMATCH,
                    cell_id,
                    "claimed or externally expected candidate set is absent for a common cell",
                )
            )
            continue
        if claimed_candidates.candidate_set_id != expected_candidates.candidate_set_id:
            issues.append(
                _finite_check_issue(
                    FiniteSelectionCheckCodeRC0.CANDIDATE_SET_MISMATCH,
                    cell_id,
                    "claimed candidate set differs from externally expected typed set",
                    expected=expected_candidates.candidate_set_id,
                    actual=claimed_candidates.candidate_set_id,
                )
            )
        claimed_by_fact = {
            candidate.fact_id: candidate
            for candidate in claimed_candidates.candidates
        }
        expected_by_fact = {
            candidate.fact_id: candidate
            for candidate in expected_candidates.candidates
        }
        for fact_id in sorted(set(claimed_by_fact) & set(expected_by_fact)):
            claimed_candidate = claimed_by_fact[fact_id]
            expected_candidate = expected_by_fact[fact_id]
            if claimed_candidate.blocker_set != expected_candidate.blocker_set:
                issues.append(
                    _finite_check_issue(
                        FiniteSelectionCheckCodeRC0.BLOCKER_SET_MISMATCH,
                        f"{cell_id}.candidate:{fact_id}.blocker_set",
                        "claimed candidate blocker records differ from externally expected records",
                        expected=expected_candidate.blocker_set.blocker_set_id,
                        actual=claimed_candidate.blocker_set.blocker_set_id,
                    )
                )
        claimed_population = claimed.cell_fact_population_roots.get(cell_id)
        expected_population = expected.cell_fact_population_roots.get(cell_id)
        if claimed_population != expected_population:
            issues.append(
                _finite_check_issue(
                    FiniteSelectionCheckCodeRC0.CANDIDATE_POPULATION_MISMATCH,
                    cell_id,
                    "claimed candidate population differs from externally expected population",
                    expected=expected_population,
                    actual=claimed_population,
                )
            )
    return issues


def _finite_compare_candidate_fact_closure(
    dataset: FiniteSelectionDataset,
    index: FiniteSelectionIndex,
    *,
    index_name: str,
) -> list[FiniteSelectionCheckIssueRC0]:
    """Require candidate records to stay inside the declared fact population.

    ``FiniteSelectionIndex`` validates that each candidate set is internally
    well-formed, but that carrier is intentionally independent of a dataset.
    A copied external expected index could therefore contain a perfectly
    typed candidate set whose fact id is not present in the dataset at all;
    if the claim copied that set, row/root parity alone would report an exact
    match.  This is an accounting check, not a selector: it compares the
    candidate's declared fact identity and payload witness with the already
    typed dataset facts and never derives eligibility or a selected result.
    """

    facts_by_id = {fact.fact_id: fact for fact in dataset.facts}
    issues: list[FiniteSelectionCheckIssueRC0] = []
    for cell_id, candidate_set in sorted(index.candidate_sets.items()):
        for candidate in candidate_set.candidates:
            subject = f"{index_name}.candidate_set:{cell_id}.fact:{candidate.fact_id}"
            fact = facts_by_id.get(candidate.fact_id)
            if fact is None:
                issues.append(
                    _finite_check_issue(
                        FiniteSelectionCheckCodeRC0.CANDIDATE_POPULATION_MISMATCH,
                        subject,
                        "candidate references a fact outside the declared dataset population",
                        expected=repr(sorted(facts_by_id)),
                        actual=candidate.fact_id,
                    )
                )
                continue
            if (
                candidate.node_version_id != fact.node_version_id
                or candidate.rail != fact.rail
            ):
                issues.append(
                    _finite_check_issue(
                        FiniteSelectionCheckCodeRC0.CANDIDATE_POPULATION_MISMATCH,
                        subject,
                        "candidate payload does not match its declared dataset fact",
                        expected=repr(
                            {
                                "node_version_id": fact.node_version_id,
                                "rail": fact.rail,
                            }
                        ),
                        actual=repr(
                            {
                                "node_version_id": candidate.node_version_id,
                                "rail": candidate.rail,
                            }
                        ),
                    )
                )
    return issues


def _finite_compare_declared_cell_domain(
    dataset: FiniteSelectionDataset,
    expected: FiniteSelectionIndex,
) -> list[FiniteSelectionCheckIssueRC0]:
    """Require the expected population to cover the declared question surface.

    The expected index is an external evidence input, not a selector result
    the checker may trust merely because its roots agree with an anchor.  A
    copied/malformed expected index could otherwise omit cells while retaining
    the dataset's metadata roots and pass the claimed-vs-expected comparison.
    ``dataset.cells()`` is only the typed Cartesian question surface; it does
    not derive candidates, choose results, or grant selection authority.
    """

    declared_cells = frozenset(cell.cell_id for cell in dataset.cells())
    expected_cells = frozenset(expected.rows)
    if declared_cells == expected_cells:
        return []
    return [
        _finite_check_issue(
            FiniteSelectionCheckCodeRC0.DECLARED_CELL_DOMAIN_MISMATCH,
            "finite_selection_dataset.cells",
            "externally expected finite index does not cover the declared question surface",
            expected=repr(sorted(declared_cells)),
            actual=repr(sorted(expected_cells)),
        )
    ]


def _compare_index_root_field(
    issues: list[FiniteSelectionCheckIssueRC0],
    field_name: str,
    expected_value: str,
    actual_value: str,
    dataset_value: str,
) -> None:
    """Compare one named finite root through explicit typed values."""

    if expected_value != actual_value:
        issues.append(
            _finite_check_issue(
                FiniteSelectionCheckCodeRC0.INDEX_ROOT_MISMATCH,
                field_name,
                "claimed finite index root differs from externally expected root",
                expected=expected_value,
                actual=actual_value,
            )
        )
    if dataset_value != expected_value:
        issues.append(
            _finite_check_issue(
                FiniteSelectionCheckCodeRC0.BINDING_MISMATCH,
                f"finite_selection_dataset.{field_name}",
                "dataset root differs from externally expected finite root",
                expected=str(dataset_value),
                actual=str(expected_value),
            )
        )


def _compare_anchor_root_field(
    issues: list[FiniteSelectionCheckIssueRC0],
    field_name: str,
    expected_root: str,
    actual_root: str,
) -> None:
    """Compare one externally supplied trust-anchor root."""

    if actual_root != expected_root:
        issues.append(
            _finite_check_issue(
                FiniteSelectionCheckCodeRC0.TRUST_ANCHOR_MISMATCH,
                field_name,
                "external expected root differs from supplied expected index root",
                expected=expected_root,
                actual=actual_root,
            )
        )


def check_finite_selection_universe_rc0(
    check_input: FiniteSelectionCheckInputRC0,
) -> FiniteSelectionCheckResultRC0:
    """Compare a claim with an externally supplied expected finite universe.

    The checker receives no parser, replay tree, source text, or producer
    status.  It compares claimed rows/candidate sets with a typed expected
    index and verifies every expected root against an out-of-pack anchor.
    Re-rooting a changed claimed pack therefore cannot pass.  A missing or
    directly self-referenced expected index remains ``NOT_COMPUTED`` because
    invoking the production selector here would not establish independence.
    """

    if type(check_input) is not FiniteSelectionCheckInputRC0:
        raise TypeError("finite checker input must be FiniteSelectionCheckInputRC0")
    if check_input.trust_anchor is None:
        return FiniteSelectionCheckResultRC0(
            status=FiniteSelectionVerificationStatusRC0.NOT_COMPUTED,
            issues=(
                _finite_check_issue(
                    FiniteSelectionCheckCodeRC0.TRUST_ANCHOR_MISSING,
                    "finite_selection_trust_anchor",
                    "exact finite verification requires an out-of-pack expected root anchor",
                ),
            ),
        )
    if check_input.expected_index is None:
        return FiniteSelectionCheckResultRC0(
            status=FiniteSelectionVerificationStatusRC0.NOT_COMPUTED,
            issues=(
                _finite_check_issue(
                    FiniteSelectionCheckCodeRC0.EXPECTED_UNIVERSE_MISSING,
                    "finite_selection_expected_universe",
                    "finite qualification requires an externally supplied expected index",
                ),
            ),
        )
    if check_input.expected_index is check_input.claimed_index:
        return FiniteSelectionCheckResultRC0(
            status=FiniteSelectionVerificationStatusRC0.NOT_COMPUTED,
            issues=(
                _finite_check_issue(
                    FiniteSelectionCheckCodeRC0.EXPECTED_UNIVERSE_SELF_REFERENCE,
                    "finite_selection_expected_universe",
                    "expected finite index must not be the claimed index object",
                ),
            ),
        )
    anchor = check_input.trust_anchor
    if anchor.derivation_rule_id != "lawvm.selection.finite.v1":
        return FiniteSelectionCheckResultRC0(
            status=FiniteSelectionVerificationStatusRC0.MISMATCH,
            issues=(
                _finite_check_issue(
                    FiniteSelectionCheckCodeRC0.DERIVATION_RULE_MISMATCH,
                    "finite_selection_trust_anchor.derivation_rule_id",
                    "trust anchor names an unregistered finite derivation rule",
                    expected="lawvm.selection.finite.v1",
                    actual=anchor.derivation_rule_id,
                ),
            ),
        )
    expected = check_input.expected_index
    issues = _finite_compare_claimed_index(check_input.claimed_index, expected)
    issues.extend(
        _finite_compare_candidate_fact_closure(
            check_input.dataset,
            check_input.claimed_index,
            index_name="claimed_index",
        )
    )
    issues.extend(
        _finite_compare_candidate_fact_closure(
            check_input.dataset,
            expected,
            index_name="expected_index",
        )
    )
    issues.extend(_finite_compare_declared_cell_domain(check_input.dataset, expected))
    expected_binding_root = expected.binding.binding_id
    actual_binding_root = check_input.claimed_index.binding.binding_id
    if expected_binding_root != actual_binding_root:
        issues.append(
            _finite_check_issue(
                FiniteSelectionCheckCodeRC0.BINDING_MISMATCH,
                "selection_binding",
                "claimed source/time/account binding differs from externally expected binding",
                expected=expected_binding_root,
                actual=actual_binding_root,
            )
        )
    dataset_binding_root = check_input.dataset.binding.binding_id
    if dataset_binding_root != expected_binding_root:
        issues.append(
            _finite_check_issue(
                FiniteSelectionCheckCodeRC0.BINDING_MISMATCH,
                "finite_selection_dataset",
                "dataset source/time/account binding differs from externally expected binding",
                expected=dataset_binding_root,
                actual=expected_binding_root,
            )
        )
    _compare_index_root_field(
        issues,
        "profile_root",
        expected.profile_root,
        check_input.claimed_index.profile_root,
        check_input.dataset.profile_root,
    )
    _compare_index_root_field(
        issues,
        "fact_root",
        expected.fact_root,
        check_input.claimed_index.fact_root,
        check_input.dataset.fact_root,
    )
    _compare_index_root_field(
        issues,
        "scope_predicate_root",
        expected.scope_predicate_root,
        check_input.claimed_index.scope_predicate_root,
        check_input.dataset.scope_predicate_root,
    )
    _compare_index_root_field(
        issues,
        "scope_query_root",
        expected.scope_query_root,
        check_input.claimed_index.scope_query_root,
        check_input.dataset.scope_query_root,
    )
    _compare_index_root_field(
        issues,
        "residual_policy_root",
        expected.residual_policy_root,
        check_input.claimed_index.residual_policy_root,
        check_input.dataset.residual_policy_root,
    )
    _compare_index_root_field(
        issues,
        "precedence_override_root",
        expected.precedence_override_root,
        check_input.claimed_index.precedence_override_root,
        check_input.dataset.precedence_override_root,
    )
    _compare_index_root_field(
        issues,
        "effect_boundary_root",
        expected.effect_boundary_root,
        check_input.claimed_index.effect_boundary_root,
        check_input.dataset.effect_boundary_root,
    )
    _compare_index_root_field(
        issues,
        "account_boundary_root",
        expected.account_boundary_root,
        check_input.claimed_index.account_boundary_root,
        check_input.dataset.account_boundary_root,
    )
    _compare_anchor_root_field(
        issues,
        "source_bundle_root",
        expected.binding.source_bundle_root,
        anchor.source_bundle_root,
    )
    _compare_anchor_root_field(
        issues,
        "profile_root",
        expected.profile_root,
        anchor.profile_root,
    )
    _compare_anchor_root_field(
        issues,
        "fact_root",
        expected.fact_root,
        anchor.fact_root,
    )
    _compare_anchor_root_field(
        issues,
        "scope_predicate_root",
        expected.scope_predicate_root,
        anchor.scope_predicate_root,
    )
    _compare_anchor_root_field(
        issues,
        "scope_query_root",
        expected.scope_query_root,
        anchor.scope_query_root,
    )
    _compare_anchor_root_field(
        issues,
        "residual_policy_root",
        expected.residual_policy_root,
        anchor.residual_policy_root,
    )
    _compare_anchor_root_field(
        issues,
        "precedence_override_root",
        expected.precedence_override_root,
        anchor.precedence_override_root,
    )
    _compare_anchor_root_field(
        issues,
        "effect_boundary_root",
        expected.effect_boundary_root,
        anchor.effect_boundary_root,
    )
    _compare_anchor_root_field(
        issues,
        "account_boundary_root",
        expected.account_boundary_root,
        anchor.account_boundary_root,
    )
    _compare_anchor_root_field(
        issues,
        "candidate_universe_root",
        expected.candidate_universe_root,
        anchor.candidate_universe_root,
    )
    _compare_anchor_root_field(
        issues,
        "selection_universe_root",
        expected.selection_universe_root,
        anchor.selection_universe_root,
    )

    ordered = tuple(
        sorted(
            issues,
            key=lambda issue: (
                issue.code.value,
                issue.subject,
                issue.detail,
                issue.expected or "",
                issue.actual or "",
            ),
        )
    )
    return FiniteSelectionCheckResultRC0(
        status=(
            FiniteSelectionVerificationStatusRC0.VERIFIED_EXACT
            if not ordered
            else FiniteSelectionVerificationStatusRC0.MISMATCH
        ),
        issues=ordered,
        expected_index_root=expected.finite_index_root,
    )


def verify_finite_selection_universe_rc0(
    check_input: FiniteSelectionCheckInputRC0,
) -> FiniteSelectionCheckResultRC0:
    """Alias for callers that use verifier terminology."""

    return check_finite_selection_universe_rc0(check_input)


class FiniteSelectionUniverseCheckerRC0:
    """Named stateless checker facade for the FS5 seam."""

    @staticmethod
    def check(check_input: FiniteSelectionCheckInputRC0) -> FiniteSelectionCheckResultRC0:
        return check_finite_selection_universe_rc0(check_input)


__all__ += [
    "FiniteSelectionCheckCodeRC0",
    "FiniteSelectionCheckInputRC0",
    "FiniteSelectionCheckIssueRC0",
    "FiniteSelectionCheckResultRC0",
    "FiniteSelectionTrustAnchorRC0",
    "FiniteSelectionUniverseCheckerRC0",
    "FiniteSelectionVerificationStatusRC0",
    "check_finite_selection_universe_rc0",
    "verify_finite_selection_universe_rc0",
]
