"""Source-only handoff for adding a cross-heading before a same-act section.

The checked profile covers a chapter fragment with a direct crossHeading/section
pair. It does not resolve a live insertion point or authorize either writer.
"""

from dataclasses import dataclass
from hashlib import sha256

from lxml import etree

from lawvm.core.insert_order import InsertOrder
from lawvm.core.ir import FacetKind, LegalAddress, LegalOperation, StructuralAction
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.finland.helpers import _norm_num_token, canonical_structural_label
from lawvm.finland.johtolause import ClauseParseResult
from lawvm.finland.johtolause.surface_model import VerbKind
from lawvm.finland.johtolause.surface_resolve import ResolvedHeadingPlacement
from lawvm.finland.metadata import _metadata_source_xml_path
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandSourceOccurrenceError,
    FinlandSourceXmlPhysicalSpan,
    extract_xml_physical_spans,
)

_AKN = "{http://docs.oasis-open.org/legaldocml/ns/akn/3.0}"


@dataclass(frozen=True, slots=True, kw_only=True)
class SiblingHeadingInstruction:
    # The resolved placement owns BEFORE; the first lowering still calls it a
    # section heading replacement. Keep both occurrences for correspondence.
    instruction: LegalOperation
    anchor_insertion: LegalOperation
    order: InsertOrder


def retains_first_lowered_occurrence(before: LegalOperation, after: LegalOperation) -> bool:
    """Join occurrence custody without requiring unchanged normalized values."""
    return (
        before.sequence == after.sequence
        and before.parse_witness is not None
        and before.parse_witness is after.parse_witness
        and before.producer_occurrence_derivation is after.producer_occurrence_derivation
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class SiblingHeadingOffer:
    placement: SiblingHeadingInstruction
    source_revision: SourceWitnessRecord
    payload: FinlandSourceXmlPhysicalSpan


@dataclass(frozen=True, slots=True, kw_only=True)
class CheckedWithheldSiblingHeading:
    offer: SiblingHeadingOffer
    chapter: FinlandSourceXmlPhysicalSpan
    anchor: FinlandSourceXmlPhysicalSpan
    payload_sha256: str


def same_act_sibling_headings(
    parsed: ClauseParseResult, operations: tuple[LegalOperation, ...],
) -> tuple[SiblingHeadingInstruction, ...]:
    """Read the typed insertion placement before its legacy conversion."""
    if parsed.resolved is None:
        return ()
    result: list[SiblingHeadingInstruction] = []
    for group in parsed.resolved.verb_groups:
        if group.verb is not VerbKind.LISATA:
            continue
        for node in group.nodes:
            if type(node) is not ResolvedHeadingPlacement or not node.chapter or node.part:
                continue
            if node.surface_witness is None:
                continue
            path = (("chapter", node.chapter), ("section", node.target_section))
            anchor = LegalAddress(path=path)
            facet = LegalAddress(path=path, special=FacetKind.HEADING)
            instructions = [
                op for op in operations
                if op.action is StructuralAction.HEADING_REPLACE and op.target == facet
                and op.parse_witness is not None
                and op.parse_witness.source_span == node.surface_witness.source_span
            ]
            insertions = [
                op for op in operations if op.action is StructuralAction.INSERT and op.target == anchor
            ]
            if len(instructions) == len(insertions) == 1:
                result.append(SiblingHeadingInstruction(
                    instruction=instructions[0], anchor_insertion=insertions[0], order=InsertOrder.BEFORE_ANCHOR,
                ))
    return tuple(result)


@dataclass(frozen=True, slots=True, kw_only=True)
class _SourcePair:
    chapter: FinlandSourceXmlPhysicalSpan
    anchor: FinlandSourceXmlPhysicalSpan
    payload: FinlandSourceXmlPhysicalSpan


def _as_number(element: etree._Element, kind: str) -> str:
    nums = element.findall(f"{_AKN}num")
    if len(nums) != 1 or len(nums[0]):
        return ""
    text = nums[0].text
    return canonical_structural_label(kind, _norm_num_token(text)) if isinstance(text, str) else ""


def source_sibling_pair(raw: bytes, anchor: LegalAddress) -> _SourcePair | None:
    """Bind unique chapter and section occurrences, then check XML adjacency."""
    if len(anchor.path) != 2 or tuple(kind for kind, _ in anchor.path) != ("chapter", "section"):
        return None
    try:
        root = etree.fromstring(raw, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError:
        return None
    if root.tag != f"{_AKN}akomaNtoso" or root.getroottree().docinfo.doctype:
        return None
    chapters = [
        chapter for chapter in root.findall(f"{_AKN}act/{_AKN}body/{_AKN}hcontainer/{_AKN}chapter")
        if _as_number(chapter, "chapter") == anchor.path[0][1]
    ]
    if len(chapters) != 1:
        return None
    chapter = chapters[0]
    sections = [
        section for section in chapter.findall(f"{_AKN}section")
        if _as_number(section, "section") == anchor.path[1][1]
    ]
    if len(sections) != 1:
        return None
    section = sections[0]
    heading = section.getprevious()
    if heading is None or heading.tag != f"{_AKN}crossHeading":
        return None
    paths = frozenset(_metadata_source_xml_path(node) for node in (chapter, heading, section))
    try:
        spans = extract_xml_physical_spans(raw, xml_paths=paths)
    except FinlandSourceOccurrenceError:
        return None
    if len(spans) != 3:
        return None
    by_kind = {span.local_name: span for span in spans}
    return _SourcePair(chapter=by_kind["chapter"], anchor=by_kind["section"], payload=by_kind["crossHeading"])


def propose_sibling_heading_offers(
    parsed: ClauseParseResult,
    operations: tuple[LegalOperation, ...],
    raw: bytes,
    revision: SourceWitnessRecord,
) -> tuple[SiblingHeadingOffer, ...]:
    proposals = []
    for placement in same_act_sibling_headings(parsed, operations):
        pair = source_sibling_pair(raw, placement.anchor_insertion.target)
        if pair is not None:
            proposals.append(SiblingHeadingOffer(placement=placement, source_revision=revision, payload=pair.payload))
    return tuple(proposals)


def check_sibling_heading_revision(
    raw: bytes, revision: SourceWitnessRecord, affecting_work_id: str,
) -> bool:
    return (
        revision.source_record.logical_key == affecting_work_id
        and revision.manifestation.raw_witness_hash == f"sha256:{sha256(raw).hexdigest()}"
    )


def checked_withheld_sibling_heading(
    offer: SiblingHeadingOffer, pair: _SourcePair, raw: bytes,
) -> CheckedWithheldSiblingHeading:
    start = pair.payload.byte_offset
    return CheckedWithheldSiblingHeading(
        offer=offer, chapter=pair.chapter, anchor=pair.anchor,
        payload_sha256=sha256(raw[start:start + pair.payload.byte_len]).hexdigest(),
    )
