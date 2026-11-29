"""Finland-specific XML -> IR normalization helpers.

The generic core parser intentionally collapses unknown tags to text. For
Finlex AKN, that loses operative row structure in subsection-local tables such
as court-location schedules. This wrapper preserves those tables as paragraph
rows so replay can target them deterministically.
"""

import re

import lxml.etree as etree

from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import (
    irnode_to_text,
    kind_for_tag as _kind_for_tag,
    kind_for_tag_or_diagnostic as _kind_for_tag_or_diagnostic,
)
from lawvm.xml_ingest import (
    INGEST_DROPPED_CHILD,
    INGEST_POSITIONAL_LABEL,
    INGEST_UNKNOWN_TAG,
    _UNKNOWN_TAG_CONTENT_RULE,
    _IngestSink,
    _POSITIONAL_LABEL_KINDS,
    _STRUCTURAL_TAGS,
    _TEXT_LEAF_TAGS,
    _absorb_orphaned_subsections_into_preceding_section,
    _collapse_direct_text,
    _collapse_text,
    _merge_split_numbered_paragraph_continuations,
    _node_label,
    _unknown_tag_content_node,
    _paragraph_has_num,
    _rehome_orphaned_letter_paragraphs,
    _tag,
    _xml_table_to_ir,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.helpers import (
    _norm_num_token,
    _norm_row_anchor_text,
    canonical_structural_label,
)
from lawvm.finland.profile.normalize import (
    apply_section_rules,
    apply_subsection_pre_rules,
    apply_subsection_post_rules_a,
    apply_subsection_post_rules_b,
    apply_subsection_post_rules_c,
    _apply_recover_embedded_numbered_paragraphs,
    _apply_recover_intro_labeled_paragraphs,
    _apply_nest_lettered_subparagraphs,
    _apply_nest_repeated_alpha_subparagraphs_under_alpha_parents,
    _apply_nest_repeated_digit_subparagraphs,
    _apply_fi_renest_flat_digit_item_subsections,
    _apply_fi_renest_flat_dash_item_subsections,
    _apply_fi_renest_flat_dot_item_subsections,
    _apply_hoist_trailing_wrapup_paragraph,
    _apply_split_trailing_content_only_paragraphs_into_subsections,
    _apply_fi_merge_split_intro_item_subsections,
    _apply_fi_split_inner_omission_paragraph_subsections,
    _apply_fi_split_subsection_at_numbered_list_restart,
    _apply_hoist_inline_content_omissions,
    _apply_fi_split_embedded_section_restarts,
)
from lawvm.finland.ingest_continuation_veto import fi_numbered_item_continuation_veto
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandSourceCrosswalkSink,
)

# Court-location tables occur in both authentic Finland expressions.  The
# structural shape is the authority here; the language of the cell text is
# only used to recognise this one table family.  Keeping the FI and SV token
# sets together means the FI->SV expression lane uses the same row IR and
# does not grow a Swedish-only replay resolver.
_COURT_TABLE_HEADER_TOKEN_SETS = (
    ("käräjäoikeus", "kanslia", "istunnot"),
    ("tingsrätt", "kansli", "sammanträde"),
    ("tingsrätt", "kansli", "sammanträden"),
)
_FI_EMPTY_NUMBERED_SECTION_SHELL_MERGE_RULE = "fi_empty_numbered_section_shell_merge_v1"
_INLINE_TEXT_MARKUP_TAGS = frozenset({"b", "em", "i", "span", "strong", "sub", "sup", "u"})


# _paragraph_has_introducer_signal is imported from lawvm.finland.profile.normalize above.

def _norm_anchor(text: str) -> str:
    return " ".join(text.lower().split())


def _image_block_ir(block: etree._Element, label: str | None) -> IRNode:
    """Preserve an image block as inert source-surface metadata.

    Source normalization decides whether to strip image blocks from semantic
    text. Ingest must still carry the source lane far enough for that decision
    to be witnessed.
    """
    attrs = {k.split("}")[-1]: v for k, v in block.attrib.items()}
    img = next((child for child in block if _tag(child) == "img"), None)
    if img is not None:
        for key, value in img.attrib.items():
            attrs[f"img_{key.split('}')[-1]}"] = value
    return IRNode(kind=IRNodeKind.BLOCK, label=label, attrs=attrs)


