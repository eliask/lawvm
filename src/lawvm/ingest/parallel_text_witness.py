"""Cross-language PARALLEL-TEXT witness — a free, zero-shared-prior verifier.

Finland is officially bilingual: every statute and government proposal (HE) in
Finlex carries an official, INDEPENDENTLY-TYPESET Swedish version alongside the
Finnish one (``.../fin/main.xml`` ↔ ``.../swe/main.xml``;
``.../fin@/main.pdf`` ↔ ``.../swe@/main.pdf``). The two versions are produced by
different typesetters/translators from the same normative source, so they share
NO model, OCR engine, or reading prior.

That independence is the leverage. Prose WORDS legitimately differ between the
two languages and must NEVER be compared. But a set of *language-invariant*
tokens does not translate — it is copied verbatim into both versions:

  * statute CITATIONS ``num/year`` (e.g. ``(668/2013)`` / ``668/2013``),
  * monetary amounts / decimals / percentages,
  * (optionally) standalone integers, dates, and context-typed symbols.

A citation or amount that DIFFERS between the two independently-typeset reads is
therefore a candidate MISREAD in one of them — caught with zero shared prior.
This is exactly the confusability-kernel error (``l``/``1``, ``O``/``0``, digit
transposition) and the semantic-prior error that same-lineage witnesses
(re-running the same OCR / the same text layer, ``suspect_region`` lexical
implausibility, vision echo) cannot see, because those share the failing prior.

Position in the witness catalogue (this is a NEW witness — noted per
MEMORY "don't reinvent canonical capabilities"):

  * ``ingest.suspect_region`` — lexical implausibility of a SINGLE read (garble).
  * ``ingest.text_layer_repair`` — glyph-substitution repair of a SINGLE read.
  * ``fi_appendix_vision_*`` — an INDEPENDENT vision read of the SAME image.
  * ``core.op_equivalence`` — structural equivalence of two op streams.
  * **this module** — an INDEPENDENT-TYPESET, DIFFERENT-LANGUAGE read of the SAME
    normative content, cross-checked on language-invariant tokens ONLY.

Design contract:

  * PURE + text-in: this module never reads a farchive or a PDF. It consumes two
    already-read strings (whichever lane produced them — reuse the geom reading
    lane in the driver) and returns typed disagreements. The driver owns I/O.
  * ADDITIVE / opt-in: no production path imports this by default; the no-witness
    path is byte-identical. It emits a CANDIDATE (``ParallelTextDisagreement``),
    never a forced verdict — corroboration/adjudication happens downstream.
  * SET semantics, not multiset: a token present in one read and ABSENT from the
    other is the signal. Repetition counts legitimately differ (a statute cited
    three times in Finnish prose, twice in the Swedish) so counts are NOT
    compared — that keeps the false-positive rate near zero (measured: 295/300
    statute FI/SV pairs clean; the residual is legitimate cross-language citation
    RENDERING asymmetry, surfaced as candidates, not misreads).
  * JURISDICTION-PARAMETERISABLE: :class:`InvariantSpec` carries the compared
    kinds and the citation year window, so the same mechanism lifts to EU's 24
    language versions later (same ``num/year`` / CELEX grammar, a different
    ``InvariantSpec``) without touching this core.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import unicodedata
from collections.abc import Sequence

from lawvm.core.regex_safety import compile_classifier_regex

# ---------------------------------------------------------------------------
# Invariant token kinds
# ---------------------------------------------------------------------------

KIND_CITATION = "citation"
"""Statute citation ``num/year`` — the primary, validated invariant."""

KIND_DECIMAL = "decimal"
"""A decimal / monetary / percentage amount (``12,5`` / ``1500,00``)."""

KIND_INTEGER = "integer"
"""A standalone integer run. Noisier (page numbers, list ordinals) — opt-in."""

KIND_SYMBOL = "symbol"
"""A protected one-character symbol or formula/enumerator letter — opt-in."""

KIND_DATE = "date"
"""An ISO or dotted calendar date appearing in an expression."""

ALL_KINDS = (KIND_CITATION, KIND_DECIMAL, KIND_INTEGER, KIND_SYMBOL, KIND_DATE)

# Symbols whose presence is normally invariant in legal formula/threshold
# expressions.  Ordinary punctuation is deliberately excluded: translation
# and typesetting legitimately move commas, periods, and parentheses.
_PROTECTED_SYMBOLS = frozenset("±≤≥≈≠×÷∑√∞%€$£¥")
_FORMULA_NEIGHBOURS = frozenset("=<>≤≥≈≠+−-*/×÷±()[]{}")


# ---------------------------------------------------------------------------
# Extractors (module-scope compiled constants; each passes the regex safety gate)
# ---------------------------------------------------------------------------

# A statute citation ``num/year``, parentheses OPTIONAL. Parenthesisation is a
# legitimate cross-language / cross-typeset formatting difference (Finnish tends
# to wrap the citation in parens, Swedish often does not), so requiring the
# parens produced false positives — the num/year pair itself is the invariant.
# The lookbehind/lookahead reject a longer digit run or a chained ``a/b/c`` so we
# do not slice a fragment out of the middle of some other number.
_CITATION_RE = compile_classifier_regex(
    r"(?<![\d/])(\d{1,4})\s*/\s*(\d{2,4})(?![\d/])",
    classifier_id="ingest.parallel_text_witness.citation",
    enable_prefilter=False,
)

# A decimal / monetary / percentage amount: a digit run with an internal decimal
# separator (``,`` or ``.``). Grouped thousands (``1 500,00``) are normalised by
# stripping intra-number spaces before extraction (see ``_strip_group_spaces``),
# so this stays a simple, backtracking-free pattern.
_DECIMAL_RE = compile_classifier_regex(
    r"\d+[.,]\d+",
    classifier_id="ingest.parallel_text_witness.decimal",
    enable_prefilter=False,
)

# A standalone integer run.  Punctuation is allowed on either side (``1991,``
# and ``2024.`` are ordinary legal prose); the extraction branch below removes
# spans already owned by the citation/decimal/date recognizers instead of
# treating punctuation as part of integer identity.
_INTEGER_RE = compile_classifier_regex(
    r"(?<![\d/])\d+(?![\d/])",
    classifier_id="ingest.parallel_text_witness.integer",
    enable_prefilter=False,
)

# Intra-number digit-group separators (ASCII space, NBSP, narrow NBSP, thin
# space) collapsed before numeric extraction so ``1 500,00`` reads as one token.
_GROUP_SPACE_RE = compile_classifier_regex(
    r"(\d)[    ](\d\d\d)(?![\d])",
    classifier_id="ingest.parallel_text_witness.group_space",
    enable_prefilter=False,
)

_DATE_RE = compile_classifier_regex(
    r"(?<![\d.])(?:\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.\d{4})(?![\d.])",
    classifier_id="ingest.parallel_text_witness.date",
    enable_prefilter=False,
)


# ---------------------------------------------------------------------------
# Spec (jurisdiction-parameterisable)
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class InvariantSpec:
    """Which invariant kinds to cross-check, and the citation year window.

    Jurisdiction-parameterisable: the Finnish default compares citations only
    (the validated, near-zero-false-positive invariant); a caller may widen the
    compared kinds. ``min_year`` / ``max_year`` bound a 4-digit citation year so
    a stray ``1234/5678`` fragment is not read as a statute reference. Two-digit
    years are always accepted (canonicalised modulo 100).
    """

    name: str
    compare_kinds: tuple[str, ...] = (KIND_CITATION,)
    min_year: int = 1700
    max_year: int = 2099

    def __post_init__(self) -> None:
        bad = tuple(k for k in self.compare_kinds if k not in ALL_KINDS)
        if bad:
            raise ValueError(f"unknown invariant kind(s): {bad!r}")


# The default Finnish (fin↔swe) spec: citations only. Decimals/integers are
# available but off by default (noisier). EU (24 languages) would add its own
# ``InvariantSpec`` with the same citation grammar — no change to this core.
FINLEX_INVARIANT_SPEC = InvariantSpec(name="finlex_fi_sv")

# Symbols are a separate opt-in profile.  They are high-confidence only in the
# context-typed subset above; the ordinary citation profile remains unchanged.
# Keep this profile symbol-only so the viewer can make a quiet, narrowly scoped
# warning without duplicating the citation witness in the same row.
FINLEX_SYMBOL_INVARIANT_SPEC = InvariantSpec(
    name="finlex_fi_sv_symbols",
    compare_kinds=(KIND_SYMBOL,),
)

# The viewer's unobtrusive parallel-expression QA uses one broader, still
# set-based profile.  Citations, numbers, calendar dates, and protected
# formula/enumerator symbols are retained because they are high-impact drafting
# checks; ordinary prose remains out of scope, and one-letter symbols are
# admitted only by ``_symbol_tokens``'s formula/enumerator context rules.
FINLEX_VIEWER_INVARIANT_SPEC = InvariantSpec(
    name="finlex_fi_sv_viewer_invariants",
    compare_kinds=(KIND_CITATION, KIND_DECIMAL, KIND_INTEGER, KIND_SYMBOL, KIND_DATE),
)


# ---------------------------------------------------------------------------
# Typed disagreement
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class ParallelTextDisagreement:
    """One language-invariant token present in ONE read and absent from the other.

    A CANDIDATE misread, not a verdict: it names the token, which side carries
    it, and the raw surfaces as-read so triage can see the confusable digits
    without re-running. ``canonical`` is the normalised comparison key (e.g. a
    citation ``"668/13"`` with the year taken modulo 100); ``surfaces`` are the
    verbatim strings that produced it on the side that has it.
    """

    kind: str
    canonical: str
    present_in: str
    """The read-label (e.g. ``"fin"``) whose text contains the token."""
    absent_from: str
    """The read-label (e.g. ``"swe"``) whose text lacks it."""
    surfaces: tuple[str, ...]

    def as_message(self) -> str:
        shown = ", ".join(repr(s) for s in self.surfaces)
        return (
            f"parallel_text_disagreement[{self.kind}]: {self.canonical} present in "
            f"{self.present_in} ({shown}) but absent from {self.absent_from}"
        )


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------

def _strip_group_spaces(text: str) -> str:
    """Collapse ``1 500`` → ``1500`` (bounded passes; realistic amounts < 4 groups)."""
    prev = None
    cur = text
    for _ in range(4):
        if cur == prev:
            break
        prev = cur
        cur = _GROUP_SPACE_RE.sub(r"\1\2", cur)
    return cur


def _symbol_tokens(text: str) -> dict[str, tuple[str, ...]]:
    """Extract high-confidence invariant symbols without parsing prose.

    A symbol is retained only when it is either a protected mathematical/
    threshold/identifier glyph or a one-character letter in an explicit
    formula/enumerator context.  This intentionally does not treat every
    uppercase initial as a symbol: translated headings and names otherwise
    produce a large, meaningless candidate stream.
    """

    surfaces: dict[str, set[str]] = {}
    for index, char in enumerate(text):
        category = unicodedata.category(char)
        if char not in _PROTECTED_SYMBOLS and not category.startswith("L"):
            continue
        left = index - 1
        while left >= 0 and text[left].isspace():
            left -= 1
        right = index + 1
        while right < len(text) and text[right].isspace():
            right += 1
        left_char = text[left] if left >= 0 else ""
        right_char = text[right] if right < len(text) else ""
        protected = char in _PROTECTED_SYMBOLS
        formula_letter = (
            len(char) == 1
            and (char.isupper() or "GREEK" in unicodedata.name(char, ""))
            and (left_char in _FORMULA_NEIGHBOURS or right_char in _FORMULA_NEIGHBOURS)
        )
        enumerator = (
            len(char) == 1
            and (right_char in {")", ".", ":"})
            and (not left_char or left_char in "([{;")
        )
        if not (protected or formula_letter or enumerator):
            continue
        canonical = unicodedata.normalize("NFC", char)
        surfaces.setdefault(canonical, set()).add(char)
    return {key: tuple(sorted(values)) for key, values in sorted(surfaces.items())}


def _canonical_citation(
    num: str, year: str, *, min_year: int, max_year: int
) -> str | None:
    """Canonical citation key ``num/yy`` (year modulo 100), or None if implausible.

    The year is canonicalised to two digits so the legitimate 2-digit/4-digit
    formatting split (``1105/1990`` vs ``1105/90`` — both occur, even within one
    Finnish document) collapses to a single comparison key. A 4-digit year
    outside the plausible statute window is rejected (not a citation).
    """
    yi = int(year)
    if len(year) == 4 and not (min_year <= yi <= max_year):
        return None
    return f"{int(num)}/{yi % 100:02d}"


def _canonical_date(surface: str) -> str | None:
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(surface, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def extract_invariant_tokens(
    text: str, spec: InvariantSpec
) -> dict[str, dict[str, tuple[str, ...]]]:
    """Extract the language-invariant tokens of ``text`` for the spec's kinds.

    Returns ``{kind: {canonical: (surface, ...)}}`` — a per-kind map from the
    normalised comparison key to the verbatim surfaces that produced it. SET
    semantics: the keys are what get compared; the surfaces are retained only for
    the disagreement message. Never raises on any input.
    """
    out: dict[str, dict[str, tuple[str, ...]]] = {}
    normalised = _strip_group_spaces(text)

    for kind in spec.compare_kinds:
        acc: dict[str, list[str]] = {}
        if kind == KIND_CITATION:
            for m in _CITATION_RE.finditer(normalised):
                canon = _canonical_citation(
                    m.group(1), m.group(2),
                    min_year=spec.min_year, max_year=spec.max_year,
                )
                if canon is not None:
                    acc.setdefault(canon, []).append(m.group(0))
        elif kind == KIND_DECIMAL:
            date_spans = tuple(match.span() for match in _DATE_RE.finditer(normalised))
            for m in _DECIMAL_RE.finditer(normalised):
                if any(m.start() < end and start < m.end() for start, end in date_spans):
                    continue
                canon = m.group(0).replace(".", ",")
                acc.setdefault(canon, []).append(m.group(0))
        elif kind == KIND_INTEGER:
            date_spans = tuple(match.span() for match in _DATE_RE.finditer(normalised))
            decimal_spans = tuple(match.span() for match in _DECIMAL_RE.finditer(normalised))
            citation_spans = tuple(match.span() for match in _CITATION_RE.finditer(normalised))
            for m in _INTEGER_RE.finditer(normalised):
                if any(
                    m.start() < end and start < m.end()
                    for start, end in (*date_spans, *decimal_spans, *citation_spans)
                ):
                    continue
                acc.setdefault(m.group(0), []).append(m.group(0))
        elif kind == KIND_SYMBOL:
            out[kind] = _symbol_tokens(text)
            continue
        elif kind == KIND_DATE:
            for match in _DATE_RE.finditer(text):
                canonical = _canonical_date(match.group(0))
                if canonical is not None:
                    acc.setdefault(canonical, []).append(match.group(0))
        out[kind] = {
            canon: tuple(sorted(set(surfaces))) for canon, surfaces in acc.items()
        }
    return out


# ---------------------------------------------------------------------------
# Cross-check
# ---------------------------------------------------------------------------

def cross_check_parallel_text(
    left_text: str,
    right_text: str,
    *,
    spec: InvariantSpec = FINLEX_INVARIANT_SPEC,
    left_label: str = "fin",
    right_label: str = "swe",
) -> tuple[ParallelTextDisagreement, ...]:
    """Cross-check two independently-typeset reads on their invariant tokens.

    Returns the typed disagreements (empty tuple ⇒ every compared invariant
    agrees). SET semantics per kind: a canonical token in exactly one read is a
    disagreement, naming which side has it and the raw surfaces. Deterministic
    (kind order, then canonical order) and never raises. Prose differences carry
    no invariant tokens and therefore never fire.
    """
    left = extract_invariant_tokens(left_text, spec)
    right = extract_invariant_tokens(right_text, spec)

    disagreements: list[ParallelTextDisagreement] = []
    for kind in spec.compare_kinds:
        lk = left.get(kind, {})
        rk = right.get(kind, {})
        for canon in sorted(set(lk) - set(rk)):
            disagreements.append(
                ParallelTextDisagreement(
                    kind=kind,
                    canonical=canon,
                    present_in=left_label,
                    absent_from=right_label,
                    surfaces=lk[canon],
                )
            )
        for canon in sorted(set(rk) - set(lk)):
            disagreements.append(
                ParallelTextDisagreement(
                    kind=kind,
                    canonical=canon,
                    present_in=right_label,
                    absent_from=left_label,
                    surfaces=rk[canon],
                )
            )
    return tuple(disagreements)


@dataclass(frozen=True, slots=True)
class ParallelWitnessResult:
    """The cross-check verdict for one FI/SV pair (identity + disagreements)."""

    pair_id: str
    left_label: str
    right_label: str
    disagreements: tuple[ParallelTextDisagreement, ...] = field(default_factory=tuple)

    @property
    def agrees(self) -> bool:
        """True iff every compared invariant token matched (no candidate misread)."""
        return not self.disagreements


def witness_pair(
    pair_id: str,
    left_text: str,
    right_text: str,
    *,
    spec: InvariantSpec = FINLEX_INVARIANT_SPEC,
    left_label: str = "fin",
    right_label: str = "swe",
) -> ParallelWitnessResult:
    """Convenience wrapper: cross-check + wrap in an identified result."""
    return ParallelWitnessResult(
        pair_id=pair_id,
        left_label=left_label,
        right_label=right_label,
        disagreements=cross_check_parallel_text(
            left_text,
            right_text,
            spec=spec,
            left_label=left_label,
            right_label=right_label,
        ),
    )


def spec_kinds(spec: InvariantSpec) -> Sequence[str]:
    """Re-exported surface for callers that want to enumerate/label spec kinds."""
    return spec.compare_kinds


__all__ = [
    "KIND_CITATION",
    "KIND_DECIMAL",
    "KIND_INTEGER",
    "KIND_SYMBOL",
    "KIND_DATE",
    "ALL_KINDS",
    "InvariantSpec",
    "FINLEX_INVARIANT_SPEC",
    "FINLEX_SYMBOL_INVARIANT_SPEC",
    "FINLEX_VIEWER_INVARIANT_SPEC",
    "ParallelTextDisagreement",
    "ParallelWitnessResult",
    "extract_invariant_tokens",
    "cross_check_parallel_text",
    "witness_pair",
    "spec_kinds",
]
