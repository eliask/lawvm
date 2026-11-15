"""Commencement lookup for the provisions of an affecting act.

A UK effect feed marks a structural effect ``prospective`` when it has not been
commenced, but that flag is stale/incomplete: an effect whose affecting provision
has in fact been brought into force is still reported prospective with no
commencement record (e.g. ``ukpga/1996/46`` s.17, in force 2009-10-31, still flags
its amendments to ``ukpga/1968/20`` prospective). The deterministic, non-guessing
signal is the affecting act's own per-provision ``RestrictStartDate`` (the date a
provision's version starts being in force). This module reads that signal.

This is the primitive under the §6.8 prospective resolver: given an effect, find
the affecting provisions it cites, look up their start dates in the affecting act,
and report whether they are in force as of a point in time. The resolver
(apply-gating) is built on top of this.
"""
import hashlib
import re
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from lxml import etree as ET

from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.roman import arabic_to_roman, roman_to_arabic

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"

# Affecting-provision references inside an affecting_provisions string.
#
# A bare section cite stays at section level. ``s. 17(2)`` is subsection
# ``17/2`` and does not also cite section 17. ``s. 17(2)(b)`` is paragraph
# ``17/2/b`` and does not cite the subsection or the section. A plural list
# (``ss. 1, 2``) keeps every member. A range, a third parenthetical, or any
# other unparsed tail stays unresolved residue: it must not be dropped so the
# prefix can count as in force. Schedules are not flattened either: a schedule
# root, Part, and paragraph may carry different start dates, so a "Sch. N"
# reference does not inherit dates from "Sch. N para. M". A plural schedule
# list keeps every member. A schedule range stays unresolved residue. A
# paragraph list inside one schedule keeps every member at paragraph depth.
# A parenthetical tail is that member's depth: ``Sch. N para. 1(2)`` is
# ``N/1/2``, and ``(2)(a)`` or ``(2)(a)(i)`` stay on that path. The tail is
# not dropped, so it is not paragraph 1. A further tail this parser cannot
# name, a paragraph range, or a "paras." cite that does not name each member
# stays unresolved and does not fall back to the schedule root or to paragraph 1.
_SECTION_CITE_HEAD_RE = compile_classifier_regex(
    r"\b(?P<mark>ss|s)\.?(?=\s{0,8}\d)",
    re.I,
    classifier_id="uk_legislation.affecting_act_commencement.section_cite_head_re",
    enable_prefilter=True,
)
_SECTION_CITE_LABEL_RE = compile_classifier_regex(
    r"\s{0,8}(?P<label>\d{1,6}[A-Za-z]{0,4})",
    re.I,
    classifier_id="uk_legislation.affecting_act_commencement.section_cite_label_re",
    enable_prefilter=True,
)
_SECTION_CITE_PAREN_RE = compile_classifier_regex(
    r"\s{0,3}\(\s{0,3}(?P<inner>[^()\s]{1,12})\s{0,3}\)",
    classifier_id="uk_legislation.affecting_act_commencement.section_cite_paren_re",
    enable_prefilter=True,
)
_SECTION_CITE_COMMA_RE = compile_classifier_regex(r"\s{0,3},\s{0,3}", classifier_id="uk_legislation.affecting_act_commencement.section_cite_comma_re", enable_prefilter=True)
_SECTION_CITE_AND_RE = compile_classifier_regex(r"\s{0,3}(?:and|&)\s{0,3}", re.I, classifier_id="uk_legislation.affecting_act_commencement.section_cite_and_re", enable_prefilter=True)
_SECTION_RANGE_TAIL_RE = compile_classifier_regex(
    r"\s{0,3}(?:-|–|—|\bto\b)\s{0,3}\d{1,6}[A-Za-z]{0,4}",
    re.I,
    classifier_id="uk_legislation.affecting_act_commencement.section_range_tail_re",
    enable_prefilter=True,
)
_SECTION_TRAILING_PARA_RE = compile_classifier_regex(
    r"\s{0,3}\bpara(?:graph)?\.?\s{0,3}\d",
    re.I,
    classifier_id="uk_legislation.affecting_act_commencement.section_trailing_para_re",
    enable_prefilter=True,
)
_SCHEDULE_REF_RE = compile_classifier_regex(r"\bSch(?:s|ed|edule)?s?\.?\s*(\d+[A-Za-z]*)", re.I, classifier_id="uk_legislation.affecting_act_commencement.schedule_ref_re", enable_prefilter=True)
_SCHEDULE_PART_REF_RE = compile_classifier_regex(
    r"\b(?:Pt|Part)\.?\s*([IVXLCDM]+|\d+[A-Za-z]*)",
    re.I,
    classifier_id="uk_legislation.affecting_act_commencement.schedule_part_ref_re",
    enable_prefilter=True,
)
# Plural "paras." / "paragraphs" is the same family as "para." The head is
# only a citation when a paragraph label follows. The word alone is still a
# paragraph cite, so it must not be read as the schedule root.
_SCHEDULE_PARAGRAPH_WORD_RE = compile_classifier_regex(
    r"\bpara(?:graphs|graph|s)?(?:\.|\b)",
    re.I,
    classifier_id="uk_legislation.affecting_act_commencement.schedule_paragraph_word_re",
    enable_prefilter=True,
)
_SCHEDULE_PARAGRAPH_HEAD_RE = compile_classifier_regex(
    r"\bpara(?:graphs|graph|s)?(?:\.|\b)(?=\s{0,8}(?:[A-Za-z]?\d|p\d))",
    re.I,
    classifier_id="uk_legislation.affecting_act_commencement.schedule_paragraph_head_re",
    enable_prefilter=True,
)
_SCHEDULE_PARAGRAPH_LABEL_RE = compile_classifier_regex(
    r"\s{0,8}(?P<label>[A-Za-z]?\d+[A-Za-z]{0,8}|p\d+[A-Za-z]{0,8})",
    re.I,
    classifier_id="uk_legislation.affecting_act_commencement.schedule_paragraph_label_re",
    enable_prefilter=True,
)
_SCHEDULE_PARAGRAPH_RANGE_RE = re.compile(
    r"\s{0,3}(?:-|–|—|\bto\b)\s{0,3}"
    r"(?:para(?:graphs|graph|s)?(?:\.|\b)\s{0,3})?[A-Za-z]?\d",
    re.I,
)
_TOP_LEVEL_AFTER_SCHEDULE_RE = compile_classifier_regex(
    r"\b(?:s{1,2}|art(?:icle)?s?|reg(?:ulation)?s?)\.?\s*\d",
    re.I,
    classifier_id="uk_legislation.affecting_act_commencement.top_level_after_schedule_re",
    enable_prefilter=True,
)

