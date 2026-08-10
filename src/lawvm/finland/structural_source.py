"""Shared Finlex structural-source recognizers.

This module owns source-shape that Finlex publishes across expression
languages (for example ``II osa`` and ``II avdelningen`` cross-headings).
It deliberately returns only a structural label or a presentation-normalized
marker. It never creates a legal target, an operation, or replay authority.
Language-specific operative prose remains in the owning frontend parser.
"""

from __future__ import annotations

import re

import lxml.etree as etree

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.finland.helpers import _norm_num_token, canonical_structural_label


FINLEX_STRUCTURAL_SOURCE_RULE_ID = "fi.finlex.structural_source.part_marker.v1"

_PART_CROSS_HEADING_RE = compile_classifier_regex(
    r"^(?P<label>(?:[IVXLCDM]{1,12}|\d{1,4}[a-z]?))\s{1,8}"
    r"(?P<marker>osa|osasto|avdelning(?:en)?)\b\.?"
    # Keep the optional heading tail as one bounded capture.  Wrapping two
    # bounded repeats in an optional group trips the repository's nested
    # backtracking gate even though the source grammar is finite.
    r"(?P<tail>[^\n]{0,200})$",
    flags=re.IGNORECASE,
    classifier_id="fi.finlex.structural_source.part_cross_heading",
)


def _local_name(element: etree._Element) -> str:
    tag = element.tag
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _element_text(element: etree._Element) -> str:
    return " ".join("".join(str(fragment) for fragment in element.itertext()).split())


def _part_label(match: re.Match[str]) -> str:
    return canonical_structural_label("part", _norm_num_token(match.group("label")))


def finlex_part_label_from_cross_heading(element: etree._Element) -> str:
    """Return the canonical part label for a Finlex cross-heading marker.

    The marker vocabulary is intentionally Finlex-wide: Finnish ``osa`` /
    ``osasto`` and Swedish ``avdelning`` / ``avdelningen`` are source syntax
    for the same live structural part coordinate. A heading title after the
    marker is tolerated and remains outside the returned label.
    """

    if _local_name(element) != "crossHeading":
        return ""
    match = _PART_CROSS_HEADING_RE.match(_element_text(element))
    return "" if match is None else _part_label(match)


def normalize_finlex_part_cross_heading_text(text: str) -> str | None:
    """Normalize a marker-only cross-heading to the canonical Finlex form.

    A title-bearing cross-heading is not rewritten: source heading text must
    remain intact, even when its first words resemble a part marker.
    """

    if type(text) is not str:
        raise TypeError("Finlex cross-heading text must be str")
    normalized = " ".join(text.split())
    match = _PART_CROSS_HEADING_RE.fullmatch(normalized)
    if match is None or match.group("tail").strip():
        return None
    return f"{_part_label(match)} osa"


__all__ = [
    "FINLEX_STRUCTURAL_SOURCE_RULE_ID",
    "finlex_part_label_from_cross_heading",
    "normalize_finlex_part_cross_heading_text",
]
