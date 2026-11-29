"""Canonical soft/discretionary hyphen fold for reading-layer text.

Joins words split by a discretionary/soft hyphen at a line break while
preserving real compound hyphens (elliptical, identical-vowel, proper/acronym
seams). Owned in ``core`` so encoding-fold and FI semantic readers reuse one
policy without importing the ingest PDF boundary adapter.

The discretionary glyph set includes pypdfium2's U+FFFE fallback for this
corpus's soft hyphen at a line break; that is a reading-layer encoding fact,
not PDF I/O.
"""

from dataclasses import dataclass

from lawvm.core.regex_safety import compile_classifier_regex

# Discretionary hyphenation points from PDF text extraction, in extraction order:
# U+FFFE is pypdfium2's fallback glyph for this corpus's soft/discretionary hyphen
# at a line break; U+00AD is the SOFT HYPHEN proper. Both are TYPOGRAPHY (an
# invisible "the word may break here") with NO legal meaning — for the canonical
# IR text we normalize to the joined word. We drop ``<hyphen>\n`` (a real line-wrap
# break, joining across it) and a bare ``<hyphen>`` (extractor emitted it inline).
DISCRETIONARY_HYPHENS = ("￾", "­")

# The soft/discretionary glyph pypdfium2 emits at a line break for THIS corpus. It
# is AMBIGUOUS: the SAME glyph stands for a genuine soft break (``kriisinrat<FFFE>
# kaisusta`` → ``kriisinratkaisusta``) AND for a REAL compound hyphen that merely
# fell at the line break (``ETA<FFFE>sopimus`` for ``ETA-sopimus``; ``Avio<FFFE>tai``
# for ``Avio- tai``). ``dehyphenate`` discriminates the two below.
_DISCRETIONARY_GLYPH = "￾"  # U+FFFE
_SOFT_HYPHEN = "­"  # U+00AD


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CompoundSeamLexicon:
    """Words and repeated vowels that preserve a compound hyphen at a line break."""

    conjunctions: frozenset[str] = frozenset()
    vowels: frozenset[str] = frozenset()


EMPTY_COMPOUND_SEAMS = CompoundSeamLexicon()


# Any word immediately before a REAL hyphen-minus anywhere in the text. Used to
# CORROBORATE an elliptical left-member: "sosiaali-" recurs with a real hyphen in a
# document that writes "sosiaali- ja terveys...", whereas an agent-noun fragment
# ("puheenjohta" of "puheenjohtaja") never does. Single ``\w+`` quantifier — flat.
_REAL_HYPHEN_LEFT_RE = compile_classifier_regex(
    r"(\w+)-",
    classifier_id="core.dehyphenate.real_hyphen_left",
)


def _trailing_word(out: list[str]) -> str:
    """The trailing alphanumeric run already emitted (the hyphen's left-member)."""
    chars: list[str] = []
    for ch in reversed(out):
        if len(ch) == 1 and ch.isalnum():
            chars.append(ch)
        else:
            break
    chars.reverse()
    return "".join(chars)


