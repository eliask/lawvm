"""External expected-universe seam for the bounded FI pilot candidate account.

The FI pilot currently owns a closed ``compiler_emitted_interpretations``
population.  That is not an independent census of all interpretations (or a
finite legal-selection universe).  This module makes the missing owner seam
explicit without rebuilding the parser/selector:

* an external owner may supply an exact account-head/universe commitment;
* the checker compares that commitment with the production account's typed
  roots and conserved candidate lanes;
* no expected value is derived from the candidate, and no selector, parser,
  producer reconstitution, or raw source text is called by the checker;
* absent external commitments remain ``NOT_COMPUTED`` with one typed residual
  per required owner commitment, including the finite question-surface cell
  domain (which the compiler-emitted candidate account does not own).

The result is evidence only.  It cannot authorize replay, promotion, or
mutation.  A future FI source/selection owner can implement the external
``FiPilotCandidateAccountExpectedUniverse`` contract without changing the
candidate account's identity schema.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, TypeAlias

from lawvm.core.promotion_chain_carriers.hashing import is_content_hash
from lawvm.finland.fi_candidate_account import (
    FiCandidateAccount,
    FiCandidateAccountRejection,
)

FI_DRAFT_EXTERNAL_UNIVERSE_RULE_ID = (
    "fi.pilot.external_candidate_account_universe.v1"
)


class FiCandidateUniverseCheckStatus(StrEnum):
    """Status of the non-authorizing external-universe check."""

    VERIFIED_EXACT = "verified_exact"
    MISMATCH = "mismatch"
    NOT_COMPUTED = "not_computed"


class FiCandidateUniverseCommitment(StrEnum):
    """Each value names an independent owner fact the FI lane needs."""

    FINITE_CELL_DOMAIN = "finite_question_surface_cell_domain"
    ACCOUNT_HEAD = "account_head_root"
    OCCURRENCE_ACCOUNT = "occurrence_account_root"
    PRELOWERING_POPULATION = "prelowering_population_root"
    SOURCE_WITNESS_SET = "source_witness_set_id"
    CANDIDATE_SET = "candidate_set_root"
    CANDIDATE_LANES = "candidate_lane_partition"
    SELECTED_CLAIM = "selected_candidate_id"
    FRONTIER_RESIDUALS = "frontier_residual_ids"


class FiCandidateUniverseCheckCode(StrEnum):
    """Typed checker findings; none carries execution authority."""

    INPUT_TYPE = "fi_pilot_candidate_universe_input_type"
    EXPECTED_OWNER_MISSING = "fi_pilot_candidate_universe_expected_owner_missing"
    FINITE_CELL_DOMAIN_OWNER_MISSING = (
        "fi_pilot_candidate_universe_finite_cell_domain_owner_missing"
    )
    EXPECTED_OWNER_TYPE = "fi_pilot_candidate_universe_expected_owner_type"
    EXPECTED_OWNER_RULE = "fi_pilot_candidate_universe_expected_owner_rule"
    CANDIDATE_UNAVAILABLE = "fi_pilot_candidate_universe_candidate_unavailable"
    ACCOUNT_HEAD_MISMATCH = "fi_pilot_candidate_universe_account_head_mismatch"
    OCCURRENCE_ACCOUNT_MISMATCH = (
        "fi_pilot_candidate_universe_occurrence_account_mismatch"
    )
    PRELOWERING_POPULATION_MISMATCH = (
        "fi_pilot_candidate_universe_prelowering_population_mismatch"
    )
    SOURCE_WITNESS_SET_MISMATCH = (
        "fi_pilot_candidate_universe_source_witness_set_mismatch"
    )
    CANDIDATE_SET_MISMATCH = "fi_pilot_candidate_universe_candidate_set_mismatch"
    CANDIDATE_LANES_MISMATCH = "fi_pilot_candidate_universe_candidate_lanes_mismatch"
    SELECTED_CLAIM_MISMATCH = "fi_pilot_candidate_universe_selected_claim_mismatch"
    FRONTIER_RESIDUALS_MISMATCH = (
        "fi_pilot_candidate_universe_frontier_residuals_mismatch"
    )


class FiCandidateUniverseCheckerError(ValueError):
    """Malformed expected-universe/checker input."""


def _required_text(value: str, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != value.strip():
        raise FiCandidateUniverseCheckerError(
            f"{field_name} must be non-empty stripped text"
        )
    return value


def _required_hash(value: str, field_name: str) -> str:
    text = _required_text(value, field_name)
    if not is_content_hash(text):
        raise FiCandidateUniverseCheckerError(
            f"{field_name} must be a canonical content hash"
        )
    return text


def _candidate_id_tuple(value: tuple[str, ...], field_name: str) -> tuple[str, ...]:
    if type(value) is not tuple:
        raise FiCandidateUniverseCheckerError(
            f"{field_name} must be tuple[str, ...]"
        )
    result: list[str] = []
    for item in value:
        result.append(_required_text(item, f"{field_name} member"))
    if len(result) != len(set(result)):
        raise FiCandidateUniverseCheckerError(
            f"{field_name} must not contain duplicate candidate ids"
        )
    return tuple(sorted(result))


@dataclass(frozen=True, slots=True)
class FiCandidateAccountExpectedUniverse:
    """Caller-owned exact expectation for the FI candidate account.

    This carrier deliberately has no ``from_account`` constructor.  The
    source/selection owner must provide these commitments from a separately
    governed census.  A producer-side root copied into this object is not an
    independent qualification witness merely because the hashes match.
    """

    owner_ref: str
    derivation_rule_id: str
    account_head_root: str
    occurrence_account_root: str
    prelowering_population_root: str
    source_witness_set_id: str
    candidate_set_root: str
    accepted_candidate_ids: tuple[str, ...]
    rejected_candidate_ids: tuple[str, ...]
    pending_candidate_ids: tuple[str, ...]
    selected_candidate_id: str
    frontier_residual_ids: tuple[str, ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _required_text(self.owner_ref, "owner_ref")
        _required_text(self.derivation_rule_id, "derivation_rule_id")
        if self.derivation_rule_id != FI_DRAFT_EXTERNAL_UNIVERSE_RULE_ID:
            raise FiCandidateUniverseCheckerError(
                "derivation_rule_id is outside the registered FI external-universe lane"
            )
        for field_name, value in (
            ("account_head_root", self.account_head_root),
            ("occurrence_account_root", self.occurrence_account_root),
            ("prelowering_population_root", self.prelowering_population_root),
            ("source_witness_set_id", self.source_witness_set_id),
            ("candidate_set_root", self.candidate_set_root),
        ):
            _required_hash(value, field_name)
        for field_name, value in (
            ("accepted_candidate_ids", self.accepted_candidate_ids),
            ("rejected_candidate_ids", self.rejected_candidate_ids),
            ("pending_candidate_ids", self.pending_candidate_ids),
            ("frontier_residual_ids", self.frontier_residual_ids),
        ):
            _candidate_id_tuple(value, field_name)
        _required_text(self.selected_candidate_id, "selected_candidate_id")

    def canonical_lane_partition(self) -> tuple[tuple[str, ...], ...]:
        """Return canonical lane identities without collapsing lane ownership."""

        return (
            _candidate_id_tuple(self.accepted_candidate_ids, "accepted_candidate_ids"),
            _candidate_id_tuple(self.rejected_candidate_ids, "rejected_candidate_ids"),
            _candidate_id_tuple(self.pending_candidate_ids, "pending_candidate_ids"),
        )


@dataclass(frozen=True, slots=True)
class FiCandidateUniverseCheckInput:
    """Production candidate plus an optional external expected universe."""

    candidate_result: (
        FiCandidateAccount | FiCandidateAccountRejection | None
    )
    expected: FiCandidateAccountExpectedUniverse | None = None

    @property
    def replay_authorized(self) -> bool:
        return False


@dataclass(frozen=True, slots=True)
class FiCandidateUniverseOwnerRequirement:
    """A concrete commitment still needed from an independent owner."""

    commitment: FiCandidateUniverseCommitment
    owner_role: str
    subject: str
    detail: str
    requirement_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.commitment, FiCandidateUniverseCommitment):
            raise FiCandidateUniverseCheckerError(
                "requirement.commitment must be FiPilotCandidateUniverseCommitment"
            )
        _required_text(self.owner_role, "requirement.owner_role")
        _required_text(self.subject, "requirement.subject")
        _required_text(self.detail, "requirement.detail")
        object.__setattr__(
            self,
            "requirement_id",
            ":".join(("fi_pilot_candidate_universe", self.commitment.value, self.subject)),
        )


@dataclass(frozen=True, slots=True)
class FiCandidateUniverseCheckIssue:
    """One typed external-universe finding."""

    code: FiCandidateUniverseCheckCode
    subject: str
    detail: str
    commitment: FiCandidateUniverseCommitment | None = None
    expected: str | None = None
    actual: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.code, FiCandidateUniverseCheckCode):
            raise FiCandidateUniverseCheckerError(
                "issue.code must be FiPilotCandidateUniverseCheckCode"
            )
        _required_text(self.subject, "issue.subject")
        _required_text(self.detail, "issue.detail")
        if self.commitment is not None and not isinstance(
            self.commitment, FiCandidateUniverseCommitment
        ):
            raise FiCandidateUniverseCheckerError(
                "issue.commitment must be FiPilotCandidateUniverseCommitment or None"
            )
        if self.expected is not None:
            _required_text(self.expected, "issue.expected")
        if self.actual is not None:
            _required_text(self.actual, "issue.actual")


@dataclass(frozen=True, slots=True)
class FiCandidateUniverseCheckResult:
    """Evidence-only result retaining missing owner commitments."""

    status: FiCandidateUniverseCheckStatus
    issues: tuple[FiCandidateUniverseCheckIssue, ...]
    missing_owner_commitments: tuple[FiCandidateUniverseOwnerRequirement, ...]
    actual_account_head_root: str | None
    derivation_rule_id: str = FI_DRAFT_EXTERNAL_UNIVERSE_RULE_ID

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, FiCandidateUniverseCheckStatus):
            raise FiCandidateUniverseCheckerError("status is not registered")
        if type(self.issues) is not tuple or any(
            type(item) is not FiCandidateUniverseCheckIssue
            for item in self.issues
        ):
            raise FiCandidateUniverseCheckerError(
                "issues must be tuple[FiPilotCandidateUniverseCheckIssue, ...]"
            )
        if type(self.missing_owner_commitments) is not tuple or any(
            type(item) is not FiCandidateUniverseOwnerRequirement
            for item in self.missing_owner_commitments
        ):
            raise FiCandidateUniverseCheckerError(
                "missing_owner_commitments must be typed tuple"
            )
        if self.actual_account_head_root is not None:
            _required_hash(self.actual_account_head_root, "actual_account_head_root")
        if self.derivation_rule_id != FI_DRAFT_EXTERNAL_UNIVERSE_RULE_ID:
            raise FiCandidateUniverseCheckerError(
                "result derivation_rule_id is outside the registered lane"
            )

    @property
    def valid(self) -> bool:
        return (
            self.status is FiCandidateUniverseCheckStatus.VERIFIED_EXACT
            and not self.issues
            and not self.missing_owner_commitments
        )

    def has_code(self, code: FiCandidateUniverseCheckCode) -> bool:
        return any(issue.code is code for issue in self.issues)


_REQUIRED_OWNER_COMMITMENTS: tuple[
    tuple[FiCandidateUniverseCommitment, str, str], ...
] = (
    (
        FiCandidateUniverseCommitment.FINITE_CELL_DOMAIN,
        "finite-selection question-surface owner",
        "the exact declared finite cell domain (address, branch, profile, scope, effect, and account coordinates) independently enumerated for this subject",
    ),
    (
        FiCandidateUniverseCommitment.ACCOUNT_HEAD,
        "source-account owner",
        "an independently owned FI candidate-account head root",
    ),
    (
        FiCandidateUniverseCommitment.OCCURRENCE_ACCOUNT,
        "source-occurrence owner",
        "the exact source-occurrence account root bound to the census",
    ),
    (
        FiCandidateUniverseCommitment.PRELOWERING_POPULATION,
        "FI extraction/parser census owner",
        "the complete typed ClauseAST leaf population root",
    ),
    (
        FiCandidateUniverseCommitment.SOURCE_WITNESS_SET,
        "source-witness owner",
        "the source witness-set id for the expected candidate population",
    ),
    (
        FiCandidateUniverseCommitment.CANDIDATE_SET,
        "candidate-population owner",
        "the candidate-set root from the separately produced census",
    ),
    (
        FiCandidateUniverseCommitment.CANDIDATE_LANES,
        "candidate-population owner",
        "accepted, rejected, and pending candidate ids with lane ownership",
    ),
    (
        FiCandidateUniverseCommitment.SELECTED_CLAIM,
        "selection owner",
        "the selected candidate id from the independently bounded universe",
    ),
    (
        FiCandidateUniverseCommitment.FRONTIER_RESIDUALS,
        "qualification owner",
        "the complete frontier residual id population for this subject",
    ),
)


def _missing_owner_requirements() -> tuple[
    FiCandidateUniverseOwnerRequirement, ...
]:
    return tuple(
        FiCandidateUniverseOwnerRequirement(
            commitment=commitment,
            owner_role=owner_role,
            subject="fi:2000/1021",
            detail=detail,
        )
        for commitment, owner_role, detail in _REQUIRED_OWNER_COMMITMENTS
    )


def _missing_owner_issues(
    requirements: tuple[FiCandidateUniverseOwnerRequirement, ...],
) -> tuple[FiCandidateUniverseCheckIssue, ...]:
    return tuple(
        FiCandidateUniverseCheckIssue(
            code=(
                FiCandidateUniverseCheckCode.FINITE_CELL_DOMAIN_OWNER_MISSING
                if requirement.commitment
                is FiCandidateUniverseCommitment.FINITE_CELL_DOMAIN
                else FiCandidateUniverseCheckCode.EXPECTED_OWNER_MISSING
            ),
            subject=requirement.subject,
            detail=(
                f"{requirement.owner_role} has not supplied "
                f"{requirement.commitment.value}: {requirement.detail}"
            ),
            commitment=requirement.commitment,
        )
        for requirement in requirements
    )


def _actual_lanes(
    candidate: FiCandidateAccount,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    candidate_partition = candidate.candidate_set.candidates
    accepted = tuple(sorted(item.candidate_id for item in candidate_partition.accepted_items))
    rejected = tuple(sorted(item.item.candidate_id for item in candidate_partition.rejected_items))
    pending = tuple(sorted(item.item.candidate_id for item in candidate_partition.pending_items))
    return accepted, rejected, pending


def _compare(
    candidate: FiCandidateAccount,
    expected: FiCandidateAccountExpectedUniverse,
) -> tuple[FiCandidateUniverseCheckIssue, ...]:
    issues: list[FiCandidateUniverseCheckIssue] = []

    def compare_hash(
        commitment: FiCandidateUniverseCommitment,
        code: FiCandidateUniverseCheckCode,
        subject: str,
        actual: str,
        expected_value: str,
    ) -> None:
        if actual != expected_value:
            issues.append(
                FiCandidateUniverseCheckIssue(
                    code=code,
                    subject=subject,
                    detail=f"{commitment.value} differs from the external owner",
                    commitment=commitment,
                    expected=expected_value,
                    actual=actual,
                )
            )

    compare_hash(
        FiCandidateUniverseCommitment.ACCOUNT_HEAD,
        FiCandidateUniverseCheckCode.ACCOUNT_HEAD_MISMATCH,
        "candidate.account_root",
        candidate.account_root,
        expected.account_head_root,
    )
    compare_hash(
        FiCandidateUniverseCommitment.OCCURRENCE_ACCOUNT,
        FiCandidateUniverseCheckCode.OCCURRENCE_ACCOUNT_MISMATCH,
        "candidate.occurrence_account_root",
        candidate.occurrence_account_root,
        expected.occurrence_account_root,
    )
    compare_hash(
        FiCandidateUniverseCommitment.PRELOWERING_POPULATION,
        FiCandidateUniverseCheckCode.PRELOWERING_POPULATION_MISMATCH,
        "candidate.prelowering_population.population_root",
        candidate.prelowering_population.population_root,
        expected.prelowering_population_root,
    )
    compare_hash(
        FiCandidateUniverseCommitment.SOURCE_WITNESS_SET,
        FiCandidateUniverseCheckCode.SOURCE_WITNESS_SET_MISMATCH,
        "candidate.source_witness_set.source_witness_set_id",
        candidate.source_witness_set.source_witness_set_id,
        expected.source_witness_set_id,
    )
    compare_hash(
        FiCandidateUniverseCommitment.CANDIDATE_SET,
        FiCandidateUniverseCheckCode.CANDIDATE_SET_MISMATCH,
        "candidate.candidate_set.candidate_set_hash",
        candidate.candidate_set.candidate_set_hash,
        expected.candidate_set_root,
    )

    expected_lanes = expected.canonical_lane_partition()
    actual_lanes = _actual_lanes(candidate)
    if actual_lanes != expected_lanes:
        issues.append(
            FiCandidateUniverseCheckIssue(
                code=FiCandidateUniverseCheckCode.CANDIDATE_LANES_MISMATCH,
                subject="candidate.candidate_set.candidates",
                detail="candidate lane partition differs from the external census",
                commitment=FiCandidateUniverseCommitment.CANDIDATE_LANES,
                expected=repr(expected_lanes),
                actual=repr(actual_lanes),
            )
        )
    actual_selected = candidate.selected_claim.candidate_id()
    if actual_selected != expected.selected_candidate_id:
        issues.append(
            FiCandidateUniverseCheckIssue(
                code=FiCandidateUniverseCheckCode.SELECTED_CLAIM_MISMATCH,
                subject="candidate.selected_claim.candidate_id",
                detail="selected candidate differs from the external selection owner",
                commitment=FiCandidateUniverseCommitment.SELECTED_CLAIM,
                expected=expected.selected_candidate_id,
                actual=actual_selected,
            )
        )
    actual_frontier = tuple(
        sorted(item.residual.residual_id for item in candidate.frontier_residuals)
    )
    expected_frontier = tuple(sorted(expected.frontier_residual_ids))
    if actual_frontier != expected_frontier:
        issues.append(
            FiCandidateUniverseCheckIssue(
                code=FiCandidateUniverseCheckCode.FRONTIER_RESIDUALS_MISMATCH,
                subject="candidate.frontier_residuals",
                detail="frontier residual ids differ from the external owner",
                commitment=FiCandidateUniverseCommitment.FRONTIER_RESIDUALS,
                expected=repr(expected_frontier),
                actual=repr(actual_frontier),
            )
        )
    return tuple(issues)


def check_fi_draft_candidate_universe(
    check_input: FiCandidateUniverseCheckInput,
) -> FiCandidateUniverseCheckResult:
    """Check a production FI account against caller-owned expectations.

    The checker does not construct an expectation from ``candidate_result``.
    With no external expectation it returns ``NOT_COMPUTED`` and all nine
    missing owner commitments, including the finite question-surface cell
    domain, which is the current production frontier.
    """

    if type(check_input) is not FiCandidateUniverseCheckInput:
        raise FiCandidateUniverseCheckerError(
            "check_input must be exactly FiPilotCandidateUniverseCheckInput"
        )
    candidate_result = check_input.candidate_result
    actual_root = (
        candidate_result.account_root
        if type(candidate_result) is FiCandidateAccount
        else None
    )
    if type(candidate_result) is not FiCandidateAccount:
        issue = FiCandidateUniverseCheckIssue(
            code=FiCandidateUniverseCheckCode.CANDIDATE_UNAVAILABLE,
            subject="fi:2000/1021",
            detail="the production candidate account is not available as an exact account",
        )
        return FiCandidateUniverseCheckResult(
            status=FiCandidateUniverseCheckStatus.NOT_COMPUTED,
            issues=(issue,),
            missing_owner_commitments=(),
            actual_account_head_root=None,
        )
    expected = check_input.expected
    if expected is None:
        requirements = _missing_owner_requirements()
        return FiCandidateUniverseCheckResult(
            status=FiCandidateUniverseCheckStatus.NOT_COMPUTED,
            issues=_missing_owner_issues(requirements),
            missing_owner_commitments=requirements,
            actual_account_head_root=actual_root,
        )
    if type(expected) is not FiCandidateAccountExpectedUniverse:
        issue = FiCandidateUniverseCheckIssue(
            code=FiCandidateUniverseCheckCode.EXPECTED_OWNER_TYPE,
            subject="expected",
            detail="expected must be the exact external FI universe carrier",
        )
        return FiCandidateUniverseCheckResult(
            status=FiCandidateUniverseCheckStatus.NOT_COMPUTED,
            issues=(issue,),
            missing_owner_commitments=(),
            actual_account_head_root=actual_root,
        )
    issues = _compare(candidate_result, expected)
    return FiCandidateUniverseCheckResult(
        status=(
            FiCandidateUniverseCheckStatus.VERIFIED_EXACT
            if not issues
            else FiCandidateUniverseCheckStatus.MISMATCH
        ),
        issues=issues,
        missing_owner_commitments=(),
        actual_account_head_root=actual_root,
    )


FiCandidateUniverseCheckResultType: TypeAlias = FiCandidateUniverseCheckResult


__all__ = [
    "FI_DRAFT_EXTERNAL_UNIVERSE_RULE_ID",
    "FiCandidateAccountExpectedUniverse",
    "FiCandidateUniverseCheckCode",
    "FiCandidateUniverseCheckInput",
    "FiCandidateUniverseCheckIssue",
    "FiCandidateUniverseCheckResult",
    "FiCandidateUniverseCheckResultType",
    "FiCandidateUniverseCheckStatus",
    "FiCandidateUniverseCheckerError",
    "FiCandidateUniverseCommitment",
    "FiCandidateUniverseOwnerRequirement",
    "check_fi_draft_candidate_universe",
]
