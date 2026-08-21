"""Private RC0 selection-candidate completeness commitment.

This module defines only the versioned aggregate identity and checker-local
trust anchor.  It does not parse law, select a version, or authorize replay.
The producer's manifest root is an author declaration; independent status
exists only when a checker recomputes the root from canonical state rows and
matches an anchor supplied outside the pack under check.

Bank trigger: the real export→load→check seam detects coherent population
deletion/addition after every pack root is rebuilt.
Stop trigger: public schema/root freeze, self-derived anchors, generic
scope/precedence interpretation, or clean/qualified certification.
Deletion trigger: a ratified heterogeneous cell/universe schema replaces RC0
with an explicit identity crosswalk and semantic-equivalence gate.
"""

import enum
from dataclasses import dataclass, field as dataclass_field, replace

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import RootError, leaf_hash, map_root, set_root

SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0 = (
    "lawvm.selection_candidate_universe.exact_singleton_fact.rc0"
)
SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0 = (
    "selection_candidate_universe_root_rc0"
)

_MEMBER_DOMAIN = "selection_candidate_universe_member_rc0"
_CELL_POPULATION_DOMAIN = "selection_candidate_universe_cell_population_rc0"

IntervalRC0 = tuple[str, str | None]

class SelectionCandidateUniverseRC0Error(ValueError):
    """The producer attempted to build a non-map candidate universe."""


class SelectionUniverseVerificationStatusRC0(enum.Enum):
    VERIFIED_EXACT = "VERIFIED_EXACT"
    MISMATCH = "MISMATCH"
    NOT_COMPUTED = "NOT_COMPUTED"


class SelectionUniverseVerificationCodeRC0(enum.Enum):
    INPUT_MISSING = "INPUT_MISSING"
    UNSUPPORTED_LANE = "UNSUPPORTED_LANE"
    POPULATION_MISMATCH = "POPULATION_MISMATCH"
    DECLARATION_MISMATCH = "DECLARATION_MISMATCH"
    TRUST_ANCHOR_MISMATCH = "TRUST_ANCHOR_MISMATCH"


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionUniverseVerificationIssueRC0:
    code: SelectionUniverseVerificationCodeRC0
    subject: str
    detail: str

    def __post_init__(self) -> None:
        if type(self.code) is not SelectionUniverseVerificationCodeRC0:
            raise TypeError("selection-universe issue code must be the exact RC0 enum")
        if not isinstance(self.subject, str) or not self.subject:
            raise ValueError("selection-universe issue subject must be non-empty")
        if not isinstance(self.detail, str) or not self.detail:
            raise ValueError("selection-universe issue detail must be non-empty")


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionUniverseVerificationResultRC0:
    """Checker-owned exact-population result and its derived ownership.

    Address ownership is deliberately absent unless the exact universe
    verifies. Downstream totality must consume these fields, never re-read
    producer ``selection_status`` strings as authority.
    """

    selection_universe_status: SelectionUniverseVerificationStatusRC0
    derived_universe_root: str | None
    derivation_rule_id: str
    issues: tuple[SelectionUniverseVerificationIssueRC0, ...]
    checker_derived_selected_address_ids: tuple[str, ...] = ()
    result_root: str = dataclass_field(init=False)

    def __post_init__(self) -> None:
        if (
            type(self.selection_universe_status)
            is not SelectionUniverseVerificationStatusRC0
        ):
            raise TypeError("selection-universe status must be the exact RC0 enum")
        if self.derivation_rule_id != SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0:
            raise ValueError("selection-universe result names the wrong derivation rule")
        if type(self.issues) is not tuple or any(
            type(issue) is not SelectionUniverseVerificationIssueRC0
            for issue in self.issues
        ):
            raise TypeError("selection-universe issues must be exact typed RC0 issues")
        for field_name in (
            "checker_derived_selected_address_ids",
        ):
            values = getattr(self, field_name)
            if (
                type(values) is not tuple
                or any(
                    type(value) is not str or not value or value != value.strip()
                    for value in values
                )
                or values != tuple(sorted(set(values)))
            ):
                raise ValueError(
                    f"{field_name} must be a sorted unique tuple of exact addresses"
                )
        if self.derived_universe_root is not None:
            if type(self.derived_universe_root) is not str:
                raise TypeError("derived selection-universe root must be an exact string")
            if not _is_canonical_sha256(self.derived_universe_root):
                raise ValueError(
                    "derived selection-universe root must be canonical lowercase sha256"
                )
        if (
            self.selection_universe_status
            is SelectionUniverseVerificationStatusRC0.VERIFIED_EXACT
        ):
            if self.derived_universe_root is None or self.issues:
                raise ValueError(
                    "VERIFIED_EXACT requires one canonical root and zero issues"
                )
        elif not self.issues:
            raise ValueError(
                "non-verified selection-universe result requires a typed issue"
            )
        elif (
            self.checker_derived_selected_address_ids
        ):
            raise ValueError(
                "non-verified selection-universe result cannot carry ownership"
            )
        object.__setattr__(
            self,
            "result_root",
            leaf_hash("selection_universe_verification_result_rc0", self._body()),
        )

    def with_fields(self, **changes: object) -> "SelectionUniverseVerificationResultRC0":
        """Named successor: patch init fields; ``result_root`` recomputes via post_init."""
        allowed = {
            "selection_universe_status",
            "derived_universe_root",
            "derivation_rule_id",
            "issues",
            "checker_derived_selected_address_ids",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "SelectionUniverseVerificationResultRC0.with_fields() got unexpected "
                "field(s): " + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.selection_universe_verification_result.rc0",
            "selection_universe_status": self.selection_universe_status.value,
            "derived_universe_root": self.derived_universe_root,
            "derivation_rule_id": self.derivation_rule_id,
            "issues": [
                {
                    "code": issue.code.value,
                    "subject": issue.subject,
                    "detail": issue.detail,
                }
                for issue in self.issues
            ],
            "checker_derived_selected_address_ids": list(
                self.checker_derived_selected_address_ids
            ),
        }

    def recompute_result_root(self) -> str:
        return leaf_hash("selection_universe_verification_result_rc0", self._body())

    def result_root_matches_body(self) -> bool:
        try:
            return type(self.result_root) is str and self.result_root == self.recompute_result_root()
        except (AttributeError, TypeError, ValueError):
            return False

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "result_root": self.result_root}


