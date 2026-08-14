"""Parser for the Standard Japanese Law XML source language.

This is intentionally a local source AST, not a replay tree.  Japanese
element names and amendment containers are preserved until a later, witnessed
lowering step proves an unambiguous mapping to the portable IR.
"""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from lawvm.japan.models import JPRevisionId


JP_XML_SCHEMA_URL = (
    "https://laws.e-gov.go.jp/file/XMLSchemaForJapaneseLaw_v3.xsd"
)

# The published e-Gov v3 XSD contains 134 element names.  Keep this inventory
# independent from the observed corpus: a sparse archive must not make an
# unmapped schema role disappear from the qualification account.
JP_XML_SCHEMA_TAGS = frozenset(
    {
        "AmendProvision", "AmendProvisionSentence", "Appdx", "AppdxFig",
        "AppdxFigTitle", "AppdxFormat", "AppdxFormatTitle", "AppdxNote",
        "AppdxNoteTitle", "AppdxStyle", "AppdxStyleTitle", "AppdxTable",
        "AppdxTableTitle", "ArithFormula", "ArithFormulaNum", "Article",
        "ArticleCaption", "ArticleRange", "ArticleTitle", "Chapter",
        "ChapterTitle", "Class", "ClassSentence", "ClassTitle", "Column",
        "Division", "DivisionTitle", "EnactStatement", "Fig", "FigStruct",
        "FigStructTitle", "Format", "FormatStruct", "FormatStructTitle",
        "Item", "ItemSentence", "ItemTitle", "Law", "LawBody", "LawNum",
        "LawTitle", "Line", "List", "ListSentence", "MainProvision",
        "NewProvision", "Note", "NoteStruct", "NoteStructTitle", "Paragraph",
        "ParagraphCaption", "ParagraphNum", "ParagraphSentence", "Part",
        "PartTitle", "Preamble", "QuoteStruct", "RelatedArticleNum", "Remarks",
        "RemarksLabel", "Rt", "Ruby", "Section", "SectionTitle", "Sentence",
        "Style", "StyleStruct", "StyleStructTitle", "Sub", "Subitem1",
        "Subitem10", "Subitem10Sentence", "Subitem10Title", "Subitem1Sentence",
        "Subitem1Title", "Subitem2", "Subitem2Sentence", "Subitem2Title",
        "Subitem3", "Subitem3Sentence", "Subitem3Title", "Subitem4",
        "Subitem4Sentence", "Subitem4Title", "Subitem5", "Subitem5Sentence",
        "Subitem5Title", "Subitem6", "Subitem6Sentence", "Subitem6Title",
        "Subitem7", "Subitem7Sentence", "Subitem7Title", "Subitem8",
        "Subitem8Sentence", "Subitem8Title", "Subitem9", "Subitem9Sentence",
        "Subitem9Title", "Sublist1", "Sublist1Sentence", "Sublist2",
        "Sublist2Sentence", "Sublist3", "Sublist3Sentence", "Subsection",
        "SubsectionTitle", "Sup", "SupplNote", "SupplProvision",
        "SupplProvisionAppdx", "SupplProvisionAppdxStyle",
        "SupplProvisionAppdxStyleTitle", "SupplProvisionAppdxTable",
        "SupplProvisionAppdxTableTitle", "SupplProvisionLabel", "TOC",
        "TOCAppdxTableLabel", "TOCArticle", "TOCChapter", "TOCDivision",
        "TOCLabel", "TOCPart", "TOCPreambleLabel", "TOCSection",
        "TOCSubsection", "TOCSupplProvision", "Table", "TableColumn",
        "TableHeaderColumn", "TableHeaderRow", "TableRow", "TableStruct",
        "TableStructTitle",
    }
)


class JapanXmlParseError(ValueError):
    """A Japanese Law XML source could not be parsed without dropping data."""

    def __init__(self, *, source_locator: str, reason: str, xml_excerpt: str) -> None:
        self.source_locator = source_locator
        self.reason = reason
        self.xml_excerpt = xml_excerpt[:400]
        super().__init__(
            f"JAPAN_XML_PARSE_UNRESOLVED: {reason}; source={source_locator}; "
            f"xml={self.xml_excerpt!r}"
        )


@dataclass(frozen=True, slots=True)
class JPXmlObservation:
    """Typed source residual; it never authorizes replay."""

    rule_id: str
    phase: str
    source_tag: str
    reason: str
    source_excerpt: str


