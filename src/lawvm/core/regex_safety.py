"""Regex safety lint and sound prefilter for LawVM classifier patterns.

Purpose:
    Static AST-based lint for module-scope ``_*_RE`` / ``_*_PATTERN`` constants
    in ``src/lawvm/``.  Catches catastrophic-backtracking regex patterns before
    they reach production.  This is a CI lint only — not a runtime monkey-patch.

    Also provides ``compile_classifier_regex`` and ``build_regex_prefilter`` for
    classifier patterns that benefit from a sound necessary-condition prefilter.

Reference: AGENTS.md §1.11, §1.12, §2.4, §2.7 (surface predicates, no representation regression, regex vs recognizer, hot-path discipline).
Used by: ``tests/test_regex_perf_gate.py``.

Two risk detectors are combined in ``lawvm_regex_risks()``:

1. ``regex_risks()``
   Catches nested backtracking quantifiers, nullable repeated bodies, ambiguous
   alternation inside unbounded repeats, and backreferences / conditional groups.

2. ``adjacent_repeat_risks()``
   Catches the LawVM-specific bug class: adjacent variable backtracking repeats
   whose first-char sets cannot be proven disjoint.  This is the class that caused
   ukpga/1970/9 to spend 104 s on a single classifier (A8 fix, 2026-05-29).

Known-safe examples::

    lawvm_regex_risks(r'^[a-z]+$')        # [] — no risk
    lawvm_regex_risks(r'[a-z]+[0-9]+')   # [] — disjoint character classes
    lawvm_regex_risks(r'\\d+[a-z]+')      # [] — disjoint (CATEGORY_DIGIT vs [a-z])
    lawvm_regex_risks(r'\\w+\\s+[a-z]+')  # [] — \\s and [a-z] are disjoint

Known-risky examples::

    lawvm_regex_risks(r'.+.+')            # adjacent overlapping repeats
    lawvm_regex_risks(r'(a+)+$')          # nested backtracking quantifiers
    lawvm_regex_risks(r'^(a|aa)+$')       # ambiguous alternation in unbounded repeat
    lawvm_regex_risks(r'\\w+\\d+')        # \\w includes digits — genuine overlap

Implementation note:
    Uses ``re._parser`` / ``re._constants`` (private CPython detail; LawVM's
    Python >= 3.14 floor).  No project-specific imports.  Pure stdlib.

CATEGORY first-char sets (A18; flag-aware hardening 2026-05-30):
    ``first_chars()`` resolves the standard CATEGORY escapes (``\\d``, ``\\w``,
    ``\\s``) to ASCII code-point sets.  Because Python 3 str patterns default to
    Unicode semantics, that ASCII set *under-approximates* the real membership
    (``\\w`` matches ``ä``; ``\\d`` matches non-ASCII digits) unless ``re.ASCII``
    is set.  ``_resolve_category()`` therefore tags such a set as a Unicode
    approximation, and the overlap test treats it as overlapping whenever the
    *other* operand carries a non-ASCII char — so ``\\w+[ä]+`` is correctly
    flagged while genuinely-disjoint pairs like ``\\d``/``\\s`` are not.

    Under ``re.IGNORECASE`` literal/range char sets are widened to their case
    variants (``_case_expand``), so ``[a-z]+[A-Z]+`` and ``a+A+`` are flagged.
    Flags are threaded per-subpattern, so scoped inline flags like ``(?i:a+)A+``
    resolve correctly.

    NOT-category variants (``\\D``, ``\\W``, ``\\S``) are left as ``None``
    (conservative/unknown) because their char-sets are too large to enumerate and
    the overlap test cannot usefully shrink them.

Sound prefilter (``build_regex_prefilter`` / ``compile_classifier_regex``):
    LawVM occupies an intersection no off-the-shelf engine serves well:
    load-bearing lookarounds (Estonian morphology lookbehind like
    ``(?<![A-Za-zÄÖÕÜäöõüŠŽšž-])``, Finnish ``§(?!:)`` discrimination) mean
    re2/ripgrep/grep are not feasible.  stdlib ``re`` supports all PCRE-like
    features LawVM needs but has no built-in prefilter.  This module provides one.

    The prefilter extracts a boolean predicate tree (``And``/``Or``/``Lit`` nodes)
    of *necessary conditions* from the regex AST.  A ``Lit`` node asserts that a
    literal substring must be present.  ``And`` requires all children; ``Or``
    requires at least one.  Only conditions that are logically required by the
    pattern are emitted — when in doubt, ``TRUE`` (no constraint) is returned.

    Soundness invariant (the only guarantee that matters):
        The prefilter is a NECESSARY-CONDITION filter only.  It will never
        reject a string that the full regex could match.  It may pass strings
        that the regex rejects (false positives are fine; false negatives are
        not).  This guarantee is derived from AST analysis, not from fuzzing —
        fuzzing is a guardrail; the AST derivation rules are the proof.

    Lookarounds → ``TRUE``:  A lookbehind like ``(?<![A-Za-z])`` constrains the
    match *position*, not the substring content; using it as a segment-local
    literal precondition can be unsound.  Lookarounds are always excluded and
    return ``TRUE``.

    Zero-copy substring checks:  Case-sensitive literals use ``str.find`` (no
    allocation).  IGNORECASE literals use a tiny per-literal cached ``re.search``
    on the bounded segment — never ``text.lower()`` over the full document.

    Extraction-readiness:  Pure stdlib, no project-specific imports.  In-tree for
    now (same pattern as ``farchive`` was before extraction); ready to become a
    standalone package when the corpus grows to other consumers.
"""

import importlib
import re
from dataclasses import dataclass, field
from enum import Enum
from functools import lru_cache
from collections.abc import Iterable, Iterator
from typing import (
    Callable,
    Literal,
    NamedTuple,
    Protocol,
    TypedDict,
    overload,
    override,
    runtime_checkable,
)
from types import ModuleType

# Private CPython regex AST modules (LawVM floor is Python >= 3.14).
_sre: ModuleType = importlib.import_module("re._parser")
_sre_constants: ModuleType = importlib.import_module("re._constants")


class _MissingOpcodeSentinel:
    """Unique sentinel when a private ``re._parser`` opcode is absent."""


@runtime_checkable
class _SreParseState(Protocol):
    @property
    def flags(self) -> int: ...


@runtime_checkable
class _SreSubPatternHolder(Protocol):
    @property
    def data(self) -> list[tuple["_SreOpcode", "_SreArg"]]: ...
    @property
    def state(self) -> _SreParseState: ...


type _SreOpcode = int
type _SreCategoryConstant = int
# The private parser supplies recursively nested tuple/list payloads.  Keep the
# raw boundary deliberately broad; opcode-specific validators below reconstruct
# the exact named tuple shape before any consumer interprets an argument.
type _SreRangeArg = tuple[int, int]
type _SreSubpatternArg = tuple[int | None, int, int, "_SreWalkable"]
type _SreBranchArg = tuple[None, list["_SreWalkable"]]
type _SreRepeatArg = tuple[int, int, "_SreWalkable"]
type _SreAssertArg = tuple[int, "_SreWalkable"]
type _SreGrouprefExistsArg = tuple[int, "_SreWalkable", "_SreWalkable | None"]
type _SreArg = (
    int
    | tuple["_SreArg", ...]
    | "_SreWalkable"
    | list["_SreWalkable"]
    | None
)
type _SreToken = tuple[_SreOpcode, _SreArg]
type _SreSubPattern = list[_SreToken]
type _SreWalkable = _SreSubPattern | _SreSubPatternHolder


@runtime_checkable
class _SreTupleView(Protocol):
    """Typed view after the exact-tuple/length boundary check."""

    def __len__(self) -> int: ...

    def __getitem__(self, index: int) -> _SreArg: ...


@runtime_checkable
class _SreTokenListView(Protocol):
    """Typed view for the list-shaped token payload accepted by CPython."""

    def __iter__(self) -> Iterator[_SreToken]: ...


@runtime_checkable
class _SreWalkableListView(Protocol):
    """Typed view for branch alternatives containing child patterns."""

    def __iter__(self) -> Iterator[_SreWalkable]: ...


class _SreTriple(NamedTuple):
    """Validated three-slot private-parser carrier."""

    first: _SreArg
    second: _SreArg
    third: _SreArg


class _SreQuad(NamedTuple):
    """Validated four-slot private-parser carrier."""

    first: _SreArg
    second: _SreArg
    third: _SreArg
    fourth: _SreArg


def _is_sre_int[T](value: T) -> bool:
    """Admit an integer-valued SRE adapter object, excluding ``bool``.

    CPython's private parser exposes opcodes as ``_NamedIntConstant`` values,
    an ``int`` subclass.  Exact ``type(value) is int`` admission would reject
    that third-party adapter representation, while bare ``isinstance`` would
    silently admit ``bool``.  This helper is the sole numeric admission rule
    for the private SRE boundary.
    """
    return isinstance(value, int) and not isinstance(value, bool)


def _require_sre_int(value: _SreArg) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError("private regex parser emitted a non-integer argument")
    return value


def _require_pair(value: _SreArg) -> tuple[_SreArg, _SreArg]:
    if (
        type(value) is not tuple
        or len(value) != 2
        or not isinstance(value, _SreTupleView)
    ):
        raise TypeError("private regex parser emitted an invalid pair")
    first, second = value[0], value[1]
    return first, second


def _require_triple(value: _SreArg) -> _SreTriple:
    if (
        type(value) is not tuple
        or len(value) != 3
        or not isinstance(value, _SreTupleView)
    ):
        raise TypeError("private regex parser emitted an invalid triple")
    first, second, third = value[0], value[1], value[2]
    return _SreTriple(first=first, second=second, third=third)


def _require_quad(value: _SreArg) -> _SreQuad:
    if (
        type(value) is not tuple
        or len(value) != 4
        or not isinstance(value, _SreTupleView)
    ):
        raise TypeError("private regex parser emitted an invalid quadruple")
    first, second, third, fourth = value[0], value[1], value[2], value[3]
    return _SreQuad(first=first, second=second, third=third, fourth=fourth)


def _require_sre_walkable(value: _SreArg) -> _SreWalkable:
    if isinstance(value, _SreSubPatternHolder):
        for item in value.data:
            _require_sre_token(item)
        return value
    if type(value) is list and isinstance(value, _SreTokenListView):
        return [_require_sre_token(item) for item in value]
    raise TypeError("private regex parser emitted an invalid child pattern")


