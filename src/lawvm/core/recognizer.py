"""recognizer — the transactional parser kernel shared by every frontend grammar.

Legally dumb plumbing: an immutable cursor over a token tape, a transactional
``ParseResult`` that makes backtracking explicit, the standard combinators
(``seq``/``optional``/``many``/``commit``/``lazy``/``map_``), and the four
pieces that keep a grammar accountable:

* ``rule(rule_id, p)`` stamps a production's value with its rule id and span;
* ``ordered(rule_id, *alts)`` is the only first-match alternative: every
  precedence between readings is a named rule the consumer can see;
* ``exclusive(*alts)`` runs every alternative and returns a typed
  ``Ambiguity`` when more than one distinct reading succeeds (AGENTS §1.7);
* ``recognize(...)`` drives a start production over a whole tape and returns
  a partition of it: accepted, ambiguous, residual or declared-skip.

The kernel is generic in the token type. It knows nothing about any language,
section, verb, or witness. A frontend supplies its own token type and token
predicates (via ``token``) and writes its productions on top of this module. No
other module defines a cursor or combinators.

Contract:
  * ``ParseResult`` is either a success (value, next cursor, committed flag) or
    a failure (expectation, committed flag).
  * A RECOVERABLE failure rewinds — the caller may try an alternative.
  * A COMMITTED failure does NOT rewind — once a production has passed a
    ``commit`` point, failing propagates, so the caller gets a precise
    "expected X at position N" instead of a silent backtrack that drops input.
  * Diagnostics survive backtracking: a recoverable failure still carries the
    furthest-reach expectation so the caller can report the best error.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

from lawvm.core.parse_witness import ParseWitness
from lawvm.core.stage_result import Residual

# Cursors and results are immutable, so they are covariant: a parser of a
# narrower value is usable wherever a wider value is expected.
_Tok_co = TypeVar("_Tok_co", covariant=True)
_T_co = TypeVar("_T_co", covariant=True)


# ---------------------------------------------------------------------------
# Span — a half-open token-index range, the unit of provenance.
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True, match_args=False)
class Span:
    """A half-open [start, end) range of token indices in the tape."""

    start: int
    end: int

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError(f"Span end {self.end} < start {self.start}")

    @property
    def is_empty(self) -> bool:
        return self.end == self.start

    def join(self, other: Span) -> Span:
        """The smallest span covering both (ignoring empty spans)."""
        if self.is_empty:
            return other
        if other.is_empty:
            return self
        return Span(min(self.start, other.start), max(self.end, other.end))


# ---------------------------------------------------------------------------
# Expectation — a furthest-reach expectation, for precise error reporting.
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Expectation:
    """What a production expected, and where, when it failed."""

    pos: int
    expected: str


# ---------------------------------------------------------------------------
# Cursor — an immutable position over the token tape.
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True, match_args=False)
class Cursor(Generic[_Tok_co]):
    """An immutable read position over a token tape.

    All advancement returns a NEW cursor; nothing mutates, so backtracking is
    "drop the new cursor, keep the old one".
    """

    tokens: Sequence[_Tok_co]
    pos: int = 0

    @property
    def at_end(self) -> bool:
        return self.pos >= len(self.tokens)

    def peek(self, offset: int = 0) -> _Tok_co | None:
        i = self.pos + offset
        if 0 <= i < len(self.tokens):
            return self.tokens[i]
        return None

    def advance(self, n: int = 1) -> Cursor[_Tok_co]:
        return Cursor(self.tokens, min(self.pos + n, len(self.tokens)))


class Scanner[Tok]:
    """A mutable read position for a production over an immutable cursor."""

    __slots__ = ("cur",)

    def __init__(self, cur: Cursor[Tok]) -> None:
        self.cur = cur

    @property
    def pos(self) -> int:
        return self.cur.pos

    def peek(self, offset: int = 0) -> Tok | None:
        return self.cur.peek(offset)

    def advance(self, n: int = 1) -> None:
        self.cur = self.cur.advance(n)

    def goto(self, pos: int) -> None:
        self.cur = Cursor(self.cur.tokens, pos)


# ---------------------------------------------------------------------------
# ParseResult — the transactional success/failure value.
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParseResult(Generic[_Tok_co, _T_co]):
    """The outcome of running a parser at a cursor.

    A success carries the produced value (``found``, a one-item tuple so a
    nullable value stays distinguishable from failure) and the ``next``
    cursor. A failure carries neither, and ``expectation`` says what was
    wanted. ``committed`` means a ``commit`` point was passed; a committed
    FAILURE must not be recovered by an enclosing alternative — it propagates.
    ``furthest`` carries the deepest expectation seen (even across a recovered
    failure).
    """

    found: tuple[_T_co] | None = None
    next: Cursor[_Tok_co] | None = None
    committed: bool = False
    expectation: Expectation | None = None
    furthest: Expectation | None = None

    def __post_init__(self) -> None:
        if (self.found is None) != (self.next is None):
            raise ValueError("ParseResult success needs both a value and a next cursor")

    @property
    def ok(self) -> bool:
        return self.found is not None

    @property
    def value(self) -> _T_co | None:
        """The produced value of a success; ``None`` on failure."""
        return None if self.found is None else self.found[0]

    def with_furthest(self, other: Expectation | None) -> ParseResult[_Tok_co, _T_co]:
        return ParseResult(
            found=self.found, next=self.next, committed=self.committed,
            expectation=self.expectation, furthest=_deeper(self.furthest, other),
        )

    def unwrap(self) -> _T_co:
        """The value of a SUCCESS (which may itself be ``None`` for a nullable value)."""
        if self.found is None:
            raise AssertionError("unwrap() on a failed ParseResult")
        return self.found[0]

    def advanced(self) -> Cursor[_Tok_co]:
        """The next cursor of a SUCCESS."""
        if self.next is None:
            raise AssertionError("advanced() on a failed ParseResult")
        return self.next


def _success[Tok, T](
    value: T,
    next: Cursor[Tok],
    *,
    committed: bool = False,
    furthest: Expectation | None = None,
) -> ParseResult[Tok, T]:
    return ParseResult(found=(value,), next=next, committed=committed, furthest=furthest)


def _failure[Tok, T](
    pos: int,
    expected: str,
    *,
    committed: bool = False,
    furthest: Expectation | None = None,
) -> ParseResult[Tok, T]:
    exp = Expectation(pos=pos, expected=expected)
    return ParseResult(committed=committed, expectation=exp, furthest=_deeper(furthest, exp))


def _deeper(a: Expectation | None, b: Expectation | None) -> Expectation | None:
    """Keep the expectation that reached furthest into the tape."""
    if a is None:
        return b
    if b is None:
        return a
    return a if a.pos >= b.pos else b


def _fail_as[Tok, T, U](r: ParseResult[Tok, T], furthest: Expectation | None) -> ParseResult[Tok, U]:
    """Re-type a failure, keeping its commit flag and expectation."""
    return ParseResult(committed=r.committed, expectation=r.expectation, furthest=furthest)


# A Parser is a function from a cursor to a ParseResult.
type Parser[Tok, T] = Callable[[Cursor[Tok]], ParseResult[Tok, T]]


# ---------------------------------------------------------------------------
# Primitive combinators.
# ---------------------------------------------------------------------------
def token[Tok](predicate: Callable[[Tok], bool], expected: str) -> Parser[Tok, Tok]:
    """Consume one token satisfying ``predicate``; recoverable failure otherwise."""

    def run(c: Cursor[Tok]) -> ParseResult[Tok, Tok]:
        t = c.peek()
        if t is not None and predicate(t):
            return _success(t, c.advance())
        return _failure(c.pos, expected)

    return run


def map_[Tok, T, U](parser: Parser[Tok, T], fn: Callable[[T], U]) -> Parser[Tok, U]:
    """Transform a parser's value on success."""

    def run(c: Cursor[Tok]) -> ParseResult[Tok, U]:
        r = parser(c)
        if r.ok:
            return _success(fn(r.unwrap()), r.advanced(), committed=r.committed, furthest=r.furthest)
        return _fail_as(r, r.furthest)

    return run


