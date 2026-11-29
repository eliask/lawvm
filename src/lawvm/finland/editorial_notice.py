"""Finlex editorial-notice language: one recognizer for repeal and validity notices.

Finlex consolidated (oracle) text carries editorial prose that is not law:

    84 § on kumottu L:lla 16.4.1987/411.
    1–2 momentit on kumottu A:lla 30.4.1998/298, joka tulee voimaan 1.5.1998.
    16 a § oli väliaikaisesti voimassa 1.1.2022–30.6.2022 L:lla 1221/2021.

This module owns that language for every consumer: oracle projection (through
the semantic dispatch seam), bench diagnosis, blame-source recovery, oracle-L1
span labels and the dangling-reference cause split.  A notice is a comparison
and evidence observation; it never authorizes a replay operation.

Whole-node classification for oracle projection keeps the citation grammar
owned by :mod:`lawvm.finland.oracle_comparison`, which also strips these
notices from comparison text.
"""

import re
from dataclasses import dataclass
from typing import Literal

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.finland.oracle_comparison import _EDITORIAL_RE, _TEMPORARY_RESIDUE_RE

NoticeKind = Literal["repeal", "temporary_validity"]
NoticeUnit = Literal["section", "chapter", "subsection", "item", "subitem"]

# Every repeat is possessive: a notice either reads or it does not, and the
# scanner never re-splits a run it has consumed.
_NUMBER = r"\d{1,4}+(?:\s?+[a-zäöå](?![a-zäöå]))?+"
_DASH = r"\s?+[–—-]\s?+"
_SPEC = (
    rf"{_NUMBER}(?>{_DASH}{_NUMBER}"
    rf"|(?:\s?+,\s?+{_NUMBER}){{0,12}}+(?:\s++ja\s++{_NUMBER})?+)"
)
_UNIT = r"§|luku|alakohdat|alakohta|kohdat|kohta|momentit|mome?ntti|mom\.?"
_DATE = r"\d{1,2}+\.\d{1,2}+\.\d{4}"
_AUTHORITY = r"[LAP]:ll[äa]|lailla|asetuksella|(?-i:[LAP])"
_CITATION = rf"{_DATE}\s?+/\s?+\d{{1,5}}+|\d{{1,5}}+/\d{{4}}"
_TEMPORARY_VERB = (
    rf"(?:oli|on\s++ollut)\s++(?:väliaikaisesti\s++)?+voimassa\s++{_DATE}{_DASH}{_DATE}"
)

# One scanner for the notice language.  The authority may stand without a
# citation ("Liite on kumottu A:lla."), and a title of up to twelve words may
# sit between the authority and the citation ("L:lla isyyslain
# voimaanpanosta 5.9.1975/701"); a title word holds no digit and no sentence end.
_NOTICE_RE = compile_classifier_regex(
    rf"(?:(?P<spec>{_SPEC})\s?+(?P<unit>{_UNIT})(?:\s++\([^()]{{1,60}}+\))?+\s++)?+"
    rf"(?:(?P<repeal>(?:on|ovat)\s++kumottu)|(?P<temporary>{_TEMPORARY_VERB}))"
    rf"(?:\s++{_DATE})?+"
    rf"(?:\s++(?P<authority>{_AUTHORITY})(?![^\W\d_])"
    rf"(?:\s++(?:[^\d.,;\s]++\s++){{0,12}}+(?P<citation>{_CITATION}))?+)?+",
    re.IGNORECASE,
    classifier_id="fi.editorial_notice.scanner",
)

_UNIT_BY_WORD: dict[str, NoticeUnit] = {
    "§": "section",
    "luku": "chapter",
    "momentti": "subsection",
    "momntti": "subsection",
    "momentit": "subsection",
    "mom": "subsection",
    "mom.": "subsection",
    "kohta": "item",
    "kohdat": "item",
    "alakohta": "subitem",
    "alakohdat": "subitem",
}


