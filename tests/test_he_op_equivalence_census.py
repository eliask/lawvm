"""Sequence-A UNIVERSAL HE op-equivalence disposition census over a FROZEN slice (task #37).

This is the reproducible, anti-benchmaxxing census that formalizes "verified disposition with an
honestly-typed tail" for HE PDF↔XML proposed-op equivalence. It ranges over a PRE-DECLARED,
OBJECTIVE slice — every 2023 government proposal (HE) for which the farchive holds BOTH main.pdf and
main.xml (:mod:`lawvm.finland.he_op_equivalence_slice`) — and asserts:

  * MANIFEST INTEGRITY: the frozen slice is EXACTLY the objective criterion's output over the live
    farchive (re-derived by :func:`enumerate_slice_from_farchive`), so it provably was not
    cherry-picked toward any REFERENCE_EXACT count.
  * ASSESSED STRATUM (task #38): born-digital is a CLASSIFICATION, not a filter — every paired
    member is classified into a source stratum and stays in the denominator regardless of stratum.
  * UNIVERSAL DENOMINATOR (task #38): every op/clause candidate the lowering DETECTS but cannot
    turn into a comparable op enters the universe as a typed ``Unresolved(CENSUS_INCOMPLETE)``
    SENTINEL — no candidate is silently dropped from N.
  * THE FROZEN CENSUS: the full aggregate disposition census (both the Assessment wire census —
    reliance-grade — and the lawvm-native account census) is frozen COUNT-for-COUNT, so any drift is
    caught. The headline is the CENSUS (R / C=0 / U by reason), never an RX percentage.
  * C = 0 is MANDATORY: v1 refuses Corroborated; no cell carries it.
  * RELIANCE-GRADE RX: every emitted REFERENCE_EXACT cell is re-proven genuine — registered disjoint
    lineage, byte-identity payload, the strict spec, an empty fired receipt — and the DISCOVERED
    reliance-positives are recorded by locus + source sha256 (loci + hashes, NEVER payload text).

HONEST SHAPE (task #40 — independent lowerer covers COORDINATED MULTI-VERB enacting clauses): over the
whole 2023 slice the census is **REFERENCE_EXACT (reliance-grade) = 44 / CORROBORATED = 0 / UNRESOLVED
= 1184 (N = 1228)**. This is the #39 census (RX=20 wire / 21 native) with the independent AKN lowerer
GENERALIZED (:mod:`lawvm.finland.he_independent_lowering`, ``LOWERING_ID`` bumped ``@b1``→``@b2``): a
coordinated enacting clause ("muutetaan A:n 5 § … ja lisätään A:han uusi 6 § …") is now SEGMENTED into
verb-governed spans and each span lowered INDEPENDENTLY, instead of the whole bill collapsing to a
``mixed_or_no_verb`` residual with NO independent op. This does NOT touch the op-occurrence UNIVERSE
(the shared-parser enumeration is unchanged), so N, S, R, P, E, the sentinel shapes and the stratum
are all IDENTICAL to #39 — the segmentation only re-derives the INDEPENDENT reference op that the
matched-cell promotion consumes. Where a multi-verb bill's per-span whole-section target now byte-
matches the source op under the strict (empty-fold) relation with disjoint lineage, an
``independent_path_unavailable`` cell is DISCOVERED to be a reliance-grade ReferenceExact: wire RX
20→44 (+24), native RX 21→61 (+40; 17 fail CLOSED to ``census_incomplete`` on the wire).
``independent_path_unavailable`` (wire ``no_verifying_evidence``) 1022→951 absorbs the flip; the newly
lowered but NON-matching per-span cells surface HONESTLY as ``equivalence_masking_risk`` (wire
``content_difference``) 10→29 and ``independent_apply_disagreement`` (wire ``witness_disagreement``)
4→16 — never a silent promotion. The ALL-20 pre-#39 RX are PRESERVED exactly (same structural address
+ source hashes); every new RX is a legitimately DISCOVERED multi-verb reliance-positive, byte-equal
with a disjoint lineage and an empty receipt — nothing was tuned toward any unit. The ~96% Unresolved
tail remains the EXPECTED honest shape: the independent AKN path is whole-section-granular, so
sub-section (momentti / kohta) targets and genuinely ambiguous coordination legitimately cannot be
corroborated. (The 12 non-``mod`` RX carry their ``~insert-destination`` family marker in the reported
unit_locus — no cosmetic projection back to the bare address.)

NOTE (denominator direction): the earlier #39 expectation that N would not fall below 1254 was the
wrong invariant (accepted on review). The right law is OCCURRENCE CONSERVATION, N == S + R + E − P: a
contradiction mirrored on both witnesses de-poisons by MERGING one source + one reference occurrence
into ONE matched cell, so N legitimately falls (a merge, not a loss). No detected candidate is dropped;
every occurrence is incident to exactly one unit; R is unchanged.

Skipped cleanly when the farchive is absent (fresh-clone CI stays green); marked slow (the whole
slice assesses in well under a minute but is deselected by default).
"""
import json
from pathlib import Path