def seq[Tok, T](*parsers: Parser[Tok, T]) -> Parser[Tok, list[T]]:
    """Run parsers in order, collecting values; fail (propagating commit) on any miss.

    Once any sub-parser succeeds with ``committed=True`` (it passed a ``commit``
    point), a later failure is returned as committed — an enclosing ``ordered``
    will not silently try another branch.
    """

    def run(c: Cursor[Tok]) -> ParseResult[Tok, list[T]]:
        values: list[T] = []
        cur = c
        committed = False
        furthest: Expectation | None = None
        for p in parsers:
            r = p(cur)
            furthest = _deeper(furthest, r.furthest)
            if not r.ok:
                return ParseResult(
                    committed=committed or r.committed,
                    expectation=r.expectation,
                    furthest=furthest,
                )
            values.append(r.unwrap())
            cur = r.advanced()
            committed = committed or r.committed
        return _success(values, cur, committed=committed, furthest=furthest)

    return run


def optional[Tok, T](parser: Parser[Tok, T]) -> Parser[Tok, T | None]:
    """Succeed with the value or with None; a committed failure still propagates."""

    def run(c: Cursor[Tok]) -> ParseResult[Tok, T | None]:
        r = parser(c)
        if r.ok:
            return _success(r.value, r.advanced(), committed=r.committed, furthest=r.furthest)
        if r.committed:
            return _fail_as(r, r.furthest)
        return _success(None, c, furthest=r.furthest)

    return run


