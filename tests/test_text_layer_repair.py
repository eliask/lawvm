"""``lawvm.ingest.text_layer_repair`` — validated glyph-substitution token repair.

Hermetic, no farchive. Exercises the GENERAL contract of
:func:`repair_glyph_substitution` (restore a known glyph confusion, adopt ONLY
when an independent validator confirms it) and proves the seam is real by
plugging in a SECOND, unrelated confusion (``O``↔``0``) with its own validator —
not a one-off rename of the FI cite helper. The REPAIR sibling of
:mod:`lawvm.ingest.suspect_region` (detection).
"""
from __future__ import annotations

import re

from lawvm.ingest.text_layer_repair import (
    NO_PRIOR,
    QWEN_VISION,
    TEXT_LAYER,
    VisionWitness,
    lm_prior,
    ocr_lineage,
    reconcile_vision_tokens,
    repair_glyph_substitution,
)

# --------------------------------------------------------------------------- #
# The general mechanic: restore + independent validator.                       #
# --------------------------------------------------------------------------- #


def test_repair_adopts_only_when_validator_confirms() -> None:
    # A trivial confusion: a "#N" token whose "#" the layer dropped, leaving "xN"; restore the
    # "#" only when N is an even number (a stand-in independent constraint).
    corrupt = re.compile(r"x(\d)")
    def even_only(m):
        return int(m.group(1)) % 2 == 0
    assert repair_glyph_substitution("x2 x3 x4", corrupt_re=corrupt, restore=r"#\1", is_plausible=even_only) == "#2 x3 #4"
    # Default validator (always plausible) restores every match.
    assert repair_glyph_substitution("x2 x3", corrupt_re=corrupt, restore=r"#\1") == "#2 #3"


def test_rejected_match_is_byte_identical() -> None:
    # A match the validator rejects must leave the ORIGINAL substring untouched, not a partial
    # rebuild — so a genuine token that merely resembles the corrupt shape is never mangled.
    corrupt = re.compile(r"x(\d)")
    def never(_m):
        return False
    src = "x1 x9 keep-me"
    assert repair_glyph_substitution(src, corrupt_re=corrupt, restore=r"#\1", is_plausible=never) == src


# --------------------------------------------------------------------------- #
# Generality: a SECOND confusion (O↔0) plugs in trivially with its own          #
# validator — proving the seam is not an FI one-off.                            #
# --------------------------------------------------------------------------- #


def test_second_confusion_O_as_zero_plugs_in() -> None:
    # An ISBN-ish id whose leading "O" the font rendered as "0" ("O123" → "0123"). Restore the
    # "O" only when the whole token is a known FOUR-glyph id shape (validator: length band) — a
    # different confusion, a different validator, ZERO change to the general primitive.
    corrupt = re.compile(r"\b0(\d{3})\b")
    def four_glyph(m):
        return len(m.group(0)) == 4
    assert repair_glyph_substitution("id 0123 here", corrupt_re=corrupt, restore=r"O\1", is_plausible=four_glyph) == "id O123 here"
    # A five-digit number is NOT the id shape → the shape re never matches it, so even the
    # default (always-plausible) validator leaves it byte-identical.
    assert repair_glyph_substitution("qty 01234 units", corrupt_re=corrupt, restore=r"O\1") == "qty 01234 units"


def test_second_confusion_rn_as_m_plugs_in() -> None:
    # The classic "rn"↔"m" OCR confusion: "modem" mis-read as "modern"-ish "moderndemo" — here a
    # toy where "rnodem" should be "modem", gated on a tiny known-word validator.
    corrupt = re.compile(r"\brn(\w+)\b")
    def known(m):
        return m.group(1) in {"odem", "ap"}
    assert repair_glyph_substitution("the rnodem and rnxyz", corrupt_re=corrupt, restore=r"m\1", is_plausible=known) == "the modem and rnxyz"


# --------------------------------------------------------------------------- #
# The FI cite confusion, exercised through the GENERAL primitive directly       #
# (mirrors the registered caller in fi_he_ir_compare).                          #
# --------------------------------------------------------------------------- #


