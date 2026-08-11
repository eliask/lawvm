"""Swedish Finlex AKN editorial-repeal recognizers.

The Swedish expression in a Finnish Finlex record uses the same AKN tree as
the Finnish expression, but its editorial tombstones are written in Swedish,
for example::

    6-punkten har upphävts genom L 16.6.2004/516.
    9 § har upphävts genom F 9.6.2004/466.

These notices describe the publisher's presentation of an absent provision;
they are not replay operations.  The recognizers therefore register only the
Swedish text classifier with the semantic *oracle projection* dispatch seam.
Unlike Finland's italic paragraph convention, these Swedish paragraph slots
are retained as typed editorial placeholders so the comparison layer can
classify the oracle shell instead of turning it into a missing-unit event.  The
Finnish detector remains the owner of Finnish ``kumottu`` forms; this module
owns the Swedish wording and paragraph-slot convention without duplicating
Finnish replay code.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from lxml import etree

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.semantic.projection import (
    register_oracle_editorial_ordinal_extractor,
    register_oracle_editorial_text_detector,
)


_SV_CITATION_RE = compile_classifier_regex(
    r"(?:[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{4}/[0-9]+|[0-9]{4}:[0-9]+)",
    classifier_id="sweden.finlex_inline_repeal_text",
)


@dataclass(frozen=True, slots=True)
class _SwedishRepealNotice:
    """Parsed Swedish editorial notice; it carries no replay authority."""

    first: int
    last: int
    citation: str


def _plain_text(node: etree._Element) -> str:
    """Return bounded, whitespace-normalized text for one XML element."""

    raw = etree.tostring(node, method="text", encoding="unicode")
    return " ".join(raw.replace("\u00a0", " ").split())


def _paragraph_slot(eid: str) -> bool:
    """Return true for an AKN paragraph slot, including versioned slots."""

    slot = eid.rsplit("__", 1)[-1]
    if not slot.startswith("para_"):
        return False
    ordinal = slot[5:]
    if "v" in ordinal:
        ordinal, version = ordinal.split("v", 1)
        if len(version) != 8 or not version.isdigit():
            return False
    return bool(ordinal) and ordinal.isdigit()


def _parse_ordinal_token(token: str) -> tuple[int, int] | None:
    normalized = token.replace("–", "-").replace("—", "-")
    parts = normalized.split("-", 1)
    if not parts[0].isdigit():
        return None
    first = int(parts[0])
    if len(parts) == 1:
        return first, first
    if not parts[1].isdigit():
        return None
    last = int(parts[1])
    return (first, last) if last >= first else None


def _parse_swedish_repeal_notice(text: str) -> _SwedishRepealNotice | None:
    """Parse one whole Swedish repeal notice with a small token grammar."""

    normalized = " ".join(text.replace("\u00a0", " ").split())
    before_citation, separator, citation_tail = normalized.rpartition(" genom ")
    if not separator:
        return None
    citation_tokens = citation_tail.rstrip(" .").split()
    if not citation_tokens:
        return None
    citation = citation_tokens[-1]
    if _SV_CITATION_RE.fullmatch(citation) is None:
        return None
    if not before_citation.endswith(" har upphävts"):
        return None
    coordinate = before_citation[: -len(" har upphävts")]
    tokens = coordinate.split()
    if not tokens:
        return None

    # AKN uses both ``6-punkten`` and ``2 punkten``.  Normalize the former
    # into the same ordinal + label pair consumed by the token grammar.
    first_token = tokens.pop(0)
    embedded_label = ""
    for separator_char in ("-", "–", "—"):
        if separator_char in first_token:
            ordinal_token, embedded_label = first_token.split(separator_char, 1)
            first_token = ordinal_token
            break
    # Historical Finlex XML also writes a dotted nested point as
    # ``Punkten 3.3.2. har upphävts ...``.  The semantic slot owned by this
    # paragraph is the final printed ordinal (``2``); the enclosing coordinates
    # remain source text and are not converted into a replay address here.
    if first_token.rstrip(".").lower() in {"punkten", "punkt"} and tokens:
        dotted = tokens.pop(0).rstrip(".")
        dotted_parts = dotted.split(".")
        if dotted_parts and all(part.isdigit() for part in dotted_parts):
            first = last = int(dotted_parts[-1])
            embedded_label = "punkt"
        else:
            return None
    else:
        ordinal = _parse_ordinal_token(first_token)
        if ordinal is None:
            return None
        first, last = ordinal

    labels = {
        "punkt",
        "punkten",
        "punkterna",
        "mom",
        "moment",
        "momentet",
        "momenten",
        "§",
    }
    label = embedded_label.rstrip(".").lower()
    if not label:
        if not tokens:
            return None
        # Section labels may carry a single Swedish letter: ``9 a §``.
        if (
            len(tokens) >= 2
            and len(tokens[0]) == 1
            and tokens[0].isalpha()
            and tokens[1] == "§"
        ):
            tokens.pop(0)
        label = tokens.pop(0).rstrip(".").lower()
    if label not in labels:
        return None

    # Section notices sometimes repeat the coordinate in the rendered body:
    # ``9 § 9 § har upphävts ...``.  It is presentation duplication, not a
    # second target; accept it only in the exact ordinal + § shape.
    if tokens and (len(tokens) != 2 or tokens[0] != str(first) or tokens[1] != "§"):
        return None

    return _SwedishRepealNotice(first=first, last=last, citation=citation)


def extract_swedish_repeal_target_range(text: str) -> list[int]:
    """Extract the ordinal range carried by a Swedish editorial notice."""

    notice = _parse_swedish_repeal_notice(text)
    if notice is None:
        return []
    return list(range(notice.first, notice.last + 1))


def extract_swedish_editorial_ordinal_range(text: str) -> list[int] | None:
    """Return the printed ordinal range, or ``None`` for non-repeal text."""

    result = extract_swedish_repeal_target_range(text)
    return result or None


def extract_swedish_repeal_amendment_id(text: str) -> str | None:
    """Return the source citation from a recognized Swedish notice."""

    notice = _parse_swedish_repeal_notice(text)
    if notice is None:
        return None
    citation = notice.citation
    if "." in citation:
        day, month, year_and_number = citation.split(".", 2)
        year, number = year_and_number.split("/", 1)
        # The day/month are source witness only; the stable amendment identity
        # is represented in the same year/number form used by Finlex metadata.
        del day, month
        return f"{year}/{number}"
    return citation


def is_swedish_editorial_repeal_text(text: str, kind: str) -> bool:
    """Classify a whole structural node's Swedish repeal notice as editorial."""

    if kind not in {"section", "subsection", "item"}:
        return False
    return _parse_swedish_repeal_notice(text) is not None


