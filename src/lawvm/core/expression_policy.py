"""Cross-jurisdiction expected-expression POLICY carriers (cross-jurisdiction ruling §4/§5).

QA3 §5 split policy rule vs evaluated result and moved rules into frontend
registries. The cross-jurisdiction ruling (§4-§6) goes
further:

  * ``expected_languages`` is not a single legal concept — split it into
    orthogonal EXPRESSION ROLES (authentic enacted text, mandatory publication
    text, parliamentary submission, official translation, keeper consolidated
    checkpoint, correction notice).
  * ``RequirementEffect`` (require/exempt) and ``RequirementStatus`` (required /
    not_required / unknown / conflict / unsupported) are ORTHOGONAL fields —
    ``none``/``uncertain`` are not language sets.
  * Rules are SPARSE predicate-based (not a Cartesian grid over every dimension),
    with half-open legal effective intervals (``[valid_from, valid_until)``)
    anchored to the effective dates of the cited authorities.
  * ``AuthorityCitation`` is TYPED and REQUIRED: "no citation, no policy". A
    rule with no citation is a construction error, not a policy.
  * Rule CONFLICTS fail closed: two applicable rules producing incompatible
    requirements for the same (role, language) cell are ``conflict`` unless one
    explicitly overrides or supersedes the other. List/registry order never
    resolves a conflict.
  * ``legal_review_status`` gates strict activation: only
    ``approved_for_strict`` rules participate in strict evaluation. ``draft``
    never binds; ``reviewed`` participates in advisory evaluation only.
  * Strict-mode failure is CLAIM-SCOPED: a missing expression blocks the
    expression/parallel claims, never unrelated Finnish replay.

Core owns the generic carriers only; jurisdiction seed rules live in frontend
registries (``fi.frontend.expected_expression_registry``).
"""

import datetime as _dt
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable
from collections.abc import Sequence

from lawvm.core.expression_account import LanguageTag

class ExpressionRole(StrEnum):
    """The five+ distinct expectations the ruling distinguishes (§2.2)."""

    AUTHENTIC_ENACTED_TEXT = "authentic_enacted_text"
    MANDATORY_PUBLICATION_TEXT = "mandatory_publication_text"
    PARLIAMENTARY_SUBMISSION = "parliamentary_submission"
    OFFICIAL_TRANSLATION = "official_translation"
    KEEPER_CONSOLIDATED_CHECKPOINT = "keeper_consolidated_checkpoint"
    CORRECTION_NOTICE = "correction_notice"


class RequirementEffect(StrEnum):
    """What an applicable rule does for the languages it names."""

    REQUIRE = "require"
    EXEMPT = "exempt"


class RequirementStatus(StrEnum):
    """Terminal evaluation status for one (work, role, language) cell.

    ``UNKNOWN`` is the default when no legally reviewed rule matches; it is a
    typed residual, never a silent pass.
    """

    REQUIRED = "required"
    NOT_REQUIRED = "not_required"
    UNKNOWN = "unknown"
    CONFLICT = "conflict"
    UNSUPPORTED = "unsupported"


class SourcePresenceStatus(StrEnum):
    """Where the expression's source/checkpoint stands (distinct from whether
    it is legally expected)."""

    PRESENT = "present"
    ARCHIVE_MISSING = "archive_missing"
    KEEPER_MISSING = "keeper_missing"
    KEEPER_STATUS_UNKNOWN = "keeper_status_unknown"
    UNREADABLE = "unreadable"
    NOT_CHECKED = "not_checked"


class LegalReviewStatus(StrEnum):
    """Admission ladder for a policy rule. Confidence NEVER controls legal-state
    authority (the typed authority-citation contract); a reviewed, versioned
    approval status does."""

    DRAFT = "draft"
    REVIEWED = "reviewed"
    APPROVED_FOR_STRICT = "approved_for_strict"


class AuthorityKind(StrEnum):
    """Typed citation kinds (§5)."""

    PRIMARY_LEGISLATION = "primary_legislation"
    CONSTITUTIONAL_TEXT = "constitutional_text"
    OFFICIAL_PREPARATORY_MATERIAL = "official_preparatory_material"
    KEEPER_DOCUMENTATION = "keeper_documentation"
    LEGALLY_REVIEWED_HISTORICAL_SOURCE = "legally_reviewed_historical_source"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AuthorityCitation:
    """One typed citation backing a policy proposition.

    ``proposition_supported`` states the exact proposition the authority backs
    (e.g. "Acts are enacted and published in Finnish and Swedish"), never a free
    ``confidence`` value.
    """

    authority_work_id: str
    provision_locator: str
    authority_kind: AuthorityKind
    proposition_supported: str
    source_locator: str = ""
    source_digest: str = ""
    effective_from: _dt.date | None = None
    effective_until: _dt.date | None = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExpressionRuleContext:
    """The evaluation input a predicate/rule matches against."""

    jurisdiction: str
    work_kind: str
    work_subkind: str | None
    work_date: _dt.date
    expression_role: str