# A consolidated UK XML document often carries the version start on the
# transparent wrapper around a provision rather than on the cited leaf itself
# (notably ``P1group`` around an unmodified section).  These are the only
# source-language containers whose RestrictStartDate is allowed to witness a
# descendant.  The deliberately closed set excludes the document root and
# metadata shells, whose dates describe publication/consolidation rather than
# the cited provision's version.
# ``Body`` is a document shell. A body-level consolidation date is not the
# cited leaf's commencement, so it is not an inheritable witness.
_INHERITABLE_START_DATE_TAGS = frozenset(
    {
        "Part",
        "Pblock",
        "P1group",
        "P2group",
        "P3group",
        "P4group",
        "P5group",
        "Schedule",
        "ScheduleBody",
    }
)
# A subsection date on a section wrapper (``P1group``, ``Part``, ``Pblock``,
# ``Schedule``) is the section's date. Only a nested group can witness the
# subsection when the leaf itself has no ``RestrictStartDate``.
_SUBSECTION_INHERITABLE_START_DATE_TAGS = frozenset(
    {
        "P2group",
        "P3group",
        "P4group",
        "P5group",
    }
)
# A paragraph does not inherit the subsection element's own date. That date
# commences the subsection. Only a group wrapped around the paragraph can
# witness the paragraph when the leaf itself has no ``RestrictStartDate``.
_PARAGRAPH_INHERITABLE_START_DATE_TAGS = frozenset(
    {
        "P3group",
        "P4group",
        "P5group",
    }
)
# ``Sch. N para. 1(2)`` is not commenced by paragraph 1 or by the schedule.
# A dated ``P1group`` or ``Schedule`` witnesses that parent. Only a group
# wrapped around the deeper cited member can witness it when the leaf itself
# has no ``RestrictStartDate``.
_SCHEDULE_NESTED_PARAGRAPH_INHERITABLE_BY_DEPTH = (
    frozenset({"P2group", "P3group", "P4group", "P5group"}),
    frozenset({"P3group", "P4group", "P5group"}),
    frozenset({"P4group", "P5group"}),
    frozenset({"P5group"}),
)


