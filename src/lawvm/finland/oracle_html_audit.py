"""Finland oracle HTML topology audit helpers.

Compare consolidated Finlex XML section inventory against live HTML section
labels for staleness and topology classification during oracle adjudication.
"""

import re
from dataclasses import dataclass, field

from lxml import etree

from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.finlex_html import html_section_labels
from lawvm.finland.section_keys import (
    display_section_key,
    extract_oracle_sections,
    leaf_section_label,
    norm_section_label,
    reconcile_unique_unscoped_aliases,
)

_AKN_NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
_AUDIT_HTML_FORCE_REFRESH: bool = False


@dataclass
class HtmlAuditResult:
    sid: str
    cons_sections: int
    cons_eids: list[str]
    html_sections: int
    html_labels: list[str]
    html_error: str = ""
    cons_error: str = ""
    missing_from_xml: list[str] = field(default_factory=list)
    extra_in_xml: list[str] = field(default_factory=list)
    noncommensurable_reason: str = ""


def _extract_sections_xml(data: bytes) -> list[str]:
    """Return list of eIds for all <section> elements in AKN XML bytes."""
    try:
        root = parse_corpus_xml(data)
    except etree.XMLSyntaxError:
        return []
    sections = root.findall(f".//{{{_AKN_NS}}}section")
    return [s.get("eId", "") for s in sections if s.get("eId")]


def _finlex_html_url(sid: str) -> str:
    """Construct the Finlex HTML FETCH URL for a statute.

    Deliberately the legacy laki/ajantasa form: it serves grep-able server-
    rendered HTML used by the audit fetch path, whereas the current lainsaadanto
    SPA pages are JS-rendered and not fetchable as static HTML. This is a fetch
    URL, not a human-clickable display link, so it is NOT migrated.
    """
    year, num = sid.split("/")
    base_num = num.split("-", 1)[0]
    return f"https://www.finlex.fi/fi/laki/ajantasa/{year}/{year}{int(base_num):04d}"


def _structured_html_section_labels(
    sid: str,
    *,
    force_refresh: bool = False,
) -> tuple[list[str], str]:
    """Fetch section labels from the structured Finlex HTML heading tree."""
    try:
        year, num = sid.split("/", 1)
    except ValueError:
        return [], f"bad statute id ({sid})"

    labels = html_section_labels(year, num, force_refresh=force_refresh)
    if labels is None:
        return [], f"fetch/parse failed ({_finlex_html_url(sid)})"
    cleaned: list[str] = []
    seen: set[str] = set()
    for label in labels:
        normalized = re.sub(r"\s+", " ", label).strip()
        if normalized and normalized not in seen:
            cleaned.append(normalized)
            seen.add(normalized)
    return cleaned, ""


def _html_section_key(label: str) -> str:
    s = re.sub(r"\s+", " ", label.strip())
    m = re.match(r"^(\d+)\s*([a-z]?)\s*§$", s, flags=re.I)
    if not m:
        return f"section:{norm_section_label(s.replace('§', ''))}"
    num = m.group(1)
    suffix = m.group(2).lower()
    return f"section:{num}{suffix}"


def _compare_html_vs_xml_sections(
    cons_data: bytes | None,
    html_labels: list[str],
) -> tuple[list[str], list[str], list[str], str]:
    """Return (cons_eids, missing_from_xml, extra_in_xml, noncommensurable_reason)."""
    cons_eids: list[str] = []
    if not cons_data:
        return cons_eids, list(html_labels), [], ""
    try:
        root = parse_corpus_xml(cons_data)
    except etree.XMLSyntaxError:
        return cons_eids, list(html_labels), [], ""

    oracle_sections = extract_oracle_sections(root)
    cons_eids = [
        el.get("eId", "")
        for el in oracle_sections.values()
        if isinstance(el, etree._Element) and el.get("eId")
    ]
    unscoped_counts: dict[str, int] = {}
    for key in oracle_sections:
        label = leaf_section_label(key)
        if label:
            unscoped_counts[label] = unscoped_counts.get(label, 0) + 1
    duplicated_unscoped = {
        label
        for label, count in unscoped_counts.items()
        if count > 1
    }
    html_sections = {_html_section_key(label): label for label in html_labels}
    overlapping_duplicates = sorted(
        f"section:{label}"
        for label in duplicated_unscoped
        if f"section:{label}" in html_sections
    )
    if overlapping_duplicates:
        detail = ",".join(overlapping_duplicates[:10])
        return cons_eids, [], [], f"duplicate_unscoped_oracle_labels:{detail}"
    html_sections, oracle_sections = reconcile_unique_unscoped_aliases(html_sections, oracle_sections)

    missing_from_xml = [
        html_sections[key]
        for key in html_sections
        if key not in oracle_sections
    ]
    extra_in_xml = [
        display_section_key(key, oracle_sections[key])
        for key in oracle_sections
        if key not in html_sections
    ]
    return cons_eids, missing_from_xml, extra_in_xml, ""


def audit_html_one(sid: str) -> HtmlAuditResult:
    """Compare consolidated XML section inventory against live HTML labels."""
    cons_eids: list[str] = []
    cons_n = 0
    cons_data: bytes | None = None
    cons_error = ""
    try:
        from lawvm.finland.corpus import get_corpus

        cs = get_corpus()
        cons_data = cs.read_oracle(sid)
        if cons_data is not None:
            cons_eids = _extract_sections_xml(cons_data)
            cons_n = len(cons_eids)
    except (NameError, TypeError, AttributeError):
        raise  # programming bugs — fail loud
    # lawvm-failloud: typed consolidated-source error field preserves the failure.
    except Exception as exc:
        cons_error = f"{type(exc).__name__}: {str(exc)[:360]}"

    html_labels: list[str] = []
    html_n = 0
    html_error = ""
    if _AUDIT_HTML_FORCE_REFRESH:
        html_labels, html_error = _structured_html_section_labels(
            sid,
            force_refresh=True,
        )
    else:
        html_labels, html_error = _structured_html_section_labels(sid)
    html_n = len(html_labels)

    _cons_eids_cmp, missing_from_xml, extra_in_xml, noncommensurable_reason = _compare_html_vs_xml_sections(
        cons_data,
        html_labels,
    )

    return HtmlAuditResult(
        sid=sid,
        cons_sections=cons_n,
        cons_eids=cons_eids,
        html_sections=html_n,
        html_labels=html_labels,
        html_error=html_error,
        cons_error=cons_error,
        missing_from_xml=missing_from_xml,
        extra_in_xml=extra_in_xml,
        noncommensurable_reason=noncommensurable_reason,
    )


# Backward-compatible alias for tooling shims and tests.
_audit_html_one = audit_html_one
