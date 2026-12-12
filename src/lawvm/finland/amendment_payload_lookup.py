"""Locate Finnish amendment payloads in the source expression.

This module owns the XML-to-IR boundary for selecting the amendment body
surface used by compile-group elaboration. It is deliberately separate from
``grafter.py`` so compile-group code can depend on payload lookup without
depending on the replay driver.
The composed clause also supplies typed instructions for inline attachments.
"""

import copy
import re
from collections import Counter
from dataclasses import dataclass, replace
from enum import StrEnum
from hashlib import sha256
from typing import cast

import lxml.etree as etree

from lawvm.core import tree_ops as _tops
from lawvm.core.akn_projection import AKN_NS
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, StructuralAction
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.payload_surface import TargetUnitKind
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.apply_ir_ops import _relabel_subsection_ir
from lawvm.finland.constraints import _find_muutos_node
from lawvm.finland.johtolause.dotted_coordinate import DottedProvisionCoordinate
from lawvm.finland.helpers import (
    _fi_label_postprocessor,
    _is_omission_ir,
    _norm_num_token,
    _roman_label_to_arabic,
)
from lawvm.finland.metadata import (
    FinlandEnactingBlockBinding,
    FinlandEnactingBlockRole,
    FinlandOperativeClauseSelection,
    _metadata_source_xml_path,
)
from lawvm.finland.parser_denominator_receiving import (
    FinlandParserDenominatorParseFacts,
    FinlandParserDenominatorSelectionFact,
)
from lawvm.finland.parser_denominator_receiving_check import (
    FinlandParserDenominatorReceivingAgreement,
    composed_clause_block_texts,
)
from lawvm.finland.source_language import TargetVersionLanguage, source_expression_language
from lawvm.finland.source_pathology import (
    SECTIONLESS_BODY_ROOT_PAYLOAD_ATTR,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandSourceOccurrenceError,
    FinlandSourceXmlPhysicalSpan,
    extract_xml_physical_spans,
)
from lawvm.finland.xml_ir import fi_xml_to_ir_node

_PAYLOAD_NORMALIZATION_RULE_ATTR = "lawvm_payload_normalization_rule"
_UNLABELED_ADJACENT_SECTION_CONTINUATION_RULE_ID = (
    "ELAB.UNLABELED_ADJACENT_SECTION_CONTINUATION"
)
_WRAPPER_ORPHAN_SUBSECTION_CONTINUATION_RULE_ID = (
    "ELAB.WRAPPER_ORPHAN_SUBSECTION_CONTINUATION"
)
_SUBSECTION_INTRO_NUMERIC_LABEL_RE = re.compile(r"^(\d+)\.\s")
_PAYLOAD_SUFFIX_SECTION_RE = re.compile(r"(\d+)([a-z])", flags=re.I)
FLAT_DOTTED_BODY_PAYLOAD_RULE_ID = "fi.finlex.flat_dotted_body_payload.v1"
_FLAT_HEADING_LABEL_RE = compile_classifier_regex(
    r"^\s*(?P<label>\d{1,4})\.\s+",
    flags=re.UNICODE,
    classifier_id="fi.finlex.flat_dotted_body_payload.heading",
)


@dataclass(frozen=True, slots=True)
class _FlatDottedBodyRow:
    """One source row in a sectionless dotted payload wrapper."""

    kind: str
    coordinate: DottedProvisionCoordinate | None = None
    heading_label: str = ""
    text: str = ""


def _payload_element_text(element: etree._Element) -> str:
    return " ".join("".join(str(fragment) for fragment in element.itertext()).split())


def _flat_dotted_coordinate_prefix(
    text: str,
) -> tuple[DottedProvisionCoordinate, int] | None:
    """Scan one bounded dotted label and return its coordinate and end.

    The flat-body family is source syntax, not a general-purpose regex
    language.  A bounded scanner keeps the coordinate grammar explicit and
    avoids introducing a nested-repeat classifier into a hot source path.
    """

    position = len(text) - len(text.lstrip())
    parts: list[int] = []
    while len(parts) < 6:
        start = position
        while position < len(text) and "0" <= text[position] <= "9":
            position += 1
        if position == start or position - start > 4:
            return None
        parts.append(int(text[start:position]))
        if position >= len(text) or text[position] != ".":
            return None
        position += 1
        if position < len(text) and "0" <= text[position] <= "9":
            continue
        if len(parts) < 2 or position >= len(text) or not text[position].isspace():
            return None
        try:
            coordinate = DottedProvisionCoordinate(tuple(parts))
        except ValueError:
            return None
        return coordinate, position
    return None


def _flat_dotted_coordinate(text: str) -> DottedProvisionCoordinate | None:
    parsed = _flat_dotted_coordinate_prefix(text)
    return None if parsed is None else parsed[0]


def _flat_heading_label(text: str) -> str:
    match = _FLAT_HEADING_LABEL_RE.match(text)
    return "" if match is None else match.group("label")


def _flat_dotted_rows(wrapper: etree._Element) -> tuple[_FlatDottedBodyRow, ...]:
    content_children = [child for child in wrapper if _tag(child) == "content"]
    if len(content_children) != 1:
        return ()
    rows: list[_FlatDottedBodyRow] = []
    for child in content_children[0]:
        if _tag(child) != "p":
            continue
        if child.get("class") == "omission":
            rows.append(_FlatDottedBodyRow(kind="omission"))
            continue
        text = _payload_element_text(child)
        if not text:
            continue
        heading = _flat_heading_label(text)
        coordinate = _flat_dotted_coordinate(text)
        if heading and coordinate is None:
            rows.append(_FlatDottedBodyRow(kind="heading", heading_label=heading, text=text))
        elif coordinate is not None:
            parsed = _flat_dotted_coordinate_prefix(text)
            body_text = text[parsed[1] :].strip() if parsed is not None else text
            rows.append(
                _FlatDottedBodyRow(
                    kind="paragraph",
                    coordinate=coordinate,
                    text=body_text,
                )
            )
    return tuple(rows)