def _is_canonical_sha256(value: str) -> bool:
    prefix = "sha256:"
    digest = value[len(prefix) :] if value.startswith(prefix) else ""
    return len(digest) == 64 and all(
        character in "0123456789abcdef" for character in digest
    )


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionCandidateUniverseMemberRC0:
    """One checker-reconstructible exact-cell population member."""

    cell_id: str
    fact_id: str
    node_version_id: str
    rail: str
    effect_interval: IntervalRC0
    scope_predicate_id: str

    def to_leaf_body(self) -> dict[str, JsonValue]:
        return {
            "rule_id": SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0,
            "fact_id": self.fact_id,
            "node_version_id": self.node_version_id,
            "rail": self.rail,
            "effect_interval": [
                self.effect_interval[0],
                self.effect_interval[1],
            ],
            "scope_predicate_id": self.scope_predicate_id,
        }

    @property
    def member_leaf_hash(self) -> str:
        return leaf_hash(_MEMBER_DOMAIN, self.to_leaf_body())

    @property
    def cell_population_root(self) -> str:
        # RC0 admits exactly one fact per cell. The SetRoot shape deliberately
        # survives into the heterogeneous successor without changing fact
        # identity or silently collapsing projection-equivalent facts.
        return set_root(_CELL_POPULATION_DOMAIN, [self.member_leaf_hash])


@dataclass(frozen=True, slots=True, match_args=False)
class SelectionCompletenessTrustAnchorRC0:
    """Out-of-pack expected roots; never construct this from the checked pack."""

    expected_universe_root: str
    expected_selection_profile_root: str
    expected_source_bundle_root: str
    derivation_rule_id: str = SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0


def build_selection_candidate_universe_root_rc0(
    members: tuple[SelectionCandidateUniverseMemberRC0, ...],
) -> str:
    """MapRoot(cell_id → exact fact-bearing singleton population root)."""

    by_cell: dict[str, str] = {}
    for member in members:
        if member.cell_id in by_cell:
            raise SelectionCandidateUniverseRC0Error(
                f"duplicate RC0 selection cell {member.cell_id!r}"
            )
        by_cell[member.cell_id] = member.cell_population_root
    try:
        return map_root(SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0, by_cell)
    except RootError as exc:
        raise SelectionCandidateUniverseRC0Error(str(exc)) from exc


__all__ = [
    "SELECTION_CANDIDATE_UNIVERSE_ROOT_NAME_RC0",
    "SELECTION_CANDIDATE_UNIVERSE_RULE_ID_RC0",
    "SelectionCandidateUniverseMemberRC0",
    "SelectionCandidateUniverseRC0Error",
    "SelectionCompletenessTrustAnchorRC0",
    "SelectionUniverseVerificationCodeRC0",
    "SelectionUniverseVerificationIssueRC0",
    "SelectionUniverseVerificationResultRC0",
    "SelectionUniverseVerificationStatusRC0",
    "build_selection_candidate_universe_root_rc0",
]
