"""Mechanics of the shared recognizer kernel (``lawvm.core.recognizer``).

No language and no legal semantics: the token tape here is plain strings, which
also shows the kernel is generic in the token type. Recoverable failure rewinds,
committed failure does not, spans are exact, diagnostics survive backtracking.
"""

import pytest

from dataclasses import dataclass

from lawvm.core.parse_witness import ParseWitness
from lawvm.core.recognizer import (
    Ambiguity,
    Cursor,
    Parser,
    Recognition,
    Scanner,
    Span,
    Witnessed,
    commit,
    exclusive,
    many,
    map_,
    optional,
    ordered,
    recognize,
    rule,
    seq,
    token,
)


def tok(kind: str) -> Parser[str, str]:
    return token(lambda t: t == kind, kind)


def cur(*kinds: str) -> Cursor[str]:
    return Cursor(tokens=kinds)


def test_scanner_repositions_without_moving_another_reader() -> None:
    start = cur("a", "b")
    scan = Scanner(start)
    other = Scanner(start)
    scan.advance(2)
    assert scan.peek() is None
    assert scan.peek(-1) == "b"
    scan.goto(1)
    assert scan.peek() == "b"
    assert (start.pos, other.pos, other.peek()) == (0, 0, "a")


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


# --- ordered + commit: the no-silent-drop contract ---
def test_ordered_first_match_wins() -> None:
    r = ordered("x.num_before_sec", tok("NUM"), tok("SEC"))(cur("SEC"))
    assert r.ok and r.unwrap().value == "SEC"


def test_ordered_recoverable_failure_tries_next() -> None:
    a: Parser[str, object] = seq(tok("NUM"), tok("CH"))
    b: Parser[str, object] = tok("SEC")
    r = ordered("x.a_before_b", a, b)(cur("SEC"))
    assert r.ok and r.unwrap().value == "SEC"


def test_committed_failure_is_not_recovered_by_ordered() -> None:
    # Branch A commits after NUM, then requires CH. Input is NUM COMMA, so A
    # fails AFTER commit -> ordered must NOT fall through to branch B.
    branch_a = seq(tok("NUM"), commit(tok("CH")))
    branch_b = seq(tok("NUM"), tok("COMMA"))
    r = ordered("x.a_before_b", branch_a, branch_b)(cur("NUM", "COMMA"))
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
    result = ordered("x.many_before_rival", seq(many(unit), tok("SEC")), rival)(cur("NUM", "CH", "COMMA"))
    assert not result.ok and result.committed
    minimum = many(unit, min_count=2)(cur("NUM", "CH", "COMMA"))
    assert not minimum.ok and minimum.committed