@dataclass(frozen=True, slots=True)
class JPSchemaRoleMatrix:
    """Independent schema-vocabulary and observed-tag accounting."""

    schema_url: str
    schema_tag_count: int
    mapped_schema_tag_count: int
    observed_tags: tuple[str, ...]
    unknown_observed_tags: tuple[str, ...]
    schema_unmapped_tags: tuple[str, ...]
    frontend_extra_tags: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return not self.schema_unmapped_tags and not self.unknown_observed_tags

    def as_dict(self) -> dict[str, object]:
        return {
            "schema_url": self.schema_url,
            "schema_tag_count": self.schema_tag_count,
            "mapped_schema_tag_count": self.mapped_schema_tag_count,
            "observed_tags": list(self.observed_tags),
            "unknown_observed_tags": list(self.unknown_observed_tags),
            "schema_unmapped_tags": list(self.schema_unmapped_tags),
            "frontend_extra_tags": list(self.frontend_extra_tags),
            "complete": self.complete,
        }


@dataclass(frozen=True, slots=True)
class JPXmlNode:
    """Lossless-enough source node used before Japanese-to-portable lowering."""

    source_tag: str
    role: str
    label: str | None
    attributes: tuple[tuple[str, str], ...]
    direct_text: str
    tail_text: str
    children: tuple["JPXmlNode", ...]
    source_path: tuple[int, ...]

    @property
    def surface_text(self) -> str:
        """Return source text in document order without normalization."""
        parts = [self.direct_text]
        for child in self.children:
            parts.append(child.surface_text)
            parts.append(child.tail_text)
        return "".join(parts)

    def attributes_dict(self) -> dict[str, str]:
        return dict(self.attributes)

    def descendants(self, role: str | None = None) -> tuple["JPXmlNode", ...]:
        found: list[JPXmlNode] = []
        for child in self.children:
            if role is None or child.role == role:
                found.append(child)
            found.extend(child.descendants(role))
        return tuple(found)


@dataclass(frozen=True, slots=True)
class JPLawDocument:
    """Parsed Japanese law document plus source/evidence footing."""

    law_id: str
    revision_id: JPRevisionId
    source_locator: str
    source_sha256: str
    era: str
    year: str
    number: str
    law_type: str
    language: str
    law_num: str
    title: str
    root: JPXmlNode
    main_provision: JPXmlNode | None
    supplements: tuple[JPXmlNode, ...]
    observations: tuple[JPXmlObservation, ...]
    tag_counts: tuple[tuple[str, int], ...] = ()

    @property
    def unknown_tags(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                {
                    observation.source_tag for observation in self.observations
                }
            )
        )

    @property
    def schema_role_matrix(self) -> JPSchemaRoleMatrix:
        """Return schema and observed-vocabulary accounting for this document."""
        return _schema_role_matrix(self.tag_counts, self.unknown_tags)