def _hyphen_break_repl(
    preword: str, prechar: str, text: str, post_start: int,
    lefts: set[str], lexicon: CompoundSeamLexicon,
) -> str:
    """Decide what a line-break hyphen becomes: fuse ("") / keep ("-") / elliptical ("- ").

    Given the word ``preword`` (and its last char ``prechar``) BEFORE the hyphen and the
    text starting at ``post_start`` AFTER the consumed line break, return the
    replacement text for the hyphen glyph itself. Precision-first (a genuine soft break is
    the default fuse; a real compound hyphen is preserved only on a defensible signal):

      (a) ELLIPTICAL compound — hyphen + a bare conjunction whose left-member is
          corroborated by a REAL hyphen elsewhere in the document. Keep the hyphen AND a
          space ("- "), unless ``post`` already opens with whitespace (avoid a double gap).
      (b) LEXICAL compound, IDENTICAL-VOWEL seam ("laina-aika", "kauppa-alus"): a long
          vowel is never split for hyphenation, so a repeated vowel across the break is a
          compound seam. Keep the hyphen ("-").
      (c) PROPER-noun / ACRONYM / NUMERIC seam ("ETA-sopimus", "Saudi-Arabia",
          "40-vuotias"): an uppercase/digit at the seam, or an all-caps / digit-tailed
          left-member. Keep the hyphen ("-").

    Otherwise a genuine soft/discretionary break → fuse ("").
    """
    postchar = text[post_start:post_start + 1]
    # (a) elliptical compound, corroborated left-member (guards "-ja" partitive/agent endings).
    if lexicon.conjunctions and len(preword) >= 3 and preword.lower() in lefts:
        start = post_start
        while start < len(text) and text[start].isspace():
            start += 1
        for word in lexicon.conjunctions:
            end = start + len(word)
            if word and text.startswith(word, start) and (end == len(text) or text[end].isspace()):
                return "-" if postchar.isspace() else "- "
    # (b) identical-vowel compound seam.
    if prechar.lower() in lexicon.vowels and prechar.lower() == postchar.lower():
        return "-"
    # (c) proper-noun / acronym / numeric seam.
    if (
        postchar.isupper()
        or postchar.isdigit()
        or (len(preword) >= 2 and preword.isupper())
        or preword[-1:].isdigit()
    ):
        return "-"
    return ""


def dehyphenate(text: str, lexicon: CompoundSeamLexicon = EMPTY_COMPOUND_SEAMS) -> str:
    """Join words split by a discretionary/soft hyphen at a line break — preserving REAL ones.

    ``kriisinrat\\ufffekaisusta`` → ``kriisinratkaisusta`` (genuine soft break, fused). The
    U+FFFE glyph pypdfium2 emits at a line break is AMBIGUOUS, though: it also stands for a
    real compound hyphen that fell at the break, so an unconditional fuse corrupts content
    (``ETA-sopimus`` → ``ETAsopimus``, ``sosiaali- ja`` → ``sosiaalija``). We therefore
    fuse only a genuine soft break and PRESERVE a real compound hyphen — elliptical
    (``sosiaali- ja``), identical-vowel (``kauppa-alusluettelo``), and proper/acronym
    (``ETA-sopimus``) seams — via :func:`_hyphen_break_repl`. U+00AD SOFT HYPHEN is
    definitionally discretionary → always fused. A real hyphen NOT at a line break
    (mid-line ``EU-jäsenvaltio``, a range ``5-10``) is legal content, never touched.
    """
    if not text:
        return text
    # U+00AD is discretionary by definition → fuse (drop it and any line break it opens).
    if _SOFT_HYPHEN in text:
        text = (
            text.replace(_SOFT_HYPHEN + "\r\n", "")
            .replace(_SOFT_HYPHEN + "\n", "")
            .replace(_SOFT_HYPHEN, "")
        )
    # Nothing ambiguous to resolve (no discretionary glyph and no real hyphen-at-break).
    if _DISCRETIONARY_GLYPH not in text and "-\n" not in text and "-\r\n" not in text:
        return text
    # Corroboration alphabet: left-members that appear before a REAL hyphen anywhere.
    lefts = {m.group(1).lower() for m in _REAL_HYPHEN_LEFT_RE.finditer(text)}
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        is_glyph = ch == _DISCRETIONARY_GLYPH
        is_real_break = ch == "-" and (text[i + 1 : i + 2] == "\n" or text[i + 1 : i + 3] == "\r\n")
        if not (is_glyph or is_real_break):
            out.append(ch)
            i += 1
            continue
        # Advance past the hyphen glyph and the line break it consumed (\r\n / \n).
        j = i + 1
        if text[j : j + 2] == "\r\n":
            j += 2
        elif text[j : j + 1] == "\n":
            j += 1
        prechar = out[-1] if out else ""
        out.append(_hyphen_break_repl(_trailing_word(out), prechar, text, j, lefts, lexicon))
        i = j
    return "".join(out)