def _table_row_cells(tr_el: etree._Element) -> list[str]:
    cells: list[str] = []
    for child in tr_el:
        if _tag(child) != "td":
            continue
        cells.append(_collapse_text(child).strip())
    return cells


def _looks_like_header_row(cells: list[str]) -> bool:
    lowered = [_norm_anchor(cell) for cell in cells if cell.strip()]
    joined = " ".join(lowered)
    return any(all(token in joined for token in tokens) for tokens in _COURT_TABLE_HEADER_TOKEN_SETS)


def _inline_text_markup_tags(el: etree._Element) -> tuple[str, ...]:
    return tuple(sorted({_tag(descendant) for descendant in el.iterdescendants() if _tag(descendant) in _INLINE_TEXT_MARKUP_TAGS}))


def _source_xml_path(el: etree._Element) -> tuple[tuple[str, str], ...]:
    """Return a transient source coordinate for parser synchronization.

    Sibling coordinates are evidence used to compare the semantic lxml walk
    with the Expat walk.  They are never persisted as legal identity or
    occurrence identity.
    """

    parts: list[tuple[str, str]] = []
    current = el
    while current is not None:
        local = _tag(current)
        parent = current.getparent()
        if parent is None:
            ordinal = 0
        else:
            current_index = next(
                index for index, sibling in enumerate(parent) if sibling is current
            )
            ordinal = sum(
                1
                for sibling in list(parent)[:current_index]
                if isinstance(sibling.tag, str)
                and _tag(sibling) == local
            )
        parts.append((local, str(ordinal)))
        current = parent
    return tuple(reversed(parts))


def _attrs_with_inline_text_markup(attrs: dict[str, str], el: etree._Element) -> dict[str, object]:
    inline_tags = _inline_text_markup_tags(el)
    if not inline_tags:
        return dict(attrs)
    return {**attrs, "lawvm_source_inline_tags": inline_tags}


def _parse_table_subsection(
    el: etree._Element,
    label_postprocessor=None,
) -> IRNode | None:
    if _tag(el) != "subsection":
        return None
    content_els: list[etree._Element] = [child for child in el if _tag(child) == "content"]
    for child in el:
        if _tag(child) != "paragraph":
            continue
        nested_content = next((grandchild for grandchild in child if _tag(grandchild) == "content"), None)
        if nested_content is not None:
            content_els.append(nested_content)
    if not content_els:
        return None
    if not any(any(_tag(child) == "table" for child in content_el) for content_el in content_els):
        return None

    has_court_table_header = False
    for content_el in content_els:
        for child in content_el:
            if _tag(child) != "table":
                continue
            for tr_el in child:
                if _tag(tr_el) != "tr":
                    continue
                cells = _table_row_cells(tr_el)
                if _looks_like_header_row(cells):
                    has_court_table_header = True
                    break
            if has_court_table_header:
                break
        if has_court_table_header:
            break
    if not has_court_table_header:
        return None

    label = _node_label(el, "subsection", label_postprocessor)
    attrs = {k.split("}")[-1]: v for k, v in el.attrib.items()}

    intro_parts: list[str] = []
    paragraphs: list[IRNode] = []
    para_idx = 0

    for content_el in content_els:
        for child in content_el:
            child_tag = _tag(child)
            if _kind_for_tag(child_tag) == IRNodeKind.TABLE:
                current_anchor = ""
                current_parts: list[str] = []
                for tr_el in child:
                    if _tag(tr_el) != "tr":
                        continue
                    cells = _table_row_cells(tr_el)
                    if not any(cell.strip() for cell in cells):
                        continue
                    row_text = " ".join(cell for cell in cells if cell.strip()).strip()
                    if not row_text:
                        continue
                    first_cell = cells[0].strip() if cells else ""
                    if not paragraphs and not current_parts and _looks_like_header_row(cells):
                        intro_parts.append(row_text)
                        continue
                    if first_cell:
                        if current_parts:
                            para_idx += 1
                            paragraphs.append(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label=str(para_idx),
                                    attrs={"row_anchor": _norm_row_anchor_text(current_anchor)},
                                    children=(IRNode(kind=IRNodeKind.CONTENT, text=" ".join(current_parts).strip()),),
                                )
                            )
                        current_anchor = first_cell
                        current_parts = [row_text]
                        continue
                    if current_parts:
                        continuation = " ".join(cell for cell in cells[1:] if cell.strip()).strip()
                        if continuation:
                            current_parts.append(continuation)
                    else:
                        intro_parts.append(row_text)
                if current_parts:
                    para_idx += 1
                    paragraphs.append(
                        IRNode(
                            kind=IRNodeKind.PARAGRAPH,
                            label=str(para_idx),
                            attrs={"row_anchor": _norm_row_anchor_text(current_anchor)},
                            children=(IRNode(kind=IRNodeKind.CONTENT, text=" ".join(current_parts).strip()),),
                        )
                    )
                continue
            text = _collapse_text(child).strip()
            if text:
                intro_parts.append(text)

    if not paragraphs:
        return None

    new_children: list[IRNode] = []
    intro_text = " ".join(part for part in intro_parts if part).strip()
    if intro_text:
        new_children.append(IRNode(kind=IRNodeKind.INTRO, text=intro_text))
    new_children.extend(paragraphs)
    return IRNode(kind=IRNodeKind.SUBSECTION, label=label, attrs=attrs, children=tuple(new_children))


