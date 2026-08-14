"""Lossless AKN source boundary for the Swiss frontend.

The parser owns bytes and XML syntax only.  It emits immutable typed source
units; later phases never receive an lxml node and therefore cannot reach back
into raw XML to invent legal meaning.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from enum import StrEnum
from itertools import pairwise
from typing import Final

from lxml import etree

from lawvm.core.ir import IRNode
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.substrate.roots import leaf_hash
from lawvm.switzerland.identity import adapt_expression_ref
from lawvm.switzerland.sources import CHArtifactWitness, CHLanguage

_ARTICLE_NUM_LABEL_RE = compile_classifier_regex(
    r"^[0-9]+[a-z]{0,12}$",
    re.IGNORECASE,
    classifier_id="ch.source_tree.article_num_label_re",
)
_ARTICLE_NUM_PREFIX_RE = compile_classifier_regex(
    r"^\s*(?:artikel|article|articolo|art)\.?\s*([0-9]+[a-z]{0,12})\b",
    re.IGNORECASE,
    classifier_id="ch.source_tree.article_num_prefix_re",
)
_ARTICLE_LABEL_PREFIXES: Final[tuple[str, ...]] = ("artikel", "article", "articolo", "art")


def _article_numeric_label(raw_label: str) -> str | None:
    """Return the numeric article label after a named surface cleanup."""

    candidate = raw_label.strip()
    folded = candidate.casefold()
    for prefix in _ARTICLE_LABEL_PREFIXES:
        if folded.startswith(prefix):
            candidate = candidate[len(prefix) :].lstrip()
            if candidate.startswith("."):
                candidate = candidate[1:].lstrip()
            break
    match = _ARTICLE_NUM_LABEL_RE.fullmatch(candidate)
    if match is not None:
        return match.group(0)
    prefix_match = _ARTICLE_NUM_PREFIX_RE.match(raw_label)
    return prefix_match.group(1) if prefix_match is not None else None


def _article_num_prefix_recovered(raw_label: str) -> bool:
    """Report whether a heading suffix was excluded from an article label.

    Some current Fedlex AKN rows place the editorial history directly in the
    ``num`` element (for example ``Art. 32ebis Eingefügt ...``).  The source
    parser owns this deterministic prefix recovery; replay only sees the
    resulting typed label and the finding below preserves the witness.
    """

    match = _ARTICLE_NUM_PREFIX_RE.match(raw_label)
    return match is not None and raw_label[match.end() :].strip() != ""


class CHTokenKind(StrEnum):
    TEXT = "text"
    START_TAG = "start_tag"
    END_TAG = "end_tag"
    COMMENT = "comment"
    CDATA = "cdata"
    PROCESSING_INSTRUCTION = "processing_instruction"
    DECLARATION = "declaration"


@dataclass(frozen=True, slots=True)
class CHByteSpan:
    start: int
    end: int

    def __post_init__(self) -> None:
        if type(self.start) is not int or type(self.end) is not int or self.start < 0 or self.end <= self.start:
            raise ValueError("CHByteSpan must be a non-empty half-open byte range")


@dataclass(frozen=True, slots=True)
class CHToken:
    kind: CHTokenKind
    span: CHByteSpan
    raw: bytes

    def __post_init__(self) -> None:
        if not isinstance(self.kind, CHTokenKind):
            raise TypeError("token kind must be CHTokenKind")
        if type(self.raw) is not bytes:
            raise TypeError("token raw value must be bytes")
        if len(self.raw) != self.span.end - self.span.start:
            raise ValueError("token raw bytes do not match span")


@dataclass(frozen=True, slots=True)
class CHTokenTape:
    """A contiguous lexical partition of the original artifact bytes."""

    source_digest: str
    byte_length: int
    tokens: tuple[CHToken, ...]

    def __post_init__(self) -> None:
        if not self.source_digest.strip():
            raise ValueError("source_digest must be non-empty")
        if type(self.byte_length) is not int or self.byte_length < 0:
            raise ValueError("byte_length must be non-negative")
        cursor = 0
        for token in self.tokens:
            if token.span.start != cursor:
                raise ValueError("token tape is not contiguous")
            cursor = token.span.end
        if cursor != self.byte_length:
            raise ValueError("token tape does not cover the complete source")

    @property
    def coverage_complete(self) -> bool:
        return bool(self.tokens) or self.byte_length == 0


class CHSourceUnitKind(StrEnum):
    DOCUMENT = "document"
    BODY = "body"
    LEVEL = "level"
    TITLE = "title"
    PART = "part"
    DIVISION = "division"
    SUBDIVISION = "subdivision"
    CHAPTER = "chapter"
    SUBCHAPTER = "subchapter"
    SECTION = "section"
    SUBSECTION = "subsection"
    PARAGRAPH = "paragraph"
    SUBPARAGRAPH = "subparagraph"
    ITEM = "item"
    LIST = "list"
    HEADING = "heading"
    CONTENT = "content"
    INTRO = "intro"
    NUM = "num"
    P = "p"
    INLINE = "inline"
    REFERENCE = "reference"
    METADATA = "metadata"
    TABLE = "table"
    ROW = "row"
    CELL = "cell"
    ANNEX = "annex"
    NOTE = "note"
    MODIFICATION = "modification"
    QUOTED_STRUCTURE = "quoted_structure"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class CHSourcePartition:
    """Source-only lexical ownership certificate for an AKN document."""

    token_count: int
    element_count: int
    attribute_count: int
    text_witness_count: int
    tail_witness_count: int
    unowned_token_count: int = 0
    overlapping_token_count: int = 0
    rule_id: str = "ch.source_tree.partition.v1"

    @property
    def complete(self) -> bool:
        return self.unowned_token_count == 0 and self.overlapping_token_count == 0

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def replay_authorized(self) -> bool:
        return False


@dataclass(frozen=True, slots=True)
class CHSourceFinding:
    rule_id: str
    reason: str
    blocking: bool
    source_excerpt: str = ""

    def __post_init__(self) -> None:
        if not self.rule_id.strip() or not self.reason.strip():
            raise ValueError("source finding rule and reason must be non-empty")
        if len(self.source_excerpt) > 400:
            raise ValueError("source finding excerpt is limited to 400 characters")


@dataclass(frozen=True, slots=True)
class CHSourceUnit:
    """One immutable AKN element with source-evidence coordinates."""

    unit_id: str
    parent_id: str | None
    source_path: str
    local_name: str
    namespace_uri: str
    kind: CHSourceUnitKind
    label: str | None
    direct_text: str
    tail_text: str
    full_text: str
    raw_eid: str | None
    span: CHByteSpan | None
    attributes: tuple[tuple[str, str, str], ...]
    child_ids: tuple[str, ...]
    source_order: int

    def __post_init__(self) -> None:
        if not self.unit_id.strip() or not self.source_path.startswith("/"):
            raise ValueError("source unit identity/path is malformed")
        if not self.local_name.strip() or not self.kind:
            raise ValueError("source unit kind/name is required")
        if type(self.direct_text) is not str or type(self.tail_text) is not str or type(self.full_text) is not str:
            raise TypeError("source text fields must be strings")
        if self.raw_eid is not None and not self.raw_eid.strip():
            raise ValueError("raw_eid is either None or non-empty")
        if self.source_order < 0:
            raise ValueError("source_order must be non-negative")


@dataclass(frozen=True, slots=True)
class CHSourceDocument:
    artifact: CHArtifactWitness
    language: CHLanguage
    expression_id: str
    root_unit_id: str
    units: tuple[CHSourceUnit, ...]
    token_tape: CHTokenTape
    findings: tuple[CHSourceFinding, ...] = ()
    partition: CHSourcePartition = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.artifact, CHArtifactWitness):
            raise TypeError("artifact must be CHArtifactWitness")
        if not isinstance(self.language, CHLanguage):
            raise TypeError("language must be CHLanguage")
        if not self.expression_id.strip() or not self.root_unit_id.strip():
            raise ValueError("source document identity is required")
        ids = tuple(unit.unit_id for unit in self.units)
        if len(ids) != len(set(ids)):
            raise ValueError("source unit IDs must be unique")
        if self.root_unit_id not in set(ids):
            raise ValueError("root unit is absent from source units")
        by_id = {unit.unit_id: unit for unit in self.units}
        if len({unit.source_order for unit in self.units}) != len(self.units):
            raise ValueError("source unit order values must be unique")
        if {unit.source_order for unit in self.units} != set(range(len(self.units))):
            raise ValueError("source unit order values must form a contiguous preorder")
        roots = tuple(unit for unit in self.units if unit.parent_id is None)
        if len(roots) != 1 or roots[0].unit_id != self.root_unit_id:
            raise ValueError("source document must have exactly one declared root unit")
        for unit in self.units:
            if len(set(unit.child_ids)) != len(unit.child_ids):
                raise ValueError(f"source unit child IDs must be unique: {unit.unit_id}")
            if unit.parent_id is not None:
                parent = by_id.get(unit.parent_id)
                if parent is None:
                    raise ValueError(f"source unit parent is absent: {unit.unit_id}")
                if unit.unit_id not in parent.child_ids:
                    raise ValueError(f"source unit parent/child edge is not reciprocal: {unit.unit_id}")
            for child_id in unit.child_ids:
                child = by_id.get(child_id)
                if child is None:
                    raise ValueError(f"source unit child is absent: {child_id}")
                if child.parent_id != unit.unit_id:
                    raise ValueError(f"source unit child/parent edge is not reciprocal: {child_id}")
            if unit.span is not None and unit.span.end > self.token_tape.byte_length:
                raise ValueError(f"source unit span exceeds source bytes: {unit.unit_id}")
        visited: set[str] = set()
        pending = [self.root_unit_id]
        while pending:
            current_id = pending.pop()
            if current_id in visited:
                raise ValueError(f"source unit graph contains a cycle: {current_id}")
            visited.add(current_id)
            pending.extend(reversed(by_id[current_id].child_ids))
        if visited != set(ids):
            missing = sorted(set(ids) - visited)
            raise ValueError(f"source unit graph has unreachable units: {missing}")
        if not self.token_tape.coverage_complete:
            raise ValueError("source token coverage is incomplete")
        token_spans = tuple(token.span for token in self.token_tape.tokens)
        # CHTokenTape already proves ordered, contiguous spans.  Only adjacent
        # spans can overlap under that invariant; avoid an O(tokens²) audit on
        # real Fedlex XML while retaining a typed violation count.
        overlapping = sum(
            1
            for previous, current in pairwise(token_spans)
            if previous.start < current.end and current.start < previous.end
        )
        object.__setattr__(
            self,
            "partition",
            CHSourcePartition(
                token_count=len(token_spans),
                element_count=len(self.units),
                attribute_count=sum(len(unit.attributes) for unit in self.units),
                text_witness_count=sum(bool(unit.direct_text) for unit in self.units),
                tail_witness_count=sum(bool(unit.tail_text) for unit in self.units),
                overlapping_token_count=overlapping,
            ),
        )

    def unit(self, unit_id: str) -> CHSourceUnit:
        matches = tuple(unit for unit in self.units if unit.unit_id == unit_id)
        if len(matches) != 1:
            raise KeyError(f"source unit lookup is not unique: {unit_id}")
        return matches[0]

    def by_local_name(self, local_name: str) -> tuple[CHSourceUnit, ...]:
        if not local_name.strip():
            raise ValueError("local_name must be non-empty")
        return tuple(unit for unit in self.units if unit.local_name == local_name)

    def to_ir_node(self) -> IRNode:
        """Lower the source tree to core IR after the named AKN mapping."""

        by_id = {unit.unit_id: unit for unit in self.units}

        def lower(unit_id: str) -> IRNode:
            unit = by_id[unit_id]
            kind = _core_kind(unit.kind)
            children = tuple(lower(child_id) for child_id in unit.child_ids)
            return IRNode(
                kind=kind,
                label=unit.label,
                text=unit.direct_text,
                attrs={
                    "ch.source_unit_id": unit.unit_id,
                    "ch.akn_local_name": unit.local_name,
                    "ch.akn_source_eid": unit.raw_eid or "",
                },
                children=children,
            )

        return _normalize_ir_wrappers(lower(self.root_unit_id))

    def to_ir_node_for(self, unit_id: str) -> IRNode:
        """Lower one source subtree through the same named AKN mapping."""

        if unit_id not in {unit.unit_id for unit in self.units}:
            raise KeyError(f"unknown source unit: {unit_id}")
        by_id = {unit.unit_id: unit for unit in self.units}

        def lower(current_id: str) -> IRNode:
            unit = by_id[current_id]
            return IRNode(
                kind=_core_kind(unit.kind),
                label=unit.label,
                text=unit.direct_text,
                attrs={
                    "ch.source_unit_id": unit.unit_id,
                    "ch.akn_local_name": unit.local_name,
                    "ch.akn_source_eid": unit.raw_eid or "",
                },
                children=tuple(lower(child_id) for child_id in unit.child_ids),
            )

        return _normalize_ir_wrappers(lower(unit_id))


_NAME_TO_KIND: Final[dict[str, CHSourceUnitKind]] = {
    "akomaNtoso": CHSourceUnitKind.BODY,
    "doc": CHSourceUnitKind.DOCUMENT,
    "act": CHSourceUnitKind.BODY,
    "body": CHSourceUnitKind.BODY,
    "level": CHSourceUnitKind.LEVEL,
    "title": CHSourceUnitKind.TITLE,
    "part": CHSourceUnitKind.PART,
    "division": CHSourceUnitKind.DIVISION,
    "subdivision": CHSourceUnitKind.SUBDIVISION,
    "chapter": CHSourceUnitKind.CHAPTER,
    "subchapter": CHSourceUnitKind.SUBCHAPTER,
    "article": CHSourceUnitKind.SECTION,
    "section": CHSourceUnitKind.SECTION,
    "subsection": CHSourceUnitKind.SUBSECTION,
    "paragraph": CHSourceUnitKind.PARAGRAPH,
    "subparagraph": CHSourceUnitKind.SUBPARAGRAPH,
    "item": CHSourceUnitKind.ITEM,
    "listPoint": CHSourceUnitKind.ITEM,
    "blockList": CHSourceUnitKind.LIST,
    "list": CHSourceUnitKind.LIST,
    "heading": CHSourceUnitKind.HEADING,
    "num": CHSourceUnitKind.NUM,
    "content": CHSourceUnitKind.CONTENT,
    "meta": CHSourceUnitKind.METADATA,
    "identification": CHSourceUnitKind.METADATA,
    "proprietary": CHSourceUnitKind.METADATA,
    "publication": CHSourceUnitKind.METADATA,
    "FRBRWork": CHSourceUnitKind.METADATA,
    "FRBRExpression": CHSourceUnitKind.METADATA,
    "FRBRManifestation": CHSourceUnitKind.METADATA,
    "FRBRthis": CHSourceUnitKind.METADATA,
    "FRBRuri": CHSourceUnitKind.METADATA,
    "FRBRdate": CHSourceUnitKind.METADATA,
    "FRBRname": CHSourceUnitKind.METADATA,
    "FRBRauthor": CHSourceUnitKind.METADATA,
    "FRBRauthoritative": CHSourceUnitKind.METADATA,
    "FRBRcountry": CHSourceUnitKind.METADATA,
    "FRBRformat": CHSourceUnitKind.METADATA,
    "FRBRlanguage": CHSourceUnitKind.METADATA,
    "FRBRnumber": CHSourceUnitKind.METADATA,
    "TLCRole": CHSourceUnitKind.METADATA,
    "TLCReference": CHSourceUnitKind.METADATA,
    "TLCOrganization": CHSourceUnitKind.METADATA,
    "docNumber": CHSourceUnitKind.METADATA,
    "docTitle": CHSourceUnitKind.METADATA,
    "b": CHSourceUnitKind.INLINE,
    "i": CHSourceUnitKind.INLINE,
    "br": CHSourceUnitKind.INLINE,
    "sup": CHSourceUnitKind.INLINE,
    "sub": CHSourceUnitKind.INLINE,
    "span": CHSourceUnitKind.INLINE,
    "term": CHSourceUnitKind.INLINE,
    "foreign": CHSourceUnitKind.INLINE,
    "quotedText": CHSourceUnitKind.INLINE,
    "placeholder": CHSourceUnitKind.INLINE,
    "eop": CHSourceUnitKind.INLINE,
    "ins": CHSourceUnitKind.INLINE,
    "del": CHSourceUnitKind.INLINE,
    "omission": CHSourceUnitKind.INLINE,
    "proviso": CHSourceUnitKind.CONTENT,
    "transitional": CHSourceUnitKind.CONTENT,
    "preamble": CHSourceUnitKind.INTRO,
    "preface": CHSourceUnitKind.INTRO,
    "references": CHSourceUnitKind.REFERENCE,
    "remark": CHSourceUnitKind.NOTE,
    "formula": CHSourceUnitKind.CONTENT,
    "crossHeading": CHSourceUnitKind.HEADING,
    "wrapUp": CHSourceUnitKind.CONTENT,
    "p": CHSourceUnitKind.P,
    "intro": CHSourceUnitKind.INTRO,
    "listIntroduction": CHSourceUnitKind.INTRO,
    "inline": CHSourceUnitKind.INLINE,
    "ref": CHSourceUnitKind.REFERENCE,
    "table": CHSourceUnitKind.TABLE,
    "tr": CHSourceUnitKind.ROW,
    "td": CHSourceUnitKind.CELL,
    "annex": CHSourceUnitKind.ANNEX,
    "authorialNote": CHSourceUnitKind.NOTE,
    "mod": CHSourceUnitKind.MODIFICATION,
    "quotedStructure": CHSourceUnitKind.QUOTED_STRUCTURE,
}


def _core_kind(kind: CHSourceUnitKind) -> IRNodeKind:
    mapping = {
        CHSourceUnitKind.DOCUMENT: IRNodeKind.BODY,
        CHSourceUnitKind.BODY: IRNodeKind.BODY,
        CHSourceUnitKind.LEVEL: IRNodeKind.HCONTAINER,
        CHSourceUnitKind.TITLE: IRNodeKind.PART,
        CHSourceUnitKind.PART: IRNodeKind.PART,
        CHSourceUnitKind.DIVISION: IRNodeKind.DIVISION,
        CHSourceUnitKind.SUBDIVISION: IRNodeKind.SUBDIVISION,
        CHSourceUnitKind.CHAPTER: IRNodeKind.CHAPTER,
        CHSourceUnitKind.SUBCHAPTER: IRNodeKind.CHAPTER,
        CHSourceUnitKind.SECTION: IRNodeKind.SECTION,
        CHSourceUnitKind.SUBSECTION: IRNodeKind.SUBSECTION,
        CHSourceUnitKind.PARAGRAPH: IRNodeKind.PARAGRAPH,
        CHSourceUnitKind.SUBPARAGRAPH: IRNodeKind.SUBPARAGRAPH,
        CHSourceUnitKind.ITEM: IRNodeKind.ITEM,
        CHSourceUnitKind.LIST: IRNodeKind.BLOCK,
        CHSourceUnitKind.HEADING: IRNodeKind.HEADING,
        CHSourceUnitKind.CONTENT: IRNodeKind.CONTENT,
        CHSourceUnitKind.INTRO: IRNodeKind.INTRO,
        CHSourceUnitKind.NUM: IRNodeKind.NUM,
        CHSourceUnitKind.P: IRNodeKind.P,
        CHSourceUnitKind.INLINE: IRNodeKind.I,
        CHSourceUnitKind.REFERENCE: IRNodeKind.HCONTAINER,
        CHSourceUnitKind.METADATA: IRNodeKind.HCONTAINER,
        CHSourceUnitKind.TABLE: IRNodeKind.TABLE,
        CHSourceUnitKind.ROW: IRNodeKind.ROW,
        CHSourceUnitKind.CELL: IRNodeKind.CELL,
        CHSourceUnitKind.ANNEX: IRNodeKind.ANNEX,
        CHSourceUnitKind.NOTE: IRNodeKind.BLOCK,
        CHSourceUnitKind.MODIFICATION: IRNodeKind.BLOCK,
        CHSourceUnitKind.QUOTED_STRUCTURE: IRNodeKind.BLOCK,
        CHSourceUnitKind.UNKNOWN: IRNodeKind.HCONTAINER,
    }
    return mapping[kind]


def _normalize_ir_wrappers(node: IRNode) -> IRNode:
    """Remove unlabeled AKN document/body wrappers at the IR waist.

    Fedlex wraps the legal body in ``akomaNtoso → act → body`` containers.
    Those wrappers carry source evidence but are not addressable legal units;
    keeping them as path steps would make a source-index address fail in core
    replay.  Only unlabeled BODY wrappers are flattened, with all child order,
    attrs, and source-unit witnesses preserved.
    """

    children = tuple(_normalize_ir_wrappers(child) for child in node.children)
    if node.kind is IRNodeKind.BODY and node.label is None:
        flattened: list[IRNode] = []
        for child in children:
            if child.kind is IRNodeKind.BODY and child.label is None:
                flattened.extend(child.children)
            else:
                flattened.append(child)
        children = tuple(flattened)
    return IRNode(
        kind=node.kind,
        label=node.label,
        text=node.text,
        attrs=dict(node.attrs),
        children=children,
    )


def _local_name(tag: str) -> tuple[str, str]:
    if tag.startswith("{") and "}" in tag:
        namespace, local = tag[1:].split("}", 1)
        return namespace, local
    return "", tag


def _tokenize(xml_bytes: bytes) -> CHTokenTape:
    tokens: list[CHToken] = []
    position = 0
    length = len(xml_bytes)
    while position < length:
        if xml_bytes[position] != 0x3C:  # '<'
            next_markup = xml_bytes.find(b"<", position)
            end = length if next_markup < 0 else next_markup
            tokens.append(CHToken(CHTokenKind.TEXT, CHByteSpan(position, end), xml_bytes[position:end]))
            position = end
            continue
        if xml_bytes.startswith(b"<!--", position):
            marker = xml_bytes.find(b"-->", position + 4)
            end = length if marker < 0 else marker + 3
            tokens.append(CHToken(CHTokenKind.COMMENT, CHByteSpan(position, end), xml_bytes[position:end]))
            position = end
            continue
        if xml_bytes.startswith(b"<![CDATA[", position):
            marker = xml_bytes.find(b"]]>", position + 9)
            end = length if marker < 0 else marker + 3
            tokens.append(CHToken(CHTokenKind.CDATA, CHByteSpan(position, end), xml_bytes[position:end]))
            position = end
            continue
        quote: int | None = None
        cursor = position + 1
        while cursor < length:
            byte = xml_bytes[cursor]
            if quote is not None:
                if byte == quote:
                    quote = None
            elif byte in (0x22, 0x27):
                quote = byte
            elif byte == 0x3E:
                cursor += 1
                break
            cursor += 1
        end = min(cursor, length)
        raw = xml_bytes[position:end]
        if raw.startswith(b"<?"):
            kind = CHTokenKind.PROCESSING_INSTRUCTION
        elif raw.startswith(b"<!"):
            kind = CHTokenKind.DECLARATION
        elif raw.startswith(b"</"):
            kind = CHTokenKind.END_TAG
        else:
            kind = CHTokenKind.START_TAG
        tokens.append(CHToken(kind, CHByteSpan(position, end), raw))
        position = end
    return CHTokenTape(
        source_digest=leaf_hash("ch_token_source", {"sha256": hashlib.sha256(xml_bytes).hexdigest()}),
        byte_length=length,
        tokens=tuple(tokens),
    )


def _tag_name(raw: bytes) -> str:
    text = raw.decode("utf-8", "replace").strip()
    if text.startswith("</"):
        text = text[2:]
    elif text.startswith("<"):
        text = text[1:]
    text = text.lstrip("?!")
    name = text.split(None, 1)[0].rstrip(">/") if text else ""
    return name.rsplit(":", 1)[-1]


def _element_spans(root: etree._Element, tape: CHTokenTape) -> tuple[CHByteSpan | None, ...]:
    """Pair lexical tags with the hardened tree in document order."""

    elements = tuple(root.iter())
    spans: list[list[int | None]] = [[None, None] for _ in elements]
    stack: list[tuple[int, str, int]] = []
    element_index = 0
    for token_index, token in enumerate(tape.tokens):
        if token.kind is CHTokenKind.START_TAG:
            if element_index >= len(elements):
                continue
            element = elements[element_index]
            local = _local_name(str(element.tag))[1]
            token_local = _tag_name(token.raw)
            spans[element_index][0] = token.span.start
            stack.append((element_index, token_local or local, token_index))
            element_index += 1
            if token.raw.rstrip().endswith(b"/>"):
                spans[stack[-1][0]][1] = token.span.end
                stack.pop()
        elif token.kind is CHTokenKind.END_TAG and stack:
            element_pos = len(stack) - 1
            while element_pos > 0 and stack[element_pos][1] != _tag_name(token.raw):
                element_pos -= 1
            index, _name, _open_token = stack.pop(element_pos)
            spans[index][1] = token.span.end
    return tuple(
        CHByteSpan(start, end) if isinstance(start, int) and isinstance(end, int) and end > start else None
        for start, end in spans
    )


def parse_source_document(artifact: CHArtifactWitness, xml_bytes: bytes) -> CHSourceDocument:
    """Parse one exact AKN artifact into a typed, lossless source dossier unit."""

    if not isinstance(artifact, CHArtifactWitness):
        raise TypeError("artifact must be CHArtifactWitness")
    if type(xml_bytes) is not bytes or not xml_bytes:
        raise ValueError("xml_bytes must be non-empty bytes")
    tape = _tokenize(xml_bytes)
    root = parse_corpus_xml(xml_bytes, recover=False)
    spans = _element_spans(root, tape)
    findings: list[CHSourceFinding] = []
    units: list[CHSourceUnit] = []


    def build(element: etree._Element, parent_id: str | None, path: str, order: int) -> tuple[str, int]:
        namespace, local = _local_name(str(element.tag))
        span = spans[order] if order < len(spans) else None
        raw_eid = element.attrib.get("eId")
        unit_id = leaf_hash(
            "ch_source_unit",
            {
                "artifact_id": artifact.artifact_id,
                "span": [span.start, span.end] if span else None,
                "path": path,
                "local_name": local,
                "raw_eid": raw_eid,
            },
        )
        direct_text = element.text or ""
        full_text = "".join(str(text) for text in element.itertext())
        label = None
        for child in element:
            child_local = _local_name(str(child.tag))[1]
            if child_local == "num":
                raw_label = "".join(str(text) for text in child.itertext()).strip()
                if not raw_label:
                    continue
                if local == "article":
                    normalized_label = _article_numeric_label(raw_label)
                    if normalized_label is not None:
                        label = normalized_label
                        if _article_num_prefix_recovered(raw_label):
                            findings.append(
                                CHSourceFinding(
                                    "ch.source_tree.article_num_prefix_normalized.v1",
                                    "article num prefix normalized while retaining its editorial heading witness",
                                    False,
                                    raw_label,
                                )
                            )
                        elif label != raw_label:
                            findings.append(
                                CHSourceFinding(
                                    "ch.source_tree.article_num_label_normalized.v1",
                                    "article num witness normalized to its stable numeric label",
                                    False,
                                    raw_label,
                                )
                            )
                    else:
                        label = raw_label
                else:
                    label = raw_label
                break
        child_ids: list[str] = []
        next_order = order + 1
        for index, child in enumerate(element):
            child_id, next_order = build(child, unit_id, f"{path}/{_local_name(str(child.tag))[1]}[{index}]", next_order)
            child_ids.append(child_id)
        attrs = tuple(
            sorted(
                (
                    _local_name(str(element.tag))[0],
                    str(key),
                    str(value),
                )
                for key, value in element.attrib.items()
            )
        )
        units.append(
            CHSourceUnit(
                unit_id=unit_id,
                parent_id=parent_id,
                source_path=path,
                local_name=local,
                namespace_uri=namespace,
                kind=_NAME_TO_KIND.get(local, CHSourceUnitKind.UNKNOWN),
                label=label,
                direct_text=direct_text,
                tail_text=element.tail or "",
                full_text=full_text,
                raw_eid=raw_eid,
                span=span,
                attributes=attrs,
                child_ids=tuple(child_ids),
                source_order=order,
            )
        )
        return unit_id, next_order

    root_id, _ = build(root, None, f"/{_local_name(str(root.tag))[1]}[0]", 0)
    if not all(unit.span is not None for unit in units):
        findings.append(
            CHSourceFinding(
                "ch.source.span_pairing_incomplete",
                "one or more parsed elements did not receive a lexical byte span",
                True,
                xml_bytes[:400].decode("utf-8", "replace"),
            )
        )
    if not all(unit.span is not None for unit in units):
        findings.append(
            CHSourceFinding(
                "ch.source_tree.partition.v1",
                "element lexical spans are incomplete; source bytes remain retained but the partition is not complete",
                True,
                xml_bytes[:400].decode("utf-8", "replace"),
            )
        )
    units_sorted = tuple(sorted(units, key=lambda unit: unit.source_order))
    article_count = sum(unit.local_name == "article" for unit in units_sorted)
    if article_count:
        findings.append(
            CHSourceFinding(
                "ch.source.akn_article_to_section.v1",
                f"{article_count} AKN article node(s) mapped to core SECTION with source evidence retained",
                False,
            )
        )
    unknown_count = sum(unit.kind is CHSourceUnitKind.UNKNOWN for unit in units_sorted)
    if unknown_count:
        findings.append(
            CHSourceFinding(
                "ch.source.unknown_element_preserved",
                f"{unknown_count} unknown AKN element(s) preserved as typed source units",
                True,
                ", ".join(sorted({unit.local_name for unit in units_sorted if unit.kind is CHSourceUnitKind.UNKNOWN}))[:400],
            )
        )
    expression = adapt_expression_ref(artifact.work_uri, artifact.language)
    return CHSourceDocument(
        artifact=artifact,
        language=artifact.language,
        expression_id=expression.derived_id(),
        root_unit_id=root_id,
        units=units_sorted,
        token_tape=tape,
        findings=tuple(findings),
    )


__all__ = [
    "CHByteSpan",
    "CHSourceDocument",
    "CHSourcePartition",
    "CHSourceFinding",
    "CHSourceUnit",
    "CHSourceUnitKind",
    "CHToken",
    "CHTokenKind",
    "CHTokenTape",
    "parse_source_document",
]