import pytest

from lawvm.finland import he_op_equivalence_slice as slice_mod

_FARCHIVE = Path(slice_mod.FARCHIVE_REL)
_SKIP = not _FARCHIVE.exists()
_SKIP_REASON = f"{slice_mod.FARCHIVE_REL} not available"

pytestmark = [
    pytest.mark.skipif(_SKIP, reason=_SKIP_REASON),
    pytest.mark.slow,
]

# --------------------------------------------------------------------------- #
# The FROZEN aggregate census (drift-catching). Integers + loci + hashes only. #
# --------------------------------------------------------------------------- #

_EXPECTED_HE_COUNT = 109
_EXPECTED_N = 1228

# The OCCURRENCE-CONSERVATION inventory (task #39 review CHANGE 3): the denominator reconciles as
# N == S + R + E − P, aggregated over the slice. S = source occurrences, R = reference occurrences,
# P = two-sided matched-pair units (a source AND a reference occurrence merged into ONE unit), E =
# standalone sentinel units (no occurrence). This makes the denominator auditable per side.
_EXPECTED_S_SOURCE_OCC = 1088
_EXPECTED_R_REFERENCE_OCC = 1153
_EXPECTED_P_MATCHED_PAIR_UNITS = 1057
_EXPECTED_E_STANDALONE_SENTINELS = 44

# The reliance-grade WIRE census: REFERENCE_EXACT here carries a reliance-grade wire witness.
_EXPECTED_WIRE_REFERENCE_EXACT = 44
_EXPECTED_WIRE_BY_CLASS = {"reference_exact": 44, "unresolved": 1184}
_EXPECTED_WIRE_BY_REASON = {
    "census_incomplete": 151,
    "content_difference": 29,
    "no_verifying_evidence": 951,
    "source_ambiguous": 32,
    "witness_disagreement": 21,
}

# The lawvm-native ACCOUNT census: reference_exact includes the operation-equality RX that
# fail-closed on the wire (61 = the 44 reliance-grade + 17 wire-downgraded). within_source_contradiction
# is ABSENT (0): all such collisions in the frozen cohort were relabel+replace FALSE contradictions
# that the locus-family key de-poisons (task #39 review CHANGE 1).
_EXPECTED_NATIVE_REFERENCE_EXACT = 61
_EXPECTED_NATIVE_CENSUS = {
    "reference_exact": 61,
    "unresolved:census_incomplete": 134,
    "unresolved:equivalence_masking_risk": 29,
    "unresolved:independent_apply_disagreement": 16,
    "unresolved:independent_path_unavailable": 951,
    "unresolved:ownership_conflict": 32,
    "unresolved:witness_disagreement": 5,
}

# The ASSESSED source-stratum distribution (task #38): a REPORTED census fact, NOT a pre-filter.
# All 2023 members classify born_digital — but they are COUNTED, not excluded, and a member changing
# stratum would show here (drift) while staying in the denominator.
_EXPECTED_BY_STRATUM = {"born_digital": 109}

# The enumeration-drop SENTINELS: op/clause candidates DETECTED but not lowerable to a comparable op,
# now inventoried as typed census_incomplete units (task #38 holes #1/#2) — never silently dropped.
# These 44 are the honest denominator correction (N 1210 -> 1254).
_EXPECTED_SENTINEL_SHAPES = {
    "drop:reference:unsupported_construction": 42,
    "drop:source:unsupported_construction": 2,
}
_EXPECTED_SENTINEL_TOTAL = 44

# Legitimately NON-AMENDING HEs (empty universe: no enacting clause on either witness, no sentinel)
# — hole #4: distinct from a "text existed but produced no op" coverage gap, which now surfaces as a
# drop sentinel instead of an empty-success.
_EXPECTED_EMPTY_UNIVERSE_HE_NUMBERS = [15, 41, 86, 93]