@dataclass(frozen=True, slots=True)
class FinlexEditorialNotice:
    """One Finlex editorial notice located in a text.

    ``spec`` is the unit coordinate as printed (``"84"``, ``"67–84"``,
    ``"1, 2 ja 3"``) and ``unit`` its unit class; ``spec`` is empty and
    ``unit`` is None when the notice names no unit ("Tämä pykälä on kumottu
    L:lla ...").  ``ordinals``
    expands a numeric spec without letter suffixes.  ``citation`` is the
    amending act as printed and ``amendment_id`` its canonical ``YYYY/N``
    form; both are empty when the notice cites no act.
    """

    kind: NoticeKind
    unit: NoticeUnit | None
    spec: str
    ordinals: tuple[int, ...]
    authority: str
    citation: str
    amendment_id: str
    start: int
    end: int


def _spec_ordinals(spec: str) -> tuple[int, ...]:
    """Expand a numeric unit spec; a lettered label names no ordinal."""
    is_range = any(dash in spec for dash in "–—-")
    parts = [
        part.strip()
        for part in spec.replace(" ja ", ",").replace("–", ",").replace("—", ",").replace("-", ",").split(",")
    ]
    if not parts or not all(part.isdecimal() for part in parts):
        return ()
    numbers = [int(part) for part in parts]
    if is_range:
        if len(numbers) != 2 or numbers[1] < numbers[0]:
            return ()
        return tuple(range(numbers[0], numbers[1] + 1))
    return tuple(sorted(numbers))


def canonical_amendment_id(citation: str) -> str:
    """Return ``YYYY/N`` for a Finlex citation (``D.M.YYYY/N`` or ``N/YYYY``)."""
    text = citation.replace(" ", "")
    head, sep, tail = text.rpartition("/")
    if not sep or not head or not tail.isdigit():
        return ""
    if "." in head:
        year = head.rsplit(".", 1)[-1]
        return f"{year}/{int(tail)}" if year.isdigit() and len(year) == 4 else ""
    if head.isdigit() and len(tail) == 4:
        return f"{tail}/{int(head)}"
    return ""


def scan_finlex_editorial_notices(text: str) -> tuple[FinlexEditorialNotice, ...]:
    """Return every editorial notice in ``text``, in order of appearance."""
    notices: list[FinlexEditorialNotice] = []
    for match in _NOTICE_RE.finditer(text):
        spec = " ".join((match.group("spec") or "").split())
        unit_word = (match.group("unit") or "").lower()
        citation = match.group("citation") or ""
        notices.append(
            FinlexEditorialNotice(
                kind="repeal" if match.group("repeal") else "temporary_validity",
                unit=_UNIT_BY_WORD[unit_word] if unit_word else None,
                spec=spec,
                ordinals=_spec_ordinals(spec),
                authority=match.group("authority") or "",
                citation=citation,
                amendment_id=canonical_amendment_id(citation) if citation else "",
                start=match.start(),
                end=match.end(),
            )
        )
    return tuple(notices)


def _leading_notice(text: str) -> FinlexEditorialNotice | None:
    stripped = text.strip()
    notices = scan_finlex_editorial_notices(stripped)
    if notices and notices[0].start == 0:
        return notices[0]
    return None


# Whole-node form for oracle projection: the node's entire text is one of the
# notices oracle comparison strips (the citation grammar stays with
# oracle_comparison so stripping and classification cannot drift apart).
_WHOLE_NODE_NOTICE_RE = re.compile(
    r"^\s*(?:" + _EDITORIAL_RE.pattern + r"|" + _TEMPORARY_RESIDUE_RE.pattern + r")\s*$",
    re.DOTALL | re.IGNORECASE,
)


# Finlex sometimes inserts the source-law title between "L:lla"/"A:lla" and
# the repeal citation ("1 momentti on kumottu L:lla isyyslain voimaanpanosta
# 5.9.1975/701."), which the stripped-notice grammar does not read verbatim.
# A node that says "on kumottu" and names an abbreviated authority is the same
# editorial family.
_REPEAL_VERB_RE = compile_classifier_regex(
    r"\bon\s+kumottu\b",
    re.IGNORECASE,
    classifier_id="fi.editorial_notice.repeal_verb",
)
_ABBREVIATED_AUTHORITY_RE = compile_classifier_regex(
    r"\b[LAP]:ll[äa]\b",
    re.IGNORECASE,
    classifier_id="fi.editorial_notice.abbreviated_authority",
)


