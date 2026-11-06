"""Source-bound rich original-section contributions.

This constructs section contributions, not a whole-work programme, legal
state, origin, or address/identity assignment. Qualification currently covers
the admitted original 2023/127 source. The existing content-family grammars
own syntax recognition; this module owns their source-to-IR relation. Replace
the exact-source qualification when the same construction admits a materially
different original without statute-specific code. Keep these source witnesses
as regressions.

The construction profile defines the crosswalk from the original frozen
source to the actual derived IR. That crosswalk is checked, not independently
stored. Source evidence remains distinct from the one legal contribution.
"""

from dataclasses import dataclass, replace

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.enactment_genesis.interpretation import (
    DirectSectionFrame,
    is_xml_boundary_whitespace_only,
    parse_subsection_eid_number,
    qualify_direct_section_frame,
)
from lawvm.finland.exact_source_topology.population import (
    AKN_NS,
    FinlandSourceStructuralOccurrence,
    SourcePopulationChannel,
    SourceRegionKind,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSyntaxUnit,
    FrozenSyntaxUnitKind,
)
from lawvm.finland.original_enactment_source_completeness.content_families import (
    ExclusionListContribution,
    ExclusionListItem,
    InlinePreservedParagraphContribution,
    OperativeTableCell,
    OperativeTableContribution,
    SourceSpanRole,
    SourceTextSpan,
    TableProseSibling,
    ProjectedSectionTerminal,
    project_unsupported_section,
)
from lawvm.substrate.roots import leaf_hash

FI_ORIGINAL_SECTION_SOURCE_PROJECTION_V3 = "fi_original_section_source_projection_v3"
FI_ORIGINAL_SECTION_LEGAL_CONTRIBUTION_V1 = "fi_original_section_legal_contribution_v1"

RichSourceContribution = (
    InlinePreservedParagraphContribution | ExclusionListContribution | OperativeTableContribution
)

# These source border classes are publication evidence, not legal geometry.
# An unknown attribute/class is outside this construction profile.
FI_RICH_TABLE_BORDER_PUBLICATION_EVIDENCE_V1 = (
    "fi.original_section.table_border_publication_evidence_v1"
)


@dataclass(frozen=True, slots=True)
class RichSectionSource:
    """Source frame and typed body evidence for one construction application."""

    frame: DirectSectionFrame
    subsection_label: str
    contribution: RichSourceContribution


def _source_attributes_hold(unit: FinlandFrozenSyntaxUnit) -> bool:
    for key, value in unit.attributes:
        if key == "eId" and unit.local_name in {"section", "subsection", "intro", "paragraph"}:
            continue
        if key == "class" and (
            (unit.local_name == "table" and value == "frame-all")
            or (unit.local_name in {"td", "th"} and value == "colsep-1 rowsep-1")
        ):
            continue
        if key in {"rowspan", "colspan"} and unit.local_name in {"td", "th"} and value == "1":
            continue
        return False
    return True


