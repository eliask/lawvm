"""Language-neutral lexical substrate for Finlex source coordinates.

Finlex amendment expressions in every language lane reuse a small surface
vocabulary for source coordinates: numeric labels, ``§``, chapter words,
range punctuation, citation slashes, and ordinary connector punctuation.  This
module owns only that lexical split.  It does not recognize an operation,
resolve a target, or grant replay authority; a language/frontend recognizer
must consume the tokens and emit a typed residual when its grammar cannot
prove a coordinate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, cast
import re

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.finland.helpers import FINLEX_SECTION_RANGE_DASHES


FinlexSourceTokenKind = Literal[
    "number",
    "section",
    "word",
    "slash",
    "range",
    "punct",
]

_FINLEX_RANGE_CLASS = re.escape("".join(FINLEX_SECTION_RANGE_DASHES))

# This is a lexer-shaped classifier, not a legal-language recognizer.  It is
# deliberately broad over Unicode words so Finnish, Swedish, and other Finlex
# language lanes share the same source-coordinate substrate.
_FINLEX_SOURCE_TOKEN_RE = compile_classifier_regex(
    rf"(?P<number>\d+[a-z]?)|(?P<section>§)|"
    rf"(?P<range>[{_FINLEX_RANGE_CLASS}])|"
    r"(?P<word>[^\W\d_]+)|(?P<slash>/)|(?P<punct>[.,:;()])",
    flags=re.IGNORECASE | re.UNICODE,
    classifier_id="finlex.source_coordinate_lexer.tokenizer",
)


@dataclass(frozen=True, slots=True)
class FinlexSourceToken:
    """One lexical source-coordinate token with a span into the input."""

    kind: FinlexSourceTokenKind
    text: str
    start: int
    end: int

    def __post_init__(self) -> None:
        if self.start < 0 or self.end < self.start:
            raise ValueError("FinlexSourceToken has an invalid source span")
        if self.end - self.start != len(self.text):
            raise ValueError("FinlexSourceToken span must match token text")


def lex_finlex_source_coordinates(text: str) -> tuple[FinlexSourceToken, ...]:
    """Lex recognized Finlex source-coordinate punctuation and labels.

    Whitespace and characters outside the closed coordinate vocabulary are not
    emitted.  Callers that need total source coverage must retain the original
    text and record their own residual; this lexer is intentionally only the
    shared lexical waist for coordinate recognizers.
    """

    if type(text) is not str:
        raise TypeError("Finlex source-coordinate text must be str")
    return tuple(
        FinlexSourceToken(
            kind=cast(FinlexSourceTokenKind, match.lastgroup or "punct"),
            text=match.group(0),
            start=match.start(),
            end=match.end(),
        )
        for match in _FINLEX_SOURCE_TOKEN_RE.finditer(text)
    )


__all__ = [
    "FinlexSourceToken",
    "FinlexSourceTokenKind",
    "lex_finlex_source_coordinates",
]