def _detect_sv_inline_repeal_stub(node: Any) -> dict[str, Any] | None:
    """Return an observation for a Swedish editorial paragraph slot."""

    if not isinstance(node, etree._Element) or not isinstance(node.tag, str):
        return None
    tag = node.tag.split("}")[-1] if "}" in node.tag else node.tag
    if tag != "paragraph" or node.find("{*}num") is not None or node.find("num") is not None:
        return None
    eid = node.get("eId", "")
    if not _paragraph_slot(eid):
        return None
    text = _plain_text(node)
    if not is_swedish_editorial_repeal_text(text, "item"):
        return None
    return {
        "kind": "FINLEX_INLINE_REPEAL_STUB",
        "jurisdiction": "sv",
        "eId": eid,
        "target_range": extract_swedish_repeal_target_range(text),
        "amendment_id": extract_swedish_repeal_amendment_id(text),
        "surface_text": text[:400],
    }


register_oracle_editorial_text_detector("sv", is_swedish_editorial_repeal_text)
register_oracle_editorial_ordinal_extractor(
    "sv", extract_swedish_editorial_ordinal_range
)


__all__ = (
    "extract_swedish_repeal_amendment_id",
    "extract_swedish_repeal_target_range",
    "extract_swedish_editorial_ordinal_range",
    "is_swedish_editorial_repeal_text",
    "_detect_sv_inline_repeal_stub",
)