def _schedule_nested_inheritable_tags(label: str) -> frozenset[str]:
    """Groups that may witness a nested schedule citation.

    ``1/1/2`` may use a ``P2group`` wrapped around that member. It may not use
    the paragraph ``P1group`` or the schedule. Each further segment drops the
    parent group, so a point does not take the subparagraph group's date.
    """

    # The first segment is the schedule id. ``1/1`` is paragraph 1.
    # ``1/1/2`` is paragraph 1(2). Each further segment drops one parent group.
    extra = label.count("/") - 1
    if extra <= 0:
        return _INHERITABLE_START_DATE_TAGS
    index = min(extra, len(_SCHEDULE_NESTED_PARAGRAPH_INHERITABLE_BY_DEPTH)) - 1
    return _SCHEDULE_NESTED_PARAGRAPH_INHERITABLE_BY_DEPTH[index]


START_DATE_PROVENANCE_EXACT = "exact_restrict_start_date"
START_DATE_PROVENANCE_INHERITED = "inherited_container_restrict_start_date"

# These URI recognizers run once per XML element while building the typed
# start-date witness index.  Keep them at module scope: constructing a regex
# through ``re.search(pattern, value)`` on every element needlessly re-enters
# the stdlib regex cache.  The patterns only classify a bounded IdURI shape;
# the resulting ``(kind, label)`` remains source evidence and never authorizes
# a replay operation.  Prefiltering is disabled because these short, fixed URI
# probes are faster as direct compiled-pattern searches in this hot loop.
# ``(?![\w/])`` does not consume the next character. ``\b`` matches before
# ``/``, so ``/section/17/1`` used to classify as section 17. The section
# recognizer stays that shape. A two-component path is a subsection. A
# three-component path such as ``/section/17/2/b`` is the paragraph. A
# further component is neither, so a deeper cite cannot use the paragraph.
_SECTION_ID_RE = compile_classifier_regex(
    r"/section/(\w+)(?![\w/])",
    classifier_id="uk.affecting_act_commencement.section_id",
    enable_prefilter=False,
)
_SUBSECTION_ID_RE = compile_classifier_regex(
    r"/section/(\w+)/(\w+)(?![\w/])",
    classifier_id="uk.affecting_act_commencement.subsection_id",
    enable_prefilter=False,
)
_PARAGRAPH_ID_RE = compile_classifier_regex(
    r"/section/(\w{1,12})/(\w{1,12})/(\w{1,12})(?![\w/])",
    classifier_id="uk.affecting_act_commencement.paragraph_id",
    enable_prefilter=False,
)
_UNRESOLVED_SECTION_RANGE_RE = compile_classifier_regex(
    r"\bss?\.?\s*\d{1,6}[A-Za-z]{0,4}\s*(?:-|–|—|\bto\b)\s*\d",
    classifier_id="uk.affecting_act_commencement.unresolved_section_range",
    enable_prefilter=False,
)
# ``\b`` matches before ``/``, so ``/paragraph/1/2`` used to classify as
# paragraph 1. The path after ``paragraph`` is the cited depth. Each length
# is a separate alternative: a repeated group around another quantifier is
# rejected, and a longer path must not match as the parent paragraph.
_SCHEDULE_PARAGRAPH_SEGMENT = r"[^/]{1,24}"
_SCHEDULE_PARAGRAPH_ID_RE = compile_classifier_regex(
    "/schedules?/([^/]+)/paragraph/("
    + "/".join([_SCHEDULE_PARAGRAPH_SEGMENT] * 5)
    + "|"
    + "/".join([_SCHEDULE_PARAGRAPH_SEGMENT] * 4)
    + "|"
    + "/".join([_SCHEDULE_PARAGRAPH_SEGMENT] * 3)
    + "|"
    + "/".join([_SCHEDULE_PARAGRAPH_SEGMENT] * 2)
    + "|"
    + _SCHEDULE_PARAGRAPH_SEGMENT
    + r")(?![\w/])",
    classifier_id="uk.affecting_act_commencement.schedule_paragraph_id",
    enable_prefilter=False,
)
_SCHEDULE_PART_ID_RE = compile_classifier_regex(
    r"/schedules?/([^/]+)/part/([^/]+)\b",
    classifier_id="uk.affecting_act_commencement.schedule_part_id",
    enable_prefilter=False,
)
_SCHEDULE_ID_RE = compile_classifier_regex(
    r"/schedules?/([^/]+)$",
    classifier_id="uk.affecting_act_commencement.schedule_id",
    enable_prefilter=False,
)

