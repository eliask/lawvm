"""Independent checker for the closed whole-statute validity account.

The producer in :mod:`lawvm.core.statute_validity` intentionally has a
separate implementation from this checker.  This module consumes only the
immutable account carrier: it never calls the Finnish/UK extractor, rereads
source text, or relies on ``source_sequence``/input order.
"""

import datetime as dt
import hashlib
import json

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.statute_validity import (
    VALIDITY_ACCOUNT_CONFLICT,
    VALIDITY_ACCOUNT_INVALID,
    StatuteValidityAccount,
    StatuteValidityBound,
    StatuteValidityCheckResult,
    StatuteValidityCheckStatus,
    StatuteValidityResidual,
    StatuteValidityRowKey,
    ValidityDisposition,
)
from lawvm.core.regex_safety import compile_classifier_regex
from typing import NamedTuple
from collections.abc import Mapping

_ISO_DATE_RE = compile_classifier_regex(
    r"^\d{4}-\d{2}-\d{2}$",
    classifier_id="core.statute_validity_checker.iso_date_re",
)
_BASE_SENTINEL_DATE = "0000-00-00"

def _date_is_valid(value: str, *, allow_sentinel: bool) -> bool:
    if not isinstance(value, str) or not value:
        return False
    if allow_sentinel and value == _BASE_SENTINEL_DATE:
        return True
    if not _ISO_DATE_RE.fullmatch(value):
        return False
    try:
        dt.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _bound_is_valid(bound: StatuteValidityBound) -> bool:
    if not (
        _date_is_valid(bound.effective, allow_sentinel=True)
        and (
            bound.enacted is None
            or _date_is_valid(bound.enacted, allow_sentinel=True)
        )
        and _date_is_valid(bound.valid_until, allow_sentinel=False)
        and _date_is_valid(bound.expires_on, allow_sentinel=False)
    ):
        return False
    try:
        expected_expires_on = (
            dt.date.fromisoformat(bound.valid_until) + dt.timedelta(days=1)
        ).isoformat()
    except (OverflowError, ValueError):
        return False
    return bound.expires_on == expected_expires_on


def _residual_is_valid(residual: StatuteValidityResidual) -> bool:
    return _date_is_valid(residual.effective, allow_sentinel=True)


def _row_sort_key(bound: StatuteValidityBound) -> tuple[str, ...]:
    key = StatuteValidityRowKey.from_bound(bound)
    return (
        key.statute_id,
        key.source_provision,
        key.source_version_id,
        key.effective,
        key.valid_until,
        key.bound_kind,
        key.rule_id,
    )


class _ResidualSortKey(NamedTuple):
    effective: str
    code: str
    address: str
    detail: str
    clause_text: str
    blocking: bool


def _residual_sort_key(
    residual: StatuteValidityResidual,
) -> _ResidualSortKey:
    return _ResidualSortKey(
        residual.effective,
        residual.code,
        residual.address,
        residual.detail,
        residual.clause_text,
        residual.blocking,
    )


def _eligible(
    bound: StatuteValidityBound,
    *,
    as_of: str,
    query_type: str,
) -> bool:
    if bound.effective > as_of:
        return False
    return not (
        query_type == "in_force"
        and bound.enacted is not None
        and bound.enacted > as_of
    )


def _same_effective_conflict(
    bounds: tuple[StatuteValidityBound, ...],
) -> bool:
    ends_by_effective: dict[str, set[str]] = {}
    for bound in bounds:
        ends_by_effective.setdefault(bound.effective, set()).add(bound.valid_until)
    return any(len(ends) > 1 for ends in ends_by_effective.values())


class _ValidityDecision(NamedTuple):
    disposition: ValidityDisposition
    diagnostic_code: str
    governing: StatuteValidityBound | None
    gap: bool


def _decision(
    *,
    account: StatuteValidityAccount,
) -> _ValidityDecision:
    if not account.candidate_present:
        if any(not _bound_is_valid(bound) for bound in account.bounds) or any(
            not _residual_is_valid(residual) for residual in account.residuals
        ):
            return _ValidityDecision(
                ValidityDisposition.NOT_COMPUTED, VALIDITY_ACCOUNT_INVALID, None, False
            )
        if account.bounds or any(residual.blocking for residual in account.residuals):
            return _ValidityDecision(
                ValidityDisposition.NOT_COMPUTED, VALIDITY_ACCOUNT_INVALID, None, False
            )
        return _ValidityDecision(ValidityDisposition.NOT_COMPUTED, "", None, False)
    if not account.bounds and not account.residuals:
        return _ValidityDecision(
            ValidityDisposition.NOT_COMPUTED, VALIDITY_ACCOUNT_INVALID, None, False
        )
    if any(not _bound_is_valid(bound) for bound in account.bounds) or any(
        not _residual_is_valid(residual) for residual in account.residuals
    ):
        return _ValidityDecision(
            ValidityDisposition.NOT_COMPUTED, VALIDITY_ACCOUNT_INVALID, None, False
        )
    if not account.bounds and not any(
        residual.blocking for residual in account.residuals
    ):
        return _ValidityDecision(ValidityDisposition.NOT_COMPUTED, "", None, False)
    if _same_effective_conflict(account.bounds):
        return _ValidityDecision(
            ValidityDisposition.UNRESOLVED, VALIDITY_ACCOUNT_CONFLICT, None, False
        )

    eligible = tuple(
        bound
        for bound in account.bounds
        if _eligible(bound, as_of=account.as_of, query_type=account.query_type)
    )
    blocking = tuple(
        residual
        for residual in account.residuals
        if residual.blocking and residual.effective <= account.as_of
    )
    if blocking:
        latest_effective = max(residual.effective for residual in blocking)
        replacement = tuple(
            bound
            for bound in eligible
            if bound.effective >= latest_effective
        )
        if not replacement:
            latest = max(
                blocking,
                key=lambda residual: (
                    residual.effective,
                    residual.code,
                    residual.address,
                ),
            )
            return _ValidityDecision(
                ValidityDisposition.UNRESOLVED, latest.code, None, False
            )

    if not eligible:
        return _ValidityDecision(ValidityDisposition.NOT_YET_EFFECTIVE, "", None, False)
    latest_effective = max(bound.effective for bound in eligible)
    latest = tuple(bound for bound in eligible if bound.effective == latest_effective)
    governing = min(latest, key=_row_sort_key)
    expired = account.as_of >= governing.expires_on
    earlier = tuple(
        bound for bound in account.bounds if bound.effective < governing.effective
    )
    if earlier:
        latest_earlier = max(
            earlier,
            key=lambda bound: (bound.effective, bound.expires_on, _row_sort_key(bound)),
        )
        gap = governing.effective > latest_earlier.expires_on
    else:
        gap = False
    return _ValidityDecision(
        ValidityDisposition.EXPIRED if expired else ValidityDisposition.ACTIVE,
        "",
        governing,
        gap,
    )