def _flat_target_coordinate(
    address: LegalAddress,
    *,
    section_label: str,
) -> DottedProvisionCoordinate | None:
    section_matches = [
        index
        for index, (kind, label) in enumerate(address.path)
        if kind == "section" and _norm_num_token(label) == _norm_num_token(section_label)
    ]
    if len(section_matches) != 1:
        return None
    suffix = address.path[section_matches[0] + 1 :]
    expected_kinds = ("subsection", "item", "subitem")
    if not suffix or len(suffix) > len(expected_kinds):
        return None
    if tuple(kind for kind, _label in suffix) != expected_kinds[: len(suffix)]:
        return None
    try:
        parts = tuple(int(_norm_num_token(label)) for _kind, label in suffix)
    except ValueError:
        return None
    if any(part < 1 for part in parts):
        return None
    return DottedProvisionCoordinate(parts)


def _tag(el: etree._Element) -> str:
    return str(el.tag).split("}")[-1]


def _subsection_intro_numeric_label_ir(sub_ir: IRNode) -> str | None:
    for child in sub_ir.children:
        if child.kind not in {IRNodeKind.INTRO, IRNodeKind.CONTENT}:
            continue
        text = (child.text or "").strip()
        m = _SUBSECTION_INTRO_NUMERIC_LABEL_RE.match(text)
        if m is not None and int(m.group(1)) > 1:
            return m.group(1)
    return None


def _relabel_sparse_omission_subsections_from_intro_ir(node: IRNode) -> IRNode:
    if not node.children:
        return node

    changed = False
    new_children: list[IRNode] = []
    for child in node.children:
        if child.children:
            relabelled = _relabel_sparse_omission_subsections_from_intro_ir(child)
            if relabelled is not child:
                changed = True
            new_children.append(relabelled)
        else:
            new_children.append(child)

    if node.kind is IRNodeKind.SECTION:
        seen_prior_omission = False
        seen_labels = {
            child.label
            for child in new_children
            if child.kind is IRNodeKind.SUBSECTION and child.label
        }
        adjusted_children: list[IRNode] = []
        for child in new_children:
            if _is_omission_ir(child):
                seen_prior_omission = True
                adjusted_children.append(child)
                continue
            if seen_prior_omission and child.kind is IRNodeKind.SUBSECTION and (child.label or "").isdigit():
                intro_label = _subsection_intro_numeric_label_ir(child)
                if intro_label is not None and intro_label != child.label and intro_label not in seen_labels:
                    seen_labels.discard(child.label)
                    child = _relabel_subsection_ir(child, intro_label)
                    seen_labels.add(intro_label)
                    changed = True
            adjusted_children.append(child)
        new_children = adjusted_children

    if not changed:
        return node
    return _tops._with_children(node, new_children)


def _subsection_with_flat_text_ir(sub_ir: IRNode, flat_text: str) -> IRNode:
    content_child = IRNode(kind=IRNodeKind.CONTENT, text=flat_text.strip())
    return IRNode(
        kind=sub_ir.kind,
        label=sub_ir.label,
        text=sub_ir.text,
        attrs=dict(sub_ir.attrs),
        children=(content_child,),
    )


def _embedded_letter_suffix_section_ir(
    sec_el: etree._Element,
    *,
    target_unit_kind: str,
    target_norm: str,
    preserve_positional_label_witness: bool = False,
) -> IRNode | None:
    if target_unit_kind != "section":
        return None
    num_el = sec_el.find("{*}num")
    base_norm = _norm_num_token(num_el.text if num_el is not None and num_el.text else "")
    if not base_norm or not base_norm.isdigit():
        return None

    subsections = sec_el.findall("./{*}subsection")
    if len(subsections) < 2:
        return None

    first_text = " ".join("".join(str(_t) for _t in subsections[0].itertext()).split())
    m = re.search(rf"\b{re.escape(base_norm)}\s*([a-z])\s*§\s*$", first_text, flags=re.I)
    if not m:
        return None

    suffix = m.group(1).lower()
    embedded_label = f"{base_norm}{suffix}"
    if target_norm not in {base_norm, embedded_label}:
        return None

    if target_norm == base_norm:
        # lxml elements are mutable and may be re-parented by the parser, so
        # clone the source subsection before handing it to the IR converter.
        first_sub_ir = fi_xml_to_ir_node(
            copy.deepcopy(subsections[0]),
            _fi_label_postprocessor,
            preserve_positional_label_witness=preserve_positional_label_witness,
        )
        trimmed_text = re.sub(
            rf"\s*{re.escape(base_norm)}\s*{re.escape(suffix)}\s*§\s*$",
            "",
            " ".join(irnode_to_text(first_sub_ir).split()),
            flags=re.I,
        ).strip()
        clean_first = _subsection_with_flat_text_ir(first_sub_ir, trimmed_text)
        num_text = (num_el.text or "").strip() if num_el is not None and num_el.text else f"{base_norm} §"
        return IRNode(
            kind=IRNodeKind.SECTION,
            label=base_norm,
            children=(IRNode(kind=IRNodeKind.NUM, text=num_text), clean_first),
        )

    embedded_subs = [
        # Same XML detachment boundary as above: each subsection is cloned before
        # conversion so the original subtree stays untouched.
        fi_xml_to_ir_node(
            copy.deepcopy(sub),
            _fi_label_postprocessor,
            preserve_positional_label_witness=preserve_positional_label_witness,
        )
        for sub in subsections[1:]
    ]
    if not embedded_subs:
        return None
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=embedded_label,
        children=(IRNode(kind=IRNodeKind.NUM, text=f"{base_norm} {suffix} §"), *embedded_subs),
    )