@runtime_checkable
class PolicyPredicate(Protocol):
    """Sparse match predicate over a work context."""

    def matches(self, context: ExpressionRuleContext) -> bool: ...


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class WorkKindPredicate:
    value: str

    def matches(self, context: ExpressionRuleContext) -> bool:
        return context.work_kind == self.value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class WorkSubkindPredicate:
    value: str

    def matches(self, context: ExpressionRuleContext) -> bool:
        return context.work_subkind == self.value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class EffectiveWithinPredicate:
    """Half-open ``[valid_from, valid_until)`` — anchored to authority dates."""

    valid_from: _dt.date
    valid_until: _dt.date | None

    def matches(self, context: ExpressionRuleContext) -> bool:
        if context.work_date < self.valid_from:
            return False
        if self.valid_until is not None and context.work_date >= self.valid_until:
            return False
        return True


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExpressionRequirementRule:
    """One sparse, versioned, AUTHORITY-BACKED policy rule."""

    rule_id: str
    policy_version: str
    jurisdiction: str
    work_kind: str
    work_subkind: str | None = None
    valid_from: _dt.date = _dt.date(1, 1, 1)
    valid_until: _dt.date | None = None  # half-open [valid_from, valid_until)
    expression_role: str = ExpressionRole.AUTHENTIC_ENACTED_TEXT.value
    requirement_effect: str = RequirementEffect.REQUIRE.value
    languages: frozenset[LanguageTag] = frozenset()
    match_predicates: tuple[PolicyPredicate, ...] = ()
    authority_citations: tuple[AuthorityCitation, ...] = ()
    legal_review_status: str = LegalReviewStatus.DRAFT.value
    overrides_rule_ids: tuple[str, ...] = ()
    supersedes_rule_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.rule_id:
            raise ValueError("ExpressionRequirementRule.rule_id must be non-empty")
        if not self.policy_version:
            raise ValueError("ExpressionRequirementRule.policy_version must be non-empty")
        if self.valid_from < _dt.date(1, 1, 1):
            raise ValueError("ExpressionRequirementRule.valid_from is invalid")
        if self.valid_until is not None and self.valid_until <= self.valid_from:
            raise ValueError("valid_until must be after valid_from (half-open interval)")
        if not self.languages:
            raise ValueError(
                "ExpressionRequirementRule.languages must be non-empty (no jurisdiction defaults)"
            )
        # "No citation, no policy": a rule without a typed authority
        # citation is a construction error, never a policy.
        if not self.authority_citations:
            raise ValueError(
                f"rule {self.rule_id!r} has no AuthorityCitation — 'no citation, no policy'"
            )

    def is_effective(self, work_date: _dt.date) -> bool:
        if work_date < self.valid_from:
            return False
        if self.valid_until is not None and work_date >= self.valid_until:
            return False
        return True

    def all_predicates_match(self, context: ExpressionRuleContext) -> bool:
        return all(pred.matches(context) for pred in self.match_predicates)

    def applies_to(
        self,
        context: ExpressionRuleContext,
    ) -> bool:
        if context.jurisdiction != self.jurisdiction:
            return False
        if context.work_kind != self.work_kind:
            return False
        if self.work_subkind is not None and context.work_subkind != self.work_subkind:
            return False
        if context.expression_role != self.expression_role:
            return False
        if not self.is_effective(context.work_date):
            return False
        return self.all_predicates_match(context)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExpressionRequirementResult:
    """Evaluation of one (work, expression_role, language) cell."""

    work_id: str
    expression_role: str
    language: LanguageTag
    requirement_status: str
    matched_rule_ids: tuple[str, ...]
    source_presence_status: str
    evidence_refs: tuple[str, ...] = ()
    blocking_claim_scopes: tuple[str, ...] = ()


def _requirements_for_cell(
    rules: Sequence[ExpressionRequirementRule],
    context: ExpressionRuleContext,
    language: LanguageTag,
) -> list[ExpressionRequirementRule]:
    applicable: list[ExpressionRequirementRule] = []
    for rule in rules:
        if not rule.applies_to(context):
            continue
        if language not in rule.languages:
            continue
        applicable.append(rule)
    return applicable


