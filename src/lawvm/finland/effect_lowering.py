"""Finland-specific johto parsing and EffectIntent lowering.

This module owns the Finnish month/date heuristics and johtolause sentence
patterns that were previously embedded in ``lawvm.core.effect_lowering``.
Core now keeps only the generic ``EffectIntent`` -> ``TemporalEvent`` bridge.

API tier
--------
Finland-local parsing/lowering surface. Use this for johto/meta-clause
extraction and lowering; do not treat it as shared core authority.
"""
import datetime as dt
import re
from lawvm.core.regex_safety import compile_classifier_regex
from dataclasses import dataclass
from typing import Literal

from lawvm.contracts import WireValue
from lawvm.core.clause_ast import MetaClause
from lawvm.core.effect_intent import (
    Applicability,
    Commencement,
    EffectIntent,
    Expiry,
)
from lawvm.core.semantic_types import MetaClauseKind
from lawvm.finland.fi_dates import (
    FiDateForm,
    match_fi_date,
    parse_fi_day_month_year,
)
from lawvm.finland.johtolause.meta_parse import extract_meta_surface_clauses
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
    SurfaceMetaClause,
)
from lawvm.finland.references.sections import parse_body_provision_tail_spanned

UNSUPPORTED_META_CLAUSE_RULE_ID = "PARSE.META_CLAUSE_UNSUPPORTED"

UnsupportedMetaClauseReason = Literal[
    "delegation_clause_not_executable_effect",
    "unsupported_meta_clause_kind",
    "commencement_shape_no_effect_intent",
    "expiry_shape_no_effect_intent",
    "target_state_commencement_not_amendment_effect",
    "provision_scoped_expiry_not_law_wide",
]

COMMENCEMENT_SHAPE_NO_EFFECT_RULE_ID = "PARSE.COMMENCEMENT_SHAPE_NO_EFFECT"
PROVISION_SCOPED_EXPIRY_RULE_ID = "PARSE.PROVISION_SCOPED_EXPIRY_UNLOWERED"
TARGET_STATE_COMMENCEMENT_EXCLUDED_RULE_ID = (
    "PARSE.TARGET_STATE_COMMENCEMENT_EXCLUDED"
)

@dataclass(frozen=True)
class UnsupportedMetaClause:
    """Typed visibility record for parsed meta clauses with no executable carrier."""

    rule_id: str
    reason_code: UnsupportedMetaClauseReason
    clause_kind: str
    raw_text: str
    phase: str = "frontend_extraction"
    family: str = "unsupported_meta_clause"
    blocking: bool = False

    def as_detail(self) -> dict[str, WireValue]:
        return {
            "rule_id": self.rule_id,
            "reason_code": self.reason_code,
            "clause_kind": self.clause_kind,
            "raw_text": self.raw_text,
            "phase": self.phase,
            "family": self.family,
            "blocking": self.blocking,
        }


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _parse_fi_date(day: str, month_name: str, year: str) -> dt.date | None:
    return parse_fi_day_month_year(day, month_name, year)


def _extract_fi_date(text: str) -> dt.date | None:
    # Essive (commencement) form takes priority over allative (expiry) wherever
    # either occurs, mirroring the legacy two-pass search order; the shared
    # recognizer owns the date-token lexing for both.
    essive = match_fi_date(text, forms={FiDateForm.ESSIVE})
    if essive is not None:
        return essive.value
    allative = match_fi_date(text, forms={FiDateForm.ALLATIVE})
    if allative is not None:
        return allative.value
    return None


_CONTINGENT_PATTERNS = compile_classifier_regex(r"asetuksella\s+säädettävänä\s+ajankohtana"
    r"|valtioneuvoston\s+(?:asetuksella|päätöksellä)"
    r"|erikseen\s+säädettävän[aä]", re.IGNORECASE, classifier_id="fi.effect_lowering.contingent_patterns")