def many[Tok, T](parser: Parser[Tok, T], *, min_count: int = 0) -> Parser[Tok, list[T]]:
    """Zero-or-more (or ``min_count``-or-more) repetitions.

    Stops at the first recoverable failure. A committed failure propagates. A
    parser that succeeds without advancing raises (a guard against infinite
    loops in the grammar).
    """

    def run(c: Cursor[Tok]) -> ParseResult[Tok, list[T]]:
        values: list[T] = []
        cur = c
        committed = False
        furthest: Expectation | None = None
        while True:
            r = parser(cur)
            furthest = _deeper(furthest, r.furthest)
            if not r.ok:
                if r.committed:
                    return _fail_as(r, furthest)
                break
            nxt = r.advanced()
            if nxt.pos == cur.pos:
                # A repeated parser that consumes nothing would loop forever: a
                # grammar defect, surfaced as a committed failure at this position.
                return _failure(cur.pos, "many(): repeated parser consumed no input", committed=True, furthest=furthest)
            values.append(r.unwrap())
            cur = nxt
            committed = committed or r.committed
        if len(values) < min_count:
            return _failure(
                c.pos,
                f"at least {min_count} repetitions",
                committed=committed,
                furthest=furthest,
            )
        return _success(values, cur, committed=committed, furthest=furthest)

    return run


def commit[Tok, T](parser: Parser[Tok, T]) -> Parser[Tok, T]:
    """Mark everything from here as committed: a later failure won't be recovered.

    Use after the disambiguating prefix of a production, so a downstream
    failure produces a precise error rather than a silent fall-through.
    """

    def run(c: Cursor[Tok]) -> ParseResult[Tok, T]:
        result = parser(c)
        return ParseResult(
            found=result.found, next=result.next, committed=True,
            expectation=result.expectation, furthest=result.furthest,
        )

    return run


def lazy[Tok, T](thunk: Callable[[], Parser[Tok, T]]) -> Parser[Tok, T]:
    """Defer parser construction (for recursive grammars)."""

    def run(c: Cursor[Tok]) -> ParseResult[Tok, T]:
        return thunk()(c)

    return run



# ---------------------------------------------------------------------------
# Witnessed rules, named precedence, and typed ambiguity.
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Witnessed(Generic[_T_co]):
    """A parsed value stamped with the rule that produced it and the tokens it consumed."""

    value: _T_co
    rule_id: str
    span: Span

    def __post_init__(self) -> None:
        if not self.rule_id:
            raise ValueError("Witnessed.rule_id must be non-empty")

    @property
    def witness(self) -> ParseWitness:
        """The provenance record downstream carriers keep (no span when nothing was consumed)."""
        source_span = None if self.span.is_empty else (self.span.start, self.span.end)
        return ParseWitness(rule_id=self.rule_id, source_span=source_span)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Ambiguity(Generic[_T_co]):
    """Two or more distinct readings of one token span, none preferred by a named rule.

    ``span`` covers every reading. A consumer does not pick a reading; it keeps
    the ambiguity as a typed outcome (AGENTS §1.7).
    """

    span: Span
    readings: tuple[Witnessed[_T_co], ...]

    def __post_init__(self) -> None:
        if len(self.readings) < 2:
            raise ValueError("Ambiguity needs at least two readings")


