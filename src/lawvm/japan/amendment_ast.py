"""Typed Japan-local amendment AST carriers.

The canonical recognizer lives in :mod:`lawvm.japan.amendment_parser`; this
module owns the stable typed waist and the historical exact-quote entry point.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from lawvm.core.stage_result import Residual, StageResult
from lawvm.japan.house_text import JPHouseManifestation, JPHouseSourceUnit


@dataclass(frozen=True, slots=True)
class JPSourceSpan:
    unit_id: str
    char_start: int
    char_end: int

    def __post_init__(self) -> None:
        if not self.unit_id:
            raise ValueError("JPSourceSpan.unit_id must be non-empty")
        if self.char_start < 0 or self.char_end <= self.char_start:
            raise ValueError("JPSourceSpan must be a non-empty half-open span")

    def as_tuple(self) -> tuple[int, int]:
        return (self.char_start, self.char_end)


@dataclass(frozen=True, slots=True)
class JPWorkReference:
    law_number: str
    text: str
    span: JPSourceSpan
    rule_id: str = "japan.amendment.target_work.direct.v1"

    def __post_init__(self) -> None:
        if type(self.law_number) is not str or not self.law_number.strip():
            raise ValueError("JPWorkReference.law_number must be non-empty text")
        if type(self.text) is not str or not self.text.strip():
            raise ValueError("JPWorkReference.text must be non-empty text")
        if type(self.span) is not JPSourceSpan:
            raise TypeError("JPWorkReference.span must be JPSourceSpan")
        if type(self.rule_id) is not str or not self.rule_id.strip():
            raise ValueError("JPWorkReference.rule_id must be non-empty text")


@dataclass(frozen=True, slots=True)
class JPAmendingProvisionReference:
    """Typed context for the provision of the amending enactment.

    ``JPStructuralReference`` names the target inside the amended work.  This
    carrier names the article/paragraph in the amending enactment that owns
    the clause, so a staged commencement rule can be applied to the right
    amendment provision without deriving scope from rendered text later.
    """

    level: str
    label: str
    text: str
    span: JPSourceSpan
    root: str = "body"
    rule_id: str = "japan.amendment.amending_provision_context.v1"

    def __post_init__(self) -> None:
        if self.level != "article":
            raise ValueError(
                "JPAmendingProvisionReference currently owns article context only"
            )
        for name in ("label", "text", "rule_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JPAmendingProvisionReference.{name} must be non-empty text"
                )
        if type(self.span) is not JPSourceSpan:
            raise TypeError("JPAmendingProvisionReference.span must be JPSourceSpan")
        if self.root not in {"body", "supplements", "unresolved"}:
            raise ValueError(
                "JPAmendingProvisionReference.root must be body, supplements, or unresolved"
            )

    def as_dict(self) -> dict[str, object]:
        return {
            "level": self.level,
            "label": self.label,
            "text": self.text,
            "root": self.root,
            "rule_id": self.rule_id,
            "source_unit_id": self.span.unit_id,
            "source_char_start": self.span.char_start,
            "source_char_end": self.span.char_end,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPStructuralReference:
    level: str
    label: str
    text: str
    span: JPSourceSpan
    # ``None`` names the ordinary statute body for legacy-compatible source
    # references.  ``supplements`` is emitted only by the explicit
    # ``附則第...`` source form; ``unresolved`` preserves a supplementary-root
    # hint whose local syntax is not safe to bind yet.
    root: str | None = None
    normalization_rule_id: str = ""

    def __post_init__(self) -> None:
        if self.root is not None and type(self.root) is not str:
            raise TypeError("JPStructuralReference.root must be text or None")
        if self.root not in {None, "supplements", "unresolved"}:
            raise ValueError(
                "JPStructuralReference.root must be None, supplements, or unresolved"
            )
        if type(self.normalization_rule_id) is not str:
            raise TypeError("JPStructuralReference.normalization_rule_id must be text")
        if (
            self.normalization_rule_id
            == JAPAN_SUPPLEMENTARY_ROOT_CONTINUATION_RULE_ID
            and self.root != "supplements"
        ):
            raise ValueError(
                "a structural-reference normalization rule requires the supplements root"
            )
        if (
            self.normalization_rule_id
            == JAPAN_TABLE_OF_CONTENTS_TARGET_BOUNDARY_RULE_ID
            and self.level != "table_of_contents"
        ):
            raise ValueError(
                "the table-of-contents boundary rule requires a table_of_contents reference"
            )
        if self.normalization_rule_id not in {
            "",
            JAPAN_SUPPLEMENTARY_ROOT_CONTINUATION_RULE_ID,
            JAPAN_TABLE_OF_CONTENTS_TARGET_BOUNDARY_RULE_ID,
        }:
            raise ValueError(
                "JPStructuralReference normalization rule is not caller-selectable"
            )


@dataclass(frozen=True, slots=True)
class JPQuotedTextAnchor:
    text: str
    span: JPSourceSpan


@dataclass(frozen=True, slots=True)
class JPReplacementPayload:
    text: str
    span: JPSourceSpan


@dataclass(frozen=True, slots=True)
class JPInsertedProvisionPayload:
    kind: str
    label: str
    text: str
    span: JPSourceSpan

    def __post_init__(self) -> None:
        if not self.kind or not self.label:
            raise ValueError("inserted provision kind and label are required")


@dataclass(frozen=True, slots=True)
class JPSupplementaryRootCompoundPayload:
    """Typed source payload for a supplementary-root compound instruction.

    Japanese ``改め文`` sometimes performs three coupled edits in one
    sentence: relabel the existing supplementary paragraph, assign its
    heading, and append a new paragraph whose heading is carried by the next
    source unit.  The ordinary one-node INSERT carrier cannot represent that
    shape without smuggling sibling effects into one payload.  This carrier
    keeps each source span explicit while remaining observation/source-plane
    data until a core atomic operation-group seam admits it.
    """

    root_reference: JPStructuralReference
    inline_heading_text: str
    inline_heading_span: JPSourceSpan
    inserted_heading_text: str
    inserted_heading_span: JPSourceSpan
    inserted_payload: JPInsertedProvisionPayload
    span: JPSourceSpan
    rule_id: str = "japan.amendment.supplementary_root_compound.v1"

    def __post_init__(self) -> None:
        if self.root_reference.root != "supplements":
            raise ValueError(
                "supplementary-root compound requires a supplements root reference"
            )
        if self.root_reference.level != "paragraph":
            raise ValueError(
                "supplementary-root compound root reference must name a paragraph"
            )
        for name in (
            "inline_heading_text",
            "inserted_heading_text",
            "rule_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JPSupplementaryRootCompoundPayload.{name} must be non-empty text"
                )
        if type(self.inserted_payload) is not JPInsertedProvisionPayload:
            raise TypeError(
                "supplementary-root compound inserted_payload must be typed"
            )
        spans = (
            self.inline_heading_span,
            self.inserted_heading_span,
            self.inserted_payload.span,
            self.span,
        )
        if any(type(item) is not JPSourceSpan for item in spans):
            raise TypeError("supplementary-root compound spans must be JPSourceSpan")
        if self.rule_id != "japan.amendment.supplementary_root_compound.v1":
            raise ValueError("supplementary-root compound rule id is not caller-selectable")


@dataclass(frozen=True, slots=True)
class JPStructuredReplacementPayload:
    kind: str
    label: str
    text: str
    span: JPSourceSpan

    def __post_init__(self) -> None:
        if not self.kind or not self.label:
            raise ValueError("structured replacement kind and label are required")


@dataclass(frozen=True, slots=True)
class JPRepealPayload:
    target_path: tuple[JPStructuralReference, ...]
    span: JPSourceSpan


@dataclass(frozen=True, slots=True)
class JPMigrationPayload:
    from_path: tuple[JPStructuralReference, ...]
    to_path: tuple[JPStructuralReference, ...]
    span: JPSourceSpan


@dataclass(frozen=True, slots=True)
class JPMovePayload:
    """Typed cross-parent relocation payload.

    ``from_path`` names the moved unit and ``to_path`` names the destination
    parent.  The moved unit keeps its own kind/label; a relabel is a separate
    operation.  Keeping the parent path separate from the source path avoids
    the common (and unsafe) interpretation of a move as a same-parent
    renumber.
    """

    from_path: tuple[JPStructuralReference, ...]
    to_path: tuple[JPStructuralReference, ...]
    span: JPSourceSpan

    def __post_init__(self) -> None:
        if not self.from_path:
            raise ValueError("JPMovePayload.from_path must be non-empty")
        if not self.to_path:
            raise ValueError("JPMovePayload.to_path must be non-empty")


@dataclass(frozen=True, slots=True)
class JPRangeMigrationPayload:
    """Typed range-shift candidate awaiting proof of expansion semantics."""

    from_start: JPStructuralReference
    from_end: JPStructuralReference
    to_start: JPStructuralReference
    to_end: JPStructuralReference
    span: JPSourceSpan


JPAmendmentPayload = (
    JPReplacementPayload
    | JPInsertedProvisionPayload
    | JPSupplementaryRootCompoundPayload
    | JPStructuredReplacementPayload
    | JPRepealPayload
    | JPMigrationPayload
    | JPMovePayload
    | JPRangeMigrationPayload
)


@dataclass(frozen=True, slots=True)
class JPAmendmentClause:
    clause_id: str
    source_unit_id: str
    source_span: JPSourceSpan
    target_work: JPWorkReference | None
    target_path: tuple[JPStructuralReference, ...]
    old_text: JPQuotedTextAnchor
    new_text: JPReplacementPayload
    surface_text: str
    action: str = "text_replace"
    family: str = "exact_quote"
    payload: JPAmendmentPayload | None = None
    anchor_relation: str = ""
    anchor_relation_rule_id: str = ""
    payload_rule_id: str = ""
    amending_provision: JPAmendingProvisionReference | None = None

    def __post_init__(self) -> None:
        if type(self.anchor_relation) is not str:
            raise TypeError("JPAmendmentClause.anchor_relation must be text")
        if type(self.anchor_relation_rule_id) is not str:
            raise TypeError("JPAmendmentClause.anchor_relation_rule_id must be text")
        if type(self.payload_rule_id) is not str:
            raise TypeError("JPAmendmentClause.payload_rule_id must be text")
        if self.anchor_relation and not self.anchor_relation_rule_id:
            raise ValueError(
                "an admitted insert relation requires a named source rule"
            )


@dataclass(frozen=True, slots=True)
class JPAmendmentParse:
    manifestation_id: str
    clauses: tuple[JPAmendmentClause, ...]
    scanned_candidates: int
    family_counts: tuple[tuple[str, int], ...] = ()
    family_residual_counts: tuple[tuple[str, int], ...] = ()

    def __post_init__(self) -> None:
        for field_name in ("family_counts", "family_residual_counts"):
            values = tuple(getattr(self, field_name))
            if any(
                type(family) is not str
                or not family.strip()
                or type(count) is not int
                or count < 0
                for family, count in values
            ):
                raise TypeError(
                    f"JPAmendmentParse.{field_name} must contain non-negative "
                    "(family, count) pairs"
                )
            if len({family for family, _count in values}) != len(values):
                raise ValueError(f"JPAmendmentParse.{field_name} must have unique families")
            object.__setattr__(self, field_name, values)


_JAPANESE_NUMBER_PATTERN = r"[0-9０-９一二三四五六七八九十百千万億]+"
_REFERENCE_RE = re.compile(
    rf"第(?P<number>{_JAPANESE_NUMBER_PATTERN})"
    r"(?P<unit>編|章|節|款|目|条|項|号)"
    rf"(?P<suffixes>(?:の{_JAPANESE_NUMBER_PATTERN})*)"
)
_APPENDIX_REFERENCE_RE = re.compile(
    r"(?:(?P<root>附則)\s*)?"
    r"(?P<unit>別表|附表|別図|別紙)\s*"
    rf"(?:第\s*)?(?P<number>{_JAPANESE_NUMBER_PATTERN})"
)
_BARE_ITEM_PAYLOAD_RE = re.compile(
    rf"^[ \t\r\n\u3000]*(?P<number>{_JAPANESE_NUMBER_PATTERN}"
    rf"(?:の{_JAPANESE_NUMBER_PATTERN})*)"
    r"(?P<separator>[ \t\u3000]+)"
)
_WORK_NUMBER_RE = re.compile(
    r"(?P<work>(?:明治|大正|昭和|平成|令和)\s*"
    r"[0-9０-９一二三四五六七八九十百千万億]+年"
    r"(?:法律|太政官布告|太政官達|勅令|政令|府令|省令|規則|条例)"
    r"第[0-9０-９一二三四五六七八九十百千万億]+号)"
)
JAPAN_TARGET_WORK_DIRECT_RULE_ID = "japan.amendment.target_work.direct.v1"
JAPAN_TARGET_WORK_CONTEXT_RULE_ID = "japan.amendment.target_work.context_window.v1"
JAPAN_TARGET_WORK_BLOCK_RULE_ID = "japan.amendment.target_work.source_block.v1"
# ``附則第...条第一項`` is one typed supplementary-root path even though the
# Japanese surface writes the root marker only once.  The parser records the
# bounded continuation as a named normalization so a later target resolver can
# distinguish it from an unresolved/mixed-root citation.
JAPAN_SUPPLEMENTARY_ROOT_CONTINUATION_RULE_ID = (
    "japan.amendment.supplementary_root_continuation.v1"
)
JAPAN_TABLE_OF_CONTENTS_TARGET_BOUNDARY_RULE_ID = (
    "japan.amendment.table_of_contents_target_boundary.v1"
)
_KANJI_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_KANJI_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10_000, "億": 100_000_000}


def parse_exact_quote_replacements(
    manifestation: JPHouseManifestation,
) -> StageResult[JPAmendmentParse]:
    """Compatibility entry point delegating to the canonical Japan parser.

    The implementation used to live here, which made the exact-quote family a
    rival recognizer.  Keeping this import-time-light wrapper preserves callers
    while ensuring there is exactly one parser owner.
    """
    from lawvm.japan.amendment_parser import parse_japanese_amendments

    return parse_japanese_amendments(
        manifestation,
        allowed_families=frozenset({"exact_quote"}),
    )


def _find_next_quote(text: str, start: int, opening: str, *, limit: int) -> int | None:
    """Find a replacement quote without crossing a source sentence/unit.

    Exact-quote extraction owns the old/new pair boundary.  Looking for the
    next opening bracket over a sentence or House-unit boundary can pair a
    deletion/context quote with the following sentence's old quote, reversing
    the typed old/new anchors.  A candidate after such a boundary is not a
    replacement for this opening; the caller advances from the old close and
    lets the next quote be scanned independently.  This is a structural
    recognizer guard (``japan.exact_quote.same_sentence_pair.v1``), not a
    replay heuristic.
    """

    stop = min(len(text), start + limit)
    candidate = text.find(opening, start, stop)
    if candidate < 0:
        return None
    if any(boundary in text[start:candidate] for boundary in ("。", "\n", "\r")):
        return None
    return candidate


def _clause_end(text: str, start: int) -> int | None:
    tail_end = min(len(text), start + 120)
    tail = text[start:tail_end]
    if "改め" not in tail:
        return None
    period = text.find("。", start, tail_end)
    return period + 1 if period >= 0 else None


def _clause_start(text: str, position: int) -> int:
    boundary = max(text.rfind("。", 0, position), text.rfind("\n", 0, position)) + 1
    while boundary < position and text[boundary] in " \t\r\n\u3000":
        boundary += 1
    return boundary


def _parse_structural_references(
    header: str,
    unit_id: str,
    header_start: int,
    *,
    allow_bare_item: bool = False,
    bare_payload_level: str = "item",
) -> tuple[JPStructuralReference, ...]:
    refs: list[tuple[int, JPStructuralReference]] = []
    work_spans = tuple(
        (match.start("work"), match.end("work"))
        for match in _WORK_NUMBER_RE.finditer(header)
    )
    # ``目次中`` is an explicit legal target, not free text.  Preserve it as
    # a typed non-numeric reference so temporal scope and target resolution
    # can distinguish it from an unresolved article citation.
    contents = re.search(r"目次(?=中|の|を)", header)
    if contents is not None and not any(
        contents.start() < end and contents.end() > start
        for start, end in work_spans
    ):
        refs.append(
            (
                contents.start(),
                JPStructuralReference(
                    level="table_of_contents",
                    label="contents",
                    text=contents.group(0),
                    span=JPSourceSpan(
                        unit_id,
                        header_start + contents.start(),
                        header_start + contents.end(),
                    ),
                ),
            )
        )
    for match in _REFERENCE_RE.finditer(header):
        if any(
            match.start() < end and match.end() > start
            for start, end in work_spans
        ):
            continue
        unit = match.group("unit")
        level = {
            "編": "part",
            "章": "chapter",
            "節": "division",
            "款": "subdivision",
            "目": "subdivision_item",
            "条": "article",
            "項": "paragraph",
            "号": "item",
        }[unit]
        label = str(_parse_japanese_number(match.group("number")))
        suffixes = match.group("suffixes")
        for suffix in suffixes.split("の"):
            if suffix:
                label += "_" + str(_parse_japanese_number(suffix))
        prefix = header[: match.start()].rstrip(" \t\r\n\u3000")
        # A direct ``附則第...`` prefix is the only supplementary-root form
        # admitted here.  If the source names 附則 but has intervening prose or
        # parenthetical material, keep the reference typed but unresolved so
        # target resolution cannot silently fall back to the body.
        if prefix.endswith("附則") or prefix.endswith("附則を附則"):
            root = "supplements"
        elif "附則" in prefix:
            root = "unresolved"
        else:
            root = None
        refs.append(
            (
                match.start(),
                JPStructuralReference(
                level=level,
                label=label,
                text=match.group(0),
                span=JPSourceSpan(
                    unit_id,
                    header_start + match.start(),
                    header_start + match.end(),
                ),
                root=root,
                ),
            )
        )
    appendix_spans: list[tuple[int, int]] = []
    for match in _APPENDIX_REFERENCE_RE.finditer(header):
        unit = match.group("unit")
        level = {
            "別表": "appendix_table",
            "附表": "appendix_table",
            "別図": "appendix_figure",
            "別紙": "appendix_document",
        }[unit]
        label = str(_parse_japanese_number(match.group("number")))
        unit_start = match.start("unit")
        unit_end = match.end("number")
        prefix = header[:unit_start].rstrip(" \t\r\n\u3000")
        root = "supplements" if match.group("root") or prefix.endswith("附則") else None
        appendix_spans.append((match.start(), match.end()))
        refs.append(
            (
                match.start(),
                JPStructuralReference(
                    level=level,
                    label=label,
                    text=header[unit_start:unit_end],
                    span=JPSourceSpan(
                        unit_id,
                        header_start + unit_start,
                        header_start + unit_end,
                    ),
                    root=root,
                ),
            )
        )

    # A parenthetical ``（第...条関係）`` after an explicit appendix name is
    # a scope caption, not a second path component.  Keep the appendix
    # reference and leave that caption in the source span/evidence, rather
    # than accidentally resolving a table *inside* an article path.
    if appendix_spans:
        filtered: list[tuple[int, JPStructuralReference]] = []
        for start, reference in refs:
            if reference.level in {"appendix_table", "appendix_figure", "appendix_document"}:
                filtered.append((start, reference))
                continue
            ignored = False
            for appendix_start, appendix_end in appendix_spans:
                between = header[appendix_end:start]
                if start > appendix_end and ("（" in between or "(" in between):
                    ignored = True
                    break
            if not ignored:
                filtered.append((start, reference))
        refs = filtered
    if allow_bare_item and not refs:
        if bare_payload_level not in {"article", "paragraph", "item"}:
            raise ValueError(
                "bare payload level must be article, paragraph, or item"
            )
        bare_item = _BARE_ITEM_PAYLOAD_RE.match(header)
        if bare_item is not None:
            number = bare_item.group("number")
            refs.append(
                (
                    bare_item.start("number"),
                    JPStructuralReference(
                        level=bare_payload_level,
                        label=_compound_number_label(number),
                        text=number,
                        span=JPSourceSpan(
                            unit_id,
                            header_start + bare_item.start("number"),
                            header_start + bare_item.end("number"),
                        ),
                    ),
                )
            )
    refs.sort(key=lambda item: item[0])
    ordered = tuple(reference for _start, reference in refs)
    ordered = _normalize_table_of_contents_target_boundary(
        header,
        ordered,
        header_start=header_start,
    )
    return _inherit_supplementary_root_continuations(
        header,
        ordered,
        header_start=header_start,
    )


_STRUCTURAL_REFERENCE_LEVEL_ORDER = {
    "part": 0,
    "chapter": 1,
    "division": 2,
    "subdivision": 3,
    "subdivision_item": 4,
    "article": 5,
    "paragraph": 6,
    "item": 7,
}
_STRUCTURAL_REFERENCE_CONJUNCTIONS = (
    "及び",
    "並びに",
    "又は",
    "、",
    "，",
    "・",
    ",",
)
_STRUCTURAL_REFERENCE_CONTINUATION_MARKERS = (
    "同条",
    "同項",
    "同号",
    "同節",
    "同款",
    "同目",
)


def _normalize_table_of_contents_target_boundary(
    header: str,
    references: tuple[JPStructuralReference, ...],
    *,
    header_start: int,
) -> tuple[JPStructuralReference, ...]:
    """Separate one explicit ``目次`` target from amending-article context.

    House amendment inventories often say ``第一条（…同法の目次の改正規定
    （「旧」を「新」に改める部分…``.  The leading article is the amending
    act's provision context, while ``目次`` is the only target in the quoted
    operation.  This rule fires only for one table-of-contents reference inside
    an open parenthetical whose immediate typed lead ends in the possessive
    ``の``; a true conjunction such as ``第一条及び目次中`` remains mixed and
    therefore unresolved.
    """

    contents = tuple(
        reference
        for reference in references
        if reference.level == "table_of_contents"
    )
    if len(contents) != 1:
        return references
    content = contents[0]
    prior = header[: content.span.char_start - header_start]
    if prior.rfind("（") <= prior.rfind("）") and prior.rfind("(") <= prior.rfind(")"):
        return references
    if not prior.rstrip().endswith("の"):
        return references
    if any(
        reference.level
        not in {"part", "chapter", "division", "subdivision", "article"}
        for reference in references
        if reference is not content
    ):
        return references
    return (
        replace(
            content,
            normalization_rule_id=JAPAN_TABLE_OF_CONTENTS_TARGET_BOUNDARY_RULE_ID,
        ),
    )


def _reference_between(
    header: str,
    left: JPStructuralReference,
    right: JPStructuralReference,
    *,
    header_start: int,
) -> str:
    """Return the bounded source text between two typed references."""

    left_end = left.span.char_end - header_start
    right_start = right.span.char_start - header_start
    if left_end < 0 or right_start < left_end or right_start > len(header):
        return ""
    return header[left_end:right_start]


def _supplementary_continuation_is_typed(
    fragment: str,
    previous: JPStructuralReference,
    current: JPStructuralReference,
) -> bool:
    """Check one bounded descendant/sibling continuation.

    This is deliberately narrower than "the source mentioned 附則 nearby":
    a descendant must be adjacent or use an explicit ``同条``/``同項`` marker,
    while a same-level sibling must carry an explicit conjunction.  Parenthetic
    citations and punctuation-only widening therefore remain unresolved.
    """

    if any(mark in fragment for mark in ("（", "）", "(", ")")):
        return False
    previous_level = _STRUCTURAL_REFERENCE_LEVEL_ORDER.get(previous.level)
    current_level = _STRUCTURAL_REFERENCE_LEVEL_ORDER.get(current.level)
    if previous_level is None or current_level is None:
        return False
    stripped = fragment.strip()
    if current_level > previous_level:
        return not stripped or stripped.endswith(_STRUCTURAL_REFERENCE_CONTINUATION_MARKERS)
    if current_level == previous_level:
        return any(token in fragment for token in _STRUCTURAL_REFERENCE_CONJUNCTIONS) or any(
            marker in stripped for marker in _STRUCTURAL_REFERENCE_CONTINUATION_MARKERS
        )
    return False


def _supplementary_sibling_continuation_is_typed(fragment: str) -> bool:
    """Recognize a bounded same-level root continuation after a nested path.

    ``附則第七条第八項及び第十二条第六項`` and
    ``附則第四条第一項第一号及び第四条の二第一項第一号`` temporarily
    descend before naming the next article sibling.  The explicit connector
    is the source witness; parenthetical cross-work citations are excluded.
    """

    if any(mark in fragment for mark in ("（", "）", "(", ")")):
        return False
    return any(
        token in fragment
        for token in (
            *_STRUCTURAL_REFERENCE_CONJUNCTIONS,
            "から",
            "まで",
            *_STRUCTURAL_REFERENCE_CONTINUATION_MARKERS,
        )
    )


def _inherit_supplementary_root_continuations(
    header: str,
    references: tuple[JPStructuralReference, ...],
    *,
    header_start: int,
) -> tuple[JPStructuralReference, ...]:
    """Carry one explicit ``附則`` root through a typed local path.

    House amendment prose normally writes ``附則`` only on the first article:
    ``附則第七条の五第一項中…同項第一号中…``.  The reference parser sees
    the later paragraph/item spans independently and used to mark them
    ``unresolved``/body, which made the target scope look mixed.  A root is
    inherited only while the next reference is a typed descendant or an
    explicitly conjoined same-level sibling; a parenthetical or lower-level
    citation ends the active continuation.  No live-tree lookup or raw quote
    matching is involved.
    """

    if not references or not any(item.root == "supplements" for item in references):
        return references
    normalized: list[JPStructuralReference] = []
    active = False
    previous: JPStructuralReference | None = None
    supplementary_by_level: dict[str, JPStructuralReference] = {}
    for reference in references:
        if reference.root == "supplements":
            active = True
            normalized.append(reference)
            previous = reference
            supplementary_by_level[reference.level] = reference
            continue
        fragment = (
            _reference_between(header, previous, reference, header_start=header_start)
            if previous is not None
            else ""
        )
        continuation = (
            active
            and previous is not None
            and _supplementary_continuation_is_typed(fragment, previous, reference)
        )
        if not continuation and active:
            anchor = supplementary_by_level.get(reference.level)
            if anchor is not None:
                anchor_fragment = _reference_between(
                    header,
                    anchor,
                    reference,
                    header_start=header_start,
                )
                continuation = _supplementary_sibling_continuation_is_typed(
                    anchor_fragment
                )
        if continuation:
            inherited = replace(
                reference,
                root="supplements",
                normalization_rule_id=JAPAN_SUPPLEMENTARY_ROOT_CONTINUATION_RULE_ID,
            )
            normalized.append(inherited)
            previous = inherited
            supplementary_by_level[reference.level] = inherited
            continue
        active = False
        normalized.append(reference)
        previous = reference
    return tuple(normalized)


def _parse_leading_payload_references(
    text: str,
    unit_id: str,
    header_start: int,
    *,
    bare_payload_level: str | None = None,
) -> tuple[JPStructuralReference, ...]:
    """Parse only the provision marker at the start of a payload unit.

    A payload often contains citations to several other provisions.  Feeding
    the complete body to the structural-reference parser makes those citations
    look like sibling payload targets.  The source-language boundary is the
    first whitespace-separated body after the leading provision marker; retain
    the complete payload text separately, but let this helper own only the
    leading marker.  Multiple markers before that boundary remain visible and
    are deliberately returned to the caller for compound-payload rejection.
    """

    leading_offset = len(text) - len(text.lstrip(" \t\r\n\u3000"))
    leading = text[leading_offset:]
    separator = next(
        (
            index
            for index, char in enumerate(leading)
            if char in " \t\r\n\u3000"
        ),
        len(leading),
    )
    marker_end = separator
    # Bare numeric payloads are recognized only when their separator is
    # present; keep that one delimiter in the parser window because the bare
    # grammar uses it to distinguish a provision label from body prose.
    if bare_payload_level is not None and separator < len(leading):
        marker_end = separator + 1
    marker = leading[:marker_end]
    if not marker:
        return ()
    return _parse_structural_references(
        marker,
        unit_id,
        header_start + leading_offset,
        allow_bare_item=bare_payload_level is not None,
        bare_payload_level=bare_payload_level or "item",
    )


def _work_block_references(
    source_units: tuple[JPHouseSourceUnit, ...],
) -> tuple[JPWorkReference, ...]:
    """Extract typed target-work headers from House source-block units.

    A block header is not any nearby law-number mention.  It must be one
    complete source unit beginning with an amendment article reference and
    carrying the bounded ``...の一部を...改正する`` construction.  The
    resulting references are evidence-only and are consumed by the parser's
    scoped binder; they never authorize replay by themselves.
    """

    references: list[JPWorkReference] = []
    for unit in source_units:
        text = unit.text
        stripped = text.strip()
        if not stripped:
            continue
        article = _REFERENCE_RE.match(stripped)
        if article is None or article.group("unit") != "条":
            continue
        match = _WORK_NUMBER_RE.search(stripped)
        if match is None:
            continue
        tail = stripped[match.end("work") : match.end("work") + 220]
        if not re.search(r"[^。]{0,100}の一部を(?:次のように)?改正する", tail):
            continue
        leading = len(text) - len(text.lstrip())
        start = unit.char_start + leading + match.start("work")
        references.append(
            JPWorkReference(
                law_number=match.group("work").replace(" ", ""),
                text=match.group("work"),
                span=JPSourceSpan(
                    unit.unit_id,
                    start,
                    unit.char_start + leading + match.end("work"),
                ),
                rule_id=JAPAN_TARGET_WORK_BLOCK_RULE_ID,
            )
        )
    return tuple(references)


def _find_target_work(
    text: str,
    clause_start: int,
    unit_id: str,
    header: str,
    *,
    block_references: tuple[JPWorkReference, ...] = (),
) -> JPWorkReference | None:
    direct = _WORK_NUMBER_RE.search(header)
    if direct is not None:
        start = clause_start + direct.start("work")
        return JPWorkReference(
            law_number=direct.group("work").replace(" ", ""),
            text=direct.group("work"),
            span=JPSourceSpan(unit_id, start, clause_start + direct.end("work")),
            rule_id=JAPAN_TARGET_WORK_DIRECT_RULE_ID,
        )
    # A compound or ordinary amendment clause may be several source units
    # after its ``第...条 ... 法律第...号 ... 改正する`` block header.  Bind to
    # the nearest complete typed header, never to an arbitrary law-number
    # citation in the intervening operative text.
    for candidate in reversed(block_references):
        if candidate.span.char_end <= clause_start:
            return candidate
    # An amendment block header normally names the target on the preceding
    # line.  Keep the bounded legacy/context lane for compact parenthetical
    # headings that are not full ``第...条`` block headers; it remains a
    # candidate reference, not an admission decision.
    context_start = max(0, clause_start - 300)
    match = None
    context = text[context_start:clause_start]
    for candidate in _WORK_NUMBER_RE.finditer(context):
        # A nearby law number is only a contextual amendment heading when its
        # bounded tail carries an explicit ``一部改正`` construction.  Plain
        # citations in prose must not become target-work authority merely
        # because they happen to precede a clause.
        tail = context[candidate.end("work") : candidate.end("work") + 120]
        if not re.search(r"一部(?:を(?:次のように)?|)改正", tail):
            continue
        match = candidate
    if match is None:
        return None
    start = context_start + match.start("work")
    end = context_start + match.end("work")
    return JPWorkReference(
        law_number=match.group("work").replace(" ", ""),
        text=match.group("work"),
        span=JPSourceSpan(unit_id, start, end),
        rule_id=JAPAN_TARGET_WORK_CONTEXT_RULE_ID,
    )


def _parse_japanese_number(value: str) -> int:
    if value.isdigit() or all(char in "０１２３４５６７８９" for char in value):
        return int(value.translate(str.maketrans("０１２３４５６７８９", "0123456789")))
    total = 0
    section = 0
    digit = 0
    for char in value:
        if char in _KANJI_DIGITS:
            digit = _KANJI_DIGITS[char]
        elif char in _KANJI_UNITS:
            unit = _KANJI_UNITS[char]
            if unit >= 10_000:
                section = (section + (digit or 1)) * unit
                total += section
                section = 0
            else:
                section += (digit or 1) * unit
            digit = 0
        else:
            raise ValueError(f"unsupported Japanese numeral character: {char!r}")
    return total + section + digit


def _compound_number_label(value: str) -> str:
    """Return the stable label for a Japanese ``n の m`` provision marker."""

    parts = [part for part in value.split("の") if part]
    if not parts:
        raise ValueError("compound Japanese numeral must contain a number")
    return "_".join(str(_parse_japanese_number(part)) for part in parts)


def _residual(
    *, kind: str, reason: str, unit_id: str, start: int, end: int, text: str
) -> Residual:
    return Residual(
        kind=kind,
        reason=reason,
        scope=unit_id,
        source_unit_id=unit_id,
        char_start=start,
        char_end=end,
        text=text[:400],
        blocking=True,
    )


__all__ = [
    "JPAmendmentClause",
    "JPAmendingProvisionReference",
    "JPAmendmentParse",
    "JPQuotedTextAnchor",
    "JPReplacementPayload",
    "JPSourceSpan",
    "JPStructuralReference",
    "JPSupplementaryRootCompoundPayload",
    "JPWorkReference",
    "JAPAN_TARGET_WORK_BLOCK_RULE_ID",
    "JAPAN_TARGET_WORK_CONTEXT_RULE_ID",
    "JAPAN_TARGET_WORK_DIRECT_RULE_ID",
    "JAPAN_SUPPLEMENTARY_ROOT_CONTINUATION_RULE_ID",
    "JAPAN_TABLE_OF_CONTENTS_TARGET_BOUNDARY_RULE_ID",
    "_work_block_references",
    "_parse_leading_payload_references",
    "parse_exact_quote_replacements",
]
