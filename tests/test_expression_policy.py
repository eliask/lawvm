"""Tests for the expected-expression POLICY carriers (packet ruling §4/§5/§6).

Pins the packet requirements:
  * ExpressionRequirementRule requires typed AuthorityCitations ("no citation, no
    policy"); requires explicit languages; half-open valid intervals.
  * RequirementEffect (require/exempt) and RequirementStatus (required /
    not_required / unknown / conflict / unsupported) are orthogonal.
  * Sparse predicate rules (not a Cartesian grid).
  * Conflicts fail closed: two incompatible rules for one cell -> conflict
    unless an explicit override/supersede resolves it (never list order).
  * legal_review_status gates strict: only approved_for_strict binds in strict
    mode; draft never binds; reviewed binds advisory only.
  * Strict failure is CLAIM-SCOPED: a missing required expression blocks the
    expression/parallel claims, not unrelated Finnish replay.
  * Unknown defaults when no legally reviewed rule matches (typed residual).
"""
import datetime as dt

import pytest

from lawvm.core.expression_account import LanguageTag
from lawvm.core.expression_policy import (
    AuthorityCitation,
    AuthorityKind,
    EffectiveWithinPredicate,
    ExpressionRequirementRule,
    ExpressionRole,
    LegalReviewStatus,
    RequirementEffect,
    RequirementStatus,
    SourcePresenceStatus,
    WorkKindPredicate,
    evaluate_requirements,
)

_FI = LanguageTag(value="fi")
_SV = LanguageTag(value="sv")

def _citation(provision: str = "79(4)") -> AuthorityCitation:
    return AuthorityCitation(
        authority_work_id="fi:act:731/1999",
        provision_locator=provision,
        authority_kind=AuthorityKind.CONSTITUTIONAL_TEXT,
        proposition_supported="Acts are enacted and published in Finnish and Swedish.",
        source_locator="finlex://sd/1999/731/fin/main.xml",
    )


def _rule(
    *,
    rule_id: str = "test.rule",
    requirement_effect: str = RequirementEffect.REQUIRE.value,
    languages: frozenset[LanguageTag] = frozenset({_FI, _SV}),
    valid_from: dt.date = dt.date(2000, 3, 1),
    valid_until: dt.date | None = None,
    match_predicates: tuple = (WorkKindPredicate(value="act"),),
    legal_review_status: str = LegalReviewStatus.REVIEWED.value,
    overrides_rule_ids: tuple[str, ...] = (),
    supersedes_rule_ids: tuple[str, ...] = (),
) -> ExpressionRequirementRule:
    return ExpressionRequirementRule(
        rule_id=rule_id,
        policy_version="test.v1",
        jurisdiction="fi",
        work_kind="act",
        valid_from=valid_from,
        valid_until=valid_until,
        expression_role=ExpressionRole.AUTHENTIC_ENACTED_TEXT.value,
        requirement_effect=requirement_effect,
        languages=languages,
        match_predicates=match_predicates,
        authority_citations=(_citation(),),
        legal_review_status=legal_review_status,
        overrides_rule_ids=overrides_rule_ids,
        supersedes_rule_ids=supersedes_rule_ids,
    )


def _eval(
    rules: tuple[ExpressionRequirementRule, ...],
    *,
    work_date: dt.date = dt.date(2012, 8, 9),
    language: LanguageTag = _SV,
    source: str = SourcePresenceStatus.PRESENT.value,
    strict: bool = False,
    work_kind: str = "act",
    role: str = ExpressionRole.AUTHENTIC_ENACTED_TEXT.value,
):
    return evaluate_requirements(
        rules,
        work_id="fi:act:688/2012",
        jurisdiction="fi",
        work_kind=work_kind,
        work_subkind=None,
        work_date=work_date,
        expression_role=role,
        language=language,
        source_presence_status=source,
        strict=strict,
    )


# ---------------------------------------------------------------------------
# Rule construction invariants
# ---------------------------------------------------------------------------


def test_rule_requires_citation() -> None:
    with pytest.raises(ValueError, match="no citation, no policy"):
        ExpressionRequirementRule(
            rule_id="test.nocite",
            policy_version="test.v1",
            jurisdiction="fi",
            work_kind="act",
            expression_role=ExpressionRole.AUTHENTIC_ENACTED_TEXT.value,
            requirement_effect=RequirementEffect.REQUIRE.value,
            languages=frozenset({_FI, _SV}),
            match_predicates=(WorkKindPredicate(value="act"),),
            authority_citations=(),
            legal_review_status=LegalReviewStatus.REVIEWED.value,
        )


def test_rule_requires_explicit_languages() -> None:
    with pytest.raises(ValueError, match="languages must be non-empty"):
        _rule(languages=frozenset())


def test_rule_half_open_interval() -> None:
    with pytest.raises(ValueError):
        _rule(valid_from=dt.date(2000, 3, 1), valid_until=dt.date(2000, 1, 1))


# ---------------------------------------------------------------------------
# Evaluation outcomes
# ---------------------------------------------------------------------------


