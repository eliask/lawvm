"""Canonical single-pass recognizer for Japanese enacted amendment clauses.

This parser owns surface-to-typed extraction for the Japan frontend.  It does
not create replay authority: every accepted clause carries exact source spans,
and every candidate family that is not admitted remains a typed residual.
``parse_exact_quote_replacements`` is kept as the narrow compatibility entry
point; callers that need the full census use :func:`parse_japanese_amendments`.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass, replace
import hashlib
import re
from typing import FrozenSet, Literal

from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.japan.amendment_ast import (
    JPAmendmentClause,
    JPAmendingProvisionReference,
    JPAmendmentParse,
    JPInsertedProvisionPayload,
    JPMigrationPayload,
    JPMovePayload,
    JPRangeMigrationPayload,
    JPQuotedTextAnchor,
    JPRepealPayload,
    JPReplacementPayload,
    JPSourceSpan,
    JPStructuralReference,
    JPStructuredReplacementPayload,
    JPSupplementaryRootCompoundPayload,
    JPWorkReference,
    _find_target_work,
    _work_block_references,
    _parse_structural_references,
    _inherit_supplementary_root_continuations,
    _parse_leading_payload_references,
    _parse_japanese_number,
    _residual,
    _clause_end,
    _clause_start,
    _find_next_quote,
)
from lawvm.japan.house_text import JPHouseManifestation, JPHouseSourceUnit


ALL_JAPAN_AMENDMENT_FAMILIES: FrozenSet[str] = frozenset(
    {
        "exact_quote",
        "insert",
        "structured_replace",
        "repeal",
        "renumber",
        "move",
        "range_shift",
        "supplementary_root_compound",
    }
)
JAPAN_INSERT_RELATION_RULE_ID = "japan.amendment.insert.relation.v1"
JAPAN_PAYLOAD_LEADING_REFERENCE_RULE_ID = (
    "japan.amendment.payload.leading_reference.v1"
)
JAPAN_COMPOUND_SAME_PARENT_RULE_ID = (
    "japan.amendment.compound.same_parent_context.v1"
)
JAPAN_SUPPLEMENTARY_ROOT_COMPOUND_RULE_ID = (
    "japan.amendment.supplementary_root_compound.v1"
)
_INSERT_QUANTITY_RE = re.compile(
    r"(?:次の|に)\s*"
    r"(?P<number>[0-9０-９一二三四五六七八九十百千万億]+)"
    r"(?P<unit>条|項|号)"
    r"(?=を(?:加える|追加する))"
)
_SUPPLEMENTARY_ROOT_COMPOUND_RE = re.compile(
    r"附則\s*を\s*附則\s*第"
    r"(?P<root_number>[0-9０-９一二三四五六七八九十百千万億]+)項\s*とし"
    r"[^。]{0,180}?同項\s*に\s*見出しとして\s*"
    r"「(?P<inline_heading>[^」]{1,120})」\s*を付し"
    r"[^。]{0,180}?附則\s*に\s*次の\s*一項を加える"
)
_SUPPLEMENTARY_HEADING_RE = re.compile(
    r"^[ \t\r\n\u3000]*(?P<heading>（[^\n。]{1,200}）|\([^\n.]{1,200}\))[ \t\r\n\u3000]*$"
)
_JAPANESE_NUMBER_PATTERN = r"[0-9０-９一二三四五六七八九十百千万億]+"
_AMENDING_ARTICLE_HEADER_RE = re.compile(
    rf"^[ \t\r\n\u3000]*第(?P<number>{_JAPANESE_NUMBER_PATTERN})条"
    r"(?P<body>.*)$"
)
_AMENDING_PROVISION_RULE_ID = "japan.amendment.amending_provision_context.v1"
# A source unit that begins with ``第...条`` is not necessarily an amending
# article header: the same shape is used by every individual ``改め文``
# clause.  Keep this continuation prefilter observation-only; it lets the
# context resolver walk over typed amendment clauses while still stopping at
# a genuine non-amendment article boundary.
_AMENDING_CONTEXT_CLAUSE_MARKERS = (
    "中「",
    "中『",
    "を削",
    "を改",
    "を加",
    "を廃止",
    "改正規定",
    "の次に",
)
_AMENDING_CONTEXT_HARD_BOUNDARY_MARKERS = (
    "この法律は",
    "施行する",
    "公布の日",
)


@dataclass(frozen=True, slots=True)
class JPParserParityReport:
    """Observation-only parity result for the retired compatibility entry."""

    canonical_clause_signatures: tuple[tuple[object, ...], ...]
    compatibility_clause_signatures: tuple[tuple[object, ...], ...]
    canonical_residual_kinds: tuple[str, ...]
    compatibility_residual_kinds: tuple[str, ...]
    rule_id: str = "japan.parser.compatibility_parity.v1"

    @property
    def parity_holds(self) -> bool:
        return (
            self.canonical_clause_signatures
            == self.compatibility_clause_signatures
            and self.canonical_residual_kinds == self.compatibility_residual_kinds
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "canonical_clause_count": len(self.canonical_clause_signatures),
            "compatibility_clause_count": len(self.compatibility_clause_signatures),
            "canonical_residual_kinds": list(self.canonical_residual_kinds),
            "compatibility_residual_kinds": list(self.compatibility_residual_kinds),
            "parity_holds": self.parity_holds,
        }


@dataclass(frozen=True, slots=True)
class JPParserLifecycleReport:
    """Typed lifecycle/deletion account for the exact-quote compatibility alias.

    The historical ``parse_exact_quote_replacements`` spelling remains useful
    to callers while the canonical parser is being promoted.  This report
    makes the replacement trigger explicit without treating parity evidence
    as replay authority.  A report is a projection/evidence object only:
    ``deletion_ready`` does not change which parser executes.
    """

    canonical_parser: str
    compatibility_entry_point: str
    compatibility_delegates: bool
    compatibility_replay_authorized: bool
    parity_holds: bool | None
    corpus_parity_proven: bool
    span_coverage_proven: bool
    downstream_integration_proven: bool
    deletion_ready: bool
    deletion_blockers: tuple[str, ...]
    rule_id: str = "japan.parser.lifecycle.v1"

    def __post_init__(self) -> None:
        for name in (
            "canonical_parser",
            "compatibility_entry_point",
            "rule_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPParserLifecycleReport.{name} must be non-empty text")
        for name in (
            "compatibility_delegates",
            "compatibility_replay_authorized",
            "corpus_parity_proven",
            "span_coverage_proven",
            "downstream_integration_proven",
            "deletion_ready",
        ):
            if type(getattr(self, name)) is not bool:
                raise TypeError(f"JPParserLifecycleReport.{name} must be boolean")
        if self.compatibility_replay_authorized:
            raise ValueError(
                "the parser compatibility entry point is observation-only"
            )
        object.__setattr__(self, "deletion_blockers", tuple(self.deletion_blockers))
        if any(type(item) is not str or not item.strip() for item in self.deletion_blockers):
            raise TypeError("JPParserLifecycleReport.deletion_blockers must contain text")
        expected_ready = not self.deletion_blockers
        if self.deletion_ready != expected_ready:
            raise ValueError(
                "deletion_ready must agree with the explicit lifecycle blockers"
            )

    def as_dict(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "canonical_parser": self.canonical_parser,
            "compatibility_entry_point": self.compatibility_entry_point,
            "compatibility_delegates": self.compatibility_delegates,
            "compatibility_replay_authorized": self.compatibility_replay_authorized,
            "parity_holds": self.parity_holds,
            "corpus_parity_proven": self.corpus_parity_proven,
            "span_coverage_proven": self.span_coverage_proven,
            "downstream_integration_proven": self.downstream_integration_proven,
            "deletion_ready": self.deletion_ready,
            "deletion_blockers": list(self.deletion_blockers),
            "replay_authorized": False,
        }


def _amending_provision_context(
    manifestation: JPHouseManifestation,
    span: JPSourceSpan,
    *,
    context_cache: dict[str, JPAmendingProvisionReference | None] | None = None,
) -> JPAmendingProvisionReference | None:
    """Bind a clause to its nearest typed amending-article header.

    House HTML places a block header such as ``第二十四条 ... 改正する`` in
    one source unit and the individual ``改め文`` in following units.  The
    helper walks only the already partitioned source units; it never searches
    the rendered text for a law-state target.  If no complete header owns the
    block, the caller retains ``None`` and a later temporal-scope seam must
    keep the branch unresolved.
    """

    owner = manifestation.unit_for_span(span.char_start, span.char_end)
    if owner is None:
        return None
    if context_cache is not None and owner.unit_id in context_cache:
        return context_cache[owner.unit_id]
    try:
        owner_index = manifestation.source_units.index(owner)
    except ValueError:
        if context_cache is not None:
            context_cache[owner.unit_id] = None
        return None

    candidate_index: int | None = None
    candidate_match: re.Match[str] | None = None
    for index in range(owner_index - 1, -1, -1):
        unit = manifestation.source_units[index]
        stripped = unit.text.strip()
        if not stripped:
            continue
        match = _AMENDING_ARTICLE_HEADER_RE.match(stripped)
        if match is None:
            continue
        body = match.group("body")
        if "改正する" not in body or "一部" not in body:
            # Individual amendment clauses share the article-shaped prefix.
            # Walk over those clauses and provision payloads to reach their
            # owning header.  A commencement-style article is a hard source
            # boundary; without that typed boundary, silently inheriting an
            # earlier article would violate target-scope ownership.
            if any(
                marker in body
                for marker in _AMENDING_CONTEXT_HARD_BOUNDARY_MARKERS
            ):
                break
            if any(marker in body for marker in _AMENDING_CONTEXT_CLAUSE_MARKERS):
                continue
            continue
        candidate_index = index
        candidate_match = match
        break
    if candidate_index is None or candidate_match is None:
        if context_cache is not None:
            context_cache[owner.unit_id] = None
        return None

    candidate = manifestation.source_units[candidate_index]
    leading = len(candidate.text) - len(candidate.text.lstrip())
    number_start = candidate.char_start + leading + candidate_match.start("number")
    number_end = candidate.char_start + leading + candidate_match.end("number")
    root = "body"
    for unit in manifestation.source_units[:candidate_index]:
        marker = "".join(unit.text.strip().split())
        if marker == "附則":
            root = "supplements"
    context = JPAmendingProvisionReference(
        level="article",
        label=str(_parse_japanese_number(candidate_match.group("number"))),
        text=f"第{candidate_match.group('number')}条",
        span=JPSourceSpan(candidate.unit_id, number_start, number_end),
        root=root,
        rule_id=_AMENDING_PROVISION_RULE_ID,
    )
    if context_cache is not None:
        context_cache[owner.unit_id] = context
    return context


def _build_amending_context_index(
    manifestation: JPHouseManifestation,
) -> dict[str, JPAmendingProvisionReference | None]:
    """Build clause→amending-article context in one source-unit pass.

    Act payloads can contain thousands of article-shaped provision units.  A
    backwards scan for every quote clause turns context recovery into an
    avoidable quadratic walk; this forward index keeps the same named
    boundary rule while making the parser's hot path linear in source units.
    """

    context_by_unit: dict[str, JPAmendingProvisionReference | None] = {}
    current: JPAmendingProvisionReference | None = None
    root = "body"
    for unit in manifestation.source_units:
        stripped = unit.text.strip()
        if "".join(stripped.split()) == "附則":
            root = "supplements"
        match = _AMENDING_ARTICLE_HEADER_RE.match(stripped)
        if match is not None:
            body = match.group("body")
            if "改正する" in body and "一部" in body:
                leading = len(unit.text) - len(unit.text.lstrip())
                current = JPAmendingProvisionReference(
                    level="article",
                    label=str(_parse_japanese_number(match.group("number"))),
                    text=f"第{match.group('number')}条",
                    span=JPSourceSpan(
                        unit.unit_id,
                        unit.char_start + leading + match.start("number"),
                        unit.char_start + leading + match.end("number"),
                    ),
                    root=root,
                    rule_id=_AMENDING_PROVISION_RULE_ID,
                )
            elif any(
                marker in body
                for marker in _AMENDING_CONTEXT_HARD_BOUNDARY_MARKERS
            ):
                current = None
        context_by_unit[unit.unit_id] = current
    return context_by_unit


@dataclass(frozen=True, slots=True)
class _StructuralResidual:
    """Typed parser residue for a recognized structural candidate.

    The public parse result keeps unresolved candidates in ``StageResult``;
    this narrow internal carrier lets the recognizer retain a more specific
    reason than the generic family fallback without turning a rejected
    candidate into replay authority.
    """

    kind: str
    reason: str


@dataclass(slots=True)
class _OccupiedSpanIndex:
    """Sorted source-span index for candidate overlap admission.

    The parser walks source units in source order, but the old implementation
    rescanned every already-owned span for every candidate segment.  A real
    House manifestation therefore turned a local interval check into an
    avoidable O(candidates × owned-spans) walk.  This index keeps the same
    half-open overlap rule while making the common ordered append path O(1)
    and arbitrary lookups O(log n).
    """

    spans: list[tuple[int, int]]
    starts: list[int]

    def __init__(self, initial: tuple[tuple[int, int], ...] = ()) -> None:
        self.spans = []
        self.starts = []
        for span in initial:
            self.add(span)

    def add(self, span: tuple[int, int]) -> None:
        start, end = span
        if start < 0 or end <= start:
            raise ValueError("occupied source span must be a non-empty half-open interval")
        if not self.starts or start >= self.starts[-1]:
            self.starts.append(start)
            self.spans.append(span)
            return
        index = bisect_left(self.starts, start)
        self.starts.insert(index, start)
        self.spans.insert(index, span)

    def overlaps(self, span: tuple[int, int]) -> bool:
        start, end = span
        if start < 0 or end <= start:
            return False
        index = bisect_left(self.starts, start)
        if index and self.spans[index - 1][1] > start:
            return True
        return index < len(self.spans) and self.spans[index][0] < end


def build_japanese_parser_lifecycle_report(
    parity: JPParserParityReport | None = None,
    *,
    corpus_parity_proven: bool = False,
    span_coverage_proven: bool = False,
    downstream_integration_proven: bool = False,
) -> JPParserLifecycleReport:
    """Build the compatibility/deletion account for one parser checkpoint.

    The default is deliberately not deletion-ready: a single synthetic parity
    witness cannot stand in for corpus parity, total source-span accounting,
    or downstream parser/replay/timeline integration.  Callers can only clear
    those blockers by supplying explicit evidence from their owning phase.
    """

    blockers: list[str] = []
    parity_holds = parity.parity_holds if parity is not None else None
    if parity is None:
        blockers.append("synthetic_parity_report_missing")
    elif not parity_holds:
        blockers.append("compatibility_parity_failed")
    if not corpus_parity_proven:
        blockers.append("corpus_parity_unproven")
    if not span_coverage_proven:
        blockers.append("source_span_coverage_unproven")
    if not downstream_integration_proven:
        blockers.append("downstream_integration_unproven")
    return JPParserLifecycleReport(
        canonical_parser="lawvm.japan.amendment_parser.parse_japanese_amendments",
        compatibility_entry_point=(
            "lawvm.japan.amendment_ast.parse_exact_quote_replacements"
        ),
        compatibility_delegates=True,
        compatibility_replay_authorized=False,
        parity_holds=parity_holds,
        corpus_parity_proven=corpus_parity_proven,
        span_coverage_proven=span_coverage_proven,
        downstream_integration_proven=downstream_integration_proven,
        deletion_ready=not blockers,
        deletion_blockers=tuple(blockers),
    )


def build_japanese_parser_parity_report(
    manifestation: JPHouseManifestation,
) -> JPParserParityReport:
    """Compare the canonical parser with the compatibility surface.

    The compatibility surface now delegates to the canonical parser.  Keeping
    this report makes that deletion/promotion criterion executable and prevents
    a future second recognizer from being added silently.
    """
    canonical = _parse_exact_quote_canonical(manifestation)
    from lawvm.japan.amendment_ast import parse_exact_quote_replacements

    compatibility = parse_exact_quote_replacements(manifestation)

    def signature(clause: JPAmendmentClause) -> tuple[object, ...]:
        return (
            clause.family,
            clause.source_unit_id,
            clause.source_span.as_tuple(),
            tuple((ref.level, ref.label, ref.root) for ref in clause.target_path),
            clause.old_text.text,
            clause.new_text.text,
        )

    return JPParserParityReport(
        canonical_clause_signatures=tuple(signature(item) for item in canonical.value.clauses),
        compatibility_clause_signatures=tuple(
            signature(item) for item in compatibility.value.clauses
        ),
        canonical_residual_kinds=tuple(item.kind for item in canonical.residuals),
        compatibility_residual_kinds=tuple(item.kind for item in compatibility.residuals),
    )


def _parse_exact_quote_canonical(
    manifestation: JPHouseManifestation,
    *,
    block_references: tuple[JPWorkReference, ...] | None = None,
    context_cache: dict[str, JPAmendingProvisionReference | None] | None = None,
) -> StageResult[JPAmendmentParse]:
    """Canonical single-pass parser for the exact-quote family."""
    if block_references is None:
        block_references = _work_block_references(manifestation.source_units)
    text = manifestation.decoded_text
    # An empty/metadata-only House response legitimately has no visible source
    # units.  Keep the parser total without inventing a legal address; the
    # artifact id is used only as a residual scope if a malformed quote later
    # needs one.
    default_unit_id = (
        manifestation.source_units[0].unit_id
        if manifestation.source_units
        else manifestation.artifact_id
    )
    clauses: list[JPAmendmentClause] = []
    residuals: list[Residual] = []
    family_residual_counts: Counter[str] = Counter()
    previous_quote_references: tuple[JPStructuralReference, ...] = ()
    previous_quote_clause_start: int | None = None

    def retain_residual(residual: Residual) -> None:
        residuals.append(residual)
        family_residual_counts["exact_quote"] += 1

    cursor = 0
    while True:
        old_open = text.find("「", cursor)
        if old_open < 0:
            break
        old_close = text.find("」", old_open + 1)
        if old_close < 0:
            retain_residual(
                _residual(
                    kind="japan_amendment_unclosed_quote",
                    reason="quoted old wording has no closing bracket",
                    unit_id=default_unit_id,
                    start=old_open,
                    end=min(len(text), old_open + 400),
                    text=text[old_open : min(len(text), old_open + 400)],
                )
            )
            break
        new_open = _find_next_quote(text, old_close + 1, "「", limit=120)
        if new_open is None:
            cursor = old_close + 1
            continue
        new_close = text.find("」", new_open + 1)
        if new_close < 0:
            retain_residual(
                _residual(
                    kind="japan_amendment_unclosed_replacement_quote",
                    reason="quoted replacement wording has no closing bracket",
                    unit_id=default_unit_id,
                    start=new_open,
                    end=min(len(text), new_open + 400),
                    text=text[new_open : min(len(text), new_open + 400)],
                )
            )
            break
        if old_close == old_open + 1 or new_close == new_open + 1:
            retain_residual(
                _residual(
                    kind="japan_amendment_empty_quote",
                    reason=(
                        "an exact-quote candidate has an empty old or replacement "
                        "anchor and is not admitted to the text-patch family"
                    ),
                    unit_id=default_unit_id,
                    start=old_open,
                    end=new_close + 1,
                    text=text[old_open : new_close + 1],
                )
            )
            cursor = new_close + 1
            continue
        quote_unit = manifestation.unit_for_span(old_open, old_open + 1)
        if quote_unit is None:
            end = _clause_end(text, new_close + 1)
            if end is None:
                cursor = new_close + 1
                continue
            retain_residual(
                _residual(
                    kind="japan_amendment_source_unit_unresolved",
                    reason="quoted candidate is not owned by one decoded source unit",
                    unit_id=default_unit_id,
                    start=old_open,
                    end=end,
                    text=text[old_open:end],
                )
            )
            cursor = new_close + 1
            continue
        clause_start = max(_clause_start(text, old_open), quote_unit.char_start)
        candidate_end = _clause_end(text, new_close + 1)
        references = _quote_target_references(
            text,
            clause_start=clause_start,
            local_start=cursor,
            old_open=old_open,
            unit_id=quote_unit.unit_id,
            previous=previous_quote_references,
            previous_clause_start=previous_quote_clause_start,
        )
        # ``_quote_target_references`` composes a local ``同条``/``同項``
        # continuation with the prior typed context.  Re-run the bounded
        # supplementary-root normalizer over that composed waist so an
        # explicit ``附則`` marker is not lost at the composition seam.
        references = _inherit_supplementary_root_continuations(
            text[clause_start:old_open],
            references,
            header_start=clause_start,
        )
        # A long multi-quote sentence may not expose its terminating ``改め``
        # marker within the bounded look-ahead for its first quote pairs.  They
        # are still typed context for the later pair that owns the complete
        # clause; retain their references without admitting a clause or
        # dropping the source candidate.
        if candidate_end is None:
            if references:
                previous_quote_references = references
                previous_quote_clause_start = clause_start
            cursor = new_close + 1
            continue
        end = candidate_end
        clause_text = text[clause_start:end]
        owning_unit = manifestation.unit_for_span(clause_start, end)
        if owning_unit is None:
            retain_residual(
                _residual(
                    kind="japan_amendment_source_unit_crossing",
                    reason=(
                        "candidate clause crosses House structural source-unit "
                        "boundaries and cannot be assigned without widening"
                    ),
                    unit_id=quote_unit.unit_id,
                    start=clause_start,
                    end=end,
                    text=clause_text,
                )
            )
            cursor = new_close + 1
            continue
        unit_id = owning_unit.unit_id
        amending_provision = _amending_provision_context(
            manifestation,
            JPSourceSpan(unit_id, clause_start, end),
            context_cache=context_cache,
        )
        incompatible_families = _family_candidates(_outside_japanese_quotes(clause_text))
        if incompatible_families:
            if _is_mixed_quote_insert_candidate(clause_text):
                retain_residual(
                    _residual(
                        kind="japan_amendment_compound_deferred",
                        reason=(
                            "quote replacement is coupled to a trailing typed "
                            "insert action and is deferred to the compound parser"
                        ),
                        unit_id=unit_id,
                        start=clause_start,
                        end=end,
                        text=clause_text,
                    )
                )
                cursor = new_close + 1
                continue
            retain_residual(
                _residual(
                    kind="japan_amendment_family_ambiguous",
                    reason=(
                        "an exact-quote candidate also carries an incompatible "
                        "structural action marker outside its quoted text; the "
                        "parser will not select one action by precedence"
                    ),
                    unit_id=unit_id,
                    start=clause_start,
                    end=end,
                    text=clause_text,
                )
            )
            cursor = new_close + 1
            continue
        if not references:
            retain_residual(
                _residual(
                    kind="japan_amendment_target_unresolved",
                    reason="quote replacement has no explicit article/paragraph/item target",
                    unit_id=unit_id,
                    start=clause_start,
                    end=end,
                    text=clause_text,
                )
            )
            cursor = new_close + 1
            continue
        previous_quote_references = references
        previous_quote_clause_start = clause_start
        target_header = text[clause_start:old_open]
        candidate_target_work = _find_target_work(
            text,
            clause_start,
            unit_id,
            target_header,
            block_references=block_references,
        )
        target_work = _owned_target_work(manifestation, candidate_target_work)
        if candidate_target_work is not None and target_work is None:
            retain_residual(
                _residual(
                    kind="japan_amendment_target_work_span_unresolved",
                    reason=(
                        "target-work reference was found, but its source span is "
                        "not owned by one House source unit"
                    ),
                    unit_id=unit_id,
                    start=clause_start,
                    end=end,
                    text=clause_text,
                )
            )
            cursor = new_close + 1
            continue
        # One Japanese amendment sentence may own several independent
        # quote-pair replacements (``第二条中「A」を「B」に、「C」を「D」に
        # 改める``).  The source span is intentionally shared by those
        # clauses, but the quote anchors are distinct semantic units.  Include
        # both quote spans in the stable identity so neither clause collides
        # with nor replaces the other in the evidence ledger.
        clause_id = "jpclause:" + hashlib.sha256(
            (
                f"{manifestation.digest}:exact_quote:{clause_start}:{end}:"
                f"{old_open}:{old_close}:{new_open}:{new_close}"
            ).encode("utf-8")
        ).hexdigest()[:24]
        clauses.append(
            JPAmendmentClause(
                clause_id=clause_id,
                source_unit_id=unit_id,
                source_span=JPSourceSpan(unit_id, clause_start, end),
                target_work=target_work,
                target_path=references,
                old_text=JPQuotedTextAnchor(
                    text[old_open + 1 : old_close],
                    JPSourceSpan(unit_id, old_open + 1, old_close),
                ),
                new_text=JPReplacementPayload(
                    text[new_open + 1 : new_close],
                    JPSourceSpan(unit_id, new_open + 1, new_close),
                ),
                surface_text=clause_text,
                amending_provision=amending_provision,
            )
        )
        # Continue at the end of this replacement pair.  Advancing to the
        # sentence terminator would silently skip a following quote pair in
        # the same source clause; the next iteration will recover the same
        # typed structural header and emit a sibling clause with its own
        # quote witness.
        cursor = new_close + 1
    total = len(clauses) + len(residuals)
    return StageResult(
        value=JPAmendmentParse(
            manifestation_id=manifestation.artifact_id,
            clauses=tuple(clauses),
            scanned_candidates=total,
            family_counts=(("exact_quote", len(clauses)),),
            family_residual_counts=tuple(sorted(family_residual_counts.items())),
        ),
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_exact_quote_candidates",
            total=total,
            owned=len(clauses),
            residual=len(residuals),
            totality_claimed=True,
        ),
    )


def parse_japanese_amendments(
    manifestation: JPHouseManifestation,
    *,
    allowed_families: FrozenSet[str] = ALL_JAPAN_AMENDMENT_FAMILIES,
) -> StageResult[JPAmendmentParse]:
    """Recognize supported ``改め文`` families in one source pass.

    The exact-quote helper remains the implementation of that already-tested
    family, while this function owns the family census and the structural
    families.  It is deliberately conservative around payload ownership: a
    following provision is used only when it is wholly contained in the next
    source unit and has an explicit structural reference.
    """
    unknown_families = set(allowed_families) - ALL_JAPAN_AMENDMENT_FAMILIES
    if unknown_families:
        raise ValueError(
            "unknown Japan amendment families: " + ", ".join(sorted(unknown_families))
        )
    block_references = _work_block_references(manifestation.source_units)
    context_cache = _build_amending_context_index(manifestation)
    exact = _parse_exact_quote_canonical(
        manifestation,
        block_references=block_references,
        context_cache=context_cache,
    )
    if allowed_families == frozenset({"exact_quote"}):
        value = replace(
            exact.value,
            family_counts=(("exact_quote", len(exact.value.clauses)),),
        )
        return StageResult(
            value=value,
            evidence=exact.evidence,
            residuals=exact.residuals,
            findings=exact.findings,
            coverage=exact.coverage,
            authority=exact.authority,
        )

    clauses = list(exact.value.clauses) if "exact_quote" in allowed_families else []
    residuals = list(exact.residuals) if "exact_quote" in allowed_families else []
    deferred_compounds: dict[tuple[int | None, int | None], list[Residual]] = {}
    for item in residuals:
        if item.kind == "japan_amendment_compound_deferred":
            deferred_compounds.setdefault((item.char_start, item.char_end), []).append(item)

    def take_deferred_compounds(
        unit_id: str,
        start: int,
        end: int,
    ) -> list[Residual]:
        matched: list[Residual] = []
        for key, items in tuple(deferred_compounds.items()):
            item_start, item_end = key
            if item_start is None or item_end is None:
                continue
            if items[0].source_unit_id != unit_id:
                continue
            if item_end <= start or item_start >= end:
                continue
            matched.extend(deferred_compounds.pop(key))
        return matched
    residuals = [
        item
        for item in residuals
        if item.kind != "japan_amendment_compound_deferred"
    ]
    family_residual_counts: Counter[str] = Counter(
        dict(exact.value.family_residual_counts)
        if "exact_quote" in allowed_families
        else {}
    )
    occupied = _OccupiedSpanIndex(
        tuple(
            (item.source_span.char_start, item.source_span.char_end)
            for item in clauses
        )
    )
    # Exact-quote parsing owns malformed/ambiguous quote spans as typed
    # residuals too.  Carry those spans into the structural pass so a residual
    # is not re-emitted as a second competing family claim.
    for item in residuals:
        if item.char_start is not None and item.char_end is not None:
            occupied.add((item.char_start, item.char_end))
    family_counts: Counter[str] = Counter(item.family for item in clauses)
    for unit in manifestation.source_units:
        for local_start, local_end in _candidate_segments(unit):
            start = unit.char_start + local_start
            end = unit.char_start + local_end
            if occupied.overlaps((start, end)):
                continue
            segment = unit.text[local_start:local_end]
            family = _classify_family(segment)
            if family is None:
                continue
            if family == "ambiguous":
                if (
                    _is_mixed_quote_insert_candidate(segment)
                    and "exact_quote" in allowed_families
                    and "insert" in allowed_families
                ):
                    compound = _parse_mixed_quote_insert_segment(
                        manifestation,
                        unit,
                        local_start,
                        local_end,
                        block_references=block_references,
                        context_cache=context_cache,
                    )
                    if isinstance(compound, tuple):
                        deferred = take_deferred_compounds(unit.unit_id, start, end)
                        if deferred:
                            family_residual_counts["exact_quote"] = max(
                                0,
                                family_residual_counts["exact_quote"] - len(deferred),
                            )
                        clauses.extend(compound)
                        family_counts.update(item.family for item in compound)
                        for item in compound:
                            occupied.add(
                                (
                                    item.source_span.char_start,
                                    item.source_span.char_end,
                                )
                            )
                        continue
                    deferred = take_deferred_compounds(unit.unit_id, start, end)
                    if deferred:
                        residuals.extend(deferred)
                    else:
                        residuals.append(
                            _residual(
                                kind=compound.kind,
                                reason=compound.reason,
                                unit_id=unit.unit_id,
                                start=start,
                                end=end,
                                text=segment,
                            )
                        )
                        family_residual_counts["ambiguous"] += 1
                    occupied.add((start, end))
                    continue
                residuals.append(
                    _residual(
                        kind="japan_amendment_family_ambiguous",
                        reason=(
                            "one source segment contains incompatible amendment "
                            "action markers; the parser will not select a family "
                            "by marker ordering"
                        ),
                        unit_id=unit.unit_id,
                        start=start,
                        end=end,
                        text=segment,
                    )
                )
                family_residual_counts["ambiguous"] += 1
                occupied.add((start, end))
                continue
            if family not in allowed_families:
                residuals.append(
                    _residual(
                        kind="japan_amendment_family_not_admitted",
                        reason=(
                            f"recognized amendment family {family!r} is outside "
                            "the caller's promoted parser profile"
                        ),
                        unit_id=unit.unit_id,
                        start=start,
                        end=end,
                        text=segment,
                    )
                )
                family_residual_counts[family] += 1
                occupied.add((start, end))
                continue
            attempt = _parse_structural_segment(
                manifestation,
                unit,
                local_start,
                local_end,
                family,
                block_references=block_references,
                context_cache=context_cache,
            )
            if isinstance(attempt, _StructuralResidual):
                residuals.append(
                    _residual(
                        kind=attempt.kind,
                        reason=attempt.reason,
                        unit_id=unit.unit_id,
                        start=start,
                        end=end,
                        text=segment,
                    )
                )
                family_residual_counts[family] += 1
                occupied.add((start, end))
                continue
            clause = attempt
            if clause is None:
                residuals.append(
                    _residual(
                        kind="japan_amendment_family_unresolved",
                        reason=(
                            "surface amendment verb was found, but the target "
                            "reference or payload could not be typed"
                        ),
                        unit_id=unit.unit_id,
                        start=start,
                        end=end,
                        text=segment,
                    )
                )
                family_residual_counts[family] += 1
                occupied.add((start, end))
                continue
            clauses.append(clause)
            family_counts[family] += 1
            occupied.add((clause.source_span.char_start, clause.source_span.char_end))

    # Any deferred compound not reached by the structural candidate walk stays
    # visible as its original typed residual.
    for deferred in deferred_compounds.values():
        residuals.extend(deferred)

    # Each accepted candidate or residual owns one semantic source span.  The
    # parser does not pretend ordinary non-operative prose is a candidate.
    total = len(clauses) + len(residuals)
    return StageResult(
        value=JPAmendmentParse(
            manifestation_id=manifestation.artifact_id,
            clauses=tuple(clauses),
            scanned_candidates=total,
            family_counts=tuple(sorted(family_counts.items())),
            family_residual_counts=tuple(sorted(family_residual_counts.items())),
        ),
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_amendment_candidates",
            total=total,
            owned=len(clauses),
            residual=len(residuals),
            totality_claimed=True,
        ),
    )


def _candidate_segments(unit: JPHouseSourceUnit) -> tuple[tuple[int, int], ...]:
    text = unit.text
    segments: list[tuple[int, int]] = []
    start = 0
    for index, char in enumerate(text):
        if char in "。\n":
            if text[start:index + 1].strip():
                segments.append((start, index + 1))
            start = index + 1
    if text[start:].strip():
        segments.append((start, len(text)))
    return tuple(segments)


def _classify_family(segment: str) -> str | None:
    if _is_supplementary_root_compound(segment):
        return "supplementary_root_compound"
    if "「" in segment and "」" in segment and "改め" in segment:
        if _family_candidates(_outside_japanese_quotes(segment)):
            return "ambiguous"
        return "exact_quote"
    candidates = _family_candidates(segment)
    if len(candidates) > 1:
        return "ambiguous"
    return candidates[0] if candidates else None


def _is_mixed_quote_insert_candidate(segment: str) -> bool:
    """Prefilter one bounded quote-then-insert compound construction."""

    if "「" not in segment or "」" not in segment or "改め" not in segment:
        return False
    if "、" not in segment:
        return False
    return "の次に次の" in segment and "を加える" in segment


def _outside_japanese_quotes(segment: str) -> str:
    """Return surface text outside balanced Japanese quotation spans."""

    depth = 0
    outside: list[str] = []
    for char in segment:
        if char == "「":
            depth += 1
            continue
        if char == "」" and depth:
            depth -= 1
            continue
        if depth == 0:
            outside.append(char)
    return "".join(outside)


def _family_candidates(segment: str) -> list[str]:
    if _is_supplementary_root_compound(segment):
        return ["supplementary_root_compound"]
    candidates: list[str] = []
    if any(token in segment for token in ("削る", "削除する", "削除")):
        candidates.append("repeal")
    if any(token in segment for token in ("次のように改める", "次のように定める")):
        candidates.append("structured_replace")
    if any(token in segment for token in ("次に次の", "前に次の", "を加える", "を追加する")):
        candidates.append("insert")
    if any(token in segment for token in ("移す", "移動する", "移置する")):
        candidates.append("move")
    if (
        _has_typed_reference_before_marker(segment, "とする")
        and "から" in segment
        and "まで" in segment
    ):
        candidates.append("range_shift")
    if (
        _has_typed_reference_before_marker(segment, "とする")
        and not ("から" in segment and "まで" in segment)
    ):
        candidates.append("renumber")
    return candidates


def _is_supplementary_root_compound(segment: str) -> bool:
    """Recognize the bounded source shape for a root compound candidate.

    This is a parser prefilter only.  The dedicated parser below must still
    prove the root reference, inline heading span, following heading unit and
    following numbered payload before it emits the typed carrier.
    """

    if "附則を附則" not in segment or "見出しとして" not in segment:
        return False
    if "附則に次の一項を加える" not in segment:
        return False
    return _SUPPLEMENTARY_ROOT_COMPOUND_RE.search(segment) is not None


def _has_typed_reference_before_marker(segment: str, marker: str) -> bool:
    """Recognize a structural marker only when its destination is typed.

    ``とする`` occurs throughout ordinary Japanese legal prose (for example,
    ``会社を子会社とすることができる``).  Treating that surface substring as
    a renumber/range action made payload paragraphs look like amendment
    instructions.  The amendment grammar instead requires the final typed
    structural reference to end immediately before the marker; a one-reference
    shape remains a candidate and is later rejected by the arity validator.
    This is a prefilter only—the typed reference parser and family lowering
    still own all semantic decisions.
    """

    marker_start = segment.find(marker)
    if marker_start < 0:
        return False
    prefix = segment[:marker_start].rstrip(" \t\r\n\u3000")
    # Range forms place the terminal ``まで`` immediately before ``とする``;
    # it belongs to the range grammar, not to the structural reference token.
    reference_prefix = (
        prefix[:-2].rstrip(" \t\r\n\u3000")
        if prefix.endswith("まで")
        else prefix
    )
    if not reference_prefix:
        return False
    references = _parse_structural_references(
        reference_prefix,
        "japan.family.prefilter",
        0,
    )
    if not references:
        return False
    return references[-1].span.char_end == len(reference_prefix)


def _insert_relation(segment: str) -> Literal["before", "after"] | None:
    """Parse the Japanese anchor relation without defaulting on absence."""

    before = "前に" in segment
    after = "後に" in segment or "次に" in segment
    if before == after:
        return None
    return "before" if before else "after"


_DIRECT_CHILD_KIND = {
    "part": "chapter",
    "chapter": "section",
    "division": "subdivision",
    "subdivision": "hcontainer",
    "hcontainer": "section",
    "section": "subsection",
    "subsection": "item",
    "item": "subitem",
}


def _insert_relation_for_payload(
    segment: str,
    target_refs: tuple[JPStructuralReference, ...],
    payload_refs: tuple[JPStructuralReference, ...],
) -> Literal["before", "after", "sorted_family"] | None:
    """Resolve an insert relation from an explicit source grammar.

    ``第X条の次に次の一条`` names a same-level anchor and therefore maps to
    ``after``.  ``第X条第二項に次の一号`` names a containing provision and a
    direct child payload, so it maps to the typed sorted-family placement
    (which has no sibling anchor).  A generic ``を加える`` sentence remains
    unresolved; no list order or parser order is a legal default.
    """

    explicit = _insert_relation(segment)
    if explicit is not None:
        return explicit
    if "に次の" not in segment or not target_refs or not payload_refs:
        return None
    target_kind = _reference_kind(target_refs[-1].level)
    payload_kind = _reference_kind(payload_refs[0].level)
    if payload_kind == target_kind:
        return "after"
    if _DIRECT_CHILD_KIND.get(target_kind) == payload_kind:
        return "sorted_family"
    return None


def _insert_payload_level(segment: str) -> str | None:
    """Read the explicitly introduced provision level for a child payload."""

    if "号を加える" in segment or "号を追加する" in segment:
        return "item"
    if "項を加える" in segment or "項を追加する" in segment:
        return "paragraph"
    if "条を加える" in segment or "条を追加する" in segment:
        return "article"
    return None


def _insert_payload_quantity(segment: str) -> int | None:
    """Return the explicitly introduced provision count, if present.

    The count is a source-language cardinality gate.  A payload introduced as
    ``次の四項`` cannot be represented by the current single-node payload
    carrier, so it remains a typed compound residual even when its first line
    happens to parse cleanly.
    """

    match = _INSERT_QUANTITY_RE.search(segment)
    if match is None:
        return None
    return _parse_japanese_number(match.group("number"))


def _next_nonempty_units(
    manifestation: JPHouseManifestation,
    unit: JPHouseSourceUnit,
    *,
    limit: int,
) -> tuple[JPHouseSourceUnit, ...]:
    """Return a bounded run of following non-empty source units."""

    if limit <= 0:
        raise ValueError("following source-unit limit must be positive")
    index = next(
        (position for position, candidate in enumerate(manifestation.source_units)
         if candidate.unit_id == unit.unit_id),
        None,
    )
    if index is None:
        return ()
    following: list[JPHouseSourceUnit] = []
    for candidate in manifestation.source_units[index + 1 :]:
        if not candidate.text.strip():
            continue
        following.append(candidate)
        if len(following) == limit:
            break
    return tuple(following)


def _parse_supplementary_root_compound(
    manifestation: JPHouseManifestation,
    unit: JPHouseSourceUnit,
    local_start: int,
    local_end: int,
    *,
    block_references: tuple[JPWorkReference, ...] = (),
    context_cache: dict[str, JPAmendingProvisionReference | None] | None = None,
) -> JPAmendmentClause | _StructuralResidual:
    """Parse the three-effect supplementary-root source construction.

    The following heading and numbered paragraph are both required.  If either
    is absent, the candidate remains a named residual rather than consuming an
    arbitrary nearby unit or treating a heading as the paragraph payload.
    """

    segment = unit.text[local_start:local_end]
    global_start = unit.char_start + local_start
    global_end = unit.char_start + local_end
    match = _SUPPLEMENTARY_ROOT_COMPOUND_RE.search(segment)
    if match is None:
        return _StructuralResidual(
            kind="japan_amendment_supplementary_root_compound_unresolved",
            reason=(
                "supplementary-root compound marker did not satisfy the named "
                "bounded source grammar"
            ),
        )
    source_marker = _family_marker(segment, "supplementary_root_compound")
    if source_marker is None:
        return _StructuralResidual(
            kind="japan_amendment_supplementary_root_compound_unresolved",
            reason="supplementary-root compound has no typed insertion marker",
        )
    marker_start, _marker_end = source_marker
    header = segment[:marker_start]
    refs = _parse_structural_references(header, unit.unit_id, global_start)
    if len(refs) != 1 or refs[0].root != "supplements" or refs[0].level != "paragraph":
        return _StructuralResidual(
            kind="japan_amendment_supplementary_root_reference_unresolved",
            reason=(
                "supplementary-root compound requires exactly one direct "
                "附則 paragraph reference"
            ),
        )
    if not _single_structural_target_path(header, refs, global_start):
        return _StructuralResidual(
            kind="japan_amendment_target_compound_unresolved",
            reason=(
                "supplementary-root compound header names more than one "
                "structural target"
            ),
        )
    following = _next_nonempty_units(manifestation, unit, limit=2)
    if len(following) < 2:
        return _StructuralResidual(
            kind="japan_amendment_supplementary_root_payload_unresolved",
            reason=(
                "supplementary-root compound requires a following heading and "
                "a following numbered paragraph"
            ),
        )
    heading_unit, payload_unit = following
    heading_match = _SUPPLEMENTARY_HEADING_RE.fullmatch(heading_unit.text)
    if heading_match is None:
        return _StructuralResidual(
            kind="japan_amendment_supplementary_root_heading_unresolved",
            reason=(
                "the first following non-empty source unit is not one explicit "
                "supplementary heading"
            ),
        )
    payload_refs = _parse_leading_payload_references(
        payload_unit.text,
        payload_unit.unit_id,
        payload_unit.char_start,
        bare_payload_level="paragraph",
    )
    if len(payload_refs) != 1 or payload_refs[0].level != "paragraph":
        return _StructuralResidual(
            kind="japan_amendment_supplementary_root_payload_unresolved",
            reason=(
                "the second following non-empty source unit does not carry one "
                "typed paragraph marker"
            ),
        )
    payload_reference = replace(payload_refs[0], root="supplements")
    heading_text = heading_match.group("heading")
    heading_start = heading_unit.char_start + heading_match.start("heading")
    heading_span = JPSourceSpan(
        heading_unit.unit_id,
        heading_start,
        heading_unit.char_start + heading_match.end("heading"),
    )
    inline_heading_span = JPSourceSpan(
        unit.unit_id,
        global_start + match.start("inline_heading"),
        global_start + match.end("inline_heading"),
    )
    payload = JPInsertedProvisionPayload(
        kind="subsection",
        label=payload_reference.label,
        text=payload_unit.text.strip(),
        span=JPSourceSpan(
            payload_unit.unit_id,
            payload_unit.char_start,
            payload_unit.char_end,
        ),
    )
    clause_span = JPSourceSpan(unit.unit_id, global_start, global_end)
    amending_provision = _amending_provision_context(
        manifestation,
        clause_span,
        context_cache=context_cache,
    )
    candidate_target_work = _find_target_work(
        manifestation.decoded_text,
        global_start,
        unit.unit_id,
        header,
        block_references=block_references,
    )
    target_work = _owned_target_work(manifestation, candidate_target_work)
    if candidate_target_work is not None and target_work is None:
        return _StructuralResidual(
            kind="japan_amendment_target_work_span_unresolved",
            reason=(
                "supplementary-root compound target-work reference crosses "
                "House source-unit boundaries"
            ),
        )
    empty_anchor = JPQuotedTextAnchor("", clause_span)
    empty_payload = JPReplacementPayload("", clause_span)
    return JPAmendmentClause(
        clause_id=_clause_id(
            manifestation,
            global_start,
            global_end,
            "supplementary_root_compound",
        ),
        source_unit_id=unit.unit_id,
        source_span=clause_span,
        target_work=target_work,
        target_path=(refs[0],),
        old_text=empty_anchor,
        new_text=empty_payload,
        surface_text=segment,
        amending_provision=amending_provision,
        action="supplementary_root_compound",
        family="supplementary_root_compound",
        payload=JPSupplementaryRootCompoundPayload(
            root_reference=refs[0],
            inline_heading_text=match.group("inline_heading"),
            inline_heading_span=inline_heading_span,
            inserted_heading_text=heading_text,
            inserted_heading_span=heading_span,
            inserted_payload=payload,
            span=clause_span,
            rule_id=JAPAN_SUPPLEMENTARY_ROOT_COMPOUND_RULE_ID,
        ),
        payload_rule_id=JAPAN_SUPPLEMENTARY_ROOT_COMPOUND_RULE_ID,
    )


def _parse_structural_segment(
    manifestation: JPHouseManifestation,
    unit: JPHouseSourceUnit,
    local_start: int,
    local_end: int,
    family: str,
    *,
    block_references: tuple[JPWorkReference, ...] = (),
    context_cache: dict[str, JPAmendingProvisionReference | None] | None = None,
) -> JPAmendmentClause | _StructuralResidual | None:
    if family == "supplementary_root_compound":
        return _parse_supplementary_root_compound(
            manifestation,
            unit,
            local_start,
            local_end,
            block_references=block_references,
            context_cache=context_cache,
        )
    segment = unit.text[local_start:local_end]
    global_start = unit.char_start + local_start
    global_end = unit.char_start + local_end
    marker = _family_marker(segment, family)
    if marker is None:
        return None
    marker_start, marker_end = marker
    header = segment[:marker_start]
    refs = _parse_structural_references(header, unit.unit_id, global_start)
    if not refs:
        return _StructuralResidual(
            kind="japan_amendment_target_reference_unresolved",
            reason=(
                "recognized structural amendment wording has no typed target "
                "reference in its scoped header"
            ),
        )
    if not _single_structural_target_path(header, refs, global_start):
        # ``target_path`` is one parent-to-child address, not an implicit list
        # of siblings.  A phrase such as ``第1条及び第2条を削る`` must remain a
        # typed residual until a multi-target operation carrier exists; treating
        # the second reference as a child of the first would authorize the
        # wrong region if the tree happened to contain that shape.
        return _StructuralResidual(
            kind="japan_amendment_target_compound_unresolved",
            reason=(
                "structural amendment names multiple sibling references; "
                "the current target carrier owns one parent-to-child path only"
            ),
        )
    clause_span = JPSourceSpan(unit.unit_id, global_start, global_end)
    amending_provision = _amending_provision_context(
        manifestation,
        clause_span,
        context_cache=context_cache,
    )
    clause_id = _clause_id(manifestation, global_start, global_end, family)
    empty_anchor = JPQuotedTextAnchor(
        "",
        JPSourceSpan(unit.unit_id, global_start, max(global_start + 1, global_end)),
    )
    empty_payload = JPReplacementPayload(
        "",
        JPSourceSpan(unit.unit_id, global_start, max(global_start + 1, global_end)),
    )
    candidate_target_work = _find_target_work(
        manifestation.decoded_text,
        global_start,
        unit.unit_id,
        header,
        block_references=block_references,
    )
    target_work = _owned_target_work(manifestation, candidate_target_work)
    if candidate_target_work is not None and target_work is None:
        return _StructuralResidual(
            kind="japan_amendment_target_work_span_unresolved",
            reason=(
                "a contextual target-work reference was found, but its typed "
                "source span crosses House source-unit boundaries"
            ),
        )
    if family == "renumber" and len(refs) != 2:
        return _StructuralResidual(
            kind="japan_amendment_renumber_arity_unresolved",
            reason=(
                "renumbering requires exactly one typed source and one typed "
                "destination reference"
            ),
        )
    if family == "move" and len(refs) < 2:
        return _StructuralResidual(
            kind="japan_amendment_move_destination_reference_unresolved",
            reason=(
                "move wording has no complete typed destination-parent "
                "reference"
            ),
        )
    if family == "range_shift" and len(refs) != 4:
        return _StructuralResidual(
            kind="japan_amendment_range_bounds_unresolved",
            reason=(
                "range shift requires four typed bounds: source start/end and "
                "destination start/end"
            ),
        )
    if family == "repeal":
        return JPAmendmentClause(
            clause_id=clause_id,
            source_unit_id=unit.unit_id,
            source_span=clause_span,
            target_work=target_work,
            target_path=refs,
            old_text=empty_anchor,
            new_text=empty_payload,
            surface_text=segment,
            amending_provision=amending_provision,
            action="repeal",
            family=family,
            payload=JPRepealPayload(target_path=refs, span=clause_span),
        )
    if family == "renumber":
        return JPAmendmentClause(
            clause_id=clause_id,
            source_unit_id=unit.unit_id,
            source_span=clause_span,
            target_work=target_work,
            target_path=(refs[0],),
            old_text=empty_anchor,
            new_text=empty_payload,
            surface_text=segment,
            amending_provision=amending_provision,
            action="renumber",
            family=family,
            payload=JPMigrationPayload(
                from_path=(refs[0],),
                to_path=(refs[1],),
                span=clause_span,
            ),
        )
    if family == "move":
        return JPAmendmentClause(
            clause_id=clause_id,
            source_unit_id=unit.unit_id,
            source_span=clause_span,
            target_work=target_work,
            target_path=(refs[0],),
            old_text=empty_anchor,
            new_text=empty_payload,
            surface_text=segment,
            amending_provision=amending_provision,
            action="move",
            family=family,
            payload=JPMovePayload(
                from_path=(refs[0],),
                to_path=tuple(refs[1:]),
                span=clause_span,
            ),
        )
    if family == "range_shift":
        return JPAmendmentClause(
            clause_id=clause_id,
            source_unit_id=unit.unit_id,
            source_span=clause_span,
            target_work=target_work,
            target_path=(refs[0],),
            old_text=empty_anchor,
            new_text=empty_payload,
            surface_text=segment,
            amending_provision=amending_provision,
            action="range_shift",
            family=family,
            payload=JPRangeMigrationPayload(
                from_start=refs[0],
                from_end=refs[1],
                to_start=refs[2],
                to_end=refs[3],
                span=clause_span,
            ),
        )
    payload_text = segment[marker_end:].strip()
    payload_span = clause_span
    following_refs_for_relation: tuple[JPStructuralReference, ...] = ()
    payload_rule_id = ""
    if family in {"insert", "structured_replace"}:
        following = _following_payload(
            manifestation,
            unit,
            bare_payload_level=(
                _insert_payload_level(segment) if family == "insert" else None
            ),
        )
        if following is not None:
            following_unit, following_refs = following
            following_family = _classify_family(following_unit.text)
            if following_family is not None:
                return _StructuralResidual(
                    kind="japan_amendment_payload_following_header_unresolved",
                    reason=(
                        "the immediately following source unit is itself an "
                        "amendment header; it cannot be adopted as this "
                        "operation's payload"
                    ),
                )

            # The current payload carrier owns exactly one introduced node.
            # The explicit source cardinality is therefore a fail-closed gate:
            # ``次の四項`` and an absent quantity both remain residuals even
            # when the first payload line happens to look parseable.
            if family == "insert" and _insert_payload_quantity(segment) != 1:
                return _StructuralResidual(
                    kind="japan_amendment_payload_compound_unresolved",
                    reason=(
                        "insert wording does not prove exactly one introduced "
                        "payload node for the current operation carrier"
                    ),
                )

            leading_refs = _parse_leading_payload_references(
                following_unit.text,
                following_unit.unit_id,
                following_unit.char_start,
                bare_payload_level=(
                    _insert_payload_level(segment) if family == "insert" else None
                ),
            )
            if len(leading_refs) > 1:
                return _StructuralResidual(
                    kind="japan_amendment_payload_compound_unresolved",
                    reason=(
                        "the payload marker names multiple structural nodes "
                        "before its body; the operation does not own a single "
                        "replacement node"
                    ),
                )
            if len(leading_refs) == 1:
                following_refs_for_relation = leading_refs
                payload_text = following_unit.text.strip()
                payload_span = JPSourceSpan(
                    following_unit.unit_id,
                    following_unit.char_start,
                    following_unit.char_end,
                )
                payload_kind = _reference_kind(leading_refs[0].level)
                payload_label = leading_refs[0].label
                payload_rule_id = JAPAN_PAYLOAD_LEADING_REFERENCE_RULE_ID
            elif following_refs:
                # A structural reference found only inside the body is a
                # citation, not an owned payload marker.  Do not fall back to
                # the old whole-body interpretation: preserve the candidate as
                # a typed residual until the source grammar proves its boundary.
                return _StructuralResidual(
                    kind="japan_amendment_payload_leading_reference_unresolved",
                    reason=(
                        "the payload has structural references but no explicit "
                        "leading provision marker"
                    ),
                )
            else:
                payload_kind = _reference_kind(refs[-1].level)
                payload_label = refs[-1].label
        else:
            payload_kind = _reference_kind(refs[-1].level)
            payload_label = refs[-1].label
    else:
        payload_kind = _reference_kind(refs[-1].level)
        payload_label = refs[-1].label
    payload = JPStructuredReplacementPayload(
        kind=payload_kind,
        label=payload_label,
        text=payload_text,
        span=payload_span,
    )
    if family == "insert":
        relation = _insert_relation_for_payload(
            segment,
            refs,
            following_refs_for_relation,
        )
        if relation is None:
            return _StructuralResidual(
                kind="japan_amendment_insert_relation_unresolved",
                reason=(
                    "insert wording does not prove a same-level anchor or a "
                    "direct child sorted-family placement"
                ),
            )
        return JPAmendmentClause(
            clause_id=clause_id,
            source_unit_id=unit.unit_id,
            source_span=clause_span,
            target_work=target_work,
            target_path=refs,
            old_text=empty_anchor,
            new_text=empty_payload,
            surface_text=segment,
            amending_provision=amending_provision,
            action="insert",
            family=family,
            payload=JPInsertedProvisionPayload(
                kind=payload.kind,
                label=payload.label,
                text=payload.text,
                span=payload.span,
            ),
            anchor_relation=relation,
            anchor_relation_rule_id=JAPAN_INSERT_RELATION_RULE_ID,
            payload_rule_id=payload_rule_id,
        )
    return JPAmendmentClause(
        clause_id=clause_id,
        source_unit_id=unit.unit_id,
        source_span=clause_span,
        target_work=target_work,
        target_path=refs,
        old_text=empty_anchor,
        new_text=empty_payload,
        surface_text=segment,
        amending_provision=amending_provision,
        action="replace",
        family=family,
        payload=payload,
        payload_rule_id=payload_rule_id,
    )


def _parse_mixed_quote_insert_segment(
    manifestation: JPHouseManifestation,
    unit: JPHouseSourceUnit,
    local_start: int,
    local_end: int,
    *,
    block_references: tuple[JPWorkReference, ...] = (),
    context_cache: dict[str, JPAmendingProvisionReference | None] | None = None,
) -> tuple[JPAmendmentClause, JPAmendmentClause] | _StructuralResidual:
    """Split one typed quote-then-insert sentence at its action boundary."""

    segment = unit.text[local_start:local_end]
    old_open = segment.find("「")
    old_close = segment.find("」", old_open + 1)
    new_open = segment.find("「", old_close + 1)
    new_close = segment.find("」", new_open + 1)
    if min(old_open, old_close, new_open, new_close) < 0:
        return _StructuralResidual(
            kind="japan_amendment_compound_quote_unresolved",
            reason="compound quote-then-insert candidate lacks one complete quote pair",
        )
    change = segment.find("改め", new_close + 1)
    comma = segment.find("、", change + len("改め"))
    if change < 0 or comma < 0 or comma <= change:
        return _StructuralResidual(
            kind="japan_amendment_compound_boundary_unresolved",
            reason="compound quote-then-insert candidate has no typed action boundary",
        )
    insert_start = comma + 1
    while insert_start < len(segment) and segment[insert_start] in " \t\r\n\u3000":
        insert_start += 1
    if insert_start >= len(segment):
        return _StructuralResidual(
            kind="japan_amendment_compound_insert_unresolved",
            reason="compound quote-then-insert candidate has no trailing insert clause",
        )
    global_start = unit.char_start + local_start
    global_old_open = global_start + old_open
    references = _quote_target_references(
        manifestation.decoded_text,
        clause_start=global_start,
        local_start=global_start,
        old_open=global_old_open,
        unit_id=unit.unit_id,
        previous=(),
        previous_clause_start=None,
    )
    if not references:
        return _StructuralResidual(
            kind="japan_amendment_target_unresolved",
            reason="compound quote action has no typed target path",
        )
    quote_end = global_start + change + len("改め")
    quote_span = JPSourceSpan(unit.unit_id, global_start, quote_end)
    amending_provision = _amending_provision_context(
        manifestation,
        quote_span,
        context_cache=context_cache,
    )
    quote_header = segment[:old_open]
    candidate_target_work = _find_target_work(
        manifestation.decoded_text,
        global_start,
        unit.unit_id,
        quote_header,
        block_references=block_references,
    )
    target_work = _owned_target_work(manifestation, candidate_target_work)
    if candidate_target_work is not None and target_work is None:
        return _StructuralResidual(
            kind="japan_amendment_target_work_span_unresolved",
            reason="compound quote target-work witness is not source-unit owned",
        )
    clause_id = "jpclause:" + hashlib.sha256(
        (
            f"{manifestation.digest}:exact_quote:{global_start}:{quote_end}:"
            f"{global_old_open}:{global_start + old_close}:"
            f"{global_start + new_open}:{global_start + new_close}"
        ).encode("utf-8")
    ).hexdigest()[:24]
    quote_clause = JPAmendmentClause(
        clause_id=clause_id,
        source_unit_id=unit.unit_id,
        source_span=quote_span,
        target_work=target_work,
        target_path=references,
        old_text=JPQuotedTextAnchor(
            segment[old_open + 1 : old_close],
            JPSourceSpan(
                unit.unit_id,
                global_start + old_open + 1,
                global_start + old_close,
            ),
        ),
        new_text=JPReplacementPayload(
            segment[new_open + 1 : new_close],
            JPSourceSpan(
                unit.unit_id,
                global_start + new_open + 1,
                global_start + new_close,
            ),
        ),
        surface_text=segment[:quote_end - global_start],
        amending_provision=amending_provision,
    )
    insert_attempt = _parse_structural_segment(
        manifestation,
        unit,
        local_start + insert_start,
        local_end,
        "insert",
        block_references=block_references,
        context_cache=context_cache,
    )
    if isinstance(insert_attempt, _StructuralResidual):
        return insert_attempt
    if insert_attempt is None:
        return _StructuralResidual(
            kind="japan_amendment_compound_insert_unresolved",
            reason="compound trailing insert did not produce a typed clause",
        )
    if len(insert_attempt.target_path) == 1 and insert_attempt.target_path[0].level == "item":
        parent = tuple(
            item
            for item in quote_clause.target_path
            if item.level in {"part", "chapter", "division", "subdivision", "article", "paragraph"}
        )
        if not parent or parent[-1].level != "paragraph":
            return _StructuralResidual(
                kind="japan_amendment_compound_target_unresolved",
                reason=(
                    "a same-sentence shorthand item target has no typed article "
                    "and paragraph parent to inherit"
                ),
            )
        insert_attempt = replace(
            insert_attempt,
            target_path=parent + insert_attempt.target_path,
            payload_rule_id=(
                f"{insert_attempt.payload_rule_id}+{JAPAN_COMPOUND_SAME_PARENT_RULE_ID}"
            ),
        )
    return quote_clause, insert_attempt


def _following_payload(
    manifestation: JPHouseManifestation,
    unit: JPHouseSourceUnit,
    *,
    bare_payload_level: str | None = None,
) -> tuple[JPHouseSourceUnit, tuple[JPStructuralReference, ...]] | None:
    """Return the next non-empty explicit provision payload, if any.

    House HTML commonly materializes visual paragraph spacing as one or more
    empty source units between an amendment header and its payload.  Those
    units carry no legal text and may be skipped; the first non-empty unit
    remains the sole payload/header witness and is never searched past.
    """
    units = manifestation.source_units
    try:
        index = units.index(unit)
    except ValueError:
        return None
    for following in units[index + 1 :]:
        if not following.text.strip():
            continue
        refs = _parse_structural_references(
            following.text,
            following.unit_id,
            following.char_start,
            allow_bare_item=bare_payload_level is not None,
            bare_payload_level=bare_payload_level or "item",
        )
        return following, refs
    return None


_TARGET_REFERENCE_CONJUNCTIONS = ("及び", "並びに", "又は", "、", "，", "・", ",")


def _single_structural_target_path(
    header: str,
    refs: tuple[JPStructuralReference, ...],
    header_start: int,
) -> bool:
    """Return whether references form one parent-to-child target path.

    The AST intentionally has no implicit multi-target list.  Reference spans
    are already typed, so this check only inspects the bounded surface between
    adjacent references to identify an explicit conjunction; it does not grant
    replay authority or infer a target from free text.
    """

    for left, right in zip(refs, refs[1:], strict=False):
        start = left.span.char_end - header_start
        end = right.span.char_start - header_start
        if start < 0 or end > len(header) or start > end:
            return False
        between = header[start:end]
        if any(token in between for token in _TARGET_REFERENCE_CONJUNCTIONS):
            return False
    return True


def _owned_target_work(
    manifestation: JPHouseManifestation,
    target_work: JPWorkReference | None,
) -> JPWorkReference | None:
    """Rebind a contextual work reference to the unit that owns its span.

    Amendment blocks commonly name their target work on the immediately
    preceding House block.  The old helper carried the current clause's unit
    ID onto that contextual span, creating a false source witness.  Resolve
    ownership from the non-overlapping partition before the typed AST leaves
    the parser.
    """

    if target_work is None:
        return None
    owner = manifestation.unit_for_span(
        target_work.span.char_start, target_work.span.char_end
    )
    if owner is None:
        return None
    if owner.unit_id == target_work.span.unit_id:
        return target_work
    return replace(
        target_work,
        span=JPSourceSpan(
            owner.unit_id,
            target_work.span.char_start,
            target_work.span.char_end,
        ),
    )


def _quote_target_references(
    text: str,
    *,
    clause_start: int,
    local_start: int,
    old_open: int,
    unit_id: str,
    previous: tuple[JPStructuralReference, ...],
    previous_clause_start: int | None,
) -> tuple[JPStructuralReference, ...]:
    """Recover one quote pair's local typed target without sentence widening.

    A Japanese amendment sentence can change one article in several waves:
    ``第七百六十八条第二項ただし書中「A」...、同条第三項中「B」...、
    「C」...``.  Scanning from the sentence start for every quote incorrectly
    combines paragraph 2 and paragraph 3 into one nested path.  This helper
    scopes to the text since the preceding quote pair, then to the final typed
    ``中`` marker in that local segment.  ``同条``/``同項`` inherit only the
    explicitly typed parent from the immediately preceding quote; absent a
    local reference, same-sentence continuation inherits that prior path.
    It never searches another sentence or a neighbouring source unit.
    """

    start = max(clause_start, min(local_start, old_open))
    local = text[start:old_open]
    boundary = max(local.rfind("。"), local.rfind("\n"))
    same_sentence = boundary < 0
    if boundary >= 0:
        start += boundary + 1
        local = text[start:old_open]

    marker = local.rfind("中")
    focused_start = start
    if marker >= 0:
        # A prior structural action may mention several provisions before the
        # final ``同条…中`` target. Keep only the bounded phrase immediately
        # before that final marker; punctuation is a source-language boundary,
        # not a semantic fallback.
        prefix = local[:marker]
        delimiter = max(
            prefix.rfind("、"),
            prefix.rfind("，"),
            prefix.rfind(","),
        )
        focused_start = start + delimiter + 1
    focused = text[focused_start:old_open]
    local_references = _parse_structural_references(
        focused,
        unit_id,
        focused_start,
    )
    if local_references:
        same_clause = previous_clause_start == clause_start
        context_references = _parse_structural_references(
            text[clause_start:focused_start],
            unit_id,
            clause_start,
        )
        if "同条" in focused:
            article = (
                tuple(
                    reference
                    for reference in previous
                    if reference.level == "article"
                )
                if previous and same_clause
                else tuple(
                    reference
                    for reference in context_references
                    if reference.level == "article"
                )[-1:]
            )
            if article:
                return article + local_references
        if "同項" in focused:
            parent: list[JPStructuralReference] = (
                list(previous)
                if previous and same_clause
                else [
                    reference
                    for reference in context_references
                    if reference.level in {"article", "paragraph"}
                ]
            )
            # ``同項`` inherits the article/paragraph container, never the
            # prior item (or a prior sibling path).  The old first-paragraph
            # truncation only fired when the final reference already was a
            # paragraph, so ``第一号中…、同項第二号中…`` became
            # ``article/paragraph/item-1/item-2``.  Keep the nearest typed
            # paragraph and discard all descendants; this is a bounded
            # source-grammar normalization, not a live-tree fallback.
            paragraph_indices = [
                index
                for index, reference in enumerate(parent)
                if reference.level == "paragraph"
            ]
            if paragraph_indices:
                parent = parent[: paragraph_indices[-1] + 1]
            if parent:
                return tuple(parent) + local_references
        return local_references
    if same_sentence and previous and previous_clause_start == clause_start:
        return previous
    # The first quote in a sentence may not have a final ``中`` marker (for
    # example a bare target heading). Parse its full explicit header; an empty
    # result remains a typed parser residual at the caller.
    header = text[clause_start:old_open]
    return _parse_structural_references(header, unit_id, clause_start)


def _family_marker(segment: str, family: str) -> tuple[int, int] | None:
    markers = {
        "repeal": ("削る", "削除する", "削除"),
        "structured_replace": ("次のように改める", "次のように定める"),
        "insert": ("次の一条を加える", "次の項を加える", "を加える", "を追加する"),
        "renumber": ("とする",),
        "move": ("移す", "移動する", "移置する"),
        "range_shift": ("とする",),
        "supplementary_root_compound": ("附則に次の一項を加える",),
    }
    choices = markers.get(family, ())
    positions = [(segment.find(item), item) for item in choices if segment.find(item) >= 0]
    if not positions:
        return None
    start, item = min(positions, key=lambda pair: pair[0])
    return start, start + len(item)


def _reference_kind(level: str) -> str:
    return {
        "part": "part",
        "chapter": "chapter",
        "division": "division",
        "subdivision": "subdivision",
        "subdivision_item": "hcontainer",
        "appendix_table": "table",
        "appendix_figure": "appendix",
        "appendix_document": "appendix",
        "article": "section",
        "paragraph": "subsection",
        "item": "item",
        "table_of_contents": "table",
    }.get(level, "hcontainer")


def _clause_id(
    manifestation: JPHouseManifestation,
    start: int,
    end: int,
    family: str,
) -> str:
    import hashlib

    return "jpclause:" + hashlib.sha256(
        f"{manifestation.digest}:{family}:{start}:{end}".encode("utf-8")
    ).hexdigest()[:24]


__all__ = [
    "ALL_JAPAN_AMENDMENT_FAMILIES",
    "JAPAN_INSERT_RELATION_RULE_ID",
    "JAPAN_COMPOUND_SAME_PARENT_RULE_ID",
    "JAPAN_PAYLOAD_LEADING_REFERENCE_RULE_ID",
    "JAPAN_SUPPLEMENTARY_ROOT_COMPOUND_RULE_ID",
    "JPParserLifecycleReport",
    "JPParserParityReport",
    "build_japanese_parser_lifecycle_report",
    "build_japanese_parser_parity_report",
    "parse_japanese_amendments",
]
