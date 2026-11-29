"""Tests for the production johtolause parse entry: the grammar, and a typed decline."""

import subprocess
import sys

from lawvm.finland.parser_facade import (
    GrammarDeclineEvidence,
    parse_tokens_production,
)
from lawvm.finland.johtolause.lexer import tokenize
from lawvm.finland.johtolause.scan import apply_annotations_with_jolloin_pairs

_DECLINED = "lisätään sanottuun pykälään uusi 3 momentti seuraavasti:"


def _tokens(text: str):
    tokens, jolloin = apply_annotations_with_jolloin_pairs(tokenize(text))
    return tokens, jolloin or None


def test_grammar_owned_clause_has_no_decline() -> None:
    tokens, jolloin = _tokens("Muutetaan 5 §.")
    result = parse_tokens_production(tokens, jolloin_renumber_pairs=jolloin)
    assert result.parser_lane == "grammar_owned"
    assert result.decline is None
    assert result.clause.consumed_count > 0


def test_decline_yields_empty_clause_and_source_witness() -> None:
    tokens, jolloin = _tokens(_DECLINED)

    result = parse_tokens_production(
        tokens,
        jolloin_renumber_pairs=jolloin,
        source_text=_DECLINED,
    )

    assert result.parser_lane == "grammar_declined"
    assert result.clause.verb_groups == ()
    assert result.clause.consumed_count == 0
    evidence = result.decline
    assert isinstance(evidence, GrammarDeclineEvidence)
    assert evidence.reason
    assert evidence.source_snippet == _DECLINED
    assert evidence.source_snippet_truncated is False
    assert evidence.to_detail()["source_snippet"] == _DECLINED


def test_decline_source_witness_is_bounded() -> None:
    text = _DECLINED + " " + ("pitkä lähdejatke " * 80)
    tokens, jolloin = _tokens(text)

    result = parse_tokens_production(
        tokens,
        jolloin_renumber_pairs=jolloin,
        source_text=text,
    )

    evidence = result.decline
    assert evidence is not None
    assert len(evidence.source_snippet) == 400
    assert evidence.source_snippet_truncated is True


def test_production_parse_runs_with_no_second_surface_parser_module() -> None:
    """The default entry reaches only the grammar: the retired surface parser
    module cannot be imported, and parse_clause still owns and declines clauses."""
    probe = """
import importlib.util, sys
assert importlib.util.find_spec("lawvm.finland.johtolause.surface_parse") is None
from lawvm.finland.johtolause.api import parse_clause
owned = parse_clause("Muutetaan 5 §.")
assert owned.parser_lane == "grammar_owned" and owned.parsed_ops
declined = parse_clause(%r)
assert declined.parser_lane == "grammar_declined" and not declined.parsed_ops
assert [row["kind"] for row in declined.residuals] == ["grammar_decline"]
assert "lawvm.finland.johtolause.surface_parse" not in sys.modules
""" % (_DECLINED,)
    completed = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