def _has_direct_num_or_heading(el: etree._Element) -> bool:
    for child in el:
        if _tag(child) in {"num", "heading"}:
            return True
    return False


def _with_payload_normalization_rule(node: IRNode, rule_id: str) -> IRNode:
    existing = (node.attrs[_PAYLOAD_NORMALIZATION_RULE_ATTR] if _PAYLOAD_NORMALIZATION_RULE_ATTR in node.attrs else ())
    rules = (
        tuple(existing)
        if isinstance(existing, tuple)
        else ((str(existing),) if existing else ())
    )
    return IRNode(
        kind=node.kind,
        label=node.label,
        text=node.text,
        attrs={
            **dict(node.attrs),
            _PAYLOAD_NORMALIZATION_RULE_ATTR: tuple(dict.fromkeys((*rules, rule_id))),
        },
        children=node.children,
    )


def _next_numeric_subsection_label(children: list[IRNode]) -> str | None:
    numeric_labels = [
        int(child.label)
        for child in children
        if child.kind is IRNodeKind.SUBSECTION and child.label and child.label.isdigit()
    ]
    if not numeric_labels:
        return None
    return str(max(numeric_labels) + 1)


def _renumber_ir_node(node: IRNode, label: str) -> IRNode:
    return IRNode(
        kind=node.kind,
        label=label,
        text=node.text,
        attrs=dict(node.attrs),
        children=node.children,
    )


def _split_unlabeled_continuation_subsection(
    continuation: IRNode,
    *,
    first_label: str,
) -> tuple[IRNode, ...]:
    if not continuation.children:
        return (_renumber_ir_node(continuation, first_label),)

    split_children: list[IRNode] = []
    suffix_children: list[IRNode] = []
    reached_suffix = False
    for child in continuation.children:
        if child.kind is IRNodeKind.WRAP_UP:
            reached_suffix = True
        if reached_suffix:
            suffix_children.append(child)
        else:
            split_children.append(child)

    if not suffix_children:
        return (_renumber_ir_node(continuation, first_label),)

    body_subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label=first_label,
        text=continuation.text,
        attrs=dict(continuation.attrs),
        children=tuple(split_children),
    )
    wrap_up_subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label=str(int(first_label) + 1),
        text=continuation.text or "",
        attrs=dict(continuation.attrs),
        children=tuple(suffix_children),
    )
    return (body_subsection, wrap_up_subsection)


def _merge_unlabeled_adjacent_section_continuation_ir(
    muutos_sec: etree._Element,
    muutos_ir: IRNode,
    *,
    target_unit_kind: str,
) -> IRNode:
    """Attach a following unlabeled source section as continuation payload.

    Historical Finlex amendment XML sometimes splits one legal section across
    adjacent ``<section>`` siblings: the first has ``<num>N §</num>`` and a
    substantive body, while the next has no ``num`` or heading and contains the
    continuation prose/list for that same section.  The unlabeled sibling has no
    independent legal identity, so keeping it outside the selected payload drops
    source-owned text.
    """
    if (
        target_unit_kind != "section"
        or muutos_ir.kind is not IRNodeKind.SECTION
        or not muutos_ir.label
    ):
        return muutos_ir

    next_el = muutos_sec.getnext()
    if next_el is None or _tag(next_el) != "section" or _has_direct_num_or_heading(next_el):
        return muutos_ir

    next_ir = fi_xml_to_ir_node(copy.deepcopy(next_el), _fi_label_postprocessor)
    continuation_subsections = [
        child for child in next_ir.children if child.kind is IRNodeKind.SUBSECTION
    ]
    if (
        next_ir.label is not None
        or len(continuation_subsections) != 1
        or any(child.kind in {IRNodeKind.NUM, IRNodeKind.HEADING} for child in next_ir.children)
    ):
        return muutos_ir

    children = list(muutos_ir.children)
    next_label = _next_numeric_subsection_label(children)
    if next_label is None:
        return muutos_ir

    continuation = continuation_subsections[0]
    continuation_children = _split_unlabeled_continuation_subsection(
        continuation,
        first_label=next_label,
    )
    merged = IRNode(
        kind=muutos_ir.kind,
        label=muutos_ir.label,
        text=muutos_ir.text,
        attrs=dict(muutos_ir.attrs),
        children=(*children, *continuation_children),
    )
    return _with_payload_normalization_rule(
        merged,
        _UNLABELED_ADJACENT_SECTION_CONTINUATION_RULE_ID,
    )


def _section_with_following_orphan_subsections(
    muutos_sec: etree._Element,
) -> tuple[etree._Element, bool]:
    """Clone a section with immediately following wrapper-level subsections.

    Historical Finlex amendment bodies sometimes encode continuation payloads
    for one printed section as sibling ``subsection`` elements under the wrapper
    instead of children of that section. The siblings remain source-owned by the
    preceding section until the next non-subsection sibling starts a new unit.
    """
    orphan_subsections: list[etree._Element] = []
    sibling = muutos_sec.getnext()
    while sibling is not None and _tag(sibling) == "subsection":
        orphan_subsections.append(sibling)
        sibling = sibling.getnext()
    if not orphan_subsections:
        return muutos_sec, False

    cloned = copy.deepcopy(muutos_sec)
    for orphan in orphan_subsections:
        cloned.append(copy.deepcopy(orphan))
    return cloned, True


def _find_muutos_ir(
    muutos_tree: etree._Element,
    target_unit_kind: str,
    target_norm: str,
    target_chapter: str | None = None,
    target_part: str | None = None,
    *,
    preserve_positional_label_witness: bool = False,
) -> tuple[IRNode | None, IRNode | None]:
    """Find amendment section and preceding cross-heading as IRNodes.

    Returns (muutos_ir, cross_ir). Encapsulates all lxml-to-IRNode conversion
    for amendment section lookup.
    """
    muutos_sec = _find_muutos_node(
        muutos_tree,
        cast(TargetUnitKind, target_unit_kind),
        target_norm,
        target_chapter,
        target_part,
    )
    if muutos_sec is None:
        return None, None
    return _payload_ir_from_muutos_node(
        muutos_sec,
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
        preserve_positional_label_witness=preserve_positional_label_witness,
    )


