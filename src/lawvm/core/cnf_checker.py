"""Independent expected-universe checking for CNF projections.

The constructive CNF producer in :mod:`lawvm.core.cnf_foundation` is useful
for building a projection, but a producer must not be allowed to define its
own completeness evidence.  This module is the small checker-side seam: a
caller supplies an independently committed expected universe and this module
reconstructs population commitments and the account root from the typed
projection rows.

The checker deliberately does not import or call ``project_selected_state``.
It does not select state, parse source, compare rendered text, or grant any
authority.  A matching digest is qualified only as a match against the exact
expected universe supplied to this invocation.  Missing or blocked rows stay
visible in the typed result.
"""

from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar

from lawvm.substrate.canonical_json import JsonValue
from collections.abc import Iterable

from lawvm.core.cnf_foundation import (
    CNF_AUTHORITY,
    CNFAccount,
    CNFDisposition,
    CNFProjection,
    CNFStatus,
)
from lawvm.substrate.roots import leaf_hash

_EXPECTED_UNIVERSE_DOMAIN = "lawvm.cnf.independent_expected_universe.v1"
_INPUT_POPULATION_DOMAIN = "cnf.foundation.input_population.v0"
_OUTPUT_POPULATION_DOMAIN = "cnf.foundation.output_population.v0"
_COVERAGE_DOMAIN = "cnf.foundation.coverage.v0"
_WITNESS_DOMAIN = "cnf.foundation.witness.v0"
_RESIDUAL_DOMAIN = "cnf.foundation.residual.v0"
_CNF_DOMAIN = "cnf.foundation.projection.v0"
_CHECK_RESULT_DOMAIN = "lawvm.cnf.independent_check_result.v1"


class CNFIndependentCheckError(ValueError):
    """Malformed independent-checker carrier."""


class CNFIndependentCheckStatus(StrEnum):
    VERIFIED = "verified"
    BLOCKED = "blocked"
    MISMATCH = "mismatch"
    UNSUPPORTED = "unsupported"
    UNCHECKABLE = "uncheckable"


class CNFIndependentCheckCode(StrEnum):
    INPUT_TYPE = "CNF.INDEPENDENT_CHECK_INPUT_TYPE"
    EXPECTED_UNIVERSE_TYPE = "CNF.INDEPENDENT_CHECK_EXPECTED_UNIVERSE_TYPE"
    EXPECTED_UNIVERSE_ROOT_MISMATCH = "CNF.INDEPENDENT_CHECK_EXPECTED_UNIVERSE_ROOT_MISMATCH"
    EXPECTED_DUPLICATE = "CNF.INDEPENDENT_CHECK_EXPECTED_DUPLICATE"
    ACTUAL_DUPLICATE = "CNF.INDEPENDENT_CHECK_ACTUAL_DUPLICATE"
    CONTEXT_MISMATCH = "CNF.INDEPENDENT_CHECK_CONTEXT_MISMATCH"
    PROFILE_MISMATCH = "CNF.INDEPENDENT_CHECK_PROFILE_MISMATCH"
    SELECTED_STATE_MISMATCH = "CNF.INDEPENDENT_CHECK_SELECTED_STATE_MISMATCH"
    STATUS_MISMATCH = "CNF.INDEPENDENT_CHECK_STATUS_MISMATCH"
    INPUT_POPULATION_MISMATCH = "CNF.INDEPENDENT_CHECK_INPUT_POPULATION_MISMATCH"
    DISPOSITION_POPULATION_MISMATCH = "CNF.INDEPENDENT_CHECK_DISPOSITION_POPULATION_MISMATCH"
    OUTPUT_POPULATION_MISMATCH = "CNF.INDEPENDENT_CHECK_OUTPUT_POPULATION_MISMATCH"
    WITNESS_POPULATION_MISMATCH = "CNF.INDEPENDENT_CHECK_WITNESS_POPULATION_MISMATCH"
    RESIDUAL_POPULATION_MISMATCH = "CNF.INDEPENDENT_CHECK_RESIDUAL_POPULATION_MISMATCH"
    ACCOUNT_ROOT_MISMATCH = "CNF.INDEPENDENT_CHECK_ACCOUNT_ROOT_MISMATCH"
    CNF_ROOT_MISMATCH = "CNF.INDEPENDENT_CHECK_CNF_ROOT_MISMATCH"
    BLOCKED_WITH_ROOT = "CNF.INDEPENDENT_CHECK_BLOCKED_WITH_ROOT"
    COMPLETE_WITH_RESIDUAL = "CNF.INDEPENDENT_CHECK_COMPLETE_WITH_RESIDUAL"
    # Same wire code as the in-process checker.  A COMPLETE row that still
    # carries a BLOCKED disposition is not a clean projection.
    COMPLETE_WITH_BLOCKED_DISPOSITION = "CNF.COMPLETE_WITH_BLOCKED_DISPOSITION"
    AUTHORITY_FLAG = "CNF.INDEPENDENT_CHECK_AUTHORITY_FLAG"


