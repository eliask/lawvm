"""Typed Polish commencement rules and pending temporal conditions."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from typing import Optional

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.poland.amendment_ast import PLSourceSpan


POLAND_COMMENCEMENT_SCHEMA = "lawvm.poland.commencement.v1"


class PLCommencementKind(StrEnum):
    FIXED_DATE = "fixed_date"
    PUBLICATION_DAY = "publication_day"
    PUBLICATION_RELATIVE_DAYS = "publication_relative_days"
    PUBLICATION_RELATIVE_MONTHS = "publication_relative_months"
    EXTERNAL_EVENT = "external_event"
    UNPARSED = "unparsed"


_DATE_RE = compile_classifier_regex(
    r"(?P<day>[0-3]?[0-9])\s+(?P<month>stycznia|lutego|marca|kwietnia|maja|"
    r"czerwca|lipca|sierpnia|wrze[sś]nia|pa[zź]dziernika|listopada|grudnia)"
    r"\s+(?P<year>[0-9]{4})\s*r\.?",
    re.IGNORECASE,
    classifier_id="pl.commencement.polish_date",
)
_ISO_DATE_RE = compile_classifier_regex(
    r"(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})",
    classifier_id="pl.commencement.iso_date",
)
_RELATIVE_RE = compile_classifier_regex(
    r"po\s+up[lł]ywie\s+(?P<days>[0-9]{1,4})\s+dni\s+od\s+dnia\s+og[lł]oszenia",
    re.IGNORECASE,
    classifier_id="pl.commencement.relative_days",
)
_RELATIVE_MONTHS_RE = compile_classifier_regex(
    r"po\s+up[lł]ywie\s+(?P<months>[0-9]{1,3})\s+miesi[aą]ca(?:ch)?\s+"
    r"od\s+dnia\s+og[lł]oszenia",
    re.IGNORECASE,
    classifier_id="pl.commencement.relative_months",
)
_PUBLICATION_DAY_RE = compile_classifier_regex(
    r"z\s+dniem\s+og[lł]oszenia",
    re.IGNORECASE,
    classifier_id="pl.commencement.publication_day",
)
_EXTERNAL_EVENT_RE = compile_classifier_regex(
    r"z[ ]{1,8}dniem[ ]{1,8}(?:og[lł]oszenia|wydania)[ ]{1,8}"
    r"(?P<event>komunikatu|obwieszczenia|rozporz[aą]dzenia)",
    re.IGNORECASE,
    classifier_id="pl.commencement.external_event",
)
_COMMENCEMENT_CONTEXT_RE = compile_classifier_regex(
    r"(?:wchodzi(?:ą)?\s+w\s+[żz]ycie|wejdzie\s+w\s+[żz]ycie|"
    r"z\s+dniem|po\s+up[lł]ywie\s+[0-9]{1,4}\s+(?:dni|miesi[aą]ca(?:ch)?)\s+"
    r"od\s+dnia\s+og[lł]oszenia|"
    r"obowi[aą]zuje|stosuje\s+si[eę])",
    re.IGNORECASE,
    classifier_id="pl.commencement.context",
)

_MONTHS: dict[str, int] = {
    "stycznia": 1,
    "lutego": 2,
    "marca": 3,
    "kwietnia": 4,
    "maja": 5,
    "czerwca": 6,
    "lipca": 7,
    "sierpnia": 8,
    "września": 9,
    "wrzesnia": 9,
    "października": 10,
    "pazdziernika": 10,
    "listopada": 11,
    "grudnia": 12,
}


@dataclass(frozen=True, slots=True)
class PLCommencementRule:
    kind: PLCommencementKind
    source_text: str
    source_span: Optional[PLSourceSpan]
    rule_id: str
    fixed_date: str = ""
    relative_days: int | None = None
    relative_months: int | None = None
    external_event: str = ""
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if self.kind is PLCommencementKind.FIXED_DATE and not self.fixed_date:
            raise ValueError("fixed commencement rule requires fixed_date")
        if self.kind is PLCommencementKind.PUBLICATION_RELATIVE_DAYS:
            if self.relative_days is None or self.relative_days < 0:
                raise ValueError("relative commencement rule requires non-negative days")
        if self.kind is PLCommencementKind.PUBLICATION_RELATIVE_MONTHS:
            if self.relative_months is None or self.relative_months < 0:
                raise ValueError("relative commencement rule requires non-negative months")
        if self.kind is PLCommencementKind.EXTERNAL_EVENT and not self.external_event:
            raise ValueError("external-event commencement requires event text")
        if self.replay_authorized:
            raise ValueError("commencement parser output cannot itself authorize replay")


@dataclass(frozen=True, slots=True)
class PLCommencementResidual:
    source_text: str
    source_span: Optional[PLSourceSpan]
    rule_id: str
    reason: str
    maximum_claim: str = "no effective date selected"


@dataclass(frozen=True, slots=True)
class PLCommencementParseResult:
    rule: Optional[PLCommencementRule]
    residual: Optional[PLCommencementResidual]

    def __post_init__(self) -> None:
        if (self.rule is None) == (self.residual is None):
            raise ValueError("commencement parse result must carry one rule or residual")


def _fixed_date(text: str, match: re.Match[str]) -> str:
    day = int(match.group("day"))
    month_name = match.group("month").lower().replace("ś", "ś").replace("ź", "ź")
    month = _MONTHS.get(month_name)
    if month is None:
        raise ValueError(f"POLAND.COMMENCEMENT.MONTH_UNKNOWN: {month_name!r}")
    year = int(match.group("year"))
    try:
        return date(year, month, day).isoformat()
    except ValueError as exc:
        raise ValueError(
            f"POLAND.COMMENCEMENT.DATE_INVALID: source={match.group(0)!r}"
        ) from exc


def parse_poland_commencement_clause(
    text: str,
    *,
    source_span: Optional[PLSourceSpan] = None,
) -> PLCommencementParseResult:
    """Parse one bounded commencement formula without selecting a timeline."""

    if not isinstance(text, str) or not text.strip():
        raise ValueError("commencement text must be non-empty")
    clause = text.strip()
    # A date in a title, citation or amending payload is not a commencement
    # fact.  Require a typed lifecycle context before interpreting any date.
    if _COMMENCEMENT_CONTEXT_RE.search(clause) is None:
        return PLCommencementParseResult(
            rule=None,
            residual=PLCommencementResidual(
                source_text=clause,
                source_span=source_span,
                rule_id="POLAND.COMMENCEMENT.CONTEXT_MISSING",
                reason=f"date/event text lacks an explicit commencement context; source={clause[:400]!r}",
            ),
        )
    # Prefer relative/event productions before fixed dates.  Amendment text
    # routinely cites the amended Act's historical publication date before the
    # operative commencement sentence; choosing the first date would attach
    # the wrong lifecycle effect.
    relative = _RELATIVE_RE.search(clause)
    if relative is not None:
        return PLCommencementParseResult(
            rule=PLCommencementRule(
                kind=PLCommencementKind.PUBLICATION_RELATIVE_DAYS,
                source_text=clause,
                source_span=source_span,
                rule_id="POLAND.COMMENCEMENT.PUBLICATION_RELATIVE_DAYS",
                relative_days=int(relative.group("days")),
            ),
            residual=None,
        )
    relative_months = _RELATIVE_MONTHS_RE.search(clause)
    if relative_months is not None:
        return PLCommencementParseResult(
            rule=PLCommencementRule(
                kind=PLCommencementKind.PUBLICATION_RELATIVE_MONTHS,
                source_text=clause,
                source_span=source_span,
                rule_id="POLAND.COMMENCEMENT.PUBLICATION_RELATIVE_MONTHS",
                relative_months=int(relative_months.group("months")),
            ),
            residual=None,
        )
    # Check the event-qualified form before the shorter ``z dniem
    # ogłoszenia`` production.  Otherwise ``z dniem ogłoszenia komunikatu``
    # would be silently downgraded to publication-day.
    external = _EXTERNAL_EVENT_RE.search(clause)
    if external is not None:
        event = external.group("event").strip()
        return PLCommencementParseResult(
            rule=PLCommencementRule(
                kind=PLCommencementKind.EXTERNAL_EVENT,
                source_text=clause,
                source_span=source_span,
                rule_id="POLAND.COMMENCEMENT.EXTERNAL_EVENT_PENDING",
                external_event=event,
            ),
            residual=None,
        )
    if _PUBLICATION_DAY_RE.search(clause) is not None:
        return PLCommencementParseResult(
            rule=PLCommencementRule(
                kind=PLCommencementKind.PUBLICATION_DAY,
                source_text=clause,
                source_span=source_span,
                rule_id="POLAND.COMMENCEMENT.PUBLICATION_DAY",
            ),
            residual=None,
        )

    # Search dates only from the explicit lifecycle context onward.  This
    # prevents a cited ``ustawa z dnia ...`` date from becoming the effective
    # date of the amending provision.
    context = _COMMENCEMENT_CONTEXT_RE.search(clause)
    context_start = context.start() if context is not None else 0
    fixed = _DATE_RE.search(clause, context_start)
    if fixed is not None:
        return PLCommencementParseResult(
            rule=PLCommencementRule(
                kind=PLCommencementKind.FIXED_DATE,
                source_text=clause,
                source_span=source_span,
                rule_id="POLAND.COMMENCEMENT.FIXED_POLISH_DATE",
                fixed_date=_fixed_date(clause, fixed),
            ),
            residual=None,
        )
    iso = _ISO_DATE_RE.search(clause, context_start)
    if iso is not None:
        try:
            fixed_value = date.fromisoformat(iso.group("date")).isoformat()
        except ValueError as exc:
            raise ValueError(
                f"POLAND.COMMENCEMENT.DATE_INVALID: source={iso.group(0)!r}"
            ) from exc
        return PLCommencementParseResult(
            rule=PLCommencementRule(
                kind=PLCommencementKind.FIXED_DATE,
                source_text=clause,
                source_span=source_span,
                rule_id="POLAND.COMMENCEMENT.FIXED_ISO",
                fixed_date=fixed_value,
            ),
            residual=None,
        )
    return PLCommencementParseResult(
        rule=None,
        residual=PLCommencementResidual(
            source_text=clause,
            source_span=source_span,
            rule_id="POLAND.COMMENCEMENT.UNPARSED",
            reason=f"no admitted commencement production; source={clause[:400]!r}",
        ),
    )


def resolve_publication_relative_date(
    rule: PLCommencementRule,
    publication_date: str,
) -> str:
    """Resolve a relative rule only when a typed publication date is supplied."""

    if rule.kind is PLCommencementKind.PUBLICATION_DAY:
        return date.fromisoformat(publication_date).isoformat()
    base = date.fromisoformat(publication_date)
    if rule.kind is PLCommencementKind.PUBLICATION_RELATIVE_DAYS:
        if rule.relative_days is None:
            raise ValueError("relative commencement rule has no day delay")
        return (base + timedelta(days=rule.relative_days)).isoformat()
    if rule.kind is not PLCommencementKind.PUBLICATION_RELATIVE_MONTHS:
        raise ValueError("only publication-relative commencement rules may use this resolver")
    if rule.relative_months is None:
        raise ValueError("relative commencement rule has no month delay")
    month_index = base.year * 12 + (base.month - 1) + rule.relative_months
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    day = min(base.day, calendar.monthrange(year, month)[1])
    return date(year, month, day).isoformat()


__all__ = [
    "PLCommencementKind",
    "PLCommencementParseResult",
    "PLCommencementResidual",
    "PLCommencementRule",
    "POLAND_COMMENCEMENT_SCHEMA",
    "parse_poland_commencement_clause",
    "resolve_publication_relative_date",
]