def _table_ir_cell_texts(row: IRNode) -> list[str]:
    if row.kind is not IRNodeKind.ROW:
        return []
    return [irnode_to_text(cell).strip() for cell in row.children if cell.kind is IRNodeKind.CELL]


def _fold_direct_court_table_section_ir(node: IRNode) -> IRNode | None:
    """Canonicalize a section whose court table is directly under ``content``.

    A few historical amendment payloads omit the ``subsection`` wrapper even
    though the table is the ordinary court-location table.  The normal table
    parser already owns this shape when the wrapper is present; this adapter
    applies the same row grammar to the wrapper-less form.  It deliberately
    admits only one recognised FI/SV court header and preserves omission
    markers, so arbitrary tables remain untouched.
    """
    if node.kind is not IRNodeKind.SECTION:
        return None
    if any(child.kind is IRNodeKind.SUBSECTION for child in node.children):
        return None
    contents = [child for child in node.children if child.kind is IRNodeKind.CONTENT]
    tables = [
        grandchild
        for content in contents
        for grandchild in content.children
        if grandchild.kind is IRNodeKind.TABLE
    ]
    if len(tables) != 1 or not contents:
        return None
    table = tables[0]
    rows = [child for child in table.children if child.kind is IRNodeKind.ROW]
    if len(rows) != len(table.children) or not rows:
        return None
    header_index = next(
        (
            index
            for index, row in enumerate(rows)
            if _looks_like_header_row(_table_ir_cell_texts(row))
        ),
        None,
    )
    if header_index is None:
        return None

    intro_parts: list[str] = []
    paragraphs: list[IRNode] = []
    current_anchor = ""
    current_parts: list[str] = []
    para_idx = 0
    for content in contents:
        if content.text and content.text.strip():
            intro_parts.append(content.text.strip())
    for index, row in enumerate(rows):
        cells = _table_ir_cell_texts(row)
        if not any(cell for cell in cells):
            continue
        row_text = " ".join(cell for cell in cells if cell).strip()
        if index == header_index:
            intro_parts.append(row_text)
            continue
        first_cell = cells[0].strip() if cells else ""
        if first_cell:
            if current_parts:
                para_idx += 1
                paragraphs.append(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label=str(para_idx),
                        attrs={"row_anchor": _norm_row_anchor_text(current_anchor)},
                        children=(IRNode(kind=IRNodeKind.CONTENT, text=" ".join(current_parts).strip()),),
                    )
                )
            current_anchor = first_cell
            current_parts = [row_text]
        elif current_parts:
            continuation = " ".join(cell for cell in cells[1:] if cell).strip()
            if continuation:
                current_parts.append(continuation)
    if current_parts:
        para_idx += 1
        paragraphs.append(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label=str(para_idx),
                attrs={"row_anchor": _norm_row_anchor_text(current_anchor)},
                children=(IRNode(kind=IRNodeKind.CONTENT, text=" ".join(current_parts).strip()),),
            )
        )
    if not paragraphs:
        return None

    trailing_markers = tuple(
        child
        for content in contents
        for child in content.children
        if child.kind is IRNodeKind.OMISSION
    )
    subsection_children: list[IRNode] = []
    intro_text = " ".join(part for part in intro_parts if part).strip()
    if intro_text:
        subsection_children.append(IRNode(kind=IRNodeKind.INTRO, text=intro_text))
    subsection_children.extend(paragraphs)
    subsection_children.extend(trailing_markers)
    subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=tuple(subsection_children),
    )
    table_content = next(
        content
        for content in contents
        if any(child.kind is IRNodeKind.TABLE for child in content.children)
    )
    folded_children = tuple(
        subsection if child is table_content else child
        for child in node.children
    )
    return IRNode(
        kind=node.kind,
        label=node.label,
        text=node.text,
        attrs=node.attrs,
        children=folded_children,
    )


# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _recover_embedded_numbered_paragraphs(children: list[IRNode]) -> list[IRNode]:
    return _apply_recover_embedded_numbered_paragraphs(children)

# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _recover_intro_labeled_paragraphs(children: list[IRNode]) -> list[IRNode]:
    return _apply_recover_intro_labeled_paragraphs(children)

# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _nest_lettered_subparagraphs(children: list[IRNode]) -> list[IRNode]:
    return _apply_nest_lettered_subparagraphs(children)

# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _nest_repeated_alpha_subparagraphs_under_alpha_parents(children: list[IRNode]) -> list[IRNode]:
    return _apply_nest_repeated_alpha_subparagraphs_under_alpha_parents(children)

# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _nest_repeated_digit_subparagraphs(children: list[IRNode]) -> list[IRNode]:
    return _apply_nest_repeated_digit_subparagraphs(children)

# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _fi_renest_flat_digit_item_subsections(children: list[IRNode]) -> list[IRNode]:
    return _apply_fi_renest_flat_digit_item_subsections(children)

# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _fi_renest_flat_dash_item_subsections(children: list[IRNode]) -> list[IRNode]:
    return _apply_fi_renest_flat_dash_item_subsections(children)

# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _fi_renest_flat_dot_item_subsections(children: list[IRNode]) -> list[IRNode]:
    return _apply_fi_renest_flat_dot_item_subsections(children)

# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _hoist_trailing_wrapup_paragraph(children: list[IRNode]) -> list[IRNode]:
    return _apply_hoist_trailing_wrapup_paragraph(children)

# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _split_trailing_content_only_paragraphs_into_subsections(children: list[IRNode]) -> list[IRNode]:
    return _apply_split_trailing_content_only_paragraphs_into_subsections(children)

# _subsection_leaf_text is imported from lawvm.finland.profile.normalize above.

# _subsection_has_structured_children is imported from lawvm.finland.profile.normalize above.

# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _fi_merge_split_intro_item_subsections(children: list[IRNode]) -> list[IRNode]:
    return _apply_fi_merge_split_intro_item_subsections(children)

# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _fi_split_inner_omission_paragraph_subsections(children: list[IRNode]) -> list[IRNode]:
    return _apply_fi_split_inner_omission_paragraph_subsections(children)

# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _fi_split_subsection_at_numbered_list_restart(children: list[IRNode]) -> list[IRNode]:
    return _apply_fi_split_subsection_at_numbered_list_restart(children)

# Backward-compat re-export: calls the registry implementation in profile.normalize.
def _hoist_inline_content_omissions(children: list[IRNode]) -> list[IRNode]:
    return _apply_hoist_inline_content_omissions(children)