def _payload_ir_from_muutos_node(
    muutos_sec: etree._Element,
    *,
    target_unit_kind: str,
    target_norm: str,
    preserve_positional_label_witness: bool = False,
) -> tuple[IRNode | None, IRNode | None]:
    """Convert one selected amendment-body XML node into payload/cross-heading IR."""

    muutos_ir = _embedded_letter_suffix_section_ir(
        muutos_sec,
        target_unit_kind=str(target_unit_kind),
        target_norm=target_norm,
        preserve_positional_label_witness=preserve_positional_label_witness,
    )
    if muutos_ir is None:
        payload_el, attached_orphan_subsections = (
            _section_with_following_orphan_subsections(muutos_sec)
            if _tag(muutos_sec) == "section"
            else (muutos_sec, False)
        )
        muutos_ir = fi_xml_to_ir_node(
            payload_el,
            _fi_label_postprocessor,
            preserve_positional_label_witness=preserve_positional_label_witness,
        )
        if attached_orphan_subsections:
            muutos_ir = _with_payload_normalization_rule(
                muutos_ir,
                _WRAPPER_ORPHAN_SUBSECTION_CONTINUATION_RULE_ID,
            )
        muutos_ir = _merge_unlabeled_adjacent_section_continuation_ir(
            muutos_sec,
            muutos_ir,
            target_unit_kind=str(target_unit_kind),
        )
        muutos_ir = _relabel_sparse_omission_subsections_from_intro_ir(muutos_ir)
        # If this chapter is wrapped in a <part> element in the amendment body,
        # record the part label as a routing hint for multi-part statutes.
        if muutos_ir is not None and muutos_ir.kind is IRNodeKind.CHAPTER:
            _sec_parent = muutos_sec.getparent() if hasattr(muutos_sec, "getparent") else None
            if _sec_parent is not None and _tag(_sec_parent) == "part":
                _part_num_el = _sec_parent.find("{*}num")
                if _part_num_el is not None and _part_num_el.text:
                    _pnorm = _norm_num_token(_part_num_el.text.strip())
                    _pnorm = _pnorm.removesuffix("osasto").removesuffix("osa")
                    _phint_arabic = _roman_label_to_arabic(_pnorm)
                    _phint = str(_phint_arabic) if _phint_arabic is not None else (_pnorm or None)
                    if _phint:
                        _sibling_labels: list[str] = []
                        for _sib_ch in _sec_parent.findall("{*}chapter"):
                            _sib_num_el = _sib_ch.find("{*}num")
                            if _sib_num_el is not None and _sib_num_el.text:
                                _sib_norm = _norm_num_token(_sib_num_el.text.strip()).removesuffix("luku")
                                if _sib_norm and _sib_norm != muutos_ir.label:
                                    _sibling_labels.append(_sib_norm)
                        _extra_attrs: dict[str, object] = {"lawvm_amendment_part_hint": _phint}
                        if _sibling_labels:
                            _extra_attrs["lawvm_amendment_part_sibling_chapters"] = tuple(_sibling_labels)
                        muutos_ir = IRNode(
                            kind=muutos_ir.kind,
                            label=muutos_ir.label,
                            text=muutos_ir.text,
                            attrs={**dict(muutos_ir.attrs), **_extra_attrs},
                            children=muutos_ir.children,
                        )
        m_suffix = _PAYLOAD_SUFFIX_SECTION_RE.fullmatch(target_norm)
        if m_suffix is not None and muutos_ir.kind is IRNodeKind.SECTION and muutos_ir.label == m_suffix.group(1):
            # Older malformed source sometimes encodes a newly inserted letter-suffix
            # section as a bare base section node even though the operative target
            # is explicitly suffixed. Preserve the requested label.
            suffix = m_suffix.group(2).lower()
            num_text = next(
                (c.text for c in muutos_ir.children if c.kind is IRNodeKind.NUM and c.text),
                f"{m_suffix.group(1)} {suffix} §",
            )
            num_text = re.sub(
                rf"^{re.escape(m_suffix.group(1))}\s*§",
                f"{m_suffix.group(1)} {suffix} §",
                num_text,
                flags=re.I,
            )
            muutos_ir = IRNode(
                kind=IRNodeKind.SECTION,
                label=target_norm.lower(),
                text=muutos_ir.text,
                attrs=dict(muutos_ir.attrs),
                children=(
                    IRNode(kind=IRNodeKind.NUM, text=num_text),
                    *tuple(c for c in muutos_ir.children if c.kind is not IRNodeKind.NUM),
                ),
            )
    prev = muutos_sec.getprevious()
    cross_ir = (
        # crossHeading is also an lxml subtree boundary; clone before IR
        # conversion so the source document remains structurally intact.
        fi_xml_to_ir_node(copy.deepcopy(prev), _fi_label_postprocessor)
        if prev is not None and _tag(prev) == "crossHeading"
        else None
    )
    return muutos_ir, cross_ir


