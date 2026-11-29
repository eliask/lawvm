"""Shared XML/AKN ingress helpers for LawVM IR construction."""

import re
from dataclasses import dataclass, field
from typing import Any
from collections.abc import Callable

import lxml.etree as etree

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.ir_helpers import (
    irnode_to_text,
    kind_for_tag as _kind_for_tag,
    kind_for_tag_or_diagnostic as _kind_for_tag_or_diagnostic,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.ir import IRNode, IRStatute

# ---------------------------------------------------------------------------
# Ingest observation + coverage carriers (token_structure plane)
# ---------------------------------------------------------------------------
#
# The XML→IR ingest boundary previously dropped unknown childless source
# elements and re-parented/merged/labelled tree shape with no witness. These
# carriers turn each such silent drop/guess into a witnessed one: a typed
# IngestObservation (registry code) reachable from a public surface
# (IRStatute.metadata["xml_ingest_observations"]) plus a TokenPartitionCoverage
# account whose is_partition() makes a dropped source unit visible against the
# total of source child elements seen.

# Registry codes (see core/observation_registry.py SCAN.XML_INGEST_* block).
INGEST_DROPPED_CHILD = "SCAN.XML_INGEST_DROPPED_CHILD"
INGEST_UNKNOWN_TAG = "SCAN.XML_INGEST_UNKNOWN_TAG"
INGEST_POSITIONAL_LABEL = "SCAN.XML_INGEST_POSITIONAL_LABEL"
INGEST_STRUCTURAL_REPAIR = "SCAN.XML_INGEST_STRUCTURAL_REPAIR"
INGEST_CONTINUATION_MERGE_VETO = "SCAN.XML_INGEST_CONTINUATION_MERGE_VETO"

# A frontend continuation veto: given the first text of a content-only
# paragraph that the numbered-item continuation merge would otherwise fold into
# the preceding numbered item, return the id of the frontend drafting rule that
# keeps it a separate unit, or ``None``.  The language facts such a rule reads
# belong to the frontend; ingest records the verdict and does not interpret it.
type ContinuationVeto = Callable[[str], str | None]

# Unknown source tags remain source-pathology evidence, but their text must not
# cross the XML→IR waist as a bare string masquerading as ``IRNodeKind``.  The
# recovery is deliberately named and carries the source tag so a later phase
# can classify or reject it without re-scanning the XML surface.
_UNKNOWN_TAG_CONTENT_RULE = "xml_ingest_unknown_tag_content_preservation_v1"


@dataclass(frozen=True, slots=True)
class IngestObservation:
    """One witnessed event at the XML→IR ingest boundary.

    ``code`` is a governed registry code; ``family`` mirrors the registry
    family for consumers that bucket by family without a registry lookup.
    ``detail`` carries the witness fields (tag, snippet, assigned label, repair
    rule). A diagnostic about source text MUST embed the offending snippet
    (truncated) so triage never requires re-running ingest.
    """

    code: str
    family: str
    detail: FrozenDict = field(default_factory=FrozenDict)

    def as_dict(self) -> dict[str, Any]:
        envelope = {"kind": self.code, "family": self.family, "phase": "ingest"}
        collisions = sorted(k for k in self.detail if k in envelope)
        if collisions:
            raise ValueError(
                f"IngestObservation.detail keys {collisions} collide with reserved "
                f"envelope keys for code {self.code!r}; rename the detail field "
                f"(e.g. 'kind' -> 'node_kind')"
            )
        out: dict[str, Any] = dict(envelope)
        out.update(dict(self.detail))
        return out


@dataclass(slots=True)
class TokenPartitionCoverage:
    """Totality account over source child elements seen during ingest.

    Every source child element examined in a structural node's child loop is
    classified into exactly one bucket: ``owned`` (became an IR child),
    ``benign`` (text-empty unknown element intentionally not carried — none
    today; reserved), or ``dropped`` (unknown childless element silently lost
    before this fix — now witnessed). ``is_partition()`` checks the buckets sum
    to the total, the checkable totality form: a dropped source unit can no
    longer vanish from the account.
    """

    total: int = 0
    owned: int = 0
    benign: int = 0
    dropped: int = 0

    def record_owned(self) -> None:
        self.total += 1
        self.owned += 1

    def record_dropped(self) -> None:
        self.total += 1
        self.dropped += 1

    def is_partition(self) -> bool:
        return self.total == self.owned + self.benign + self.dropped

    def as_dict(self) -> dict[str, int]:
        return {
            "total": self.total,
            "owned": self.owned,
            "benign": self.benign,
            "dropped": self.dropped,
        }


@dataclass(slots=True)
class _IngestSink:
    """Mutable collector threaded through the recursive ingest.

    Kept internal: ``xml_to_ir_node`` accepts an optional sink so observations
    and the coverage account can be surfaced by the top-level entry
    (``xml_body_to_ir``) without changing the public bare-IRNode return type
    that the many recursive/external callers depend on.
    """

    observations: list[IngestObservation] = field(default_factory=list)
    coverage: TokenPartitionCoverage = field(default_factory=TokenPartitionCoverage)

    def emit(self, code: str, family: str, **detail: Any) -> None:
        self.observations.append(
            IngestObservation(code=code, family=family, detail=FrozenDict(detail))
        )


def _unknown_tag_content_node(tag: str, text: str) -> IRNode:
    """Carry non-empty text from an unmapped XML tag in a typed IR node.

    The source tag and named recovery rule are witnesses, not replay
    authority. ``CONTENT`` is the only neutral semantic kind available for
    text whose structural vocabulary is unresolved; the accompanying
    ``INGEST_UNKNOWN_TAG`` observation keeps strict/review consumers from
    treating this recovery as a proven structural classification.
    """

    return IRNode(
        kind=IRNodeKind.CONTENT,
        text=text,
        attrs={
            "lawvm_source_unknown_tag": tag,
            "lawvm_source_normalization_rule": _UNKNOWN_TAG_CONTENT_RULE,
        },
    )


_TEXT_LEAF_TAGS = {
    IRNodeKind.CONTENT,
    IRNodeKind.INTRO,
    IRNodeKind.HEADING,
    IRNodeKind.NUM,
    IRNodeKind.P,
    IRNodeKind.I,
}
_STRUCTURAL_TAGS = {
    IRNodeKind.BODY,
    IRNodeKind.CHAPTER,
    IRNodeKind.PART,
    IRNodeKind.SECTION,
    IRNodeKind.SUBSECTION,
    IRNodeKind.PARAGRAPH,
    IRNodeKind.SUBPARAGRAPH,
    IRNodeKind.BLOCK,
    IRNodeKind.HCONTAINER,
    IRNodeKind.APPENDIX,
    IRNodeKind.SCHEDULE,
}

_TOP_LEVEL_SUPPLEMENT_TAGS = {
    "schedule",
    "appendix",
    "annex",
}

_SUPPORTED_TOP_LEVEL_SUPPLEMENT_KINDS = {
    IRNodeKind.APPENDIX,
    IRNodeKind.SCHEDULE,
}

_TABLE_TAG_TO_KIND: dict[str, IRNodeKind] = {
    "tr": IRNodeKind.ROW,
    "td": IRNodeKind.CELL,
    "th": IRNodeKind.HEADER_CELL,
}
_NUM_DECORATION_RE = re.compile(r"[)\s§]")


def _tag(el: etree._Element) -> str:
    return str(el.tag).split("}")[-1]


def _known_ir_kind(tag: str) -> IRNodeKind | None:
    return _kind_for_tag(tag)


def _norm_num(text: str) -> str:
    """Normalize a legal coordinate label (e.g. '12 a §' -> '12a')."""
    return _NUM_DECORATION_RE.sub("", text or "").strip().lower()


def _node_label(
    el: etree._Element,
    tag: str,
    label_postprocessor: Callable[[str, str], str] | None = None,
) -> str | None:
    """Extract the canonical label for a structural AKN element."""
    if tag == "hcontainer":
        return None
    num_el = el.find("{*}num")
    if num_el is not None:
        num_text = "".join(str(_t) for _t in num_el.itertext()).strip()
        if num_text:
            norm = _norm_num(num_text)
            if label_postprocessor is not None:
                norm = label_postprocessor(tag, norm)
            return norm
    return None


def _collapse_text(el: etree._Element) -> str:
    """Collect all text from an XML element, ensuring whitespace between sibling elements."""
    fragments: list[str] = []

    def _collect(elem: etree._Element) -> None:
        if elem.text:
            fragments.append(elem.text)
        children = list(elem)
        for i, child in enumerate(children):
            _collect(child)
            if child.tail:
                fragments.append(child.tail)
            elif i < len(children) - 1:
                fragments.append(" ")

    _collect(el)
    return " ".join("".join(fragments).split())


def _collapse_direct_text(el: etree._Element) -> str:
    """Collect only an element's own text and child tails.

    Unknown wrapper tags are represented as typed content *and* retain parsed
    descendants. Using ``_collapse_text`` for both would duplicate descendant
    text in ``irnode_to_text``; this helper keeps mixed-content witnesses
    without re-reading child semantics.
    """

    fragments = [el.text or ""]
    fragments.extend(child.tail or "" for child in el)
    return " ".join("".join(fragments).split())


def xml_element_to_text(el: Any) -> str:
    """Extract text from an lxml element, consistent with irnode_to_text.

    This is the canonical oracle-side text extractor for comparison paths.
    It converts the element to an IRNode via ``xml_to_ir_node`` and then
    applies ``irnode_to_text``, ensuring that oracle text extraction produces
    identical output to replay IR text extraction for the same content.

    Use this function wherever oracle lxml elements are compared against replay
    IRNodes (diff, bench, evidence pipelines). Do NOT use it for metadata,
    titles, johtolause, or other non-comparison extractions — those callers
    have their own appropriate extraction patterns.

    Args:
        el: An lxml ``_Element`` representing an AKN section, subsection, or
            any other structural unit extracted from a Finlex oracle XML tree.

    Returns:
        Flat text string consistent with what ``irnode_to_text`` would produce
        if the same element were converted via ``xml_to_ir_node``.
    """
    ir = xml_to_ir_node(el)
    return irnode_to_text(ir)


_POSITIONAL_LABEL_KINDS = {IRNodeKind.SUBSECTION, IRNodeKind.PARAGRAPH}

def _paragraph_has_num(node: IRNode) -> bool:
    return any(child.kind == IRNodeKind.NUM for child in node.children)


def _paragraph_is_content_only(node: IRNode) -> bool:
    return (
        node.kind == IRNodeKind.PARAGRAPH
        and not _paragraph_has_num(node)
        and all(child.kind == IRNodeKind.CONTENT for child in node.children)
    )


def _paragraph_last_text(node: IRNode) -> str:
    for child in reversed(node.children):
        text = irnode_to_text(child).strip()
        if text:
            return text
    return node.text.strip()


def _paragraph_ends_with_terminal_punctuation(node: IRNode) -> bool:
    tail = _paragraph_last_text(node)
    return bool(tail) and tail[-1] in ".;:"


def _paragraph_first_text(node: IRNode) -> str:
    """Return the first non-empty text segment of a paragraph's children."""
    for child in node.children:
        text = irnode_to_text(child).strip()
        if text:
            return text
    return node.text.strip() if node.text else ""


def _merge_split_numbered_paragraph_continuations(
    children: list[IRNode],
    sink: _IngestSink | None = None,
    continuation_veto: ContinuationVeto | None = None,
) -> list[IRNode]:
    """Fold a content-only paragraph into the preceding unterminated numbered item.

    ``continuation_veto`` lets a frontend keep a candidate paragraph separate
    (e.g. a closing clause that governs the whole list); each veto is witnessed
    as ``INGEST_CONTINUATION_MERGE_VETO`` with the frontend rule id.
    """
    merged: list[IRNode] = []
    for child in children:
        if (
            merged
            and child.kind == IRNodeKind.PARAGRAPH
            and _paragraph_is_content_only(child)
            and not _paragraph_last_text(child).endswith(":")
            and merged[-1].kind == IRNodeKind.PARAGRAPH
            and _paragraph_has_num(merged[-1])
            and not _paragraph_ends_with_terminal_punctuation(merged[-1])
        ):
            prev = merged[-1]
            first_text = _paragraph_first_text(child)
            veto_rule = continuation_veto(first_text) if continuation_veto is not None else None
            if veto_rule is not None:
                if sink is not None:
                    sink.emit(
                        INGEST_CONTINUATION_MERGE_VETO,
                        "audit",
                        declined_repair="merge_split_numbered_paragraph_continuation",
                        rule_id=veto_rule,
                        after_label=prev.label,
                        snippet=first_text[:400],
                    )
                merged.append(child)
                continue
            if sink is not None:
                sink.emit(
                    INGEST_STRUCTURAL_REPAIR,
                    "recovery",
                    repair="merge_split_numbered_paragraph_continuation",
                    into_label=prev.label,
                    merged_snippet=first_text[:400],
                )
            merged[-1] = IRNode(
                kind=prev.kind,
                label=prev.label,
                text=prev.text,
                attrs=prev.attrs,
                children=prev.children + child.children,
            )
            continue
        merged.append(child)
    return merged


def _rehome_orphaned_letter_paragraphs(
    children: list[IRNode],
    sink: _IngestSink | None = None,
) -> list[IRNode]:
    """Heal Finlex source encoding errors where lettered subparagraph items are
    mis-encoded as paragraph siblings of the containing numbered paragraph.

    Pattern (e.g. 2025/1178 §2 mom.1): a numbered paragraph (1)) has
    subparagraph children a) and b), but items c) and d) are encoded as sibling
    paragraphs at the subsection level.  The letter sequence continuity is the
    key signal — if the next sibling paragraph has a single-letter label that
    immediately follows the last subparagraph of the preceding paragraph, it
    belongs inside that paragraph as an additional subparagraph.
    """
    rewritten: list[IRNode] = []
    for child in children:
        if (
            child.kind == IRNodeKind.PARAGRAPH
            and child.label is not None
            and len(child.label) == 1
            and child.label.isalpha()
            and rewritten
            and rewritten[-1].kind == IRNodeKind.PARAGRAPH
        ):
            prev = rewritten[-1]
            prev_subparas = [c for c in prev.children if c.kind == IRNodeKind.SUBPARAGRAPH]
            if prev_subparas:
                last_label = prev_subparas[-1].label or ""
                if (
                    len(last_label) == 1
                    and last_label.isalpha()
                    and ord(child.label) == ord(last_label) + 1
                ):
                    if sink is not None:
                        sink.emit(
                            INGEST_STRUCTURAL_REPAIR,
                            "recovery",
                            repair="rehome_orphaned_letter_paragraph",
                            rehomed_label=child.label,
                            after_subparagraph=last_label,
                            into_paragraph=prev.label,
                        )
                    new_subpara = IRNode(
                        kind=IRNodeKind.SUBPARAGRAPH,
                        label=child.label,
                        text=child.text,
                        attrs=child.attrs,
                        children=child.children,
                    )
                    rewritten[-1] = IRNode(
                        kind=prev.kind,
                        label=prev.label,
                        text=prev.text,
                        attrs=prev.attrs,
                        children=prev.children + (new_subpara,),
                    )
                    continue
        rewritten.append(child)
    return rewritten


def _absorb_orphaned_subsections_into_preceding_section(
    children: list[IRNode],
    sink: _IngestSink | None = None,
) -> list[IRNode]:
    """Absorb orphaned subsection nodes into their preceding sibling section.

    A small number of finlex source XMLs have malformed structure where
    ``<subsection>`` elements appear as direct children of a body/chapter/
    hcontainer element, immediately following a ``<section>`` that was closed
    before its subsections (e.g. ``<section><num>6 §</num></section>`` followed
    by sibling ``<subsection>``).  Reparent them to the preceding section.
    Positional labels (1, 2, …) are assigned to unlabelled absorbed subsections
    continuing any that are already in the section.
    """
    result: list[IRNode] = []
    for child in children:
        if (
            child.kind == IRNodeKind.SUBSECTION
            and result
            and result[-1].kind == IRNodeKind.SECTION
        ):
            prev = result[-1]
            absorbed = child
            assigned_label: str | None = None
            if absorbed.label is None:
                existing = sum(1 for c in prev.children if c.kind == IRNodeKind.SUBSECTION)
                assigned_label = str(existing + 1)
                absorbed = IRNode(
                    kind=absorbed.kind,
                    label=assigned_label,
                    text=absorbed.text,
                    attrs=absorbed.attrs,
                    children=absorbed.children,
                )
            if sink is not None:
                sink.emit(
                    INGEST_STRUCTURAL_REPAIR,
                    "recovery",
                    repair="absorb_orphaned_subsection_into_preceding_section",
                    into_section=prev.label,
                    positional_label=assigned_label,
                    absorbed_snippet=irnode_to_text(absorbed)[:400],
                )
            result[-1] = IRNode(
                kind=prev.kind,
                label=prev.label,
                text=prev.text,
                attrs=prev.attrs,
                children=tuple(list(prev.children) + [absorbed]),
            )
        else:
            result.append(child)
    return result


def _split_trailing_content_only_paragraphs_into_subsections(children: list[IRNode]) -> list[IRNode]:
    """Split later-moment paragraphs out of list-shaped subsections at section level."""
    rewritten: list[IRNode] = []
    for child in children:
        if child.kind != IRNodeKind.SUBSECTION:
            rewritten.append(child)
            continue

        paragraphs = [c for c in child.children if c.kind == IRNodeKind.PARAGRAPH]
        if not paragraphs:
            rewritten.append(child)
            continue

        numbered_positions = [
            i for i, c in enumerate(child.children) if c.kind == IRNodeKind.PARAGRAPH and _paragraph_has_num(c)
        ]
        if not numbered_positions:
            rewritten.append(child)
            continue

        last_numbered_idx = numbered_positions[-1]
        last_numbered_para = child.children[last_numbered_idx]
        trailing = child.children[last_numbered_idx + 1 :]
        if not trailing:
            rewritten.append(child)
            continue
        if not _paragraph_ends_with_terminal_punctuation(last_numbered_para):
            rewritten.append(child)
            continue
        if not all(_paragraph_is_content_only(node) for node in trailing):
            rewritten.append(child)
            continue

        rewritten.append(
            IRNode(
                kind=child.kind,
                label=child.label,
                text=child.text,
                attrs=child.attrs,
                children=child.children[: last_numbered_idx + 1],
            )
        )
        for trailing_para in trailing:
            rewritten.append(
                IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    children=tuple(trailing_para.children),
                )
            )
    return rewritten