# The DISCOVERED reliance-grade RX cells — HONEST full unit identity (task #39 review CHANGE 2):
# (he_id, unit_locus, structural_address, locus_family, dimension, pdf_sha256, xml_sha256). The
# unit_locus is the ACTUAL ledger unit id WITH any locus-family marker (so the 12 insert RX carry
# their ``~insert-destination`` marker — NOT cosmetically projected back to the bare address); the
# structural_address is the bare target_ref and pdf/xml sha256 are the SOURCE-document hashes. The
# pre-#39 20 RX are all PRESENT here with UNCHANGED address + hashes; the +24 are #40 multi-verb
# discoveries. Loci + hashes ONLY; no HE payload text.
_EXPECTED_RX_CELLS: tuple[tuple[str, str, str, str, str, str, str], ...] = (
    ("HE 2/2023 vp", "1501/1993/26j", "1501/1993/26j", "mod", "unicode_codepoints", "e3abfd91360c17f8dc2e440eb041af7c058b0046e0f072fbc557005f8eecbeb6", "7fa28d243285bbc3a1b87e3a79410136862a072ec2e960355efac3baf7171006"),
    ("HE 6/2023 vp", "951/2021/2a~insert-destination", "951/2021/2a", "ins", "unicode_codepoints", "726beee8b121776d475331c37e24548e41bf053d93bad66dfb662571e2079e36", "b8cabe91523b1f821fb6e136e389e90f98a3f78726664a0685a0e6f40668e02c"),
    ("HE 9/2023 vp", "680/2023/2", "680/2023/2", "mod", "unicode_codepoints", "f58aac5754d6a7502ea840b017253468d76cf16b881dccd56690eced3f8344e3", "928ce8fe6ce7f91ba15a7d278f15565ab5d66c299666ce7362d6fd75d0a2c2c1"),
    ("HE 14/2023 vp", "1116/1990/25", "1116/1990/25", "mod", "unicode_codepoints", "d152fc5b9447141062d0d5d711ddbbce2ef2513bf93a5a9c5773ea6d9c55fd0f", "8cf9ef9eca68840a6e3515e1b04fd7621be9ae1029a1871da2ad3830febe3018"),
    ("HE 17/2023 vp", "1446/2007/62", "1446/2007/62", "mod", "unicode_codepoints", "5f3dfb1d21c9bdc4dd84713a9802a28ca575011e6674d7bd151fb93ce9459d93", "fd0a28aaf03931a2ac0f10f5e2e4e98e59f84da8a35f41906deab9e69305702a"),
    ("HE 19/2023 vp", "887/2021/27c~insert-destination", "887/2021/27c", "ins", "unicode_codepoints", "c20fa08a6027bad2c9d858a67387404cb0fed87f3ccb3a985a7031e9358b96a6", "cd65e3aa03402e5fdc9739416f0f7de34ac651fba39bae404c623f9ca209c132"),
    ("HE 20/2023 vp", "1280/2006/131a~insert-destination", "1280/2006/131a", "ins", "unicode_codepoints", "be27e8e8131bd53142b0a6db69cf1df3f491a174f745cb7f33fa7b127f4327b4", "f3dc243f68f5314456d0f9a31be5fb1fb8b7ec01b1763932acee41baeb1ff28b"),
    ("HE 20/2023 vp", "1290/2006/211a~insert-destination", "1290/2006/211a", "ins", "unicode_codepoints", "be27e8e8131bd53142b0a6db69cf1df3f491a174f745cb7f33fa7b127f4327b4", "f3dc243f68f5314456d0f9a31be5fb1fb8b7ec01b1763932acee41baeb1ff28b"),
    ("HE 20/2023 vp", "599/2010/9", "599/2010/9", "mod", "unicode_codepoints", "be27e8e8131bd53142b0a6db69cf1df3f491a174f745cb7f33fa7b127f4327b4", "f3dc243f68f5314456d0f9a31be5fb1fb8b7ec01b1763932acee41baeb1ff28b"),
    ("HE 21/2023 vp", "768/2004/1", "768/2004/1", "mod", "unicode_codepoints", "13c67bee549ebfbe0879f327e323a33f67dbb9c061e8fd6a4f97f45b1b9920d9", "b544313ca29f1fdf4202bc3506cf2ac71c7fd85f6487262e7c44a54ea0c2ef48"),
    ("HE 24/2023 vp", "320/2017/154a~insert-destination", "320/2017/154a", "ins", "unicode_codepoints", "192074c78fb3752c65f493788ea54f1047c19b90e8f051be5dbac76dae437a4a", "d64e9482d3ee47a6199f76c23623eefe242455c696ae6465ccbb48cb5136319e"),
    ("HE 34/2023 vp", "503/2010/27", "503/2010/27", "mod", "unicode_codepoints", "079cc10f1e39e55bb531070b73e3b2a7793bb5233ffb48d32c615c293f0820ab", "faf48fa1530a91cc656987bf8519dfde87dd1f112bdf5092f72e19dbb9054338"),
    ("HE 40/2023 vp", "360/1968/52j~insert-destination", "360/1968/52j", "ins", "unicode_codepoints", "38e4c02d41fc04de22cc2c279db9b5e2480182081b65372158b3f01e30707688", "a06a6f91efee5578da96dc7a4f9eed1c12a4303b832496778cd4a1826d0b1793"),
    ("HE 40/2023 vp", "931/1996/43", "931/1996/43", "mod", "unicode_codepoints", "38e4c02d41fc04de22cc2c279db9b5e2480182081b65372158b3f01e30707688", "a06a6f91efee5578da96dc7a4f9eed1c12a4303b832496778cd4a1826d0b1793"),
    ("HE 46/2023 vp", "404/1961/38a~insert-destination", "404/1961/38a", "ins", "unicode_codepoints", "ddd9f57827d152b8d0a1d5f5a2c98d0b6ae8c36c37ac346a4495d0e0a47c6dcb", "1a56ab3515d6c495e732c0afcad19364a7316457dd147457cb232ac4ca1cc53e"),
    ("HE 48/2023 vp", "1114/2020/29", "1114/2020/29", "mod", "unicode_codepoints", "dad30bc58c0e2be9766c169ade145a0f66e2a87959e501bf14c2206a7c336530", "1386cdb01416a3015db8419d26ea3025062c4fab0f8446befce74733036921b8"),
    ("HE 56/2023 vp", "417/2007/35", "417/2007/35", "mod", "unicode_codepoints", "f325c6879d31905fc2fd4f0300ca52a56371e42a4d69a521c733a1d7b63d35d7", "91cfb29590e612979948adee4d04bdc18cef70f7d8932c3451c599fc60be03f5"),
    ("HE 56/2023 vp", "417/2007/6", "417/2007/6", "mod", "unicode_codepoints", "f325c6879d31905fc2fd4f0300ca52a56371e42a4d69a521c733a1d7b63d35d7", "91cfb29590e612979948adee4d04bdc18cef70f7d8932c3451c599fc60be03f5"),
    ("HE 56/2023 vp", "417/2007/76a", "417/2007/76a", "mod", "unicode_codepoints", "f325c6879d31905fc2fd4f0300ca52a56371e42a4d69a521c733a1d7b63d35d7", "91cfb29590e612979948adee4d04bdc18cef70f7d8932c3451c599fc60be03f5"),
    ("HE 59/2023 vp", "695/2019/2", "695/2019/2", "mod", "unicode_codepoints", "786376bfc5772b9911c88cdd2624194b271a927a42b08f97d121156a663ca35c", "d0407293119bba0bfc1e426eff44e372532362786bf078af42f9720e47c88704"),
    ("HE 60/2023 vp", "566/2005/32a", "566/2005/32a", "mod", "unicode_codepoints", "908c46799469e6ef336a9790a07c626f19c6a8f0ab4d7d82e56bf390794dbaa7", "660ffe38cebaa9704f284232a29a99a5f9dbc0f8e8905e0295221cce0ad9b72a"),
    ("HE 62/2023 vp", "1054/2018/57", "1054/2018/57", "mod", "unicode_codepoints", "acf48ae23bc2ddd24cf434794d6c424cdce9b18b2506c95f7f8a56eb407f0b8a", "973ae037a7f2f4019e105c57ee54f50777cb85047e1891b7e27aa29997aeacd6"),
    ("HE 63/2023 vp", "1121/1999/4", "1121/1999/4", "mod", "unicode_codepoints", "a345fbb748e91d92f6c6e7488ee3b620f830c8a08d6ce10bc4193fa8a0746ac3", "5881df4aee40057966c6102e7918318b13015efdf2eb7dd0d331f96d3fab3883"),
    ("HE 63/2023 vp", "1121/1999/7~insert-destination", "1121/1999/7", "ins", "unicode_codepoints", "a345fbb748e91d92f6c6e7488ee3b620f830c8a08d6ce10bc4193fa8a0746ac3", "5881df4aee40057966c6102e7918318b13015efdf2eb7dd0d331f96d3fab3883"),
    ("HE 66/2023 vp", "1705/2009/56", "1705/2009/56", "mod", "unicode_codepoints", "8a0cea47f0b27b5f4f0f69d58f1691de3ec38a0d70bc302254d7e8c87de111df", "7e29cfb26d7a2a803fb39f4e32070b1120bc2e826f674519d8e9ab7e96cca511"),
    ("HE 66/2023 vp", "632/1998/20", "632/1998/20", "mod", "unicode_codepoints", "8a0cea47f0b27b5f4f0f69d58f1691de3ec38a0d70bc302254d7e8c87de111df", "7e29cfb26d7a2a803fb39f4e32070b1120bc2e826f674519d8e9ab7e96cca511"),
    ("HE 69/2023 vp", "997/2021/28", "997/2021/28", "mod", "unicode_codepoints", "3285f6028967be79234cf9112db7dbb8d6c584f52e8ca5d942ff005fd7fbba86", "32120107a113e610cd632b1a45318e3690539256870add7be4972400dd458ceb"),
    ("HE 69/2023 vp", "997/2021/2a~insert-destination", "997/2021/2a", "ins", "unicode_codepoints", "3285f6028967be79234cf9112db7dbb8d6c584f52e8ca5d942ff005fd7fbba86", "32120107a113e610cd632b1a45318e3690539256870add7be4972400dd458ceb"),
    ("HE 70/2023 vp", "917/2014/186", "917/2014/186", "mod", "unicode_codepoints", "4a7843d516728a2610804c65024331edf72f3349da447335d69c62e9b974dc12", "812bf6661d9445ae5bf6de84fee00bd289159ff2d61fc2b9885b916649524af1"),
    ("HE 70/2023 vp", "935/2018/7a~insert-destination", "935/2018/7a", "ins", "unicode_codepoints", "4a7843d516728a2610804c65024331edf72f3349da447335d69c62e9b974dc12", "812bf6661d9445ae5bf6de84fee00bd289159ff2d61fc2b9885b916649524af1"),
    ("HE 74/2023 vp", "938/2014/52", "938/2014/52", "mod", "unicode_codepoints", "61ada4c5ca009a6266a4f00ebd930c29ce862f9be825125a7565e0c4d9b2b36a", "5476331b8a3015e9a660967dd53de0446d5c16699988243fcd6e55033bcc4eaf"),
    ("HE 74/2023 vp", "938/2014/9", "938/2014/9", "mod", "unicode_codepoints", "61ada4c5ca009a6266a4f00ebd930c29ce862f9be825125a7565e0c4d9b2b36a", "5476331b8a3015e9a660967dd53de0446d5c16699988243fcd6e55033bcc4eaf"),
    ("HE 75/2023 vp", "796/1992/7", "796/1992/7", "mod", "unicode_codepoints", "be1c5228dc473e4cbf8c09e671c153f9b2ad7ae8bc57afa33a186e5a093730ca", "70406c00a863fc0aff050fae9558c14869dc0115550ba3d3661bc149f7afec10"),
    ("HE 79/2023 vp", "917/2014/251a~insert-destination", "917/2014/251a", "ins", "unicode_codepoints", "886000f280d501a7ef959517281544265d8398887caea732ae92d1e4939296bd", "39e8c93cd142356a7eb58a5d1c289cfdef5397dc0955210a06aa01ee98b34a9c"),
    ("HE 79/2023 vp", "917/2014/253f~insert-destination", "917/2014/253f", "ins", "unicode_codepoints", "886000f280d501a7ef959517281544265d8398887caea732ae92d1e4939296bd", "39e8c93cd142356a7eb58a5d1c289cfdef5397dc0955210a06aa01ee98b34a9c"),
    ("HE 82/2023 vp", "332/2019/15", "332/2019/15", "mod", "unicode_codepoints", "e70733f8f435a9de163c418878c2ccb123a17de41833ce948ec7bf50f9dca5bf", "99c3e5dc7e7c3eab62320c923ce44743e21ad952bf19c04235659867e4626616"),
    ("HE 87/2023 vp", "618/2021/32", "618/2021/32", "mod", "unicode_codepoints", "fb689c49f997d98970fdc904d939369ca88700c494cf7933ffc06fa377c066ac", "4233847a6afdad8557f5bd4bf5c9ee6b5dee0aaf85e3195f829fdbb7857d03b4"),
    ("HE 95/2023 vp", "1302/2018/186a", "1302/2018/186a", "mod", "unicode_codepoints", "786b0cadeba00607f414105929f4a59d2e61914b181e03386eda7ef7a7340962", "a6575c117cf701aa3a7d459cfc0cf538e22ef115ee14ce7d7d0d93e1374a3196"),
    ("HE 95/2023 vp", "1302/2018/31", "1302/2018/31", "mod", "unicode_codepoints", "786b0cadeba00607f414105929f4a59d2e61914b181e03386eda7ef7a7340962", "a6575c117cf701aa3a7d459cfc0cf538e22ef115ee14ce7d7d0d93e1374a3196"),
    ("HE 96/2023 vp", "246/2019/12", "246/2019/12", "mod", "unicode_codepoints", "a969742281246c7b41de6c12dc1a83e1dc5c9d2ba7bfa414b4bcfeb64ad21b17", "eaa64e0caefe701b2c20b920610ac6ef0fc3b89920eab9b6ba77e180219f0c51"),
    ("HE 104/2023 vp", "452/2020/1", "452/2020/1", "mod", "unicode_codepoints", "9cf9c16d09fae2203187ac4d26f5825ba6e49d95ba6d719a371fabc3eb089450", "f081ebeed0ced9ef874506cae24072881e2e4337df52d8c68fa1dc25ee8ea7d4"),
    ("HE 104/2023 vp", "452/2020/4", "452/2020/4", "mod", "unicode_codepoints", "9cf9c16d09fae2203187ac4d26f5825ba6e49d95ba6d719a371fabc3eb089450", "f081ebeed0ced9ef874506cae24072881e2e4337df52d8c68fa1dc25ee8ea7d4"),
    ("HE 104/2023 vp", "452/2020/7", "452/2020/7", "mod", "unicode_codepoints", "9cf9c16d09fae2203187ac4d26f5825ba6e49d95ba6d719a371fabc3eb089450", "f081ebeed0ced9ef874506cae24072881e2e4337df52d8c68fa1dc25ee8ea7d4"),
    ("HE 104/2023 vp", "452/2020/8", "452/2020/8", "mod", "unicode_codepoints", "9cf9c16d09fae2203187ac4d26f5825ba6e49d95ba6d719a371fabc3eb089450", "f081ebeed0ced9ef874506cae24072881e2e4337df52d8c68fa1dc25ee8ea7d4"),
)

