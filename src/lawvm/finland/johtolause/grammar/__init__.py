"""grammar — the Finnish johtolause surface parser.

    tokens / scan annotations
      -> Layer 1: local syntactic recognizers (context-free, spans only)
      -> Layer 2: discourse transducer (explicit DiscourseState, named transitions)
      -> compatibility emitter (the frozen Surface* nodes + witness rules)

This is the only surface parser on the production path
(``lawvm.finland.parser_facade.parse_tokens_production``). A clause outside its
families raises ``GrammarDecline``; production records that as a typed
``grammar_decline`` residual.

See `notes/FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md` for the exact output contract.
"""


class GrammarDecline(Exception):
    """A source shape that cannot produce an operative clause."""

    def __init__(self, reason: str, *, token_index: int | None) -> None:
        super().__init__(reason)
        self.token_index = token_index


class OutOfScope(GrammarDecline):
    """A recognizer mismatch that the parser may try through another family."""