def _hash(value: JsonValue, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise CNFIndependentCheckError(f"{field_name} must be a sha256 content hash")
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise CNFIndependentCheckError(f"{field_name} has a non-hex digest") from exc
    return value


def _hashes(values: JsonValue, field_name: str) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise CNFIndependentCheckError(f"{field_name} must be exactly tuple[str, ...]")
    return tuple(_hash(value, f"{field_name}[]") for value in values)


def _status(value: JsonValue, field_name: str) -> str:
    if isinstance(value, CNFStatus):
        return value.value
    if type(value) is not str or value not in {item.value for item in CNFStatus}:
        raise CNFIndependentCheckError(f"{field_name} must be a CNFStatus value")
    return value


def _population_root(domain: str, values: Iterable[str]) -> str:
    """Rebuild the producer's population commitment without importing it."""

    ordered = sorted(_hash(value, "population member") for value in values)
    return leaf_hash(domain, {"members": ordered})


def _expected_universe_body(expected: CNFExpectedUniverse) -> dict[str, JsonValue]:
    return {
        "schema": "lawvm.cnf.independent_expected_universe.v1",
        "context_root": expected.context_root,
        "profile_root": expected.profile_root,
        "selected_state_root": expected.selected_state_root,
        "status": expected.status,
        "input_unit_hashes": list(expected.input_unit_hashes),
        "disposition_hashes": list(expected.disposition_hashes),
        "output_unit_hashes": list(expected.output_unit_hashes),
        "witness_ids": list(expected.witness_ids),
        "residual_ids": list(expected.residual_ids),
        "account_root": expected.account_root,
        "cnf_root": expected.cnf_root,
    }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFExpectedUniverse:
    """An externally supplied expected CNF population and root anchor.

    The checker retains caller order so duplicate expectations remain
    observable.  ``expected_universe_root`` is an input trust anchor; the
    checker independently recomputes ``recomputed_universe_root`` and never
    treats a root derived from this object as an authority capability.
    """

    context_root: str
    profile_root: str
    selected_state_root: str
    status: str
    input_unit_hashes: tuple[str, ...]
    disposition_hashes: tuple[str, ...]
    output_unit_hashes: tuple[str, ...]
    witness_ids: tuple[str, ...]
    residual_ids: tuple[str, ...]
    account_root: str
    cnf_root: str | None
    expected_universe_root: str
    recomputed_universe_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, 'context_root', _hash(self.context_root, "expected.context_root"))
        object.__setattr__(self, 'profile_root', _hash(self.profile_root, "expected.profile_root"))
        object.__setattr__(self, 'selected_state_root', _hash(self.selected_state_root, "expected.selected_state_root"))
        object.__setattr__(self, 'account_root', _hash(self.account_root, "expected.account_root"))
        object.__setattr__(self, 'expected_universe_root', _hash(self.expected_universe_root, "expected.expected_universe_root"))
        if self.cnf_root is not None:
            object.__setattr__(self, "cnf_root", _hash(self.cnf_root, "expected.cnf_root"))
        object.__setattr__(self, "status", _status(self.status, "expected.status"))
        object.__setattr__(self, 'input_unit_hashes', _hashes(self.input_unit_hashes, "expected.input_unit_hashes"))
        object.__setattr__(self, 'disposition_hashes', _hashes(self.disposition_hashes, "expected.disposition_hashes"))
        object.__setattr__(self, 'output_unit_hashes', _hashes(self.output_unit_hashes, "expected.output_unit_hashes"))
        object.__setattr__(self, 'witness_ids', _hashes(self.witness_ids, "expected.witness_ids"))
        object.__setattr__(self, 'residual_ids', _hashes(self.residual_ids, "expected.residual_ids"))
        object.__setattr__(self, "recomputed_universe_root", leaf_hash(_EXPECTED_UNIVERSE_DOMAIN, _expected_universe_body(self)))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **_expected_universe_body(self),
            "expected_universe_root": self.expected_universe_root,
            "recomputed_universe_root": self.recomputed_universe_root,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFIndependentCheckIssue:
    code: CNFIndependentCheckCode
    subject: str
    detail: str
    expected: str | None = None
    actual: str | None = None
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.code, CNFIndependentCheckCode):
            raise CNFIndependentCheckError("issue code must CNFIndependentCheckCode")
        if type(self.subject) is not str or not self.subject.strip():
            raise CNFIndependentCheckError("issue subject must be non-empty text")
        if type(self.detail) is not str or not self.detail.strip():
            raise CNFIndependentCheckError("issue detail must be non-empty text")
        for name, value in (("expected", self.expected), ("actual", self.actual)):
            if value is not None and type(value) is not str:
                raise CNFIndependentCheckError(f"issue {name} must be text or None")
        object.__setattr__(
            self,
            "residual_id",
            leaf_hash(
                "lawvm.cnf.independent_check_issue.v1",
                {
                    "code": self.code.value,
                    "subject": self.subject,
                    "detail": self.detail,
                    "expected": self.expected,
                    "actual": self.actual,
                },
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.cnf.independent_check_issue.v1",
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "expected": self.expected,
            "actual": self.actual,
            "residual_id": self.residual_id,
        }


def _require_cnf_status_issues_coupling(
    check_status: CNFIndependentCheckStatus,
    issues: tuple[CNFIndependentCheckIssue, ...],
) -> None:
    """Fail loud when status and the issue bag disagree (pro §6 / checker owner).

    Checker-derived law: VERIFIED/BLOCKED require an empty issue bag;
    MISMATCH/UNSUPPORTED/UNCHECKABLE require at least one issue. Direct
    construction must not advertise a contradictory positive result.
    """

    empty = not issues
    if check_status in {
        CNFIndependentCheckStatus.VERIFIED,
        CNFIndependentCheckStatus.BLOCKED,
    }:
        if not empty:
            raise CNFIndependentCheckError(
                f"status {check_status.value} forbids issues; got {len(issues)}"
            )
        return
    if check_status in {
        CNFIndependentCheckStatus.MISMATCH,
        CNFIndependentCheckStatus.UNSUPPORTED,
        CNFIndependentCheckStatus.UNCHECKABLE,
    }:
        if empty:
            raise CNFIndependentCheckError(
                f"status {check_status.value} requires at least one issue"
            )
        return
    raise CNFIndependentCheckError(f"unknown independent-check status {check_status!r}")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFIndependentCheckResult:
    status: CNFIndependentCheckStatus
    issues: tuple[CNFIndependentCheckIssue, ...]
    expected_universe_root: str
    actual_universe_root: str
    expected_account_root: str
    actual_account_root: str
    expected_cnf_root: str | None
    actual_cnf_root: str | None
    result_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, CNFIndependentCheckStatus):
            raise CNFIndependentCheckError("result status must CNFIndependentCheckStatus")
        if type(self.issues) is not tuple or not all(
            isinstance(issue, CNFIndependentCheckIssue) for issue in self.issues
        ):
            raise CNFIndependentCheckError("result issues must typed tuple")
        _require_cnf_status_issues_coupling(self.status, self.issues)
        object.__setattr__(self, 'expected_universe_root', _hash(self.expected_universe_root, "result.expected_universe_root"))
        object.__setattr__(self, 'actual_universe_root', _hash(self.actual_universe_root, "result.actual_universe_root"))
        object.__setattr__(self, 'expected_account_root', _hash(self.expected_account_root, "result.expected_account_root"))
        object.__setattr__(self, 'actual_account_root', _hash(self.actual_account_root, "result.actual_account_root"))
        value = self.expected_cnf_root
        if value is not None:
            object.__setattr__(self, 'expected_cnf_root', _hash(value, "result.expected_cnf_root"))
        value = self.actual_cnf_root
        if value is not None:
            object.__setattr__(self, 'actual_cnf_root', _hash(value, "result.actual_cnf_root"))
        object.__setattr__(self, "result_root", leaf_hash(_CHECK_RESULT_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": _CHECK_RESULT_DOMAIN,
            "status": self.status.value,
            "issues": [issue.to_canonical_dict() for issue in self.issues],
            "expected_universe_root": self.expected_universe_root,
            "actual_universe_root": self.actual_universe_root,
            "expected_account_root": self.expected_account_root,
            "actual_account_root": self.actual_account_root,
            "expected_cnf_root": self.expected_cnf_root,
            "actual_cnf_root": self.actual_cnf_root,
        }

    def recompute_result_root(self) -> str:
        """Rebuild the independent-check commitment from its typed body."""

        return leaf_hash(_CHECK_RESULT_DOMAIN, self._body())

    def result_root_matches_body(self) -> bool:
        """Detect stale or malformed post-construction result carriers."""

        try:
            return type(self.result_root) is str and self.result_root == self.recompute_result_root()
        except (AttributeError, TypeError, ValueError):
            return False

    @property
    def valid(self) -> bool:
        return (
            self.status in {CNFIndependentCheckStatus.VERIFIED, CNFIndependentCheckStatus.BLOCKED}
            and not self.issues
            and self.result_root_matches_body()
        )

    @property
    def blocked(self) -> bool:
        return self.status is CNFIndependentCheckStatus.BLOCKED

    def has_code(self, code: CNFIndependentCheckCode) -> bool:
        return any(issue.code is code for issue in self.issues)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._body(),
            "result_root": self.result_root,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def _duplicates(values: Iterable[str]) -> tuple[str, ...]:
    counts = Counter(values)
    return tuple(sorted(value for value, count in counts.items() if count > 1))


def _issue(
    code: CNFIndependentCheckCode,
    subject: str,
    detail: str,
    expected: str | None = None,
    actual: str | None = None,
) -> CNFIndependentCheckIssue:
    return CNFIndependentCheckIssue(code=code, subject=subject, detail=detail, expected=expected, actual=actual)


def check_cnf_projection_against_expected(
    projection: CNFProjection,
    expected: CNFExpectedUniverse,
) -> CNFIndependentCheckResult:
    """Check one projection against an independently supplied population.

    This is intentionally a separate entrypoint from
    :func:`project_selected_state` and does not import that producer.  The
    expected root, rows, and account root are all inputs to the check; no
    positive result is produced from producer output alone.
    """

    if type(projection) is not CNFProjection:
        issue = _issue(CNFIndependentCheckCode.INPUT_TYPE, "projection", "projection must be exactly CNFProjection")
        empty = _hash("sha256:" + "0" * 64, "empty")
        return CNFIndependentCheckResult(
            status=CNFIndependentCheckStatus.UNCHECKABLE,
            issues=(issue,),
            expected_universe_root=empty,
            actual_universe_root=empty,
            expected_account_root=empty,
            actual_account_root=empty,
            expected_cnf_root=None,
            actual_cnf_root=None,
        )
    if type(expected) is not CNFExpectedUniverse:
        issue = _issue(CNFIndependentCheckCode.EXPECTED_UNIVERSE_TYPE, "expected", "expected must be exactly CNFExpectedUniverse")
        actual_root = leaf_hash(_EXPECTED_UNIVERSE_DOMAIN, {"projection_root": projection.account_root})
        return CNFIndependentCheckResult(
            status=CNFIndependentCheckStatus.UNCHECKABLE,
            issues=(issue,),
            expected_universe_root=actual_root,
            actual_universe_root=actual_root,
            expected_account_root=projection.account_root,
            actual_account_root=projection.account_root,
            expected_cnf_root=projection.cnf_root,
            actual_cnf_root=projection.cnf_root,
        )

    issues: list[CNFIndependentCheckIssue] = []
    expected_root = expected.expected_universe_root
    actual_input = tuple(record.input_unit_hash for record in projection.dispositions)
    actual_dispositions = tuple(record.disposition_hash for record in projection.dispositions)
    actual_output = tuple(unit.output_unit_hash for unit in projection.projected_units)
    actual_witnesses = tuple(item.witness_id for item in projection.witnesses)
    actual_residuals = tuple(item.residual_id for item in projection.residuals)
    actual_body = {
        "schema": "lawvm.cnf.independent_expected_universe.v1",
        "context_root": projection.context_root,
        "profile_root": projection.profile_root,
        "selected_state_root": projection.selected_state_root,
        "status": projection.status,
        "input_unit_hashes": list(actual_input),
        "disposition_hashes": list(actual_dispositions),
        "output_unit_hashes": list(actual_output),
        "witness_ids": list(actual_witnesses),
        "residual_ids": list(actual_residuals),
        "account_root": projection.account_root,
        "cnf_root": projection.cnf_root,
    }
    actual_universe_root = leaf_hash(_EXPECTED_UNIVERSE_DOMAIN, actual_body)
    if expected.recomputed_universe_root != expected_root:
        issues.append(
            _issue(
                CNFIndependentCheckCode.EXPECTED_UNIVERSE_ROOT_MISMATCH,
                "expected_universe_root",
                "expected universe anchor does not rederive from its independently supplied rows",
                expected.recomputed_universe_root,
                expected_root,
            )
        )

    expected_fields = (
        ("input_unit_hashes", expected.input_unit_hashes, actual_input, CNFIndependentCheckCode.INPUT_POPULATION_MISMATCH),
        ("disposition_hashes", expected.disposition_hashes, actual_dispositions, CNFIndependentCheckCode.DISPOSITION_POPULATION_MISMATCH),
        ("output_unit_hashes", expected.output_unit_hashes, actual_output, CNFIndependentCheckCode.OUTPUT_POPULATION_MISMATCH),
        ("witness_ids", expected.witness_ids, actual_witnesses, CNFIndependentCheckCode.WITNESS_POPULATION_MISMATCH),
        ("residual_ids", expected.residual_ids, actual_residuals, CNFIndependentCheckCode.RESIDUAL_POPULATION_MISMATCH),
    )
    for name, expected_values, actual_values, code in expected_fields:
        for value in _duplicates(expected_values):
            issues.append(_issue(CNFIndependentCheckCode.EXPECTED_DUPLICATE, f"expected.{name}", "expected universe repeats a commitment", value))
        for value in _duplicates(actual_values):
            issues.append(_issue(CNFIndependentCheckCode.ACTUAL_DUPLICATE, f"projection.{name}", "projection repeats a commitment", value))
        if Counter(expected_values) != Counter(actual_values):
            issues.append(
                _issue(
                    code,
                    name,
                    "projection population differs from the independently supplied expected population",
                    repr(tuple(sorted(expected_values))),
                    repr(tuple(sorted(actual_values))),
                )
            )

    if projection.context_root != expected.context_root:
        issues.append(_issue(CNFIndependentCheckCode.CONTEXT_MISMATCH, "context_root", "projection context differs from expected context", expected.context_root, projection.context_root))
    if projection.profile_root != expected.profile_root:
        issues.append(_issue(CNFIndependentCheckCode.PROFILE_MISMATCH, "profile_root", "projection profile differs from expected profile", expected.profile_root, projection.profile_root))
    if projection.selected_state_root != expected.selected_state_root:
        issues.append(_issue(CNFIndependentCheckCode.SELECTED_STATE_MISMATCH, "selected_state_root", "projection selected-state root differs from expected state", expected.selected_state_root, projection.selected_state_root))
    if projection.status != expected.status:
        issues.append(_issue(CNFIndependentCheckCode.STATUS_MISMATCH, "status", "projection status differs from expected status", expected.status, projection.status))
    if projection.account.authority != CNF_AUTHORITY or projection.replay_authorized:
        issues.append(_issue(CNFIndependentCheckCode.AUTHORITY_FLAG, "authority", "CNF projection is not projection-only"))
    if projection.status == CNFStatus.BLOCKED.value and projection.cnf_root is not None:
        issues.append(_issue(CNFIndependentCheckCode.BLOCKED_WITH_ROOT, "cnf_root", "blocked projection carries a positive CNF root", "None", projection.cnf_root))
    if projection.status == CNFStatus.COMPLETE.value and projection.residuals:
        issues.append(_issue(CNFIndependentCheckCode.COMPLETE_WITH_RESIDUAL, "residuals", "complete projection carries residual rows"))
    blocked_disposition = any(
        record.disposition == CNFDisposition.BLOCKED.value for record in projection.dispositions
    )
    if projection.status == CNFStatus.COMPLETE.value and blocked_disposition:
        issues.append(
            _issue(
                CNFIndependentCheckCode.COMPLETE_WITH_BLOCKED_DISPOSITION,
                "dispositions",
                "complete projection contains a blocked disposition; the producer withholds cnf_root",
            )
        )

    input_population_root = _population_root(_INPUT_POPULATION_DOMAIN, actual_input)
    output_population_root = _population_root(_OUTPUT_POPULATION_DOMAIN, actual_output)
    coverage_root = _population_root(_COVERAGE_DOMAIN, actual_dispositions)
    witness_root = _population_root(_WITNESS_DOMAIN, actual_witnesses)
    residual_root = _population_root(_RESIDUAL_DOMAIN, actual_residuals)
    # The producer withholds cnf_root when residuals exist or a disposition is
    # BLOCKED. Claimed status is not that predicate: forging status to blocked
    # over a clean population must not mint the withheld-root account, and
    # forging status to complete must not mint a root the population withheld.
    expected_cnf_root = None
    if not projection.residuals and not blocked_disposition:
        expected_cnf_root = leaf_hash(
            _CNF_DOMAIN,
            {
                "schema": "lawvm.cnf.foundation.v0.projection",
                "context_root": projection.context_root,
                "profile_root": projection.profile_root,
                "output_population_root": output_population_root,
            },
        )
    account = CNFAccount(
        status=projection.status,
        selected_state_root=projection.selected_state_root,
        context_root=projection.context_root,
        profile_root=projection.profile_root,
        input_population_root=input_population_root,
        output_population_root=output_population_root,
        coverage_root=coverage_root,
        witness_root=witness_root,
        residual_root=residual_root,
        cnf_root=expected_cnf_root,
        strict=projection.strict,
        predecessor_commitment=projection.predecessor.commitment if projection.predecessor is not None else None,
    )
    if account.account_root != projection.account.account_root:
        issues.append(_issue(CNFIndependentCheckCode.ACCOUNT_ROOT_MISMATCH, "account_root", "projection account root does not rederive independently", account.account_root, projection.account.account_root))
    if account.account_root != expected.account_root:
        issues.append(_issue(CNFIndependentCheckCode.ACCOUNT_ROOT_MISMATCH, "expected.account_root", "projection account root differs from expected account root", expected.account_root, account.account_root))
    if expected.cnf_root != expected_cnf_root or projection.cnf_root != expected.cnf_root:
        issues.append(_issue(CNFIndependentCheckCode.CNF_ROOT_MISMATCH, "cnf_root", "projection CNF root differs from expected root", expected.cnf_root or "None", projection.cnf_root or "None"))
    if actual_universe_root != expected_root:
        issues.append(_issue(CNFIndependentCheckCode.EXPECTED_UNIVERSE_ROOT_MISMATCH, "universe_root", "projection population differs from expected universe anchor", expected_root, actual_universe_root))

    unique = tuple(sorted({issue.residual_id: issue for issue in issues}.values(), key=lambda issue: issue.residual_id))
    status = (
        CNFIndependentCheckStatus.MISMATCH
        if unique
        else CNFIndependentCheckStatus.BLOCKED
        if projection.status == CNFStatus.BLOCKED.value
        else CNFIndependentCheckStatus.VERIFIED
    )
    return CNFIndependentCheckResult(
        status=status,
        issues=unique,
        expected_universe_root=expected_root,
        actual_universe_root=actual_universe_root,
        expected_account_root=expected.account_root,
        actual_account_root=account.account_root,
        expected_cnf_root=expected.cnf_root,
        actual_cnf_root=projection.cnf_root,
    )


check_cnf_projection_independently = check_cnf_projection_against_expected


__all__ = [
    "CNFExpectedUniverse",
    "CNFIndependentCheckCode",
    "CNFIndependentCheckError",
    "CNFIndependentCheckIssue",
    "CNFIndependentCheckResult",
    "CNFIndependentCheckStatus",
    "check_cnf_projection_against_expected",
    "check_cnf_projection_independently",
]