def test_fi_cite_slash_as_one_through_general_primitive() -> None:
    four = re.compile(r"\((\d{1,4})1(\d{4})\)")
    def band(m):
        return 1600 <= int(m.group(2)) <= 2099
    assert repair_glyph_substitution("(150511992)", corrupt_re=four, restore=r"(\1/\2)", is_plausible=band) == "(1505/1992)"
    # A parenthesised number whose trailing 4 digits are not a plausible year is left untouched.
    assert repair_glyph_substitution("(123499999)", corrupt_re=four, restore=r"(\1/\2)", is_plausible=band) == "(123499999)"


# --------------------------------------------------------------------------- #
# The vision-witness token reconciliation — INDEPENDENCE-typed corroboration.    #
# A substitution graduates ONLY when the agreeing witnesses are decorrelated on   #
# BOTH axes: a DIFFERENT producer lineage AND not a shared language prior. The     #
# vision reads are REAL examples: rendered-page transcriptions that COVER the      #
# geom span plus surrounding furniture, so the window-anchoring is exercised.      #
# --------------------------------------------------------------------------- #

_FIN = lm_prior("fin")  # a Finnish language/semantic prior (Å→Ä, expected-word bias)
_SWE = lm_prior("swe")  # a Swedish prior — reads Å natively, decorrelates the Å→Ä error


def _q(text: str, prior: str = _FIN) -> VisionWitness:
    """A Qwen vision witness (default Finnish prior)."""
    return VisionWitness(text, QWEN_VISION, prior)


def _tl(text: str) -> VisionWitness:
    """A deterministic embedded-font text-layer witness — a DISTINCT lineage, NO language prior."""
    return VisionWitness(text, TEXT_LAYER, NO_PRIOR)


def _ocr(engine: str, text: str, prior: str) -> VisionWitness:
    """An OCR-engine witness of a distinct lineage carrying the declared language ``prior``."""
    return VisionWitness(text, ocr_lineage(engine), prior)


# The corrupt-font geom read of an op body (HE 91/1998: broken CMap maps o→a).
_GEOM_BODY = "Karvausoikeuden edellytykset Korvausta suoritetaan henkilövahingosta jos"
# An INDEPENDENT read of the same rendered PAGE — the body PLUS the page's running header
# and section heading before it (what the pixels actually show), reading the CORRECT token.
_VISION_PAGE = (
    "HE 91/1998 vp 2 § Korvausoikeuden edellytykset "
    "Korvausta suoritetaan henkilövahingosta jos"
)


def test_reconcile_graduates_single_letter_on_cross_class_independence() -> None:
    """(a) A qwen read + an independent text-layer read AGREE on the correct token → substituted.

    The corrobration is genuine: the two witnesses differ in lineage (qwen_vision vs
    text_layer) AND do not share a language prior (the text-layer leg is NO_PRIOR).
    """
    res = reconcile_vision_tokens(_GEOM_BODY, [_q(_VISION_PAGE), _tl(_VISION_PAGE)])
    assert res.changed
    assert [(s.geom_token, s.vision_token) for s in res.substitutions] == [
        ("Karvausoikeuden", "Korvausoikeuden")
    ]
    # The substitution records the DISTINCT corroborating lineages (sorted).
    assert res.substitutions[0].corroborating_lineages == (QWEN_VISION, TEXT_LAYER)
    # Only the corrupt boundary token changed; every other token byte-identical.
    assert res.repaired_text == _GEOM_BODY.replace("Karvausoikeuden", "Korvausoikeuden")


def test_reconcile_single_witness_does_not_graduate() -> None:
    """A LONE witness (one class) is a candidate, not corroboration → NOT applied, flagged only."""
    res = reconcile_vision_tokens(_GEOM_BODY, [_q(_VISION_PAGE)])
    assert not res.changed
    assert res.repaired_text == _GEOM_BODY  # byte-identical (single witness never graduates)
    # The shape-admissible proposal is recorded as a weaker, non-graduating flag.
    assert [(s.geom_token, s.vision_token) for s in res.same_lineage_flags] == [
        ("Karvausoikeuden", "Korvausoikeuden")
    ]