def _sectionless_body_root_payload_ir(
    muutos_tree: etree._Element,
    *,
    target_unit_kind: str,
    target_norm: str,
) -> tuple[IRNode | None, IRNode | None]:
    """Project one sectionless statute-text wrapper into a section payload.

    A small historical Finlex family publishes a whole-section amendment as a
    single ``statuteTextWrapper`` containing ``content``/``table`` nodes and no
    ``section`` element. The operation parser still owns the explicit target;
    this adapter only supplies the body payload through the normal FI section
    IR waist. It is deliberately conservative: exactly one operative wrapper
    is required and no structural unit may occur anywhere in the body.
    """
    if target_unit_kind != "section" or not target_norm:
        return None, None
    body = (
        muutos_tree
        if _tag(muutos_tree) == "body"
        else muutos_tree.find(".//{*}body")
    )
    if body is None:
        return None, None

    carriers = [
        child
        for child in body
        if _tag(child) == "hcontainer"
        and child.get("name") in {"statuteTextWrapper", "statuteProvisionsWrapper"}
    ]
    if len(carriers) != 1:
        return None, None
    if body.xpath(
        ".//*[local-name()='section' or local-name()='chapter' or "
        "local-name()='part' or local-name()='article']"
    ):
        return None, None

    wrapper = carriers[0]
    content_children = [child for child in wrapper if _tag(child) == "content"]
    if not content_children:
        return None, None
    target_label = _norm_num_token(target_norm)
    wrapper_tag = wrapper.tag
    namespace = (
        wrapper_tag[1:].split("}", 1)[0]
        if isinstance(wrapper_tag, str) and wrapper_tag.startswith("{")
        else ""
    )
    qualified = (lambda local: f"{{{namespace}}}{local}") if namespace else (lambda local: local)
    synthetic_section = etree.Element(qualified("section"))
    synthetic_num = etree.SubElement(synthetic_section, qualified("num"))
    synthetic_num.text = f"{target_label} §"
    synthetic_subsection = etree.SubElement(synthetic_section, qualified("subsection"))
    for content in content_children:
        synthetic_subsection.append(copy.deepcopy(content))
    payload_ir, cross_heading_ir = _payload_ir_from_muutos_node(
        synthetic_section,
        target_unit_kind="section",
        target_norm=target_label,
    )
    if payload_ir is None or payload_ir.kind is not IRNodeKind.SECTION:
        return None, None
    payload_ir = IRNode(
        kind=payload_ir.kind,
        label=payload_ir.label,
        text=payload_ir.text,
        attrs={**dict(payload_ir.attrs), SECTIONLESS_BODY_ROOT_PAYLOAD_ATTR: True},
        children=payload_ir.children,
    )
    return (
        payload_ir,
        cross_heading_ir,
    )


def _flat_dotted_body_payload_ir(
    muutos_tree: etree._Element,
    *,
    target_section: str,
    target_addresses: tuple[LegalAddress, ...],
) -> IRNode | None:
    """Project exact dotted descendants from a flat Finlex body wrapper.

    A small historical source family publishes a partial section as a flat
    sequence of ``p`` rows (``4.1.``, ``4.2.``, …) with omission markers instead
    of nested ``section/subsection/paragraph`` XML.  This adapter recovers only
    the descendants already proved by the FI johtolause/source-IR seam.  It
    never turns row order into an address, imports unrequested rows, or falls
    back to a whole-section replacement.
    """

    body = (
        muutos_tree
        if _tag(muutos_tree) == "body"
        else muutos_tree.find(".//{*}body")
    )
    if body is None:
        return None
    carriers = [
        child
        for child in body
        if _tag(child) == "hcontainer"
        and child.get("name") in {"statuteTextWrapper", "statuteProvisionsWrapper"}
    ]
    if len(carriers) != 1:
        return None
    if body.xpath(
        ".//*[local-name()='section' or local-name()='chapter' or "
        "local-name()='part' or local-name()='article']"
    ):
        return None

    requested: set[DottedProvisionCoordinate] = set()
    for address in target_addresses:
        coordinate = _flat_target_coordinate(
            address,
            section_label=target_section,
        )
        if coordinate is None or len(coordinate.parts) > 3:
            return None
        requested.add(coordinate)
    if not requested:
        return None

    rows = _flat_dotted_rows(carriers[0])
    if not rows:
        return None
    seen: dict[DottedProvisionCoordinate, _FlatDottedBodyRow] = {}
    active_heading = ""
    for row in rows:
        if row.kind == "heading":
            active_heading = row.heading_label
            continue
        if row.kind != "paragraph" or row.coordinate is None:
            continue
        if active_heading != str(row.coordinate.parts[0]):
            # A dotted row without its own typed heading is not safely scoped.
            continue
        if row.coordinate in requested:
            if row.coordinate in seen:
                return None
            seen[row.coordinate] = row
    if set(seen) != requested:
        return None

    # Preserve source order and omission boundaries while admitting only the
    # exact claimed descendants.  The headings are source body witnesses, not
    # independently claimed legal operations.
    subsection_children: dict[str, list[IRNode]] = {}
    current_subsection = ""
    for row in rows:
        if row.kind == "heading":
            current_subsection = row.heading_label
            if any(
                coordinate.parts[0] == int(current_subsection)
                for coordinate in requested
            ):
                subsection_children.setdefault(
                    current_subsection,
                    [IRNode(kind=IRNodeKind.INTRO, text=row.text)],
                )
            continue
        if current_subsection not in subsection_children:
            continue
        if row.kind == "omission":
            subsection_children[current_subsection].append(
                IRNode(kind=IRNodeKind.OMISSION, attrs={"class": "omission"})
            )
            continue
        if row.kind != "paragraph" or row.coordinate not in requested:
            continue
        coordinate = row.coordinate
        if coordinate is None:
            raise AssertionError("invariant violated: coordinate is not None")
        content = IRNode(kind=IRNodeKind.CONTENT, text=row.text)
        if len(coordinate.parts) == 2:
            subsection_children[current_subsection].append(
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label=str(coordinate.parts[1]),
                    children=(content,),
                )
            )
        else:
            paragraph = IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label=str(coordinate.parts[1]),
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBPARAGRAPH,
                        label=str(coordinate.parts[2]),
                        children=(content,),
                    ),
                ),
            )
            subsection_children[current_subsection].append(paragraph)

    subsections = tuple(
        IRNode(
            kind=IRNodeKind.SUBSECTION,
            label=label,
            attrs={"lawvm_source_normalization_rule": FLAT_DOTTED_BODY_PAYLOAD_RULE_ID},
            children=tuple(children),
        )
        for label, children in subsection_children.items()
        if any(child.kind is IRNodeKind.PARAGRAPH for child in children)
    )
    if not subsections:
        return None
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=_norm_num_token(target_section),
        attrs={"lawvm_source_normalization_rule": FLAT_DOTTED_BODY_PAYLOAD_RULE_ID},
        children=(
            IRNode(kind=IRNodeKind.NUM, text=f"{_norm_num_token(target_section)} §"),
            *subsections,
        ),
    )