def _bound_payload(bound: StatuteValidityBound) -> Mapping[str, JsonValue]:
    return {
        "key": {
            "statute_id": bound.statute_id,
            "source_provision": str(bound.source_provision),
            "source_version_id": bound.source_version_id,
            "effective": bound.effective,
            "valid_until": bound.valid_until,
            "bound_kind": bound.bound_kind,
            "rule_id": bound.rule_id,
        },
        "enacted": bound.enacted,
        "expires_on": bound.expires_on,
        "source_hash": bound.source_hash,
        "source_span": bound.source_span,
        "source_text": bound.source_text,
        "source_phrase_kind": bound.source_phrase_kind,
        "earlier_termination_possible": bound.earlier_termination_possible,
        "antecedent_text": bound.antecedent_text,
        "antecedent_span": bound.antecedent_span,
        "epistemic_status": bound.epistemic_status,
        "arithmetic_authority": bound.arithmetic_authority,
        "authority_scope_caveat": bound.authority_scope_caveat,
        "commencement_date": bound.commencement_date,
        "commencement_source_kind": bound.commencement_source_kind,
        "duration_spec": bound.duration_spec,
    }


def _residual_payload(residual: StatuteValidityResidual) -> Mapping[str, JsonValue]:
    return {
        "statute_id": residual.statute_id,
        "code": residual.code,
        "address": residual.address,
        "effective": residual.effective,
        "detail": residual.detail,
        "clause_text": residual.clause_text,
        "blocking": residual.blocking,
    }


def _root(account: StatuteValidityAccount) -> str:
    payload = {
        "domain": "statute_validity.account.v1",
        "statute_id": account.statute_id,
        "candidate_present": account.candidate_present,
        "subject_state": account.subject_state.value,
        "as_of": account.as_of,
        "query_type": account.query_type,
        "bounds": [_bound_payload(bound) for bound in account.bounds],
        "residuals": [_residual_payload(residual) for residual in account.residuals],
        "disposition": account.disposition.value,
        "diagnostic_code": account.diagnostic_code,
        "governing_row_id": account.governing_row_id(),
        "late_extension_gap": account.late_extension_gap,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def check_statute_validity_account(
    account: StatuteValidityAccount,
) -> StatuteValidityCheckResult:
    """Recompute account semantics and root without invoking the producer."""

    issues: list[str] = []
    if tuple(sorted(account.bounds, key=_row_sort_key)) != account.bounds:
        issues.append("bounds_not_intrinsically_sorted")
    if len({StatuteValidityRowKey.from_bound(bound) for bound in account.bounds}) != len(
        account.bounds
    ):
        issues.append("duplicate_validity_row_key")
    if tuple(sorted(account.residuals, key=_residual_sort_key)) != account.residuals:
        issues.append("residuals_not_intrinsically_sorted")
    if any(not _bound_is_valid(bound) for bound in account.bounds):
        issues.append("bound_temporal_fields_invalid")
    if any(not _residual_is_valid(residual) for residual in account.residuals):
        issues.append("residual_effective_invalid")
    if not account.candidate_present and (
        account.bounds or any(residual.blocking for residual in account.residuals)
    ):
        issues.append("candidate_false_with_authority")

    expected_disposition, expected_code, expected_bound, expected_gap = _decision(
        account=account
    )
    if account.disposition is not expected_disposition:
        issues.append("disposition_mismatch")
    if account.diagnostic_code != expected_code:
        issues.append("diagnostic_mismatch")
    expected_row_id = (
        StatuteValidityRowKey.from_bound(expected_bound).row_id
        if expected_bound is not None
        else None
    )
    if account.governing_row_id() != expected_row_id:
        issues.append("governing_row_mismatch")
    if account.late_extension_gap is not expected_gap:
        issues.append("late_extension_gap_mismatch")
    expected_complete = expected_disposition is not ValidityDisposition.NOT_COMPUTED
    if account.complete is not expected_complete:
        issues.append("completeness_mismatch")
    recomputed_root = _root(account)
    if recomputed_root != account.account_root:
        issues.append("account_root_mismatch")
    return StatuteValidityCheckResult(
        status=(
            StatuteValidityCheckStatus.INVALID
            if issues
            else StatuteValidityCheckStatus.VALID
        ),
        issue_codes=tuple(sorted(set(issues))),
        recomputed_root=recomputed_root,
    )


__all__ = ["check_statute_validity_account"]