def _is_empty_numbered_section_shell(section: IRNode) -> bool:
    if section.kind is not IRNodeKind.SECTION or section.label is None:
        return False
    return all(child.kind is IRNodeKind.NUM for child in section.children)


def _is_unlabeled_heading_section(section: IRNode) -> bool:
    if section.kind is not IRNodeKind.SECTION or section.label is not None:
        return False
    return any(child.kind is IRNodeKind.HEADING and irnode_to_text(child).strip() for child in section.children)


def _merge_unlabeled_heading_sections_into_empty_numbered_shells(children: list[IRNode]) -> list[IRNode]:
    """Merge Finlex split section shells with their following unlabeled body.

    Some source XML encodes a numbered section as ``<section><num>11 §</num></section>``
    followed by a sibling section that contains the heading and substantive
    content but no ``num``.  The empty numbered shell authorizes the legal
    identity; the following unlabeled section supplies the body.
    """
    merged: list[IRNode] = []
    for child in children:
        if merged and _is_empty_numbered_section_shell(merged[-1]) and _is_unlabeled_heading_section(child):
            prev = merged[-1]
            attrs = dict(prev.attrs)
            attrs["lawvm_source_normalization_rule"] = _FI_EMPTY_NUMBERED_SECTION_SHELL_MERGE_RULE
            merged[-1] = IRNode(
                kind=prev.kind,
                label=prev.label,
                text=prev.text,
                attrs=attrs,
                children=prev.children + child.children,
            )
            continue
        merged.append(child)
    return merged

