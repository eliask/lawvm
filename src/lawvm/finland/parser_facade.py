"""Parser lane selector for Finland johtolause surface parsing."""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any
from collections.abc import Sequence

from lawvm.finland.johtolause.grammar.diff import (
    ParserDeltaReport,
    compare_surface_models_structural,
    compare_surface_parsers,
    parse_text_with,
)
from lawvm.finland.johtolause.surface_model import SurfaceClause
from lawvm.finland.johtolause.lexicon import Token
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.substrate.canonical_json import JsonValue

if TYPE_CHECKING:
    from lawvm.finland.johtolause.source_expression_population import (
        SourceExpressionPopulationRecorder,
    )

ParserLaneId = str  # grammar_owned | legacy_reference_fallback | old_parser_forced

_UNCONSUMED_TAIL_RE = compile_classifier_regex(
    r"^unconsumed tail at token (?P<index>[0-9]+) \((?P<category>[^)]{1,80})\)$",
    classifier_id="fi.parser_facade.unconsumed_tail",
)
_MAX_DECLINE_SNIPPET_CHARS = 400


@dataclass(frozen=True, slots=True)
class GrammarDeclineEvidence:
    """Bounded source witness for one grammar-parser decline.

    This is evidence only.  It never selects the legacy parser lane, authorizes
    an operation, or changes the clause returned by the production facade.  The
    source snippet is an exact bounded slice of the normalized parser input;
    offsets, when available, refer to that same input.
    """

    reason: str
    source_snippet: str
    source_snippet_truncated: bool
    token_index: int | None = None
    token_category: str | None = None
    token_text: str | None = None
    source_span: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        if not self.reason:
            raise ValueError("grammar decline evidence requires a reason")
        if len(self.source_snippet) > _MAX_DECLINE_SNIPPET_CHARS:
            raise ValueError("grammar decline source snippet exceeds 400 characters")
        if self.source_span is not None:
            start, end = self.source_span
            if start < 0 or end <= start:
                raise ValueError("grammar decline source span must be non-empty")
        if self.token_index is not None and self.token_index < 0:
            raise ValueError("grammar decline token index must be non-negative")

    def to_detail(self) -> dict[str, JsonValue]:
        """Project the carrier into a JSON/report detail row."""
        return {
            "reason": self.reason,
            "source_snippet": self.source_snippet,
            "source_snippet_truncated": self.source_snippet_truncated,
            "token_index": self.token_index,
            "token_category": self.token_category,
            "token_text": self.token_text,
            "source_span": self.source_span,
        }


def _bounded_decline_snippet(
    source_text: str,
    source_span: tuple[int, int] | None,
) -> tuple[str, bool]:
    if len(source_text) <= _MAX_DECLINE_SNIPPET_CHARS:
        return source_text, False
    if source_span is None:
        return source_text[:_MAX_DECLINE_SNIPPET_CHARS], True
    span_start = source_span[0]
    focus = max(0, min(span_start, len(source_text)))
    left = max(0, min(focus - 160, len(source_text) - _MAX_DECLINE_SNIPPET_CHARS))
    return source_text[left : left + _MAX_DECLINE_SNIPPET_CHARS], True


def _grammar_decline_evidence(
    decline: BaseException,
    tokens: Sequence[Token],
    source_text: str | None,
) -> GrammarDeclineEvidence:
    """Capture a decline's bounded source witness without interpreting it."""
    reason = str(decline) or "OutOfScope"
    token_index: int | None = None
    reported_category: str | None = None
    match = _UNCONSUMED_TAIL_RE.fullmatch(reason)
    if match is not None:
        token_index = int(match.group("index"))
        reported_category = match.group("category")

    token_category = reported_category
    token_text: str | None = None
    source_span: tuple[int, int] | None = None
    if token_index is not None and 0 <= token_index < len(tokens):
        token = tokens[token_index]
        token_category = token.cat
        token_text = token.text
        if token.char_start >= 0 and token.char_end > token.char_start:
            source_span = (token.char_start, token.char_end)

    snippet, truncated = _bounded_decline_snippet(source_text or "", source_span)
    return GrammarDeclineEvidence(
        reason=reason,
        source_snippet=snippet,
        source_snippet_truncated=truncated,
        token_index=token_index,
        token_category=token_category,
        token_text=token_text,
        source_span=source_span,
    )


@dataclass(frozen=True, slots=True)
class ProductionParseResult:
    """Token-level parse outcome for the production johtolause path."""

    clause: SurfaceClause
    parser_lane: ParserLaneId
    grammar_decline_reason: str | None = None
    grammar_decline_evidence: GrammarDeclineEvidence | None = None


def grammar_primary_enabled() -> bool:
    """True when the grammar parser is production primary (default ON)."""
    return os.environ.get("LAWVM_FI_NEW_PARSER", "1") not in ("0", "false", "off", "")