@dataclass(frozen=True, slots=True)
class AffectingProvisionStartDateWitness:
    """One source-owned start date and how the XML exposed it.

    ``provenance`` is intentionally part of the typed carrier.  A date on the
    cited provision and a date inherited from its versioned wrapper are both
    useful evidence, but they are not interchangeable authorities; callers can
    keep the latter observation-only without re-parsing raw XML later.
    """

    kind: str
    label: str
    date: str
    provenance: str
    source_tag: str


def _normalize_schedule_part_label(label: str) -> str:
    """Normalize Part refs so source ``Pt. 3`` can match XML ``part/III``."""
    text = label.strip()
    if text.isdigit():
        value = int(text)
        if 1 <= value <= 3999:
            return arabic_to_roman(value).lower()
    roman_value = roman_to_arabic(text)
    if roman_value is not None:
        return arabic_to_roman(roman_value).lower()
    return text.lower()


def _normalize_schedule_paragraph_label(label: str) -> str:
    """Normalize XML ``paragraph/p13`` and source ``para. 13`` to one key."""
    text = label.strip().lower()
    if len(text) > 1 and text.startswith("p") and text[1].isdigit():
        return text[1:]
    return text


def _blank_or_single_part(fragment: str) -> bool:
    """True when text beside a paragraph cite is empty or one Part reference."""
    part = _SCHEDULE_PART_REF_RE.search(fragment)
    if part is None:
        return fragment.strip(" \t,.;:") == ""
    before = fragment[: part.start()]
    after = fragment[part.end() :]
    return before.strip(" \t,.;:") == "" and after.strip(" \t,.;:") == ""


def _following_provision_boundary(text: str, cursor: int) -> bool:
    """True when ``cursor`` opens a cite that is not another paragraph member."""
    return (
        _SCHEDULE_REF_RE.match(text, cursor) is not None
        or _SECTION_CITE_HEAD_RE.match(text, cursor) is not None
        or _TOP_LEVEL_AFTER_SCHEDULE_RE.match(text, cursor) is not None
        or _SCHEDULE_PART_REF_RE.match(text, cursor) is not None
    )


def _parse_schedule_paragraph_list(
    text: str, start: int, end: int
) -> tuple[tuple[str, ...], str | None] | None:
    """Parse paragraph members inside one schedule citation.

    ``None`` means the region names no paragraph. Labels keep every cited
    member, including a parenthetical tail on that member. An unresolved
    string is the whole unsupported cite: a range, a dropped tail, a
    parenthetical this parser cannot name, or a paragraph word with no label.
    That result is not the schedule root and not paragraph 1.
    """
    word = _SCHEDULE_PARAGRAPH_WORD_RE.search(text, start, end)
    if word is None:
        return None
    head = _SCHEDULE_PARAGRAPH_HEAD_RE.search(text, start, end)
    if head is None or not _blank_or_single_part(text[start : head.start()]):
        return (), text[word.start() : end].strip().lower()
    cursor = head.end()
    labels: list[str] = []
    while cursor <= end:
        repeated = _SCHEDULE_PARAGRAPH_HEAD_RE.match(text, cursor)
        if repeated is not None and repeated.end() <= end:
            cursor = repeated.end()
        label_match = _SCHEDULE_PARAGRAPH_LABEL_RE.match(text, cursor)
        if label_match is None or label_match.end() > end:
            return (), text[head.start() : end].strip().lower()
        cursor = label_match.end()
        parens, cursor, paren_failed = _consume_section_parens(text, cursor)
        if paren_failed or cursor > end:
            return (), text[head.start() : end].strip().lower()
        range_tail = _SCHEDULE_PARAGRAPH_RANGE_RE.match(text, cursor)
        if range_tail is not None and range_tail.end() <= end:
            return (), text[head.start() : range_tail.end()].strip().lower()
        cited = label_match.group("label")
        if parens:
            cited = "/".join((cited, *parens))
        labels.append(cited)
        separator_end = _section_list_separator_end(text, cursor)
        if separator_end is None or separator_end > end:
            break
        next_head = _SCHEDULE_PARAGRAPH_HEAD_RE.match(text, separator_end)
        next_label = _SCHEDULE_PARAGRAPH_LABEL_RE.match(text, separator_end)
        continues = (next_head is not None and next_head.end() <= end) or (
            next_label is not None and next_label.end() <= end
        )
        if continues:
            cursor = separator_end
            continue
        if separator_end >= end or _following_provision_boundary(text, separator_end):
            cursor = separator_end
            break
        return (), text[head.start() : end].strip().lower()
    if not labels or not _blank_or_single_part(text[cursor:end]):
        return (), text[head.start() : end].strip().lower()
    return tuple(labels), None