def is_finlex_editorial_notice_text(text: str, kind: str = "") -> bool:
    """Return True when an oracle node's text is a Finlex editorial notice.

    ``kind`` is accepted for the projection seam signature; the Finnish
    notice language does not depend on it.
    """
    del kind
    stripped = text.strip()
    if not stripped:
        return False
    if _WHOLE_NODE_NOTICE_RE.match(stripped):
        return True
    return bool(_REPEAL_VERB_RE.search(stripped) and _ABBREVIATED_AUTHORITY_RE.search(stripped))


def finlex_editorial_notice_ordinals(text: str) -> list[int] | None:
    """Return the momentti/kohta ordinals a leading notice covers, if any.

    Finnish repeal does not shift ordinals ("1–2 momentit on kumottu" leaves
    the next surviving child at ordinal 3), so the projection uses these to
    address the oracle shell.  Section and chapter notices carry no child
    ordinal.
    """
    notice = _leading_notice(text)
    if notice is None or notice.unit not in {"subsection", "item", "subitem"} or not notice.ordinals:
        return None
    return list(notice.ordinals)


_CONTAINER_WORDS = frozenset({"osa", "luku"})


def leading_unit_repeal_notice(text: str) -> FinlexEditorialNotice | None:
    """Return the cited unit repeal notice that opens ``text``, if any.

    The notice may follow its container coordinate ("III osa, 67–84 § on
    kumottu L:lla 16.4.1987/411."; "1 a luku, 10 a § on kumottu ...").  A
    notice preceded by anything else — typically an authorial note naming
    another act ("PerusopetusL:n 628/1998 17 § on kumottu ...") — does not
    open the text.
    """
    for notice in scan_finlex_editorial_notices(text):
        if notice.kind != "repeal" or notice.unit is None or not notice.citation:
            continue
        prefix = text[: notice.start].strip()
        if not prefix:
            return notice
        words = prefix.lower().split()
        if len(prefix) <= 40 and prefix.endswith(",") and words[-1].rstrip(",") in _CONTAINER_WORDS:
            return notice
        return None
    return None


def opens_with_repeal_notice(text: str) -> bool:
    """Return True when ``text`` opens with a cited repeal notice.

    Up to 40 characters may precede the notice ("Tämä pykälä on kumottu
    L:lla ...").  Substantive prose that mentions a repeal mid-sentence, or
    without a citation, does not open with a notice.
    """
    for notice in scan_finlex_editorial_notices(text):
        if notice.kind == "repeal" and notice.citation:
            return len(text[: notice.start].strip()) <= 40
    return False


def contains_repeal_notice(text: str) -> bool:
    """Return True when ``text`` carries a repeal notice anywhere.

    The notice must cite the repealing act, name the repealed unit, or name
    an abbreviated authority ("Liite on kumottu A:lla."); a bare
    "on kumottu" or "on kumottu lailla" inside provision prose is not a notice.
    """
    return any(
        notice.kind == "repeal"
        and (notice.citation or notice.unit is not None or ":" in notice.authority)
        for notice in scan_finlex_editorial_notices(text)
    )


def editorial_notice_source_amendment_id(text: str) -> str:
    """Return the amending act a repeal (else temporary-validity) notice cites."""
    notices = scan_finlex_editorial_notices(text)
    for kind in ("repeal", "temporary_validity"):
        for notice in notices:
            if notice.kind == kind and notice.amendment_id:
                return notice.amendment_id
    return ""


# ---------------------------------------------------------------------------
# Self-registration with the oracle projection dispatch seam — runs at import.
# ---------------------------------------------------------------------------

from lawvm.semantic.projection import (  # noqa: E402 — registration after definitions
    register_oracle_editorial_ordinal_extractor,
    register_oracle_editorial_text_detector,
)

register_oracle_editorial_text_detector("fi", is_finlex_editorial_notice_text)
register_oracle_editorial_ordinal_extractor("fi", finlex_editorial_notice_ordinals)