def _xml_table_to_ir(el: etree._Element) -> IRNode:
    rows: list[IRNode] = []
    for child in el:
        child_tag = _tag(child)
        if child_tag != "tr":
            continue
        cells: list[IRNode] = []
        for td in child:
            td_tag = _tag(td)
            ir_kind = _TABLE_TAG_TO_KIND.get(td_tag)
            if ir_kind is None:
                continue
            cell_text = _collapse_text(td).strip()
            cell_attrs: dict[str, Any] = {}
            rowspan = td.get("rowspan")
            colspan = td.get("colspan")
            if rowspan and rowspan != "1":
                cell_attrs["rowspan"] = rowspan
            if colspan and colspan != "1":
                cell_attrs["colspan"] = colspan
            cells.append(IRNode(kind=ir_kind, text=cell_text, attrs=cell_attrs))
        if cells:
            rows.append(IRNode(kind=IRNodeKind.ROW, children=tuple(cells)))
    return IRNode(kind=IRNodeKind.TABLE, children=tuple(rows))


def _require_irnode_kind(node: IRNode) -> IRNode:
    if node.kind is None or node.kind == "":
        raise ValueError("resulting IRNode must have a kind")
    return node


def xml_to_ir_node(
    el: etree._Element,
    label_postprocessor: Callable[[str, str], str] | None = None,
    sink: _IngestSink | None = None,
    *,
    continuation_veto: ContinuationVeto | None = None,
) -> IRNode:
    if el is None:
        raise ValueError("XML element must not be None")
    return _require_irnode_kind(
        _xml_to_ir_node_impl(el, label_postprocessor, sink, continuation_veto)
    )


