"""Production entry for Finland johtolause surface parsing.

The grammar parser is the only surface parser. A clause it does not recognize is
declined: the result carries an empty surface clause and a bounded source
witness of the decline, and the caller accounts the clause as a residual. No
other parser is tried.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from collections.abc import Sequence

from lawvm.finland.johtolause.jolloin_pair import JolloinRenumberPair
from lawvm.finland.johtolause.surface_model import SurfaceClause
from lawvm.finland.johtolause.lexicon import Token
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.substrate.canonical_json import JsonValue

if TYPE_CHECKING:
    from lawvm.finland.johtolause.source_expression_denominator import (
        SourceExpressionParseObserver,
    )

ParserLaneId = Literal["grammar_owned", "grammar_declined"]
GRAMMAR_OWNED_LANE: ParserLaneId = "grammar_owned"
GRAMMAR_DECLINED_LANE: ParserLaneId = "grammar_declined"

_UNCONSUMED_TAIL_RE = compile_classifier_regex(
    r"^unconsumed tail at token (?P<index>[0-9]+) \((?P<category>[^)]{1,80})\)$",
    classifier_id="fi.parser_facade.unconsumed_tail",
)
_MAX_DECLINE_SNIPPET_CHARS = 400

@dataclass(frozen=True, slots=True)
class GrammarDeclineEvidence:
    """Bounded source witness for one grammar-parser decline.

    This is evidence only; it never authorizes an operation. The source snippet
    is an exact bounded slice of the normalized parser input; offsets, when
    available, refer to that same input.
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
    """Token-level parse outcome for the production johtolause path.

    ``decline`` is set exactly when the grammar declined the clause; ``clause``
    is then empty (no verb groups, nothing consumed).
    """

    clause: SurfaceClause
    decline: GrammarDeclineEvidence | None = None

    @property
    def parser_lane(self) -> ParserLaneId:
        return GRAMMAR_OWNED_LANE if self.decline is None else GRAMMAR_DECLINED_LANE


def parse_tokens_production(
    tokens: list[Token],
    *,
    jolloin_renumber_pairs: dict[int, list[JolloinRenumberPair]] | None = None,
    source_text: str | None = None,
    source_expression_recorder: "SourceExpressionParseObserver | None" = None,
) -> ProductionParseResult:
    """Parse ``tokens`` with the grammar; a decline yields an empty clause.

    ``source_text`` is the normalized text corresponding to ``tokens``. The
    production API supplies it so every decline has a bounded source witness;
    direct token-only callers still receive the typed reason and token metadata
    when available.
    """
    from lawvm.finland.johtolause.grammar.parser import (
        OutOfScope as GrammarOutOfScope,
        parse as grammar_parse,
    )

    try:
        clause = grammar_parse(
            tokens,
            jolloin_renumber_pairs=jolloin_renumber_pairs or None,
            source_expression_recorder=source_expression_recorder,
        )
    except GrammarOutOfScope as decline:
        evidence = _grammar_decline_evidence(decline, tokens, source_text)
        if source_expression_recorder is not None:
            source_expression_recorder.record_parser_decline(evidence.reason)
        return ProductionParseResult(
            clause=SurfaceClause(
                verb_groups=(),
                meta_clauses=(),
                text_amend_clauses=(),
                target_version_bindings=(),
                source_text=" ".join(t.text for t in tokens if t.text),
                consumed_count=0,
            ),
            decline=evidence,
        )
    return ProductionParseResult(clause=clause)


__all__ = [
    "GRAMMAR_DECLINED_LANE",
    "GRAMMAR_OWNED_LANE",
    "GrammarDeclineEvidence",
    "ParserLaneId",
    "ProductionParseResult",
    "parse_tokens_production",
]