INLINE_ATTACHMENT_PAYLOAD_RULE_ID = "fi.payload_binding.composed_inline_attachment.v1"
_AKN = f"{{{AKN_NS}}}"


@dataclass(frozen=True, slots=True, kw_only=True)
class InlineAttachmentPayloadBinding:
    source_revision: SourceWitnessRecord
    clause_block: FinlandEnactingBlockBinding
    instruction: LegalOperation
    attachment: FinlandSourceXmlPhysicalSpan
    payload: FinlandSourceXmlPhysicalSpan
    payload_sha256: str
    omissions: tuple[FinlandSourceXmlPhysicalSpan, ...] = ()


class InlineAttachmentPayloadCode(StrEnum):
    SOURCE_MISMATCH = "source_mismatch"
    COMPOSITION_UNAVAILABLE = "composition_unavailable"
    INSTRUCTION_MISMATCH = "instruction_mismatch"
    DUPLICATE_INSTRUCTION = "duplicate_instruction"
    MISSING_ATTACHMENT = "missing_attachment"
    DUPLICATE_ATTACHMENT = "duplicate_attachment"
    ATTACHMENT_SHAPE = "attachment_shape"
    MISSING_ROW = "missing_row"
    DUPLICATE_ROW = "duplicate_row"
    MISSING_CANDIDATE = "missing_candidate"
    DUPLICATE_CANDIDATE = "duplicate_candidate"
    CANDIDATE_MISMATCH = "candidate_mismatch"


@dataclass(frozen=True, slots=True, kw_only=True)
class InlineAttachmentPayloadRefusal:
    instruction: LegalOperation | None
    code: InlineAttachmentPayloadCode
    detail: str
    candidates: tuple[InlineAttachmentPayloadBinding, ...] = ()


type InlineAttachmentPayloadResult = InlineAttachmentPayloadBinding | InlineAttachmentPayloadRefusal
type _XmlPath = tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class _AttachmentPaths:
    instruction: LegalOperation
    clause_block: FinlandEnactingBlockBinding
    attachment: _XmlPath
    payload: _XmlPath
    omissions: tuple[_XmlPath, ...]


class _Withhold(Exception):
    def __init__(self, code: InlineAttachmentPayloadCode, detail: str) -> None:
        super().__init__(detail)
        self.code = code


def _children(node: etree._Element) -> tuple[str, ...]:
    return tuple(child.tag for child in node)


def _structural_children(node: etree._Element, *names: str) -> bool:
    return (
        _children(node) == tuple(_AKN + name for name in names)
        and not (node.text or "").strip()
        and all(not (child.tail or "").strip() for child in node)
    )


def _label_or_heading(node: etree._Element) -> bool:
    return not len(node) or (
        _structural_children(node, "i") and not len(node[0])
    )


def _attachments(root: etree._Element) -> dict[str, list[etree._Element]]:
    acts = root.findall(f"{_AKN}act")
    bodies = acts[0].findall(f"{_AKN}body") if len(acts) == 1 else []
    containers = bodies[0].findall(f"{_AKN}hcontainer[@name='attachments']") if len(bodies) == 1 else []
    if root.tag != f"{_AKN}akomaNtoso" or len(acts) != 1 or len(bodies) != 1:
        raise _Withhold(InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "inline attachments require one selected act and body")
    if not containers:
        raise _Withhold(InlineAttachmentPayloadCode.MISSING_ATTACHMENT, "the body has no inline attachments container")
    if len(containers) != 1:
        raise _Withhold(InlineAttachmentPayloadCode.DUPLICATE_ATTACHMENT, "the body has multiple inline attachments containers")

    container = containers[0]
    if (container.text or "").strip() or any((child.tail or "").strip() for child in container):
        raise _Withhold(InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "inline attachments contain unwrapped text")
    by_label: dict[str, list[etree._Element]] = {}
    for wrapper in container:
        if (
            wrapper.tag != f"{_AKN}hcontainer"
            or wrapper.get("name") != "attachment"
            or not _structural_children(wrapper, "content")
        ):
            raise _Withhold(InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "inline attachments contain an unrecognized wrapper")
        content = wrapper[0]
        labels = [
            paragraph for paragraph in content.findall(f"{_AKN}p")
            if _payload_element_text(paragraph).split()[:1] == ["Liite"]
        ]
        if len(labels) != 1 or labels[0] is not content[0] or not _label_or_heading(labels[0]):
            raise _Withhold(InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "each attachment must start with one annex label")
        label = _payload_element_text(labels[0]).split()
        if len(label) != 2:
            raise _Withhold(InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "invalid inline annex label")
        by_label.setdefault(label[1], []).append(wrapper)
    return by_label


def _row_label(row: etree._Element) -> str:
    if (
        row.tag != f"{_AKN}tr" or not _structural_children(row, "td")
        or not _structural_children(row[0], "p") or len(row[0][0])
    ):
        raise _Withhold(InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "expected a numbered row with one cell and paragraph")
    label, separator, content = _payload_element_text(row[0][0]).partition(")")
    if not separator or not content.strip() or not label.isascii() or not label.isdecimal() or label.startswith("0"):
        raise _Withhold(InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "the row lacks a leading positive number and text")
    return label


