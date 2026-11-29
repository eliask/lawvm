"""Read a quoted replacement for one paragraph of a retained EU regulation."""

from dataclasses import dataclass, replace
from urllib.parse import urlsplit

from lxml import etree as ET

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.target_parser import _parse_affected_target
from lawvm.uk_legislation.uk_grafter import _LEG_NS, _parse_section
from lawvm.uk_legislation.xml_helpers import _tag

RETAINED_ARTICLE_SCOPE_UNREAD_RULE = "uk_retained_article_substitution_scope_unread"
RETAINED_ARTICLE_APPLICATION_UNAVAILABLE_RULE = "uk_retained_article_substitution_application_unavailable"

_PART_TITLES = {
    "Amendment of retained direct EU legislation",
    "Amendment or revocation of retained direct EU legislation",
}
_METADATA_TAG = "{http://www.legislation.gov.uk/namespaces/metadata}Metadata"


@dataclass(frozen=True, slots=True, kw_only=True)
class RetainedArticleSubstitution:
    target: LegalAddress
    work: str
    operative_provision: str
    work_heading: str
    article_chapeau: str
    instruction: str
    payload: IRNode


@dataclass(frozen=True, slots=True, kw_only=True)
class RetainedArticleSubstitutionUnread:
    reason: str


def _plain_text(node: ET._Element) -> str:
    return " ".join((node.text or "").split()) if not len(node) else ""


def _printed_number(node: ET._Element) -> str:
    """A current manifestation can start a printed number with a reference."""
    if any(
        child.tag != f"{{{_LEG_NS}}}CommentaryRef" or not child.get("Ref")
        or child.text or len(child)
        for child in node
    ):
        return ""
    printed = (node.text or "") + "".join(child.tail or "" for child in node)
    return " ".join(printed.split())


def _local_frame(node: ET._Element, *tags: str) -> bool:
    return _element_frame(node, *(f"{{{_LEG_NS}}}{tag}" for tag in tags))


def _element_frame(node: ET._Element, *tags: str) -> bool:
    return (
        not (node.text or "").strip()
        and len(node) == len(tags)
        and all(
            child.tag == tag and not (child.tail or "").strip()
            for child, tag in zip(node, tags, strict=True)
        )
    )


def _numbered_rows(node: ET._Element, row: str, *, lead: str | None = None) -> bool:
    tags = (("Text",) if lead is not None else ()) + (row,) * (len(node) - (lead is not None))
    if not _local_frame(node, *tags) or not len(node):
        return False
    if lead is not None and _plain_text(node[0]) != lead:
        return False
    rows = tuple(node)[1:] if lead is not None else tuple(node)
    if not rows:
        return False
    labels = []
    for child in rows:
        if not len(child) or child[0].tag != f"{{{_LEG_NS}}}Pnumber":
            return False
        labels.append(_printed_number(child[0]))
    return all(labels) and len(set(labels)) == len(labels)


def _closed_title(title: str, effect: UKEffectRecord) -> bool:
    citation = f"Regulation (EU) {effect.affected_year}/{effect.affected_number}"
    if title == citation:
        return True
    prefix = f"Commission Delegated {citation}"
    if not title.startswith(prefix + " "):
        return False
    recorded = effect.affected_title.removesuffix(" (Text with EEA relevance)")
    if not recorded.startswith(prefix + " of "):
        return False
    # The witnessed long title is identical once the feed's promulgation date
    # is accounted for. No words from the governing source heading are ignored.
    date_and_description = recorded[len(prefix + " of "):].split(maxsplit=3)
    return (
        len(date_and_description) == 4
        and date_and_description[0].isdecimal()
        and date_and_description[1].isalpha()
        and date_and_description[2].isdecimal()
        and title == f"{prefix} {date_and_description[3]}"
    )


def _closed_quote_payload(quote: ET._Element, number: str) -> IRNode | None:
    if not _local_frame(quote, "Pnumber", "P1para") or _plain_text(quote[0]) != number:
        return None
    para = quote[1]
    if not len(para) or not _local_frame(para, "Text", *("P3",) * (len(para) - 1)):
        return None
    labels: list[str] = []
    texts = [para[0]]
    for row in tuple(para)[1:]:
        if not _local_frame(row, "Pnumber", "P3para") or not _local_frame(row[1], "Text"):
            return None
        label = _plain_text(row[0])
        if len(label) != 1 or label not in "abcdefghijklmnopqrstuvwxyz" or label in labels:
            return None
        labels.append(label)
        texts.append(row[1][0])
    for text in texts:
        if not (text.text or "").strip() or any(
            child.tag != f"{{{_LEG_NS}}}FootnoteRef" or child.text or len(child) or not child.get("Ref")
            for child in text
        ):
            return None
    payload = _parse_section(quote, "body", force_active=True, is_eur=True)
    if payload is None or payload.label != number or [child.label for child in payload.children] != labels:
        return None
    return replace(payload, kind=IRNodeKind.SUBSECTION)


