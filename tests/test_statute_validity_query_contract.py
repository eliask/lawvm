"""Direct-call contract for the statute-validity temporal boundary."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace

import pytest

from lawvm.core.ir import LegalAddress
from lawvm.core.statute_validity import (
    StatuteValidityAccount,
    StatuteValidityBound,
    StatuteValidityResidual,
    ValidityDisposition,
    ValiditySubjectState,
    build_statute_validity_account,
    expires_on_from_valid_until,
    governing_bound,
    is_expired_at,
)
from lawvm.core.statute_validity_checker import check_statute_validity_account


def _bound() -> StatuteValidityBound:
    valid_until = dt.date(2026, 12, 31)
    return StatuteValidityBound(
        statute_id="2099/1",
        scope="whole_statute",
        effective="2025-01-01",
        enacted="2024-12-01",
        valid_until=valid_until.isoformat(),
        expires_on=expires_on_from_valid_until(valid_until).isoformat(),
        source_provision=LegalAddress(path=(("section", "7"),)),
        source_version_id="2099/1",
        source_hash="hash",
        source_span=None,
        rule_id="fixed_term_whole_statute_expiry",
        source_text="Tämä laki on voimassa.",
    )


def test_governing_bound_rejects_unknown_query_rail() -> None:
    with pytest.raises(ValueError, match="query_type must be one of"):
        governing_bound((), as_of="2026-01-01", query_type="unknown")


@pytest.mark.parametrize("as_of", ["2026-2-1", "2026-02-30", "not-a-date"])
def test_governing_bound_rejects_malformed_query_date(as_of: str) -> None:
    with pytest.raises(ValueError, match="as_of"):
        governing_bound((), as_of=as_of)


def test_base_sentinel_remains_a_valid_precommencement_query() -> None:
    assert governing_bound((_bound(),), as_of="0000-00-00") is None


def test_is_expired_at_rejects_malformed_query_date() -> None:
    with pytest.raises(ValueError, match="as_of"):
        is_expired_at(_bound(), "2026-02-30")


def test_validity_account_is_order_invariant_and_checker_is_independent() -> None:
    first = replace(_bound(), source_sequence=99)
    second_valid_until = dt.date(2027, 12, 31)
    second = replace(
        _bound(),
        effective="2026-01-01",
        valid_until=second_valid_until.isoformat(),
        expires_on=expires_on_from_valid_until(second_valid_until).isoformat(),
        source_version_id="2099/2",
        source_hash="hash-2",
        source_sequence=0,
    )
    account_a = build_statute_validity_account(
        statute_id="2099/1",
        candidate_present=True,
        bounds=(first, second),
        residuals=(),
        as_of="2026-06-01",
        query_type="in_force",
    )
    account_b = build_statute_validity_account(
        statute_id="2099/1",
        candidate_present=True,
        bounds=(second, first),
        residuals=(),
        as_of="2026-06-01",
        query_type="in_force",
    )

    assert account_a.account_root == account_b.account_root
    assert account_a.disposition is ValidityDisposition.ACTIVE
    assert account_a.governing_bound is not None
    assert account_a.governing_bound.source_version_id == "2099/2"
    assert check_statute_validity_account(account_a).valid
    assert check_statute_validity_account(account_b).valid


def test_validity_account_blocks_same_effective_conflict_regardless_of_order() -> None:
    first = replace(_bound(), source_sequence=99)
    conflicting_valid_until = dt.date(2027, 12, 31)
    second = replace(
        _bound(),
        valid_until=conflicting_valid_until.isoformat(),
        expires_on=expires_on_from_valid_until(conflicting_valid_until).isoformat(),
        source_version_id="2099/2",
        source_hash="hash-2",
        source_sequence=0,
    )
    account_a = build_statute_validity_account(
        statute_id="2099/1",
        candidate_present=True,
        bounds=(first, second),
        residuals=(),
        as_of="2026-06-01",
        query_type="in_force",
    )
    account_b = build_statute_validity_account(
        statute_id="2099/1",
        candidate_present=True,
        bounds=(second, first),
        residuals=(),
        as_of="2026-06-01",
        query_type="in_force",
    )

    assert account_a.disposition is ValidityDisposition.UNRESOLVED
    assert account_a.governing_bound is None
    assert account_a.account_root == account_b.account_root
    assert check_statute_validity_account(account_a).valid
    tampered = replace(account_a, account_root="0" * 64)
    check = check_statute_validity_account(tampered)
    assert not check.valid
    assert "account_root_mismatch" in check.issue_codes


def test_validity_account_residual_blocking_is_canonical_and_rooted() -> None:
    common = {
        "statute_id": "2099/1",
        "code": "FI.TEST.RESIDUAL",
        "address": "section:7",
        "effective": "2025-01-01",
        "detail": "same diagnostic",
        "clause_text": "same clause",
    }
    nonblocking = StatuteValidityResidual(**common, blocking=False)
    blocking = StatuteValidityResidual(**common, blocking=True)
    account_a = build_statute_validity_account(
        statute_id="2099/1",
        candidate_present=True,
        bounds=(_bound(),),
        residuals=(nonblocking, blocking),
        as_of="2026-06-01",
        query_type="in_force",
    )
    account_b = build_statute_validity_account(
        statute_id="2099/1",
        candidate_present=True,
        bounds=(_bound(),),
        residuals=(blocking, nonblocking),
        as_of="2026-06-01",
        query_type="in_force",
    )

    assert account_a.residuals == (nonblocking, blocking)
    assert account_a.account_root == account_b.account_root
    assert check_statute_validity_account(account_a).valid
    assert check_statute_validity_account(account_b).valid


def test_validity_account_rejects_malformed_temporal_fields_without_guessing() -> None:
    malformed_bound = replace(
        _bound(),
        effective="not-a-date",
        valid_until="also-bad",
        expires_on="zzzz",
    )
    bound_account = build_statute_validity_account(
        statute_id="2099/1",
        candidate_present=True,
        bounds=(malformed_bound,),
        residuals=(),
        as_of="2026-06-01",
        query_type="in_force",
    )
    assert bound_account.disposition is ValidityDisposition.NOT_COMPUTED
    assert bound_account.diagnostic_code == "TEMPORAL.STATUTE_VALIDITY_ACCOUNT_INVALID"
    bound_check = check_statute_validity_account(bound_account)
    assert not bound_check.valid
    assert "bound_temporal_fields_invalid" in bound_check.issue_codes

    malformed_residual = StatuteValidityResidual(
        statute_id="2099/1",
        code="FI.TEST.MALFORMED",
        address="section:7",
        effective="not-a-date",
        detail="bad effective date",
    )
    residual_account = build_statute_validity_account(
        statute_id="2099/1",
        candidate_present=True,
        bounds=(_bound(),),
        residuals=(malformed_residual,),
        as_of="2026-06-01",
        query_type="in_force",
    )
    assert residual_account.disposition is ValidityDisposition.NOT_COMPUTED
    assert residual_account.diagnostic_code == "TEMPORAL.STATUTE_VALIDITY_ACCOUNT_INVALID"
    residual_check = check_statute_validity_account(residual_account)
    assert not residual_check.valid
    assert "residual_effective_invalid" in residual_check.issue_codes

    delayed_bound = replace(_bound(), expires_on="2099-01-01")
    delayed_account = build_statute_validity_account(
        statute_id="2099/1",
        candidate_present=True,
        bounds=(delayed_bound,),
        residuals=(),
        as_of="2027-01-01",
        query_type="in_force",
    )
    assert delayed_account.disposition is ValidityDisposition.NOT_COMPUTED
    delayed_check = check_statute_validity_account(delayed_account)
    assert not delayed_check.valid
    assert "bound_temporal_fields_invalid" in delayed_check.issue_codes


def test_validity_account_rejects_false_candidate_with_supplied_authority() -> None:
    account = build_statute_validity_account(
        statute_id="2099/1",
        candidate_present=False,
        bounds=(_bound(),),
        residuals=(),
        as_of="2027-01-01",
        query_type="in_force",
    )
    assert account.disposition is ValidityDisposition.NOT_COMPUTED
    assert account.diagnostic_code == "TEMPORAL.STATUTE_VALIDITY_ACCOUNT_INVALID"
    check = check_statute_validity_account(account)
    assert not check.valid
    assert "disposition_mismatch" not in check.issue_codes
    assert "account_root_mismatch" not in check.issue_codes
    assert "candidate_false_with_authority" in check.issue_codes

    blocking_residual = StatuteValidityResidual(
        statute_id="2099/1",
        code="FI.TEST.BLOCKING",
        address="section:7",
        effective="2025-01-01",
        detail="blocking residue",
    )
    residual_account = build_statute_validity_account(
        statute_id="2099/1",
        candidate_present=False,
        bounds=(),
        residuals=(blocking_residual,),
        as_of="2027-01-01",
        query_type="in_force",
    )
    assert residual_account.diagnostic_code == "TEMPORAL.STATUTE_VALIDITY_ACCOUNT_INVALID"
    residual_check = check_statute_validity_account(residual_account)
    assert not residual_check.valid
    assert "candidate_false_with_authority" in residual_check.issue_codes


@pytest.mark.parametrize(
    ("candidate_present", "as_of", "expected"),
    (
        (False, "2026-01-01", ValidityDisposition.NOT_COMPUTED),
        (True, "2024-01-01", ValidityDisposition.NOT_YET_EFFECTIVE),
    ),
)
def test_validity_account_narrow_dispositions_are_typed(
    candidate_present: bool,
    as_of: str,
    expected: ValidityDisposition,
) -> None:
    account = build_statute_validity_account(
        statute_id="2099/1",
        candidate_present=candidate_present,
        bounds=(_bound(),) if candidate_present else (),
        residuals=(),
        as_of=as_of,
        query_type="in_force",
        subject_state=ValiditySubjectState.LIVE,
    )
    assert isinstance(account, StatuteValidityAccount)
    assert account.disposition is expected
    assert check_statute_validity_account(account).valid
