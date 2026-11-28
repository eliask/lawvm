"""Finland expected-expression policy registry (QA3 §5 / packet §3, §6).

Seeds ONLY the clearly-supported rules the packet ruling allows (§3 table, §12
item 6): the current-constitution authentic-act rule, the 1919-regime enacted
rule, the parliamentary-submission rules under both regimes, and the modern
Statute-Book publication rule. Everything else defaults to ``unknown``.

Rules are seeded at ``reviewed`` status — NOT ``approved_for_strict``. Strict
activation requires Finnish public-law/language-law review to approve each rule
(packet §12 item 8); until then strict evaluation finds no binding rule and the
cell is ``unknown`` (a typed residual, never a silent pass).

Legal effective intervals are half-open ``[valid_from, valid_until)`` anchored
to the constitutional effective dates:
  * 1919 Constitution (Suomen hallitusmuoto 1919/94) in force from 1919-07-17;
  * current Constitution (1999/731) in force from 2000-03-01.

Authorities: Constitution §79(4) + HE 192/2024 (interpretive equality of the
FI/SV Act texts); 1919 Constitution §22; Constitution §51; Statute Book Act
2000/188 §§2, 11.
"""
import datetime as _dt

from lawvm.core.expression_account import LanguageTag
from lawvm.core.expression_policy import (
    AuthorityCitation,
    AuthorityKind,
    EffectiveWithinPredicate,
    ExpressionRequirementResult,
    ExpressionRequirementRule,
    LegalReviewStatus,
    RequirementEffect,
    WorkKindPredicate,
)

#: Legal effective boundaries of the constitutional regimes.
_1919_CONSTITUTION_FROM = _dt.date(1919, 7, 17)
_CURRENT_CONSTITUTION_FROM = _dt.date(2000, 3, 1)

_FI = LanguageTag(value="fi")
_SV = LanguageTag(value="sv")
_FI_SV = frozenset({_FI, _SV})

def _citation(
    authority_work_id: str,
    provision_locator: str,
    kind: AuthorityKind,
    proposition: str,
    effective_from: _dt.date | None = None,
) -> AuthorityCitation:
    return AuthorityCitation(
        authority_work_id=authority_work_id,
        provision_locator=provision_locator,
        authority_kind=kind,
        proposition_supported=proposition,
        effective_from=effective_from,
    )


