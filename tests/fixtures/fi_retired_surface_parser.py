"""What the retired Finnish surface parser produced for the grammar regression texts.

The johtolause grammar replaced a hand-written surface parser after matching its
output on these texts. That parser is gone. Its canonical output for each text
was recorded before it was deleted and is kept in
``tests/data/fi_retired_surface_parser_golden.json``, so a grammar change that
moves one of these clauses still fails a test. The values come from the retired
parser, not from the grammar.

``kind`` names what was recorded for a text: ``clause`` is the whole canonical
``SurfaceClause``; the other kinds are the node or helper result a recognizer
test compared against.
"""

import json
from collections.abc import Callable
from functools import cache
from pathlib import Path

from lawvm.contracts import WireValue
from lawvm.finland.johtolause.grammar import parser as grammar_parser
from lawvm.finland.johtolause.grammar.diff import (
    canonicalize_surface_model,
    compare_canonical,
    parse_text_with,
)
from lawvm.finland.johtolause.surface_model import SurfaceClause

GOLDEN_PATH = (
    Path(__file__).resolve().parents[1] / "data" / "fi_retired_surface_parser_golden.json"
)


@cache
def _recorded() -> dict[str, dict[str, WireValue]]:
    payload = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    recorded = payload["recorded"]
    if not isinstance(recorded, dict):
        raise TypeError("retired surface parser golden must map kinds to texts")
    return recorded


def retired_value(kind: str, text: str) -> WireValue:
    """The recorded retired-parser value of ``kind`` for ``text``."""
    by_text = _recorded().get(kind)
    if by_text is None or text not in by_text:
        raise AssertionError(f"no recorded retired surface parser {kind!r} for {text!r}")
    return by_text[text]


def assert_matches_retired_clause(
    text: str,
    parser: Callable[..., SurfaceClause] = grammar_parser.parse,
) -> None:
    """The grammar's canonical clause for ``text`` equals the retired parser's."""
    expected = retired_value("clause", text)
    if not isinstance(expected, dict):
        raise TypeError("recorded retired clause must be a mapping")
    report = compare_canonical(
        expected,
        canonicalize_surface_model(parse_text_with(text, parser)),
    )
    assert report.equal, (
        f"delta against the retired surface parser on {text!r}:\n{report.summary()}"
    )
