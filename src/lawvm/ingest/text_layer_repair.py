"""Text-layer REPAIR — validated glyph-substitution token repair (§8).

The REPAIR sibling of :mod:`lawvm.ingest.suspect_region`. That module DETECTS a
text-layer-quality defect (``lexical_implausibility`` /
``cross_reader_disagrees`` / ``more_plausible`` / ``_bigram_plausibility``);
this one REPAIRS a *specific, known* glyph confusion — deterministically and only
when an INDEPENDENT constraint confirms the repair is plausible. The pair is the
detect/repair seam for text-layer fidelity; keep them findable together.

The problem it generalizes
==========================
An embedded PDF font can render one glyph AS ANOTHER, so a token arrives in the
text layer with a wrong-but-legible shape: a Finnish statute citation ``/`` that
renders as ``1`` (``(1505/1992)`` → ``(150511992)``), an ``l`` read as ``1``, an
``O`` read as ``0``, an ``rn`` read as ``m``. The mis-read is not garbled sludge
(``suspect_region``'s lexical detector will not fire — the token still looks like
a plausible number/word); it silently defeats a downstream recognizer whose
anchor expects the *intended* shape.

Blindly substituting the intended glyph everywhere would corrupt genuine tokens
(a real ``1`` is far more common than a mis-read ``/``). The discipline that
makes a substitution SAFE is the same one ``suspect_region`` uses for a re-read:
**adopt the repair only when an independent validator confirms it**. Here the
validator is a *constraint on the restored token* — a year sitting in a plausible
statute-year band, a checksum, a known enumerated shape, or (the phase-5
direction) agreement with a second, independently-produced reader. The mechanism
is jurisdiction- and language-agnostic; only the corrupt SHAPE, the intended
glyph, and the plausibility CONSTRAINT are caller-specific surface.

The general contract
====================
:func:`repair_glyph_substitution` is the thin, well-named home for this. A caller
supplies:

* ``corrupt_re`` — a compiled pattern matching the *corrupted* token shape, with
  capture groups for the parts to carry into the restored token. The pattern
  encodes the caller's confusion (which glyph, in which surrounding shape).
* ``restore`` — a :meth:`re.Match.expand` template that rebuilds the *intended*
  token from those groups (e.g. ``r"(\1/\2)"`` re-inserts the ``/``).
* ``is_plausible`` — the INDEPENDENT validator, ``Match -> bool``. The repair is
  adopted for a match ONLY when this returns ``True``; otherwise the original
  substring is left byte-identical. Defaults to *always plausible* for a
  confusion whose shape is already unambiguous, but the value of the seam is that
  a caller can gate on a constraint the corrupted shape alone cannot guarantee.

This is deliberately NOT a framework: it is one ``re.sub`` with a validated
replacer. Its worth is the DISCOVERABLE SEAM plus a single place to accumulate
known glyph confusions as registered callers, rather than a scatter of one-off
``_repair_*`` helpers each re-deriving the "restore-then-validate" discipline.

Known / anticipated glyph confusions (grow this catalog as callers appear):

* ``/`` ↔ ``1`` — a parenthesised statute citation slash mis-read as a digit;
  validated by a plausible year band. First caller:
  ``lawvm.tools.fi_he_ir_compare._repair_slash_as_one_cites`` (FI/EU cite shape +
  1600–2099 band — the only FI-specific surface; the mechanic here is general).
* ``l`` ↔ ``1`` / ``O`` ↔ ``0`` / ``rn`` ↔ ``m`` — classic OCR/font confusions,
  each validated by a shape or checksum constraint on the restored token.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Callable, Optional, Sequence, Tuple

from lawvm.ingest.suspect_region import more_plausible

__all__ = [
    "repair_glyph_substitution",
    "TokenSubstitution",
    "ReconcileResult",
    "VisionWitness",
    "reconcile_vision_tokens",
    "QWEN_VISION",
    "TEXT_LAYER",
    "PARALLEL_TEXT",
    "MINERU",
    "ocr_lineage",
    "NO_PRIOR",
    "LM_PRIOR_UNKNOWN",
    "lm_prior",
]

# --------------------------------------------------------------------------- #
# Independence AXES — two agreeing reads corroborate only if BOTH are decorrelated.
# --------------------------------------------------------------------------- #
#
# Two reads corroborate a byte only if they are INDEPENDENT — their errors uncorrelated.
# There are TWO correlated-error axes, and a corroborating pair must break BOTH:
#
#   (1) PRODUCER LINEAGE — the model family / CMap / extractor. Two reads from the SAME
#       lineage share its glyph-level errors: the calibration proved the SAME Qwen model at
#       two render scales makes the SAME ``Å``→``Ä`` semantic misread and "agrees" with
#       itself. Decorrelated by a DIFFERENT lineage class.
#   (2) LANGUAGE / SEMANTIC PRIOR — the language model an engine reads THROUGH. A
#       semantic-prior error (``Å``→``Ä``, expected-word hallucination) is shared by ANY
#       reader that carries the SAME language prior, EVEN across different lineages: a
#       Tesseract ``fin`` LSTM and a Qwen ``fin`` VLM are different lineages but BOTH
#       "correct" ``Å`` to the expected Finnish ``Ä``. Lineage-independence alone does NOT
#       break this. Decorrelated only by a DIFFERENT (or ABSENT) language prior — a Swedish-
#       primary OCR that reads ``Å`` natively, a Swedish parallel-text witness, or a
#       deterministic embedded-font extraction that carries NO language model at all.
#
# So a substitution graduates only when the agreeing witnesses contain a PAIR that differs
# in lineage AND does not share the same non-null language prior. Each witness carries both
# a ``lineage`` and a ``prior``; the gate counts a genuinely-independent pair, never witnesses.
#
# CAVEAT for the caller (tag honestly): a "text layer" leg is NOT automatically prior-free.
# A scanned/slop-OCR sandwich (e.g. HE 91/1998: a page image plus render-invisible OCR text
# objects) has a text layer that is ITSELF an OCR pass carrying a language prior — it must be
# tagged with that prior (an ``lm_prior``), NOT :data:`NO_PRIOR`. Only a genuine embedded-font
# extraction (no OCR) is :data:`NO_PRIOR`.

# --- producer-lineage classes (axis 1) ---
QWEN_VISION = "qwen_vision"  # any Qwen-family vision transcribe (ANY render scale / blind prompt)
TEXT_LAYER = "text_layer"  # an embedded PDF text layer (a DIFFERENT CMap / extractor than geom)
PARALLEL_TEXT = "parallel_text"  # an independently-sourced parallel/plain-text rendering
MINERU = "mineru"  # a MinerU (or other distinct-lineage) document producer

# --- language/semantic-prior tags (axis 2) ---
#: A deterministic reader that carries NO language model (a genuine embedded-font text
#: extraction) — it cannot share a semantic prior, so it decorrelates axis 2 by construction.
NO_PRIOR = "no_prior"
#: An unspecified language-model prior. The CONSERVATIVE default for a VisionWitness: two
#: ``unknown`` priors are treated as POSSIBLY the SAME prior (they do not corroborate across
#: lineages), so a caller must DECLARE a distinct/absent prior to reach graduation — the
#: mechanism never assumes prior-independence it was not told about.
LM_PRIOR_UNKNOWN = "lm_prior:unknown"


def ocr_lineage(engine: str) -> str:
    """The producer-lineage class for an OCR engine (``ocr_<engine>`` — e.g. ``ocr_tesseract``).

    A per-engine tag so two DIFFERENT OCR engines count as two lineage classes, while two runs
    of the SAME engine (however configured) collapse to one class. NOTE: lineage alone is NOT
    independence — tag the engine's language ``prior`` too (a ``fin`` LSTM shares the Finnish
    semantic prior with a ``fin`` VLM despite the different lineage).
    """
    return f"ocr_{engine}"


def lm_prior(lang: str) -> str:
    """The language/semantic-prior tag for a reader that reads THROUGH a ``lang`` model.

    Two readers sharing this exact tag share that language's semantic prior (``Å``→``Ä`` and
    expected-word hallucinations) and therefore do NOT decorrelate axis 2, however different
    their lineages. Use a DIFFERENT language (``lm_prior("swe")``) or :data:`NO_PRIOR` for the
    decorrelating leg.
    """
    return f"lm_prior:{lang}"


def repair_glyph_substitution(
    text: str,
    *,
    corrupt_re: "re.Pattern[str]",
    restore: str,
    is_plausible: Callable[["re.Match[str]"], bool] = lambda _m: True,
) -> str:
    """Restore a known glyph substitution in ``text``, gated by an independent validator.

    For every non-overlapping match of ``corrupt_re`` (the corrupted token shape),
    rebuild the intended token via ``restore`` (a :meth:`re.Match.expand` template
    over the match's groups) — but ADOPT the rebuilt token ONLY when
    ``is_plausible(match)`` is ``True``. A match the validator rejects is left
    BYTE-IDENTICAL (its original substring is returned), so a genuine token that
    merely resembles the corrupted shape is never mangled into a phantom.

    Pure and deterministic: no model, no I/O. The independence that makes a
    substitution safe lives entirely in ``is_plausible`` — a constraint on the
    restored token (a value band, a checksum, a known shape) or, in the phase-5
    direction, agreement with a second independently-produced reader. See the
    module docstring for the general contract and the known-confusion catalog, and
    :mod:`lawvm.ingest.suspect_region` for the DETECTION sibling.
    """

    def _replace(match: "re.Match[str]") -> str:
        if is_plausible(match):
            return match.expand(restore)
        return match.group(0)

    return corrupt_re.sub(_replace, text)


# --------------------------------------------------------------------------- #
# Vision-witness token reconciliation — the phase-5 second-reader validator.    #
# --------------------------------------------------------------------------- #
#
# The general :func:`repair_glyph_substitution` above validates a repair against a
# CONSTRAINT on the restored token (a value band). The module docstring names the
# phase-5 direction as validating instead against *"agreement with a second,
# independently-produced reader"*. This is that validator, for the case a fixed
# ``corrupt_re`` cannot express: a CORRUPT-FONT text layer whose broken CMap maps
# glyphs to wrong-but-legible shapes — MANY distinct, per-document confusions
# (``Karvausoikeuden`` for ``Korvausoikeuden`` [o→a], ``tietoJen`` for ``tietojen``
# [J→j], ``erotlelu`` for ``erottelu`` [l→t]). No single substitution rule fixes
# these, and they are lexically plausible, so ``suspect_region``'s garble detector
# never fires. A SECOND reader that reads the rendered PAGE PIXELS (a vision witness),
# produced INDEPENDENTLY of the broken CMap, recovers the intended text.
#
# This function is the PURE, deterministic reconciliation core: given the geom read
# of a span and one (or two) independent vision read(s) that COVER it, it token-aligns
# the reads and substitutes a geom token with the vision token ONLY where the
# substitution is provably-safe. It performs NO I/O and calls NO model — the caller
# supplies the vision text (from a content-addressed store; see the FI wiring in
# ``fi_he_ir_compare`` and the store in ``recovered_text_store``).
#
# PRECISION-FIRST / NON-MASKING is the binding constraint. A false substitution that
# could hide a genuine PDF-vs-XML difference is FORBIDDEN. A substitution GRADUATES (is
# applied and offered to the caller as a ``corroborated`` candidate) ONLY when it clears
# BOTH a SHAPE guard AND a CROSS-CLASS INDEPENDENCE guard.
#
# SHAPE guard (which disagreements are even eligible). A geom↔witness disagreement at a
# token is eligible only when:
#   (S1) AGREEMENT PRESERVES. It is an isolated 1:1 REPLACE opcode — the reads disagree at
#        exactly that token. Where they agree, the geom token is byte-identical (a genuine
#        difference the witnesses corroborate is never touched).
#   (S2) It is EITHER a SINGLE-LETTER glyph confusion (same length, one differing LETTER
#        position — a font mapping one glyph to another) that is NON-WORSENING
#        (``not more_plausible(geom, repl)`` — a degenerate misread is rejected), OR a
#        MULTI-CHARACTER corrupt-font cluster (``periruisestä`` for ``perimisestä``,
#        ``työttömyyskassaha`` for ``työttömyyskassalta``) of HIGH char-similarity
#        (:func:`_high_char_similarity`), so the replacement is a corrupt READ of the SAME
#        underlying word, not a wholesale different token.
# The replacement is always WHAT THE WITNESSES SHOW — never a lexicon "valid word" and
# NEVER anything derived from the XML answer key. It is non-masking BY CONSTRUCTION: if the
# witnesses genuinely show word P (≠ the XML's X), we substitute P and the op body still
# holds P ≠ X — the genuine difference SURVIVES.
#
# INDEPENDENCE guard (the corroboration standard — the correctness fix). The ONE residual
# masking hole is a witness MISREAD landing exactly on the wrong token. A correlated second
# read does NOT close it, on EITHER axis: (1) a second read from the SAME lineage (the Qwen
# model at two scales agrees with itself on the wrong byte); AND (2) a read of a DIFFERENT
# lineage that carries the SAME language prior (a ``fin`` OCR and a ``fin`` VLM both "correct"
# ``Å`` to the expected Finnish ``Ä``). So a substitution graduates only when the witnesses
# proposing the SAME replacement contain a genuinely INDEPENDENT PAIR (see :func:`_independent_
# pair`): two witnesses that differ in LINEAGE and do not share the same non-null language
# PRIOR.
#   (C1) among the witnesses proposing the SAME replacement, seek an independent pair;
#   (C2) graduate (apply + offer as ``corroborated``) iff one exists;
#   (C3) a proposal backed only by correlated witnesses (same lineage, or a shared language
#        prior) — however many — does NOT graduate; it is recorded as a weaker
#        ``same_lineage_flags`` entry and the geom token is left BYTE-IDENTICAL.
# This is script- and jurisdiction-agnostic: it uses only the two independence axes and a
# generic character-similarity bound, no dictionary / morphology / lexicon oracle.
#
# The CALLER additionally never folds a reconciled body into the deterministic ``exact``
# headline — a graduated recovery is a SEPARATELY-bucketed, receipted ``corroborated``
# candidate, not a certification.


@dataclass(frozen=True, slots=True)
class VisionWitness:
    """One independent read of a rendered region, TAGGED on BOTH independence axes.

    ``text`` is the read; ``lineage`` is its producer class (axis 1 — :data:`QWEN_VISION`
    (the default), :data:`TEXT_LAYER`, :data:`PARALLEL_TEXT`, :data:`MINERU`, or
    :func:`ocr_lineage`); ``prior`` is its language/semantic prior (axis 2 —
    :data:`LM_PRIOR_UNKNOWN` (the conservative default), :data:`NO_PRIOR`, or
    :func:`lm_prior`). Two witnesses corroborate a byte only when they differ in LINEAGE AND
    do not share the SAME non-null language prior — two same-lineage reads (any scale/prompt)
    OR two same-language-prior reads (even of different lineages, e.g. a ``fin`` OCR and a
    ``fin`` VLM) are correlated and can never graduate a substitution on their own.
    """

    text: str
    lineage: str = QWEN_VISION
    prior: str = LM_PRIOR_UNKNOWN


@dataclass(frozen=True, slots=True)
class TokenSubstitution:
    """One glyph-confusion substitution candidate (geom token → witness token).

    ``corroborating_lineages`` are the DISTINCT independence classes that agreed on the
    replacement: ``len(...) >= 2`` for every GRADUATED substitution (the cross-class
    corroboration standard), a single class for a ``same_lineage_flags`` entry that did NOT
    graduate.
    """

    geom_token: str
    vision_token: str
    corroborating_lineages: Tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ReconcileResult:
    """The outcome of reconciling a geom span against independent, lineage-typed witnesses."""

    repaired_text: str
    substitutions: Tuple[TokenSubstitution, ...]
    #: Shape-admissible proposals that AGREED only WITHIN a single independence class (e.g.
    #: two same-lineage Qwen reads at different scales) — recorded for telemetry but NOT
    #: applied and NOT graduated to a ``corroborated`` substitution (they fail the
    #: cross-class independence guard). ``repaired_text`` leaves these tokens byte-identical.
    same_lineage_flags: Tuple[TokenSubstitution, ...] = ()

    @property
    def changed(self) -> bool:
        return bool(self.substitutions)


_TOKEN_RE = re.compile(r"\S+")

#: The MULTI-CHARACTER shape guard's character-similarity floor: the geom token and a
#: proposed replacement token must share at least this difflib ratio (2·M/T
#: over matched characters M and total length T) to be adopted. A corrupt-font READ of a
#: word preserves nearly all of it (``periruisestä``↔``perimisestä`` ≈ 0.87,
#: ``työttömyyskassaha``↔``työttömyyskassalta`` ≈ 0.91), while a wholesale DIFFERENT word of
#: similar length scores below (``Potilasvakuutuskeskus``↔``potilasvakuutusyhdistys`` ≈ 0.73).
#: 0.75 sits just above that different-word band and below every genuine multi-char garble
#: observed, so a wholesale different token cannot pass this conservative guard.
#: (Masking is already precluded structurally — we substitute toward the pixel consensus,
#: not the XML — so this bound is a churn/precision guard, not the non-masking mechanism.)
_MULTICHAR_SIMILARITY_MIN = 0.75


def _high_char_similarity(geom_tok: str, vision_tok: str) -> bool:
    """Is the proposed replacement token a corrupt READ of the geom token (multi-char shape)?

    A bounded character-level :class:`difflib.SequenceMatcher` ratio ≥
    :data:`_MULTICHAR_SIMILARITY_MIN` — high enough that only a corrupt reading of the SAME
    underlying word passes, so a genuinely different token (which the pixel-consensus logic
    would substitute non-maskingly anyway) is conservatively left byte-identical. Language-
    and script-agnostic (pure character overlap; no dictionary).
    """
    return (
        difflib.SequenceMatcher(None, geom_tok, vision_tok, autojunk=False).ratio()
        >= _MULTICHAR_SIMILARITY_MIN
    )


def _candidate_replacements(
    geom_tokens: list[str], vision_text: str
) -> "dict[int, str]":
    """Map each geom-token index to its aligned vision token at an isolated 1:1 REPLACE.

    Token-aligns ``geom_tokens`` to the anchored window of ``vision_text`` and returns
    ``{geom_index: vision_token}`` for every position where the two reads DISAGREE as an
    ISOLATED 1:1 REPLACE opcode (the S1 agreement-preserves guard) — the raw candidate
    disagreements per witness, with NO
    plausibility / shape / similarity gate applied (the caller gates). An empty/whitespace
    read (the witness could not read the region) yields ``{}`` — absence is never a
    candidate. Pure and deterministic; reuses :func:`_anchored_vision_window`.
    """
    if not vision_text.strip():
        return {}
    vision_window = _anchored_vision_window(geom_tokens, _TOKEN_RE.findall(vision_text))
    out: dict[int, str] = {}
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
        None, geom_tokens, vision_window, autojunk=False
    ).get_opcodes():
        if tag == "replace" and (i2 - i1) == 1 and (j2 - j1) == 1:
            out[i1] = vision_window[j1]
    return out


def _is_single_letter_glyph_confusion(geom_tok: str, vision_tok: str) -> bool:
    """Are the two tokens the SAME length, differing in EXACTLY ONE LETTER position?

    The provably-safe glyph-confusion shape (guard 2): a broken font mapped one letter
    glyph to another (``o``→``a``, ``J``→``j``, ``l``→``t``), so the tokens are the same
    length and differ in one position, and that position is a letter in BOTH reads. A
    different word (multi-char / length-different) or a digit/punct difference (a cite
    year, an enumerator) is NOT this shape and is rejected.
    """
    if geom_tok == vision_tok or len(geom_tok) != len(vision_tok):
        return False
    diff_idx = -1
    for i, (g, v) in enumerate(zip(geom_tok, vision_tok, strict=True)):
        if g != v:
            if diff_idx != -1:  # a second differing position → not single-char
                return False
            diff_idx = i
    if diff_idx == -1:
        return False
    return geom_tok[diff_idx].isalpha() and vision_tok[diff_idx].isalpha()


def _anchored_vision_window(
    geom_tokens: list[str], vision_tokens: list[str]
) -> list[str]:
    """The slice of ``vision_tokens`` positionally aligned to ``geom_tokens``.

    A vision read of a rendered PAGE covers MORE than one op body (page furniture,
    headings, neighbouring sections). Aligning the whole page directly leaves a corrupt
    token at a body BOUNDARY absorbed into a giant page-preamble replace block (so its
    single vision counterpart is never a 1:1 opcode). We first pin the geom span onto the
    vision token stream via the longest matching blocks, then EXTEND the window by the
    number of unmatched geom tokens on each side, so the body's boundary tokens align 1:1
    inside the window. Returns the whole vision list unchanged when no anchor is found.
    """
    blocks = [
        b
        for b in difflib.SequenceMatcher(
            None, geom_tokens, vision_tokens, autojunk=False
        ).get_matching_blocks()
        if b.size > 0
    ]
    if not blocks:
        return vision_tokens
    first, last = blocks[0], blocks[-1]
    start = max(0, first.b - first.a)
    end = min(
        len(vision_tokens),
        last.b + last.size + (len(geom_tokens) - last.a - last.size),
    )
    return vision_tokens[start:end]


def _shape_admits(
    gate: Callable[[str, str], bool], geom_tok: str, repl_tok: str
) -> bool:
    """Is ``geom_tok`` → ``repl_tok`` an ELIGIBLE glyph-confusion shape (the shape guard)?

    A SINGLE-LETTER confusion (``gate``, default :func:`_is_single_letter_glyph_confusion`)
    is eligible only when NON-WORSENING (``not more_plausible(geom, repl)`` — a degenerate
    misread is rejected); a MULTI-CHARACTER cluster is eligible only when it is a
    HIGH-char-similarity corrupt read of the geom token (:func:`_high_char_similarity`) that
    carries NO DIGIT — a cite year / enumerator is repaired by the value-band validator
    (:func:`repair_glyph_substitution`), never rewritten by the consensus gate. This is the
    necessary-but-not-sufficient filter — a shape-admissible proposal STILL needs cross-class
    corroboration to graduate.
    """
    if gate(geom_tok, repl_tok):
        return not more_plausible(geom_tok, repl_tok)
    if any(c.isdigit() for c in geom_tok) or any(c.isdigit() for c in repl_tok):
        return False
    return _high_char_similarity(geom_tok, repl_tok)


def _independent_pair(backers: "Sequence[Tuple[str, str]]") -> bool:
    """Do the ``(lineage, prior)`` signatures contain a genuinely INDEPENDENT PAIR?

    ``True`` iff some pair of backing witnesses differs in LINEAGE (axis 1) AND does not share
    the same non-null language PRIOR (axis 2) — the only configuration whose agreement is
    evidence rather than a shared-error coincidence. Two same-lineage reads are correlated
    (axis 1); two different-lineage reads that share a real language prior (a ``fin`` OCR and a
    ``fin`` VLM) are correlated (axis 2); a :data:`NO_PRIOR` leg carries no language prior so it
    decorrelates axis 2 against anything of a different lineage.
    """
    for a in range(len(backers)):
        la, pa = backers[a]
        for b in range(a + 1, len(backers)):
            lb, pb = backers[b]
            if la == lb:
                continue  # same producer lineage → correlated (axis 1)
            if pa == pb and pa != NO_PRIOR:
                continue  # shared non-null language prior → correlated (axis 2)
            return True
    return False


def reconcile_vision_tokens(
    geom_text: str,
    witnesses: Sequence[VisionWitness],
    *,
    is_glyph_confusion: Optional[Callable[[str, str], bool]] = None,
) -> ReconcileResult:
    """Reconcile a geom span against INDEPENDENCE-TYPED vision witnesses.

    Token-aligns ``geom_text`` (the deterministic geom read, produced through a possibly
    CORRUPT font CMap) to each :class:`VisionWitness` (an INDEPENDENT read of the same
    rendered region) and returns ``geom_text`` with each independently-corroborated glyph
    confusion substituted by the witness token — every other token BYTE-IDENTICAL.

    Pure and deterministic: no I/O, no model. No witnesses (the free offline lane), or every
    witness empty/whitespace (the readers could not read the region), yields the geom text
    UNCHANGED — absence of a corroborating read is never treated as a correction.

    A geom token is REPLACED (graduated to a ``corroborated`` substitution) at position *i*
    only when a replacement token clears BOTH:

    * the **shape guard** (:func:`_shape_admits`): an isolated 1:1 REPLACE opcode vs a witness
      that is EITHER a non-worsening single-LETTER confusion OR a high-char-similarity,
      digit-free multi-character corrupt cluster — the replacement is what the WITNESSES show,
      never the XML; and
    * the **independence guard** (:func:`_independent_pair`): the witnesses proposing that SAME
      replacement contain a pair differing in LINEAGE and not sharing the same non-null
      language PRIOR. Correlated agreement never graduates — two same-lineage reads (any scale/
      prompt), OR two reads sharing a language prior across lineages (a ``fin`` OCR + a ``fin``
      VLM both "correcting" ``Å``→``Ä``). A proposal that clears the shape guard but is backed
      only by correlated witnesses is recorded in ``same_lineage_flags`` and left
      byte-identical — never graduated.

    Script-/jurisdiction-agnostic throughout: no dictionary, morphology, or lexicon — only the
    two independence axes and a generic character-similarity bound. Byte-identical to a no-op
    whenever no independent pair is present, so the free/offline lane (no witnesses injected)
    is unchanged.
    """
    gate = is_glyph_confusion or _is_single_letter_glyph_confusion
    geom_tokens = _TOKEN_RE.findall(geom_text)
    # Each live witness → ((lineage, prior), {geom_index: aligned replacement token}). Empty drop.
    live = [
        ((w.lineage, w.prior), _candidate_replacements(geom_tokens, w.text))
        for w in witnesses
        if w.text.strip()
    ]
    if not geom_tokens or not live:
        return ReconcileResult(geom_text, (), ())
    out = list(geom_tokens)
    subs: list[TokenSubstitution] = []
    same_lineage: list[TokenSubstitution] = []
    for i, geom_tok in enumerate(geom_tokens):
        # Gather every proposed replacement at this position → the signatures backing it.
        proposals: dict[str, list[Tuple[str, str]]] = {}
        for sig, cand in live:
            repl = cand.get(i)
            if repl is not None:
                proposals.setdefault(repl, []).append(sig)
        chosen: Optional[Tuple[str, Tuple[str, ...]]] = None
        for repl_tok in sorted(proposals):  # deterministic across equal-standing proposals
            if not _shape_admits(gate, geom_tok, repl_tok):
                continue
            backers = proposals[repl_tok]
            lineages = tuple(sorted({lin for lin, _ in backers}))
            if _independent_pair(backers):  # decorrelated on BOTH axes → graduate
                chosen = (repl_tok, lineages)
                break
            # Only CORRELATED witnesses agreed → weaker flag, NOT applied (byte-identical).
            same_lineage.append(TokenSubstitution(geom_tok, repl_tok, lineages))
        if chosen is not None:
            repl_tok, lineages = chosen
            out[i] = repl_tok
            subs.append(TokenSubstitution(geom_tok, repl_tok, lineages))
    if not subs:
        return ReconcileResult(geom_text, (), tuple(same_lineage))
    return ReconcileResult(" ".join(out), tuple(subs), tuple(same_lineage))
