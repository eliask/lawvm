"""Typed evidence parser for Polish temporal-effect families beyond basics.

The ordinary commencement parser owns fixed/publication-relative dates.  This
module owns the neighbouring source constructions that are not ordinary
commencement: retroactivity, expiry, temporary intervals and savings or
transitional rules.  It emits evidence or a bounded residual only; no carrier
in this module can authorize replay.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Optional

from lawvm.core.regex_safety import PrefilteredPattern, compile_classifier_regex
from lawvm.poland.amendment_ast import PLSourceSpan
from lawvm.substrate.canonical_json import JsonValue


POLAND_TEMPORAL_EFFECT_SCHEMA = "lawvm.poland.temporal_effects.v1"


class PLTemporalEffectKind(StrEnum):
    RETROACTIVE_FORCE = "retroactive_force"
    EXPIRY = "expiry"
    TEMPORARY_INTERVAL = "temporary_interval"
    SAVINGS_TRANSITION = "savings_transition"


class PLTemporalEffectDisposition(StrEnum):
    PROVED_SHAPE = "proved_shape"
    RESIDUAL = "typed_residual"


class PLExpiryBoundary(StrEnum):
    """Source-owned endpoint semantics for an expiry-shaped clause."""

    ON_DATE = "on_date"
    INCLUSIVE_END_DATE = "inclusive_end_date"


@dataclass(frozen=True, slots=True)
class PLTemporalEffect:
    """A source-owned temporal-effect candidate, never a replay permit."""

    kind: PLTemporalEffectKind
    source_text: str
    source_span: Optional[PLSourceSpan]
    rule_id: str
    start_date: str = ""
    end_date: str = ""
    transition_formula: str = ""
    metadata_candidate_date: str = ""
    expiry_boundary: PLExpiryBoundary | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.source_text or not self.rule_id:
            raise ValueError("temporal effect source_text and rule_id are required")
        if self.kind in {
            PLTemporalEffectKind.RETROACTIVE_FORCE,
            PLTemporalEffectKind.EXPIRY,
        } and not self.start_date:
            raise ValueError("dated temporal effect requires start_date")
        if self.kind is PLTemporalEffectKind.EXPIRY and self.expiry_boundary is None:
            raise ValueError("expiry effect requires typed endpoint semantics")
        if self.kind is PLTemporalEffectKind.TEMPORARY_INTERVAL and (
            not self.start_date or not self.end_date
        ):
            raise ValueError("temporary interval requires start and end dates")
        if self.kind is PLTemporalEffectKind.SAVINGS_TRANSITION and not self.transition_formula:
            raise ValueError("savings transition requires its source formula")
        if self.replay_authorized:
            raise ValueError("temporal effects cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_TEMPORAL_EFFECT_SCHEMA,
            "kind": self.kind.value,
            "source_text": self.source_text,
            "source_span": self.source_span.to_jsonable() if self.source_span is not None else None,
            "rule_id": self.rule_id,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "transition_formula": self.transition_formula,
            "metadata_candidate_date": self.metadata_candidate_date,
            "expiry_boundary": (
                self.expiry_boundary.value if self.expiry_boundary is not None else ""
            ),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLTemporalEffectResidual:
    source_text: str
    source_span: Optional[PLSourceSpan]
    rule_id: str
    reason: str
    maximum_claim: str = "no temporal state transition authorized"
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.source_text or not self.rule_id or not self.reason:
            raise ValueError("temporal effect residual fields are required")
        object.__setattr__(self, "source_text", self.source_text[:400])
        object.__setattr__(self, "reason", self.reason[:400])
        if self.replay_authorized:
            raise ValueError("temporal residuals cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.temporal_effect_residual.v1",
            "source_text": self.source_text,
            "source_span": self.source_span.to_jsonable() if self.source_span is not None else None,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "maximum_claim": self.maximum_claim,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLTemporalEffectResult:
    effect: Optional[PLTemporalEffect]
    residual: Optional[PLTemporalEffectResidual]
    disposition: PLTemporalEffectDisposition

    def __post_init__(self) -> None:
        if (self.effect is None) == (self.residual is None):
            raise ValueError("temporal effect result must carry exactly one outcome")
        expected = (
            PLTemporalEffectDisposition.PROVED_SHAPE
            if self.effect is not None
            else PLTemporalEffectDisposition.RESIDUAL
        )
        if self.disposition is not expected:
            raise ValueError("temporal effect disposition does not match its carrier")


_DATE_TEXT = (
    r"(?:[0-3]?[0-9]\s+(?:stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|"
    r"sierpnia|wrze[sś]nia|pa[zź]dziernika|listopada|grudnia)\s+[0-9]{4}\s*r?\.?|"
    r"[0-9]{4}-[0-9]{2}-[0-9]{2})"
)
_TEMPORAL_PREFILTER_RE = compile_classifier_regex(
    r"(?:z\s+mocą|traci\s+moc|przestaje\s+obowiązywać|obowiązuje\s+do\s+dnia|"
    r"w\s+okresie\s+od\s+dnia|(?:do|w)\s+(?:postępowań|spraw|wniosków|roszczeń))",
    re.IGNORECASE,
    classifier_id="pl.temporal_effect.prefilter",
)
_RETRO_RE = compile_classifier_regex(
    rf"z[ ]{{1,8}}mocą[ ]{{1,8}}(?:wsteczną[ ]{{1,8}}od|od)[ ]{{1,8}}dnia[ ]{{1,8}}"
    rf"(?P<retro_date>{_DATE_TEXT})",
    re.IGNORECASE,
    classifier_id="pl.temporal_effect.retroactive",
)
_EXPIRY_RE = compile_classifier_regex(
    rf"(?:(?:traci\s+moc|przestaje\s+obowiązywać)\s+(?:z\s+dniem|od\s+dnia)\s+"
    rf"(?P<expiry_date>{_DATE_TEXT})|obowiązuje\s+do\s+dnia\s+(?P<expiry_to>{_DATE_TEXT}))",
    re.IGNORECASE,
    classifier_id="pl.temporal_effect.expiry",
)
_INTERVAL_RE = compile_classifier_regex(
    rf"w\s+okresie\s+od\s+dnia\s+(?P<interval_start>{_DATE_TEXT})\s+"
    rf"do\s+dnia\s+(?P<interval_end>{_DATE_TEXT})",
    re.IGNORECASE,
    classifier_id="pl.temporal_effect.interval",
)
_SAVINGS_RE = compile_classifier_regex(
    r"(?:do|w)\s+(?:postępowań|spraw|wniosków|roszczeń)"
    r"[^;]{0,360}\bstosuje\s+się\b[^;]{0,160}",
    re.IGNORECASE,
    classifier_id="pl.temporal_effect.savings",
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


def _parse_date(value: str) -> str:
    normalized = " ".join(value.split()).strip().rstrip(".")
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", normalized):
        return date.fromisoformat(normalized).isoformat()
    parts = normalized.removesuffix(" r").split()
    if len(parts) != 3:
        raise ValueError(f"POLAND.TEMPORAL_EFFECT.DATE_SHAPE: {value!r}")
    day_text, month_text, year_text = parts
    month = _MONTHS.get(month_text.lower())
    if month is None:
        raise ValueError(f"POLAND.TEMPORAL_EFFECT.MONTH_UNKNOWN: {month_text!r}")
    try:
        return date(int(year_text), month, int(day_text)).isoformat()
    except ValueError as exc:
        raise ValueError(f"POLAND.TEMPORAL_EFFECT.DATE_INVALID: {value!r}") from exc


def _residual(
    text: str,
    source_span: Optional[PLSourceSpan],
    *,
    rule_id: str,
    reason: str,
) -> PLTemporalEffectResult:
    return PLTemporalEffectResult(
        effect=None,
        residual=PLTemporalEffectResidual(
            source_text=text,
            source_span=source_span,
            rule_id=rule_id,
            reason=f"{reason}; source={text[:400]!r}",
        ),
        disposition=PLTemporalEffectDisposition.RESIDUAL,
    )


def _scan_temporal_effect(clause: str) -> tuple[str, re.Match[str]] | None:
    """Run one bounded anchor scan, then validate one grammar production."""

    productions: tuple[
        tuple[str, re.Pattern[str] | PrefilteredPattern], ...
    ] = (
        ("retro", _RETRO_RE),
        ("expiry", _EXPIRY_RE),
        ("interval", _INTERVAL_RE),
        ("savings", _SAVINGS_RE),
    )
    for anchor in _TEMPORAL_PREFILTER_RE.finditer(clause):
        for name, production in productions:
            match = production.match(clause, anchor.start())
            if match is not None:
                return name, match
    return None


def parse_poland_temporal_effect(
    text: str,
    *,
    source_span: Optional[PLSourceSpan] = None,
    metadata_candidate_date: str = "",
) -> PLTemporalEffectResult:
    """Recognize one advanced temporal formula and preserve its source span."""

    if not isinstance(text, str) or not text.strip():
        raise ValueError("temporal-effect text must be non-empty")
    clause = text.strip()
    scanned = _scan_temporal_effect(clause)
    if scanned is None:
        return _residual(
            clause,
            source_span,
            rule_id="POLAND.TEMPORAL_EFFECT.UNPARSED",
            reason="no admitted retroactive, expiry, interval or savings production",
        )
    production, match = scanned
    matched_text = match.group(0)
    try:
        if production == "retro":
            effect = PLTemporalEffect(
                kind=PLTemporalEffectKind.RETROACTIVE_FORCE,
                source_text=matched_text,
                source_span=source_span,
                rule_id="POLAND.TEMPORAL_EFFECT.RETROACTIVE_FORCE",
                start_date=_parse_date(match.group("retro_date") or ""),
                metadata_candidate_date=metadata_candidate_date,
            )
        elif production == "expiry":
            expiry_value = match.group("expiry_date") or match.group("expiry_to") or ""
            expiry_boundary = (
                PLExpiryBoundary.ON_DATE
                if match.group("expiry_date")
                else PLExpiryBoundary.INCLUSIVE_END_DATE
            )
            effect = PLTemporalEffect(
                kind=PLTemporalEffectKind.EXPIRY,
                source_text=matched_text,
                source_span=source_span,
                rule_id="POLAND.TEMPORAL_EFFECT.EXPIRY",
                start_date=_parse_date(expiry_value),
                metadata_candidate_date=metadata_candidate_date,
                expiry_boundary=expiry_boundary,
            )
        elif production == "interval":
            effect = PLTemporalEffect(
                kind=PLTemporalEffectKind.TEMPORARY_INTERVAL,
                source_text=matched_text,
                source_span=source_span,
                rule_id="POLAND.TEMPORAL_EFFECT.TEMPORARY_INTERVAL",
                start_date=_parse_date(match.group("interval_start") or ""),
                end_date=_parse_date(match.group("interval_end") or ""),
                metadata_candidate_date=metadata_candidate_date,
            )
        else:
            effect = PLTemporalEffect(
                kind=PLTemporalEffectKind.SAVINGS_TRANSITION,
                source_text=matched_text,
                source_span=source_span,
                rule_id="POLAND.TEMPORAL_EFFECT.SAVINGS_TRANSITION",
                transition_formula=matched_text,
                metadata_candidate_date=metadata_candidate_date,
            )
    except (TypeError, ValueError) as exc:
        return _residual(
            clause,
            source_span,
            rule_id="POLAND.TEMPORAL_EFFECT.DATE_INVALID",
            reason=str(exc),
        )
    return PLTemporalEffectResult(
        effect=effect,
        residual=None,
        disposition=PLTemporalEffectDisposition.PROVED_SHAPE,
    )


__all__ = [
    "PLTemporalEffect",
    "PLTemporalEffectDisposition",
    "PLTemporalEffectKind",
    "PLExpiryBoundary",
    "PLTemporalEffectResidual",
    "PLTemporalEffectResult",
    "POLAND_TEMPORAL_EFFECT_SCHEMA",
    "parse_poland_temporal_effect",
]