def read_retained_article_substitution(
    effect: UKEffectRecord,
    source: ET._Element | None,
    source_root: ET._Element | None,
    authority_layer: str,
) -> RetainedArticleSubstitution | RetainedArticleSubstitutionUnread | None:
    """Prove one article paragraph, its exact operative instruction, and its quote."""
    if (
        source is None
        or effect.affected_class != "EuropeanUnionRegulation"
        or effect.effect_type.strip().casefold() != "substituted"
    ):
        return None
    article, separator, paragraph = effect.affected_provisions.removeprefix("Art. ").partition("(")
    if (
        not separator or not paragraph.endswith(")")
        or effect.affected_provisions != f"Art. {article}({paragraph[:-1]})"
        or not article.isdecimal() or not paragraph[:-1].isdecimal()
    ):
        return None
    paragraph = paragraph[:-1]
    quote_tag = f"{{{_LEG_NS}}}P1"
    if not any(
        next(block.iterdescendants(quote_tag), None) is not None
        for block in source.iter(f"{{{_LEG_NS}}}BlockAmendment")
    ):
        return None

    parents = tuple(source.iterancestors())
    if (
        len(parents) != 9
        or tuple(_tag(parent) for parent in parents) != (
            "P2para", "P2", "P1para", "P1", "P1group", "Part", "Body", "Secondary", "Legislation",
        )
        or source.getroottree().getroot() is not source_root
        or authority_layer not in {"AFFECTING_ACT_ENACTED_TEXT", "AFFECTING_ACT_TEXT"}
    ):
        return RetainedArticleSubstitutionUnread(reason="retained amendment governing frame is unread")
    article_para, article_carrier, regulation_para, regulation, group, part, body, secondary, root = parents
    instruction = f"for paragraph {paragraph} substitute—"
    chapeau = f"In Article {article}—"
    if (
        not _local_frame(source, "Pnumber", "P3para")
        or not _local_frame(source[1], "Text", "BlockAmendment", "AppendText")
        or _plain_text(source[1][0]) != instruction
        or _plain_text(source[1][2]) != "."
        or not _numbered_rows(article_para, "P3", lead=chapeau)
        or not _local_frame(article_carrier, "Pnumber", "P2para")
        or not _numbered_rows(regulation_para, "P2")
        or not _local_frame(regulation, "Pnumber", "P1para")
        or not _local_frame(group, "Title", "P1")
        or not _local_frame(part, "Number", "Title", *("P1group",) * (len(part) - 2))
        or _plain_text(part[1]) not in _PART_TITLES
        or not _local_frame(body, *("Part",) * (len(body) - 1), "SignedSection")
        or not (
            _local_frame(secondary, "SecondaryPrelims", "Body", "ExplanatoryNotes")
            or _local_frame(secondary, "SecondaryPrelims", "Body", "Schedules", "ExplanatoryNotes")
        )
        or not (
            _element_frame(root, _METADATA_TAG, f"{{{_LEG_NS}}}Secondary", f"{{{_LEG_NS}}}Footnotes")
            or _element_frame(
                root, _METADATA_TAG, f"{{{_LEG_NS}}}Secondary", f"{{{_LEG_NS}}}Footnotes", f"{{{_LEG_NS}}}Commentaries",
            )
        )
    ):
        return RetainedArticleSubstitutionUnread(reason="retained amendment chapeau or operative clause is not complete")
    labels = tuple(_printed_number(owner[0]) for owner in (regulation, article_carrier, source))
    work = f"eur/{effect.affected_year}/{effect.affected_number}"
    work_heading = _plain_text(group[0])
    if (
        not _closed_title(work_heading, effect)
        or urlsplit(effect.affected_uri).path != f"/id/{work}"
        or effect.affecting_provisions != f"reg. {labels[0]}({labels[1]})({labels[2]})"
        or not effect.affecting_act_id
        or source.get("id") != f"regulation-{'-'.join(labels)}"
        or urlsplit(root.get("DocumentURI") or "").path.removesuffix("/enacted") != f"/{effect.affecting_act_id}"
        or urlsplit(source.get("IdURI") or "").path != f"/id/{effect.affecting_act_id}/regulation/{'/'.join(labels)}"
    ):
        return RetainedArticleSubstitutionUnread(reason="retained amendment work or locator does not agree with its source")
    block = source[1][1]
    if not _local_frame(block, "P1") or block.get("Format") != "double":
        return RetainedArticleSubstitutionUnread(reason="retained amendment quote does not have one owned paragraph")
    payload = _closed_quote_payload(block[0], paragraph)
    if payload is None:
        return RetainedArticleSubstitutionUnread(reason="retained amendment payload is not a complete numbered paragraph")
    return RetainedArticleSubstitution(
        target=_parse_affected_target(effect.affected_provisions),
        work=work, operative_provision=source.get("id") or "", work_heading=work_heading,
        article_chapeau=chapeau, instruction=instruction, payload=payload,
    )