def _omission(node: etree._Element) -> bool:
    return not len(node) and set(_payload_element_text(node).split()) == {"–"}


def _payload_nodes(
    instruction: LegalOperation, wrapper: etree._Element,
) -> tuple[etree._Element, tuple[etree._Element, ...]]:
    insertion = instruction.action is StructuralAction.INSERT
    content = wrapper[0]
    layout = ("p", "p", "table") if insertion else ("p", "p", "p", "table", "p")
    if (
        not _structural_children(content, *layout)
        or not _label_or_heading(content[1])
        or not _payload_element_text(content[1])
        or _omission(content[1])
    ):
        raise _Withhold(InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "expected annex label, heading and table with the instruction's omission layout")
    omissions = () if insertion else (content[2], content[4])
    if any(not _omission(node) for node in omissions):
        raise _Withhold(InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "expected omission paragraphs on both sides of the replacement table")
    table = content[2] if insertion else content[3]
    if (table.text or "").strip() or any((row.tail or "").strip() for row in table):
        raise _Withhold(InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "table contains text outside its rows")
    labels = tuple(_row_label(row) for row in table)
    if len(set(labels)) != len(labels):
        raise _Withhold(InlineAttachmentPayloadCode.DUPLICATE_ROW, "the named annex table repeats a row number")
    if insertion:
        if not labels or labels != tuple(str(index) for index in range(1, len(table) + 1)):
            raise _Withhold(InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "insertion table rows must be numbered consecutively from 1 in source order")
        return wrapper, omissions
    item = instruction.target.path[1][1]
    if item not in labels:
        raise _Withhold(InlineAttachmentPayloadCode.MISSING_ROW, f"the named annex has no row {item})")
    return table[labels.index(item)], omissions


def _governing_block(
    instruction: LegalOperation,
    parse_facts: FinlandParserDenominatorParseFacts,
    blocks: tuple[FinlandEnactingBlockBinding, ...],
    texts: tuple[str, ...],
) -> FinlandEnactingBlockBinding:
    target = instruction.target
    kinds = tuple(kind for kind, _ in target.path)
    if target.special is not None or target.root is not None or target.ordinals:
        raise _Withhold(InlineAttachmentPayloadCode.INSTRUCTION_MISMATCH, "unsupported annex target compartment, facet or ordinal")
    if instruction.action is StructuralAction.REPLACE and kinds == ("appendix", "item"):
        role = FinlandEnactingBlockRole.SUBSTITUTIONS
    elif instruction.action is StructuralAction.INSERT and kinds == ("appendix",):
        role = FinlandEnactingBlockRole.INSERTIONS
    else:
        raise _Withhold(InlineAttachmentPayloadCode.INSTRUCTION_MISMATCH, "expected an annex row replacement or whole annex insertion")
    witness = instruction.parse_witness
    if witness is not None and witness.source_span is not None:
        start, end = witness.source_span
        tokens = parse_facts.parser_tokens[start:end]
        offset = 0
        for block, text in zip(blocks, texts, strict=True):
            if (
                block.role is role
                and len(tokens) == end - start
                and all(offset <= token.char_start < token.char_end <= offset + len(text) for token in tokens)
            ):
                return block
            offset += len(text) + 1
    raise _Withhold(InlineAttachmentPayloadCode.INSTRUCTION_MISMATCH, "parser occurrence is absent or outside its governing clause block")


def _composition_refusal_detail(
    selection: FinlandParserDenominatorSelectionFact,
    instruction: LegalOperation,
) -> str:
    """Name why the annex instruction cannot be bound, at its own occurrence."""
    if isinstance(selection, FinlandOperativeClauseSelection):
        detail = (
            f"operative clause composition is {selection.selection_status.value}"
            f" for {selection.candidate_count} candidates"
        )
        if selection.detail:
            detail = f"{detail}: {selection.detail}"
    else:
        detail = "the checked clause carries no operative clause block composition"
    witness = instruction.parse_witness
    if witness is None or witness.source_span is None:
        return detail
    start, end = witness.source_span
    return f"{detail}; annex instruction at parser occurrence [{start}, {end})"