def _require_sre_token(value: _SreArg) -> _SreToken:
    opcode, argument = _require_pair(value)
    op = _require_sre_int(opcode)
    # CPython parses the always-failing ``(?!)`` to ``(FAILURE, ())``; the
    # empty argument tuple is admitted for that opcode only.
    if op == _sre.FAILURE and type(argument) is tuple and not argument:
        return (op, ())
    return (op, _require_sre_arg(argument))


def _require_sre_arg(value: _SreArg) -> _SreArg:
    if value is None:
        return None
    if _is_sre_int(value):
        return _require_sre_int(value)
    if (
        (type(value) is list and isinstance(value, _SreTokenListView))
        or isinstance(value, _SreSubPatternHolder)
    ):
        return _require_sre_walkable(value)
    if type(value) is not tuple:
        raise TypeError("private regex parser emitted an invalid argument")
    if len(value) == 2:
        if not isinstance(value, _SreTupleView):
            raise TypeError("private regex parser emitted an invalid pair argument")
        first, second = value[0], value[1]
        if _is_sre_int(first) and _is_sre_int(second):
            return (_require_sre_int(first), _require_sre_int(second))
        if _is_sre_int(first) and (
            isinstance(second, _SreTokenListView)
            or isinstance(second, _SreSubPatternHolder)
        ):
            return (_require_sre_int(first), _require_sre_walkable(second))
        if first is None and isinstance(second, _SreWalkableListView):
            return (None, [_require_sre_walkable(item) for item in second])
        raise TypeError("private regex parser emitted an invalid pair argument")
    if len(value) == 3:
        if not isinstance(value, _SreTupleView):
            raise TypeError("private regex parser emitted an invalid triple argument")
        first, second, third = value[0], value[1], value[2]
        if (
            _is_sre_int(first)
            and _is_sre_int(second)
            and (
                isinstance(third, _SreTokenListView)
                or isinstance(third, _SreSubPatternHolder)
            )
        ):
            return (
                _require_sre_int(first),
                _require_sre_int(second),
                _require_sre_walkable(third),
            )
        if (
            _is_sre_int(first)
            and (
                isinstance(second, _SreTokenListView)
                or isinstance(second, _SreSubPatternHolder)
            )
            and (
                third is None
                or isinstance(third, _SreTokenListView)
                or isinstance(third, _SreSubPatternHolder)
            )
        ):
            return (
                _require_sre_int(first),
                _require_sre_walkable(second),
                None if third is None else _require_sre_walkable(third),
            )
        raise TypeError("private regex parser emitted an invalid triple argument")
    if len(value) == 4:
        if not isinstance(value, _SreTupleView):
            raise TypeError("private regex parser emitted an invalid quadruple argument")
        first, second, third, fourth = value[0], value[1], value[2], value[3]
        if (
            (first is None or _is_sre_int(first))
            and _is_sre_int(second)
            and _is_sre_int(third)
            and (
                isinstance(fourth, _SreTokenListView)
                or isinstance(fourth, _SreSubPatternHolder)
            )
        ):
            return (
                None if first is None else _require_sre_int(first),
                _require_sre_int(second),
                _require_sre_int(third),
                _require_sre_walkable(fourth),
            )
        raise TypeError("private regex parser emitted an invalid quadruple argument")
    raise TypeError("private regex parser emitted an unsupported tuple argument")


def _require_sre_range(value: _SreArg) -> _SreRangeArg:
    first, second = _require_pair(value)
    return (_require_sre_int(first), _require_sre_int(second))


def _require_sre_subpattern(value: _SreArg) -> _SreSubpatternArg:
    first, second, third, fourth = _require_quad(value)
    return (
        None if first is None else _require_sre_int(first),
        _require_sre_int(second),
        _require_sre_int(third),
        _require_sre_walkable(fourth),
    )


def _require_sre_branch(value: _SreArg) -> _SreBranchArg:
    first, second = _require_pair(value)
    if first is not None or not isinstance(second, _SreWalkableListView):
        raise TypeError("private regex parser emitted an invalid branch argument")
    return (None, [_require_sre_walkable(item) for item in second])


def _require_sre_repeat(value: _SreArg) -> _SreRepeatArg:
    first, second, third = _require_triple(value)
    return (
        _require_sre_int(first),
        _require_sre_int(second),
        _require_sre_walkable(third),
    )


def _require_sre_assert(value: _SreArg) -> _SreAssertArg:
    first, second = _require_pair(value)
    return (_require_sre_int(first), _require_sre_walkable(second))


def _require_sre_groupref_exists(value: _SreArg) -> _SreGrouprefExistsArg:
    first, second, third = _require_triple(value)
    return (
        _require_sre_int(first),
        _require_sre_walkable(second),
        None if third is None else _require_sre_walkable(third),
    )


def _validated_sre_token(value: _SreToken) -> _SreToken:
    return _require_sre_token(value)


def _parse_sre(pattern: str, flags: int = 0) -> _SreSubPatternHolder:
    """Parse via private ``re._parser`` and validate its typed adapter shape."""
    parsed = _sre.parse(pattern, flags)
    if not isinstance(parsed, _SreSubPatternHolder):
        raise TypeError("private regex parser returned an invalid subpattern")
    return parsed


def _subpattern_data(value: _SreWalkable) -> list[_SreToken]:
    """Return parser tokens from a ``SubPattern`` or its list-shaped child.

    The parser adapter is the sole owner of this private CPython representation
    boundary; callers operate on the typed token list it exposes.
    """
    if isinstance(value, _SreTokenListView):
        return [_validated_sre_token(item) for item in value]
    return [_validated_sre_token(item) for item in value.data]


def _arg_int(arg: _SreArg) -> int:
    return _require_sre_int(arg)


def _arg_range(arg: _SreArg) -> _SreRangeArg:
    return _require_sre_range(arg)


def _arg_subpattern(arg: _SreArg) -> _SreSubpatternArg:
    return _require_sre_subpattern(arg)


def _arg_branch(arg: _SreArg) -> _SreBranchArg:
    return _require_sre_branch(arg)


def _arg_repeat(arg: _SreArg) -> _SreRepeatArg:
    return _require_sre_repeat(arg)


def _arg_assert(arg: _SreArg) -> _SreAssertArg:
    return _require_sre_assert(arg)


def _arg_groupref_exists(arg: _SreArg) -> _SreGrouprefExistsArg:
    return _require_sre_groupref_exists(arg)


def _arg_walkable(arg: _SreArg) -> _SreWalkable:
    return _require_sre_walkable(arg)


def _arg_in_items(arg: _SreArg) -> list[_SreToken]:
    if not isinstance(arg, _SreTokenListView):
        raise TypeError("private regex parser emitted an invalid character class")
    return [_validated_sre_token(item) for item in arg]


def _sre_opcode(value: int) -> _SreOpcode:
    """Admit a private parser opcode attribute as ``int``."""
    return _require_sre_int(value)


_MISSING_OPCODE = _MissingOpcodeSentinel()
try:
    _POSSESSIVE_REPEAT: _SreOpcode | None = _sre_opcode(_sre.POSSESSIVE_REPEAT)
except AttributeError:
    _POSSESSIVE_REPEAT = None
try:
    _ATOMIC_GROUP: _SreOpcode | None = _sre_opcode(_sre.ATOMIC_GROUP)
except AttributeError:
    _ATOMIC_GROUP = None
try:
    _GROUPREF_EXISTS: _SreOpcode | _MissingOpcodeSentinel = _sre_opcode(_sre.GROUPREF_EXISTS)
except AttributeError:
    _GROUPREF_EXISTS = _MISSING_OPCODE
try:
    _ANY_ALL: _SreOpcode | None = _sre_opcode(_sre.ANY_ALL)
except AttributeError:
    _ANY_ALL = None
_ALL_REPEAT_OPS: frozenset[_SreOpcode] = frozenset(
    {_sre_opcode(_sre.MAX_REPEAT), _sre_opcode(_sre.MIN_REPEAT)}
    | ({_POSSESSIVE_REPEAT} if _POSSESSIVE_REPEAT is not None else set())
)


class _PrefilterOkResult(NamedTuple):
    passed: bool
    normalized_pos: int
    normalized_endpos: int


class _FirstCharsResult(NamedTuple):
    nullable: bool
    charset: set[int] | None
    testers: set[re.Pattern[str]]


# ---------------------------------------------------------------------------
# Prefilter plan nodes — AND / OR / Lit predicate tree.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _True:
    """Plan node meaning "no required literal" — always passes."""


TRUE: _True = _True()