def _xml_to_ir_node_impl(
    el: etree._Element,
    label_postprocessor: Callable[[str, str], str] | None = None,
    sink: _IngestSink | None = None,
    continuation_veto: ContinuationVeto | None = None,
) -> IRNode:
    tag_str = _tag(el)
    tag = IRNodeKind(tag_str)
    label = _node_label(el, tag_str, label_postprocessor)
    attrs = {k.split("}")[-1]: v for k, v in el.attrib.items()}

    if tag == IRNodeKind.HCONTAINER and attrs.get("name") == "omission":
        return IRNode(kind=IRNodeKind.OMISSION, label=label, attrs=attrs)

    if tag in _TEXT_LEAF_TAGS:
        has_table = any(_tag(child) == "table" for child in el)
        if has_table:
            text_parts: list[str] = []
            table_children: list[IRNode] = []
            for child in el:
                if _tag(child) == "table":
                    table_children.append(_xml_table_to_ir(child))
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
                attrs=FrozenDict(attrs),
                children=tuple(table_children),
            )
        return IRNode(kind=tag, label=label, text=_collapse_text(el), attrs=attrs)

    if tag == IRNodeKind.TABLE:
        return _xml_table_to_ir(el)

    children: list[IRNode] = []
    for child in el:
        child_tag = _tag(child)
        child_kind, unknown_tag = _kind_for_tag_or_diagnostic(child_tag)
        if child_kind == IRNodeKind.TABLE:
            children.append(_xml_table_to_ir(child))
            if sink is not None:
                sink.coverage.record_owned()
        elif child_kind in _STRUCTURAL_TAGS or child_kind in _TEXT_LEAF_TAGS:
            children.append(
                _xml_to_ir_node_impl(child, label_postprocessor, sink, continuation_veto)
            )
            if sink is not None:
                sink.coverage.record_owned()
        else:
            text = _collapse_text(child)
            if unknown_tag is not None and sink is not None:
                sink.emit(
                    INGEST_UNKNOWN_TAG,
                    "source_pathology",
                    tag=child_tag,
                    message=unknown_tag.message,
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
                # Rank-7 site: an unknown childless element whose text collapsed to
                # '' was previously dropped with no record. Witness it as a dropped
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
        if tag == IRNodeKind.SECTION:
            children = _split_trailing_content_only_paragraphs_into_subsections(children)
        counters: dict[IRNodeKind, int] = {}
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
                        snippet=irnode_to_text(child)[:400],
                    )
                children[i] = IRNode(
                    kind=child.kind,
                    label=assigned,
                    text=child.text,
                    attrs=child.attrs,
                    children=child.children,
                )
        if tag == IRNodeKind.SUBSECTION:
            children = _merge_split_numbered_paragraph_continuations(
                children, sink, continuation_veto
            )
            children = _rehome_orphaned_letter_paragraphs(children, sink)

    return IRNode(
        kind=tag,
        label=label,
        text="" if tag in _STRUCTURAL_TAGS else _collapse_text(el),
        attrs=FrozenDict(attrs),
        children=tuple(children),
    )