def _section_list_separator_end(text: str, cursor: int) -> int | None:
    """Return the cursor after a list separator, without consuming the next cite."""
    comma = _SECTION_CITE_COMMA_RE.match(text, cursor)
    if comma is not None:
        following_and = _SECTION_CITE_AND_RE.match(text, comma.end())
        return following_and.end() if following_and is not None else comma.end()
    following_and = _SECTION_CITE_AND_RE.match(text, cursor)
    if following_and is not None:
        return following_and.end()
    return None


def _consume_section_parens(text: str, cursor: int) -> tuple[tuple[str, ...], int, bool]:
    """Read parenthetical tails. The bool is true when a tail is not a label."""
    labels: list[str] = []
    while True:
        match = _SECTION_CITE_PAREN_RE.match(text, cursor)
        if match is None:
            remainder = text[cursor : cursor + 1]
            return tuple(labels), cursor, remainder == "("
        labels.append(match.group("inner").lower())
        cursor = match.end()
        if len(labels) > 4:
            return tuple(labels), cursor, True


def _parse_section_cites(
    text: str,
) -> tuple[set[str], set[str], set[str], set[str]]:
    """Return section, subsection, paragraph, and unresolved section residue.

    The deepest supported parenthetical is the cited address. A list keeps
    every member. Anything this parser cannot name stays in the unresolved set
    and is not reduced to a shorter address.
    """

    sections: set[str] = set()
    subsections: set[str] = set()
    paragraphs: set[str] = set()
    unresolved: set[str] = set()
    cursor = 0
    while True:
        head = _SECTION_CITE_HEAD_RE.search(text, cursor)
        if head is None:
            break
        cursor = head.end()
        while True:
            label_match = _SECTION_CITE_LABEL_RE.match(text, cursor)
            if label_match is None:
                unresolved.add(text[head.start() : head.end()].lower())
                break
            cursor = label_match.end()
            parens, cursor, paren_failed = _consume_section_parens(text, cursor)
            label = label_match.group("label").lower()
            range_tail = _SECTION_RANGE_TAIL_RE.match(text, cursor)
            if range_tail is not None:
                unresolved.add(text[label_match.start() : range_tail.end()].strip().lower())
                cursor = range_tail.end()
                break
            if paren_failed or len(parens) > 2:
                unresolved.add(
                    text[label_match.start() : cursor].strip().lower()
                )
                break
            if len(parens) == 2:
                paragraphs.add(f"{label}/{parens[0]}/{parens[1]}")
            elif len(parens) == 1:
                subsections.add(f"{label}/{parens[0]}")
            else:
                sections.add(label)
            trailing_para = _SECTION_TRAILING_PARA_RE.match(text, cursor)
            if trailing_para is not None:
                unresolved.add(text[label_match.start() : trailing_para.end()].strip().lower())
                cursor = trailing_para.end()
                break
            separator_end = _section_list_separator_end(text, cursor)
            if separator_end is None:
                break
            if _SECTION_CITE_HEAD_RE.match(text, separator_end) is not None:
                break
            if _SCHEDULE_REF_RE.match(text, separator_end) is not None:
                break
            if _SECTION_CITE_LABEL_RE.match(text, separator_end) is None:
                unresolved.add(text[cursor:].strip().lower())
                break
            cursor = separator_end
    return sections, subsections, paragraphs, unresolved