def test_reconcile_same_lineage_two_reads_do_not_graduate() -> None:
    """TWO same-lineage qwen reads (any scales) are ONE class → correlated → NOT graduated.

    This is the shipped bug the fix closes: a second RENDER SCALE of the same model is not an
    independent witness, so its agreement is not corroboration.
    """
    v1 = "HE 91/1998 vp 2 § " + _GEOM_BODY.replace("Karvausoikeuden", "Korvausoikeuden")
    v2 = _GEOM_BODY.replace("Karvausoikeuden", "Korvausoikeuden") + " jäljempänä"
    res = reconcile_vision_tokens(_GEOM_BODY, [_q(v1), _q(v2)])
    assert not res.changed
    assert res.repaired_text == _GEOM_BODY
    assert res.same_lineage_flags[0].corroborating_lineages == (QWEN_VISION,)


def test_reconcile_agreement_is_byte_identical() -> None:
    """Where the reads AGREE WITH the geom token, nothing is a candidate → UNCHANGED."""
    geom = "Korvausta suoritetaan henkilövahingosta"
    res = reconcile_vision_tokens(geom, [_q("2 § " + geom + " jos"), _tl(geom)])
    assert not res.changed
    assert res.repaired_text == geom  # byte-identical (no substitution)
    assert not res.same_lineage_flags


def test_reconcile_no_or_empty_witnesses_is_noop() -> None:
    """No witnesses (the free offline lane) or empty reads never correct anything."""
    assert reconcile_vision_tokens(_GEOM_BODY, []).repaired_text == _GEOM_BODY
    assert reconcile_vision_tokens(_GEOM_BODY, [_q(""), _tl("  \n ")]).repaired_text == _GEOM_BODY
    assert not reconcile_vision_tokens(_GEOM_BODY, [_q("   ")]).changed


def test_reconcile_preserves_a_different_word_non_masking() -> None:
    """A genuine multi-character content difference is NOT a glyph confusion → PRESERVED.

    Even with two INDEPENDENT witnesses agreeing, a wholesale-different word (low char
    similarity) is rejected by the shape guard — so a real PDF-vs-XML difference is never
    masked.
    """
    geom = "tekee Potilasvakuutuskeskus asiassa"
    diff = "tekee potilasvakuutusyhdistys asiassa"  # a DIFFERENT word (keskus vs yhdistys)
    res = reconcile_vision_tokens(geom, [_q(diff), _tl(diff)])
    assert not res.changed
    assert res.repaired_text == geom


def test_reconcile_rejects_less_plausible_vision_token() -> None:
    """A single-letter change that makes the token LESS plausible is rejected by the shape guard.

    ``not more_plausible`` blocks a MISREAD that degrades a token even when two independent
    witnesses agree on it: geom is a balanced run, the reads differ by ONE letter into a
    vowel-degenerate run (a lexical implausibility signal), so the geom token survives.
    """
    geom = "aaaacaab tavaraa"  # balanced-ish run (0 implausibility signals)
    vision = "aaaaaaab tavaraa"  # differs by one letter → all-vowel run (vowel_degenerate)
    res = reconcile_vision_tokens(geom, [_q(vision), _tl(vision)])
    assert not res.changed
    assert res.repaired_text == geom


def test_reconcile_does_not_mutate_a_digit_or_cite_difference() -> None:
    """A DIGIT-bearing token (a cite year, an enumerator) is never rewritten by the consensus gate.

    Even two independent witnesses agreeing on a different year do not graduate: a cite-year
    repair has its own value-band validator, so the consensus gate refuses any numeric token.
    """
    geom = "annetun lain (367/1961) nojalla"
    vision = "annetun lain (367/1968) nojalla"  # single-digit difference
    res = reconcile_vision_tokens(geom, [_q(vision), _tl(vision)])
    assert not res.changed
    assert res.repaired_text == geom


# --------------------------------------------------------------------------- #
# THE independence stub proof — lineage AND prior are BOTH load-bearing.         #
# --------------------------------------------------------------------------- #

