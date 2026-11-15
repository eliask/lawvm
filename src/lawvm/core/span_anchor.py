"""Span-level anchoring for sub-section content (L0 preparation).

Provides stable, content-addressed anchors below section level.
Upper layers (L1-L5) can attach interpretive claims, practice
observations, and case law references to these anchors.

Design decisions:
- Anchors are content-addressed: same text at same structural
  position = same anchor. This survives editorial reformatting
  but changes when content changes (correct -- the claim may
  no longer apply).
- Uses LegalAddress for section_address, consistent with the stored address
  model in core.
- Walks only immediate children and one level of nesting
  (subsection->items, paragraph->items). Deeper nesting can
  be added when upper layers require it.

API tier
--------
Stable anchoring contract for below-section references. Coverage depth may
expand later, but the anchoring model itself is intended to remain shared.
"""

import hashlib
from dataclasses import dataclass
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind, SpanKind

# Map IR node kinds to the governed span-anchor vocabulary.
# Upper layers use these typed values to filter anchors
# (e.g. all headings or all items in subsection 2).
_KIND_MAP: dict[IRNodeKind, SpanKind] = {
    IRNodeKind.SUBSECTION: SpanKind.SUBSECTION,
    IRNodeKind.PARAGRAPH: SpanKind.PARAGRAPH,
    IRNodeKind.ITEM: SpanKind.ITEM,
    IRNodeKind.HEADING: SpanKind.HEADING,
    IRNodeKind.INTRO: SpanKind.INTRO,
    IRNodeKind.P: SpanKind.SENTENCE,
    IRNodeKind.CONTENT: SpanKind.SENTENCE,
    IRNodeKind.SUBPARAGRAPH: SpanKind.SUBPARAGRAPH,
}

# Kinds that are deliberately NOT span-anchored. These are structural
# containers (resolved one section at a time elsewhere), table/markup
# scaffolding, or kinds carried only as editorial context. Listing them
# explicitly -- rather than relying on a `.get()->None` fall-through -- keeps
# the dispatch a *closed* decision: a newly added IRNodeKind that is neither
# anchorable nor explicitly non-anchorable raises a named diagnostic instead
# of being silently dropped (= no anchor -> upper layers cannot bind claims).
_NON_ANCHORABLE_KINDS: frozenset[IRNodeKind] = frozenset(
    {
        IRNodeKind.BODY,
        IRNodeKind.CHAPTER,
        IRNodeKind.PART,
        IRNodeKind.SECTION,
        IRNodeKind.DIVISION,
        IRNodeKind.SUBDIVISION,
        IRNodeKind.SCHEDULE,
        IRNodeKind.SCHEDULE_ENTRY,
        IRNodeKind.APPENDIX,
        IRNodeKind.ANNEX,
        IRNodeKind.BLOCK,
        IRNodeKind.HCONTAINER,
        IRNodeKind.NUM,
        IRNodeKind.I,
        IRNodeKind.OMISSION,
        IRNodeKind.CROSS_HEADING,
        IRNodeKind.CROSSHEADING,
        IRNodeKind.WRAP_UP,
        IRNodeKind.SENTENCE,
        IRNodeKind.RECITAL,
        IRNodeKind.PREAMBLE,
        IRNodeKind.P1GROUP,
        IRNodeKind.PGROUP,
        IRNodeKind.FINAL,
        IRNodeKind.TABLE,
        IRNodeKind.ROW,
        IRNodeKind.CELL,
        IRNodeKind.HEADER_CELL,
    }
)


class UnmappedSpanAnchorKindError(ValueError):
    """Raised when an IRNodeKind has no span-anchor classification.

    Self-evidencing: the message embeds the offending kind. A kind reaching
    this point is neither in ``_KIND_MAP`` (anchorable) nor in
    ``_NON_ANCHORABLE_KINDS`` (deliberately skipped); silently dropping it
    would deny upper layers an anchor to bind claims/refs to.
    """


def _span_kind_for(kind: "IRNodeKind | str") -> SpanKind | None:  # pep649-forward-ref: runtime-name / icontract
    """Return the SpanKind for a node kind, or None when deliberately skipped.

    Fails loud (``UnmappedSpanAnchorKindError``) on any kind that is neither
    explicitly anchorable nor explicitly non-anchorable, so a newly introduced
    IRNodeKind cannot be silently denied a span anchor.
    """
    resolved: IRNodeKind
    if isinstance(kind, IRNodeKind):
        resolved = kind
    else:
        try:
            resolved = IRNodeKind(kind)
        except ValueError:
            raise UnmappedSpanAnchorKindError(
                f"span anchoring received an unknown raw IR node kind "
                f"{kind!r} (not a member of IRNodeKind); cannot decide whether "
                f"it is span-anchorable"
            ) from None
    span_kind = _KIND_MAP.get(resolved)
    if span_kind is not None:
        return span_kind
    if resolved in _NON_ANCHORABLE_KINDS:
        return None
    raise UnmappedSpanAnchorKindError(
        f"IR node kind {resolved!r} has no span-anchor classification "
        f"(neither in _KIND_MAP nor _NON_ANCHORABLE_KINDS in span_anchor.py); "
        f"silently dropping it would leave upper layers unable to attach "
        f"claims/refs to spans of this kind"
    )