def observe_inline_attachment_payloads(
    *,
    raw: bytes | None,
    source_revision: SourceWitnessRecord | None,
    clause: FinlandParserDenominatorReceivingAgreement,
    operations: tuple[LegalOperation, ...],
) -> tuple[InlineAttachmentPayloadResult, ...]:
    """Join the first lowering to the physical XML without replacing its operations."""
    relation = clause.relation
    instructions = tuple(op for op in operations if op.target.path and op.target.path[0][0] == "appendix")
    if not instructions:
        return ()
    selection = relation.selection
    if not isinstance(selection, FinlandOperativeClauseSelection) or not selection.composed_blocks:
        # No governing composition can decide which source block an annex
        # instruction belongs to.  Refuse each instruction at its own
        # occurrence instead of reporting an empty annex population.
        return tuple(
            InlineAttachmentPayloadRefusal(
                instruction=op,
                code=InlineAttachmentPayloadCode.COMPOSITION_UNAVAILABLE,
                detail=_composition_refusal_detail(selection, op),
            )
            for op in instructions
        )
    parse_facts = relation.parse_facts
    try:
        if (
            raw is None or source_revision is None or source_revision.residuals
            or source_revision.source_record.logical_key != relation.affecting_work_id
            or sha256(raw).hexdigest() != relation.source_xml_hash
            or source_revision.manifestation.raw_witness_hash != f"sha256:{relation.source_xml_hash}"
        ):
            raise _Withhold(InlineAttachmentPayloadCode.SOURCE_MISMATCH, "selected Finnish revision and checked clause must share the same XML bytes")
        root = parse_corpus_xml(raw)
        if source_expression_language(root) is not TargetVersionLanguage.FINNISH:
            raise _Withhold(InlineAttachmentPayloadCode.SOURCE_MISMATCH, "selected XML does not identify a Finnish expression")
        blocks = selection.composed_blocks
        if (
            not isinstance(parse_facts, FinlandParserDenominatorParseFacts)
            or (texts := composed_clause_block_texts(root, blocks, parse_facts)) is None
        ):
            raise _Withhold(InlineAttachmentPayloadCode.INSTRUCTION_MISMATCH, "checked clause blocks do not tile the parser's character coordinates")
        attachments = _attachments(root)
    except _Withhold as error:
        return tuple(
            InlineAttachmentPayloadRefusal(instruction=op, code=error.code, detail=str(error))
            for op in instructions
        )

    occurrences = Counter(
        op.parse_witness.source_span for op in operations if op.parse_witness is not None
    )
    observations: list[_AttachmentPaths | InlineAttachmentPayloadRefusal] = []
    for op in instructions:
        try:
            block = _governing_block(op, parse_facts, blocks, texts)
            if op.parse_witness is None:
                raise AssertionError("invariant violated: op.parse_witness is not None")
            if occurrences[op.parse_witness.source_span] != 1:
                raise _Withhold(InlineAttachmentPayloadCode.DUPLICATE_INSTRUCTION, "the parser occurrence has multiple first-lowered instructions")
            label = op.target.path[0][1]
            wrappers = attachments.get(label)
            if not wrappers:
                raise _Withhold(InlineAttachmentPayloadCode.MISSING_ATTACHMENT, f"no inline annex labeled {label}")
            if len(wrappers) != 1:
                raise _Withhold(InlineAttachmentPayloadCode.DUPLICATE_ATTACHMENT, f"multiple inline annexes labeled {label}")
            wrapper = wrappers[0]
            payload, omissions = _payload_nodes(op, wrapper)
            observations.append(_AttachmentPaths(
                instruction=op,
                clause_block=block,
                attachment=_metadata_source_xml_path(wrapper),
                payload=_metadata_source_xml_path(payload),
                omissions=tuple(map(_metadata_source_xml_path, omissions)),
            ))
        except _Withhold as error:
            observations.append(InlineAttachmentPayloadRefusal(
                instruction=op, code=error.code, detail=str(error),
            ))

    paths = frozenset(
        path for observation in observations if isinstance(observation, _AttachmentPaths)
        for path in (observation.attachment, observation.payload, *observation.omissions)
    )
    if not paths:
        return tuple(observation for observation in observations if isinstance(observation, InlineAttachmentPayloadRefusal))
    try:
        spans = {span.xml_path: span for span in extract_xml_physical_spans(raw, xml_paths=paths)}
    except FinlandSourceOccurrenceError as error:
        return tuple(
            observation if isinstance(observation, InlineAttachmentPayloadRefusal) else
            InlineAttachmentPayloadRefusal(
                instruction=observation.instruction,
                code=InlineAttachmentPayloadCode.ATTACHMENT_SHAPE,
                detail=str(error),
            )
            for observation in observations
        )

    results: list[InlineAttachmentPayloadResult] = []
    for observation in observations:
        if isinstance(observation, InlineAttachmentPayloadRefusal):
            results.append(observation)
            continue
        if any(path not in spans for path in (observation.attachment, observation.payload, *observation.omissions)):
            results.append(InlineAttachmentPayloadRefusal(
                instruction=observation.instruction,
                code=InlineAttachmentPayloadCode.ATTACHMENT_SHAPE,
                detail="one or more selected XML paths lack a physical span",
            ))
            continue
        span = spans[observation.payload]
        results.append(InlineAttachmentPayloadBinding(
            source_revision=source_revision,
            clause_block=observation.clause_block,
            instruction=observation.instruction,
            attachment=spans[observation.attachment],
            payload=span,
            payload_sha256=sha256(raw[span.byte_offset:span.byte_offset + span.byte_len]).hexdigest(),
            omissions=tuple(spans[path] for path in observation.omissions),
        ))
    return tuple(results)


def receive_inline_attachment_payloads(
    *,
    raw: bytes | None,
    source_revision: SourceWitnessRecord | None,
    clause: FinlandParserDenominatorReceivingAgreement,
    operations: tuple[LegalOperation, ...],
    candidates: tuple[InlineAttachmentPayloadBinding, ...],
) -> tuple[InlineAttachmentPayloadResult, ...]:
    """Rebuild membership and exact bytes from the selected source and first lowering."""
    expected = observe_inline_attachment_payloads(
        raw=raw, source_revision=source_revision, clause=clause, operations=operations,
    )
    results: list[InlineAttachmentPayloadResult] = []
    for result in expected:
        supplied = tuple(candidate for candidate in candidates if candidate.instruction is result.instruction)
        if isinstance(result, InlineAttachmentPayloadRefusal):
            results.append(replace(result, candidates=supplied))
        elif len(supplied) == 1 and supplied[0] == result:
            results.append(result)
        else:
            code = (
                InlineAttachmentPayloadCode.MISSING_CANDIDATE if not supplied
                else InlineAttachmentPayloadCode.DUPLICATE_CANDIDATE if len(supplied) > 1
                else InlineAttachmentPayloadCode.CANDIDATE_MISMATCH
            )
            results.append(InlineAttachmentPayloadRefusal(
                instruction=result.instruction, code=code,
                detail="expected one exact payload binding for the instruction's revision, clause occurrence and XML extent",
                candidates=supplied,
            ))
    foreign = tuple(candidate for candidate in candidates if all(candidate.instruction is not result.instruction for result in expected))
    if foreign:
        results.append(InlineAttachmentPayloadRefusal(
            instruction=None, code=InlineAttachmentPayloadCode.CANDIDATE_MISMATCH,
            detail="payload candidate names an instruction outside the first-lowered annex population",
            candidates=foreign,
        ))
    return tuple(results)