def parse_affecting_provision_refs(affecting_provisions: str) -> dict[str, set[str]]:
    """Return provision refs cited in an effect's affecting-provisions string."""
    text = str(affecting_provisions or "")
    sections, subsections, paragraphs, unresolved = _parse_section_cites(text)
    schedules: set[str] = set()
    schedule_parts: set[str] = set()
    schedule_paragraphs: set[str] = set()
    schedule_matches = tuple(_SCHEDULE_REF_RE.finditer(text))
    for index, match in enumerate(schedule_matches):
        schedule_labels = [match.group(1).lower()]
        cursor = match.end()
        next_start = (
            schedule_matches[index + 1].start()
            if index + 1 < len(schedule_matches)
            else len(text)
        )
        range_tail = _SECTION_RANGE_TAIL_RE.match(text, cursor)
        if range_tail is not None and range_tail.end() <= next_start:
            unresolved.add(text[match.start() : range_tail.end()].strip().lower())
            continue
        range_blocked = False
        while cursor < next_start:
            separator_end = _section_list_separator_end(text, cursor)
            if separator_end is None or separator_end > next_start:
                break
            if _SCHEDULE_REF_RE.match(text, separator_end) is not None:
                break
            if _SECTION_CITE_HEAD_RE.match(text, separator_end) is not None:
                break
            if _TOP_LEVEL_AFTER_SCHEDULE_RE.match(text, separator_end) is not None:
                break
            label_match = _SECTION_CITE_LABEL_RE.match(text, separator_end)
            if label_match is None or label_match.end() > next_start:
                break
            range_after = _SECTION_RANGE_TAIL_RE.match(text, label_match.end())
            if range_after is not None and range_after.end() <= next_start:
                unresolved.add(text[match.start() : range_after.end()].strip().lower())
                range_blocked = True
                break
            schedule_labels.append(label_match.group("label").lower())
            cursor = label_match.end()
        if range_blocked:
            continue
        region_end = next_start
        top_level_match = _TOP_LEVEL_AFTER_SCHEDULE_RE.search(text, cursor, next_start)
        if top_level_match is not None:
            region_end = top_level_match.start()
        paragraph_parsed = _parse_schedule_paragraph_list(text, cursor, region_end)
        if paragraph_parsed is not None:
            paragraph_labels, paragraph_unresolved = paragraph_parsed
            if paragraph_unresolved is not None or len(schedule_labels) != 1:
                residue = paragraph_unresolved or text[match.start() : region_end].strip().lower()
                unresolved.add(residue or text[match.start() : match.end()].strip().lower())
                continue
            for paragraph_label in paragraph_labels:
                schedule_paragraphs.add(
                    f"{schedule_labels[0]}/"
                    f"{_normalize_schedule_paragraph_label(paragraph_label)}"
                )
            continue
        trail = text[cursor:region_end]
        part_match = _SCHEDULE_PART_REF_RE.search(trail)
        if len(schedule_labels) > 1 and part_match is not None:
            unresolved.add(
                text[match.start() : cursor + part_match.end()].strip().lower()
            )
            continue
        if len(schedule_labels) == 1 and part_match is not None:
            schedule_parts.add(
                f"{schedule_labels[0]}/{_normalize_schedule_part_label(part_match.group(1))}"
            )
            continue
        schedules.update(schedule_labels)
    return {
        "section": sections,
        "subsection": subsections,
        "paragraph": paragraphs,
        "schedule": schedules,
        "schedule_part": schedule_parts,
        "schedule_paragraph": schedule_paragraphs,
        "unresolved": unresolved,
    }


def _provision_kind_for_id(id_uri: str) -> tuple[str, str] | None:
    """Map a provision IdURI tail to ``(kind, label)`` for supported provisions."""
    m = _PARAGRAPH_ID_RE.search(id_uri)
    if m:
        return (
            "paragraph",
            f"{m.group(1).lower()}/{m.group(2).lower()}/{m.group(3).lower()}",
        )
    m = _SUBSECTION_ID_RE.search(id_uri)
    if m:
        return "subsection", f"{m.group(1).lower()}/{m.group(2).lower()}"
    m = _SECTION_ID_RE.search(id_uri)
    if m:
        return "section", m.group(1).lower()
    m = _SCHEDULE_PARAGRAPH_ID_RE.search(id_uri)
    if m:
        return (
            "schedule_paragraph",
            f"{m.group(1).lower()}/{_normalize_schedule_paragraph_label(m.group(2))}",
        )
    m = _SCHEDULE_PART_ID_RE.search(id_uri)
    if m:
        return (
            "schedule_part",
            f"{m.group(1).lower()}/{_normalize_schedule_part_label(m.group(2))}",
        )
    m = _SCHEDULE_ID_RE.search(id_uri)
    if m:
        return "schedule", m.group(1).lower()
    return None


