"""Read a quoted replacement for one paragraph of a retained EU regulation."""

from dataclasses import dataclass, replace

from lxml import etree as ET

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.provision_extractor import _source_elements_by_id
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
    source_locator: str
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


def retained_article_paragraph(
    effect: UKEffectRecord, source: ET._Element | None,
) -> tuple[str, str] | None:
    """Identify a feed article paragraph with a quoted P1 to examine."""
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

    return article, paragraph


def _official_uri_matches(uri: str | None, path: str) -> bool:
    return uri in (f"http://www.legislation.gov.uk{path}", f"https://www.legislation.gov.uk{path}")


def _unique_enacted_regulation(body: ET._Element, regulation: ET._Element, label: str) -> bool:
    """Printed regulation numbers identify provisions across the instrument's operative body."""
    for candidate in body.iter(f"{{{_LEG_NS}}}P1"):
        if candidate is regulation or any(
            _tag(ancestor) in {"BlockAmendment", "InlineAmendment"} for ancestor in candidate.iterancestors()
        ):
            continue
        numbers = candidate.iterfind(f"{{{_LEG_NS}}}Pnumber")
        if any(" ".join("".join(map(str, number.itertext())).split()) == label for number in numbers):
            return False
    return True


def _has_only_enacted_attributes(source: ET._Element, parents: tuple[ET._Element, ...]) -> bool:
    """Admit only the non-operative markup on the two published quote layouts."""
    presentation = {
        "DocumentURI", "IdURI", "id", "NumberOfProvisions", "SchemaVersion",
        "{http://www.w3.org/2001/XMLSchema-instance}schemaLocation",
    }
    if any(set(node.attrib) - presentation for node in (source, *parents)):
        return False
    for node in source.iterdescendants():
        match _tag(node):
            case "Pnumber":
                allowed = {"PuncBefore", "PuncAfter"}
            case "FootnoteRef":
                allowed = {"Ref"}
            case "BlockAmendment":
                if any(node.get(key) != "unknown" for key in ("Context", "TargetClass", "TargetSubClass")):
                    return False
                allowed = {"Format", "Context", "TargetClass", "TargetSubClass"}
            case _:
                if node.attrib:
                    return False
                continue
        if set(node.attrib) - allowed:
            return False
    return True


def read_retained_article_substitution(
    effect: UKEffectRecord,
    source: ET._Element | None,
    source_root: ET._Element | None,
    authority_layer: str,
) -> RetainedArticleSubstitution | RetainedArticleSubstitutionUnread | None:
    """Prove one article paragraph, its exact operative instruction, and its quote."""
    pair = retained_article_paragraph(effect, source)
    if pair is None or source is None:
        return None
    article, paragraph = pair
    parents = tuple(source.iterancestors())
    if (
        len(parents) != 9
        or tuple(parent.tag for parent in parents) != tuple(f"{{{_LEG_NS}}}{tag}" for tag in (
            "P2para", "P2", "P1para", "P1", "P1group", "Part", "Body", "Secondary", "Legislation",
        ))
        or source.getroottree().getroot() is not source_root
        or authority_layer != "AFFECTING_ACT_ENACTED_TEXT"
        or not _has_only_enacted_attributes(source, parents)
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
        or any(set(node.attrib) - {"id"} for node in (part[0], part[1], group[0], article_para[0]))
        or any(
            set(number.attrib) - {"PuncBefore", "PuncAfter"}
            for number in (regulation[0], article_carrier[0])
        )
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
    act = effect.affecting_act_id if effect.affecting_class_is_recognized else ""
    if (
        not act or not _closed_title(work_heading, effect)
        or not _official_uri_matches(effect.affected_uri, f"/id/{work}")
        or not _official_uri_matches(effect.affecting_uri, f"/id/{act}")
        or effect.affecting_provisions != f"reg. {labels[0]}({labels[1]})({labels[2]})"
        or not _official_uri_matches(root.get("IdURI"), f"/id/{act}")
        or not _official_uri_matches(root.get("DocumentURI"), f"/{act}/enacted")
    ):
        return RetainedArticleSubstitutionUnread(reason="retained amendment work or locator does not agree with its source")
    if not _unique_enacted_regulation(body, regulation, labels[0]):
        return RetainedArticleSubstitutionUnread(reason="more than one enacted regulation has the printed number")
    buckets = _source_elements_by_id(root)
    official_locators: dict[str, ET._Element] = {}
    for depth, owner in enumerate((regulation, article_carrier, source), 1):
        expected_id = "regulation-" + "-".join(labels[:depth])
        path = f"{act}/regulation/" + "/".join(labels[:depth])
        if (
            owner.get("id") != expected_id or buckets.get(expected_id) != (owner,)
            or not _official_uri_matches(owner.get("IdURI"), f"/id/{path}")
            or not _official_uri_matches(owner.get("DocumentURI"), f"/{path}/enacted")
        ):
            return RetainedArticleSubstitutionUnread(reason="the enacted operative provision is ambiguous or its identifiers disagree")
        for prefix in ("http://www.legislation.gov.uk", "https://www.legislation.gov.uk"):
            official_locators[f"{prefix}/id/{path}"] = owner
            official_locators[f"{prefix}/{path}/enacted"] = owner
    for element in root.iter():
        for attribute in ("DocumentURI", "IdURI"):
            owner = official_locators.get(element.get(attribute) or "")
            if owner is not None and owner is not element:
                return RetainedArticleSubstitutionUnread(reason="more than one element claims the enacted operative locator")
    block = source[1][1]
    if not _local_frame(block, "P1") or block.get("Format") != "double":
        return RetainedArticleSubstitutionUnread(reason="retained amendment quote does not have one owned paragraph")
    payload = _closed_quote_payload(block[0], paragraph)
    if payload is None:
        return RetainedArticleSubstitutionUnread(reason="retained amendment payload is not a complete numbered paragraph")
    return RetainedArticleSubstitution(
        target=LegalAddress(path=(("section", article), ("subsection", paragraph))),
        work=work, source_locator=source.get("DocumentURI") or "",
        operative_provision=source.get("id") or "", work_heading=work_heading,
        article_chapeau=chapeau, instruction=instruction, payload=payload,
    )