_KNOWN_ROLES = {
    "Law": "law",
    "LawNum": "law_num",
    "LawBody": "law_body",
    "LawTitle": "law_title",
    "EnactStatement": "enact_statement",
    "TOC": "toc",
    "Preamble": "preamble",
    "MainProvision": "main_provision",
    "SupplProvision": "supplementary_provision",
    "SupplProvisionLabel": "supplementary_provision_label",
    "SupplProvisionTitle": "supplementary_provision_title",
    "AmendProvision": "amend_provision",
    "AmendProvisionSentence": "amend_provision_sentence",
    "NewProvision": "new_provision",
    "Part": "part",
    "Chapter": "chapter",
    "Section": "section",
    "Subsection": "subsection",
    "Article": "article",
    "Paragraph": "paragraph",
    "Item": "item",
    "Subitem1": "subitem",
    "Subitem2": "subitem",
    "Subitem3": "subitem",
    "Subitem4": "subitem",
    "Subitem5": "subitem",
    "Subitem6": "subitem",
    "Subitem7": "subitem",
    "Subitem8": "subitem",
    "Subitem9": "subitem",
    "Subitem10": "subitem",
    "Sentence": "sentence",
    "Ruby": "ruby",
    "Rt": "ruby_text",
    "ArticleTitle": "article_title",
    "ArticleCaption": "article_caption",
    "ParagraphNum": "paragraph_num",
    "ParagraphSentence": "paragraph_sentence",
    "ItemTitle": "item_title",
    "ItemSentence": "item_sentence",
    "Table": "table",
    "TableStruct": "table",
    "TableRow": "table_row",
    "TableColumn": "table_column",
    "TableHeaderRow": "table_header_row",
    "TableHeaderColumn": "table_header_column",
    "Fig": "figure",
    "FigStruct": "figure_struct",
    "AppdxTable": "appendix_table",
    "AppdxNote": "appendix_note",
    "AppdxStyle": "appendix_style",
    "Appdx": "appendix",
    "AppdxFig": "appendix_figure",
    "AppdxFormat": "appendix_format",
    # Published Japanese Law XML also uses these structural roles.  Keeping
    # them named prevents a high-frequency schema node from being mistaken
    # for harmless presentation text; lowering may still retain a residual if
    # its portable projection is not yet proven.
    "List": "list",
    "ListSentence": "list_sentence",
    "Subitem1Title": "subitem_title",
    "Subitem2Title": "subitem_title",
    "Subitem3Title": "subitem_title",
    "Subitem4Title": "subitem_title",
    "Subitem5Title": "subitem_title",
    "Subitem6Title": "subitem_title",
    "Subitem7Title": "subitem_title",
    "Subitem8Title": "subitem_title",
    "Subitem9Title": "subitem_title",
    "Subitem10Title": "subitem_title",
    "Subitem1Sentence": "subitem_sentence",
    "Subitem2Sentence": "subitem_sentence",
    "Subitem3Sentence": "subitem_sentence",
    "Subitem4Sentence": "subitem_sentence",
    "Subitem5Sentence": "subitem_sentence",
    "Subitem6Sentence": "subitem_sentence",
    "Subitem7Sentence": "subitem_sentence",
    "Subitem8Sentence": "subitem_sentence",
    "Subitem9Sentence": "subitem_sentence",
    "Subitem10Sentence": "subitem_sentence",
    "ArticleRange": "article_range",
    "SectionTitle": "section_title",
    "Column": "table_column",
    "ChapterTitle": "chapter_title",
    "SubsectionTitle": "subsection_title",
    "TOCSection": "toc_section",
    "TOCChapter": "toc_chapter",
    "TOCSubsection": "toc_subsection",
    "ParagraphCaption": "paragraph_caption",
    "PartTitle": "part_title",
    "TOCDivision": "toc_division",
    "DivisionTitle": "division_title",
    "Division": "division",
    "Sublist1": "sublist",
    "Sublist2": "sublist",
    "Sublist3": "sublist",
    "Sublist1Sentence": "sublist_sentence",
    "Sublist2Sentence": "sublist_sentence",
    "Sublist3Sentence": "sublist_sentence",
    "TOCPart": "toc_part",
    "RelatedArticleNum": "related_article_num",
    "Sub": "subordinate_text",
    "ArithFormula": "formula",
    "ArithFormulaNum": "formula_number",
    "Class": "class",
    "ClassSentence": "class_sentence",
    "ClassTitle": "class_title",
    "Line": "line",
    "AppdxTableTitle": "appendix_table_title",
    "Remarks": "remarks",
    "RemarksLabel": "remarks_label",
    "FormatStruct": "format_struct",
    "Format": "format",
    "AppdxFormatTitle": "appendix_format_title",
    "TOCLabel": "toc_label",
    "StyleStruct": "style_struct",
    "Style": "style",
    "StyleStructTitle": "style_struct_title",
    "AppdxStyleTitle": "appendix_style_title",
    "SupplProvisionAppdxTable": "supplementary_appendix_table",
    "SupplProvisionAppdxTableTitle": "supplementary_appendix_table_title",
    "TOCSupplProvision": "toc_supplementary_provision",
    "FigStructTitle": "figure_struct_title",
    "Sup": "superscript",
    "AppdxNoteTitle": "appendix_note_title",
    "NoteStruct": "note_struct",
    "Note": "note",
    "FormatStructTitle": "format_struct_title",
    "AppdxFigTitle": "appendix_figure_title",
    "NoteStructTitle": "note_struct_title",
    "QuoteStruct": "quote_struct",
    "TableStructTitle": "table_struct_title",
    "SupplNote": "supplementary_note",
    "SupplProvisionAppdx": "supplementary_appendix",
    "SupplProvisionAppdxStyle": "supplementary_appendix_style",
    "SupplProvisionAppdxStyleTitle": "supplementary_appendix_style_title",
    "TOCAppdxTableLabel": "toc_appendix_table_label",
    "TOCArticle": "toc_article",
    "TOCPreambleLabel": "toc_preamble_label",
}


