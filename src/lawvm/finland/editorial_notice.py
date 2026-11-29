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
    rf"(?:(?P<spec>{_SPEC})\s?+(?P<unit>{_UNIT})(?![a-zäöå])(?:\s++\([^()]{{1,60}}+\))?+\s++)?+"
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
    if not (_REPEAL_VERB_RE.search(stripped) and _ABBREVIATED_AUTHORITY_RE.search(stripped)):
        return False
    notice = leading_unit_repeal_notice(stripped)
    return notice is None or _MARKER_TAIL_RE.fullmatch(stripped[notice.end :]) is not None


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
_DEMONSTRATIVE_PREFIXES = frozenset({"tämä pykälä", "tämä laki", "tämä momentti", "tämä luku"})


def _opening_prefix_kind(prefix: str, text: str, notice: FinlexEditorialNotice) -> str | None:
    """Classify what precedes a notice that opens a provision's own text.

    ``""`` (nothing), ``"container"`` ("III osa, 67–84 § ..."),
    ``"demonstrative"`` ("Tämä pykälä on kumottu ..."), or ``"label"`` (the
    printed label repeated before the notice, "4 § 4 § on kumottu ...").
    Anything else — typically an authorial note naming another act
    ("PerusopetusL:n 628/1998 17 § on kumottu ...") — returns None: the
    notice does not open this provision's text.
    """
    if not prefix:
        return ""
    lowered = prefix.lower()
    if len(prefix) <= 40 and lowered.endswith(",") and lowered.split()[-1].rstrip(",") in _CONTAINER_WORDS:
        return "container"
    if lowered in _DEMONSTRATIVE_PREFIXES:
        return "demonstrative"
    if notice.unit is not None and text[notice.start : notice.start + len(prefix)] == prefix:
        return "label"
    return None


def _opening_notices(text: str) -> tuple[tuple[FinlexEditorialNotice, str], ...]:
    stripped = text.strip()
    opened: list[tuple[FinlexEditorialNotice, str]] = []
    for notice in scan_finlex_editorial_notices(stripped):
        prefix_kind = _opening_prefix_kind(stripped[: notice.start].strip(), stripped, notice)
        if prefix_kind is not None:
            opened.append((notice, prefix_kind))
        break
    return tuple(opened)


def leading_unit_repeal_notice(text: str) -> FinlexEditorialNotice | None:
    """Return the cited unit repeal notice that opens ``text``, if any."""
    for notice, _prefix_kind in _opening_notices(text):
        if notice.kind == "repeal" and notice.unit is not None and notice.citation:
            return notice
    return None


# What may follow a repeal marker in the same span: an optional "v. YYYY"
# citation suffix, the commencement clause (dated, or "asetuksella/lailla
# säädettävänä ajankohtana"), a "ks. ..." cross-reference, and the
# former-wording banner.  The "ks." reference ends at its first full stop, so
# a provision sentence after it is never part of the marker.
_MARKER_TAIL_RE = compile_classifier_regex(
    rf"\s*+(?:v\.\s++\d{{4}}\s*+)?+"
    rf"(?:,\s*+joka\s++(?:tulee|tuli)\s++voimaan\s++(?:{_DATE}"
    r"|(?:(?:valtioneuvoston\s++)?+asetuksella|lailla|A:lla)\s++säädettävänä\s++ajankohtana)"
    rf"|,\s*+joka\s++on\s++voimassa\s++{_DATE}\s++alkaen)?+"
    r"(?:,\s*+ks\.\s++[^.\n]{1,200}+)?+"
    r"[\s,.]*+(?:Aiempi\s++sanamuoto\s++kuuluu\s*+:?+\s*+)?+",
    re.IGNORECASE,
    classifier_id="fi.editorial_notice.marker_tail",
    enable_prefilter=False,
)


def complete_repeal_notice(text: str) -> FinlexEditorialNotice | None:
    """Return the cited repeal marker that accounts for the whole text.

    The notice opens the text (see ``_opening_prefix_kind``), names its unit
    or an abbreviated authority ("A:lla"), and is followed only by its
    commencement clause and the former-wording banner.  A provision sentence
    that cites a repealing act ("Jos lupa on kumottu asetuksella 5/1990
    säädetyin perustein, ...") is not a marker.
    """
    stripped = text.strip()
    for notice, _prefix_kind in _opening_notices(stripped):
        if notice.kind != "repeal" or not notice.citation:
            return None
        if notice.unit is None and ":" not in notice.authority:
            return None
        if _MARKER_TAIL_RE.fullmatch(stripped[notice.end :]):
            return notice
    return None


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


