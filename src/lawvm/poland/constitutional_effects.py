"""Typed Constitutional Tribunal effect candidates for a later timeline lane."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Iterable, Optional

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.poland.amendment_ast import PLSourceSpan
from lawvm.poland.amendment_ast import PLTargetRef
from lawvm.poland.sources import PolandActMetadata
from lawvm.substrate.canonical_json import JsonValue


POLAND_CONSTITUTIONAL_EFFECTS_SCHEMA = "lawvm.poland.constitutional_effects.v1"
_TK_RELATION_CATEGORIES = frozenset({"Orzeczenie TK", "Orzeczenia TK"})

_DATE_TEXT = (
    r"(?:[0-3]?[0-9]\s+(?:stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|"
    r"sierpnia|wrze[sś]nia|pa[zź]dziernika|listopada|grudnia)\s+[0-9]{4}\s*r?\.?|"
    r"[0-9]{4}-[0-9]{2}-[0-9]{2})"
)
_TK_EFFECT_PREFILTER_RE = compile_classifier_regex(
    r"(?:traci\s+moc|utraci\s+moc|po[ ]{1,8}upływie|odracza|w[ ]{1,8}zakresie)",
    re.IGNORECASE,
    classifier_id="pl.constitutional_effect.prefilter",
)
_TK_LOSS_DATE_RE = compile_classifier_regex(
    rf"(?:(?:traci|utraci)[ ]{{1,8}}moc[ ]{{1,8}}obowiązującą[ ]{{1,8}}"
    rf"(?:z[ ]{{1,8}}dniem|od[ ]{{1,8}}dnia)|"
    rf"(?:traci|utraci)[ ]{{1,8}}moc[ ]{{1,8}}"
    rf"(?:z[ ]{{1,8}}dniem|od[ ]{{1,8}}dnia))[ ]{{1,8}}(?P<date>{_DATE_TEXT})",
    re.IGNORECASE,
    classifier_id="pl.constitutional_effect.loss_date",
)
_TK_DELAY_RE = compile_classifier_regex(
    r"(?:po[ ]{1,8}upływie[ ]{1,8}(?P<months>[0-9]{1,3})[ ]{1,8}miesięcy|"
    r"odracza[ ]{1,8}utratę[ ]{1,8}mocy|"
    r"utratę[ ]{1,8}mocy[ ]{1,8}odracza[ ]{1,8}się)",
    re.IGNORECASE,
    classifier_id="pl.constitutional_effect.delayed_loss",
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


class PLConstitutionalEffectKind(StrEnum):
    LOSS_OF_FORCE = "loss_of_force"
    DELAYED_LOSS_OF_FORCE = "delayed_loss_of_force"
    SCOPE_LIMITED = "scope_limited"
    PENDING = "pending"


@dataclass(frozen=True, slots=True)
class PLConstitutionalEffect:
    judgment_id: str
    publication_id: str
    target_work_id: str
    target_scope: Optional[PLTargetRef]
    decision_kind: PLConstitutionalEffectKind
    loss_of_force_date: str
    delayed_effect: bool
    source_text: str
    source_span: Optional[PLSourceSpan]
    rule_id: str
    implementing_acts: tuple[str, ...] = ()
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.judgment_id.strip() or not self.publication_id.strip():
            raise ValueError("constitutional-effect identities must be non-empty")
        if not self.target_work_id.strip() or not self.source_text:
            raise ValueError("constitutional effect requires target work and source text")
        object.__setattr__(self, "implementing_acts", tuple(self.implementing_acts))
        if self.replay_authorized:
            raise ValueError("constitutional effect candidates are not replay permits")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.constitutional_effect.v1",
            "judgment_id": self.judgment_id,
            "publication_id": self.publication_id,
            "target_work_id": self.target_work_id,
            "target_scope": self.target_scope.to_jsonable() if self.target_scope is not None else None,
            "decision_kind": self.decision_kind.value,
            "loss_of_force_date": self.loss_of_force_date,
            "delayed_effect": self.delayed_effect,
            "source_text": self.source_text,
            "source_span": self.source_span.to_jsonable() if self.source_span is not None else None,
            "rule_id": self.rule_id,
            "implementing_acts": list(self.implementing_acts),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLConstitutionalEffectResidual:
    judgment_id: str
    source_text: str
    source_span: Optional[PLSourceSpan]
    rule_id: str
    reason: str

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.constitutional_relation_residual.v1",
            "judgment_id": self.judgment_id,
            "source_text": self.source_text[:400],
            "source_span": self.source_span.to_jsonable() if self.source_span is not None else None,
            "rule_id": self.rule_id,
            "reason": self.reason[:400],
            "replay_authorized": False,
        }


class PLConstitutionalEffectDisposition(StrEnum):
    PROVED = "proved"
    PENDING = "pending"
    RESIDUAL = "typed_residual"


@dataclass(frozen=True, slots=True)
class PLConstitutionalEffectResult:
    effect: Optional[PLConstitutionalEffect]
    residual: Optional[PLConstitutionalEffectResidual]
    disposition: PLConstitutionalEffectDisposition

    def __post_init__(self) -> None:
        if (self.effect is None) == (self.residual is None):
            raise ValueError("constitutional effect result must carry exactly one outcome")
        expected = (
            PLConstitutionalEffectDisposition.RESIDUAL
            if self.residual is not None
            else (
                PLConstitutionalEffectDisposition.PENDING
                if self.effect is not None
                and self.effect.decision_kind
                in {
                    PLConstitutionalEffectKind.DELAYED_LOSS_OF_FORCE,
                    PLConstitutionalEffectKind.PENDING,
                }
                else PLConstitutionalEffectDisposition.PROVED
            )
        )
        if self.disposition is not expected:
            raise ValueError("constitutional effect disposition does not match its carrier")


def _parse_date(value: str) -> str:
    normalized = " ".join(value.split()).strip().rstrip(".")
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", normalized):
        return date.fromisoformat(normalized).isoformat()
    parts = normalized.removesuffix(" r").split()
    if len(parts) != 3:
        raise ValueError(f"POLAND.CONSTITUTIONAL.DATE_SHAPE: {value!r}")
    day_text, month_text, year_text = parts
    month = _MONTHS.get(month_text.lower())
    if month is None:
        raise ValueError(f"POLAND.CONSTITUTIONAL.MONTH_UNKNOWN: {month_text!r}")
    try:
        return date(int(year_text), month, int(day_text)).isoformat()
    except ValueError as exc:
        raise ValueError(f"POLAND.CONSTITUTIONAL.DATE_INVALID: {value!r}") from exc


def parse_poland_constitutional_effect(
    *,
    judgment_id: str,
    publication_id: str,
    target_work_id: str,
    source_text: str,
    source_span: Optional[PLSourceSpan] = None,
    target_scope: Optional[PLTargetRef] = None,
    implementing_acts: Iterable[str] = (),
) -> PLConstitutionalEffectResult:
    """Parse a TK loss-of-force formula into evidence or a residual.

    A pending/delayed result intentionally carries no guessed date.  PPIoP/TK
    source bytes and a later timeline adjudication are required before any
    effect could be promoted.
    """

    if not judgment_id or not publication_id or not target_work_id:
        raise ValueError("constitutional effect identities are required")
    if not isinstance(source_text, str) or not source_text.strip():
        raise ValueError("constitutional effect source_text is required")
    text = source_text.strip()
    if _TK_EFFECT_PREFILTER_RE.search(text) is None:
        return PLConstitutionalEffectResult(
            effect=None,
            residual=PLConstitutionalEffectResidual(
                judgment_id=judgment_id,
                source_text=text,
                source_span=source_span,
                rule_id="POLAND.CONSTITUTIONAL.EFFECT_MARKER_MISSING",
                reason=f"source has no admitted TK loss-of-force marker; source={text[:400]!r}",
            ),
            disposition=PLConstitutionalEffectDisposition.RESIDUAL,
        )
    loss = _TK_LOSS_DATE_RE.search(text)
    delayed = _TK_DELAY_RE.search(text)
    try:
        if loss is not None:
            loss_date = _parse_date(loss.group("date") or "")
            kind = (
                PLConstitutionalEffectKind.SCOPE_LIMITED
                if target_scope is not None or "w zakresie" in text.lower()
                else PLConstitutionalEffectKind.LOSS_OF_FORCE
            )
            effect = PLConstitutionalEffect(
                judgment_id=judgment_id,
                publication_id=publication_id,
                target_work_id=target_work_id,
                target_scope=target_scope,
                decision_kind=kind,
                loss_of_force_date=loss_date,
                delayed_effect=False,
                source_text=text,
                source_span=source_span,
                rule_id="POLAND.CONSTITUTIONAL.LOSS_OF_FORCE_DATE",
                implementing_acts=tuple(implementing_acts),
            )
            return PLConstitutionalEffectResult(
                effect=effect,
                residual=None,
                disposition=PLConstitutionalEffectDisposition.PROVED,
            )
        if delayed is not None:
            effect = PLConstitutionalEffect(
                judgment_id=judgment_id,
                publication_id=publication_id,
                target_work_id=target_work_id,
                target_scope=target_scope,
                decision_kind=PLConstitutionalEffectKind.DELAYED_LOSS_OF_FORCE,
                loss_of_force_date="",
                delayed_effect=True,
                source_text=text,
                source_span=source_span,
                rule_id="POLAND.CONSTITUTIONAL.DELAYED_LOSS_PENDING",
                implementing_acts=tuple(implementing_acts),
            )
            return PLConstitutionalEffectResult(
                effect=effect,
                residual=None,
                disposition=PLConstitutionalEffectDisposition.PENDING,
            )
    except (TypeError, ValueError) as exc:
        return PLConstitutionalEffectResult(
            effect=None,
            residual=PLConstitutionalEffectResidual(
                judgment_id=judgment_id,
                source_text=text,
                source_span=source_span,
                rule_id="POLAND.CONSTITUTIONAL.DATE_INVALID",
                reason=str(exc),
            ),
            disposition=PLConstitutionalEffectDisposition.RESIDUAL,
        )
    return PLConstitutionalEffectResult(
        effect=None,
        residual=PLConstitutionalEffectResidual(
            judgment_id=judgment_id,
            source_text=text,
            source_span=source_span,
            rule_id="POLAND.CONSTITUTIONAL.EFFECT_UNRESOLVED",
            reason=f"loss-of-force marker could not be typed; source={text[:400]!r}",
        ),
        disposition=PLConstitutionalEffectDisposition.RESIDUAL,
    )


@dataclass(frozen=True, slots=True)
class PLConstitutionalRelationCandidate:
    """ELI ``Orzeczenie TK`` discovery row, not a timeline effect."""

    source_publication_id: str
    judgment_id: str
    relation_date: str
    article: str
    source_locator: str
    source_text: str
    rule_id: str = "POLAND.CONSTITUTIONAL.TK_RELATION_DISCOVERED"
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for name, value in (
            ("source_publication_id", self.source_publication_id),
            ("judgment_id", self.judgment_id),
            ("source_locator", self.source_locator),
            ("source_text", self.source_text),
            ("rule_id", self.rule_id),
        ):
            if not value:
                raise ValueError(f"PLConstitutionalRelationCandidate.{name} is required")
        if self.replay_authorized:
            raise ValueError("TK relation candidates cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.constitutional_relation_candidate.v1",
            "source_publication_id": self.source_publication_id,
            "judgment_id": self.judgment_id,
            "relation_date": self.relation_date,
            "article": self.article,
            "source_locator": self.source_locator,
            "source_text": self.source_text,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLConstitutionalRelationReport:
    candidates: tuple[PLConstitutionalRelationCandidate, ...]
    residuals: tuple[PLConstitutionalEffectResidual, ...]
    relation_count: int
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "candidates", tuple(self.candidates))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        if self.relation_count != len(self.candidates):
            raise ValueError("constitutional relation count must match candidates")
        if self.replay_authorized:
            raise ValueError("TK relation reports cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.constitutional_relation_report.v1",
            "candidates": [candidate.to_jsonable() for candidate in self.candidates],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "relation_count": self.relation_count,
            "replay_authorized": False,
        }


def discover_poland_constitutional_relations(
    metadata: Iterable[PolandActMetadata],
) -> PLConstitutionalRelationReport:
    """Retain ELI TK links as discovery evidence only."""

    candidates: list[PLConstitutionalRelationCandidate] = []
    for row in sorted(metadata, key=lambda value: value.act_id.canonical):
        for reference in row.references:
            if reference.category not in _TK_RELATION_CATEGORIES:
                continue
            candidates.append(
                PLConstitutionalRelationCandidate(
                    source_publication_id=row.act_id.canonical,
                    judgment_id=reference.target_id,
                    relation_date=reference.effective_date,
                    article=reference.article,
                    source_locator=row.locator.api_metadata,
                    source_text=row.title,
                )
            )
    return PLConstitutionalRelationReport(
        candidates=tuple(candidates),
        residuals=(),
        relation_count=len(candidates),
    )


__all__ = [
    "PLConstitutionalEffect",
    "PLConstitutionalEffectDisposition",
    "PLConstitutionalEffectKind",
    "PLConstitutionalEffectResidual",
    "PLConstitutionalEffectResult",
    "PLConstitutionalRelationCandidate",
    "PLConstitutionalRelationReport",
    "POLAND_CONSTITUTIONAL_EFFECTS_SCHEMA",
    "discover_poland_constitutional_relations",
    "parse_poland_constitutional_effect",
]
