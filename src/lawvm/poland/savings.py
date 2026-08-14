"""Typed applicability evidence for Polish savings/transition clauses.

``temporal_effects`` owns recognition of the broad savings family.  This
module narrows that already-typed formula into a small applicability carrier
for the first common construction (proceedings/cases/applications/claims
started before entry into force).  The carrier is evidence only: procedural
applicability dimensions are not silently converted into a core replay event.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.poland.amendment_ast import PLSourceSpan
from lawvm.poland.temporal_effects import PLTemporalEffect, PLTemporalEffectKind
from lawvm.substrate.canonical_json import JsonValue


POLAND_SAVINGS_SCHEMA = "lawvm.poland.savings.v1"


class PLSavingsSubject(StrEnum):
    PROCEEDINGS = "proceedings"
    CASES = "cases"
    APPLICATIONS = "applications"
    CLAIMS = "claims"


class PLSavingsBoundary(StrEnum):
    BEFORE_ENTRY_INTO_FORCE = "before_entry_into_force"
    BEFORE_EXPLICIT_DATE = "before_explicit_date"


class PLSavingsDisposition(StrEnum):
    PRIOR_RULE = "prior_rule"
    CURRENT_RULE = "current_rule"


class PLSavingsApplicabilityDisposition(StrEnum):
    PROVED = "proved"
    RESIDUAL = "typed_residual"


@dataclass(frozen=True, slots=True)
class PLSavingsApplicability:
    """A typed savings condition, not an execution authorization."""

    source_text: str
    source_span: PLSourceSpan | None
    rule_id: str
    subject: PLSavingsSubject
    subject_qualifier: str
    boundary: PLSavingsBoundary
    boundary_text: str
    disposition: PLSavingsDisposition
    disposition_text: str
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for name, value in (
            ("source_text", self.source_text),
            ("rule_id", self.rule_id),
            ("subject_qualifier", self.subject_qualifier),
            ("boundary_text", self.boundary_text),
            ("disposition_text", self.disposition_text),
        ):
            if not value:
                raise ValueError(f"PLSavingsApplicability.{name} is required")
        if self.replay_authorized:
            raise ValueError("savings applicability cannot authorize replay")
        object.__setattr__(self, "source_text", self.source_text[:400])
        object.__setattr__(self, "subject_qualifier", self.subject_qualifier[:240])
        object.__setattr__(self, "boundary_text", self.boundary_text[:160])
        object.__setattr__(self, "disposition_text", self.disposition_text[:160])

    @property
    def canonical_key(self) -> str:
        """Stable evidence key; it is not a replay target or predicate."""

        return f"{self.subject.value}:{self.boundary.value}:{self.disposition.value}"

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.savings_applicability.v1",
            "source_text": self.source_text,
            "source_span": self.source_span.to_jsonable() if self.source_span is not None else None,
            "rule_id": self.rule_id,
            "subject": self.subject.value,
            "subject_qualifier": self.subject_qualifier,
            "boundary": self.boundary.value,
            "boundary_text": self.boundary_text,
            "disposition": self.disposition.value,
            "disposition_text": self.disposition_text,
            "canonical_key": self.canonical_key,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLSavingsApplicabilityResidual:
    source_text: str
    source_span: PLSourceSpan | None
    rule_id: str
    reason: str
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.source_text or not self.rule_id or not self.reason:
            raise ValueError("savings applicability residual fields are required")
        object.__setattr__(self, "source_text", self.source_text[:400])
        object.__setattr__(self, "reason", self.reason[:400])
        if self.replay_authorized:
            raise ValueError("savings applicability residuals cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.savings_applicability_residual.v1",
            "source_text": self.source_text,
            "source_span": self.source_span.to_jsonable() if self.source_span is not None else None,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLSavingsApplicabilityResult:
    disposition: PLSavingsApplicabilityDisposition
    applicability: PLSavingsApplicability | None = None
    residual: PLSavingsApplicabilityResidual | None = None

    def __post_init__(self) -> None:
        if (self.applicability is None) == (self.residual is None):
            raise ValueError("savings applicability result must carry exactly one outcome")
        expected = (
            PLSavingsApplicabilityDisposition.PROVED
            if self.applicability is not None
            else PLSavingsApplicabilityDisposition.RESIDUAL
        )
        if self.disposition is not expected:
            raise ValueError("savings applicability disposition does not match its carrier")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_SAVINGS_SCHEMA,
            "disposition": self.disposition.value,
            "applicability": (
                self.applicability.to_jsonable() if self.applicability is not None else None
            ),
            "residual": self.residual.to_jsonable() if self.residual is not None else None,
            "replay_authorized": False,
        }


_SAVINGS_APPLICABILITY_RE = compile_classifier_regex(
    r"(?P<preposition>do|w) "
    r"(?P<subject>postępowań|spraw|wniosków|roszczeń)\b"
    r"(?P<qualifier>[^;]{0,240})"
    r"przed dniem (?P<tail>[^;]{1,300})",
    re.IGNORECASE,
    classifier_id="pl.savings.applicability",
)

_SUBJECTS: dict[str, PLSavingsSubject] = {
    "postępowań": PLSavingsSubject.PROCEEDINGS,
    "postepowan": PLSavingsSubject.PROCEEDINGS,
    "spraw": PLSavingsSubject.CASES,
    "wniosków": PLSavingsSubject.APPLICATIONS,
    "wnioskow": PLSavingsSubject.APPLICATIONS,
    "roszczeń": PLSavingsSubject.CLAIMS,
    "roszczen": PLSavingsSubject.CLAIMS,
}


def _residual(
    source_text: str,
    source_span: PLSourceSpan | None,
    *,
    rule_id: str,
    reason: str,
) -> PLSavingsApplicabilityResult:
    return PLSavingsApplicabilityResult(
        disposition=PLSavingsApplicabilityDisposition.RESIDUAL,
        residual=PLSavingsApplicabilityResidual(
            source_text=source_text,
            source_span=source_span,
            rule_id=rule_id,
            reason=f"{reason}; source={source_text[:400]!r}",
        ),
    )


def parse_poland_savings_applicability(
    effect: PLTemporalEffect,
    *,
    source_span: PLSourceSpan | None = None,
) -> PLSavingsApplicabilityResult:
    """Parse one typed savings effect into a bounded applicability carrier.

    The function consumes ``effect.transition_formula`` rather than scanning
    a later raw source representation.  It therefore cannot invent a second
    meaning after the temporal-effect parser has assigned ownership.
    """

    if not isinstance(effect, PLTemporalEffect):
        raise TypeError("parse_poland_savings_applicability expects PLTemporalEffect")
    if effect.kind is not PLTemporalEffectKind.SAVINGS_TRANSITION:
        return _residual(
            effect.source_text,
            source_span or effect.source_span,
            rule_id="POLAND.SAVINGS.APPLICABILITY_KIND_REQUIRED",
            reason="typed temporal effect is not a savings/transition effect",
        )
    source_text = effect.transition_formula
    if not source_text:
        return _residual(
            effect.source_text,
            source_span or effect.source_span,
            rule_id="POLAND.SAVINGS.APPLICABILITY_FORMULA_MISSING",
            reason="savings effect carries no typed transition formula",
        )
    match = _SAVINGS_APPLICABILITY_RE.search(source_text)
    if match is None:
        return _residual(
            source_text,
            source_span or effect.source_span,
            rule_id="POLAND.SAVINGS.APPLICABILITY_UNPARSED",
            reason="formula is outside the admitted subject/boundary/disposition grammar",
        )
    subject_text = (match.group("subject") or "").casefold()
    subject = _SUBJECTS.get(subject_text)
    if subject is None:
        return _residual(
            source_text,
            source_span or effect.source_span,
            rule_id="POLAND.SAVINGS.SUBJECT_UNMAPPED",
            reason=f"no typed subject mapping for {subject_text!r}",
        )
    tail_text = " ".join((match.group("tail") or "").split())
    marker = "stosuje się"
    marker_position = tail_text.casefold().find(marker)
    if marker_position < 1:
        return _residual(
            source_text,
            source_span or effect.source_span,
            rule_id="POLAND.SAVINGS.APPLICABILITY_MARKER_MISSING",
            reason="typed savings tail has no exact 'stosuje się' marker",
        )
    boundary_text = tail_text[:marker_position].strip()
    disposition_text = tail_text[marker_position + len(marker) :].strip()
    if "wejścia w życie" in boundary_text.casefold():
        boundary = PLSavingsBoundary.BEFORE_ENTRY_INTO_FORCE
    elif any(character.isdigit() for character in boundary_text):
        boundary = PLSavingsBoundary.BEFORE_EXPLICIT_DATE
    else:
        return _residual(
            source_text,
            source_span or effect.source_span,
            rule_id="POLAND.SAVINGS.BOUNDARY_UNMAPPED",
            reason=f"no typed boundary mapping for {boundary_text!r}",
        )
    disposition_text = " ".join(disposition_text.split())
    disposition_lower = disposition_text.casefold()
    if disposition_lower.startswith("przepisy dotychczasowe"):
        disposition = PLSavingsDisposition.PRIOR_RULE
    elif disposition_lower.startswith("przepisy niniejszej ustawy") or disposition_lower.startswith(
        "przepisy tej ustawy"
    ):
        disposition = PLSavingsDisposition.CURRENT_RULE
    else:
        return _residual(
            source_text,
            source_span or effect.source_span,
            rule_id="POLAND.SAVINGS.DISPOSITION_UNMAPPED",
            reason=f"no typed disposition mapping for {disposition_text!r}",
        )
    qualifier = " ".join((match.group("qualifier") or "").split())
    return PLSavingsApplicabilityResult(
        disposition=PLSavingsApplicabilityDisposition.PROVED,
        applicability=PLSavingsApplicability(
            source_text=source_text,
            source_span=source_span or effect.source_span,
            rule_id="POLAND.SAVINGS.APPLICABILITY.PROVED",
            subject=subject,
            subject_qualifier=qualifier,
            boundary=boundary,
            boundary_text=boundary_text,
            disposition=disposition,
            disposition_text=disposition_text,
        ),
    )


__all__ = [
    "POLAND_SAVINGS_SCHEMA",
    "PLSavingsApplicability",
    "PLSavingsApplicabilityDisposition",
    "PLSavingsApplicabilityResidual",
    "PLSavingsApplicabilityResult",
    "PLSavingsBoundary",
    "PLSavingsDisposition",
    "PLSavingsSubject",
    "parse_poland_savings_applicability",
]
