"""Shared Finlex structural-source recognizers.

This module owns source-shape that Finlex publishes across expression
languages (for example ``II osa`` and ``II avdelningen`` cross-headings).
It deliberately returns only a structural label or a presentation-normalized
marker. It never creates a legal target, an operation, or replay authority.
Language-specific operative prose remains in the owning frontend parser.
"""

from __future__ import annotations

from dataclasses import dataclass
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


@dataclass(frozen=True, slots=True)
class FinlexPartCrossHeading:
    """Typed source-shape witness for one Finlex part cross-heading.

    This carrier describes only the published structural marker. ``label`` is
    the canonical live part label; the source spelling is retained for an
    evidence-preserving scaffold. It is not a ``LegalAddress`` and cannot
    authorize a part operation by itself.
    """

    label: str
    source_label: str
    marker: str
    title: str
    source_text: str

    def __post_init__(self) -> None:
        for field_name in ("label", "source_label", "marker", "title", "source_text"):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
        if not self.label or not self.source_label or not self.marker:
            raise ValueError("FinlexPartCrossHeading requires marker and labels")
        if not self.source_text.strip():
            raise ValueError("FinlexPartCrossHeading requires source text")

    @property
    def marker_only(self) -> bool:
        """Whether the source marker carries no title-bearing tail."""

        return not self.title


def _local_name(element: etree._Element) -> str:
    tag = element.tag
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _element_text(element: etree._Element) -> str:
    return " ".join("".join(str(fragment) for fragment in element.itertext()).split())


def _part_label(match: re.Match[str]) -> str:
    return canonical_structural_label("part", _norm_num_token(match.group("label")))


def parse_finlex_part_cross_heading_text(text: str) -> FinlexPartCrossHeading | None:
    """Parse one bounded Finlex part-marker source shape.

    Finnish ``osa``/``osasto`` and Swedish ``avdelning``/``avdelningen`` are
    lexical variants of one Finlex structural marker. This function owns only
    that source grammar; operative prose and target/effect parsing remain in
    their language/frontend owners.
    """

    if type(text) is not str:
        raise TypeError("Finlex cross-heading text must be str")
    normalized = " ".join(text.split())
    match = _PART_CROSS_HEADING_RE.fullmatch(normalized)
    if match is None:
        return None
    return FinlexPartCrossHeading(
        label=_part_label(match),
        source_label=match.group("label"),
        marker=match.group("marker"),
        title=match.group("tail").strip(),
        source_text=normalized,
    )


def finlex_part_label_from_cross_heading(element: etree._Element) -> str:
    """Return the canonical part label for a Finlex cross-heading marker.

    The marker vocabulary is intentionally Finlex-wide: Finnish ``osa`` /
    ``osasto`` and Swedish ``avdelning`` / ``avdelningen`` are source syntax
    for the same live structural part coordinate. A heading title after the
    marker is tolerated and remains outside the returned label.
    """

    if _local_name(element) != "crossHeading":
        return ""
    parsed = parse_finlex_part_cross_heading_text(_element_text(element))
    return "" if parsed is None else parsed.label


def normalize_finlex_part_cross_heading_text(text: str) -> str | None:
    """Normalize a marker-only cross-heading to the canonical Finlex form.

    A title-bearing cross-heading is not rewritten: source heading text must
    remain intact, even when its first words resemble a part marker.
    """

    if type(text) is not str:
        raise TypeError("Finlex cross-heading text must be str")
    parsed = parse_finlex_part_cross_heading_text(text)
    if parsed is None or not parsed.marker_only:
        return None
    return f"{parsed.label} osa"


__all__ = [
    "FINLEX_STRUCTURAL_SOURCE_RULE_ID",
    "FinlexPartCrossHeading",
    "finlex_part_label_from_cross_heading",
    "normalize_finlex_part_cross_heading_text",
    "parse_finlex_part_cross_heading_text",
]
