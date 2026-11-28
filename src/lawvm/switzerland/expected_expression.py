"""Reviewed Swiss expression-policy seed.

The rules are intentionally not strict-approved.  The source profile in
``required_expression_profile`` remains an acquisition denominator; these
rules require an explicit legal citation before they can participate in strict
policy evaluation.
"""

import datetime as _dt

from lawvm.core.expression_account import LanguageTag
from lawvm.core.expression_policy import (
    AuthorityCitation,
    AuthorityKind,
    EffectiveWithinPredicate,
    ExpressionRequirementRule,
    LegalReviewStatus,
    RequirementEffect,
    WorkKindPredicate,
    evaluate_requirements,
)

_DE = LanguageTag(value="de")
_FR = LanguageTag(value="fr")
_IT = LanguageTag(value="it")
_CH_ALL = frozenset({_DE, _FR, _IT})
_FROM = _dt.date(1848, 1, 1)


def _citation(provision: str, proposition: str) -> AuthorityCitation:
    return AuthorityCitation(
        authority_work_id="ch:constitution:101",
        provision_locator=provision,
        authority_kind=AuthorityKind.CONSTITUTIONAL_TEXT,
        proposition_supported=proposition,
        source_locator="https://www.fedlex.admin.ch/eli/cc/1999/404",
        effective_from=_FROM,
    )


SWITZERLAND_EXPRESSION_RULES: tuple[ExpressionRequirementRule, ...] = (
    ExpressionRequirementRule(
        rule_id="ch.federal.act.authentic.de-fr-it.reviewed",
        policy_version="ch.expression.v1",
        jurisdiction="ch",
        work_kind="official_compilation",
        valid_from=_FROM,
        expression_role="authentic_enacted_text",
        requirement_effect=RequirementEffect.REQUIRE.value,
        languages=_CH_ALL,
        match_predicates=(
            WorkKindPredicate(value="official_compilation"),
            EffectiveWithinPredicate(valid_from=_FROM, valid_until=None),
        ),
        authority_citations=(
            _citation(
                "70",
                "The Confederation's official languages and their federal-law role require explicit legal review of the expression scope.",
            ),
        ),
        legal_review_status=LegalReviewStatus.REVIEWED.value,
    ),
    ExpressionRequirementRule(
        rule_id="ch.federal.cc.checkpoint.de-fr-it.reviewed",
        policy_version="ch.expression.v1",
        jurisdiction="ch",
        work_kind="classified_compilation",
        valid_from=_FROM,
        expression_role="keeper_consolidated_checkpoint",
        requirement_effect=RequirementEffect.REQUIRE.value,
        languages=_CH_ALL,
        match_predicates=(
            WorkKindPredicate(value="classified_compilation"),
            EffectiveWithinPredicate(valid_from=_FROM, valid_until=None),
        ),
        authority_citations=(
            _citation(
                "70",
                "The keeper checkpoint is an evidence surface; its required expression scope is reviewed but not strict-approved here.",
            ),
        ),
        legal_review_status=LegalReviewStatus.REVIEWED.value,
    ),
)


def evaluate_swiss_expression(
    *,
    work_id: str,
    work_kind: str,
    work_subkind: str | None,
    work_date: _dt.date,
    expression_role: str,
    language: LanguageTag,
    source_presence_status: str,
    strict: bool = False,
):
    """Evaluate one cited policy cell; strict mode remains unknown until approval."""

    return evaluate_requirements(
        SWITZERLAND_EXPRESSION_RULES,
        work_id=work_id,
        jurisdiction="ch",
        work_kind=work_kind,
        work_subkind=work_subkind,
        work_date=work_date,
        expression_role=expression_role,
        language=language,
        source_presence_status=source_presence_status,
        strict=strict,
    )


__all__ = ["SWITZERLAND_EXPRESSION_RULES", "evaluate_swiss_expression"]
