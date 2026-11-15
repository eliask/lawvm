"""Shape-preserving content families for the original-enactment denominator.

Span projection surface for a later J1 consumer:
``InlinePreservedParagraphContribution.spans`` (``SourceTextSpan``).
Occurrence ids are the exact-source-topology ids. This module does not
mint a second occurrence identity and does not read the regulated-action
residual.

Design §7.3 sketched a subsection of ordered ``p`` children. The frozen
XML for ``sec_5`` is an ``intro`` whose paragraph is the negation, then
``paragraph`` elements with ``num`` labels and an item ``p``. This module
admits that grammar. It does not strip the intro or the labels to match
the sketch.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.exact_source_topology.population import (
    AKN_NS,
    FinlandSourceStructuralOccurrence,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSyntaxUnit,
    FrozenSyntaxUnitKind,
)
from lawvm.finland.original_enactment_source_completeness.pins import (
    INLINE_PRESERVED_PARAGRAPH_FAMILY_ID,
    MULTI_PARAGRAPH_SUBSECTION_FAMILY_ID,
    OPERATIVE_TABLE_FAMILY_ID,
)

_XML_BOUNDARY_WHITESPACE = frozenset({" ", "\t", "\r", "\n"})
_REFUSING_LOCAL_NAMES = frozenset(
    {"i", "table", "intro", "paragraph", "list", "point"}
)


class SourceSpanRole(StrEnum):
    HOST_TEXT = "host_text"
    INLINE = "inline"
    TAIL = "tail"


class ProjectedSectionTerminal(StrEnum):
    INLINE = "inline"
    EXCLUSION = "exclusion"
    TABLE = "table"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class SourceTextSpan:
    """One source-ordered span of an inline-preserved paragraph.

    ``char_start`` and ``char_end`` are offsets into the concatenation of
    the paragraph's span texts. A tail is a span of that paragraph,
    witnessed by the inline element's tail. It is not a separate document.
    """

    span_id: str
    role: SourceSpanRole
    order: int
    text: str
    char_start: int
    char_end: int
    paragraph_occurrence_id: str
    syntax_unit_id: str
    inline_occurrence_id: str | None


@dataclass(frozen=True, slots=True)
class InlinePreservedParagraphContribution:
    family_id: str
    section_eid: str
    section_occurrence_id: str
    paragraph_occurrence_id: str
    spans: tuple[SourceTextSpan, ...]
    unconsumed_sibling_occurrence_ids: tuple[str, ...]
    checked: bool


@dataclass(frozen=True, slots=True)
class ExclusionListItem:
    order: int
    paragraph_occurrence_id: str
    paragraph_eid: str
    label_occurrence_id: str
    label_text: str
    item_occurrence_id: str
    item_text: str


@dataclass(frozen=True, slots=True)
class ExclusionListContribution:
    """Intro negation plus ordered paragraph items. Not one joined string."""

    family_id: str
    section_eid: str
    section_occurrence_id: str
    subsection_occurrence_id: str
    intro_occurrence_id: str
    intro_paragraph_occurrence_id: str
    intro_text: str
    items: tuple[ExclusionListItem, ...]
    checked: bool


@dataclass(frozen=True, slots=True)
class TableProseSibling:
    order: int
    occurrence_id: str
    raw_text: str


@dataclass(frozen=True, slots=True)
class OperativeTableCell:
    row_index: int
    col_index: int
    row_occurrence_id: str
    cell_occurrence_id: str
    content_occurrence_id: str | None
    local_name: str
    raw_text: str
    empty: bool


@dataclass(frozen=True, slots=True)
class OperativeTableContribution:
    family_id: str
    section_eid: str
    section_occurrence_id: str
    table_occurrence_id: str
    prose_siblings: tuple[TableProseSibling, ...]
    cells: tuple[OperativeTableCell, ...]
    row_count: int
    cell_count: int
    checked: bool


@dataclass(frozen=True, slots=True)
class UnclassifiedContentOccurrence:
    section_eid: str
    occurrence_id: str
    local_name: str


@dataclass(frozen=True, slots=True)
class SectionContentProjection:
    terminal: ProjectedSectionTerminal
    inline: InlinePreservedParagraphContribution | None = None
    exclusion: ExclusionListContribution | None = None
    table: OperativeTableContribution | None = None
    unclassified: tuple[UnclassifiedContentOccurrence, ...] = ()


def _boundary(value: str | None) -> bool:
    if value is None or value == "":
        return True
    return all(ch in _XML_BOUNDARY_WHITESPACE for ch in value)


def _eid(unit: FinlandFrozenSyntaxUnit) -> str | None:
    for key, value in unit.attributes:
        if key == "eId":
            return value
    return None


def _element_children(
    occurrence: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
    *,
    boundary_comment_tails: bool = False,
) -> tuple[tuple[FinlandSourceStructuralOccurrence, FinlandFrozenSyntaxUnit], ...] | None:
    """Element children. A comment is not an element.

    ``boundary_comment_tails`` is for a node that does not own a text
    channel: a meaningful comment tail there is withheld, not dropped.
    """
    found: list[tuple[FinlandSourceStructuralOccurrence, FinlandFrozenSyntaxUnit]] = []
    for child_id in occurrence.ordered_child_ids:
        child = by_id.get(child_id)
        if child is None:
            raise RuntimeError(f"missing source occurrence {child_id}")
        unit = units.get(child.syntax_unit_id)
        if unit is None:
            raise RuntimeError(f"missing syntax unit {child.syntax_unit_id}")
        if unit.kind is FrozenSyntaxUnitKind.ELEMENT:
            found.append((child, unit))
        elif unit.kind is not FrozenSyntaxUnitKind.COMMENT:
            return None
        elif boundary_comment_tails and not _boundary(unit.tail):
            return None
    return tuple(found)


def _akn(unit: FinlandFrozenSyntaxUnit, local_name: str) -> bool:
    return unit.namespace_uri == AKN_NS and unit.local_name == local_name


def _join_text(current: str | None, extra: str | None) -> str | None:
    if not extra:
        return current
    if current is None:
        return extra
    return current + extra


def _ordinary_text(unit: FinlandFrozenSyntaxUnit, *, descend: bool) -> str | None:
    """Ordered ordinary text. A comment body is not text.

    A leaf refuses element children. Any other non-element refuses the channel.
    """
    if unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
        return None
    parts: list[str] = []
    if unit.text:
        parts.append(unit.text)
    for child in unit.children:
        if child.kind is FrozenSyntaxUnitKind.COMMENT:
            if child.tail:
                parts.append(child.tail)
            continue
        if not descend or child.kind is not FrozenSyntaxUnitKind.ELEMENT:
            return None
        nested = _ordinary_text(child, descend=True)
        if nested is None:
            return None
        if nested:
            parts.append(nested)
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def _subsection(
    section: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> tuple[FinlandSourceStructuralOccurrence, FinlandFrozenSyntaxUnit] | None:
    children = _element_children(section, by_id, units, boundary_comment_tails=True)
    if children is None:
        return None
    subsections = [(occ, unit) for occ, unit in children if _akn(unit, "subsection")]
    if len(subsections) != 1:
        return None
    other_names = sorted(
        unit.local_name
        for _occ, unit in children
        if unit.local_name != "subsection"
    )
    if other_names != ["heading", "num"]:
        return None
    occurrence, unit = subsections[0]
    if not _boundary(unit.text) or not _boundary(unit.tail):
        return None
    return occurrence, unit


def _childless_paragraph(
    occurrence: FinlandSourceStructuralOccurrence,
    unit: FinlandFrozenSyntaxUnit,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> str | None:
    if not _akn(unit, "p") or not _boundary(unit.tail):
        return None
    children = _element_children(occurrence, by_id, units)
    if children is None or children:
        return None
    return _ordinary_text(unit, descend=False)


def inline_contribution_is_checked(
    contribution: InlinePreservedParagraphContribution,
) -> bool:
    if contribution.family_id != INLINE_PRESERVED_PARAGRAPH_FAMILY_ID:
        return False
    if not contribution.checked or contribution.unconsumed_sibling_occurrence_ids:
        return False
    spans = contribution.spans
    if not spans or not any(span.role is SourceSpanRole.INLINE for span in spans):
        return False
    if tuple(span.order for span in spans) != tuple(range(len(spans))):
        return False
    cursor = 0
    for span in spans:
        if span.char_start != cursor or span.char_end != cursor + len(span.text):
            return False
        if span.paragraph_occurrence_id != contribution.paragraph_occurrence_id:
            return False
        if span.role is SourceSpanRole.HOST_TEXT:
            if span.inline_occurrence_id is not None:
                return False
        elif not span.inline_occurrence_id:
            return False
        cursor = span.char_end
    return True


def exclusion_contribution_is_checked(
    contribution: ExclusionListContribution,
) -> bool:
    if contribution.family_id != MULTI_PARAGRAPH_SUBSECTION_FAMILY_ID:
        return False
    if not contribution.checked or not contribution.intro_text or not contribution.items:
        return False
    joined_items = "".join(item.item_text for item in contribution.items)
    if contribution.intro_text == joined_items:
        return False
    orders = [item.order for item in contribution.items]
    if orders != list(range(1, len(contribution.items) + 1)):
        return False
    eids = [item.paragraph_eid for item in contribution.items]
    occurrences = [item.paragraph_occurrence_id for item in contribution.items]
    if len(set(eids)) != len(eids) or len(set(occurrences)) != len(occurrences):
        return False
    if contribution.intro_occurrence_id in occurrences:
        return False
    for item in contribution.items:
        if not item.label_text or not item.item_text:
            return False
        if not item.label_occurrence_id or not item.item_occurrence_id:
            return False
    return True


def table_contribution_is_checked(contribution: OperativeTableContribution) -> bool:
    if contribution.family_id != OPERATIVE_TABLE_FAMILY_ID:
        return False
    if not contribution.checked or not contribution.cells:
        return False
    if contribution.cell_count != len(contribution.cells):
        return False
    row_ids = {cell.row_index for cell in contribution.cells}
    if contribution.row_count != len(row_ids):
        return False
    coords = [(cell.row_index, cell.col_index) for cell in contribution.cells]
    if len(set(coords)) != len(coords) or coords != sorted(coords):
        return False
    by_row: dict[int, list[int]] = {}
    prose_ids = {sibling.occurrence_id for sibling in contribution.prose_siblings}
    cell_ids: set[str] = set()
    for cell in contribution.cells:
        by_row.setdefault(cell.row_index, []).append(cell.col_index)
        if cell.cell_occurrence_id in cell_ids:
            return False
        cell_ids.add(cell.cell_occurrence_id)
        if cell.local_name not in {"td", "th"}:
            return False
        if cell.empty != (cell.raw_text.strip() == ""):
            return False
    if prose_ids & cell_ids:
        return False
    for cols in by_row.values():
        if cols != list(range(len(cols))):
            return False
    prose_orders = [sibling.order for sibling in contribution.prose_siblings]
    if prose_orders != sorted(prose_orders) or len(set(prose_orders)) != len(prose_orders):
        return False
    return True


def _append_span(
    spans: list[SourceTextSpan],
    *,
    role: SourceSpanRole,
    text: str | None,
    paragraph_occurrence_id: str,
    syntax_unit_id: str,
    inline_occurrence_id: str | None,
) -> None:
    if text is None:
        return
    cursor = spans[-1].char_end if spans else 0
    order = len(spans)
    spans.append(
        SourceTextSpan(
            span_id=f"{paragraph_occurrence_id}:{order}:{role.value}",
            role=role,
            order=order,
            text=text,
            char_start=cursor,
            char_end=cursor + len(text),
            paragraph_occurrence_id=paragraph_occurrence_id,
            syntax_unit_id=syntax_unit_id,
            inline_occurrence_id=inline_occurrence_id,
        )
    )


def _try_inline(
    *,
    section_eid: str,
    section: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> InlinePreservedParagraphContribution | None:
    subsection = _subsection(section, by_id, units)
    if subsection is None:
        return None
    sub_occ, _sub_unit = subsection
    return inline_from_subsection(
        section_eid=section_eid,
        section_occurrence_id=section.occurrence_id,
        sub_occ=sub_occ,
        by_id=by_id,
        units=units,
    )


def inline_from_subsection(
    *,
    section_eid: str,
    section_occurrence_id: str,
    sub_occ: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> InlinePreservedParagraphContribution | None:
    """One subsection whose paragraph carries inline ``<i>`` formatting."""

    sub_children = _element_children(
        sub_occ, by_id, units, boundary_comment_tails=True
    )
    if sub_children is None or len(sub_children) != 1:
        return None
    content_occ, content_unit = sub_children[0]
    if not _akn(content_unit, "content"):
        return None
    if not _boundary(content_unit.text) or not _boundary(content_unit.tail):
        return None
    content_children = _element_children(
        content_occ, by_id, units, boundary_comment_tails=True
    )
    if content_children is None or len(content_children) != 1:
        return None
    paragraph_occ, paragraph_unit = content_children[0]
    if not _akn(paragraph_unit, "p") or not _boundary(paragraph_unit.tail):
        return None
    linked: list[tuple[FinlandSourceStructuralOccurrence, FinlandFrozenSyntaxUnit]] = []
    for child_id in paragraph_occ.ordered_child_ids:
        child = by_id.get(child_id)
        if child is None:
            raise RuntimeError(f"missing source occurrence {child_id}")
        child_unit = units.get(child.syntax_unit_id)
        if child_unit is None:
            raise RuntimeError(f"missing syntax unit {child.syntax_unit_id}")
        linked.append((child, child_unit))
    spans: list[SourceTextSpan] = []
    host: str | None = paragraph_unit.text
    tail: str | None = None
    tail_owner: FinlandSourceStructuralOccurrence | None = None
    tail_unit: FinlandFrozenSyntaxUnit | None = None
    seen_inline = False
    for inline_occ, inline_unit in linked:
        if inline_unit.kind is FrozenSyntaxUnitKind.COMMENT:
            if seen_inline:
                tail = _join_text(tail, inline_unit.tail)
            else:
                host = _join_text(host, inline_unit.tail)
            continue
        if inline_unit.kind is not FrozenSyntaxUnitKind.ELEMENT or not _akn(inline_unit, "i"):
            return None
        nested = _element_children(inline_occ, by_id, units)
        if nested is None or nested:
            return None
        inline_text = _ordinary_text(inline_unit, descend=False)
        if inline_text is None:
            return None
        if not seen_inline:
            _append_span(
                spans,
                role=SourceSpanRole.HOST_TEXT,
                text=host,
                paragraph_occurrence_id=paragraph_occ.occurrence_id,
                syntax_unit_id=paragraph_unit.unit_id,
                inline_occurrence_id=None,
            )
            seen_inline = True
        elif tail_owner is not None and tail_unit is not None:
            _append_span(
                spans,
                role=SourceSpanRole.TAIL,
                text=tail,
                paragraph_occurrence_id=paragraph_occ.occurrence_id,
                syntax_unit_id=tail_unit.unit_id,
                inline_occurrence_id=tail_owner.occurrence_id,
            )
        _append_span(
            spans,
            role=SourceSpanRole.INLINE,
            text=inline_text,
            paragraph_occurrence_id=paragraph_occ.occurrence_id,
            syntax_unit_id=inline_unit.unit_id,
            inline_occurrence_id=inline_occ.occurrence_id,
        )
        tail = inline_unit.tail
        tail_owner = inline_occ
        tail_unit = inline_unit
    if not seen_inline or tail_owner is None or tail_unit is None:
        return None
    _append_span(
        spans,
        role=SourceSpanRole.TAIL,
        text=tail,
        paragraph_occurrence_id=paragraph_occ.occurrence_id,
        syntax_unit_id=tail_unit.unit_id,
        inline_occurrence_id=tail_owner.occurrence_id,
    )
    contribution = InlinePreservedParagraphContribution(
        family_id=INLINE_PRESERVED_PARAGRAPH_FAMILY_ID,
        section_eid=section_eid,
        section_occurrence_id=section_occurrence_id,
        paragraph_occurrence_id=paragraph_occ.occurrence_id,
        spans=tuple(spans),
        unconsumed_sibling_occurrence_ids=(),
        checked=True,
    )
    if not inline_contribution_is_checked(contribution):
        return None
    return contribution


def exclusion_from_subsection(
    *,
    section_eid: str,
    section_occurrence_id: str,
    sub_occ: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> ExclusionListContribution | None:
    """Intro plus numbered paragraphs of one subsection.

    The section-level reader still requires one subsection and a heading.
    A plain section dispatches this reader once per subsection.
    """
    children = _element_children(sub_occ, by_id, units, boundary_comment_tails=True)
    if children is None or len(children) < 2:
        return None
    intro_occ, intro_unit = children[0]
    if not _akn(intro_unit, "intro"):
        return None
    if not _boundary(intro_unit.text) or not _boundary(intro_unit.tail):
        return None
    intro_children = _element_children(
        intro_occ, by_id, units, boundary_comment_tails=True
    )
    if intro_children is None or len(intro_children) != 1:
        return None
    intro_p_occ, intro_p_unit = intro_children[0]
    intro_text = _childless_paragraph(intro_p_occ, intro_p_unit, by_id, units)
    if intro_text is None:
        return None
    items: list[ExclusionListItem] = []
    for index, (paragraph_occ, paragraph_unit) in enumerate(children[1:], start=1):
        if not _akn(paragraph_unit, "paragraph"):
            return None
        if not _boundary(paragraph_unit.text) or not _boundary(paragraph_unit.tail):
            return None
        paragraph_eid = _eid(paragraph_unit)
        if paragraph_eid is None:
            return None
        paragraph_children = _element_children(
            paragraph_occ, by_id, units, boundary_comment_tails=True
        )
        if paragraph_children is None or len(paragraph_children) != 2:
            return None
        num_occ, num_unit = paragraph_children[0]
        content_occ, content_unit = paragraph_children[1]
        if not _akn(num_unit, "num") or not _akn(content_unit, "content"):
            return None
        if not _boundary(num_unit.tail):
            return None
        num_children = _element_children(num_occ, by_id, units)
        if num_children is None or num_children:
            return None
        label_text = _ordinary_text(num_unit, descend=False)
        if label_text is None or label_text == "":
            return None
        if not _boundary(content_unit.text) or not _boundary(content_unit.tail):
            return None
        content_children = _element_children(
            content_occ, by_id, units, boundary_comment_tails=True
        )
        if content_children is None or len(content_children) != 1:
            return None
        item_occ, item_unit = content_children[0]
        item_text = _childless_paragraph(item_occ, item_unit, by_id, units)
        if item_text is None:
            return None
        items.append(
            ExclusionListItem(
                order=index,
                paragraph_occurrence_id=paragraph_occ.occurrence_id,
                paragraph_eid=paragraph_eid,
                label_occurrence_id=num_occ.occurrence_id,
                label_text=label_text,
                item_occurrence_id=item_occ.occurrence_id,
                item_text=item_text,
            )
        )
    contribution = ExclusionListContribution(
        family_id=MULTI_PARAGRAPH_SUBSECTION_FAMILY_ID,
        section_eid=section_eid,
        section_occurrence_id=section_occurrence_id,
        subsection_occurrence_id=sub_occ.occurrence_id,
        intro_occurrence_id=intro_occ.occurrence_id,
        intro_paragraph_occurrence_id=intro_p_occ.occurrence_id,
        intro_text=intro_text,
        items=tuple(items),
        checked=True,
    )
    if not exclusion_contribution_is_checked(contribution):
        return None
    return contribution


def _try_exclusion(
    *,
    section_eid: str,
    section: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> ExclusionListContribution | None:
    subsection = _subsection(section, by_id, units)
    if subsection is None:
        return None
    sub_occ, _sub_unit = subsection
    return exclusion_from_subsection(
        section_eid=section_eid,
        section_occurrence_id=section.occurrence_id,
        sub_occ=sub_occ,
        by_id=by_id,
        units=units,
    )


def _span_extent_is_trivial(unit: FinlandFrozenSyntaxUnit) -> bool:
    """Absent or explicit 1. Any other rowspan or colspan cannot be checked here."""
    for key, value in unit.attributes:
        if key.rsplit("}", 1)[-1] in {"rowspan", "colspan"} and value != "1":
            return False
    return True


def table_from_subsection(
    *,
    section_eid: str,
    section_occurrence_id: str,
    sub_occ: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> OperativeTableContribution | None:
    """One table plus prose siblings inside one subsection.

    The section-level reader still requires one subsection and a heading.
    A plain section dispatches this reader once per subsection.
    """
    sub_children = _element_children(
        sub_occ, by_id, units, boundary_comment_tails=True
    )
    if sub_children is None or len(sub_children) != 1:
        return None
    content_occ, content_unit = sub_children[0]
    if not _akn(content_unit, "content"):
        return None
    if not _boundary(content_unit.text) or not _boundary(content_unit.tail):
        return None
    content_children = _element_children(
        content_occ, by_id, units, boundary_comment_tails=True
    )
    if content_children is None:
        return None
    tables = [(occ, unit) for occ, unit in content_children if _akn(unit, "table")]
    if len(tables) != 1:
        return None
    prose: list[TableProseSibling] = []
    for order, (child_occ, child_unit) in enumerate(content_children):
        if _akn(child_unit, "table"):
            continue
        prose_text = _childless_paragraph(child_occ, child_unit, by_id, units)
        if prose_text is None:
            return None
        prose.append(
            TableProseSibling(
                order=order,
                occurrence_id=child_occ.occurrence_id,
                raw_text=prose_text,
            )
        )
    table_occ, table_unit = tables[0]
    if not _boundary(table_unit.text) or not _boundary(table_unit.tail):
        return None
    row_nodes = _element_children(
        table_occ, by_id, units, boundary_comment_tails=True
    )
    if row_nodes is None or not row_nodes:
        return None
    cells: list[OperativeTableCell] = []
    for row_index, (row_occ, row_unit) in enumerate(row_nodes):
        if not _akn(row_unit, "tr"):
            return None
        if not _boundary(row_unit.text) or not _boundary(row_unit.tail):
            return None
        cell_nodes = _element_children(
            row_occ, by_id, units, boundary_comment_tails=True
        )
        if cell_nodes is None or not cell_nodes:
            return None
        for col_index, (cell_occ, cell_unit) in enumerate(cell_nodes):
            if cell_unit.local_name not in {"td", "th"} or cell_unit.namespace_uri != AKN_NS:
                return None
            if not _boundary(cell_unit.tail):
                return None
            if not _span_extent_is_trivial(cell_unit):
                return None
            inner = _element_children(cell_occ, by_id, units)
            if inner is None or len(inner) > 1:
                return None
            content_occurrence_id: str | None = None
            if len(inner) == 1:
                inner_occ, inner_unit = inner[0]
                if not _akn(inner_unit, "p"):
                    return None
                nested = _element_children(inner_occ, by_id, units)
                if nested is None or nested:
                    return None
                content_occurrence_id = inner_occ.occurrence_id
            raw_text = _ordinary_text(cell_unit, descend=True)
            if raw_text is None:
                return None
            cells.append(
                OperativeTableCell(
                    row_index=row_index,
                    col_index=col_index,
                    row_occurrence_id=row_occ.occurrence_id,
                    cell_occurrence_id=cell_occ.occurrence_id,
                    content_occurrence_id=content_occurrence_id,
                    local_name=cell_unit.local_name,
                    raw_text=raw_text,
                    empty=raw_text.strip() == "",
                )
            )
    contribution = OperativeTableContribution(
        family_id=OPERATIVE_TABLE_FAMILY_ID,
        section_eid=section_eid,
        section_occurrence_id=section_occurrence_id,
        table_occurrence_id=table_occ.occurrence_id,
        prose_siblings=tuple(prose),
        cells=tuple(cells),
        row_count=len(row_nodes),
        cell_count=len(cells),
        checked=True,
    )
    if not table_contribution_is_checked(contribution):
        return None
    return contribution


def _try_table(
    *,
    section_eid: str,
    section: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> OperativeTableContribution | None:
    subsection = _subsection(section, by_id, units)
    if subsection is None:
        return None
    sub_occ, _sub_unit = subsection
    return table_from_subsection(
        section_eid=section_eid,
        section_occurrence_id=section.occurrence_id,
        sub_occ=sub_occ,
        by_id=by_id,
        units=units,
    )


def section_level_content_family_owns(
    *,
    section_eid: str,
    section: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> bool:
    """True when the heading-and-one-subsection readers already own the section.

    Those sections stay on the rich path. Mixed and headingless sections do
    not match here; the plain-section owner dispatches per subsection.
    """
    if _try_inline(
        section_eid=section_eid, section=section, by_id=by_id, units=units
    ) is not None:
        return True
    if _try_exclusion(
        section_eid=section_eid, section=section, by_id=by_id, units=units
    ) is not None:
        return True
    return _try_table(
        section_eid=section_eid, section=section, by_id=by_id, units=units
    ) is not None


def _refusing_descendants(
    *,
    section_eid: str,
    section: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> tuple[UnclassifiedContentOccurrence, ...]:
    found: list[UnclassifiedContentOccurrence] = []

    def walk(occurrence: FinlandSourceStructuralOccurrence) -> None:
        children = _element_children(occurrence, by_id, units)
        if children is None:
            return
        for child, unit in children:
            if unit.local_name in _REFUSING_LOCAL_NAMES:
                found.append(
                    UnclassifiedContentOccurrence(
                        section_eid=section_eid,
                        occurrence_id=child.occurrence_id,
                        local_name=unit.local_name,
                    )
                )
            walk(child)

    walk(section)
    return tuple(found)


def project_unsupported_section(
    *,
    section_eid: str,
    section: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
    blocked: bool,
) -> SectionContentProjection:
    """Project one plain-refused section. A hostile block stays unsupported."""
    if blocked:
        return SectionContentProjection(terminal=ProjectedSectionTerminal.UNSUPPORTED)
    inline = _try_inline(
        section_eid=section_eid, section=section, by_id=by_id, units=units
    )
    if inline is not None:
        return SectionContentProjection(
            terminal=ProjectedSectionTerminal.INLINE, inline=inline
        )
    exclusion = _try_exclusion(
        section_eid=section_eid, section=section, by_id=by_id, units=units
    )
    if exclusion is not None:
        return SectionContentProjection(
            terminal=ProjectedSectionTerminal.EXCLUSION, exclusion=exclusion
        )
    table = _try_table(
        section_eid=section_eid, section=section, by_id=by_id, units=units
    )
    if table is not None:
        return SectionContentProjection(
            terminal=ProjectedSectionTerminal.TABLE, table=table
        )
    return SectionContentProjection(
        terminal=ProjectedSectionTerminal.UNSUPPORTED,
        unclassified=_refusing_descendants(
            section_eid=section_eid,
            section=section,
            by_id=by_id,
            units=units,
        ),
    )