_START_DATE_WITNESS_INDEX_MAX = 64
_start_date_witness_index_by_sha256: OrderedDict[
    str, dict[tuple[str, str], AffectingProvisionStartDateWitness]
] = OrderedDict()


def clear_start_date_witness_index_cache() -> None:
    """Drop the process-global start-date witness index.

    The index is keyed by SHA-256, not by the XML bytes, so a hit does not
    retain the affecting-act document. ``evict_source_root_caches`` lives in
    ``source_context`` and is not this module's owner; the UK compile loop
    calls this clearer beside that eviction.
    """

    _start_date_witness_index_by_sha256.clear()


def _start_date_witness_index(
    xml_bytes: bytes,
) -> dict[tuple[str, str], AffectingProvisionStartDateWitness]:
    """Index cited provisions to the safest date witness in an affecting XML.

    Exact dates on a cited provision win.  When the leaf has no date, a nearest
    dated versioned container (usually ``P1group``) is admitted as a distinct
    inherited witness.  The distinction is preserved in the carrier so the
    temporal frontend can report it without granting a guessed replay date.
    Disagreeing dates for one key are withheld rather than reduced to the
    earliest. The cache stores that small witness dict under a content hash.
    """

    digest = hashlib.sha256(xml_bytes).hexdigest()
    cached = _start_date_witness_index_by_sha256.get(digest)
    if cached is not None:
        _start_date_witness_index_by_sha256.move_to_end(digest)
        return cached
    built = _build_start_date_witness_index(xml_bytes)
    _start_date_witness_index_by_sha256[digest] = built
    while len(_start_date_witness_index_by_sha256) > _START_DATE_WITNESS_INDEX_MAX:
        _start_date_witness_index_by_sha256.popitem(last=False)
    return built


def _build_start_date_witness_index(
    xml_bytes: bytes,
) -> dict[tuple[str, str], AffectingProvisionStartDateWitness]:
    candidates: dict[
        tuple[str, str], list[AffectingProvisionStartDateWitness]
    ] = {}
    try:
        root = parse_corpus_xml(xml_bytes)
    except ET.XMLSyntaxError:
        return {}

    for el in root.iter():
        id_uri = el.get("IdURI") or el.get("DocumentURI") or ""
        kind_label = _provision_kind_for_id(id_uri)
        if kind_label is None:
            continue
        kind, label = kind_label
        direct_date = " ".join(str(el.get("RestrictStartDate") or "").split())
        if direct_date:
            candidates.setdefault(kind_label, []).append(
                AffectingProvisionStartDateWitness(
                    kind=kind,
                    label=label,
                    date=direct_date,
                    provenance=START_DATE_PROVENANCE_EXACT,
                    source_tag=_local_tag(el),
                )
            )
            continue

        parent = el.getparent()
        while parent is not None:
            parent_tag = _local_tag(parent)
            parent_date = " ".join(
                str(parent.get("RestrictStartDate") or "").split()
            )
            if kind == "paragraph":
                allowed_tags = _PARAGRAPH_INHERITABLE_START_DATE_TAGS
            elif kind == "subsection":
                allowed_tags = _SUBSECTION_INHERITABLE_START_DATE_TAGS
            elif kind == "schedule_paragraph" and label.count("/") >= 2:
                allowed_tags = _schedule_nested_inheritable_tags(label)
            else:
                allowed_tags = _INHERITABLE_START_DATE_TAGS
            if parent_date and parent_tag in allowed_tags:
                candidates.setdefault(kind_label, []).append(
                    AffectingProvisionStartDateWitness(
                        kind=kind,
                        label=label,
                        date=parent_date,
                        provenance=START_DATE_PROVENANCE_INHERITED,
                        source_tag=parent_tag,
                    )
                )
                break
            parent = parent.getparent()

    index: dict[tuple[str, str], AffectingProvisionStartDateWitness] = {}
    for kind_label, witnesses in candidates.items():
        chosen = _choose_start_date_witness(witnesses)
        if chosen is not None:
            index[kind_label] = chosen
    return index