def test_required_when_rule_matches() -> None:
    result = _eval((_rule(),))
    assert result.requirement_status == RequirementStatus.REQUIRED.value
    assert result.matched_rule_ids == ("test.rule",)


def test_unknown_when_no_rule_matches() -> None:
    # Pre-1919 date -> no seeded/eligible rule -> unknown (typed residual).
    result = _eval((_rule(),), work_date=dt.date(1900, 1, 1))
    assert result.requirement_status == RequirementStatus.UNKNOWN.value


def test_not_required_when_exempt_rule_matches() -> None:
    exempt = _rule(
        rule_id="test.exempt",
        requirement_effect=RequirementEffect.EXEMPT.value,
        languages=frozenset({_SV}),
    )
    result = _eval((exempt,))
    assert result.requirement_status == RequirementStatus.NOT_REQUIRED.value


def test_conflict_fails_closed() -> None:
    require = _rule(rule_id="test.require")
    exempt = _rule(
        rule_id="test.exempt",
        requirement_effect=RequirementEffect.EXEMPT.value,
        languages=frozenset({_SV}),
    )
    result = _eval((require, exempt))
    assert result.requirement_status == RequirementStatus.CONFLICT.value
    assert set(result.matched_rule_ids) == {"test.require", "test.exempt"}


def test_conflict_resolved_by_explicit_override() -> None:
    require = _rule(rule_id="test.require")
    exempt = _rule(
        rule_id="test.exempt",
        requirement_effect=RequirementEffect.EXEMPT.value,
        languages=frozenset({_SV}),
        overrides_rule_ids=("test.require",),
    )
    result = _eval((require, exempt))
    assert result.requirement_status == RequirementStatus.NOT_REQUIRED.value


def test_conflict_resolved_by_explicit_supersede() -> None:
    old = _rule(rule_id="test.old", valid_from=dt.date(2000, 3, 1), valid_until=dt.date(2010, 1, 1))
    new = _rule(
        rule_id="test.new",
        requirement_effect=RequirementEffect.EXEMPT.value,
        languages=frozenset({_SV}),
        supersedes_rule_ids=("test.old",),
        valid_from=dt.date(2000, 3, 1),
        valid_until=dt.date(2020, 1, 1),
    )
    # Both are applicable on 2005; the supersede relation resolves the conflict.
    result = _eval((old, new), work_date=dt.date(2005, 1, 1))
    assert result.requirement_status == RequirementStatus.NOT_REQUIRED.value


# ---------------------------------------------------------------------------
# Review-status gating
# ---------------------------------------------------------------------------


def test_draft_rule_never_binds() -> None:
    draft = _rule(legal_review_status=LegalReviewStatus.DRAFT.value)
    assert _eval((draft,)).requirement_status == RequirementStatus.UNKNOWN.value


def test_strict_requires_approval() -> None:
    reviewed = _rule(legal_review_status=LegalReviewStatus.REVIEWED.value)
    assert _eval((reviewed,), strict=True).requirement_status == RequirementStatus.UNKNOWN.value

    approved = _rule(
        rule_id="test.approved",
        legal_review_status=LegalReviewStatus.APPROVED_FOR_STRICT.value,
    )
    assert _eval((approved,), strict=True).requirement_status == RequirementStatus.REQUIRED.value


# ---------------------------------------------------------------------------
# Claim-scoped strict failure
# ---------------------------------------------------------------------------


def test_missing_expression_blocks_scoped_claims_only() -> None:
    approved = _rule(legal_review_status=LegalReviewStatus.APPROVED_FOR_STRICT.value)
    result = _eval(
        (approved,),
        strict=True,
        source=SourcePresenceStatus.ARCHIVE_MISSING.value,
    )
    assert result.requirement_status == RequirementStatus.REQUIRED.value
    assert "sv_expression_claim" in result.blocking_claim_scopes
    assert "parallel_fi_sv_completeness_claim" in result.blocking_claim_scopes
    # It must NOT block an unrelated Finnish-expression claim.
    assert "fi_expression_claim" not in result.blocking_claim_scopes


def test_present_expression_no_blocking() -> None:
    approved = _rule(legal_review_status=LegalReviewStatus.APPROVED_FOR_STRICT.value)
    result = _eval((approved,), strict=True, source=SourcePresenceStatus.PRESENT.value)
    assert result.requirement_status == RequirementStatus.REQUIRED.value
    assert result.blocking_claim_scopes == ()


# ---------------------------------------------------------------------------
# Sparse predicates
# ---------------------------------------------------------------------------


def test_effective_within_predicate() -> None:
    pred = EffectiveWithinPredicate(valid_from=dt.date(1919, 7, 17), valid_until=dt.date(2000, 3, 1))
    rule = _rule(
        rule_id="test.1919",
        valid_from=dt.date(1919, 7, 17),
        valid_until=dt.date(2000, 3, 1),
        match_predicates=(WorkKindPredicate(value="act"), pred),
    )
    assert _eval((rule,), work_date=dt.date(1950, 6, 1)).requirement_status == RequirementStatus.REQUIRED.value
    assert _eval((rule,), work_date=dt.date(2001, 1, 1)).requirement_status == RequirementStatus.UNKNOWN.value