@pytest.fixture(scope="module")
def _census():
    """One universal Sequence-A census run over the frozen slice (verify_rx re-proves every cell)."""
    from lawvm.tools.fi_he_op_census import assess_slice

    return assess_slice(str(_FARCHIVE), verify_rx=True)


# --------------------------------------------------------------------------- #
# 1. Manifest integrity: the frozen slice IS the objective criterion's output. #
# --------------------------------------------------------------------------- #


def test_frozen_manifest_is_the_objective_criterion_output() -> None:
    """The frozen manifest equals the criterion re-derived from the live farchive (no cherry-pick)."""
    rederived = slice_mod.enumerate_slice_from_farchive(str(_FARCHIVE))
    # The pre-declared, sorted, locator-only slice — reproduced from the farchive by the criterion.
    assert rederived == slice_mod.slice_members()
    assert rederived == slice_mod.SLICE_HE_NUMBERS
    assert len(rederived) == _EXPECTED_HE_COUNT
    # Deterministically sorted ascending (a reproducible order, not a curated one).
    assert list(rederived) == sorted(rederived)


# --------------------------------------------------------------------------- #
# 2. Born-digital is an ASSESSED STRATUM (task #38): classified, NOT filtered.   #
# --------------------------------------------------------------------------- #


def test_born_digital_is_an_assessed_stratum_not_a_filter(_census) -> None:
    # Every paired member is classified into EXACTLY ONE source stratum and stays in the denominator.
    assert len(_census.per_he) == _EXPECTED_HE_COUNT
    assert dict(_census.by_stratum) == _EXPECTED_BY_STRATUM
    # The stratum distribution sums to the full slice — NOTHING is excluded by classification.
    assert sum(_census.by_stratum.values()) == _EXPECTED_HE_COUNT
    # Each member carries the stratum its own text-layer density classifies it into (a POST-HOC
    # label, re-derivable from the stored non-space count — never a pre-filter on membership).
    for he in _census.per_he:
        assert he.stratum == slice_mod.classify_source_stratum(he.born_digital_nonspace)
        # For THIS frozen slice all members happen to be born-digital, but the classification would
        # keep a scanned/thin member in the denominator tagged with a residual stratum, not drop it.
        assert he.stratum == slice_mod.STRATUM_BORN_DIGITAL