def _stamp[Tok, T](
    rule_id: str, start: Cursor[Tok], r: ParseResult[Tok, T], furthest: Expectation | None
) -> ParseResult[Tok, Witnessed[T]]:
    nxt = r.advanced()
    return _success(
        Witnessed(value=r.unwrap(), rule_id=rule_id, span=Span(start.pos, nxt.pos)),
        nxt,
        committed=r.committed,
        furthest=furthest,
    )


def rule[Tok, T](rule_id: str, parser: Parser[Tok, T]) -> Parser[Tok, Witnessed[T]]:
    """Stamp a production's value with ``rule_id`` and the token span it consumed."""
    if not rule_id:
        raise ValueError("rule() needs a non-empty rule_id")

    def run(c: Cursor[Tok]) -> ParseResult[Tok, Witnessed[T]]:
        r = parser(c)
        if not r.ok:
            return _fail_as(r, r.furthest)
        return _stamp(rule_id, c, r, r.furthest)

    return run


def ordered[Tok, T](rule_id: str, *parsers: Parser[Tok, T]) -> Parser[Tok, Witnessed[T]]:
    """Named precedence: the first successful alternative wins, stamped with ``rule_id``.

    The order of ``parsers`` is a decision about the source language, so it is
    a rule whose id the consumer sees on every value it produces. A COMMITTED
    failure stops the search: once a branch has committed, a later branch is
    not tried.
    """
    if not rule_id:
        raise ValueError("ordered() needs a non-empty rule_id")
    if len(parsers) < 2:
        raise ValueError("ordered() needs at least two alternatives")

    def run(c: Cursor[Tok]) -> ParseResult[Tok, Witnessed[T]]:
        furthest: Expectation | None = None
        for p in parsers:
            r = p(c)
            furthest = _deeper(furthest, r.furthest)
            if r.ok:
                return _stamp(rule_id, c, r, furthest)
            if r.committed:
                return _fail_as(r, furthest)
        return ParseResult(expectation=furthest, furthest=furthest)

    return run


def exclusive[Tok, T](
    *parsers: Parser[Tok, Witnessed[T]],
) -> Parser[Tok, Witnessed[T] | Ambiguity[T]]:
    """Run every alternative: one distinct reading succeeds, or the result is an ``Ambiguity``.

    The order of ``parsers`` carries no meaning. Readings are distinct when their
    values or their spans differ; equal readings from different rules collapse
    to the first. Two or more distinct readings yield an ``Ambiguity`` covering
    all of them, and the cursor moves past the longest. A COMMITTED failure of
    any alternative is returned as that failure: a reading that committed and
    then broke is not hidden behind another reading.
    """
    if len(parsers) < 2:
        raise ValueError("exclusive() needs at least two alternatives")

    def run(c: Cursor[Tok]) -> ParseResult[Tok, Witnessed[T] | Ambiguity[T]]:
        furthest: Expectation | None = None
        successes: list[ParseResult[Tok, Witnessed[T]]] = []
        for p in parsers:
            r = p(c)
            furthest = _deeper(furthest, r.furthest)
            if r.committed and not r.ok:
                return _fail_as(r, furthest)
            if r.ok and not any(_same_reading(r.unwrap(), s.unwrap()) for s in successes):
                successes.append(r)
        if not successes:
            return ParseResult(expectation=furthest, furthest=furthest)
        if len(successes) == 1:
            return successes[0].with_furthest(furthest)
        readings = tuple(s.unwrap() for s in successes)
        end = max(w.span.end for w in readings)
        return _success(
            Ambiguity(span=Span(c.pos, end), readings=readings),
            Cursor(c.tokens, end),
            committed=any(s.committed for s in successes),
            furthest=furthest,
        )

    return run


def _same_reading[T](a: Witnessed[T], b: Witnessed[T]) -> bool:
    return a.span == b.span and a.value == b.value


# ---------------------------------------------------------------------------
# recognize — total accounting of a token tape.
# ---------------------------------------------------------------------------
SNIPPET_LIMIT = 400


