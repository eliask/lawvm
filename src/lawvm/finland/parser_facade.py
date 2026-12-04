"""Production entry for Finland johtolause surface parsing.

The grammar parser is the only surface parser. A clause it does not recognize is
declined: the result carries an empty surface clause and a bounded source
witness of the decline, and the caller accounts the clause as a residual. No
other parser is tried.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from collections.abc import Callable, Sequence

from lawvm.finland.johtolause.grammar.insertions import (
    APPENDIX_ITEM_INSERTION_REFUSAL_RULE,
    AppendixItemInsertion,
    AppendixItemInsertionDecline,
)
from lawvm.finland.johtolause.jolloin_pair import JolloinRenumberPair
from lawvm.finland.johtolause.surface_model import SurfaceClause, SurfaceVerbGroup
from lawvm.finland.johtolause.lexicon import Token
from lawvm.substrate.canonical_json import JsonValue

if TYPE_CHECKING:
    from lawvm.finland.johtolause.grammar import GrammarDecline
    from lawvm.finland.johtolause.source_expression_denominator import (
        SourceExpressionParseObserver,
    )

ParserLaneId = Literal["grammar_owned", "grammar_declined"]
GRAMMAR_OWNED_LANE: ParserLaneId = "grammar_owned"
GRAMMAR_DECLINED_LANE: ParserLaneId = "grammar_declined"

_MAX_DECLINE_SNIPPET_CHARS = 400

@dataclass(frozen=True, slots=True)
class GrammarDeclineEvidence:
    """Bounded source witness for one grammar-parser decline.

    This is evidence only; it never authorizes an operation. The source snippet
    is an exact bounded slice of the normalized parser input; offsets, when
    available, refer to that same input.
    Both ranges use half-open character offsets in ``parser_text``.
    An annotation range covers the source hidden behind a synthetic token.
    """

    reason: str
    parser_text: str | None
    token_index: int | None = None
    token_category: str | None = None
    token_text: str | None = None
    source_span: tuple[int, int] | None = None
    annotation_source_span: tuple[int, int] | None = None
    # These groups describe what was recognized. A later unknown term can
    # change their meaning (for example by introducing an exception).
    provisional_groups: tuple[SurfaceVerbGroup, ...] = ()
    appendix_item_insertions: tuple[AppendixItemInsertion, ...] = ()

    def __post_init__(self) -> None:
        if not self.reason:
            raise ValueError("grammar decline evidence requires a reason")
        if self.source_span is not None and self.annotation_source_span is not None:
            raise ValueError("a decline witness has either a literal token or an annotation")
        span = self.source_span or self.annotation_source_span
        if span is not None:
            start, end = span
            if start < 0 or end <= start or (self.parser_text is not None and end > len(self.parser_text)):
                raise ValueError("grammar decline source span must be within the parser text")
        if self.token_index is not None and self.token_index < 0:
            raise ValueError("grammar decline token index must be non-negative")

    @property
    def source_snippet(self) -> str:
        text = self.parser_text or ""
        if len(text) <= _MAX_DECLINE_SNIPPET_CHARS:
            return text
        span = self.source_span or self.annotation_source_span
        focus = span[0] if span else 0
        left = max(0, min(focus - 160, len(text) - _MAX_DECLINE_SNIPPET_CHARS))
        return text[left:left + _MAX_DECLINE_SNIPPET_CHARS]

    @property
    def source_snippet_truncated(self) -> bool:
        return self.parser_text is not None and len(self.parser_text) > _MAX_DECLINE_SNIPPET_CHARS

    @property
    def rule_id(self) -> str:
        if self.appendix_item_insertions:
            return APPENDIX_ITEM_INSERTION_REFUSAL_RULE
        return "fi.johtolause.grammar_decline.v1"

    def to_detail(self) -> dict[str, JsonValue]:
        """Project the carrier into a JSON/report detail row."""
        detail: dict[str, JsonValue] = {
            "reason": self.reason,
            "parser_text": self.parser_text,
            "source_snippet": self.source_snippet,
            "source_snippet_truncated": self.source_snippet_truncated,
            "token_index": self.token_index,
            "token_category": self.token_category,
            "token_text": self.token_text,
            "source_span": self.source_span,
            "annotation_source_span": self.annotation_source_span,
        }
        if self.appendix_item_insertions:
            detail["appendix_item_insertions"] = tuple(
                {"appendix_label": arm.appendix_label, "item_labels": arm.item_labels}
                for arm in self.appendix_item_insertions
            )
        return detail


def _grammar_decline_evidence(
    decline: "GrammarDecline",
    tokens: Sequence[Token],
    source_text: str | None,
    annotation_source_span_at: Callable[[int], tuple[int, int] | None] | None,
    provisional_groups: tuple[SurfaceVerbGroup, ...],
) -> GrammarDeclineEvidence:
    """Keep the normalized clause and the source coordinates of the decline."""
    reason = str(decline) or "OutOfScope"
    token_index = decline.token_index
    token_category: str | None = None
    token_text: str | None = None
    source_span: tuple[int, int] | None = None
    annotation_source_span: tuple[int, int] | None = None
    if token_index is not None and 0 <= token_index < len(tokens):
        token = tokens[token_index]
        token_category = token.cat
        token_text = token.text
        if token.char_start >= 0 and token.char_end > token.char_start:
            source_span = (token.char_start, token.char_end)
        elif annotation_source_span_at is not None:
            annotation_source_span = annotation_source_span_at(token_index)

    return GrammarDeclineEvidence(
        reason=reason,
        parser_text=source_text,
        token_index=token_index,
        token_category=token_category,
        token_text=token_text,
        source_span=source_span,
        annotation_source_span=annotation_source_span,
        provisional_groups=provisional_groups,
        appendix_item_insertions=decline.arms if isinstance(decline, AppendixItemInsertionDecline) else (),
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
    annotation_source_span_at: Callable[[int], tuple[int, int] | None] | None = None,
    source_expression_recorder: "SourceExpressionParseObserver | None" = None,
    retain_provisional_groups: bool = False,
    raw_tokens: list[Token] | None = None,
    parser_to_raw: tuple[tuple[int, int], ...] | None = None,
) -> ProductionParseResult:
    """Parse ``tokens`` with the grammar; a decline yields an empty clause.

    ``source_text`` is the normalized text corresponding to ``tokens``. The
    production API supplies it so every decline has a bounded source witness;
    direct token-only callers still receive the typed reason and token metadata
    when available. The annotation lookup supplies a diagnostic range for
    synthetic tokens without changing their literal token coordinates.
    """
    from lawvm.finland.johtolause.grammar import GrammarDecline
    from lawvm.finland.johtolause.grammar.parser import parse as grammar_parse

    observed: list[SurfaceVerbGroup] | None = [] if retain_provisional_groups else None
    try:
        clause = grammar_parse(
            tokens,
            jolloin_renumber_pairs=jolloin_renumber_pairs or None,
            source_expression_recorder=source_expression_recorder,
            observe_groups=observed.extend if observed is not None else None,
            source_text=source_text,
            annotation_source_span_at=annotation_source_span_at,
            raw_tokens=raw_tokens,
            parser_to_raw=parser_to_raw,
        )
    except GrammarDecline as decline:
        evidence = _grammar_decline_evidence(
            decline, tokens, source_text, annotation_source_span_at, tuple(observed or ()),
        )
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