# --------------------------------------------------------------------------- #
# 2b. UNIVERSAL DENOMINATOR (task #38): dropped candidates become typed units.   #
# --------------------------------------------------------------------------- #


def test_dropped_candidates_are_typed_sentinels_not_silent(_census) -> None:
    """Every previously-silent enumeration drop is a typed census_incomplete unit IN N (task #38)."""
    # The drop-sentinel shapes are frozen: 42 reference + 2 source unsupported constructions.
    assert dict(_census.sentinel_shapes) == _EXPECTED_SENTINEL_SHAPES
    assert sum(_census.sentinel_shapes.values()) == _EXPECTED_SENTINEL_TOTAL
    # The 44 drop sentinels are STANDALONE units (no occurrence) — they are exactly E in the
    # occurrence-conservation inventory, and each is a census_incomplete unit. The #39 locus-family
    # key does NOT touch the sentinels; it only reclassifies matched/duplicate accounting.
    assert _census.standalone_sentinel_units == _EXPECTED_SENTINEL_TOTAL
    assert _census.total_units == _EXPECTED_N
    # census_incomplete is >= the sentinel total (the remainder is reference-only / resolver-exception
    # units, incl. the +2 relabel-destination disagreements the finer key now exposes honestly).
    assert _census.native_census["unresolved:census_incomplete"] >= _EXPECTED_SENTINEL_TOTAL
    # RX is UNCHANGED by the de-poisoning — a finer key only reclassifies collisions, never mints RX.
    assert _census.wire_reference_exact == _EXPECTED_WIRE_REFERENCE_EXACT
    assert _census.native_reference_exact == _EXPECTED_NATIVE_REFERENCE_EXACT