def fi_xml_to_ir_node(
    el: etree._Element,
    label_postprocessor=None,
    sink: _IngestSink | None = None,
    _structural_path: tuple[tuple[str, str], ...] = (),
    *,
    preserve_positional_label_witness: bool = False,
    source_crosswalk_sink: FinlandSourceCrosswalkSink | None = None,
) -> IRNode:
    """Parse one FI XML node into IR.

    Positional labels assigned while recovering an unlabeled source child are
    useful evidence for the paired-expression normalization profile, but they
    are not native legal identity.  Keep that witness opt-in so the normal
    Finlex path remains byte-for-byte stable for semantic identity consumers.
    """
    special = _parse_table_subsection(el, label_postprocessor)
    if special is not None:
        return special

    tag_str = _tag(el)
    tag, root_unknown_tag = _kind_for_tag_or_diagnostic(tag_str)
    label = _node_label(el, tag_str, label_postprocessor)
    attrs = {k.split("}")[-1]: v for k, v in el.attrib.items()}
    if root_unknown_tag is not None:
        # Keep unknown roots typed as neutral content rather than smuggling the
        # raw XML tag through ``IRNode.kind``. Defer the kind substitution
        # until the final constructor so known descendants still parse as
        # ordinary structural IR children.
        if sink is not None:
            sink.emit(
                INGEST_UNKNOWN_TAG,
                "source_pathology",
                tag=tag_str,
                message=root_unknown_tag.message,
                snippet=_collapse_text(el)[:400],
            )
        attrs = {
            **attrs,
            "lawvm_source_unknown_tag": tag_str,
            "lawvm_source_normalization_rule": _UNKNOWN_TAG_CONTENT_RULE,
        }
    structural_path = _structural_path
    if tag_str in {"part", "chapter", "section", "subsection"} and label:
        structural_path = structural_path + (
            (
                tag_str,
                canonical_structural_label(tag_str, _norm_num_token(str(label))),
            ),
        )

    # Note: item-style subsection reclassification (subsection with N) num and
    # letter-labeled paragraph children → paragraph/subparagraph) was moved to
    # the explicit source normalization phase in source_normalize.py.
    # fi_xml_to_ir_node is now a raw structural parse only.

    if tag == IRNodeKind.HCONTAINER and attrs.get("name") == "omission":
        # Pro Q1 architectural decision: omission is a payload-surface marker,
        # NOT a replay operation.  An <hcontainer name="omission"/> (or
        # <p class="omission"/>) in an amendment source XML means "this portion
        # of the existing law is elided from this source artifact — the content
        # still exists."  The omission node is preserved as IRNodeKind.OMISSION
        # metadata so that downstream merge functions can correctly fill the
        # elided slots from the prior-law snapshot.  It does NOT by itself blank
        # the semantic IR.  For oracle comparison, divergences caused by
        # omission-elision encoding (e.g. Finlex's positional-slot reuse for
        # new subsections) are handled in the oracle dedup layer
        # (_dedup_versioned_children in tools/section_keys.py).
        return IRNode(kind=IRNodeKind.OMISSION, label=label, attrs=attrs)

    if tag == IRNodeKind.BLOCK and attrs.get("name") == "image":
        return _image_block_ir(el, label)

    if tag in _TEXT_LEAF_TAGS:
        # Preserve <table> children structurally inside text-leaf elements.
        # Preserve image blocks as inert source-surface children so explicit
        # source normalization can strip them with an owned witness.
        has_table = any(_tag(child) == "table" for child in el)
        has_image_block = any(
            _tag(child) == "block" and child.get("name") == "image"
            for child in el
        )
        omission_children: list[IRNode] = []

        if has_table or has_image_block:
            text_parts: list[str] = []
            table_children: list[IRNode] = []
            for child in el:
                child_tag = _tag(child)
                child_attrs = {k.split("}")[-1]: v for k, v in child.attrib.items()}

                child_kind = _kind_for_tag(child_tag)
                if child_kind == IRNodeKind.TABLE:
                    # Table becomes a structured child; its text is NOT also added
                    # to text_parts to avoid duplication in irnode_to_text().
                    table_children.append(_xml_table_to_ir(child))
                elif child_kind == IRNodeKind.BLOCK and child_attrs.get("name") == "image":
                    table_children.append(_image_block_ir(child, _node_label(child, child_tag, label_postprocessor)))
                elif child_kind == IRNodeKind.P and child_attrs.get("class") == "omission":
                    omission_children.append(IRNode(kind=IRNodeKind.OMISSION, attrs=child_attrs))
                elif child_kind == IRNodeKind.HCONTAINER and child_attrs.get("name") == "omission":
                    omission_children.append(IRNode(kind=IRNodeKind.OMISSION, attrs=child_attrs))
                else:
                    ct = _collapse_text(child).strip()
                    if ct:
                        text_parts.append(ct)
            if el.text and el.text.strip():
                text_parts.insert(0, el.text.strip())
            return IRNode(
                kind=tag,
                label=label,
                text=" ".join(text_parts),
                attrs=attrs,
                children=tuple(table_children + omission_children),
            )
        for child in el:
            child_tag = _tag(child)
            child_attrs = {k.split("}")[-1]: v for k, v in child.attrib.items()}
            child_kind = _kind_for_tag(child_tag)
            if child_kind == IRNodeKind.P and child_attrs.get("class") == "omission":
                omission_children.append(IRNode(kind=IRNodeKind.OMISSION, attrs=child_attrs))
            elif child_kind == IRNodeKind.HCONTAINER and child_attrs.get("name") == "omission":
                omission_children.append(IRNode(kind=IRNodeKind.OMISSION, attrs=child_attrs))
        return IRNode(
            kind=tag,
            label=label,
            text=_collapse_text(el),
            attrs=_attrs_with_inline_text_markup(attrs, el),
            children=tuple(omission_children),
        )

    if tag == IRNodeKind.TABLE:
        return _xml_table_to_ir(el)

    children: list[IRNode] = []
    for child in el:
        child_tag = _tag(child)
        child_kind, child_unknown_tag = _kind_for_tag_or_diagnostic(child_tag)
        if child_kind == IRNodeKind.TABLE:
            children.append(_xml_table_to_ir(child))
            if sink is not None:
                sink.coverage.record_owned()
        elif child_kind in _STRUCTURAL_TAGS or child_kind in _TEXT_LEAF_TAGS:
            children.append(
                fi_xml_to_ir_node(
                    child,
                    label_postprocessor,
                    sink,
                    structural_path,
                    preserve_positional_label_witness=preserve_positional_label_witness,
                    source_crosswalk_sink=source_crosswalk_sink,
                )
            )
            if sink is not None:
                sink.coverage.record_owned()
        else:
            text = _collapse_text(child)
            if child_unknown_tag is not None and sink is not None:
                sink.emit(
                    INGEST_UNKNOWN_TAG,
                    "source_pathology",
                    tag=child_tag,
                    message=child_unknown_tag.message,
                    snippet=text[:400],
                )
            if text:
                if child_kind is None:
                    children.append(_unknown_tag_content_node(child_tag, text))
                else:
                    children.append(IRNode(kind=child_kind, text=text))
                if sink is not None:
                    sink.coverage.record_owned()
            elif sink is not None:
                # Production-path twin of the rank-7 site in xml_to_ir_node: an
                # unknown childless element whose text collapsed to '' was
                # previously dropped here with no record. Witness it as a dropped
                # source unit (and the unknown tag, if mapping is missing) so the
                # coverage account stops silently understating the source.
                sink.coverage.record_dropped()
                sink.emit(
                    INGEST_DROPPED_CHILD,
                    "source_pathology",
                    tag=child_tag,
                    parent_tag=tag_str,
                    snippet=_collapse_text(child)[:400],
                )

    if tag in _STRUCTURAL_TAGS:
        if tag in (IRNodeKind.BODY, IRNodeKind.CHAPTER, IRNodeKind.PART, IRNodeKind.HCONTAINER):
            children = _absorb_orphaned_subsections_into_preceding_section(children, sink)
            children = _apply_fi_split_embedded_section_restarts(children)
            children = _merge_unlabeled_heading_sections_into_empty_numbered_shells(children)
        if tag == IRNodeKind.SECTION:
            children = apply_section_rules(children)
        if tag == IRNodeKind.SUBSECTION:
            # Recover labels encoded in <intro> text BEFORE the positional counter
            # runs, so intro-labeled paragraphs get the correct explicit label and
            # the counter does not assign them a wrong ordinal.
            children = apply_subsection_pre_rules(children)
        counters: dict[str | IRNodeKind, int] = {}
        for i, child in enumerate(children):
            if child.label is None and child.kind in _POSITIONAL_LABEL_KINDS:
                counters[child.kind] = counters.get(child.kind, 0) + 1
                assigned = str(counters[child.kind])
                if sink is not None:
                    sink.emit(
                        INGEST_POSITIONAL_LABEL,
                        "recovery",
                        node_kind=child.kind.value,
                        assigned_label=assigned,
                        parent_tag=tag_str,
                        section_address="/".join(
                            f"{kind_name}:{path_label}"
                            for kind_name, path_label in structural_path
                        ),
                        snippet=irnode_to_text(child)[:400],
                    )
                child_attrs = dict(child.attrs)
                if preserve_positional_label_witness:
                    child_attrs["lawvm_source_positional_label"] = assigned
                children[i] = IRNode(
                    kind=child.kind,
                    label=assigned,
                    text=child.text,
                    attrs=child_attrs,
                    children=child.children,
                )
        if tag == IRNodeKind.SUBSECTION:
            children = apply_subsection_post_rules_a(children)
            children = _merge_split_numbered_paragraph_continuations(
                children, sink, fi_numbered_item_continuation_veto
            )
            children = apply_subsection_post_rules_b(children)
            children = _rehome_orphaned_letter_paragraphs(children, sink)
            children = apply_subsection_post_rules_c(children)

    node = IRNode(
        kind=tag if tag is not None else IRNodeKind.CONTENT,
        label=label,
        text=(
            ""
            if tag in _STRUCTURAL_TAGS
            else (
                _collapse_direct_text(el)
                if root_unknown_tag is not None and children
                else _collapse_text(el)
            )
        ),
        attrs=attrs,
        children=tuple(children),
    )
    folded_direct_table = _fold_direct_court_table_section_ir(node)
    final_node = folded_direct_table if folded_direct_table is not None else node
    if source_crosswalk_sink is not None:
        source_crosswalk_sink.observe_node(
            source_local_name=tag_str,
            source_label=label or "",
            node=final_node,
            parser_structural_path=structural_path,
            source_xml_path=_source_xml_path(el),
        )
    return final_node