def parse_japanese_law_xml(
    raw: bytes,
    *,
    law_id: str,
    revision_id: JPRevisionId,
    source_locator: str,
) -> JPLawDocument:
    """Parse one revision XML while preserving unknown source structure."""
    if revision_id.law_id != law_id:
        raise JapanXmlParseError(
            source_locator=source_locator,
            reason=(
                "law_id does not match the typed revision carrier: "
                f"{law_id!r} != {revision_id.law_id!r}"
            ),
            xml_excerpt=raw[:400].decode("utf-8", errors="replace"),
        )
    try:
        root_element = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise JapanXmlParseError(
            source_locator=source_locator,
            reason=f"XML parser rejected the source: {exc}",
            xml_excerpt=raw[:400].decode("utf-8", errors="replace"),
        ) from exc
    root_tag = _local_name(root_element.tag)
    if root_tag != "Law":
        raise JapanXmlParseError(
            source_locator=source_locator,
            reason=f"root tag is {root_tag!r}, expected 'Law'",
            xml_excerpt=raw[:400].decode("utf-8", errors="replace"),
        )
    observations: list[JPXmlObservation] = []
    root = _node(root_element, (), observations, tail_text="")
    law_body = _first_child(root, "law_body")
    if law_body is None:
        raise JapanXmlParseError(
            source_locator=source_locator,
            reason="Law root has no LawBody child",
            xml_excerpt=raw[:400].decode("utf-8", errors="replace"),
        )
    law_num_node = _first_child(root, "law_num") or _first_descendant(
        law_body, "law_num"
    )
    title_node = _first_descendant(law_body, "law_title")
    main_provision = _first_child(law_body, "main_provision")
    supplements = tuple(
        child for child in law_body.children if child.role == "supplementary_provision"
    )
    return JPLawDocument(
        law_id=law_id,
        revision_id=revision_id,
        source_locator=source_locator,
        source_sha256=hashlib.sha256(raw).hexdigest(),
        era=root.attributes_dict().get("Era", ""),
        year=root.attributes_dict().get("Year", ""),
        number=root.attributes_dict().get("Num", ""),
        law_type=root.attributes_dict().get("LawType", ""),
        language=root.attributes_dict().get("Lang", ""),
        law_num=law_num_node.surface_text if law_num_node else "",
        title=title_node.surface_text if title_node else "",
        root=root,
        main_provision=main_provision,
        supplements=supplements,
        observations=tuple(observations),
        tag_counts=_tag_counts(root),
    )


def _node(
    element: ET.Element,
    source_path: tuple[int, ...],
    observations: list[JPXmlObservation],
    *,
    tail_text: str,
) -> JPXmlNode:
    source_tag = _local_name(element.tag)
    role = _KNOWN_ROLES.get(source_tag)
    if role is None:
        role = "unknown"
        observations.append(
            JPXmlObservation(
                rule_id="japan_xml_unknown_source_tag_preserved_v1",
                phase="parse",
                source_tag=source_tag,
                reason="schema tag is not yet mapped to a named Japanese source role",
                source_excerpt="".join(element.itertext())[:400],
            )
        )
    attrs = tuple(sorted((_local_name(key), value) for key, value in element.attrib.items()))
    attributes = dict(attrs)
    label = attributes.get("Num")
    if label == "":
        label = None
    direct_text = element.text or ""
    children: list[JPXmlNode] = []
    for index, child in enumerate(element):
        children.append(
            _node(
                child,
                source_path + (index,),
                observations,
                tail_text=child.tail or "",
            )
        )
    return JPXmlNode(
        source_tag=source_tag,
        role=role,
        label=label,
        attributes=attrs,
        direct_text=direct_text,
        tail_text=tail_text,
        children=tuple(children),
        source_path=source_path,
    )


def _first_child(node: JPXmlNode, role: str) -> JPXmlNode | None:
    return next((child for child in node.children if child.role == role), None)


def _first_descendant(node: JPXmlNode, role: str) -> JPXmlNode | None:
    if node.role == role:
        return node
    for child in node.children:
        match = _first_descendant(child, role)
        if match is not None:
            return match
    return None


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _tag_counts(root: JPXmlNode) -> tuple[tuple[str, int], ...]:
    counts: dict[str, int] = {}

    def visit(node: JPXmlNode) -> None:
        counts[node.source_tag] = counts.get(node.source_tag, 0) + 1
        for child in node.children:
            visit(child)

    visit(root)
    return tuple(sorted(counts.items()))


def _schema_role_matrix(
    tag_counts: tuple[tuple[str, int], ...], unknown_tags: tuple[str, ...]
) -> JPSchemaRoleMatrix:
    observed = tuple(sorted(name for name, _count in tag_counts))
    mapped = frozenset(_KNOWN_ROLES)
    return JPSchemaRoleMatrix(
        schema_url=JP_XML_SCHEMA_URL,
        schema_tag_count=len(JP_XML_SCHEMA_TAGS),
        mapped_schema_tag_count=len(JP_XML_SCHEMA_TAGS & mapped),
        observed_tags=observed,
        unknown_observed_tags=tuple(sorted(unknown_tags)),
        schema_unmapped_tags=tuple(sorted(JP_XML_SCHEMA_TAGS - mapped)),
        frontend_extra_tags=tuple(sorted(mapped - JP_XML_SCHEMA_TAGS)),
    )


__all__ = [
    "JP_XML_SCHEMA_TAGS",
    "JP_XML_SCHEMA_URL",
    "JapanXmlParseError",
    "JPSchemaRoleMatrix",
    "JPLawDocument",
    "JPXmlNode",
    "JPXmlObservation",
    "parse_japanese_law_xml",
]
