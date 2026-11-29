"""Unit tests for the Finnish grammar substrate: token predicates + evidence ledger.

The kernel mechanics (commit, backtracking, spans, diagnostics) are tested in
``tests/test_core_recognizer.py``; this file covers the Finnish token parsers
built on it and the ledger that accounts every token.
"""

from lawvm.core.recognizer import Cursor, Span
from lawvm.finland.johtolause.grammar.evidence import Disposition, EvidenceLedger
from lawvm.finland.johtolause.lexicon import Token, cat, cat_case


def _tok(cat: str, text: str = "", case: str = "") -> Token:
    return Token(text=text or cat, lemma=text or cat, cat=cat, case=case, verb_code=None)


def _cur(*cats: str) -> Cursor[Token]:
    return Cursor(tokens=[_tok(c) for c in cats])


def test_cat_success_advances_one() -> None:
    r = cat("NUM")(_cur("NUM", "PYKALA"))
    assert r.ok and r.next is not None and r.next.pos == 1
    assert r.value is not None and r.value.cat == "NUM"


def test_cat_recoverable_failure_does_not_advance() -> None:
    r = cat("NUM")(_cur("PYKALA"))
    assert not r.ok and not r.committed
    assert r.expectation is not None and r.expectation.pos == 0
    assert r.expectation.expected == "cat:NUM"


def test_cat_case_requires_category_and_case() -> None:
    tokens = [_tok("PYKALA", case="GEN"), _tok("PYKALA", case="ILL")]
    assert cat_case("PYKALA", "GEN")(Cursor(tokens)).ok
    miss = cat_case("PYKALA", "GEN")(Cursor(tokens, 1))
    assert not miss.ok
    assert miss.expectation is not None and miss.expectation.expected == "cat:PYKALA/GEN"


# --- EvidenceLedger: token accounting ---
def test_ledger_accounts_and_reports_unaccounted() -> None:
    led = EvidenceLedger(n_tokens=4)
    led.account(Span(0, 2), Disposition.NODE, rule="fi.section_ref")
    led.account(Span(2, 3), Disposition.TRIVIA, rule="sep")
    # token 3 left unaccounted
    assert led.unaccounted() == [3]
    led.account(Span(3, 4), Disposition.IGNORED, rule="end_sentinel")
    assert led.unaccounted() == []


def test_ledger_witnesses_for_span_containment() -> None:
    led = EvidenceLedger(n_tokens=6)
    led.witness("fi.section_ref", Span(0, 2))
    led.witness("fi.insertion_section", Span(3, 5))
    assert led.witnesses_for(Span(0, 3)) == ["fi.section_ref"]
    assert set(led.witnesses_for(Span(0, 6))) == {"fi.section_ref", "fi.insertion_section"}