def detect_unnumbered_paragraph_peers(
    subsection: IRNode,
    section_address: str,
) -> list[tuple[str, str, str, str]]:
    """Detect unnumbered paragraph peers in a subsection.

    Finnish legal ontology disallows unnumbered paragraph siblings of numbered
    paragraphs. This function detects the pattern and returns a list of
    violations.

    Args:
        subsection: An IRNode of kind SUBSECTION
        section_address: The address of the parent section (e.g. "chapter:1/section:3")

    Returns:
        A list of tuples: (eId, para_intro_text, preceding_numbered_eIds, following_numbered_eIds)
        Each tuple describes one unnumbered peer.
    """
    if subsection.kind != IRNodeKind.SUBSECTION:
        return []

    # Collect paragraphs and check for unnumbered peers
    paragraphs = [c for c in subsection.children if c.kind == IRNodeKind.PARAGRAPH]
    if not paragraphs:
        return []

    # Check if there are any numbered paragraphs
    numbered_paras = [p for p in paragraphs if _paragraph_has_num(p)]
    if not numbered_paras:
        # All unnumbered or no paragraphs — not a violation
        return []

    violations: list[tuple[str, str, str, str]] = []
    for i, para in enumerate(paragraphs):
        if _paragraph_has_num(para):
            continue
        # This paragraph has no <num> but there are numbered siblings
        eId = para.attrs.get("eId", "")
        intro_text = ""
        intro_child = next((c for c in para.children if c.kind == IRNodeKind.INTRO), None)
        if intro_child:
            intro_text = (intro_child.text or "").strip()[:80]
        else:
            intro_text = (para.text or "").strip()[:80]

        # Find preceding and following numbered eIds
        preceding_nums = [
            p.attrs.get("eId", "") for p in paragraphs[:i] if _paragraph_has_num(p)
        ]
        following_nums = [
            p.attrs.get("eId", "") for p in paragraphs[i + 1 :] if _paragraph_has_num(p)
        ]
        preceding_str = ",".join(preceding_nums) if preceding_nums else ""
        following_str = ",".join(following_nums) if following_nums else ""

        violations.append((eId, intro_text, preceding_str, following_str))

    return violations