# A notice whose sentence subject names another act is an authorial note
# about that act: its number ("Lukiolain 629/1998 18 § ..."), its abbreviated
# name ("TieliikenneL:n 80 a §", "AjoneuvoA 233/1982", "VNa ..."), or a
# compound genitive ("Ulosottolain 6 luvun 25 §").  This act's own amendment
# annotations ("Lykkäyskorotus (14.12.2012/801) 1 momentti ...") are removed
# from the subject first.
_OWN_AMENDMENT_ANNOTATION_RE = compile_classifier_regex(
    r"\(\d{1,2}+\.\d{1,2}+\.\d{4}/\d{1,5}+\)",
    classifier_id="fi.editorial_notice.own_amendment_annotation",
)
_OTHER_ACT_SUBJECT_RE = compile_classifier_regex(
    r"\d{1,5}+/\d{2,4}+"
    r"|\b[^\W\d_]*[a-zäöå][LA](?::n)?\b"
    r"|\b(?:L|A|L:n|A:n|STMa|VNa|MMMa|NAs|EPNAs|NDir)\b"
    r"|\b[^\W\d_]+(?:lain|asetuksen)\b"
    r"|\b[^\W\d_]+\s++(?:lain|asetuksen)\b",
    classifier_id="fi.editorial_notice.other_act_subject",
)


def _sentence_subject(text: str, notice: FinlexEditorialNotice) -> str:
    before = text[: notice.start]
    cut = max(before.rfind(". "), before.rfind("; "), before.rfind(": "))
    subject = before[cut + 1 :] if cut >= 0 else before
    return _OWN_AMENDMENT_ANNOTATION_RE.sub("", subject)


# A subject that is only this provision's printed labels ("37 § 1 momentti
# on kumottu ...") or the act itself ("Tämä asetus on kumottu ...").
_OWN_LABEL_SUBJECT_RE = compile_classifier_regex(
    r"\s*+(?:\d{1,4}+(?:\s?+[a-zäöå](?![a-zäöå]))?+\s?+(?:§|luku|luvun)\s*+){0,3}+",
    re.IGNORECASE,
    classifier_id="fi.editorial_notice.own_label_subject",
    enable_prefilter=False,
)


def _is_own_notice(text: str, notice: FinlexEditorialNotice) -> bool:
    subject = _sentence_subject(text, notice)
    if _OTHER_ACT_SUBJECT_RE.search(subject):
        return False
    if notice.unit is not None:
        # The provision's labels may be followed by its heading ("10 §
        # Neuvottelukunta 10 § on kumottu ...", "56 § Neuvottelukunnat 1
        # momentti on kumottu ...").
        labels = _OWN_LABEL_SUBJECT_RE.match(subject)
        heading = subject[labels.end() :] if labels is not None else subject
        return (
            not heading.strip()
            or _opening_prefix_kind(subject.strip(), text, notice) == "container"
            or (
                labels is not None
                and labels.end() > 0
                and len(heading) <= 80
                and all(ch.isalpha() or ch in " -" for ch in heading)
            )
        )
    # Without a unit only an abbreviated authority marks an editorial notice
    # ("Liite on kumottu A:lla 27.1.2010/80."); "on kumottu asetuksella
    # 5/1990" inside a provision sentence is prose.
    return ":" in notice.authority and len(subject.strip()) <= 40


def own_notice_source_amendment_id(text: str) -> str:
    """Return the amending act cited by the provision's own editorial notice.

    The first repeal (else temporary-validity) notice with a citation that
    names its unit after nothing but this provision's labels ("37 § 1
    momentti on kumottu A:lla 3.7.2003/680."), or names an abbreviated
    authority after a short subject ("Liite on kumottu A:lla 27.1.2010/80.").
    Authorial notes about other acts ("Lukiolain 629/1998 18 § ...",
    "Toisen lain 3 § ...") and provision prose ("Jos lupa on kumottu
    asetuksella 5/1990 ...") return "".
    """
    stripped = text.strip()
    notices = scan_finlex_editorial_notices(stripped)
    for kind in ("repeal", "temporary_validity"):
        for notice in notices:
            if notice.kind == kind and notice.amendment_id and _is_own_notice(stripped, notice):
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