@dataclass(frozen=True, slots=True, match_args=False)
class Lit:
    """Plan node: the given literal substring must be present in the text."""

    text: str
    flags: int = 0  # only re.IGNORECASE is meaningful here


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _FlatLiteralCheck:
    """Immutable hot-path form of a flat literal prefilter clause.

    ``Lit`` remains the public/introspection representation of the derived
    plan.  This private carrier moves the flag test out of every search while
    retaining the original flags for the cached IGNORECASE regex lookup.
    """

    text: str
    flags: int
    ignore_case: bool


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class And:
    """Plan node: all children must pass."""

    parts: tuple["_PlanNode", ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Or:
    """Plan node: at least one child must pass."""

    parts: tuple["_PlanNode", ...]


type _PlanNode = _True | Lit | And | Or
type _RegexRepl = str | Callable[[re.Match[str]], str]
type _FindallResult = str | tuple[str, ...]


class _RepeatSig(TypedDict):
    lo: int
    hi: int
    first: set[int] | None
    testers: set[re.Pattern[str]]


# Mask for flags that affect literal matching (only IGNORECASE changes substring
# matching; ASCII and LOCALE don't change whether a substring is present).
_FLAG_MASK: int = re.IGNORECASE | re.ASCII | re.LOCALE


def _exact_regex_flag_bits[T](value: T) -> int:
    """Admit exact ``int`` flag bits or a ``re.RegexFlag`` value."""
    if type(value) is int:
        return value
    if type(value) is re.RegexFlag:
        return value.value
    raise TypeError(
        f"regex flag bits require type(x) is int or re.RegexFlag; got {type(value).__name__}"
    )


def _is_true(x: _PlanNode) -> bool:
    return x is TRUE or isinstance(x, _True)


def _lit_implies(a: Lit, b: Lit) -> bool:
    """Return True when CONTAINS(a.text) implies CONTAINS(b.text).

    This holds when b.text is a substring of a.text and the flags match.
    Used in AND-simplification to drop weaker (shorter) conditions.
    """
    return isinstance(a, Lit) and isinstance(b, Lit) and a.flags == b.flags and b.text in a.text


def _dedupe(parts: Iterable[_PlanNode]) -> list[_PlanNode]:
    out: list[_PlanNode] = []
    seen: set[_PlanNode] = set()
    for p in parts:
        if p in seen:
            continue
        seen.add(p)
        out.append(p)
    return out


def _simplify(node: _PlanNode, *, max_or: int = 12) -> _PlanNode:
    """Simplify a prefilter plan node."""
    if _is_true(node) or isinstance(node, Lit):
        return node
    if isinstance(node, And):
        parts: list[_PlanNode] = []
        for p in node.parts:
            sp = _simplify(p, max_or=max_or)
            if _is_true(sp):
                continue
            if isinstance(sp, And):
                parts.extend(sp.parts)
            else:
                parts.append(sp)
        parts = _dedupe(parts)
        # AND: keep stronger/longer literal; drop b when a implies b.
        drop: set[int] = set()
        for i, a in enumerate(parts):
            for j, b in enumerate(parts):
                if i != j and isinstance(a, Lit) and isinstance(b, Lit) and _lit_implies(a, b):
                    drop.add(j)
        parts = [p for i, p in enumerate(parts) if i not in drop]
        if not parts:
            return TRUE
        if len(parts) == 1:
            return parts[0]
        return And(parts=tuple(parts))
    if isinstance(node, Or):
        parts = []
        for p in node.parts:
            sp = _simplify(p, max_or=max_or)
            if _is_true(sp):
                return TRUE  # one branch needs nothing → whole OR is unconstrained
            if isinstance(sp, Or):
                parts.extend(sp.parts)
            else:
                parts.append(sp)
        parts = _dedupe(parts)
        # OR: keep weaker/shorter literal; drop a when a implies b (a is stronger).
        drop = set()
        for i, a in enumerate(parts):
            for j, b in enumerate(parts):
                if i != j and isinstance(a, Lit) and isinstance(b, Lit) and _lit_implies(a, b):
                    drop.add(i)
        parts = [p for i, p in enumerate(parts) if i not in drop]
        if not parts:
            return TRUE
        if len(parts) > max_or:
            return TRUE
        if len(parts) == 1:
            return parts[0]
        return Or(parts=tuple(parts))
    raise TypeError(f"unexpected prefilter node: {node!r}")


def _count_literals(node: _PlanNode) -> int:
    if _is_true(node):
        return 0
    if isinstance(node, Lit):
        return 1
    if isinstance(node, (And, Or)):
        return sum(_count_literals(p) for p in node.parts)
    raise TypeError(f"unexpected prefilter node: {node!r}")


def build_regex_prefilter(
    pattern: str,
    flags: int = 0,
    *,
    min_literal_len: int = 3,
    max_literals: int = 12,
    max_or: int = 12,
) -> And | Or | Lit | None:
    """Extract a sound necessary-condition predicate plan from a regex pattern.

    Returns a predicate tree (``And``/``Or``/``Lit``) that is a *necessary
    condition* for the pattern to match.  Returns ``None`` when no useful plan
    can be derived (pattern has no required literals, or too many).

    Soundness: if ``build_regex_prefilter`` returns a plan P and the plan
    evaluates to False for a string S, then the regex cannot match S.  The
    converse is NOT guaranteed: the plan may pass strings the regex rejects.

    Derivation rules (conservative — when in doubt, return TRUE):

    - LITERAL runs concatenate into a Lit; emit only if length >= min_literal_len.
    - SUBPATTERN: recurse with flag adjustments.
    - BRANCH (alternation): OR of per-branch plans.  If ANY branch yields TRUE,
      the whole OR is TRUE.
    - MAX_REPEAT / MIN_REPEAT / POSSESSIVE_REPEAT: if lo == 0 the body is
      optional → TRUE.  If lo >= 1 the body is required → recurse.
    - ATOMIC_GROUP: recurse.
    - ASSERT / ASSERT_NOT (lookaround): TRUE — excluded for soundness.
    - GROUPREF_EXISTS (conditional): OR(yes-branch, else-branch-or-TRUE).
    - Everything else (character classes, categories, dot, anchors, group refs):
      TRUE — no safe literal can be extracted.
    """
    tree = _parse_sre(pattern, flags)
    repeat_ops: set[_SreOpcode] = {
        _sre_opcode(_sre.MAX_REPEAT),
        _sre_opcode(_sre.MIN_REPEAT),
    }
    if _POSSESSIVE_REPEAT is not None:
        repeat_ops.add(_POSSESSIVE_REPEAT)

    def make_lit(chars: list[int], cur_flags: int) -> _PlanNode:
        if len(chars) < min_literal_len:
            return TRUE
        text = "".join(chr(c) for c in chars)
        lit_flags = cur_flags & _FLAG_MASK
        if not (lit_flags & re.IGNORECASE):
            lit_flags = 0
        else:
            lit_flags &= ~re.LOCALE  # LOCALE is bytes-only; strip for str patterns
        return Lit(text, _exact_regex_flag_bits(lit_flags))

    def _build_seq(sub: _SreWalkable, cur_flags: int) -> _PlanNode:
        parts: list[_PlanNode] = []
        run: list[int] = []
        run_flags: int | None = None

        def flush() -> None:
            nonlocal run, run_flags
            if run:
                parts.append(make_lit(run, run_flags or 0))
                run, run_flags = [], None

        for op, arg in _subpattern_data(sub):
            if op == _sre_opcode(_sre.LITERAL):
                lf = cur_flags & _FLAG_MASK
                if run and run_flags != lf:
                    flush()
                run_flags = lf
                run.append(_arg_int(arg))
                continue
            flush()
            parts.append(_build_token(op, arg, cur_flags))
        flush()
        return _simplify(And(parts=tuple(parts)), max_or=max_or)

    def _build_token(op: int, arg: _SreArg, cur_flags: int) -> _PlanNode:
        if op == _sre_opcode(_sre.LITERAL):
            return make_lit([_arg_int(arg)], cur_flags)
        if op == _sre_opcode(_sre.SUBPATTERN):
            _g, add_f, del_f, child = _arg_subpattern(arg)
            return _build_seq(child, (cur_flags | add_f) & ~del_f)
        if op == _sre_opcode(_sre.BRANCH):
            _n, branches = _arg_branch(arg)
            return _simplify(
                Or(parts=tuple(_build_seq(b, cur_flags) for b in branches)),
                max_or=max_or,
            )
        if op in repeat_ops:
            lo, _hi, child = _arg_repeat(arg)
            if lo == 0:
                return TRUE
            return _build_seq(child, cur_flags)
        if _ATOMIC_GROUP is not None and op == _ATOMIC_GROUP:
            return _build_seq(_arg_walkable(arg), cur_flags)
        if op in (_sre_opcode(_sre.ASSERT), _sre_opcode(_sre.ASSERT_NOT)):
            return TRUE  # lookaround excluded — unsound to use as segment precondition
        if op == _GROUPREF_EXISTS:
            _g, yes_b, no_b = _arg_groupref_exists(arg)
            branches = [_build_seq(yes_b, cur_flags)]
            branches.append(TRUE if no_b is None else _build_seq(no_b, cur_flags))
            return _simplify(Or(parts=tuple(branches)), max_or=max_or)
        return TRUE  # character classes, categories, dot, anchors, group refs

    plan = _simplify(_build_seq(tree, tree.state.flags), max_or=max_or)
    if _is_true(plan) or not isinstance(plan, (And, Or, Lit)):
        return None
    if _count_literals(plan) > max_literals:
        return None
    return plan


# ---------------------------------------------------------------------------
# PrefilteredPattern wrapper
# ---------------------------------------------------------------------------


# Per-literal IGNORECASE regex cache, bounded so the wrapper stays well-behaved
# if extracted from LawVM's finite owned-pattern corpus into a general library.
@lru_cache(maxsize=4096, typed=True)
def _get_ic_pattern(text: str, flags: int) -> re.Pattern[str]:
    """Return a cached tiny regex for IGNORECASE literal search.

    ``typed=True`` keeps ``True``/``1`` from colliding as cache keys (typed-regex cache-key curtain
    / PY-320 key-species rule for int-bearing decorator caches).
    """
    return re.compile(re.escape(text), flags & re.IGNORECASE)


def _flat_literal_clauses(
    plan: _PlanNode,
) -> tuple[tuple[Lit, ...], ...] | None:
    """Return a flat conjunction of literal clauses when the plan permits it.

    The normal recursive evaluator remains the reference for arbitrary plan
    trees.  Most classifier plans, however, are ``AND`` nodes whose children
    are literals or ``OR`` nodes containing only literals.  Compiling that
    shape once removes repeated plan-node dispatch from the hot path without
    changing the plan object or its conservative semantics.
    """
    if isinstance(plan, Lit):
        return ((plan,),)
    if not isinstance(plan, And):
        return None
    clauses: list[tuple[Lit, ...]] = []
    for part in plan.parts:
        if isinstance(part, Lit):
            clauses.append((part,))
        elif isinstance(part, Or):
            clause: list[Lit] = []
            for child in part.parts:
                if not isinstance(child, Lit):
                    return None
                clause.append(child)
            clauses.append(tuple(clause))
        else:
            return None
    return tuple(clauses) if clauses else None


def _flat_literal_alternatives(plan: _PlanNode) -> tuple[Lit, ...] | None:
    """Return a flat literal disjunction when the plan is an ``OR`` of literals."""
    if not isinstance(plan, Or):
        return None
    out: list[Lit] = []
    for child in plan.parts:
        if not isinstance(child, Lit):
            return None
        out.append(child)
    return tuple(out)


def _flat_literal_check(lit: Lit) -> _FlatLiteralCheck:
    """Compile one ``Lit`` into the fields used by the flat evaluator."""
    flags = _exact_regex_flag_bits(lit.flags)
    return _FlatLiteralCheck(
        text=lit.text,
        flags=flags,
        ignore_case=bool(flags & re.IGNORECASE),
    )


def _compile_flat_literal_checks(
    clauses: tuple[tuple[Lit, ...], ...] | None,
) -> tuple[tuple[_FlatLiteralCheck, ...], ...] | None:
    """Compile flat conjunction clauses once at wrapper construction."""
    if clauses is None:
        return None
    return tuple(tuple(_flat_literal_check(lit) for lit in clause) for clause in clauses)


def _compile_flat_literal_alternative_checks(
    literals: tuple[Lit, ...] | None,
) -> tuple[_FlatLiteralCheck, ...] | None:
    """Compile flat disjunction literals once at wrapper construction."""
    if literals is None:
        return None
    return tuple(_flat_literal_check(lit) for lit in literals)


class PrefilteredPattern:
    """Wraps a compiled ``re.Pattern`` with a sound prefilter plan.

    ``test(text)`` is the classifier verdict (match anywhere, no groups); the
    ``re.Pattern``-shaped methods remain for existing callers.

    Before calling the full regex engine, ``search``/``match``/``fullmatch``/
    ``finditer``/``findall`` evaluate the plan against the text.  If the plan
    fails the call is short-circuited and the appropriate empty value returned.
    Only these five lookup methods are prefiltered; ``sub``/``subn``/``split``
    delegate straight to the underlying pattern and bypass the prefilter.
    ``finditer`` returns a tuple of all matches, not a lazy iterator.

    The plan is a NECESSARY CONDITION only — it never produces false negatives.
    False positives (plan passes but regex doesn't match) are fine.

    Attributes mirror ``re.Pattern``: ``pattern``, ``flags``, ``groups``,
    ``groupindex``.
    """

    def __init__(
        self,
        rx: re.Pattern[str],
        plan: _PlanNode,
        stats: RegexPrefilterStats | None = None,
    ) -> None:
        self._rx = rx
        self._plan = plan
        self._stats = stats
        # Expose the standard Pattern attributes directly.
        self.pattern: str = rx.pattern
        self.flags: int = rx.flags
        self.groups: int = rx.groups
        self.groupindex: dict[str, int] = dict(rx.groupindex)
        # Keep the original typed plan for introspection/tests, but compile the
        # common literal-only shapes into immutable clauses once.  This is a
        # mechanical fast path only; the recursive evaluator remains the
        # fallback for every richer plan shape.
        self._flat_clauses: tuple[tuple[Lit, ...], ...] | None = _flat_literal_clauses(plan)
        self._flat_alternatives: tuple[Lit, ...] | None = _flat_literal_alternatives(plan)
        self._flat_clause_checks = _compile_flat_literal_checks(self._flat_clauses)
        self._flat_alternative_checks = _compile_flat_literal_alternative_checks(self._flat_alternatives)

    @override
    def __repr__(self) -> str:
        return f"PrefilteredPattern({self._rx!r}, plan={self._plan!r})"

    @staticmethod
    def _bounds(string: str, pos: int, endpos: int | None) -> tuple[int, int]:
        """Clamp pos/endpos the way ``re.Pattern`` does (to ``[0, len]``).

        ``str.find`` interprets negative bounds as slice-style indices, which
        diverges from ``re``'s positional clamping and could otherwise let the
        prefilter scan a different region than the engine — a false-negative
        risk.  Normalizing both to ``re`` semantics keeps the prefilter region
        identical to the region the regex will actually search.
        """
        n = len(string)
        if pos < 0:
            pos = 0
        elif pos > n:
            pos = n
        if endpos is None or endpos > n:
            endpos = n
        elif endpos < 0:
            endpos = 0
        return pos, endpos

    def _literal_present(self, lit: Lit, text: str, pos: int, endpos: int) -> bool:
        """Check whether lit.text is present in text[pos:endpos]."""
        if lit.flags & re.IGNORECASE:
            # Use a tiny cached regex bounded to the segment.
            return _get_ic_pattern(lit.text, lit.flags).search(text, pos, endpos) is not None
        return text.find(lit.text, pos, endpos) != -1

    def _plan_passes(self, plan: _PlanNode, text: str, pos: int, endpos: int) -> bool:
        """Evaluate the plan against text[pos:endpos]."""
        if _is_true(plan):
            return True
        if isinstance(plan, Lit):
            return self._literal_present(plan, text, pos, endpos)
        if isinstance(plan, And):
            for part in plan.parts:
                if not self._plan_passes(part, text, pos, endpos):
                    return False
            return True
        if isinstance(plan, Or):
            for part in plan.parts:
                if self._plan_passes(part, text, pos, endpos):
                    return True
            return False
        return True  # unknown node type — conservative pass

    def _prefilter_ok(self, string: str, pos: int, endpos: int | None) -> _PrefilterOkResult:
        """Normalize bounds, evaluate the plan once, and record telemetry."""
        npos, nep = self._bounds(string, pos, endpos)
        if self._flat_clause_checks is not None:
            passed = True
            for clause in self._flat_clause_checks:
                clause_passed = False
                for literal in clause:
                    if literal.ignore_case:
                        present = _get_ic_pattern(literal.text, literal.flags).search(string, npos, nep) is not None
                    else:
                        present = string.find(literal.text, npos, nep) != -1
                    if present:
                        clause_passed = True
                        break
                if not clause_passed:
                    passed = False
                    break
        elif self._flat_alternative_checks is not None:
            passed = False
            for literal in self._flat_alternative_checks:
                if literal.ignore_case:
                    present = _get_ic_pattern(literal.text, literal.flags).search(string, npos, nep) is not None
                else:
                    present = string.find(literal.text, npos, nep) != -1
                if present:
                    passed = True
                    break
        else:
            passed = self._plan_passes(self._plan, string, npos, nep)
        if self._stats is not None:
            self._stats.checked += 1
            if passed:
                self._stats.passed += 1
            else:
                self._stats.rejected += 1
        return _PrefilterOkResult(passed, npos, nep)

    def test(self, string: str) -> bool:
        """Whether the pattern matches anywhere in ``string`` — a classifier's verdict, no groups."""
        return self.search(string) is not None

    def search(
        self,
        string: str,
        pos: int = 0,
        endpos: int | None = None,
    ) -> re.Match[str] | None:
        ok, pos, ep = self._prefilter_ok(string, pos, endpos)
        if not ok:
            return None
        return self._rx.search(string, pos, ep)

    def match(
        self,
        string: str,
        pos: int = 0,
        endpos: int | None = None,
    ) -> re.Match[str] | None:
        ok, pos, ep = self._prefilter_ok(string, pos, endpos)
        if not ok:
            return None
        return self._rx.match(string, pos, ep)

    def fullmatch(
        self,
        string: str,
        pos: int = 0,
        endpos: int | None = None,
    ) -> re.Match[str] | None:
        ok, pos, ep = self._prefilter_ok(string, pos, endpos)
        if not ok:
            return None
        return self._rx.fullmatch(string, pos, ep)

    def finditer(
        self,
        string: str,
        pos: int = 0,
        endpos: int | None = None,
    ) -> tuple[re.Match[str], ...]:
        ok, pos, ep = self._prefilter_ok(string, pos, endpos)
        if not ok:
            return ()
        return tuple(self._rx.finditer(string, pos, ep))

    def findall(
        self,
        string: str,
        pos: int = 0,
        endpos: int | None = None,
    ) -> list[_FindallResult]:
        ok, pos, ep = self._prefilter_ok(string, pos, endpos)
        if not ok:
            return []
        return self._rx.findall(string, pos, ep)

    def sub(self, repl: _RegexRepl, string: str, count: int = 0) -> str:
        return self._rx.sub(repl, string, count)

    def subn(self, repl: _RegexRepl, string: str, count: int = 0) -> tuple[str, int]:
        return self._rx.subn(repl, string, count)

    def split(self, string: str, maxsplit: int = 0) -> list[str]:
        return self._rx.split(string, maxsplit)


# ---------------------------------------------------------------------------
# Prefilter stats / telemetry
# ---------------------------------------------------------------------------


@dataclass(match_args=False)
class RegexPrefilterStats:
    """Per-classifier prefilter telemetry.

    Attributes:
        checked:   Total calls where the prefilter was evaluated.
        rejected:  Calls where the plan failed (regex not run).
        passed:    Calls where the plan passed (regex was run).
        regex_ran: Alias for passed (regex_ran == passed).
    """

    checked: int = field(default=0)
    rejected: int = field(default=0)
    passed: int = field(default=0)

    @property
    def regex_ran(self) -> int:
        return self.passed


# Module-level telemetry dict keyed by classifier_id.
_PREFILTER_TELEMETRY: dict[str, RegexPrefilterStats] = {}


def dump_prefilter_stats() -> dict[str, dict[str, int]]:
    """Return a snapshot of per-classifier prefilter telemetry.

    Returns a dict mapping classifier_id to a dict with keys:
    ``checked``, ``rejected``, ``passed``, ``regex_ran``.
    """
    return {
        cid: {
            "checked": s.checked,
            "rejected": s.rejected,
            "passed": s.passed,
            "regex_ran": s.regex_ran,
        }
        for cid, s in sorted(_PREFILTER_TELEMETRY.items())
    }


# ---------------------------------------------------------------------------
# compile_classifier_regex — the primary compilation path
# ---------------------------------------------------------------------------


@overload
def compile_classifier_regex(
    pattern: str,
    flags: int = 0,
    *,
    classifier_id: str,
    enable_prefilter: Literal[False],
    required_literals: tuple[str, ...] = (),
) -> re.Pattern[str]: ...


@overload
def compile_classifier_regex(
    pattern: str,
    flags: int = 0,
    *,
    classifier_id: str,
    enable_prefilter: Literal[True] = True,
    required_literals: tuple[str, ...] = (),
) -> PrefilteredPattern: ...


def compile_classifier_regex(
    pattern: str,
    flags: int = 0,
    *,
    classifier_id: str,
    enable_prefilter: bool = True,
    required_literals: tuple[str, ...] = (),
) -> re.Pattern[str] | PrefilteredPattern:
    """Compile a classifier regex with safety lint and an optional prefilter.

    Steps:

    1. Run ``lawvm_regex_risks`` — raises ``ValueError`` if any backtracking
       risks are detected.  This gate is MANDATORY and cannot be bypassed.
    2. Compile the pattern via ``re.compile``.
    3. If ``enable_prefilter`` is True, combine any caller-provided
       ``required_literals`` with the statically derived plan. A caller may
       provide a literal only when it is a proven necessary condition for the
       whole pattern; the literal is a sound optimization witness, not a
       semantic classifier.
    4. If a plan exists, wrap the compiled pattern in ``PrefilteredPattern``.
    5. Register the classifier in ``_PREFILTER_TELEMETRY`` if a plan was built.

    New hot-path classifiers should prefer ``compile_classifier_regex`` over
    hand-written substring guards (AGENTS.md §1.11).

    Args:
        pattern: The regex pattern string.
        flags: Optional ``re`` flags.
        classifier_id: Human-readable identifier for error messages and telemetry.
        enable_prefilter: Whether to build and attach the prefilter plan.
            Defaults to True.  Set to False only when the caller has a specific
            reason (e.g., testing the raw regex).
        required_literals: Explicit literal substrings that every successful
            match must contain. This is useful when lookarounds or bounded
            windows hide a necessary literal from the conservative AST
            extractor. Each literal must be a non-empty exact string.

    Raises:
        ValueError: If ``lawvm_regex_risks()`` detects backtracking risks.

    Returns:
        A ``PrefilteredPattern`` (with ``.test()``); its plan is ``TRUE`` when
        no precondition could be derived. ``enable_prefilter=False`` returns the
        plain ``re.Pattern``.
    """
    rx = _compile_checked(pattern, flags, kind="classifier", regex_id=classifier_id)
    if type(required_literals) is not tuple:
        raise TypeError("required_literals must be an exact tuple of strings")
    explicit_parts: list[Lit] = []
    if required_literals:
        literal_flags = _exact_regex_flag_bits(flags & re.IGNORECASE)
        for index, literal in enumerate(required_literals):
            if type(literal) is not str or not literal:
                raise TypeError(f"required_literals must contain non-empty exact strings; index={index}")
            explicit_parts.append(Lit(literal, literal_flags))
    if not enable_prefilter:
        return rx
    plan = build_regex_prefilter(pattern, flags)
    if explicit_parts:
        explicit_plan: _PlanNode = _simplify(And(parts=tuple(explicit_parts)))
        if plan is None:
            plan = explicit_plan
        else:
            plan = _simplify(And(parts=(plan, explicit_plan)))
    if plan is None:
        # No derivable precondition: the wrapper still carries ``.test()``.
        return PrefilteredPattern(rx, TRUE)
    stats = _PREFILTER_TELEMETRY.setdefault(classifier_id, RegexPrefilterStats())
    return PrefilteredPattern(rx, plan, stats)



# ---------------------------------------------------------------------------
# Capability-split constructors: lexeme, scanner, literal locator.
# ---------------------------------------------------------------------------


def _compile_checked(pattern: str, flags: int, *, kind: str, regex_id: str) -> re.Pattern[str]:
    """The one compile path of every constructor: the mandatory safety lint, then ``re.compile``."""
    risks = lawvm_regex_risks(pattern, flags)
    if risks:
        joined = "\n  - ".join(risks)
        raise ValueError(f"unsafe {kind} regex {regex_id!r}: {pattern!r}\n  - {joined}")
    return re.compile(pattern, flags)


def _sre_tokens_under(sub: _SreWalkable) -> list[_SreToken]:
    """Every parser token in ``sub``, descending into groups, branches, repeats and lookarounds."""
    tokens: list[_SreToken] = []
    for op, arg in _subpattern_data(sub):
        tokens.append((op, arg))
        if op == _sre.SUBPATTERN:
            tokens.extend(_sre_tokens_under(_arg_subpattern(arg)[3]))
        elif op == _sre.BRANCH:
            for branch in _arg_branch(arg)[1]:
                tokens.extend(_sre_tokens_under(branch))
        elif op in _ALL_REPEAT_OPS:
            tokens.extend(_sre_tokens_under(_arg_repeat(arg)[2]))
        elif _ATOMIC_GROUP is not None and op == _ATOMIC_GROUP:
            tokens.extend(_sre_tokens_under(_arg_walkable(arg)))
        elif op in (_sre.ASSERT, _sre.ASSERT_NOT):
            tokens.extend(_sre_tokens_under(_arg_assert(arg)[1]))
        elif op == _GROUPREF_EXISTS:
            _g, yes_b, no_b = _arg_groupref_exists(arg)
            tokens.extend(_sre_tokens_under(yes_b))
            if no_b is not None:
                tokens.extend(_sre_tokens_under(no_b))
    return tokens


def _has_wildcard_repeat(parsed: _SreSubPatternHolder) -> bool:
    """Whether some repeat in the pattern repeats ``.`` (any character), directly or nested."""
    wildcard = {_sre.ANY} | ({_ANY_ALL} if _ANY_ALL is not None else set())
    for op, arg in _sre_tokens_under(parsed):
        if op in _ALL_REPEAT_OPS:
            if any(inner in wildcard for inner, _ in _sre_tokens_under(_arg_repeat(arg)[2])):
                return True
    return False


def _is_named_group_alternation(parsed: _SreSubPatternHolder, rx: re.Pattern[str]) -> bool:
    """Whether every top-level alternative of the pattern is exactly one named group."""
    named = set(rx.groupindex.values())
    top = _subpattern_data(parsed)
    if len(top) != 1:
        return False
    op, arg = top[0]
    branches = _arg_branch(arg)[1] if op == _sre.BRANCH else [parsed]
    for branch in branches:
        items = _subpattern_data(branch)
        if len(items) != 1 or items[0][0] != _sre.SUBPATTERN:
            return False
        if _arg_subpattern(items[0][1])[0] not in named:
            return False
    return True


class Lexeme:
    """A whole-string matcher for one owned lexical value (a label, eId, href, date, token text).

    Only ``fullmatch`` is offered: a lexeme decides what one already-isolated
    string is, it never searches inside running text.
    """

    __slots__ = ("_rx", "lexeme_id", "pattern")

    def __init__(self, rx: re.Pattern[str], lexeme_id: str) -> None:
        self._rx = rx
        self.lexeme_id = lexeme_id
        self.pattern = rx.pattern

    @override
    def __repr__(self) -> str:
        return f"Lexeme({self.lexeme_id!r}, {self.pattern!r})"

    def fullmatch(self, value: str) -> re.Match[str] | None:
        return self._rx.fullmatch(value)


def compile_lexeme_regex(pattern: str, flags: int = 0, *, lexeme_id: str) -> Lexeme:
    """Compile a lexeme regex: safety lint, and no repeated wildcard anywhere in the pattern."""
    rx = _compile_checked(pattern, flags, kind="lexeme", regex_id=lexeme_id)
    if _has_wildcard_repeat(_parse_sre(pattern, flags)):
        raise ValueError(f"lexeme regex {lexeme_id!r} repeats a wildcard: {pattern!r}")
    return Lexeme(rx, lexeme_id)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ScanToken:
    """One scanner token: the named group that matched and its character span."""

    kind: str
    start: int
    end: int


class Scanner:
    """A lexer over running text: each match is one token named by its group."""

    __slots__ = ("_rx", "pattern", "scanner_id")

    def __init__(self, rx: re.Pattern[str], scanner_id: str) -> None:
        self._rx = rx
        self.scanner_id = scanner_id
        self.pattern = rx.pattern

    @override
    def __repr__(self) -> str:
        return f"Scanner({self.scanner_id!r}, {self.pattern!r})"

    def tokens(self, text: str) -> tuple[ScanToken, ...]:
        """Every token in ``text``, left to right. Characters no group matches are not emitted."""
        out: list[ScanToken] = []
        for match in self._rx.finditer(text):
            kind = match.lastgroup
            if kind is None or match.end() == match.start():
                raise ValueError(
                    f"scanner {self.scanner_id!r} produced an unnamed or empty token at {match.start()}"
                )
            out.append(ScanToken(kind=kind, start=match.start(), end=match.end()))
        return tuple(out)


def compile_scanner_regex(pattern: str, flags: int = 0, *, scanner_id: str) -> Scanner:
    """Compile a scanner regex: an alternation of named groups, each group one token kind."""
    rx = _compile_checked(pattern, flags, kind="scanner", regex_id=scanner_id)
    if not _is_named_group_alternation(_parse_sre(pattern, flags), rx):
        raise ValueError(
            f"scanner regex {scanner_id!r}: every top-level alternative must be one named group: {pattern!r}"
        )
    return Scanner(rx, scanner_id)


class LiteralPolicy(Enum):
    """How many occurrences of a literal a locator accepts."""

    UNIQUE = "unique"
    """Exactly one occurrence; none or several is a miss the caller must report."""
    EACH = "each"
    """Every non-overlapping occurrence, left to right; none is a miss."""


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LiteralLocation:
    """Where a literal occurs in a text, and whether that satisfies the locator's policy."""

    needle: str
    policy: LiteralPolicy
    occurrences: tuple[tuple[int, int], ...]

    @property
    def satisfied(self) -> bool:
        if self.policy is LiteralPolicy.UNIQUE:
            return len(self.occurrences) == 1
        return len(self.occurrences) > 0


class LiteralLocator:
    """Finds an exact literal inside an already-resolved text, under a uniqueness policy."""

    __slots__ = ("needle", "policy")

    def __init__(self, needle: str, policy: LiteralPolicy) -> None:
        self.needle = needle
        self.policy = policy

    @override
    def __repr__(self) -> str:
        return f"LiteralLocator({self.needle!r}, {self.policy.value})"

    def locate(self, text: str) -> LiteralLocation:
        occurrences: list[tuple[int, int]] = []
        start = text.find(self.needle)
        while start != -1:
            occurrences.append((start, start + len(self.needle)))
            start = text.find(self.needle, start + len(self.needle))
        return LiteralLocation(needle=self.needle, policy=self.policy, occurrences=tuple(occurrences))


def literal_locator(needle: str, policy: LiteralPolicy) -> LiteralLocator:
    """A locator for an exact literal (no regex): the replacement for ``re.search(re.escape(...))``."""
    if type(needle) is not str or not needle:
        raise ValueError("literal_locator needs a non-empty literal")
    if not isinstance(policy, LiteralPolicy):
        raise TypeError("literal_locator policy must be a LiteralPolicy")
    return LiteralLocator(needle, policy)


# ---------------------------------------------------------------------------
# Self-validation guardrail (NOT proof of soundness — the AST analysis is proof)
# ---------------------------------------------------------------------------


def assert_prefilter_no_false_negatives(
    pattern: str,
    flags: int = 0,
    *,
    samples: list[str],
) -> None:
    """Assert that the prefilter introduces no false negatives on the given samples.

    For each sample string, if the bare regex matches but the wrapped pattern
    does not, raise AssertionError.

    This is a guardrail test — the soundness guarantee comes from the AST
    derivation rules in ``build_regex_prefilter``, not from this function.
    Use in CI test suites with representative and adversarial sample sets.

    Args:
        pattern: Regex pattern to test.
        flags: Optional ``re`` flags.
        samples: List of strings to test against.

    Raises:
        AssertionError: If any sample triggers a false negative.
        ValueError: If ``lawvm_regex_risks`` detects backtracking risks.
    """
    bare = re.compile(pattern, flags)
    plan = build_regex_prefilter(pattern, flags)
    if plan is None:
        # No plan — prefilter is a pass-through; no false negatives possible.
        return
    wrapped = PrefilteredPattern(bare, plan)
    for s in samples:
        bare_match = bare.search(s)
        wrapped_match = wrapped.search(s)
        if bare_match is not None and wrapped_match is None:
            raise AssertionError(
                f"prefilter false negative on {pattern!r}:\n"
                f"  sample:  {s!r}\n"
                f"  plan:    {plan!r}\n"
                f"  bare matched at {bare_match.span()}"
            )


# ---------------------------------------------------------------------------
# Module-level CATEGORY → frozenset[int] mapping (ASCII approximation).
#
# Populated lazily at first use via _build_category_char_sets().
# Keys are the CATEGORY_* constants from re._constants (NamedIntConstant).
# _CATEGORY_CHAR_SETS values are frozensets of ASCII code-points the category
# matches; NOT-* variants map to None (too broad to enumerate).
# _CATEGORY_TESTERS maps each positive category to a compiled Unicode regex that
# matches exactly one char of that category, so the overlap test can decide
# membership of a specific non-ASCII char precisely (\\d does NOT match ``ä``;
# \\w does) instead of conservatively assuming every non-ASCII char overlaps.
# ---------------------------------------------------------------------------
_CATEGORY_CHAR_SETS: dict[_SreCategoryConstant, frozenset[int] | None] = {}
_CATEGORY_TESTERS: dict[_SreCategoryConstant, re.Pattern[str] | None] = {}
_CATEGORY_SETS_BUILT = False


def _build_category_char_sets() -> None:
    """Populate _CATEGORY_CHAR_SETS / _CATEGORY_TESTERS on first call.  Idempotent."""
    global _CATEGORY_SETS_BUILT
    if _CATEGORY_SETS_BUILT:
        return

    # ASCII digit set: 0-9
    _digits = frozenset(range(ord("0"), ord("9") + 1))
    # ASCII space set: space, tab, newline, carriage-return, vertical-tab, form-feed
    _spaces = frozenset(ord(c) for c in " \t\n\r\x0b\x0c")
    # ASCII word set: a-z, A-Z, 0-9, _
    _word = frozenset(
        set(range(ord("a"), ord("z") + 1))
        | set(range(ord("A"), ord("Z") + 1))
        | set(range(ord("0"), ord("9") + 1))
        | {ord("_")}
    )
    # Linebreak set: \n and \r
    _linebreak = frozenset({ord("\n"), ord("\r")})

    # Unicode membership testers: match exactly one char of the category.
    _t_word = re.compile(r"\w")
    _t_digit = re.compile(r"\d")
    _t_space = re.compile(r"\s")
    _t_linebreak = re.compile("[\n\r\x0b\x0c\x1c\x1d\x1e\x85  ]")

    def _sre_category_constant(name: str) -> _SreCategoryConstant | None:
        if name == "CATEGORY_DIGIT":
            try:
                return _sre_constants.CATEGORY_DIGIT
            except AttributeError:
                return None
        if name == "CATEGORY_UNI_DIGIT":
            try:
                return _sre_constants.CATEGORY_UNI_DIGIT
            except AttributeError:
                return None
        if name == "CATEGORY_SPACE":
            try:
                return _sre_constants.CATEGORY_SPACE
            except AttributeError:
                return None
        if name == "CATEGORY_UNI_SPACE":
            try:
                return _sre_constants.CATEGORY_UNI_SPACE
            except AttributeError:
                return None
        if name == "CATEGORY_WORD":
            try:
                return _sre_constants.CATEGORY_WORD
            except AttributeError:
                return None
        if name == "CATEGORY_UNI_WORD":
            try:
                return _sre_constants.CATEGORY_UNI_WORD
            except AttributeError:
                return None
        if name == "CATEGORY_LOC_WORD":
            try:
                return _sre_constants.CATEGORY_LOC_WORD
            except AttributeError:
                return None
        if name == "CATEGORY_LINEBREAK":
            try:
                return _sre_constants.CATEGORY_LINEBREAK
            except AttributeError:
                return None
        if name == "CATEGORY_UNI_LINEBREAK":
            try:
                return _sre_constants.CATEGORY_UNI_LINEBREAK
            except AttributeError:
                return None
        if name == "CATEGORY_NOT_DIGIT":
            try:
                return _sre_constants.CATEGORY_NOT_DIGIT
            except AttributeError:
                return None
        if name == "CATEGORY_UNI_NOT_DIGIT":
            try:
                return _sre_constants.CATEGORY_UNI_NOT_DIGIT
            except AttributeError:
                return None
        if name == "CATEGORY_NOT_SPACE":
            try:
                return _sre_constants.CATEGORY_NOT_SPACE
            except AttributeError:
                return None
        if name == "CATEGORY_UNI_NOT_SPACE":
            try:
                return _sre_constants.CATEGORY_UNI_NOT_SPACE
            except AttributeError:
                return None
        if name == "CATEGORY_NOT_WORD":
            try:
                return _sre_constants.CATEGORY_NOT_WORD
            except AttributeError:
                return None
        if name == "CATEGORY_UNI_NOT_WORD":
            try:
                return _sre_constants.CATEGORY_UNI_NOT_WORD
            except AttributeError:
                return None
        if name == "CATEGORY_LOC_NOT_WORD":
            try:
                return _sre_constants.CATEGORY_LOC_NOT_WORD
            except AttributeError:
                return None
        if name == "CATEGORY_NOT_LINEBREAK":
            try:
                return _sre_constants.CATEGORY_NOT_LINEBREAK
            except AttributeError:
                return None
        if name == "CATEGORY_UNI_NOT_LINEBREAK":
            try:
                return _sre_constants.CATEGORY_UNI_NOT_LINEBREAK
            except AttributeError:
                return None
        return None

    pairs: list[tuple[str, frozenset[int] | None, re.Pattern[str] | None]] = [
        # Positive sets (ascii charset, unicode membership tester)
        ("CATEGORY_DIGIT", _digits, _t_digit),
        ("CATEGORY_UNI_DIGIT", _digits, _t_digit),
        ("CATEGORY_SPACE", _spaces, _t_space),
        ("CATEGORY_UNI_SPACE", _spaces, _t_space),
        ("CATEGORY_WORD", _word, _t_word),
        ("CATEGORY_UNI_WORD", _word, _t_word),
        ("CATEGORY_LOC_WORD", _word, _t_word),
        ("CATEGORY_LINEBREAK", _linebreak, _t_linebreak),
        ("CATEGORY_UNI_LINEBREAK", _linebreak, _t_linebreak),
        # NOT-* variants: too broad — leave as None (conservative)
        ("CATEGORY_NOT_DIGIT", None, None),
        ("CATEGORY_UNI_NOT_DIGIT", None, None),
        ("CATEGORY_NOT_SPACE", None, None),
        ("CATEGORY_UNI_NOT_SPACE", None, None),
        ("CATEGORY_NOT_WORD", None, None),
        ("CATEGORY_UNI_NOT_WORD", None, None),
        ("CATEGORY_LOC_NOT_WORD", None, None),
        ("CATEGORY_NOT_LINEBREAK", None, None),
        ("CATEGORY_UNI_NOT_LINEBREAK", None, None),
    ]
    for name, charset, tester in pairs:
        const = _sre_category_constant(name)
        if const is not None:
            _CATEGORY_CHAR_SETS[const] = charset
            _CATEGORY_TESTERS[const] = tester

    _CATEGORY_SETS_BUILT = True


def _case_expand(chars: set[int], flags: int) -> set[int]:
    """Under IGNORECASE, widen a char set to include its case variants.

    Sound for the overlap test: adding more code-points can only make two sets
    *more* likely to be judged overlapping (a conservative direction in a safety
    gate).  Handles ASCII and simple single-char Unicode folds; multi-char folds
    (e.g. ``ß`` → ``ss``) are skipped, which is safe for first-char analysis.
    """
    if not (flags & re.IGNORECASE):
        return set(chars)
    out = set(chars)
    for c in chars:
        ch = chr(c)
        for variant in (ch.lower(), ch.upper()):
            if len(variant) == 1:
                out.add(ord(variant))
    return out


def _resolve_category(const: int, flags: int) -> tuple[set[int] | None, re.Pattern[str] | None]:
    """Resolve a CATEGORY constant to (ascii_charset, unicode_membership_tester).

    The ASCII charset is the slice of the category within ASCII.  Without
    ``re.ASCII`` the real (Unicode) membership is larger — ``\\w`` matches ``ä``,
    ``\\d`` matches non-ASCII digits — so the second element is a tester that
    decides whether a *specific* non-ASCII char belongs to the category.  The
    overlap test uses it to flag ``\\w`` vs ``[ä]`` while leaving ``\\d`` vs
    ``[ä]`` (a digit class vs a letter) correctly disjoint.  Under ``re.ASCII``
    the ASCII set is exact, so the tester is ``None``.
    """
    _build_category_char_sets()
    cs = _CATEGORY_CHAR_SETS.get(const)
    if cs is None:
        return None, None
    tester = None if (flags & re.ASCII) else _CATEGORY_TESTERS.get(const)
    return set(cs), tester


def regex_risks(pattern: str, flags: int = 0) -> list[str]:
    """Detect nested/nullable/ambiguous backtracking risks in a regex pattern.

    Returns a sorted list of human-readable risk descriptions, or ``[]`` if the
    pattern is clean.  Checks:

    - nested backtracking quantifiers (e.g. ``(a+)+``)
    - repeated subpattern that can match empty (e.g. ``(a?)+``)
    - ambiguous alternation inside unbounded repeat (e.g. ``(a|ab)*``)
    - backreferences or conditional groups

    Source: adversarial regex-safety draft, 2026-05-29.
    """
    MAXREPEAT = _sre_opcode(_sre.MAXREPEAT)
    MAX_REPEAT = _sre_opcode(_sre.MAX_REPEAT)
    MIN_REPEAT = _sre_opcode(_sre.MIN_REPEAT)
    SUBPATTERN = _sre_opcode(_sre.SUBPATTERN)
    BRANCH = _sre_opcode(_sre.BRANCH)
    ASSERT = _sre_opcode(_sre.ASSERT)
    ASSERT_NOT = _sre_opcode(_sre.ASSERT_NOT)
    AT = _sre_opcode(_sre.AT)
    LITERAL = _sre_opcode(_sre.LITERAL)
    NOT_LITERAL = _sre_opcode(_sre.NOT_LITERAL)
    IN = _sre_opcode(_sre.IN)
    ANY = _sre_opcode(_sre.ANY)
    RANGE = _sre_opcode(_sre.RANGE)
    CATEGORY = _sre_opcode(_sre.CATEGORY)
    GROUPREF = _sre_opcode(_sre.GROUPREF)
    GROUPREF_EXISTS = _sre_opcode(_sre.GROUPREF_EXISTS)

    BACKTRACKING_REPEATS = {MAX_REPEAT, MIN_REPEAT}
    ALL_REPEATS = set(BACKTRACKING_REPEATS)
    if _POSSESSIVE_REPEAT is not None:
        ALL_REPEATS.add(_POSSESSIVE_REPEAT)

    def _collect_walk(sub: _SreWalkable, tokens: list[_SreToken]) -> None:
        for op, arg in _subpattern_data(sub):
            tokens.append((op, arg))
            if op == SUBPATTERN:
                _collect_walk(_arg_subpattern(arg)[3], tokens)
            elif op == BRANCH:
                for branch in _arg_branch(arg)[1]:
                    _collect_walk(branch, tokens)
            elif op in ALL_REPEATS:
                _collect_walk(_arg_repeat(arg)[2], tokens)
            elif op == _ATOMIC_GROUP:
                _collect_walk(_arg_walkable(arg), tokens)
            elif op in (ASSERT, ASSERT_NOT):
                _collect_walk(_arg_assert(arg)[1], tokens)
            elif op == GROUPREF_EXISTS:
                _g, yes_b, no_b = _arg_groupref_exists(arg)
                _collect_walk(yes_b, tokens)
                if no_b is not None:
                    _collect_walk(no_b, tokens)

    def _walk(sub: _SreWalkable) -> list[_SreToken]:
        tokens: list[_SreToken] = []
        _collect_walk(sub, tokens)
        return tokens

    def _nullable(sub: _SreWalkable) -> bool:
        for op, arg in _subpattern_data(sub):
            if op == AT:
                continue
            if op == SUBPATTERN:
                if not _nullable(_arg_subpattern(arg)[3]):
                    return False
            elif op == BRANCH:
                if not any(_nullable(branch) for branch in _arg_branch(arg)[1]):
                    return False
            elif op in ALL_REPEATS:
                min_, _max, body = _arg_repeat(arg)
                if min_ == 0:
                    continue
                if not _nullable(body):
                    return False
            elif op in (ASSERT, ASSERT_NOT):
                continue
            elif op == GROUPREF_EXISTS:
                _g, yes_b, no_b = _arg_groupref_exists(arg)
                yes = _nullable(yes_b)
                no = True if no_b is None else _nullable(no_b)
                if not (yes or no):
                    return False
            else:
                return False
        return True

    def _has_backtracking_repeat(sub: _SreWalkable) -> bool:
        # Do NOT descend into ATOMIC_GROUP: an atomic group discards its inner
        # backtracking points, so (?>a+)+ is not a nested-backtracking risk.
        tokens: list[_SreToken] = []

        def _collect_walk_no_atomic(s: _SreWalkable) -> None:
            for op, arg in _subpattern_data(s):
                if op == _ATOMIC_GROUP:
                    continue
                tokens.append((op, arg))
                if op == SUBPATTERN:
                    _collect_walk_no_atomic(_arg_subpattern(arg)[3])
                elif op == BRANCH:
                    for branch in _arg_branch(arg)[1]:
                        _collect_walk_no_atomic(branch)
                elif op in ALL_REPEATS:
                    _collect_walk_no_atomic(_arg_repeat(arg)[2])
                elif op in (ASSERT, ASSERT_NOT):
                    _collect_walk_no_atomic(_arg_assert(arg)[1])
                elif op == GROUPREF_EXISTS:
                    _g, yes_b, no_b = _arg_groupref_exists(arg)
                    _collect_walk_no_atomic(yes_b)
                    if no_b is not None:
                        _collect_walk_no_atomic(no_b)

        _collect_walk_no_atomic(sub)
        return any(op in BACKTRACKING_REPEATS for op, _ in tokens)

    def _first_chars(sub: _SreWalkable, cur_flags: int) -> _FirstCharsResult:
        """Return (nullable, charset_or_None, testers) — see adjacent_repeat_risks."""
        out: set[int] = set()
        testers: set[re.Pattern[str]] = set()
        for op, arg in _subpattern_data(sub):
            if op == AT or op in (ASSERT, ASSERT_NOT):
                continue
            if op == LITERAL:
                out.update(_case_expand({_arg_int(arg)}, cur_flags))
                return _FirstCharsResult(False, out, testers)
            if op in (NOT_LITERAL, ANY):
                return _FirstCharsResult(False, None, set())
            if op == CATEGORY:
                cat_chars, tester = _resolve_category(_arg_int(arg), cur_flags)
                if cat_chars is None:
                    return _FirstCharsResult(False, None, set())
                return _FirstCharsResult(
                    False,
                    cat_chars,
                    ({tester} if tester is not None else set()),
                )
            if op == IN:
                chars: set[int] = set()
                known = True
                in_testers: set[re.Pattern[str]] = set()
                for iop, iarg in _arg_in_items(arg):
                    if iop == LITERAL:
                        chars.update(_case_expand({_arg_int(iarg)}, cur_flags))
                    elif iop == RANGE:
                        lo, hi = _arg_range(iarg)
                        if hi - lo <= 256:
                            chars.update(_case_expand(set(range(lo, hi + 1)), cur_flags))
                        else:
                            known = False
                    elif iop == CATEGORY:
                        cat_chars, tester = _resolve_category(_arg_int(iarg), cur_flags)
                        if cat_chars is not None:
                            chars.update(cat_chars)
                            if tester is not None:
                                in_testers.add(tester)
                        else:
                            known = False
                    else:
                        known = False
                return _FirstCharsResult(False, (chars if known else None), in_testers)
            if op == SUBPATTERN:
                _g, add_f, del_f, child = _arg_subpattern(arg)
                n, s, t = _first_chars(child, (cur_flags | add_f) & ~del_f)
            elif op == BRANCH:
                nullable_any = False
                chars2: set[int] = set()
                known2 = True
                br_testers: set[re.Pattern[str]] = set()
                for branch in _arg_branch(arg)[1]:
                    bn, bs, bt = _first_chars(branch, cur_flags)
                    nullable_any = nullable_any or bn
                    if bs is None:
                        known2 = False
                    elif known2:
                        chars2.update(bs)
                        br_testers |= bt
                return _FirstCharsResult(
                    nullable_any,
                    (chars2 if known2 else None),
                    br_testers,
                )
            elif op in ALL_REPEATS:
                min_, _max, body = _arg_repeat(arg)
                n, s, t = _first_chars(body, cur_flags)
                return _FirstCharsResult((min_ == 0) or n, s, t)
            else:
                return _FirstCharsResult(True, None, set())
            if s is None:
                return _FirstCharsResult(n, None, set())
            out.update(s)
            testers |= t
            if not n:
                return _FirstCharsResult(False, out, testers)
        return _FirstCharsResult(True, out, testers)

    def _branch_overlap(
        seen: set[int],
        seen_testers: set[re.Pattern[str]],
        s: set[int],
        s_testers: set[re.Pattern[str]],
    ) -> bool:
        if seen & s:
            return True
        if any(t.match(chr(c)) for t in seen_testers for c in s if c > 127):
            return True
        if any(t.match(chr(c)) for t in s_testers for c in seen if c > 127):
            return True
        return False

    def ambiguous_branch_inside_repeat(sub: _SreWalkable, cur_flags: int) -> bool:
        for op, arg in _walk(sub):
            if op == BRANCH:
                seen: set[int] = set()
                seen_testers: set[re.Pattern[str]] = set()
                for branch in _arg_branch(arg)[1]:
                    _n, s, t = _first_chars(branch, cur_flags)
                    if _n or s is None or _branch_overlap(seen, seen_testers, s, t):
                        return True
                    seen |= s
                    seen_testers |= t
        return False

    tree = _parse_sre(pattern, flags)
    eff_flags = tree.state.flags
    risks: list[str] = []

    for op, arg in _walk(tree):
        if op in (GROUPREF, GROUPREF_EXISTS):
            risks.append("uses backreferences or conditional groups")
        if op in BACKTRACKING_REPEATS:
            _min, max_, body = _arg_repeat(arg)
            if _nullable(body):
                risks.append("repeats a subpattern that can match empty")
            if _has_backtracking_repeat(body):
                risks.append("has nested backtracking quantifiers")
            if max_ == MAXREPEAT and ambiguous_branch_inside_repeat(body, eff_flags):
                risks.append("has ambiguous alternation inside an unbounded repeat")

    return sorted(set(risks))


def adjacent_repeat_risks(pattern: str, flags: int = 0) -> list[str]:
    """Detect adjacent variable backtracking repeats with overlapping first-char sets.

    This catches the LawVM-specific bug class: patterns like ``.+.+``,
    ``(?:.+)(?:.+)``, ``[a-z]+[a-z]+``, etc. where two variable backtracking
    repeats — adjacent, or separated only by nullable material like ``a+\\s*a+``
    — can consume the same characters, causing catastrophic backtracking.

    First-char analysis is flag-aware:

    - Under ``IGNORECASE`` literal/range char sets are widened to their case
      variants, so ``[a-z]+[A-Z]+`` and ``a+A+`` are correctly flagged.
    - CATEGORY escapes (``\\d``, ``\\w``, ``\\s``) resolve to ASCII sets.  Under
      Unicode semantics (no ``re.ASCII``) that set under-approximates the real
      membership, so a category is treated as overlapping when the *other*
      operand carries a non-ASCII char (the ``\\w`` vs ``[ä]`` case).  Category
      sets still distinguish genuinely-disjoint pairs like ``\\d``/``\\s``.

    Conservative direction: unknown first-char sets (``.``, ``\\D``, negated
    classes) are treated as overlapping.  False positives are acceptable in the
    gate; false negatives are not.

    Source: adversarial regex-safety draft, 2026-05-29; soundness hardening 2026-05-30.
    """
    MAXREPEAT = _sre_opcode(_sre.MAXREPEAT)
    BACKTRACKING_REPEAT = {_sre_opcode(_sre.MAX_REPEAT), _sre_opcode(_sre.MIN_REPEAT)}

    ALL_REPEAT = set(BACKTRACKING_REPEAT)
    if _POSSESSIVE_REPEAT is not None:
        ALL_REPEAT.add(_POSSESSIVE_REPEAT)

    def _first_chars(sub: _SreWalkable, cur_flags: int) -> _FirstCharsResult:
        """Return (nullable, charset_or_None, testers).

        ``testers`` is a set of Unicode membership testers for any categories in
        the charset; the charset holds only the ASCII slice, so a tester decides
        whether a specific non-ASCII char belongs (\\w matches ``ä``, \\d does not).
        """
        out: set[int] = set()
        testers: set[re.Pattern[str]] = set()
        for op, arg in _subpattern_data(sub):
            if op in (
                _sre_opcode(_sre.AT),
                _sre_opcode(_sre.ASSERT),
                _sre_opcode(_sre.ASSERT_NOT),
            ):
                continue
            if op == _sre_opcode(_sre.LITERAL):
                out.update(_case_expand({_arg_int(arg)}, cur_flags))
                return _FirstCharsResult(False, out, testers)
            if op in (_sre_opcode(_sre.NOT_LITERAL), _sre_opcode(_sre.ANY)) or (
                _ANY_ALL is not None and op == _ANY_ALL
            ):
                return _FirstCharsResult(False, None, set())
            if op == _sre_opcode(_sre.CATEGORY):
                cat_chars, tester = _resolve_category(_arg_int(arg), cur_flags)
                if cat_chars is None:
                    return _FirstCharsResult(False, None, set())
                return _FirstCharsResult(
                    False,
                    cat_chars,
                    ({tester} if tester is not None else set()),
                )
            if op == _sre_opcode(_sre.IN):
                chars: set[int] = set()
                known = True
                in_testers: set[re.Pattern[str]] = set()
                for iop, iarg in _arg_in_items(arg):
                    if iop == _sre_opcode(_sre.NEGATE):
                        return _FirstCharsResult(False, None, set())
                    if iop == _sre_opcode(_sre.LITERAL):
                        chars.update(_case_expand({_arg_int(iarg)}, cur_flags))
                    elif iop == _sre_opcode(_sre.RANGE):
                        lo, hi = _arg_range(iarg)
                        if hi - lo > 512:
                            known = False
                        else:
                            chars.update(_case_expand(set(range(lo, hi + 1)), cur_flags))
                    elif iop == _sre_opcode(_sre.CATEGORY):
                        cat_chars, tester = _resolve_category(_arg_int(iarg), cur_flags)
                        if cat_chars is not None:
                            chars.update(cat_chars)
                            if tester is not None:
                                in_testers.add(tester)
                        else:
                            known = False
                    else:
                        known = False
                return _FirstCharsResult(False, (chars if known else None), in_testers)
            if op == _sre_opcode(_sre.SUBPATTERN):
                _g, add_f, del_f, child = _arg_subpattern(arg)
                nullable, chars2, t2 = _first_chars(child, (cur_flags | add_f) & ~del_f)
            elif op == _sre_opcode(_sre.BRANCH):
                nullable_any = False
                chars3: set[int] = set()
                br_testers: set[re.Pattern[str]] = set()
                for branch in _arg_branch(arg)[1]:
                    b_nullable, b_chars, b_testers = _first_chars(branch, cur_flags)
                    nullable_any = nullable_any or b_nullable
                    if b_chars is None:
                        return _FirstCharsResult(nullable_any, None, set())
                    chars3.update(b_chars)
                    br_testers |= b_testers
                return _FirstCharsResult(nullable_any, chars3, br_testers)
            elif op in ALL_REPEAT:
                lo, _hi, body = _arg_repeat(arg)
                nullable, chars2, t2 = _first_chars(body, cur_flags)
                return _FirstCharsResult((lo == 0) or nullable, chars2, t2)
            elif _ATOMIC_GROUP is not None and op == _ATOMIC_GROUP:
                nullable, chars2, t2 = _first_chars(_arg_walkable(arg), cur_flags)
            else:
                return _FirstCharsResult(False, None, set())
            if chars2 is None:
                return _FirstCharsResult(nullable, None, set())
            out.update(chars2)
            testers |= t2
            if not nullable:
                return _FirstCharsResult(False, out, testers)
        return _FirstCharsResult(True, out, testers)

    def _flatten_concat(sub: _SreWalkable, cur_flags: int) -> list[tuple[int, _SreArg, int]]:
        """Flatten bare subpatterns into a token list, carrying effective flags.

        Carrying per-token flags is what lets ``(?i:a+)A+`` resolve each repeat
        under the flags actually in force at that position.
        """
        flat: list[tuple[int, _SreArg, int]] = []
        for op, arg in _subpattern_data(sub):
            if op == _sre_opcode(_sre.SUBPATTERN):
                _g, add_f, del_f, child = _arg_subpattern(arg)
                flat.extend(_flatten_concat(child, (cur_flags | add_f) & ~del_f))
            else:
                flat.append((op, arg, cur_flags))
        return flat

    def _is_zero_width(tok: tuple[int, _SreArg, int]) -> bool:
        return tok[0] in (
            _sre_opcode(_sre.AT),
            _sre_opcode(_sre.ASSERT),
            _sre_opcode(_sre.ASSERT_NOT),
        )

    def _nullable_token(tok: tuple[int, _SreArg, int]) -> bool:
        """Conservatively, only ``lo == 0`` repeats can match empty.

        Returning False for anything else stops the look-ahead at the first
        token that must consume input, which avoids excess false positives.
        """
        op, arg, _flags = tok
        return op in ALL_REPEAT and _arg_repeat(arg)[0] == 0

    def _repeat_sig(tok: tuple[int, _SreArg, int]) -> _RepeatSig | None:
        op, arg, tflags = tok
        if op not in BACKTRACKING_REPEAT:
            return None
        lo, hi, body = _arg_repeat(arg)
        if lo == hi:
            return None
        _nullable, chars, testers = _first_chars(body, tflags)
        return {"lo": lo, "hi": hi, "first": chars, "testers": testers}

    def _overlaps(a: _RepeatSig, b: _RepeatSig) -> bool:
        ca, cb = a["first"], b["first"]
        if ca is None or cb is None:
            return True
        if ca & cb:
            return True
        # ASCII intersection is exact; a Unicode category can additionally
        # overlap the other operand outside ASCII iff some non-ASCII char there
        # actually belongs to the category (the \\w vs [ä] case, but not \\d).
        if any(t.match(chr(c)) for t in a["testers"] for c in cb if c > 127):
            return True
        if any(t.match(chr(c)) for t in b["testers"] for c in ca if c > 127):
            return True
        return False

    tree = _parse_sre(pattern, flags)
    risks: list[str] = []

    def _scan(sub: _SreWalkable, cur_flags: int, where: str = "$") -> None:
        flat = [tok for tok in _flatten_concat(sub, cur_flags) if not _is_zero_width(tok)]
        n = len(flat)
        for i in range(n):
            lsig = _repeat_sig(flat[i])
            if not lsig:
                continue
            # Look ahead across nullable tokens: an intervening repeat that can
            # match empty (\\s*, ,?) still leaves the two variable repeats sharing
            # a split boundary, so a+\\s*a+ is the same bug as a+a+.
            k = i + 1
            while k < n:
                rtok = flat[k]
                rsig = _repeat_sig(rtok)
                if rsig and (lsig["hi"] == MAXREPEAT or rsig["hi"] == MAXREPEAT) and _overlaps(lsig, rsig):
                    risks.append(
                        f"{where}: adjacent variable backtracking repeats at items {i},{k} have overlapping starts"
                    )
                    break
                if not _nullable_token(rtok):
                    break
                k += 1
        for idx, (op, arg) in enumerate(_subpattern_data(sub)):
            child_where = f"{where}/{idx}:{op}"
            if op == _sre_opcode(_sre.SUBPATTERN):
                _g, add_f, del_f, child = _arg_subpattern(arg)
                _scan(child, (cur_flags | add_f) & ~del_f, child_where)
            elif op == _sre_opcode(_sre.BRANCH):
                for bidx, branch in enumerate(_arg_branch(arg)[1]):
                    _scan(branch, cur_flags, f"{child_where}|{bidx}")
            elif op in ALL_REPEAT:
                _scan(_arg_repeat(arg)[2], cur_flags, child_where)
            elif _ATOMIC_GROUP is not None and op == _ATOMIC_GROUP:
                _scan(_arg_walkable(arg), cur_flags, child_where)
            elif op in (_sre_opcode(_sre.ASSERT), _sre_opcode(_sre.ASSERT_NOT)):
                _scan(_arg_assert(arg)[1], cur_flags, child_where)

    _scan(tree, tree.state.flags)
    return sorted(set(risks))


def lawvm_regex_risks(pattern: str, flags: int = 0) -> list[str]:
    """Combined check: ``regex_risks()`` + ``adjacent_repeat_risks()``.

    Returns a sorted, deduplicated list of risk strings.  Returns ``[]`` if the
    pattern passes both checks.

    This is the primary public API for the CI gate.
    """
    risks = []
    risks.extend(regex_risks(pattern, flags))
    risks.extend(adjacent_repeat_risks(pattern, flags))
    return sorted(set(risks))