#: The Finland seed registry — reviewed, awaiting legal approval for strict.
FINLAND_EXPRESSION_RULES: tuple[ExpressionRequirementRule, ...] = (
    ExpressionRequirementRule(
        rule_id="fi.act.current.authentic",
        policy_version="fi.expression.v1",
        jurisdiction="fi",
        work_kind="act",
        valid_from=_CURRENT_CONSTITUTION_FROM,
        expression_role="authentic_enacted_text",
        requirement_effect=RequirementEffect.REQUIRE.value,
        languages=_FI_SV,
        match_predicates=(
            WorkKindPredicate(value="act"),
            EffectiveWithinPredicate(valid_from=_CURRENT_CONSTITUTION_FROM, valid_until=None),
        ),
        authority_citations=(
            _citation(
                "fi:act:731/1999",
                "79(4)",
                AuthorityKind.CONSTITUTIONAL_TEXT,
                "Acts are enacted and published in Finnish and Swedish.",
                effective_from=_CURRENT_CONSTITUTION_FROM,
            ),
            _citation(
                "fi:he:192/2024",
                "interpretive-material",
                AuthorityKind.OFFICIAL_PREPARATORY_MATERIAL,
                "The Finnish and Swedish Act texts are equal; the Swedish text is an "
                "authentic and enforceable legal text, not a mere translation.",
            ),
        ),
        legal_review_status=LegalReviewStatus.REVIEWED.value,
    ),
    ExpressionRequirementRule(
        rule_id="fi.act.1919.enacted",
        policy_version="fi.expression.v1",
        jurisdiction="fi",
        work_kind="act",
        valid_from=_1919_CONSTITUTION_FROM,
        valid_until=_CURRENT_CONSTITUTION_FROM,
        expression_role="authentic_enacted_text",
        requirement_effect=RequirementEffect.REQUIRE.value,
        languages=_FI_SV,
        match_predicates=(
            WorkKindPredicate(value="act"),
            EffectiveWithinPredicate(valid_from=_1919_CONSTITUTION_FROM, valid_until=_CURRENT_CONSTITUTION_FROM),
        ),
        authority_citations=(
            _citation(
                "fi:act:94/1919",
                "22",
                AuthorityKind.CONSTITUTIONAL_TEXT,
                "Laws and decrees are issued in Finnish and Swedish.",
                effective_from=_1919_CONSTITUTION_FROM,
            ),
        ),
        legal_review_status=LegalReviewStatus.REVIEWED.value,
    ),
    ExpressionRequirementRule(
        rule_id="fi.govproposal.current.submission",
        policy_version="fi.expression.v1",
        jurisdiction="fi",
        work_kind="government_proposal",
        valid_from=_CURRENT_CONSTITUTION_FROM,
        expression_role="parliamentary_submission",
        requirement_effect=RequirementEffect.REQUIRE.value,
        languages=_FI_SV,
        match_predicates=(
            WorkKindPredicate(value="government_proposal"),
            EffectiveWithinPredicate(valid_from=_CURRENT_CONSTITUTION_FROM, valid_until=None),
        ),
        authority_citations=(
            _citation(
                "fi:act:731/1999",
                "51",
                AuthorityKind.CONSTITUTIONAL_TEXT,
                "Government proposals are submitted in Finnish and Swedish.",
                effective_from=_CURRENT_CONSTITUTION_FROM,
            ),
        ),
        legal_review_status=LegalReviewStatus.REVIEWED.value,
    ),
    ExpressionRequirementRule(
        rule_id="fi.govproposal.1919.submission",
        policy_version="fi.expression.v1",
        jurisdiction="fi",
        work_kind="government_proposal",
        valid_from=_1919_CONSTITUTION_FROM,
        valid_until=_CURRENT_CONSTITUTION_FROM,
        expression_role="parliamentary_submission",
        requirement_effect=RequirementEffect.REQUIRE.value,
        languages=_FI_SV,
        match_predicates=(
            WorkKindPredicate(value="government_proposal"),
            EffectiveWithinPredicate(valid_from=_1919_CONSTITUTION_FROM, valid_until=_CURRENT_CONSTITUTION_FROM),
        ),
        authority_citations=(
            _citation(
                "fi:act:94/1919",
                "22",
                AuthorityKind.CONSTITUTIONAL_TEXT,
                "Government proposals and parliamentary communications are issued in "
                "Finnish and Swedish.",
                effective_from=_1919_CONSTITUTION_FROM,
            ),
        ),
        legal_review_status=LegalReviewStatus.REVIEWED.value,
    ),
    ExpressionRequirementRule(
        rule_id="fi.statute_book.current.publication",
        policy_version="fi.expression.v1",
        jurisdiction="fi",
        work_kind="act",
        valid_from=_CURRENT_CONSTITUTION_FROM,
        expression_role="mandatory_publication_text",
        requirement_effect=RequirementEffect.REQUIRE.value,
        languages=_FI_SV,
        match_predicates=(
            WorkKindPredicate(value="act"),
            EffectiveWithinPredicate(valid_from=_CURRENT_CONSTITUTION_FROM, valid_until=None),
        ),
        authority_citations=(
            _citation(
                "fi:act:188/2000",
                "2;11",
                AuthorityKind.PRIMARY_LEGISLATION,
                "Acts, presidential/government decrees and covered ministry decrees are "
                "published in the Statute Book in Finnish and Swedish.",
            ),
        ),
        legal_review_status=LegalReviewStatus.REVIEWED.value,
    ),
)


def evaluate_finland_expression(
    *,
    work_id: str,
    work_kind: str,
    work_subkind: str | None,
    work_date: _dt.date,
    expression_role: str,
    language: LanguageTag,
    source_presence_status: str,
    strict: bool = False,
) -> ExpressionRequirementResult:
    """Evaluate one Finland work cell against the seed registry.

    Thin facade over the generic evaluator with the Finland registry. Returns an
    ``ExpressionRequirementResult``.
    """
    from lawvm.core.expression_policy import evaluate_requirements

    return evaluate_requirements(
        FINLAND_EXPRESSION_RULES,
        work_id=work_id,
        jurisdiction="fi",
        work_kind=work_kind,
        work_subkind=work_subkind,
        work_date=work_date,
        expression_role=expression_role,
        language=language,
        source_presence_status=source_presence_status,
        strict=strict,
    )