def xml_body_to_ir(
    tree: etree._Element,
    label_postprocessor: Callable[[str, str], str] | None = None,
) -> IRStatute:
    num_el = tree.find(".//{*}docNumber")
    title_el = tree.find(".//{*}docTitle")
    body_el = tree.find(".//{*}body")
    statute_id = num_el.text.strip() if num_el is not None and num_el.text else "0/0"
    title = _collapse_text(title_el) if title_el is not None else "Unknown"
    supplements: list[IRNode] = []
    ingest_observations: list[dict[str, Any]] = []
    sink = _IngestSink()
    if body_el is not None and body_el is not tree:
        for child in tree:
            child_tag = _tag(child)
            if child_tag not in _TOP_LEVEL_SUPPLEMENT_TAGS:
                continue
            child_kind = _known_ir_kind(child_tag)
            if child_kind in _SUPPORTED_TOP_LEVEL_SUPPLEMENT_KINDS:
                supplements.append(xml_to_ir_node(child, label_postprocessor, sink))
                continue
            ingest_observations.append(
                {
                    "kind": "XML_INGEST.UNSUPPORTED_TOP_LEVEL_SUPPLEMENT",
                    "family": "source_pathology",
                    "phase": "ingest",
                    "tag": child_tag,
                    "message": "Top-level supplement tag is not mapped to a supported IR supplement kind.",
                }
            )
    if body_el is None:
        body_node = xml_to_ir_node(tree, label_postprocessor, sink)
    else:
        body_node = xml_to_ir_node(body_el, label_postprocessor, sink)
    # Fold the witnessed ingest observations (dropped children, unknown tags,
    # positional labels, structural repairs) gathered during recursion into the
    # same metadata channel the supplement observations already use, so every
    # silent drop/guess is reachable from a public surface.
    ingest_observations.extend(obs.as_dict() for obs in sink.observations)
    metadata: dict[str, Any] = {}
    if ingest_observations:
        metadata["xml_ingest_observations"] = tuple(ingest_observations)
    # The structure-side totality account: buckets sum to total of source child
    # elements seen, so a dropped source unit is visible (is_partition()). Only
    # surfaced when something was actually dropped — a clean partition
    # (dropped==0) is the benign default and would otherwise add metadata to
    # every statute. The account is always computed; it is published when it
    # carries a drop the consumer must see.
    if sink.coverage.dropped:
        metadata["xml_ingest_coverage"] = sink.coverage.as_dict()
    return IRStatute(statute_id=statute_id, title=title, body=body_node, supplements=tuple(supplements), metadata=metadata)