# Kinds whose children should also be anchored (one level of nesting).
_NESTED_PARENT_KINDS = frozenset({IRNodeKind.SUBSECTION, IRNodeKind.PARAGRAPH})


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SpanAnchor:
    """A stable anchor to a sub-section text span.

    Anchors are content-addressed: same text at same structural position =
    same anchor. This survives editorial reformatting but changes when
    content changes, which is correct because the claim may no longer apply.
    """

    # Structural position
    section_address: LegalAddress
    span_kind: SpanKind
    span_index: int  # 0-based index within parent

    # Content fingerprint
    text_hash: str  # SHA-256 of normalized span text
    text_preview: str  # first 80 chars for human readability
    span_path: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if self.span_path and self.span_path[-1] != self.span_index:
            raise ValueError(
                "SpanAnchor.span_path must terminate at span_index"
            )

    @property
    def anchor_id(self) -> str:
        """Stable content-addressed anchor ID (24 hex chars)."""
        path = self.span_path or (self.span_index,)
        path_part = ".".join(str(i) for i in path)
        raw = (
            f"{self.section_address}/"
            f"{self.span_kind.value}:{path_part}:{self.text_hash[:16]}"
        )
        return hashlib.sha256(raw.encode()).hexdigest()[:24]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SectionAnchors:
    """All span anchors for one section."""

    section_address: LegalAddress
    anchors: tuple[SpanAnchor, ...] = ()
    content_hash: str = ""  # whole-section hash for quick change detection


def _text_hash(text: str) -> str:
    """SHA-256 hex digest of text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def extract_span_anchors(section_ir: "IRNode", section_address: LegalAddress) -> SectionAnchors:  # pep649-forward-ref: runtime-name / icontract
    """Extract all span-level anchors from a section IRNode.

    Walks the section's children (subsections, paragraphs, items)
    and creates a SpanAnchor for each addressable sub-element.
    Also anchors nested children one level deep (items within
    subsections, items within paragraphs).
    """
    from lawvm.core.ir_helpers import irnode_content_hash, irnode_to_text

    anchors = []

    for i, child in enumerate(section_ir.children):
        span_kind = _span_kind_for(child.kind)
        if span_kind is None:
            continue
        text = irnode_to_text(child).strip()
        if not text:
            continue
        anchors.append(
            SpanAnchor(
                section_address=section_address,
                span_kind=span_kind,
                span_index=i,
                span_path=(i,),
                text_hash=_text_hash(text),
                text_preview=text[:80],
            )
        )

        # Anchor nested children within subsections/paragraphs
        if child.kind in _NESTED_PARENT_KINDS:
            for j, grandchild in enumerate(child.children):
                gc_kind = _span_kind_for(grandchild.kind)
                if gc_kind is None:
                    continue
                gc_text = irnode_to_text(grandchild).strip()
                if not gc_text:
                    continue
                anchors.append(
                    SpanAnchor(
                        section_address=section_address,
                        span_kind=gc_kind,
                        span_index=j,
                        span_path=(i, j),
                        text_hash=_text_hash(gc_text),
                        text_preview=gc_text[:80],
                    )
                )

    section_hash = irnode_content_hash(section_ir)
    return SectionAnchors(
        section_address=section_address,
        anchors=tuple(anchors),
        content_hash=section_hash,
    )


def extract_all_anchors(body_ir: "IRNode") -> dict[LegalAddress, SectionAnchors]:  # pep649-forward-ref: runtime-name / icontract
    """Extract span anchors for all sections in a statute body.

    Walks body_ir.children (chapters, parts, sections at body level).
    For each section-kind child encountered (directly or within chapters/parts),
    calls extract_span_anchors.

    Returns a dict mapping LegalAddress -> SectionAnchors.
    """
    result: dict[LegalAddress, SectionAnchors] = {}

    def _append_path(path_prefix: tuple[tuple[str, str], ...], node: "IRNode") -> tuple[tuple[str, str], ...]:  # pep649-forward-ref: runtime-name / icontract
        label = node.label or "?"
        return path_prefix + ((node.kind.value, label),)

    def _walk(node: "IRNode", path_prefix: tuple[tuple[str, str], ...]) -> None:  # pep649-forward-ref: runtime-name / icontract
        for child in node.children:
            if child.kind == IRNodeKind.SECTION:
                addr = LegalAddress(path=_append_path(path_prefix, child))
                result[addr] = extract_span_anchors(child, addr)
            elif child.kind in (IRNodeKind.CHAPTER, IRNodeKind.PART, IRNodeKind.BODY):
                _walk(child, _append_path(path_prefix, child))

    _walk(body_ir, ())
    return result