def _scoped_source_population_holds(
    section: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> bool:
    """Enumerate the original denominator before selecting a content family.

    Every descendant, attribute, text and tail is admitted or refuses this
    contribution profile. Meaningful channels may occur only at the declared
    leaves/mixed-content positions. Family qualification below establishes
    their exact topology and ordered concatenation into legal leaf channels.
    This bounded profile does not admit comments or processing instructions.
    """
    pending = [section]
    seen: set[str] = set()
    while pending:
        occurrence = pending.pop()
        if occurrence.occurrence_id in seen:
            return False
        seen.add(occurrence.occurrence_id)
        if occurrence.revision_id != section.revision_id or occurrence.region is not SourceRegionKind.BODY or occurrence.channel is not SourcePopulationChannel.IN_POPULATION:
            return False
        unit = units.get(occurrence.syntax_unit_id)
        if unit is None or unit.kind is not FrozenSyntaxUnitKind.ELEMENT or unit.namespace_uri != AKN_NS:
            return False
        if unit.local_name not in {
            "section", "num", "heading", "subsection", "content", "p", "i",
            "intro", "paragraph", "table", "tr", "td", "th"
        } or not _source_attributes_hold(unit):
            return False
        if unit.local_name not in {"num", "heading", "p", "i", "td", "th"} and not is_xml_boundary_whitespace_only(unit.text):
            return False
        parent = None if occurrence.parent_occurrence_id is None else by_id.get(occurrence.parent_occurrence_id)
        parent_unit = None if parent is None else units.get(parent.syntax_unit_id)
        legal_tail = unit.local_name == "i" or (
            unit.local_name == "p" and parent_unit is not None and parent_unit.local_name in {"td", "th"}
        )
        if not legal_tail and not is_xml_boundary_whitespace_only(unit.tail):
            return False
        for child_id in occurrence.ordered_child_ids:
            child = by_id.get(child_id)
            if child is None or child.parent_occurrence_id != occurrence.occurrence_id:
                return False
            pending.append(child)
    return True


def read_rich_section_source(
    *,
    section: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> RichSectionSource | None:
    """Read one exact source section; never filter by submitted legal IR."""
    if not _scoped_source_population_holds(section, by_id, units):
        return None
    frame = qualify_direct_section_frame(
        section_occ=section, section_unit=units[section.syntax_unit_id], by_id=by_id, units=units
    )
    if frame is None:
        return None
    subsections = [by_id[child_id] for child_id in section.ordered_child_ids if by_id[child_id].local_name == "subsection"]
    if len(subsections) != 1:
        return None
    subsection = subsections[0]
    subsection_number = parse_subsection_eid_number(subsection.source_eid or "", frame.number)
    if subsection_number is None:
        return None
    projection = project_unsupported_section(
        section_eid=frame.source_eid, section=section, by_id=by_id, units=units, blocked=False
    )
    if projection.terminal is ProjectedSectionTerminal.INLINE:
        contribution = projection.inline
    elif projection.terminal is ProjectedSectionTerminal.EXCLUSION:
        contribution = projection.exclusion
    elif projection.terminal is ProjectedSectionTerminal.TABLE:
        contribution = projection.table
    else:
        return None
    if contribution is None or not rich_source_species_holds(contribution):
        return None
    return RichSectionSource(frame, str(subsection_number), contribution)


@dataclass(frozen=True, slots=True)
class ConstructedOriginalSection:
    """One fixed construction applied to admitted immutable source evidence.

    No caller IR is stored, cached or supplied. The legal value is a pure
    application of this profile to ``source``. A receiver derives that actual
    output once, independently checks its mapping, then roots the same local
    value. Later reads derive the same value from the immutable application.
    Source coordinates remain evidence, not legal identity or IR attributes.
    """

    revision_id: str
    placement_parent_occurrence_id: str | None
    source_order: int
    source: RichSectionSource
    source_subject_root: str
    content_root: str
    profile_id: str = FI_ORIGINAL_SECTION_LEGAL_CONTRIBUTION_V1

    @property
    def section_eid(self) -> str:
        return self.source.frame.source_eid

    @property
    def section_occurrence_id(self) -> str:
        return self.source.contribution.section_occurrence_id

    @property
    def family_id(self) -> str:
        return self.source.contribution.family_id

    @property
    def contribution(self) -> RichSourceContribution:
        return self.source.contribution

    @property
    def section_value(self) -> IRNode:
        return construct_rich_section_ir(self.source.frame, self.source.subsection_label, self.source.contribution)

    @property
    def number_text(self) -> str:
        return self.section_value.children[0].text

    @property
    def heading_text(self) -> str:
        return self.section_value.children[1].text

    @property
    def content_text(self) -> str:
        """Existing family reading projection; not a second legal value."""
        body = self.section_value.children[2]
        if type(self.contribution) is InlinePreservedParagraphContribution:
            return "".join(run.text for run in body.children[0].children)
        if type(self.contribution) is ExclusionListContribution:
            return "\n".join(
                (body.children[0].text, *(item.children[1].text for item in body.children[1:]))
            )
        parts: list[str] = []
        for child in body.children:
            if child.kind is IRNodeKind.TABLE:
                parts.extend(cell.text for row in child.children for cell in row.children if cell.text)
            elif child.text:
                parts.append(child.text)
        return "\n".join(parts)


def rich_source_species_holds(value: RichSourceContribution) -> bool:
    """Check transported primitive species before equality or delegated reads."""
    # This adapter contains only declared-slot reads and exact primitive
    # checks. An absent field on a transported record is not parsed semantics.
    try:
        return _rich_source_species_holds(value)
    except AttributeError:
        return False


def _rich_source_species_holds(value: RichSourceContribution) -> bool:
    if type(value) not in (
        InlinePreservedParagraphContribution, ExclusionListContribution, OperativeTableContribution
    ):
        return False
    if not all(type(item) is str for item in (
        value.family_id, value.section_eid, value.section_occurrence_id
    )) or type(value.checked) is not bool:
        return False
    if type(value) is InlinePreservedParagraphContribution:
        if type(value.paragraph_occurrence_id) is not str or type(value.spans) is not tuple:
            return False
        if type(value.unconsumed_sibling_occurrence_ids) is not tuple or not all(
            type(item) is str for item in value.unconsumed_sibling_occurrence_ids
        ):
            return False
        for span in value.spans:
            if type(span) is not SourceTextSpan:
                return False
            if not any(span.role is member for member in (
                SourceSpanRole.HOST_TEXT, SourceSpanRole.INLINE, SourceSpanRole.TAIL
            )) or not all(type(item) is int for item in (
                span.order, span.char_start, span.char_end
            )):
                return False
            if not all(type(item) is str for item in (
                span.span_id, span.text, span.paragraph_occurrence_id, span.syntax_unit_id
            )) or (span.inline_occurrence_id is not None and type(span.inline_occurrence_id) is not str):
                return False
        return True
    if type(value) is ExclusionListContribution:
        if not all(type(item) is str for item in (
            value.subsection_occurrence_id, value.intro_occurrence_id,
            value.intro_paragraph_occurrence_id, value.intro_text
        )) or type(value.items) is not tuple:
            return False
        for item in value.items:
            if type(item) is not ExclusionListItem or type(item.order) is not int:
                return False
            if not all(type(text) is str for text in (
                item.paragraph_occurrence_id, item.paragraph_eid, item.label_occurrence_id,
                item.label_text, item.item_occurrence_id, item.item_text
            )):
                return False
        return True
    if type(value) is OperativeTableContribution:
        if type(value.row_count) is not int or type(value.cell_count) is not int:
            return False
        if type(value.table_occurrence_id) is not str or type(value.prose_siblings) is not tuple or type(value.cells) is not tuple:
            return False
        for sibling in value.prose_siblings:
            if type(sibling) is not TableProseSibling or type(sibling.order) is not int:
                return False
            if type(sibling.occurrence_id) is not str or type(sibling.raw_text) is not str:
                return False
        for cell in value.cells:
            if type(cell) is not OperativeTableCell:
                return False
            if type(cell.row_index) is not int or type(cell.col_index) is not int or type(cell.empty) is not bool:
                return False
            if not all(type(text) is str for text in (
                cell.row_occurrence_id, cell.cell_occurrence_id, cell.local_name, cell.raw_text
            )) or (cell.content_occurrence_id is not None and type(cell.content_occurrence_id) is not str):
                return False
        return True
    return False


def construct_rich_section_ir(
    frame: DirectSectionFrame,
    subsection_label: str,
    source: RichSourceContribution,
) -> IRNode:
    """Propose IR from already selected typed family evidence."""
    if type(source) is InlinePreservedParagraphContribution:
        body = (IRNode(kind=IRNodeKind.P, children=tuple(
            IRNode(kind=IRNodeKind.I if span.role is SourceSpanRole.INLINE else IRNodeKind.CONTENT, text=span.text)
            for span in source.spans
        )),)
    elif type(source) is ExclusionListContribution:
        body = (
            IRNode(kind=IRNodeKind.INTRO, text=source.intro_text),
            *(IRNode(kind=IRNodeKind.ITEM, children=(
                IRNode(kind=IRNodeKind.NUM, text=item.label_text),
                IRNode(kind=IRNodeKind.CONTENT, text=item.item_text),
            )) for item in source.items),
        )
    elif type(source) is OperativeTableContribution:
        cells_by_row: dict[int, list[OperativeTableCell]] = {}
        for cell in source.cells:
            cells_by_row.setdefault(cell.row_index, []).append(cell)
        table = IRNode(kind=IRNodeKind.TABLE, children=tuple(
            IRNode(kind=IRNodeKind.ROW, children=tuple(
                IRNode(kind=IRNodeKind.HEADER_CELL if cell.local_name == "th" else IRNodeKind.CELL, text=cell.raw_text)
                for cell in cells_by_row[row_index]
            )) for row_index in range(source.row_count)
        ))
        prose = {sibling.order: sibling.raw_text for sibling in source.prose_siblings}
        body = tuple(
            IRNode(kind=IRNodeKind.P, text=prose[index]) if index in prose else table
            for index in range(len(prose) + 1)
        )
    else:
        raise TypeError("rich construction requires an exact admitted source family")
    return IRNode(kind=IRNodeKind.SECTION, label=str(frame.number), children=(
        IRNode(kind=IRNodeKind.NUM, text=frame.number_text),
        IRNode(kind=IRNodeKind.HEADING, text=frame.heading_text),
        IRNode(kind=IRNodeKind.SUBSECTION, label=subsection_label, children=body),
    ))


def _node_holds(
    node: IRNode, kind: IRNodeKind, *, text: str = "", label: str | None = None, children: int = 0
) -> bool:
    if type(node) is not IRNode:
        return False
    try:
        actual_kind = node.kind
        actual_text = node.text
        actual_label = node.label
        attributes = node.attrs
        actual_children = node.children
    except AttributeError:
        return False
    if type(actual_kind) is not IRNodeKind or type(actual_text) is not str or (actual_label is not None and type(actual_label) is not str):
        return False
    if type(attributes) is not FrozenDict or type(actual_children) is not tuple:
        return False
    # This IR is freshly derived inside the owning computation through the
    # canonical IR constructor. Opaque caller mappings do not cross the
    # source-application boundary. This is not an opaque-mapping validator.
    if attributes:
        return False
    return actual_kind is kind and actual_text == text and actual_label == label and len(actual_children) == children


def check_rich_section_ir(
    frame: DirectSectionFrame,
    subsection_label: str,
    source: RichSourceContribution,
    candidate: IRNode,
) -> bool:
    """Walk the locally derived output against independently bound source.

    This relation runs after the source application is admitted. Its actual
    local output is checked directly; no expected IR is rebuilt for equality.
    It does not qualify arbitrary caller-owned IR graphs. Root equality does
    not decide the mapping.
    """
    if not _node_holds(candidate, IRNodeKind.SECTION, label=str(frame.number), children=3):
        return False
    num, heading, subsection = candidate.children
    if not _node_holds(num, IRNodeKind.NUM, text=frame.number_text) or not _node_holds(heading, IRNodeKind.HEADING, text=frame.heading_text):
        return False
    if type(source) is InlinePreservedParagraphContribution:
        expected_children = 1
    elif type(source) is ExclusionListContribution:
        expected_children = len(source.items) + 1
    elif type(source) is OperativeTableContribution:
        expected_children = len(source.prose_siblings) + 1
    else:
        return False
    if not _node_holds(subsection, IRNodeKind.SUBSECTION, label=subsection_label, children=expected_children):
        return False
    if type(source) is InlinePreservedParagraphContribution:
        paragraph = subsection.children[0]
        if not _node_holds(paragraph, IRNodeKind.P, children=len(source.spans)):
            return False
        for span, run in zip(source.spans, paragraph.children, strict=True):
            kind = IRNodeKind.I if span.role is SourceSpanRole.INLINE else IRNodeKind.CONTENT
            if not _node_holds(run, kind, text=span.text):
                return False
        return True
    if type(source) is ExclusionListContribution:
        if not _node_holds(subsection.children[0], IRNodeKind.INTRO, text=source.intro_text):
            return False
        for source_item, item in zip(source.items, subsection.children[1:], strict=True):
            if not _node_holds(item, IRNodeKind.ITEM, children=2):
                return False
            if not _node_holds(item.children[0], IRNodeKind.NUM, text=source_item.label_text):
                return False
            if not _node_holds(item.children[1], IRNodeKind.CONTENT, text=source_item.item_text):
                return False
        return True
    if type(source) is OperativeTableContribution:
        prose = {sibling.order: sibling.raw_text for sibling in source.prose_siblings}
        for index, child in enumerate(subsection.children):
            if index in prose:
                if not _node_holds(child, IRNodeKind.P, text=prose[index]):
                    return False
                continue
            if not _node_holds(child, IRNodeKind.TABLE, children=source.row_count):
                return False
            cell_cursor = 0
            for row_index, row in enumerate(child.children):
                expected_cells: list[OperativeTableCell] = []
                while cell_cursor < len(source.cells) and source.cells[cell_cursor].row_index == row_index:
                    expected_cells.append(source.cells[cell_cursor])
                    cell_cursor += 1
                if not _node_holds(row, IRNodeKind.ROW, children=len(expected_cells)):
                    return False
                for source_cell, cell in zip(expected_cells, row.children, strict=True):
                    kind = IRNodeKind.HEADER_CELL if source_cell.local_name == "th" else IRNodeKind.CELL
                    if not _node_holds(cell, kind, text=source_cell.raw_text):
                        return False
            if cell_cursor != len(source.cells):
                return False
        return True
    return False


def _rich_section_source_projection(source: RichSectionSource) -> dict[str, object]:
    """Explicit commitment projection of one rich section source.

    Field order and shapes are the root-bearing wire of
    ``fi.whole_work_original.section_content.v4``; a field change here is a
    versioned root successor.
    """
    frame = source.frame
    contribution = source.contribution
    if type(contribution) is InlinePreservedParagraphContribution:
        body: dict[str, object] = {
            "family_id": contribution.family_id,
            "section_eid": contribution.section_eid,
            "section_occurrence_id": contribution.section_occurrence_id,
            "paragraph_occurrence_id": contribution.paragraph_occurrence_id,
            "spans": tuple(
                {
                    "span_id": span.span_id,
                    "role": span.role,
                    "order": span.order,
                    "text": span.text,
                    "char_start": span.char_start,
                    "char_end": span.char_end,
                    "paragraph_occurrence_id": span.paragraph_occurrence_id,
                    "syntax_unit_id": span.syntax_unit_id,
                    "inline_occurrence_id": span.inline_occurrence_id,
                }
                for span in contribution.spans
            ),
            "unconsumed_sibling_occurrence_ids": contribution.unconsumed_sibling_occurrence_ids,
            "checked": contribution.checked,
        }
    elif type(contribution) is ExclusionListContribution:
        body = {
            "family_id": contribution.family_id,
            "section_eid": contribution.section_eid,
            "section_occurrence_id": contribution.section_occurrence_id,
            "subsection_occurrence_id": contribution.subsection_occurrence_id,
            "intro_occurrence_id": contribution.intro_occurrence_id,
            "intro_paragraph_occurrence_id": contribution.intro_paragraph_occurrence_id,
            "intro_text": contribution.intro_text,
            "items": tuple(
                {
                    "order": item.order,
                    "paragraph_occurrence_id": item.paragraph_occurrence_id,
                    "paragraph_eid": item.paragraph_eid,
                    "label_occurrence_id": item.label_occurrence_id,
                    "label_text": item.label_text,
                    "item_occurrence_id": item.item_occurrence_id,
                    "item_text": item.item_text,
                }
                for item in contribution.items
            ),
            "checked": contribution.checked,
        }
    elif type(contribution) is OperativeTableContribution:
        body = {
            "family_id": contribution.family_id,
            "section_eid": contribution.section_eid,
            "section_occurrence_id": contribution.section_occurrence_id,
            "table_occurrence_id": contribution.table_occurrence_id,
            "prose_siblings": tuple(
                {"order": sibling.order, "occurrence_id": sibling.occurrence_id, "raw_text": sibling.raw_text}
                for sibling in contribution.prose_siblings
            ),
            "cells": tuple(
                {
                    "row_index": cell.row_index,
                    "col_index": cell.col_index,
                    "row_occurrence_id": cell.row_occurrence_id,
                    "cell_occurrence_id": cell.cell_occurrence_id,
                    "content_occurrence_id": cell.content_occurrence_id,
                    "local_name": cell.local_name,
                    "raw_text": cell.raw_text,
                    "empty": cell.empty,
                }
                for cell in contribution.cells
            ),
            "row_count": contribution.row_count,
            "cell_count": contribution.cell_count,
            "checked": contribution.checked,
        }
    else:
        raise TypeError("rich section contribution is outside the closed family union")
    return {
        "frame": {
            "source_eid": frame.source_eid,
            "number": frame.number,
            "number_text": frame.number_text,
            "heading_text": frame.heading_text,
            "num_occurrence_id": frame.num_occurrence_id,
            "heading_occurrence_id": frame.heading_occurrence_id,
            "num_raw": frame.num_raw,
            "heading_raw": frame.heading_raw,
        },
        "subsection_label": source.subsection_label,
        "contribution": body,
    }


def _constructed_section_root_from_value(section: ConstructedOriginalSection, value: IRNode) -> str:
    """Bind the exact source subject and profile; not a LegalStateValueRoot."""
    return _constructed_section_root_from_core(section, structural_subtree_hash(value))


def _constructed_section_root_from_core(section: ConstructedOriginalSection, core: str) -> str:
    """Project a pure commitment already derived from this local value."""
    return leaf_hash("fi.whole_work_original.section_content.v4", {
        "profile_id": section.profile_id,
        "source_subject_root": section.source_subject_root,
        "revision_id": section.revision_id,
        "placement_parent_occurrence_id": section.placement_parent_occurrence_id,
        "source_order": section.source_order,
        "source": _rich_section_source_projection(section.source),
        "legal_structure_root": core,
    })


def constructed_section_root(section: ConstructedOriginalSection) -> str:
    return _constructed_section_root_from_value(section, section.section_value)


def construct_original_section(
    source: RichSectionSource,
    *,
    revision_id: str,
    parent_occurrence_id: str | None,
    source_order: int,
    source_subject_root: str,
) -> ConstructedOriginalSection:
    proposed = ConstructedOriginalSection(
        revision_id=revision_id,
        placement_parent_occurrence_id=parent_occurrence_id,
        source_order=source_order,
        source=source,
        source_subject_root=source_subject_root,
        content_root="",
    )
    return replace(proposed, content_root=constructed_section_root(proposed))


def constructed_section_species_holds(section: ConstructedOriginalSection) -> bool:
    try:
        return _constructed_section_species_holds(section)
    except AttributeError:
        return False


def _constructed_section_species_holds(section: ConstructedOriginalSection) -> bool:
    if type(section) is not ConstructedOriginalSection:
        return False
    if not all(type(value) is str for value in (
        section.revision_id, section.source_subject_root, section.content_root, section.profile_id
    )):
        return False
    if section.placement_parent_occurrence_id is not None and type(section.placement_parent_occurrence_id) is not str:
        return False
    if type(section.source_order) is not int or section.source_order < 0:
        return False
    source = section.source
    if type(source) is not RichSectionSource or type(source.frame) is not DirectSectionFrame or type(source.subsection_label) is not str:
        return False
    frame = source.frame
    if type(frame.number) is not int or not all(type(value) is str for value in (
        frame.source_eid, frame.number_text, frame.heading_text,
        frame.num_occurrence_id, frame.heading_occurrence_id, frame.num_raw, frame.heading_raw,
    )):
        return False
    return rich_source_species_holds(source.contribution)


def check_constructed_original_section(
    source: RichSectionSource,
    candidate: ConstructedOriginalSection,
    *,
    revision_id: str,
    section_occurrence_id: str,
    parent_occurrence_id: str | None,
    source_order: int,
    source_subject_root: str,
) -> bool:
    """Receive the source application without retaining its derived legal IR."""
    return _receive_constructed_original_value(
        source, candidate, revision_id=revision_id,
        section_occurrence_id=section_occurrence_id,
        parent_occurrence_id=parent_occurrence_id, source_order=source_order,
        source_subject_root=source_subject_root,
    ) is not None


def _receive_constructed_original_value(
    source: RichSectionSource,
    candidate: ConstructedOriginalSection,
    *,
    revision_id: str,
    section_occurrence_id: str,
    parent_occurrence_id: str | None,
    source_order: int,
    source_subject_root: str,
) -> tuple[IRNode, str] | None:
    """Receive the candidate directly against independently bound source."""
    if not constructed_section_species_holds(candidate):
        return None
    if (
        candidate.profile_id != FI_ORIGINAL_SECTION_LEGAL_CONTRIBUTION_V1
        or candidate.source_subject_root != source_subject_root
        or candidate.revision_id != revision_id
        or candidate.section_eid != source.frame.source_eid
        or candidate.section_occurrence_id != section_occurrence_id
        or candidate.placement_parent_occurrence_id != parent_occurrence_id
        or candidate.source_order != source_order
        or candidate.source != source
    ):
        return None
    value = candidate.section_value
    if not check_rich_section_ir(source.frame, source.subsection_label, source.contribution, value):
        return None
    core = structural_subtree_hash(value)
    return (value, core) if candidate.content_root == _constructed_section_root_from_core(candidate, core) else None