def test_occurrence_conservation_reconciles_the_denominator(_census) -> None:
    """CHANGE 3: the denominator is auditable per side — N == S + R + E − P, counts frozen."""
    c = _census
    assert c.source_occurrences == _EXPECTED_S_SOURCE_OCC
    assert c.reference_occurrences == _EXPECTED_R_REFERENCE_OCC
    assert c.matched_pair_units == _EXPECTED_P_MATCHED_PAIR_UNITS
    assert c.standalone_sentinel_units == _EXPECTED_E_STANDALONE_SENTINELS
    # The occurrence-conservation law: every source/reference occurrence is incident to exactly one
    # unit (a two-sided matched pair merges one of each into ONE unit, hence −P); standalone
    # sentinels add E. No detected candidate is dropped; the denominator is a merge, never a loss.
    assert (
        c.source_occurrences
        + c.reference_occurrences
        + c.standalone_sentinel_units
        - c.matched_pair_units
        == c.total_units
        == _EXPECTED_N
    )


def test_legitimately_empty_hes_distinguished_from_coverage_gaps(_census) -> None:
    """Hole #4: an empty universe is a legitimately non-amending HE, never a hidden coverage gap."""
    assert sorted(_census.empty_universe_he_numbers) == _EXPECTED_EMPTY_UNIVERSE_HE_NUMBERS
    empty = set(_census.empty_universe_he_numbers)
    for he in _census.per_he:
        if he.he_number in empty:
            # Legitimately non-amending: 0 units AND 0 drop sentinels (no detected-but-unlowered
            # text) — a genuine empty-success, not a silent omission.
            assert he.unit_count == 0
            assert he.sentinel_count == 0
        else:
            # Every other member contributes >=1 unit; a "text existed but produced no op" gap would
            # have surfaced as a drop sentinel (>=1 unit), never as a spurious empty-success.
            assert he.unit_count >= 1