def parse_tokens_production(
    tokens: Any,
    *,
    jolloin_renumber_pairs: Any = None,
    source_text: str | None = None,
    source_expression_recorder: SourceExpressionPopulationRecorder | None = None,
) -> ProductionParseResult:
    """Grammar-primary parse with legacy fallback on ``OutOfScope``.

    ``source_text`` is the normalized text corresponding to ``tokens``.  The
    production API supplies it so every fallback decline has a bounded source
    witness; direct token-only callers still receive the typed reason and token
    metadata when available.
    """
    from lawvm.finland.johtolause.grammar.parser import (
        OutOfScope as GrammarOutOfScope,
        parse as grammar_parse,
    )

    jolloin_arg = jolloin_renumber_pairs if jolloin_renumber_pairs else None
    if grammar_primary_enabled():
        try:
            clause = grammar_parse(
                tokens,
                jolloin_renumber_pairs=jolloin_arg,
                source_expression_recorder=source_expression_recorder,
            )
            return ProductionParseResult(clause=clause, parser_lane="grammar_owned")
        except GrammarOutOfScope as decline:
            if source_expression_recorder is not None:
                source_expression_recorder.record_parser_decline(
                    str(decline) or "OutOfScope"
                )
            clause = _surface_parse(tokens, jolloin_renumber_pairs=jolloin_arg)
            return ProductionParseResult(
                clause=clause,
                parser_lane="legacy_reference_fallback",
                grammar_decline_reason=str(decline) or "OutOfScope",
                grammar_decline_evidence=_grammar_decline_evidence(
                    decline,
                    tokens,
                    source_text,
                ),
            )
    clause = _surface_parse(tokens, jolloin_renumber_pairs=jolloin_arg)
    return ProductionParseResult(clause=clause, parser_lane="old_parser_forced")


class ParserLane(StrEnum):
    """Owned parser lane for johtolause surface recognition."""

    SURFACE_PARSE = "surface_parse"
    GRAMMAR_SHADOW = "grammar_shadow"


def _surface_parse(tokens, jolloin_renumber_pairs=None):
    from lawvm.finland.johtolause import surface_parse

    return surface_parse.parse(tokens, jolloin_renumber_pairs=jolloin_renumber_pairs)


def _grammar_parse(tokens, jolloin_renumber_pairs=None):
    from lawvm.finland.johtolause.grammar import parser as grammar_parser

    return grammar_parser.parse(tokens, jolloin_renumber_pairs=jolloin_renumber_pairs)


@dataclass(frozen=True, slots=True)
class ParserFacade:
    """Select surface_parse authority vs grammar shadow recognizer."""

    lane: ParserLane = ParserLane.SURFACE_PARSE

    def parse_text(self, text: str) -> SurfaceClause:
        """Parse one johtolause clause on the selected lane."""
        parser = _grammar_parse if self.lane is ParserLane.GRAMMAR_SHADOW else _surface_parse
        return parse_text_with(text, parser)

    @staticmethod
    def shadow_diff(text: str) -> ParserDeltaReport:
        """Diff grammar shadow against surface_parse authority."""
        return compare_surface_parsers(text, _surface_parse, _grammar_parse)


def run_curated_shadow_gate() -> dict[str, int]:
    """Classify curated cases: 0-delta, OutOfScope decline, or genuine delta.

    Witness-span-only disagreements (replay-neutral per
    ``compare_surface_models_structural``) land in ``witness_span_normalized``,
    not ``delta`` — matching the corpus census class G_witness_span_only.
    """
    from lawvm.finland.johtolause.curated_cases import CURATED_CASES
    from lawvm.finland.johtolause.grammar import parser as grammar_parser

    buckets = {
        "zero_delta": 0,
        "declined": 0,
        "witness_span_normalized": 0,
        "delta": 0,
        "skipped": 0,
    }
    for case in CURATED_CASES:
        if case.get("xfail"):
            buckets["skipped"] += 1
            continue
        text = str(case.get("text") or "")
        if not text:
            buckets["skipped"] += 1
            continue
        try:
            parse_text_with(text, _grammar_parse)
        except grammar_parser.OutOfScope:
            buckets["declined"] += 1
            continue
        # lawvm-failloud: shadow-gate parser crashes are retained as the typed
        # ``delta`` bucket; this observation lane has no replay authority.
        except Exception:  # lawvm-failloud: typed shadow delta bucket
            buckets["delta"] += 1
            continue
        report = ParserFacade.shadow_diff(text)
        if report.equal:
            buckets["zero_delta"] += 1
            continue
        old_model = parse_text_with(text, _surface_parse)
        new_model = parse_text_with(text, _grammar_parse)
        if compare_surface_models_structural(old_model, new_model).equal:
            buckets["witness_span_normalized"] += 1
        else:
            buckets["delta"] += 1
    return buckets


shadow_diff = ParserFacade.shadow_diff

__all__ = [
    "ParserFacade",
    "ParserLane",
    "ProductionParseResult",
    "GrammarDeclineEvidence",
    "grammar_primary_enabled",
    "parse_tokens_production",
    "run_curated_shadow_gate",
    "shadow_diff",
]
