"""Finland language + work-reference adapters (QA3 §2.1 / §2.2).

The shared core carries the GENERIC ``LanguageTag`` (open value, any BCP-47/ISO
shaped language) and ``LegalWorkRef`` (unified work identity). This module is the
Finland frontend's closed vocabulary and the adapters between the Finlex archive
surface (``fin``/``swe`` codes, local ``YYYY/NNNN`` SIDs) and the core identity
carriers — jurisdiction-specific vocabularies belong HERE, not in core.
"""
from __future__ import annotations

from enum import StrEnum

from lawvm.core.expression_account import LanguageTag, LegalWorkRef


class FinlandExpressionLanguage(StrEnum):
    """Closed Finland convenience enum for the two authentic legal expressions.

    The shared core carrier is the open ``LanguageTag``; this is the frontend's
    closed convenience set (Constitution §79 authentic languages).
    """

    FI = "fi"
    SV = "sv"


#: Finlex archive code -> internal tag (adapter values, never core identity).
_FINLEX_CODE_TO_TAG = {
    "fin": FinlandExpressionLanguage.FI.value,
    "swe": FinlandExpressionLanguage.SV.value,
}
_TAG_TO_FINLEX_CODE = {v: k for k, v in _FINLEX_CODE_TO_TAG.items()}


def finlex_language_to_tag(code: str) -> LanguageTag:
    """Map a Finlex archive code (``fin``/``swe``) to the core language tag.

    Raises ``ValueError`` on an unmapped code — a language is never guessed.
    """
    value = _FINLEX_CODE_TO_TAG.get(code)
    if value is None:
        raise ValueError(f"unmapped Finlex language code {code!r}")
    return LanguageTag(value=value)


def language_tag_to_finlex(tag: LanguageTag) -> str:
    return _TAG_TO_FINLEX_CODE[tag.value]


def finland_sid_to_work_ref(sid: str) -> LegalWorkRef:
    """Adapt a Finlex archive SID (``"2012/688"``, number/year) to the unified work ref.

    The engine archive SID is a LOCATOR/STORAGE key, not the work identity; the
    canonical work is ``fi:act:<number>/<year>``. QA3 §2.2: without this
    normalization, ``2012/688`` / ``688/2012`` / ``fi:act:688/2012`` can refer to
    the same work while failing string equality.
    """
    if "/" not in sid:
        raise ValueError(f"malformed Finland SID {sid!r}: expected <year>/<num>")
    year, num = sid.split("/", 1)
    if not (year.isdigit() and num.replace("-", "").isdigit()):
        raise ValueError(f"malformed Finland SID {sid!r}: year/num must be numeric")
    return LegalWorkRef(
        jurisdiction="fi",
        work_kind="act",
        local_id=f"{num}/{year}",
        canonical_id=f"fi:act:{num}/{year}",
    )