# --------------------------------------------------------------------------- #
# 3. THE FROZEN CENSUS HEADLINE (honest; drift-catching). C = 0 is mandatory.   #
# --------------------------------------------------------------------------- #


def test_frozen_disposition_census_headline(_census, capsys) -> None:
    from lawvm.tools.fi_he_op_census import census_headline

    c = _census
    print(census_headline(c))  # the operator/integrator HEADLINE (full census, not an RX %).

    assert c.he_count == _EXPECTED_HE_COUNT
    assert c.total_units == _EXPECTED_N

    # The reliance-grade WIRE census — frozen count-for-count.
    assert c.wire_reference_exact == _EXPECTED_WIRE_REFERENCE_EXACT
    assert dict(c.wire_by_class) == _EXPECTED_WIRE_BY_CLASS
    assert dict(c.wire_by_reason) == _EXPECTED_WIRE_BY_REASON

    # The lawvm-native ACCOUNT census — frozen count-for-count.
    assert c.native_reference_exact == _EXPECTED_NATIVE_REFERENCE_EXACT
    assert c.operation_claim_count == c.native_reference_exact
    assert sum(row.operation_claim_count for row in c.per_he) == c.native_reference_exact
    assert dict(c.native_census) == _EXPECTED_NATIVE_CENSUS

    # C = 0 is MANDATORY: v1 refuses Corroborated — no census carries it.
    assert "corroborated" not in c.wire_by_class
    assert not any(k.startswith("corroborated") for k in c.native_census)

    # R + C(0) + U == N, and both censuses are TOTAL over the universe.
    u_wire = c.wire_by_class["unresolved"]
    assert c.wire_reference_exact + 0 + u_wire == _EXPECTED_N
    assert sum(c.wire_by_class.values()) == _EXPECTED_N
    assert sum(c.native_census.values()) == _EXPECTED_N
    assert sum(c.wire_by_reason.values()) == u_wire


# --------------------------------------------------------------------------- #
# 4. Native↔wire RX reconciliation: the ONE downgrade is honest, not hidden.    #
# --------------------------------------------------------------------------- #


def test_native_wire_rx_reconciliation_is_honest(_census) -> None:
    c = _census
    # The native operation-equality RX that cannot emit a reliance-grade wire witness fail CLOSED to
    # census_incomplete on the wire (17 under the #40 multi-verb grammar; was 1 pre-#40).
    downgraded = c.native_reference_exact - c.wire_reference_exact
    assert downgraded == 17
    # That downgrade shows up as +1 census_incomplete on the wire vs the native account.
    assert (
        c.wire_by_reason["census_incomplete"]
        == c.native_census["unresolved:census_incomplete"] + downgraded
    )
    # The wire never manufactures an RX the account lacks (fail-closed, never fail-open).
    assert c.wire_reference_exact <= c.native_reference_exact


# --------------------------------------------------------------------------- #
# 5. RELIANCE-GRADE RX: every discovered reference_exact cell re-proven genuine. #
# --------------------------------------------------------------------------- #


