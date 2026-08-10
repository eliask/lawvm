"""Finland language + work-reference adapters (QA3 §2.1 / §2.2).

The shared core carries the GENERIC ``LanguageTag`` (open value, any BCP-47/ISO
shaped language) and ``LegalWorkRef`` (unified work identity). This module is the
Finland frontend's closed vocabulary and the adapters between the Finlex archive
surface (``fin``/``swe`` codes, local ``YYYY/NNNN`` SIDs) and the core identity
carriers — jurisdiction-specific vocabularies belong HERE, not in core.
"""
from __future__ import annotations

from enum import StrEnum

from lawvm.core.expression_account import LanguageTag, LegalExpressionRef, LegalWorkRef


class FinlandExpressionLanguage(StrEnum):
    """Closed Finland convenience enum for the two authentic legal expressions.

    The shared core carrier is the open ``LanguageTag``; this is the frontend's
    closed convenience set (Constitution §79 authentic languages).
    """

    FI = "fi"
    SV = "sv"


#: Finlex archive code -> LawVM's canonical ISO-639-1 expression code.  This
#: is the one Finland source-boundary conversion table; callers must not grow
#: local ``fin``/``swe`` ↔ ``fi``/``sv`` dictionaries.
_FINLEX_CODE_TO_TAG = {
    "fin": FinlandExpressionLanguage.FI.value,
    "swe": FinlandExpressionLanguage.SV.value,
}
_TAG_TO_FINLEX_CODE = {v: k for k, v in _FINLEX_CODE_TO_TAG.items()}


def finlex_language_to_tag(code: str) -> LanguageTag:
    """Map a Finlex ISO-639-3 archive code to the canonical ISO-639-1 tag.

    Raises ``ValueError`` on an unmapped code — a language is never guessed.
    """
    value = _FINLEX_CODE_TO_TAG.get(code.strip().lower())
    if value is None:
        raise ValueError(f"unmapped Finlex language code {code!r}")
    return LanguageTag(value=value)


def language_tag_to_finlex(tag: LanguageTag) -> str:
    """Map a canonical LawVM language tag to its Finlex locator code."""

    value = _TAG_TO_FINLEX_CODE.get(tag.value.strip().lower())
    if value is None:
        raise ValueError(
            f"no Finlex archive code for language tag {tag.value!r} "
            "(Finland archive holds fin/swe only)"
        )
    return value


def canonical_finlex_language_code(value: str) -> str:
    """Return the canonical Finlex archive code for a language value.

    Finland callers may pass either the frontend's ISO-639-1 expression tag
    (``fi``/``sv``) or an already-adapted archive code (``fin``/``swe``).
    Keeping this conversion at the archive boundary prevents ``sv`` from being
    used as a storage glob that silently misses ``swe`` artifacts. Unknown
    values fail loudly rather than selecting another language.
    """

    if type(value) is not str:
        raise TypeError("Finlex language value must be text")
    normalized = value.strip().lower()
    if normalized in _FINLEX_CODE_TO_TAG:
        return normalized
    return language_tag_to_finlex(LanguageTag(value=normalized))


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


def work_ref_to_finland_sid(work: LegalWorkRef) -> str:
    """Adapt a unified work ref back to the Finlex archive SID (year/num).

    The archive SID is a locator/storage key, never the work identity; this is
    the reverse of :func:`finland_sid_to_work_ref` used by the expression-aware
    store read surface (D1). Only Finnish act works are addressable in the
    Finlex archive; anything else fails loudly rather than guessing a storage
    key from an unverified shape.
    """
    if work.jurisdiction != "fi":
        raise ValueError(
            f"work {work.canonical_id!r} is not a Finland work; "
            "Finlex archive SIDs are Finland-local locators"
        )
    if work.work_kind != "act":
        raise ValueError(
            f"work {work.canonical_id!r} is not a Finland act; "
            "Finlex statute-consolidated access is act-scoped"
        )
    num, _, year = work.local_id.rpartition("/")
    if not (year.isdigit() and num.replace("-", "").isdigit()):
        raise ValueError(f"unaddressable Finland work local id {work.local_id!r}")
    return f"{year}/{num}"


def expression_ref_to_finlex_locator_key(ref: LegalExpressionRef) -> tuple[str, str]:
    """Resolve an expression ref to its (archive sid, Finlex language code)."""
    return work_ref_to_finland_sid(ref.work), language_tag_to_finlex(ref.language)
