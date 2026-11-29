"""recognizer — the transactional parser kernel shared by every frontend grammar.

Legally dumb plumbing: an immutable cursor over a token tape, a transactional
``ParseResult`` that makes backtracking explicit, and the standard combinators
(``seq``/``choice``/``optional``/``many``/``commit``/``lazy``/``map_``).

The kernel is generic in the token type. It knows nothing about any language,
section, verb, or witness; it only knows tokens, positions, spans,
success/failure, and furthest-reach expectations. A frontend supplies its own
token type and token predicates (via ``token``) and writes its productions on
top of this module. No other module defines a cursor or combinators.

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
from dataclasses import dataclass, replace
from typing import Generic, TypeVar

# Cursors and results are immutable, so they are covariant: a parser of a
# narrower value is usable wherever a wider value is expected.
_Tok_co = TypeVar("_Tok_co", covariant=True)
_T_co = TypeVar("_T_co", covariant=True)


# ---------------------------------------------------------------------------
# Span — a half-open token-index range, the unit of provenance.
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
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
@dataclass(frozen=True, slots=True, kw_only=True)
class Expectation:
    """What a production expected, and where, when it failed."""

    pos: int
    expected: str


# ---------------------------------------------------------------------------
# Cursor — an immutable position over the token tape.
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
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


# ---------------------------------------------------------------------------
# ParseResult — the transactional success/failure value.
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True, kw_only=True)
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
        return replace(self, furthest=_deeper(self.furthest, other))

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
    point), a later failure is returned as committed — the enclosing ``choice``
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


def choice[Tok, T](*parsers: Parser[Tok, T]) -> Parser[Tok, T]:
    """First successful alternative wins. A COMMITTED failure stops the search.

    If a branch commits and then fails, the search does not fall through to
    another branch — the committed failure surfaces.
    """

    def run(c: Cursor[Tok]) -> ParseResult[Tok, T]:
        furthest: Expectation | None = None
        for p in parsers:
            r = p(c)
            furthest = _deeper(furthest, r.furthest)
            if r.ok:
                return r.with_furthest(furthest)
            if r.committed:
                return replace(r, furthest=furthest)
        return ParseResult(expectation=furthest, furthest=furthest)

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
        return replace(parser(c), committed=True)

    return run


def lazy[Tok, T](thunk: Callable[[], Parser[Tok, T]]) -> Parser[Tok, T]:
    """Defer parser construction (for recursive grammars)."""

    def run(c: Cursor[Tok]) -> ParseResult[Tok, T]:
        return thunk()(c)

    return run


__all__ = [
    "Cursor",
    "Expectation",
    "ParseResult",
    "Parser",
    "Span",
    "choice",
    "commit",
    "lazy",
    "many",
    "map_",
    "optional",
    "seq",
    "token",
]