def test_many_committed_item_can_end_at_ordinary_terminator() -> None:
    unit = seq(tok("NUM"), commit(tok("CH")))
    result = seq(many(unit), tok("SEC"))(cur("NUM", "CH", "SEC"))
    assert result.ok and result.committed
    uncommitted = ordered(
        "x.many_before_pair",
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
    r = ordered("x.a_before_b", branch_a, branch_b)(cur("NUM", "SEC", "COMMA"))
    assert not r.ok
    assert r.furthest is not None and r.furthest.pos == 2


# --- map ---
def test_map_transforms_value() -> None:
    r = map_(tok("NUM"), str.lower)(cur("NUM"))
    assert r.ok and r.value == "num"


# --- rule: witness stamping ---
def test_rule_stamps_rule_id_and_consumed_span() -> None:
    r = rule("x.num_sec", seq(tok("NUM"), tok("SEC")))(Cursor(("COMMA", "NUM", "SEC"), 1))
    w = r.unwrap()
    assert w.value == ["NUM", "SEC"] and w.rule_id == "x.num_sec" and w.span == Span(1, 3)
    assert w.witness == ParseWitness(rule_id="x.num_sec", source_span=(1, 3))


def test_rule_failure_passes_through_with_commit() -> None:
    r = rule("x.r", seq(tok("NUM"), commit(tok("CH"))))(cur("NUM", "COMMA"))
    assert not r.ok and r.committed


def test_rule_on_empty_match_has_no_source_span() -> None:
    w = rule("x.opt", optional(tok("NUM")))(cur("SEC")).unwrap()
    assert w.span == Span(0, 0) and w.witness.source_span is None


# --- ordered: named precedence ---
def test_ordered_first_success_wins_and_carries_the_precedence_rule() -> None:
    long = rule("x.long", seq(tok("NUM"), tok("SEC")))
    short = rule("x.short", seq(tok("NUM")))
    w = ordered("x.long_before_short", long, short)(cur("NUM", "SEC")).unwrap()
    assert w.rule_id == "x.long_before_short"
    assert w.value.rule_id == "x.long" and w.span == Span(0, 2)


def test_ordered_order_is_the_decision() -> None:
    long = rule("x.long", seq(tok("NUM"), tok("SEC")))
    short = rule("x.short", seq(tok("NUM")))
    w = ordered("x.short_before_long", short, long)(cur("NUM", "SEC")).unwrap()
    assert w.value.rule_id == "x.short" and w.span == Span(0, 1)


def test_ordered_committed_failure_is_not_recovered() -> None:
    a = seq(tok("NUM"), commit(tok("CH")))
    b = seq(tok("NUM"), tok("COMMA"))
    r = ordered("x.a_before_b", a, b)(cur("NUM", "COMMA"))
    assert not r.ok and r.committed


def test_ordered_failure_reports_furthest_expectation() -> None:
    a = seq(tok("NUM"), tok("SEC"), tok("CH"))
    b = seq(tok("PART"))
    r = ordered("x.a_before_b", a, b)(cur("NUM", "SEC", "COMMA"))
    assert not r.ok and not r.committed
    assert r.furthest is not None and r.furthest.pos == 2 and r.furthest.expected == "CH"


def test_ordered_needs_an_id_and_two_alternatives() -> None:
    with pytest.raises(ValueError):
        ordered("", tok("NUM"), tok("SEC"))
    with pytest.raises(ValueError):
        ordered("x.only", tok("NUM"))


# --- exclusive: typed ambiguity ---
def test_exclusive_single_reading_is_returned_as_is() -> None:
    num = rule("x.num", tok("NUM"))
    sec = rule("x.sec", tok("SEC"))
    w = exclusive(num, sec)(cur("SEC")).unwrap()
    assert isinstance(w, Witnessed) and w.rule_id == "x.sec"


def test_exclusive_two_distinct_readings_are_an_ambiguity() -> None:
    long = rule("x.long", seq(tok("NUM"), tok("SEC")))
    short = rule("x.short", seq(tok("NUM")))
    r = exclusive(long, short)(cur("NUM", "SEC", "COMMA"))
    amb = r.unwrap()
    assert isinstance(amb, Ambiguity)
    assert amb.span == Span(0, 2)
    assert [w.rule_id for w in amb.readings] == ["x.long", "x.short"]
    assert r.advanced().pos == 2


def test_exclusive_does_not_depend_on_alternative_order() -> None:
    long = rule("x.long", seq(tok("NUM"), tok("SEC")))
    short = rule("x.short", seq(tok("NUM")))
    a = exclusive(long, short)(cur("NUM", "SEC")).unwrap()
    b = exclusive(short, long)(cur("NUM", "SEC")).unwrap()
    assert isinstance(a, Ambiguity) and isinstance(b, Ambiguity)
    assert a.span == b.span
    assert {w.rule_id for w in a.readings} == {w.rule_id for w in b.readings}


def test_exclusive_equal_readings_collapse() -> None:
    first = rule("x.first", tok("NUM"))
    second = rule("x.second", tok("NUM"))
    w = exclusive(first, second)(cur("NUM")).unwrap()
    assert isinstance(w, Witnessed) and w.value == "NUM"


def test_exclusive_committed_failure_is_not_hidden_by_another_reading() -> None:
    broken = rule("x.broken", seq(tok("NUM"), commit(tok("CH"))))
    fine = rule("x.fine", tok("NUM"))
    r = exclusive(fine, broken)(cur("NUM", "COMMA"))
    assert not r.ok and r.committed


def test_exclusive_no_reading_fails_recoverably() -> None:
    r = exclusive(rule("x.a", tok("NUM")), rule("x.b", tok("SEC")))(cur("CH"))
    assert not r.ok and not r.committed


# --- recognize: total accounting ---
@dataclass(frozen=True, slots=True)
class Tok:
    text: str
    char_start: int = -1
    char_end: int = -1


def _tape(text: str) -> list[Tok]:
    out: list[Tok] = []
    pos = 0
    for word in text.split(" "):
        out.append(Tok(word, pos, pos + len(word)))
        pos += len(word) + 1
    return out


def _is(kind: str) -> Parser[Tok, Tok]:
    return token(lambda t: t.text == kind, kind)


_CLAUSE = rule("x.clause", seq(_is("amend"), commit(_is("sec"))))


def _recognize[T](tokens: list[Tok], start: Parser[Tok, Witnessed[T] | Ambiguity[T]]) -> Recognition[T]:
    return recognize(
        tokens,
        start,
        skip=lambda t: t.text == ";",
        sync=lambda t: t.text == "amend",
        residual_kind="x.unparsed_clause",
    )


def test_recognize_partitions_accepted_skipped_and_residual() -> None:
    tokens = _tape("amend sec ; amend chapter 4 ; amend sec")
    rec = _recognize(tokens, _CLAUSE)
    assert [w.span for w in rec.accepted] == [Span(0, 2), Span(7, 9)]
    assert rec.skipped == (Span(2, 3),)
    assert len(rec.residual) == 1
    res = rec.residual[0]
    assert res.span == Span(3, 7)
    assert res.residual.kind == "x.unparsed_clause"
    assert res.residual.text == "amend chapter 4 ;"
    assert res.residual.reason == "expected sec at token 4"
    assert (res.residual.char_start, res.residual.char_end) == (12, 29)
    assert rec.ambiguous == ()


def test_recognize_resumes_at_sync_token_not_before() -> None:
    tokens = _tape("noise noise amend sec")
    rec = _recognize(tokens, _CLAUSE)
    assert [r.span for r in rec.residual] == [Span(0, 2)]
    assert [w.span for w in rec.accepted] == [Span(2, 4)]
    assert rec.residual[0].residual.reason == "expected amend at token 0"


def test_recognize_records_ambiguity() -> None:
    long = rule("x.long", seq(_is("amend"), _is("sec")))
    short = rule("x.short", seq(_is("amend")))
    rec = _recognize(_tape("amend sec"), exclusive(long, short))
    assert rec.accepted == () and len(rec.ambiguous) == 1
    assert rec.ambiguous[0].span == Span(0, 2)


def test_recognize_empty_match_is_a_residual_not_a_loop() -> None:
    empty = rule("x.empty", optional(_is("never")))
    rec = _recognize(_tape("amend sec"), empty)
    assert [r.span for r in rec.residual] == [Span(0, 2)]


def test_recognize_snippet_is_bounded() -> None:
    tokens = [Tok("w" * 50)] * 20
    rec = _recognize(tokens, _CLAUSE)
    (res,) = rec.residual
    assert len(res.residual.text) == 400
    assert res.residual.char_start is None and res.residual.char_end is None


def test_recognition_rejects_a_gap_or_overlap() -> None:
    w = Witnessed(value=["x"], rule_id="x.r", span=Span(0, 1))
    with pytest.raises(ValueError):
        Recognition(token_count=2, accepted=(w,), ambiguous=(), residual=(), skipped=())
    with pytest.raises(ValueError):
        Recognition(token_count=1, accepted=(w,), ambiguous=(), residual=(), skipped=(Span(0, 1),))
