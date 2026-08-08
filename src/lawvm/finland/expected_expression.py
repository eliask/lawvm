"""Finland expected-expression policy registry (QA3 §5).

QA3 splits the old combined ``ExpectedExpressionPolicy`` into a policy RULE and an
evaluated RESULT, and moves the rule into a jurisdiction policy registry — the legal
policy itself is research (Constitution §79 + Finlex publication practice); core
hosts only the generic expression identity, never jurisdiction defaults.

Two types:

* ``ExpectedExpressionRule`` — one versioned, sourced rule (which work kinds, in
  which periods, under which special regimes or source roles, expect which
  languages). ``expected_languages`` is REQUIRED (no Finland default).
* ``ExpressionExpectationResult`` — the evaluation of ONE work against a rule for
  ONE language, with a terminal status.
"""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass
from enum import StrEnum
from typing import Optional

from lawvm.core.expression_account import LanguageTag


class ExpectedExpressionStatus(StrEnum):
    """Terminal status for one (work, source role) × expected-language cell."""

    EXPECTED_AND_PRESENT = "expected_and_present"
    EXPECTED_KEEPER_MISSING = "expected_keeper_missing"
    EXPECTED_ARCHIVE_MISSING = "expected_archive_missing"
    NOT_EXPECTED_UNDER_POLICY = "not_expected_under_policy"
    REQUIREMENT_UNKNOWN = "requirement_unknown"
    UNSUPPORTED_WORK_KIND = "unsupported_work_kind"


@dataclass(frozen=True, slots=True)
class ExpectedExpressionRule:
    """A versioned, sourced policy rule. The legal authority backs each rule.

    ``expected_languages`` is REQUIRED — a rule must say what it expects; core
    must not guess a jurisdiction default. ``legal_authority_refs`` names the
    source (Constitution section, Finlex practice note, review record) supporting
    the expectation.
    """

    rule_id: str
    jurisdiction: str
    work_kind: str
    issuance_period: Optional[tuple[_dt.date, _dt.date]] = None
    special_legal_regime: Optional[str] = None
    source_role: Optional[str] = None
    expected_languages: frozenset[LanguageTag] = frozenset()
    legal_authority_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.rule_id:
            raise ValueError("ExpectedExpressionRule.rule_id must be non-empty")
        if not self.expected_languages:
            raise ValueError("ExpectedExpressionRule.expected_languages must be non-empty (no defaults)")


@dataclass(frozen=True, slots=True)
class ExpressionExpectationResult:
    """Evaluation of one work against one rule for one language — a terminal cell."""

    rule_id: str
    work_id: str
    language: LanguageTag
    source_role: str
    status: ExpectedExpressionStatus
    evidence_refs: tuple[str, ...] = ()