def _choose_start_date_witness(
    witnesses: list[AffectingProvisionStartDateWitness],
) -> AffectingProvisionStartDateWitness | None:
    """Pick one witness, or withhold when exact dates disagree.

    A unique exact date wins over a different inherited wrapper date. Several
    exact dates, or several inherited dates and no exact date, are not reduced
    to the earliest.
    """

    exact = [
        item for item in witnesses if item.provenance == START_DATE_PROVENANCE_EXACT
    ]
    inherited = [
        item
        for item in witnesses
        if item.provenance == START_DATE_PROVENANCE_INHERITED
    ]
    exact_dates = {item.date for item in exact}
    if len(exact_dates) > 1:
        return None
    if len(exact_dates) == 1:
        pool = exact
    else:
        inherited_dates = {item.date for item in inherited}
        if len(inherited_dates) != 1:
            return None
        pool = inherited
    return min(pool, key=lambda item: item.source_tag)


def _local_tag(element: ET._Element) -> str:
    tag = str(element.tag)
    return tag.rsplit("}", 1)[-1]


def affecting_provision_start_date_witnesses(
    affecting_provisions: str,
    affecting_act_xml: bytes | None,
) -> tuple[AffectingProvisionStartDateWitness, ...]:
    """Return typed exact/inherited start-date witnesses for cited provisions."""
    if not affecting_act_xml:
        return ()
    refs = parse_affecting_provision_refs(affecting_provisions)
    index = _start_date_witness_index(affecting_act_xml)
    witnesses: list[AffectingProvisionStartDateWitness] = []
    for kind, labels in refs.items():
        if kind == "unresolved":
            continue
        for label in sorted(labels):
            witness = index.get((kind, label))
            if witness is not None:
                witnesses.append(witness)
    return tuple(witnesses)


def affecting_provision_start_dates(
    affecting_provisions: str,
    affecting_act_xml: bytes | None,
) -> list[str]:
    """Return the resolved ``RestrictStartDate`` values for the cited provisions."""
    return [
        witness.date
        for witness in affecting_provision_start_date_witnesses(
            affecting_provisions, affecting_act_xml
        )
    ]


def affecting_provision_in_force(
    affecting_provisions: str,
    affecting_act_xml: bytes | None,
    *,
    as_of: str,
) -> bool | None:
    """Tri-state: are the cited affecting provisions in force as of ``as_of``?

    - ``True``  — every cited member has one start date, and each date is ≤ ``as_of``.
    - ``False`` — every cited member has one start date, and at least one is later.
    - ``None``  — a member, list, range, or depth has no applicable witness.

    A dated prefix is not commencement of the whole cite. ``s. 1, s. 2`` stays
    unknown when section 2 has no witness. ``ss. 17-19`` and a third
    parenthetical stay unknown. ``Schs. 1, 2`` needs a witness for each
    schedule. ``Schs. 1 to 3`` stays unknown. A paragraph uses its own
    witness, not the subsection date. ``Sch. N para. 1, 2`` needs each
    paragraph. The schedule root's earlier date does not commence that list,
    and ``Sch. N para. 1-2`` stays unknown. ``Sch. N para. 1(2)`` uses the
    witness for that depth. Paragraph 1's date and an earlier schedule date
    do not commence it, and a tail past the supported depth stays unknown.
    """
    # A range tail that this parser does not resolve (``ss. 17-19``) must not
    # become in force because the first cited section has a start date.
    if _UNRESOLVED_SECTION_RANGE_RE.search(str(affecting_provisions or "")):
        return None
    cited = parse_affecting_provision_refs(affecting_provisions)
    members = [
        (kind, label)
        for kind, labels in cited.items()
        for label in labels
    ]
    if not members:
        return None
    if any(kind == "unresolved" for kind, _label in members):
        return None
    index = (
        _start_date_witness_index(affecting_act_xml)
        if affecting_act_xml
        else {}
    )
    if any((kind, label) not in index for kind, label in members):
        return None
    return all(index[member].date <= as_of for member in members)


def get_affecting_act_xml(affecting_act_id: str, archive: Any) -> bytes | None:
    """Fetch the affecting act's current XML bytes from the archive, if present."""
    if not affecting_act_id:
        return None
    archive_get = getattr(archive, "get", None)
    if not callable(archive_get):
        return None
    return archive_get(f"https://www.legislation.gov.uk/{affecting_act_id}/data.xml")