def detect_label_eid_divergence(
    subsection: IRNode,
    section_address: str,
) -> list[tuple[str, str]]:
    """Detect label/eId mismatches in paragraph children of a subsection.

    When a paragraph's label (e.g., "2") doesn't match the numeric suffix of its eId
    (e.g., eId ends in "...para_3"), this indicates potential content loss or
    reordering in the source.

    Args:
        subsection: An IRNode of kind SUBSECTION
        section_address: The address of the parent section

    Returns:
        A list of tuples: (label, eId)
        Each tuple describes one mismatched paragraph.
    """
    if subsection.kind != IRNodeKind.SUBSECTION:
        return []

    paragraphs = [c for c in subsection.children if c.kind == IRNodeKind.PARAGRAPH]
    divergences: list[tuple[str, str]] = []

    for para in paragraphs:
        if para.label is None:
            continue
        eId = para.attrs.get("eId", "")
        if not eId:
            continue
        # Extract the trailing numeric part of the eId (e.g., "3" from "...para_3")
        # Handle forms like para_2, para_2_2, para_2v20211030, etc.
        match = re.search(r"__para_(\d+)", eId)
        if not match:
            continue
        eId_num = match.group(1)
        label_normalized = _norm_num_token(str(para.label))
        # For comparison, extract just the numeric part of the label
        label_match = re.match(r"(\d+)", label_normalized)
        if not label_match:
            continue
        label_num = label_match.group(1)

        if label_num != eId_num:
            divergences.append((str(para.label), eId))

    return divergences


__all__ = ["fi_xml_to_ir_node", "detect_unnumbered_paragraph_peers", "detect_label_eid_divergence"]