def _resolves_conflict(
    conflicting: ExpressionRequirementRule,
    winning: ExpressionRequirementRule,
    all_rules: Sequence[ExpressionRequirementRule],
) -> bool:
    """True when ``winning`` explicitly overrides/supersedes ``conflicting``.

    Conflicts resolve ONLY by an explicit, tested override/supersede relation —
    never by list order, registry insertion order, or accidental "most specific
    wins" (the explicit policy-conflict contract).
    """
    if winning.rule_id in conflicting.overrides_rule_ids:
        return True
    if winning.rule_id in conflicting.supersedes_rule_ids:
        return True
    # A later reviewed rule may supersede an earlier one on the same scope ONLY
    # when it declares the superseded rule id in supersedes_rule_ids.
    superseding = [r for r in all_rules if conflicting.rule_id in r.supersedes_rule_ids]
    return any(r.rule_id == winning.rule_id for r in superseding)


def evaluate_requirements(
    rules: Sequence[ExpressionRequirementRule],
    *,
    work_id: str,
    jurisdiction: str,
    work_kind: str,
    work_subkind: str | None,
    work_date: _dt.date,
    expression_role: str,
    language: LanguageTag,
    source_presence_status: str = SourcePresenceStatus.NOT_CHECKED.value,
    strict: bool = False,
) -> ExpressionRequirementResult:
    """Evaluate one (work, role, language) cell against the rule registry.

    In strict mode ONLY ``approved_for_strict`` rules participate; otherwise
    ``reviewed`` + ``approved_for_strict`` rules do. ``draft`` rules NEVER bind.
    No applicable rule -> ``unknown`` (a typed residual, not a pass). Two rules
    with incompatible effects for the same cell -> ``conflict`` unless an
    explicit override/supersede relation resolves it.
    """
    allowed = (
        {LegalReviewStatus.APPROVED_FOR_STRICT.value}
        if strict
        else {LegalReviewStatus.REVIEWED.value, LegalReviewStatus.APPROVED_FOR_STRICT.value}
    )
    eligible = [r for r in rules if r.legal_review_status in allowed]
    context = ExpressionRuleContext(
        jurisdiction=jurisdiction,
        work_kind=work_kind,
        work_subkind=work_subkind,
        work_date=work_date,
        expression_role=expression_role,
    )
    applicable = _requirements_for_cell(eligible, context, language)
    if not applicable:
        return ExpressionRequirementResult(
            work_id=work_id,
            expression_role=expression_role,
            language=language,
            requirement_status=RequirementStatus.UNKNOWN.value,
            matched_rule_ids=(),
            source_presence_status=source_presence_status,
        )

    require_rules = [r for r in applicable if r.requirement_effect == RequirementEffect.REQUIRE.value]
    exempt_rules = [r for r in applicable if r.requirement_effect == RequirementEffect.EXEMPT.value]

    if require_rules and exempt_rules:
        # Fail closed: incompatible effects for the same cell. Only an explicit
        # override/supersede between the specific rules resolves it.
        resolved = False
        for exempt in exempt_rules:
            for require in require_rules:
                if _resolves_conflict(exempt, require, eligible):
                    resolved = True
                    break
            if resolved:
                break
        if not resolved:
            return ExpressionRequirementResult(
                work_id=work_id,
                expression_role=expression_role,
                language=language,
                requirement_status=RequirementStatus.CONFLICT.value,
                matched_rule_ids=tuple(r.rule_id for r in applicable),
                source_presence_status=source_presence_status,
            )

    if exempt_rules:
        status = RequirementStatus.NOT_REQUIRED.value
        matched = tuple(r.rule_id for r in exempt_rules)
    else:
        status = RequirementStatus.REQUIRED.value
        matched = tuple(r.rule_id for r in require_rules)

    blocking_scopes: tuple[str, ...] = ()
    if status == RequirementStatus.REQUIRED.value and source_presence_status in (
        SourcePresenceStatus.ARCHIVE_MISSING.value,
        SourcePresenceStatus.KEEPER_MISSING.value,
        SourcePresenceStatus.UNREADABLE.value,
    ):
        blocking_scopes = (
            f"{language.value}_expression_claim",
            "parallel_fi_sv_completeness_claim",
        )

    return ExpressionRequirementResult(
        work_id=work_id,
        expression_role=expression_role,
        language=language,
        requirement_status=status,
        matched_rule_ids=matched,
        source_presence_status=source_presence_status,
        evidence_refs=tuple(
            citation.source_locator
            for rule in applicable
            for citation in rule.authority_citations
            if citation.source_locator
        ),
        blocking_claim_scopes=blocking_scopes,
    )