class SourceToken(Protocol):
    """What ``recognize`` reads from a token to describe a residual."""

    @property
    def text(self) -> str: ...

    @property
    def char_start(self) -> int: ...

    @property
    def char_end(self) -> int: ...


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ResidualSpan:
    """Tokens no production recognized, with the core residual that describes them."""

    span: Span
    residual: Residual


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Recognition(Generic[_T_co]):
    """A partition of a token tape: every token is accepted, ambiguous, residual or skipped.

    Construction checks the partition: the spans of all four parts are
    non-empty, disjoint, and together cover ``[0, token_count)``.
    """

    token_count: int
    accepted: tuple[Witnessed[_T_co], ...]
    ambiguous: tuple[Ambiguity[_T_co], ...]
    residual: tuple[ResidualSpan, ...]
    skipped: tuple[Span, ...]

    def __post_init__(self) -> None:
        spans = sorted(
            [w.span for w in self.accepted]
            + [a.span for a in self.ambiguous]
            + [r.span for r in self.residual]
            + list(self.skipped),
            key=lambda s: s.start,
        )
        pos = 0
        for span in spans:
            if span.is_empty or span.start != pos:
                raise ValueError(f"Recognition is not a partition of the tape at token {pos}: {span}")
            pos = span.end
        if pos != self.token_count:
            raise ValueError(f"Recognition covers {pos} of {self.token_count} tokens")


def recognize[Tok: SourceToken, T](
    tokens: Sequence[Tok],
    start: Parser[Tok, Witnessed[T] | Ambiguity[T]],
    *,
    skip: Callable[[Tok], bool],
    sync: Callable[[Tok], bool],
    residual_kind: str,
) -> Recognition[T]:
    """Run ``start`` repeatedly over ``tokens`` and account for every token.

    At each position a token for which ``skip`` holds is a declared skip.
    Otherwise ``start`` runs there: a success that consumes input is accepted
    (or ambiguous); a failure, or a success that consumes nothing, makes the
    tokens up to the next ``sync`` token a residual of ``residual_kind``, and
    recognition resumes at that sync token. Nothing is dropped.
    """
    if not residual_kind:
        raise ValueError("recognize() needs a residual_kind")
    accepted: list[Witnessed[T]] = []
    ambiguous: list[Ambiguity[T]] = []
    residual: list[ResidualSpan] = []
    skipped: list[Span] = []
    n = len(tokens)
    pos = 0
    while pos < n:
        if skip(tokens[pos]):
            if skipped and skipped[-1].end == pos:
                skipped[-1] = Span(skipped[-1].start, pos + 1)
            else:
                skipped.append(Span(pos, pos + 1))
            pos += 1
            continue
        r = start(Cursor(tokens, pos))
        if r.ok and r.advanced().pos > pos:
            value = r.unwrap()
            if isinstance(value, Ambiguity):
                ambiguous.append(value)
            else:
                accepted.append(value)
            pos = r.advanced().pos
            continue
        end = pos + 1
        while end < n and not sync(tokens[end]):
            end += 1
        residual.append(_residual_span(tokens, Span(pos, end), residual_kind, r.furthest or r.expectation))
        pos = end
    return Recognition(
        token_count=n,
        accepted=tuple(accepted),
        ambiguous=tuple(ambiguous),
        residual=tuple(residual),
        skipped=tuple(skipped),
    )


def _residual_span[Tok: SourceToken](
    tokens: Sequence[Tok], span: Span, kind: str, expectation: Expectation | None
) -> ResidualSpan:
    covered = tokens[span.start : span.end]
    snippet = " ".join(t.text for t in covered)[:SNIPPET_LIMIT]
    expected = f"expected {expectation.expected} at token {expectation.pos}" if expectation else "no production applies"
    first, last = covered[0], covered[-1]
    located = first.char_start >= 0 and last.char_end >= first.char_start
    return ResidualSpan(
        span=span,
        residual=Residual(
            kind=kind,
            reason=expected,
            char_start=first.char_start if located else None,
            char_end=last.char_end if located else None,
            text=snippet,
        ),
    )


__all__ = [
    "SNIPPET_LIMIT",
    "Ambiguity",
    "Cursor",
    "Expectation",
    "ParseResult",
    "Parser",
    "Recognition",
    "ResidualSpan",
    "Scanner",
    "SourceToken",
    "Span",
    "Witnessed",
    "commit",
    "exclusive",
    "lazy",
    "many",
    "map_",
    "optional",
    "ordered",
    "recognize",
    "rule",
    "seq",
    "token",
]