def test_discovered_rx_cells_are_frozen_and_reliance_grade(_census) -> None:
    from lawvm.tools.fi_he_assessment_bundle import run_from_farchive
    from lawvm.tools.fi_he_op_census import verify_rx_cell_reliance_grade

    c = _census
    observed = tuple(
        (
            cell.he_id,
            cell.unit_locus,
            cell.structural_address,
            cell.locus_family,
            cell.dimension,
            cell.pdf_sha256,
            cell.xml_sha256,
        )
        for cell in c.rx_cells
    )
    # The DISCOVERED reliance-positives are frozen exactly with FULL, HONEST unit identity: the actual
    # unit_locus (WITH the ~insert-destination marker for the insert RX), the bare structural
    # address, and the family — plus hashes. No payload text.
    assert observed == _EXPECTED_RX_CELLS
    assert len(observed) == _EXPECTED_WIRE_REFERENCE_EXACT
    # The reliance identity that must NOT regress: every pre-#39 RX (20 wire cells) is STILL present
    # with its exact structural address + source hashes — a multi-verb grammar expansion only ADDS
    # discoveries, never moves or drops an already-earned RX.
    _PRE40_RX = {
        ("HE 2/2023 vp", "1501/1993/26j"), ("HE 9/2023 vp", "680/2023/2"),
        ("HE 17/2023 vp", "1446/2007/62"), ("HE 20/2023 vp", "599/2010/9"),
        ("HE 34/2023 vp", "503/2010/27"), ("HE 40/2023 vp", "360/1968/52j"),
        ("HE 46/2023 vp", "404/1961/38a"), ("HE 48/2023 vp", "1114/2020/29"),
        ("HE 56/2023 vp", "417/2007/35"), ("HE 56/2023 vp", "417/2007/6"),
        ("HE 56/2023 vp", "417/2007/76a"), ("HE 62/2023 vp", "1054/2018/57"),
        ("HE 66/2023 vp", "632/1998/20"), ("HE 75/2023 vp", "796/1992/7"),
        ("HE 87/2023 vp", "618/2021/32"), ("HE 96/2023 vp", "246/2019/12"),
        ("HE 104/2023 vp", "452/2020/1"), ("HE 104/2023 vp", "452/2020/4"),
        ("HE 104/2023 vp", "452/2020/7"), ("HE 104/2023 vp", "452/2020/8"),
    }
    observed_addresses = {(c0, c2) for (c0, c1, c2, c3, c4, c5, c6) in observed}
    assert _PRE40_RX <= observed_addresses
    # The 12 insert RX carry a non-``mod`` family; the other 32 are bare ``mod`` addresses.
    assert sum(1 for cell in c.rx_cells if cell.locus_family != "mod") == 12
    assert all(
        cell.locus_family != "mod" or cell.unit_locus == cell.structural_address
        for cell in c.rx_cells
    )

    # INDEPENDENT re-proof: re-run each RX HE fresh and re-prove EVERY emitted reference_exact cell
    # carries disjoint lineage + byte-identity payload + the strict spec + an empty fired receipt.
    rx_numbers = sorted({int(cell.he_id.split()[1].split("/")[0]) for cell in c.rx_cells})
    proven = 0
    for n in rx_numbers:
        report, _identity = run_from_farchive(
            farchive_path=str(_FARCHIVE),
            pdf_locator=slice_mod.pdf_locator(n),
            xml_locator=slice_mod.xml_locator(n),
            he_year=slice_mod.SLICE_YEAR,
            he_number=n,
            he_id=slice_mod.he_id(n),
        )
        bundle = json.loads(report.canonical_json())
        for row in bundle["disposition_ledger"]:
            if row["disposition"]["variant"] == "reference_exact":
                verify_rx_cell_reliance_grade(bundle, row)  # raises if not reliance-grade
                proven += 1
    assert proven == _EXPECTED_WIRE_REFERENCE_EXACT


# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #


def test_emit_dir_reemits_per_he_bundles(tmp_path) -> None:
    # A tiny objective sub-run (first RX HE) proves the census runner can point the integrator at a
    # per-HE bundle re-emit. (The reuse of run_from_farchive's --out is exercised here without
    # re-emitting all 109 bundles in the test tmp dir.)
    import lawvm.finland.he_op_equivalence_slice as sm
    from lawvm.finland.assessment_bundle_wire import structural_check
    from lawvm.tools.fi_he_op_census import assess_slice

    orig = sm.SLICE_PREFIX_CAP
    try:
        sm.SLICE_PREFIX_CAP = 2  # HEs 1..2 (HE 2 carries an RX) — objective prefix, not outcome-based
        out_dir = tmp_path / "bundles"
        overlay_dir = tmp_path / "operation_overlays"
        census = assess_slice(
            str(_FARCHIVE), emit_dir=out_dir,
            operation_overlay_dir=overlay_dir, verify_rx=True,
        )
    finally:
        sm.SLICE_PREFIX_CAP = orig

    assert census.he_count == 2
    emitted = sorted(p.name for p in out_dir.glob("*.json"))
    assert emitted == ["he_1_2023_bundle.json", "he_2_2023_bundle.json"]
    for p in out_dir.glob("*.json"):
        structural_check(json.loads(p.read_text(encoding="utf-8")))
    # The prefix sub-run still discovers HE 2/2023's reliance-grade RX (proves emit + verify wire up).
    assert census.wire_reference_exact == 1
    assert census.operation_claim_count == census.native_reference_exact
    overlay_paths = sorted(overlay_dir.glob("*.json"))
    assert [p.name for p in overlay_paths] == [
        "he_1_2023_operation_overlay.json", "he_2_2023_operation_overlay.json"
    ]
    assert sum(
        json.loads(path.read_text(encoding="utf-8"))["claim_count"]
        for path in overlay_paths
    ) == census.native_reference_exact