# geom holds the CORRECT Finnish token "Åland"; a Finnish-prior reader is biased to "correct"
# it to the expected "Äland" (the Å→Ä semantic prior the calibration proved input-invariant).
_AL_GEOM = "toiminta jatkuu Åland maakunnassa edelleen"
_AL_WRONG_1 = "§ toiminta jatkuu Äland maakunnassa edelleen"  # a witness misreads Å→Ä
_AL_WRONG_2 = "toiminta jatkuu Äland maakunnassa edelleen jatkossa"  # a second, SAME misread


def test_same_lineage_agreement_on_wrong_diacritic_does_not_graduate() -> None:
    """Two SAME-LINEAGE qwen reads agreeing on a WRONG Å→Ä stay TYPED, never graduate.

    Both reads are the same Qwen lineage (a shared, input-invariant semantic prior), so their
    agreement on "Äland" is a coincident correlated misread, NOT corroboration — the correct
    geom "Åland" is preserved byte-identically and the wrong consensus is only flagged.
    """
    res = reconcile_vision_tokens(_AL_GEOM, [_q(_AL_WRONG_1), _q(_AL_WRONG_2)])
    assert not res.changed
    assert res.repaired_text == _AL_GEOM  # the correct byte survives
    assert [(s.geom_token, s.vision_token) for s in res.same_lineage_flags] == [
        ("Åland", "Äland")
    ]


def test_cross_class_agreement_graduates() -> None:
    """A qwen read + an independent NO-PRIOR text-layer read agreeing DOES graduate.

    Distinct lineage AND no shared language prior → a genuinely independent pair, so the
    agreement is corroboration (the accepted standard). (Here the token happens to be the same
    Å→Ä shape; the point is that cross-class agreement is what the gate acts on.)
    """
    res = reconcile_vision_tokens(_AL_GEOM, [_q(_AL_WRONG_1), _tl(_AL_WRONG_2)])
    assert res.changed
    assert [(s.geom_token, s.vision_token) for s in res.substitutions] == [("Åland", "Äland")]
    assert res.substitutions[0].corroborating_lineages == (QWEN_VISION, TEXT_LAYER)


def test_shared_language_prior_across_lineages_does_not_graduate() -> None:
    """DIFFERENT lineages that SHARE a language prior are still correlated → NOT graduated.

    A Tesseract ``fin`` LSTM and a Qwen ``fin`` VLM are different lineages, but BOTH carry the
    Finnish semantic prior and BOTH "correct" Å→Ä — lineage-independence alone is NOT enough.
    The decorrelating leg must carry a DIFFERENT (or absent) language prior.
    """
    # Different lineage, SAME Finnish prior → correlated → does NOT graduate.
    res = reconcile_vision_tokens(
        _AL_GEOM, [_q(_AL_WRONG_1, _FIN), _ocr("tesseract", _AL_WRONG_2, _FIN)]
    )
    assert not res.changed
    assert res.repaired_text == _AL_GEOM
    assert res.same_lineage_flags[0].corroborating_lineages == (
        ocr_lineage("tesseract"),
        QWEN_VISION,
    )
    # A Swedish-primary OCR reads Å natively — a DIFFERENT prior → genuinely independent leg.
    # (Here it agrees with qwen on the correct-shape recovery to prove prior-difference graduates.)
    geom = "Korvausoikeuden edellytykset periruisestä suoritetaan viivytyksettä"
    fix = "Korvausoikeuden edellytykset perimisestä suoritetaan viivytyksettä"
    res2 = reconcile_vision_tokens(
        geom, [_q("§ " + fix, _FIN), _ocr("tesseract", fix + " jatkuu", _SWE)]
    )
    assert res2.changed
    assert res2.repaired_text == fix


# --------------------------------------------------------------------------- #
# MULTI-CHARACTER corrupt-font clusters ("periruisestä" for "perimisestä") — a   #
# whole glyph cluster the single-letter shape cannot touch; still graduates ONLY #
# on an independent pair, correcting toward what the witnesses show (the pixels). #
# --------------------------------------------------------------------------- #

_GB_GEOM = "Korvausoikeuden edellytykset periruisestä suoritetaan viivytyksettä"
_GB_VIS_1 = "HE 91/1998 vp 2 § Korvausoikeuden edellytykset perimisestä suoritetaan viivytyksettä"
_GB_VIS_2 = "2 § Korvausoikeuden edellytykset perimisestä suoritetaan viivytyksettä jäljempänä"