def _names_provision(raw: str) -> bool:
    """Whether the shared provision-reference parser finds a provision in ``raw``.

    An ``Expiry`` carries no provision scope: it ends the whole amendment.  A
    validity clause that names a section, chapter, subsection or item (``Lain
    5 § on voimassa ...``, ``... 10 a §:n nojalla ..., jonka voimassaoloaikaa
    on jatkettu``) is therefore not lowered to one.
    """
    for index, char in enumerate(raw):
        if not char.isdigit() or (index and raw[index - 1].isalnum()):
            continue
        if parse_body_provision_tail_spanned(raw[index:]).targets:
            return True
    return False


def _commencement_expiry_tail(raw: str) -> re.Match[str] | None:
    # lawvm-regex: owning_parser expiry-tail recognizer inside a COMMENCEMENT-classified MetaClause; produces a typed Expiry, no silent drop
    return re.search(
        r"on\s+voimassa\s+.{0,60}?(\d{1,2})\s+päivään\s+([a-zäöå]+)\s+(\d{4})",
        raw,
        flags=re.IGNORECASE | re.DOTALL,
    )


def _is_provision_scoped_expiry(clause: MetaClause) -> bool:
    """Whether ``clause`` states a validity end that names a provision."""
    if clause.kind == MetaClauseKind.EXPIRY:
        return _names_provision(clause.raw_text)
    if clause.kind == MetaClauseKind.COMMENCEMENT:
        return (
            _commencement_expiry_tail(clause.raw_text) is not None
            and _names_provision(clause.raw_text)
        )
    return False


def _lower_voimaantulo(raw: str) -> EffectIntent | None:
    expiry_match = _commencement_expiry_tail(raw)
    if expiry_match:
        expiry_date = _parse_fi_date(
            expiry_match.group(1),
            expiry_match.group(2),
            expiry_match.group(3),
        )
        return Expiry(expiry_date=expiry_date, raw_text=raw)

    # lawvm-regex: owning_parser commencement-vs-other discriminator over the already-classified MetaClause text
    is_commencement = bool(re.search(r"tulee\s+voimaan", raw, re.IGNORECASE))
    if not is_commencement:
        eff_date = _extract_fi_date(raw)
        if eff_date is not None:
            return Commencement(effective_date=eff_date, raw_text=raw)
        return None

    is_contingent = bool(_CONTINGENT_PATTERNS.search(raw))
    if is_contingent:
        return Commencement(is_contingent=True, raw_text=raw)

    eff_date = _extract_fi_date(raw)
    return Commencement(effective_date=eff_date, raw_text=raw)


def lower_meta_clause(clause: MetaClause) -> EffectIntent | None:
    if _is_provision_scoped_expiry(clause):
        return None
    raw = clause.raw_text
    if clause.kind == MetaClauseKind.COMMENCEMENT:
        return _lower_voimaantulo(raw)
    if clause.kind == MetaClauseKind.EXPIRY:
        eff_date = _extract_fi_date(raw)
        if eff_date is not None:
            return Expiry(expiry_date=eff_date, raw_text=raw)
        return Expiry(raw_text=raw)
    if clause.kind == MetaClauseKind.TRANSITION:
        return Applicability(raw_text=raw)
    return None


def _unsupported_meta_clause_record(clause: MetaClause) -> UnsupportedMetaClause:
    """Build a typed residual for a meta clause that lowered to no effect intent.

    A clause whose kind was *recognized* (COMMENCEMENT / EXPIRY) but produced no
    executable EffectIntent is a representation-regression risk: it would
    otherwise vanish silently. It is recorded with a distinct reason code and the
    commencement-shape rule id so the unrecognized-but-recognized-shape case is
    triageable without re-running extraction.
    """
    rule_id = UNSUPPORTED_META_CLAUSE_RULE_ID
    if clause.kind == MetaClauseKind.DELEGATION:
        reason_code: UnsupportedMetaClauseReason = (
            "delegation_clause_not_executable_effect"
        )
    elif clause.kind in (
        MetaClauseKind.COMMENCEMENT,
        MetaClauseKind.EXPIRY,
    ) and _is_provision_scoped_expiry(clause):
        reason_code = "provision_scoped_expiry_not_law_wide"
        rule_id = PROVISION_SCOPED_EXPIRY_RULE_ID
    elif clause.kind == MetaClauseKind.COMMENCEMENT:
        reason_code = "commencement_shape_no_effect_intent"
        rule_id = COMMENCEMENT_SHAPE_NO_EFFECT_RULE_ID
    elif clause.kind == MetaClauseKind.EXPIRY:
        reason_code = "expiry_shape_no_effect_intent"
        rule_id = COMMENCEMENT_SHAPE_NO_EFFECT_RULE_ID
    else:
        reason_code = "unsupported_meta_clause_kind"
    return UnsupportedMetaClause(
        rule_id=rule_id,
        reason_code=reason_code,
        clause_kind=clause.kind.value,
        raw_text=clause.raw_text,
    )


