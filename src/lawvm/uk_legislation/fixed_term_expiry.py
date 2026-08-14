"""Typed UK whole-statute fixed-term expiry recognition.

This is the UK owner for the narrow explicit-date family of whole-law
validity clauses.  It consumes already-materialised ``ProvisionTimeline``
content and emits either a proof-carrying :class:`StatuteValidityBound` or a
typed diagnostic.  It never changes replay operations and never treats keeper
text as authority.

The supported grammar is deliberately conservative:

* a sentence must name ``this Act``/``this Order``/``this instrument``;
* the same sentence must carry ``remain/continue in force until`` or
  ``cease to have effect at the end of``;
* exactly one calendar date must follow that expiry marker.

Duration, event-relative, bare ``expires on`` and section-scoped forms remain
diagnostic frontiers.  A future grammar extension must add a typed production
and a source witness instead of widening this recognizer with a fallback.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import datetime as dt
import hashlib
import re
import unicodedata

from lawvm.core.ir import LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.statute_validity import (
    StatuteValidityBound,
    expires_on_from_valid_until,
    governing_bound as _governing_bound,
    is_expired_at,
)


UK_FIXED_TERM_EXPIRY_RULE_ID = "uk_fixed_term_expiry.explicit_date_v1"
UK_FIXED_TERM_EXPIRY_UNPARSEABLE = "uk_fixed_term_expiry_unparseable"
UK_FIXED_TERM_EXPIRY_AMBIGUOUS = "uk_fixed_term_expiry_ambiguous"
UK_FIXED_TERM_EXPIRY_SCOPED_UNSUPPORTED = "uk_fixed_term_expiry_scoped_unsupported"
UK_FIXED_TERM_EXPIRY_DURATION_UNSUPPORTED = "uk_fixed_term_expiry_duration_unsupported"
UK_FIXED_TERM_EXPIRY_EVENT_UNSUPPORTED = "uk_fixed_term_expiry_event_unsupported"
UK_FIXED_TERM_EXPIRY_BARE_DATE_UNSUPPORTED = "uk_fixed_term_expiry_bare_date_unsupported"

_CLAUSE_TEXT_LIMIT = 400
_WHOLE_LAW_SUBJECT_RE = compile_classifier_regex(
    r"\bthis\s+(?:act|order|instrument|regulation|regulations)\b",
    re.IGNORECASE,
    classifier_id="uk.fixed_term_expiry.whole_law_subject",
)
_SCOPED_SUBJECT_RE = compile_classifier_regex(
    r"\bthis\s+(?:section|part|chapter|paragraph|schedule)\b",
    re.IGNORECASE,
    classifier_id="uk.fixed_term_expiry.scoped_subject",
)
_EXPLICIT_EXPIRY_MARKER_RE = compile_classifier_regex(
    r"\b(?:remain|remains|continue|continues)\s+in\s+force\s+until\b"
    r"|\bceases?\s+to\s+have\s+effect\s+at\s+the\s+end\s+of\b"
    r"|\bcease\s+to\s+have\s+effect\s+at\s+the\s+end\s+of\b"
    r"|\bin\s+force\s+up\s+to\s+and\s+including\b",
    re.IGNORECASE,
    classifier_id="uk.fixed_term_expiry.explicit_marker",
)
_DURATION_MARKER_RE = compile_classifier_regex(
    r"\b(?:remain|remains|continue|continues)\s+in\s+force\s+for\b"
    r"|\bfor\s+(?:a|one|two|three|four|five|six|seven|eight|nine|ten|\d{1,3})\s+"
    r"(?:year|years|month|months)\b",
    re.IGNORECASE,
    classifier_id="uk.fixed_term_expiry.duration_marker",
)
_EVENT_MARKER_RE = compile_classifier_regex(
    r"\b(?:until|up\s+to)\s+(?:the\s+date|such\s+time|an\s+order|a\s+day)\b"
    r"|\bat\s+the\s+end\s+of\s+(?:an?|the)\s+"
    r"(?:order|regulation|instrument|period)\b",
    re.IGNORECASE,
    classifier_id="uk.fixed_term_expiry.event_marker",
)
_BARE_DATE_MARKER_RE = compile_classifier_regex(
    r"\b(?:expires?|terminates?|ceases?)\s+on\b",
    re.IGNORECASE,
    classifier_id="uk.fixed_term_expiry.bare_date_marker",
)
_DATE_RE = compile_classifier_regex(
    r"\b(?:(?P<day>\d{1,2})(?:st|nd|rd|th)?\s+"
    r"(?P<month>January|February|March|April|May|June|July|August|September|"
    r"October|November|December)\s+(?P<year>\d{4})"
    r"|(?P<iso_year>\d{4})-(?P<iso_month>\d{2})-(?P<iso_day>\d{2})"
    r"|(?P<slash_day>\d{1,2})/(?P<slash_month>\d{1,2})/(?P<slash_year>\d{4}))\b",
    re.IGNORECASE,
    classifier_id="uk.fixed_term_expiry.explicit_date",
)
_SENTENCE_RE = compile_classifier_regex(
    r"[^.!?;]{1,800}(?:[.!?;]|$)",
    re.IGNORECASE,
    classifier_id="uk.fixed_term_expiry.sentence_scanner",
)
_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}


@dataclass(frozen=True, slots=True)
class UKFixedTermDiagnostic:
    """Self-evidencing residual for a recognised UK expiry surface."""

    code: str
    statute_id: str
    address: str
    effective: str
    detail: str
    clause_text: str = ""

    def __post_init__(self) -> None:
        if not self.code.strip() or not self.statute_id.strip():
            raise ValueError("UK fixed-term diagnostic requires code and statute")
        if not self.address.strip() or not self.effective.strip():
            raise ValueError("UK fixed-term diagnostic requires address/effective")
        if len(self.clause_text) > _CLAUSE_TEXT_LIMIT:
            raise ValueError("UK fixed-term diagnostic clause_text exceeds bounded limit")


@dataclass(frozen=True, slots=True)
class UKFixedTermExtraction:
    """All explicit UK whole-statute bounds and typed residuals for one statute."""

    statute_id: str
    bounds: tuple[StatuteValidityBound, ...]
    diagnostics: tuple[UKFixedTermDiagnostic, ...]
    has_candidate: bool

    def __post_init__(self) -> None:
        if not self.statute_id.strip():
            raise ValueError("UK fixed-term extraction requires statute_id")
        if any(bound.statute_id != self.statute_id for bound in self.bounds):
            raise ValueError("UK fixed-term bounds must name the extraction statute")
        if any(
            diagnostic.statute_id != self.statute_id for diagnostic in self.diagnostics
        ):
            raise ValueError("UK fixed-term diagnostics must name the extraction statute")


def _normalize_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).split())


def _date_from_match(match: re.Match[str]) -> dt.date | None:
    if match.group("day") is not None:
        day = int(match.group("day"))
        month = _MONTHS[match.group("month").casefold()]
        year = int(match.group("year"))
    elif match.group("iso_year") is not None:
        year = int(match.group("iso_year"))
        month = int(match.group("iso_month"))
        day = int(match.group("iso_day"))
    else:
        year = int(match.group("slash_year"))
        month = int(match.group("slash_month"))
        day = int(match.group("slash_day"))
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


def _content_hash(version: ProvisionVersion) -> str:
    if version.content_hash:
        return version.content_hash
    text = irnode_to_text(version.content) if version.content is not None else ""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _source_version_id(version: ProvisionVersion, statute_id: str) -> str:
    if version.source is not None and version.source.statute_id:
        return version.source.statute_id
    return statute_id


def _diagnostic(
    code: str,
    *,
    statute_id: str,
    address: LegalAddress,
    version: ProvisionVersion,
    clause_text: str,
    detail: str,
) -> UKFixedTermDiagnostic:
    return UKFixedTermDiagnostic(
        code=code,
        statute_id=statute_id,
        address=str(address),
        effective=version.effective,
        detail=detail,
        clause_text=clause_text[:_CLAUSE_TEXT_LIMIT],
    )


def _parse_explicit_bound(
    clause: str,
    *,
    marker: re.Match[str],
) -> tuple[dt.date | None, str | None]:
    """Parse exactly one date after an owned expiry marker."""

    dates = tuple(_DATE_RE.finditer(clause, marker.end()))
    parsed = tuple(date for match in dates if (date := _date_from_match(match)) is not None)
    if len(parsed) == 1:
        return parsed[0], None
    if len(parsed) > 1:
        return None, UK_FIXED_TERM_EXPIRY_AMBIGUOUS
    if dates:
        return None, UK_FIXED_TERM_EXPIRY_UNPARSEABLE
    return None, UK_FIXED_TERM_EXPIRY_UNPARSEABLE


def extract_fixed_term_bounds(
    *,
    statute_id: str,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
) -> UKFixedTermExtraction:
    """Recognise explicit-date whole-statute expiry clauses conservatively."""

    bounds: list[StatuteValidityBound] = []
    diagnostics: list[UKFixedTermDiagnostic] = []
    claimed_depth: dict[tuple[str, str], int] = {}
    sequence = 0
    has_candidate = False

    for address in sorted(timelines, key=lambda item: (len(item.path), str(item))):
        timeline = timelines[address]
        for version in timeline.versions:
            if version.content is None:
                continue
            text = _normalize_text(irnode_to_text(version.content))
            for sentence_match in _SENTENCE_RE.finditer(text):
                clause = sentence_match.group(0).strip()
                whole = _WHOLE_LAW_SUBJECT_RE.search(clause)
                scoped = _SCOPED_SUBJECT_RE.search(clause)
                marker = _EXPLICIT_EXPIRY_MARKER_RE.search(clause)
                if whole is None and scoped is None:
                    continue
                if whole is not None and _EVENT_MARKER_RE.search(clause):
                    has_candidate = True
                    diagnostics.append(
                        _diagnostic(
                            UK_FIXED_TERM_EXPIRY_EVENT_UNSUPPORTED,
                            statute_id=statute_id,
                            address=address,
                            version=version,
                            clause_text=clause,
                            detail=(
                                "whole-law event-relative expiry requires a "
                                "typed event-bound resolver"
                            ),
                        )
                    )
                    continue
                if whole is not None and _DURATION_MARKER_RE.search(clause):
                    has_candidate = True
                    diagnostics.append(
                        _diagnostic(
                            UK_FIXED_TERM_EXPIRY_DURATION_UNSUPPORTED,
                            statute_id=statute_id,
                            address=address,
                            version=version,
                            clause_text=clause,
                            detail=(
                                "whole-law duration is recognised but no pinned "
                                "UK duration arithmetic owner exists"
                            ),
                        )
                    )
                    continue
                if whole is not None and _BARE_DATE_MARKER_RE.search(clause):
                    has_candidate = True
                    diagnostics.append(
                        _diagnostic(
                            UK_FIXED_TERM_EXPIRY_BARE_DATE_UNSUPPORTED,
                            statute_id=statute_id,
                            address=address,
                            version=version,
                            clause_text=clause,
                            detail=(
                                "bare expires-on language has unresolved "
                                "inclusive/exclusive date semantics"
                            ),
                        )
                    )
                    continue
                if marker is None:
                    if whole is not None and _DURATION_MARKER_RE.search(clause):
                        has_candidate = True
                        diagnostics.append(
                            _diagnostic(
                                UK_FIXED_TERM_EXPIRY_DURATION_UNSUPPORTED,
                                statute_id=statute_id,
                                address=address,
                                version=version,
                                clause_text=clause,
                                detail=(
                                    "whole-law duration is recognised but no pinned "
                                    "UK duration arithmetic owner exists"
                                ),
                            )
                        )
                    elif whole is not None and _EVENT_MARKER_RE.search(clause):
                        has_candidate = True
                        diagnostics.append(
                            _diagnostic(
                                UK_FIXED_TERM_EXPIRY_EVENT_UNSUPPORTED,
                                statute_id=statute_id,
                                address=address,
                                version=version,
                                clause_text=clause,
                                detail=(
                                    "whole-law event-relative expiry requires a "
                                    "typed event-bound resolver"
                                ),
                            )
                        )
                    elif whole is not None and _BARE_DATE_MARKER_RE.search(clause):
                        has_candidate = True
                        diagnostics.append(
                            _diagnostic(
                                UK_FIXED_TERM_EXPIRY_BARE_DATE_UNSUPPORTED,
                                statute_id=statute_id,
                                address=address,
                                version=version,
                                clause_text=clause,
                                detail=(
                                    "bare expires-on language has unresolved "
                                    "inclusive/exclusive date semantics"
                                ),
                            )
                        )
                    elif scoped is not None:
                        diagnostics.append(
                            _diagnostic(
                                UK_FIXED_TERM_EXPIRY_SCOPED_UNSUPPORTED,
                                statute_id=statute_id,
                                address=address,
                                version=version,
                                clause_text=clause,
                                detail=(
                                    "section-scoped expiry is not lifted into a "
                                    "whole-statute validity bound"
                                ),
                            )
                        )
                    continue
                if whole is None:
                    diagnostics.append(
                        _diagnostic(
                            UK_FIXED_TERM_EXPIRY_SCOPED_UNSUPPORTED,
                            statute_id=statute_id,
                            address=address,
                            version=version,
                            clause_text=clause,
                            detail=(
                                "scoped expiry clause is not lifted into a "
                                "whole-statute validity bound"
                            ),
                        )
                    )
                    continue

                has_candidate = True
                valid_until, parse_error = _parse_explicit_bound(clause, marker=marker)
                if valid_until is None:
                    diagnostics.append(
                        _diagnostic(
                            parse_error or UK_FIXED_TERM_EXPIRY_UNPARSEABLE,
                            statute_id=statute_id,
                            address=address,
                            version=version,
                            clause_text=clause,
                            detail="whole-law explicit expiry date is missing or invalid",
                        )
                    )
                    continue
                source_id = _source_version_id(version, statute_id)
                claim_key = (version.effective, source_id)
                depth = len(address.path)
                prior_depth = claimed_depth.get(claim_key)
                if prior_depth is not None and depth >= prior_depth:
                    continue
                bounds[:] = [
                    bound
                    for bound in bounds
                    if not (
                        bound.effective == version.effective
                        and bound.source_version_id == source_id
                    )
                ]
                expires_on = expires_on_from_valid_until(valid_until).isoformat()
                bounds.append(
                    StatuteValidityBound(
                        statute_id=statute_id,
                        scope="whole_statute",
                        effective=version.effective,
                        enacted=version.enacted or None,
                        valid_until=valid_until.isoformat(),
                        expires_on=expires_on,
                        source_provision=address,
                        source_version_id=source_id,
                        source_hash=_content_hash(version),
                        source_span=None,
                        rule_id=UK_FIXED_TERM_EXPIRY_RULE_ID,
                        source_text=clause[:500],
                        source_sequence=sequence,
                    )
                )
                sequence += 1
                claimed_depth[claim_key] = depth

    by_effective: dict[str, set[str]] = {}
    for bound in bounds:
        by_effective.setdefault(bound.effective, set()).add(bound.valid_until)
    for effective, values in by_effective.items():
        if len(values) > 1:
            diagnostics.append(
                UKFixedTermDiagnostic(
                    code=UK_FIXED_TERM_EXPIRY_AMBIGUOUS,
                    statute_id=statute_id,
                    address="<whole_statute>",
                    effective=effective,
                    detail=f"conflicting whole-law bounds: {sorted(values)}",
                )
            )
    return UKFixedTermExtraction(
        statute_id=statute_id,
        bounds=tuple(bounds),
        diagnostics=tuple(diagnostics),
        has_candidate=has_candidate,
    )


def has_ambiguity(extraction: UKFixedTermExtraction) -> bool:
    return any(
        diagnostic.code == UK_FIXED_TERM_EXPIRY_AMBIGUOUS
        for diagnostic in extraction.diagnostics
    )


def governing_unparseable(
    extraction: UKFixedTermExtraction,
    *,
    as_of: str,
    query_type: str,
) -> UKFixedTermDiagnostic | None:
    """Return the latest unresolved clause that would govern this query."""

    unresolved_codes = frozenset(
        {
            UK_FIXED_TERM_EXPIRY_UNPARSEABLE,
            UK_FIXED_TERM_EXPIRY_AMBIGUOUS,
            UK_FIXED_TERM_EXPIRY_DURATION_UNSUPPORTED,
            UK_FIXED_TERM_EXPIRY_EVENT_UNSUPPORTED,
            UK_FIXED_TERM_EXPIRY_BARE_DATE_UNSUPPORTED,
        }
    )
    candidates = tuple(
        diagnostic
        for diagnostic in extraction.diagnostics
        if diagnostic.code in unresolved_codes and diagnostic.effective <= as_of
    )
    if not candidates:
        return None
    latest = max(candidates, key=lambda diagnostic: diagnostic.effective)
    for bound in extraction.bounds:
        if bound.effective < latest.effective or bound.effective > as_of:
            continue
        if query_type == "in_force" and bound.enacted and bound.enacted > as_of:
            continue
        return None
    return latest


def governing_bound(
    extraction: UKFixedTermExtraction,
    *,
    as_of: str,
    query_type: str,
) -> StatuteValidityBound | None:
    return _governing_bound(extraction.bounds, as_of=as_of, query_type=query_type)


__all__ = [
    "UKFixedTermDiagnostic",
    "UKFixedTermExtraction",
    "UK_FIXED_TERM_EXPIRY_AMBIGUOUS",
    "UK_FIXED_TERM_EXPIRY_BARE_DATE_UNSUPPORTED",
    "UK_FIXED_TERM_EXPIRY_DURATION_UNSUPPORTED",
    "UK_FIXED_TERM_EXPIRY_EVENT_UNSUPPORTED",
    "UK_FIXED_TERM_EXPIRY_RULE_ID",
    "UK_FIXED_TERM_EXPIRY_SCOPED_UNSUPPORTED",
    "UK_FIXED_TERM_EXPIRY_UNPARSEABLE",
    "extract_fixed_term_bounds",
    "governing_bound",
    "governing_unparseable",
    "has_ambiguity",
    "is_expired_at",
]