def test_multichar_cross_class_substitutes_toward_pixels() -> None:
    """An independent pair AGREE on the multi-char token → substitute to what they show."""
    res = reconcile_vision_tokens(_GB_GEOM, [_q(_GB_VIS_1), _tl(_GB_VIS_2)])
    assert res.changed
    assert [(s.geom_token, s.vision_token) for s in res.substitutions] == [
        ("periruisestä", "perimisestä")
    ]
    assert res.repaired_text == _GB_GEOM.replace("periruisestä", "perimisestä")


def test_multichar_single_witness_never_substitutes() -> None:
    """One witness only → no independent pair → NOT graduated (a lone multi-char read is a guess)."""
    res = reconcile_vision_tokens(_GB_GEOM, [_q(_GB_VIS_1)])
    assert not res.changed
    assert res.repaired_text == _GB_GEOM


def test_multichar_same_lineage_two_reads_do_not_graduate() -> None:
    """Two same-lineage multi-char reads agree → correlated → NOT graduated (flagged only)."""
    res = reconcile_vision_tokens(_GB_GEOM, [_q(_GB_VIS_1), _q(_GB_VIS_2)])
    assert not res.changed
    assert res.repaired_text == _GB_GEOM
    assert res.same_lineage_flags[0].vision_token == "perimisestä"


def test_multichar_independent_reads_disagreeing_is_uncertain_noop() -> None:
    """The independent reads DISAGREE on the replacement → uncertain → NO substitution."""
    other = "2 § Korvausoikeuden edellytykset perinnöstä suoritetaan viivytyksettä"
    res = reconcile_vision_tokens(_GB_GEOM, [_q(_GB_VIS_1), _tl(other)])
    assert not res.changed
    assert res.repaired_text == _GB_GEOM


def test_multichar_agreement_with_geom_is_byte_identical() -> None:
    """Where both reads AGREE WITH THE GEOM token, nothing is a candidate → unchanged."""
    both = "2 § Korvausoikeuden edellytykset periruisestä suoritetaan viivytyksettä jäljempänä"
    res = reconcile_vision_tokens(_GB_GEOM, [_q(both), _tl(both)])
    assert not res.changed
    assert res.repaired_text == _GB_GEOM


def test_multichar_substitutes_toward_pixels_not_toward_a_reference() -> None:
    """NON-MASKING: the consensus is what the WITNESSES show, which may be ≠ any reference.

    Both witnesses show P="perimiseksi" (the PDF's genuine content); the geom holds a corrupt
    read "periruiseksi". Reconciliation substitutes toward P — never toward some other word —
    so a later equality check against a reference X≠P still sees the genuine difference.
    """
    geom = "Korvausoikeuden edellytykset periruiseksi suoritetaan viivytyksettä"
    p = "perimiseksi"
    vis1 = f"2 § Korvausoikeuden edellytykset {p} suoritetaan viivytyksettä"
    vis2 = f"Korvausoikeuden edellytykset {p} suoritetaan viivytyksettä jäljempänä"
    res = reconcile_vision_tokens(geom, [_q(vis1), _tl(vis2)])
    assert res.changed
    assert res.repaired_text == geom.replace("periruiseksi", p)  # toward the pixels (P)


def test_multichar_wholesale_different_word_rejected_by_similarity_bound() -> None:
    """A genuinely DIFFERENT token (low char-similarity) is NOT adopted even by an independent pair.

    The conservative similarity guard keeps a wholesale-different word (keskus vs yhdistys —
    ratio ≈ 0.68 < 0.75) from being rewritten, so the recovery stays a corrupt READ of the
    same word.
    """
    geom = "tekee Potilasvakuutuskeskus asiassa"
    diff = "tekee potilasvakuutusyhdistys asiassa"  # a DIFFERENT word, both reads agree on it
    res = reconcile_vision_tokens(geom, [_q(diff), _tl(diff)])
    assert not res.changed
    assert res.repaired_text == geom
