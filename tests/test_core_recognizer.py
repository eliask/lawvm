"""Mechanics of the shared recognizer kernel (``lawvm.core.recognizer``).

No language and no legal semantics: the token tape here is plain strings, which
also shows the kernel is generic in the token type. Recoverable failure rewinds,
committed failure does not, spans are exact, diagnostics survive backtracking.
"""

import pytest

from lawvm.core.recognizer import (
    Cursor,
    Parser,
    Span,
    choice,
    commit,
    many,
    map_,
    optional,
    seq,
    token,
)


def tok(kind: str) -> Parser[str, str]:
    return token(lambda t: t == kind, kind)


def cur(*kinds: str) -> Cursor[str]:
    return Cursor(tokens=kinds)


# --- Span ---
def test_span_join_and_empty() -> None:
    assert Span(2, 5).join(Span(7, 9)) == Span(2, 9)
    assert Span(3, 3).is_empty
    assert Span(3, 3).join(Span(7, 9)) == Span(7, 9)
    with pytest.raises(ValueError):
        Span(5, 2)


# --- token ---
def test_token_success_advances_one() -> None:
    r = tok("NUM")(cur("NUM", "SEC"))
    assert r.ok and r.next is not None and r.next.pos == 1
    assert r.value == "NUM"


def test_token_recoverable_failure_does_not_advance() -> None:
    r = tok("NUM")(cur("SEC"))
    assert not r.ok and not r.committed
    assert r.expectation is not None and r.expectation.pos == 0
    assert r.expectation.expected == "NUM"


def test_token_at_end_fails() -> None:
    r = tok("NUM")(cur())
    assert not r.ok and r.expectation is not None and r.expectation.pos == 0


# --- seq ---
def test_seq_collects_in_order() -> None:
    r = seq(tok("NUM"), tok("SEC"))(cur("NUM", "SEC"))
    assert r.ok and r.value == ["NUM", "SEC"]
    assert r.next is not None and r.next.pos == 2


def test_seq_failure_is_recoverable_before_commit() -> None:
    r = seq(tok("NUM"), tok("SEC"))(cur("NUM", "COMMA"))
    assert not r.ok and not r.committed


# --- choice + commit: the no-silent-drop contract ---
def test_choice_first_match_wins() -> None:
    r = choice(tok("NUM"), tok("SEC"))(cur("SEC"))
    assert r.ok and r.value == "SEC"


def test_choice_recoverable_failure_tries_next() -> None:
    a: Parser[str, object] = seq(tok("NUM"), tok("CH"))
    b: Parser[str, object] = tok("SEC")
    r = choice(a, b)(cur("SEC"))
    assert r.ok and r.value == "SEC"


def test_committed_failure_is_not_recovered_by_choice() -> None:
    # Branch A commits after NUM, then requires CH. Input is NUM COMMA, so A
    # fails AFTER commit -> choice must NOT fall through to branch B.
    branch_a = seq(tok("NUM"), commit(tok("CH")))
    branch_b = seq(tok("NUM"), tok("COMMA"))
    r = choice(branch_a, branch_b)(cur("NUM", "COMMA"))
    assert not r.ok and r.committed


# --- optional ---
def test_optional_present_and_absent() -> None:
    present = optional(tok("NUM"))(cur("NUM"))
    assert present.ok and present.value == "NUM"
    assert present.next is not None and present.next.pos == 1
    absent = optional(tok("NUM"))(cur("SEC"))
    assert absent.ok and absent.value is None
    assert absent.next is not None and absent.next.pos == 0


def test_optional_propagates_committed_failure() -> None:
    inner = seq(tok("NUM"), commit(tok("CH")))
    r = optional(inner)(cur("NUM", "COMMA"))
    assert not r.ok and r.committed


# --- many ---
def test_many_collects_until_failure() -> None:
    r = many(tok("NUM"))(cur("NUM", "NUM", "NUM", "SEC"))
    assert r.ok and r.value is not None and len(r.value) == 3
    assert r.next is not None and r.next.pos == 3


def test_many_min_count_enforced() -> None:
    r = many(tok("NUM"), min_count=2)(cur("NUM", "SEC"))
    assert not r.ok


def test_many_preserves_commit_for_later_failure_and_minimum() -> None:
    unit = seq(tok("NUM"), commit(tok("CH")))
    rival = seq(tok("NUM"), tok("CH"), tok("COMMA"))
    result = choice(seq(many(unit), tok("SEC")), rival)(cur("NUM", "CH", "COMMA"))
    assert not result.ok and result.committed
    minimum = many(unit, min_count=2)(cur("NUM", "CH", "COMMA"))
    assert not minimum.ok and minimum.committed


def test_many_committed_item_can_end_at_ordinary_terminator() -> None:
    unit = seq(tok("NUM"), commit(tok("CH")))
    result = seq(many(unit), tok("SEC"))(cur("NUM", "CH", "SEC"))
    assert result.ok and result.committed
    uncommitted = choice(
        seq(many(tok("NUM")), tok("SEC")),
        seq(tok("NUM"), tok("CH")),
    )(cur("NUM", "CH"))
    assert uncommitted.ok


def test_many_fails_committed_on_a_nonconsuming_parser() -> None:
    nonconsuming = optional(tok("NUM"))
    r = many(nonconsuming)(cur("SEC"))
    assert not r.ok and r.committed
    assert r.expectation is not None and r.expectation.pos == 0
    assert "consumed no input" in r.expectation.expected


# --- furthest diagnostic survives backtracking ---
def test_furthest_expectation_survives_recovered_branch() -> None:
    # Branch A reaches pos 2 before failing recoverably; branch B fails at pos 0.
    branch_a: Parser[str, object] = seq(tok("NUM"), tok("SEC"), tok("CH"))
    branch_b: Parser[str, object] = tok("PART")
    r = choice(branch_a, branch_b)(cur("NUM", "SEC", "COMMA"))
    assert not r.ok
    assert r.furthest is not None and r.furthest.pos == 2


# --- map ---
def test_map_transforms_value() -> None:
    r = map_(tok("NUM"), str.lower)(cur("NUM"))
    assert r.ok and r.value == "num"

