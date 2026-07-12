"""``HEOpEquivalenceSpec`` — a DECLARED, content-addressed descriptor of the equivalence
the HE op-comparison (:func:`lawvm.tools.fi_he_ir_compare.compare_he`) effectively applies.

P3.2 (measurement slice). This module DESCRIBES existing behaviour; it changes NOTHING about
how ``compare_he`` compares. ``compare_he`` reads BOTH witnesses (the trusted XML reference and
the PDF reading) through ONE shared clause parser
(:func:`lawvm.finland.he_branch_parser._parse_one_clause`) and compares op-ASTs, then compares
each matched op's proposed body under the inert-encoding quotient
(:func:`lawvm.core.op_equivalence.text_equivalence`). Because a SHARED parser applies its
normalisation IDENTICALLY to both sides, that normalisation can in principle MASK a real
difference — make an EXACT verdict falsely succeed. This is exactly why a payload
``ReferenceExact`` is only ever *reference-equivalent-under-that-parser*, never proven
operation-correct (see :mod:`lawvm.core.source_document.disposition`).

To reason about (and MEASURE — see :mod:`lawvm.tools.fi_he_equivalence_masking`) that masking
risk, the equivalence must first be DECLARED and IDENTIFIED, not left implicit. This spec makes
it a content-addressed object:

  * an explicit, ORDERED, IDENTIFIED list of the symmetric normalisation RULES the equivalence
    applies to both witnesses — the inert-encoding fold set
    (:class:`~lawvm.core.op_equivalence.EncodingFold`, the payload quotient) plus the
    matching-layer ordinal glyph-homograph fold (the ``II``-key-equal-``11`` key normalisation);
  * a BEHAVIOR FINGERPRINT computed over a PINNED probe battery (mirrors
    :func:`~lawvm.tools.fi_he_ir_compare._fold_set_fingerprint`, but over rule *outputs* on
    probes, not just member names — so a SILENT change to a fold's implementation that leaves
    the enum member set intact still re-keys);
  * the shared ``PARSER_ID`` and ``FOLD_SET_FINGERPRINT`` the equivalence is qualified by;
  * a ``spec_id`` = a content address over {rule ids, behaviour fingerprint, parser id, fold-set
    fingerprint, unicode dependency fingerprints}. Any change to the rule set OR the parser
    behaviour version OR a fold implementation re-keys ``spec_id``.

The module is IMPORT-CLEAN of ``fi_he_ir_compare`` (it takes ``parser_id`` /
``fold_set_fingerprint`` / the matching-key normaliser as INPUTS), so ``fi_he_ir_compare`` can
build the spec from its own ``PARSER_ID`` / ``FOLD_SET_FINGERPRINT`` with no import cycle.

# P3.2b: the LATER behaviour refactor ("normalise at comparison time, not read time" — keep the
# PDF reading RAW and apply the declared normalisation symmetrically only when comparing) is
# GATED on the masking measurement this spec enables. Do NOT apply it here; this slice only
# describes + fingerprints the CURRENT behaviour so the masking rate can be measured first.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Callable, Optional

from lawvm.core.op_equivalence import EncodingFold, text_equivalence
from lawvm.core.source_document.disposition import (
    compose_equivalence,
    prose_inert_equivalence,
    reference_equivalent_under_parser,
)
from lawvm.core.unicode_folds import CF_FORMAT_CPS, ZS_NON_ASCII_SPACE_CPS

#: The layer a declared normalisation rule acts on. ``payload_inert_fold`` = a member of the
#: inert-encoding quotient applied to a matched op's proposed BODY at comparison time
#: (:func:`text_equivalence`). ``matching_key`` = a normalisation of the op TARGET key the
#: op-diff pairs on (applied identically to both witnesses). Both are SYMMETRIC — the exact
#: class of normalisation that can mask.
_LAYER_PAYLOAD_INERT_FOLD = "payload_inert_fold"
_LAYER_MATCHING_KEY = "matching_key"

#: The one matching-layer rule id (the capital-``I``/digit-``1`` glyph homograph fold the op-diff
#: applies to a target ref before pairing — ``fi_he_ir_compare._canon_ordinal_homograph_key``).
_ORDINAL_HOMOGRAPH_RULE_ID = "ordinal_glyph_homograph"


@dataclass(frozen=True, slots=True)
class EquivalenceRule:
    """One DECLARED, identified normalisation rule the shared-parser equivalence applies.

    ``rule_id`` is the stable identifier that enters the ``spec_id`` content address;
    ``layer`` is which symmetric layer it acts on (:data:`_LAYER_PAYLOAD_INERT_FOLD` /
    :data:`_LAYER_MATCHING_KEY`); ``description`` is human-legible provenance.
    """

    rule_id: str
    layer: str
    description: str


#: Short descriptions of each inert payload fold, keyed by its :class:`EncodingFold` value.
#: These MIRROR the enum's own documentation; the authoritative behaviour is the enum + the
#: behaviour fingerprint, this is legibility only.
_FOLD_DESCRIPTIONS: dict[str, str] = {
    EncodingFold.SOFT_HYPHEN_JOIN.value: "soft-hyphen line break fused (dehyphenate)",
    EncodingFold.CF_FORMAT.value: "invisible Unicode Cf format chars deleted",
    EncodingFold.CONTROL_STRIP.value: "C0/C1 Cc control-char noise (broken CMap) deleted",
    EncodingFold.WHITESPACE.value: "Zs->space + whitespace runs collapsed + trimmed",
    EncodingFold.SEPARATOR_DASH_RUN.value: "run of 2+ dashes (rule/elision marker) deleted",
    EncodingFold.DOT_LEADER.value: "run of 2+ dots (table/TOC leader / ellipsis) deleted",
    EncodingFold.WHITESPACE_PUNCT.value: "space adjacent to punctuation (before ':;,.)' / after '(') removed",
    EncodingFold.WHITESPACE_MIDWORD.value: "pdfium errant space strictly between two letters removed",
    EncodingFold.WHITESPACE_SEP.value: "space adjacent to a range/citation separator removed",
    EncodingFold.LINEBREAK_HYPHEN.value: "whitespace-collapsed ASCII line-break hyphen rejoined; tight compound hyphen untouched",
}


def declared_rules() -> tuple[EquivalenceRule, ...]:
    """The ORDERED, IDENTIFIED list of symmetric normalisation rules the equivalence applies.

    Ordered deterministically: the inert payload folds in :class:`EncodingFold` *declaration*
    order (the order the quotient documents and applies them), then the single matching-key
    ordinal-homograph rule. Adding/removing a fold, or the matching-key rule, changes this list
    and therefore re-keys the ``spec_id``.
    """
    rules = [
        EquivalenceRule(
            rule_id=fold.value,
            layer=_LAYER_PAYLOAD_INERT_FOLD,
            description=_FOLD_DESCRIPTIONS[fold.value],
        )
        for fold in EncodingFold
    ]
    rules.append(
        EquivalenceRule(
            rule_id=_ORDINAL_HOMOGRAPH_RULE_ID,
            layer=_LAYER_MATCHING_KEY,
            description=(
                "op-target key fold of the capital-'I'/digit-'1' glyph homograph in ordinal "
                "tokens ('luku_II' key-equal 'luku_11'); applied identically to both witnesses "
                "before op pairing"
            ),
        )
    )
    return tuple(rules)


# --------------------------------------------------------------------------- #
# Behaviour fingerprint: hash rule OUTPUTS on a pinned probe battery.          #
# --------------------------------------------------------------------------- #
#
# The rule-id list alone cannot catch a SILENT implementation change (a fold regex edited
# without adding/removing an EncodingFold member): the member set — and FOLD_SET_FINGERPRINT —
# would be unchanged. So the spec ALSO fingerprints the actual OUTPUTS of the folds on a fixed
# probe battery. Each probe pair records (equal?, fired folds, both canonical forms), so a
# change to any fold's decision OR its canonical output — in EITHER direction (a new fold that
# folds more, or a regression that folds less) — re-keys the behaviour fingerprint. The battery
# deliberately mixes EQUAL-folding probes (each fold class fires) with UNEQUAL guards (pins that
# the folds do NOT over-collapse a material difference — a confusable digit, a citation-year, a
# tight compound hyphen), so it is sensitive to over- and under-folding alike.
_PAYLOAD_PROBE_PAIRS: tuple[tuple[str, str], ...] = (
    # each fold class, made to FIRE (left folds to right):
    ("val­\ntiokonttori", "valtiokonttori"),          # SOFT_HYPHEN_JOIN
    ("a​b⁠c", "abc"),                            # CF_FORMAT (zero-width space + word joiner)
    ("a\x07b\x1fc", "abc"),                                # CONTROL_STRIP (bell + unit sep)
    ("loppuu — — — tähän", "loppuu tähän"),  # SEPARATOR_DASH_RUN
    ("nimi . . . . 41", "nimi 41"),                        # DOT_LEADER
    ("a     b", "a b"),                                    # WHITESPACE
    ("9 § :n mukaan", "9 §:n mukaan"),            # WHITESPACE_PUNCT
    ("195— 196", "195—196"),                     # WHITESPACE_SEP
    ("V erotuksen alue eseen", "Verotuksen alueeseen"),    # WHITESPACE_MIDWORD (fallback)
    ("mukai- sen järjestel- mät", "mukaisen järjestelmät"),  # LINEBREAK_HYPHEN (fallback)
    # UNEQUAL guards — the equivalence must NOT collapse these (masking pins):
    ("(768/2005)", "(768/2006)"),                          # citation year — material
    ("5,9", "5,10"),                                       # decimal — material
    ("500", "5OO"),                                        # confusable digit vs letter O — material
    ("osa-alue", "osaalue"),                               # tight compound hyphen — material
    ("5—10", "5—11"),                            # numeric range — material
    ("sotilas- ja siviili", "sotilasja siviili"),          # suspended (elliptical) compound preserved
)

#: Ordinal / target-ref probes for the matching-key homograph fold. Mixes homograph pairs that
#: SHOULD key-equal (an ``II`` glyph run of an arabic ordinal) with distinct ordinals that must
#: NOT ('2' Roman value stays distinct from '11').
_MATCHING_KEY_PROBES: tuple[str, ...] = (
    "1062/1979/luku_11",
    "1062/1979/luku_II",
    "180/1958/11",
    "180/1958/II",
    "577/2005/9/2",
    "577/2005/luku_2/9",
    "III",
    "123/2020/5",
)


def _behavior_fingerprint(
    matching_key_normalizer: Optional[Callable[[str], str]],
) -> str:
    """Hash the RULE OUTPUTS on the pinned probe battery (mirrors ``_fold_set_fingerprint``).

    For each payload probe pair, record the ``text_equivalence`` verdict — equality, the fired
    fold set, and both canonical forms — so any behaviour change re-keys. If a matching-key
    normaliser is supplied (``fi_he_ir_compare._canon_ordinal_homograph_key``), append its
    output on each ordinal probe so a change to that fold re-keys too. Deterministic and pure.
    """
    parts: list[str] = []
    for left, right in _PAYLOAD_PROBE_PAIRS:
        eq = text_equivalence(left, right)
        folds = ",".join(f.value for f in eq.folds)
        parts.append(
            "payload\x1f"
            f"{left}\x1f{right}\x1f{int(eq.equal)}\x1f{eq.left_canon}\x1f{eq.right_canon}\x1f{folds}"
        )
    if matching_key_normalizer is not None:
        for probe in _MATCHING_KEY_PROBES:
            parts.append(f"key\x1f{probe}\x1f{matching_key_normalizer(probe)}")
    joined = "\x1e".join(parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def _unicode_deps_fingerprint() -> tuple[str, ...]:
    """Fingerprints of the Unicode codepoint sets the inert folds DELETE / normalise.

    The CF-format and non-ASCII-Zs sets (:data:`~lawvm.core.unicode_folds.CF_FORMAT_CPS` /
    ``ZS_NON_ASCII_SPACE_CPS``) are inputs to the fold behaviour; if either set changes (a
    Unicode-version bump adds a format char), the equivalence changes, so their fingerprints
    enter the ``spec_id`` content address. Order-independent (sorted codepoints).
    """
    cf = ",".join(format(c, "x") for c in sorted(CF_FORMAT_CPS))
    zs = ",".join(format(c, "x") for c in sorted(ZS_NON_ASCII_SPACE_CPS))
    return (
        "cf:" + hashlib.sha256(cf.encode("utf-8")).hexdigest()[:12],
        "zs:" + hashlib.sha256(zs.encode("utf-8")).hexdigest()[:12],
    )


def _compute_spec_id(
    *,
    rule_ids: tuple[str, ...],
    behavior_fingerprint: str,
    parser_id: str,
    fold_set_fingerprint: str,
    unicode_deps: tuple[str, ...],
) -> str:
    """Content address over the spec's identifying inputs (pure, deterministic).

    Isolated as a pure function so a test can prove that changing ANY input — the rule set, the
    behaviour fingerprint, the parser id (hence the parser behaviour version), the fold-set
    fingerprint, or a unicode dependency — re-keys the ``spec_id``.
    """
    payload = "\n".join(
        (
            "rules=" + "|".join(rule_ids),
            "behavior=" + behavior_fingerprint,
            "parser=" + parser_id,
            "folds=" + fold_set_fingerprint,
            "unicode=" + "|".join(unicode_deps),
        )
    )
    return "heopeq:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


@dataclass(frozen=True, slots=True)
class HEOpEquivalenceSpec:
    """A DECLARED, content-addressed descriptor of the shared-parser HE op equivalence.

    Every field is derived deterministically from the equivalence's own primitives (see the
    module docstring). ``equivalence_id`` is the SAME composed declared id
    ``fi_he_ir_compare.FI_HE_PAYLOAD_EQUIVALENCE_ID`` carries on a payload ``ReferenceExact`` —
    the spec makes that id's provenance (rules + behaviour + unicode deps) auditable and
    content-addressed under ``spec_id``.
    """

    parser_id: str
    fold_set_fingerprint: str
    behavior_fingerprint: str
    unicode_deps: tuple[str, ...]
    rules: tuple[EquivalenceRule, ...]
    equivalence_id: str
    spec_id: str

    @property
    def rule_ids(self) -> tuple[str, ...]:
        return tuple(r.rule_id for r in self.rules)


def build_he_op_equivalence_spec(
    *,
    parser_id: str,
    fold_set_fingerprint: str,
    matching_key_normalizer: Optional[Callable[[str], str]] = None,
) -> HEOpEquivalenceSpec:
    """Build the :class:`HEOpEquivalenceSpec` from the equivalence's identifying inputs.

    ``parser_id`` / ``fold_set_fingerprint`` are ``fi_he_ir_compare``'s own ``PARSER_ID`` /
    ``FOLD_SET_FINGERPRINT`` (passed IN to avoid an import cycle). ``matching_key_normalizer``
    is the op-target key fold (``_canon_ordinal_homograph_key``); when supplied its outputs are
    folded into the behaviour fingerprint. The composed ``equivalence_id`` reproduces
    ``FI_HE_PAYLOAD_EQUIVALENCE_ID`` exactly (same constructors, same order).
    """
    rules = declared_rules()
    behavior = _behavior_fingerprint(matching_key_normalizer)
    unicode_deps = _unicode_deps_fingerprint()
    equivalence_id = compose_equivalence(
        reference_equivalent_under_parser(parser_id),
        prose_inert_equivalence(fold_set_fingerprint),
    )
    spec_id = _compute_spec_id(
        rule_ids=tuple(r.rule_id for r in rules),
        behavior_fingerprint=behavior,
        parser_id=parser_id,
        fold_set_fingerprint=fold_set_fingerprint,
        unicode_deps=unicode_deps,
    )
    return HEOpEquivalenceSpec(
        parser_id=parser_id,
        fold_set_fingerprint=fold_set_fingerprint,
        behavior_fingerprint=behavior,
        unicode_deps=unicode_deps,
        rules=rules,
        equivalence_id=equivalence_id,
        spec_id=spec_id,
    )


__all__ = [
    "EquivalenceRule",
    "HEOpEquivalenceSpec",
    "declared_rules",
    "build_he_op_equivalence_spec",
]
