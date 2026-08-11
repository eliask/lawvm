"""Typed recognition of named-row tails between Finnish targets.

The Finnish amendment grammar has a small, recurring residue after a structural
target, for example ``merkkiä 318 koskeva kohta`` or ``koodi 121``.  The
residue is not itself a structural address, but it must be consumed as a
bounded source-language construction so a following ``ja N §`` target remains
reachable.  Both parser lanes use this one recognizer; neither lane should
grow a slightly different token walk.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

from lawvm.finland.johtolause.lexicon import Token


class NamedRowResidueKind(Enum):
    """Source-language shape of one non-address named-row tail."""

    CODE = "code"
    DESCRIPTOR = "descriptor"


@dataclass(frozen=True, slots=True)
class NamedRowResidue:
    """A bounded named-row residue span in the canonical token stream."""

    start: int
    end: int
    kind: NamedRowResidueKind


_MAX_DESCRIPTOR_TOKENS = 32
_DESCRIPTOR_WORD_CATEGORIES = frozenset({"WORD", "NUM", "LETTER", "DASH"})
_DESCRIPTOR_JOINERS = frozenset({"CONJ", "COMMA"})


def _word_is_koskeva(token: Token) -> bool:
    """Recognize the Finnish ``koskeva`` modifier family lexically."""
    word = (token.lemma or token.text or "").casefold()
    return word.startswith("koske")


def find_named_row_residue(
    tokens: Sequence[Token], start: int
) -> NamedRowResidue | None:
    """Return a typed named-row tail beginning at *start*, if one is present.

    The descriptor arm is deliberately bounded and structural: it requires a
    content word, a ``koske-`` modifier, and a terminal ``KOHTA``.  It never
    scans across a section/chapter marker or an amendment verb, so an ordinary
    later target cannot be swallowed as residue.
    """
    if start < 0 or start >= len(tokens):
        return None

    residue_start = start
    if tokens[start].cat == "UUSI":
        # ``§:n M momenttiin`` is a valid structural host; insertion-specific
        # parsing may stop at the host and leave its ``uusi`` lead-in attached
        # to the named descriptor. Keep that lead-in inside the owned residue.
        start += 1
        if start >= len(tokens):
            return None

    first = tokens[start]
    if first.cat == "WORD" and (first.text or "").casefold() == "koodi":
        index = start + 1
        saw_code = False
        while index < len(tokens) and tokens[index].cat in {"NUM", "LETTER", "DASH"}:
            index += 1
            saw_code = True
        if saw_code:
            return NamedRowResidue(
                start=residue_start,
                end=index,
                kind=NamedRowResidueKind.CODE,
            )
        return None

    if first.cat != "WORD":
        return None

    index = start
    saw_word = False
    saw_koskeva = False
    limit = min(len(tokens), start + _MAX_DESCRIPTOR_TOKENS)
    while index < limit:
        token = tokens[index]
        if token.cat == "KOHTA":
            if saw_word and saw_koskeva:
                return NamedRowResidue(
                    start=residue_start,
                    end=index + 1,
                    kind=NamedRowResidueKind.DESCRIPTOR,
                )
            return None
        if token.cat == "WORD":
            saw_word = True
            saw_koskeva = saw_koskeva or _word_is_koskeva(token)
            index += 1
            continue
        if token.cat in _DESCRIPTOR_WORD_CATEGORIES - {"WORD"}:
            index += 1
            continue
        if token.cat in _DESCRIPTOR_JOINERS:
            next_index = index + 1
            if next_index < limit and tokens[next_index].cat in _DESCRIPTOR_WORD_CATEGORIES:
                index += 1
                continue
        # A structural marker, verb, sentinel, or arbitrary punctuation closes
        # the descriptor rather than becoming part of it.
        return None
    return None