def extract_meta_clauses(johto: str) -> list[MetaClause]:
    """Compatibility projection of the canonical surface meta parser.

    This function intentionally owns no recognizer.  ClauseAST consumers keep
    their historical carrier while classification remains single-source in
    :func:`extract_meta_surface_clauses`.
    """

    return [
        MetaClause(kind=clause.kind, raw_text=clause.text)
        for clause in extract_meta_surface_clauses(johto)
    ]


def _lower_surface_meta_clause(clause: SurfaceMetaClause) -> EffectIntent | None:
    """Lower one surface clause without reaching behind typed analysis."""

    if clause.kind is MetaClauseKind.COMMENCEMENT:
        legacy_compatibility = (
            clause.witness is None
            and clause.scope is MetaClauseScope.UNRESOLVED
            and clause.temporal_shape is MetaClauseTemporalShape.UNRESOLVED
            and not clause.effective_date
        )
        if legacy_compatibility:
            return lower_meta_clause(
                MetaClause(kind=clause.kind, raw_text=clause.text)
            )
        if (
            clause.scope is MetaClauseScope.LAW_WIDE
            and clause.temporal_shape
            is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        ):
            return Commencement(
                effective_date=dt.date.fromisoformat(clause.effective_date),
                raw_text=clause.text,
            )
        if (
            clause.scope is MetaClauseScope.LAW_WIDE
            and clause.temporal_shape
            is MetaClauseTemporalShape.NON_FIXED_LAW_WIDE
        ):
            return Commencement(
                is_contingent=bool(_CONTINGENT_PATTERNS.search(clause.text)),
                raw_text=clause.text,
            )
        return None
    return lower_meta_clause(
        MetaClause(kind=clause.kind, raw_text=clause.text)
    )


def lower_johto_effects(
    johto: str,
    *,
    unsupported_out: list[UnsupportedMetaClause],
) -> list[EffectIntent]:
    """Lower johto meta clauses to effect intents.

    Every recognized meta clause that lowers to no executable EffectIntent is
    appended to ``unsupported_out`` as a typed residual — the sink is mandatory
    so an unrecognized commencement/expiry shape can never drop silently.
    """
    intents: list[EffectIntent] = []
    for clause in extract_meta_surface_clauses(johto):
        if (
            clause.kind is MetaClauseKind.COMMENCEMENT
            and clause.scope
            in {
                MetaClauseScope.TARGET_PROVISION,
                MetaClauseScope.TARGET_INSTRUMENT,
            }
        ):
            unsupported_out.append(
                UnsupportedMetaClause(
                    rule_id=TARGET_STATE_COMMENCEMENT_EXCLUDED_RULE_ID,
                    reason_code=(
                        "target_state_commencement_not_amendment_effect"
                    ),
                    clause_kind=clause.kind.value,
                    raw_text=clause.text,
                )
            )
            continue
        intent = _lower_surface_meta_clause(clause)
        if intent is not None:
            intents.append(intent)
        else:
            unsupported_out.append(
                _unsupported_meta_clause_record(
                    MetaClause(kind=clause.kind, raw_text=clause.text)
                )
            )
    return intents
